"""Answer open questions about the home from what Home Assistant knows.

Reading only: the AI gets no tools. It first picks the values it needs from a
list of names, then words an answer from those values. An answer with a number
that is not among them is thrown away, because small models like to invent some.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
import logging
import re
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.helpers.translation import async_get_cached_translations
from homeassistant.util import dt as dt_util

from .background import (
    DAYS,
    FUTURE,
    NOW,
    PAST,
    async_background,
    class_word,
    moment,
)
from .readable import WORD, areas_in, content, may_read
from .writer import as_typed

_LOGGER = logging.getLogger(__name__)

# Somebody is standing there, waiting; a local model may take a while
TIMEOUT = 25
# Small models sometimes go on listing numbers forever
PICK_TIMEOUT = 4
MAX_PICKED = 25
MAX_SIMILAR = 12
# Local models forget the beginning of long texts
MAX_LIST = 5000
MAX_ANSWER = 400

# Nothing to learn from their states
# An open blind next to a closed door is too much for a small model
_OPENINGS = {"door", "garage_door", "opening", "window"}
OPENING = "opening"
COVER = "cover"
PERSON = "person"
TEMPERATURE = "temperature"
ILLUMINANCE = "illuminance"
CLIMATE = "climate"
_CHOICES = {"input_select", "select"}
WEATHER = "weather"
_ROOM = {CLIMATE, "temperature"}
# Up to here a room is cold, cool, pleasant, and warm. Above it is very warm
_FELT = (18, 20.5, 23.5, 26)
# The same for lux: dark, dim, and bright
_SEEN = (10, 100)
# From here on it is worth saying which value is the highest
_MANY = 3
# What matters is in the attributes: attribute -> key of its label
_ATTRIBUTES = {
    "climate": {"current_temperature": "measured", "temperature": "target"},
    "water_heater": {"current_temperature": "measured", "temperature": "target"},
    "media_player": {"media_artist": "artist", "media_title": "title"},
    "weather": {"temperature": "temperature", "humidity": "humidity"},
}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_TIME = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])")
_DAY_AND_DATE = re.compile(
    r"(?:\b([^\W\d_]+),? (?:der |dem |den |the )?)?\b(\d{1,2})\.(\d{1,2})\.(\d{4})?"
)
_MARKUP = re.compile(r"[*`#]+|(?<!\S)>|➡\ufe0f?")
# Not after a number: "28. Dezember"
_SENTENCE = re.compile(r"(?<=[^\d\s][.!?])\s+(?=[^\W\d_])")
_WORD = re.compile(r"[^\W\d_]{4,}")
# Nobody wants to hear 11.7320203781128
_LONG = re.compile(r"(?<![\d.])\d+\.\d{4,}(?![\d.])")
_ZEROS = re.compile(r"(?<=\d)[.,]0+(?!\d)")
_DECIMAL = re.compile(r"(?<![\d.])(\d+)\.(\d+)(?!\.?\d)")


class QuestionError(Exception):
    """No answer that can be trusted."""


class TooSlowError(QuestionError):
    """No answer in time. Asking the same AI again would take as long."""


@dataclass(slots=True, frozen=True)
class Fact:
    """Something known about the home."""

    label: str
    value: str
    kind: str = ""
    entity_id: str = ""
    # Since when, what was before, what else is possible
    more: tuple[str, ...] = ()
    # What it is, in the words of Home Assistant: "Illuminance"
    what: str = ""

    def __str__(self) -> str:
        """Return one line for the AI, or a few."""
        return "\n  ".join([f"{self.label}: {self.value}", *self.more])


def _value(hass: HomeAssistant, state: State, texts: Mapping[str, Any]) -> str:
    """Return the state in words, as shown on a dashboard."""
    now = dt_util.now()
    if state.state == STATE_UNKNOWN:
        value = texts["unknown"]
    elif state.attributes.get("device_class") in ("timestamp", "date") and (
        when := dt_util.parse_datetime(state.state)
    ):
        value = moment(when, now, texts)
    elif word := class_word(state, state.state, texts):
        value = word
    else:
        value = Template(
            "{% set raw = states(e) %}{% set word = state_translated(e) %}"
            "{{ word if word != raw else states(e, rounded=True, with_unit=True) }}",
            hass,
        ).async_render({"e": state.entity_id}, parse_result=False)
    parts = [value]
    for attribute, label in _ATTRIBUTES.get(state.domain, {}).items():
        if (extra := state.attributes.get(attribute)) not in (None, ""):
            parts.append(f"{texts['attributes'][label]} {extra}")
    return tidy_numbers(", ".join(parts), texts)


def _shorten(value: float) -> str:
    """0.0307 kWh is little, but not nothing."""
    return f"{value:.2f}" if 0 < value < 1 else f"{value:.1f}"


def tidy_numbers(text: str, texts: Mapping[str, Any]) -> str:
    """Write 21.0 as 21, and 0.2 with the decimal mark of the language."""
    text = _LONG.sub(lambda found: _shorten(float(found[0])), text)
    text = _ZEROS.sub("", text)
    return _DECIMAL.sub(r"\1,\2", text) if texts["decimal_comma"] else text


def holidays(
    question: str, now: datetime, texts: Mapping[str, Any], *, past: bool = False
) -> dict[str, date]:
    """Holidays in a question and when they are. Small models get that wrong."""
    rest, found = question.lower().replace("’", "'"), {}
    for name, when in texts["holidays"].items():
        rest, count = re.subn(rf"\b{re.escape(name)}\b", " ", rest)
        if not count:
            continue
        month, day = map(int, when.split("-"))
        this = date(now.year, month, day)
        if past and this > now.date():
            this = date(now.year - 1, month, day)
        elif not past and this < now.date():
            this = date(now.year + 1, month, day)
        found[name] = this
    return found


def _wrong_day(answer: str, meant: Collection[date], texts: Mapping[str, Any]) -> bool:
    """Whether a date does not have that weekday, or is not the one asked for."""
    names = [name.lower() for name in texts["weekdays"]]
    for match in _DAY_AND_DATE.finditer(answer.lower()):
        word, day, month, year = match.groups()
        years = {when.year for when in meant} or {dt_util.now().year}
        try:
            when = date(int(year) if year else min(years), int(month), int(day))
        except ValueError:
            return True
        if meant and when not in meant:
            return True
        if year and word in names and names.index(word) != when.weekday():
            return True
    return False


def explain_areas(
    hass: HomeAssistant,
    question: str,
    speaker_area: str | None,
    here: str,
    who: str = "",
) -> str:
    """Add the proper name of areas that go by another name in the question."""
    asked = question.lower()
    notes = [
        f"{alias} = {area.name}"
        for area in ar.async_get(hass).async_list_areas()
        for alias in sorted(area.aliases)
        if alias.lower() in asked and area.name.lower() not in asked
    ]
    if speaker_area and here in _WORD.findall(asked):
        notes.append(f"{here} = {speaker_area}")
    if who:
        notes.append(who)
    return f"{question} ({', '.join(notes)})" if notes else question


def by_size(facts: Collection[Fact]) -> list[Fact]:
    """Largest first. Small models cannot compare, but they can read a list."""

    def size(fact: Fact) -> float:
        # Of a thermostat the measured temperature, which comes before the target
        numbers = _numbers(fact.value)
        return numbers[0][0] if numbers else float("-inf")

    # Whatever is alike side by side: what is open, then what is closed
    order = {value: n for n, value in enumerate(dict.fromkeys(f.value for f in facts))}
    return sorted(facts, key=lambda fact: (-size(fact), order[fact.value]))


def collect(
    hass: HomeAssistant,
    extra: Iterable[str],
    texts: Mapping[str, Any],
    excluded: Collection[str] = (),
) -> list[Fact]:
    """Everything Assist may see, and what the user added for reading."""
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    areas = ar.async_get(hass)
    added = set(extra)
    names = async_get_cached_translations(
        hass, hass.config.language, "entity_component"
    )
    facts: dict[tuple[str, str], Fact] = {}
    for state in sorted(hass.states.async_all(), key=lambda s: s.entity_id):
        if state.entity_id in excluded:
            continue
        if not may_read(hass, state, added):
            continue
        if state.state == STATE_UNAVAILABLE:
            continue
        label = state.name.replace("_", " ").strip()
        # "Tim: home" says little to a model that does not know Tim
        if kind := texts["kinds"].get(state.domain):
            label = f"{kind} {label}"
        entry = entities.async_get(state.entity_id)
        area_id = entry.area_id if entry else None
        if area_id is None and entry and entry.device_id:
            device = devices.async_get(entry.device_id)
            area_id = device.area_id if device else None
        area = areas.async_get_area(area_id) if area_id else None
        if area and area.name.lower() not in label.lower():
            label += f" ({area.name})"
        kind = state.domain
        if state.attributes.get("device_class") in _OPENINGS:
            kind = OPENING
        elif area and state.attributes.get("device_class") == TEMPERATURE:
            kind = TEMPERATURE
        elif state.attributes.get("device_class") == ILLUMINANCE:
            kind = ILLUMINANCE
        fact = Fact(
            label,
            _value(hass, state, texts),
            kind,
            state.entity_id,
            what=_what(state, names),
        )
        facts.setdefault((fact.label, fact.value), fact)
    return list(facts.values())


def _what(state: State, names: Mapping[str, str]) -> str:
    """What a value is. "Motion garage 2" may as well be about brightness."""
    device_class = state.attributes.get("device_class") or "_"
    return names.get(
        f"component.{state.domain}.entity_component.{device_class}.name", ""
    )


def is_why(question: str, texts: Mapping[str, Any]) -> bool:
    """Whether somebody asks for a reason. Nobody recorded one."""
    return bool(re.match(rf"(\W|\w+ )?({texts['why']})\b", question.strip().lower()))


async def _async_facts_only(
    hass: HomeAssistant,
    entity_id: str,
    context: Context,
    question: str,
    texts: Mapping[str, Any],
) -> str:
    """Ask how it is instead of why.

    A small model believes what a question claims, and makes up a reason. "Why is
    it that bright?" becomes "How bright is it, and are the lights on?".
    """
    answer = await _async_ask(
        hass,
        entity_id,
        context,
        f"{texts['facts_only']}\n\n{texts['question']}: {question}\n"
        f"{texts['facts_question']}:",
    )
    if not answer.endswith("?") or len(answer) > MAX_ANSWER:
        raise QuestionError("the question was not understood")
    if areas_in(hass, question) - areas_in(hass, answer):
        raise QuestionError("the question got lost")
    return answer


def _in_the_room(
    hass: HomeAssistant, question: str, facts: list[Fact], texts: Mapping[str, Any]
) -> list[Fact]:
    """What there is in the areas a question names, if it is only about them."""
    if {*re.findall(r"\w+", question.lower())} & {*texts["everywhere"]}:
        return []
    if not (areas := areas_in(hass, question)):
        return []
    return [fact for fact in facts if areas_in(hass, fact.label) & areas]


def _only_about(
    hass: HomeAssistant,
    question: str,
    facts: list[Fact],
    texts: Mapping[str, Any],
) -> list[Fact]:
    """The people, if a question names nothing else. Rooms have names, too."""
    asked = {*WORD.findall(question.lower())}
    people = [
        fact
        for fact in facts
        if fact.kind == PERSON and asked & {*WORD.findall(fact.label.lower())}
    ]
    names = {word for fact in people for word in WORD.findall(fact.label.lower())}
    if areas_in(hass, question) or {*content(hass, question, texts)} - names:
        return []
    return people


def _topics(question: str, texts: Mapping[str, Any]) -> set[str]:
    asked = question.lower()
    return {
        kind
        for topic in texts["topics"]
        if any(word in asked for word in topic["words"])
        for kind in topic["kinds"]
    }


def timely(
    question: str,
    chosen: list[Fact],
    facts: list[Fact],
    texts: Mapping[str, Any],
    when: str | None,
) -> list[Fact]:
    """Leave out thermometers that cannot know the answer.

    One in a room knows nothing about yesterday's weather, and none knows about
    tomorrow. A small model would take their values anyway.
    """
    kinds = _topics(question, texts)
    if when == FUTURE:
        outside = bool(kinds & {WEATHER, *_ROOM})
    else:
        outside = when == PAST and WEATHER in kinds
    if not outside:
        return chosen
    kept = [
        fact
        for fact in chosen
        if fact.kind not in _ROOM
        or (
            when == PAST and any(word in fact.label.lower() for word in texts["garden"])
        )
    ]
    return kept + [f for f in facts if f.kind == WEATHER and f not in kept]


def about(question: str, facts: list[Fact], texts: Mapping[str, Any]) -> list[int]:
    """Facts that belong to the topic of a question, whatever they are called."""
    kinds = _topics(question, texts)
    return [index for index, fact in enumerate(facts) if fact.kind in kinds]


def extremes(facts: list[Fact], texts: Mapping[str, Any]) -> list[str]:
    """Say which room is the warmest and the coldest. Models get that wrong."""
    # Thermostats stand for rooms, a sensor may as well be in a fridge
    thermostats = [fact for fact in facts if fact.kind == CLIMATE]
    if len(thermostats) >= _MANY:
        facts = thermostats
    rooms = [
        (numbers[0][0], fact)
        for fact in facts
        if fact.kind in (CLIMATE, TEMPERATURE) and (numbers := _numbers(fact.value))
    ]
    if len(rooms) < _MANY:
        return []
    values = [value for value, _ in rooms]
    return [
        f"{texts[key]}: {', '.join(str(f) for value, f in rooms if value == limit)}"
        for key, limit in (("highest", max(values)), ("lowest", min(values)))
    ]


def _sounds_like(word: str, label: str) -> bool:
    """Compare a word, also as a part of compounds such as Terrassentür."""
    # "Scenes" are also about a "scene"
    stem = word[:-1] if len(word) > 5 else word
    return stem in label or any(
        len(part) > 4 and part in word for part in _WORD.findall(label)
    )


def _fit(question: str, fact: Fact) -> tuple[int, float]:
    """How many words of the question a name has, and how much of it they are.

    "When did Tom" is rather about Tom than about the lamp in Tom's room.
    """
    label = fact.label.lower()
    words = {word.lower() for word in _WORD.findall(question)}
    found = sum(_sounds_like(word, label) for word in words)
    if fact.kind == PERSON and not found:
        # Many names are too short to be compared like other words
        found = len(
            {*re.findall(r"\w+", question.lower())} & {*re.findall(r"\w+", label)}
        )
    return found, found / max(1, len(_WORD.findall(label)))


def similar(question: str, facts: list[Fact]) -> list[int]:
    """Facts that share words with the question, best first."""
    scores = {
        index: fit
        for index, fact in enumerate(facts)
        if (fit := _fit(question, fact))[0]
    }
    return sorted(scores, key=lambda index: scores[index], reverse=True)[:MAX_SIMILAR]


def chosen_here(
    hass: HomeAssistant,
    question: str,
    facts: list[Fact],
    speaker_area: str | None,
    texts: Mapping[str, Any],
) -> list[Fact]:
    """The list to choose from in this room, if every room has one.

    "Which scenes are there?" is about this room. Other questions without a room,
    such as "Which windows are open?", are about all of them.
    """
    asked = question.lower()
    if (
        not speaker_area
        or areas_in(hass, question)
        or {*re.findall(r"\w+", asked)} & {*texts["everywhere"]}
    ):
        return []
    found = [facts[index] for index in similar(question, facts)]
    here = [fact for fact in found if speaker_area.lower() in fact.label.lower()]
    if len(found) < 2 or not all(fact.kind in _CHOICES for fact in found):
        return []
    return here


def picking(
    question: str,
    facts: list[Fact],
    texts: Mapping[str, Any],
    hints: str = "",
    *,
    explained: bool = False,
) -> list[str]:
    """Requests to pick values, each with a part of the list. Names only."""
    parts: list[list[str]] = [[]]
    size = 0
    for number, fact in enumerate(facts, 1):
        line = f"{number}: {fact.label}"
        if explained and fact.what:
            line += f" ({fact.what})"
        if size + len(line) > MAX_LIST:
            parts.append([])
            size = 0
        parts[-1].append(line)
        size += len(line)
    lines = [texts["pick"]]
    if hints.strip():
        lines.append(f"{texts['hints']}: {hints.strip()}")
    return [
        "\n".join([*lines, "", *part, "", f"{texts['question']}: {question}"])
        for part in parts
    ]


def _picked_by_ai(answers: Iterable[str], facts: list[Fact]) -> list[int]:
    numbers = [int(n) - 1 for a in answers for n in re.findall(r"\d{1,5}", a)]
    return [n for n in dict.fromkeys(numbers) if 0 <= n < len(facts)][:MAX_PICKED]


def fitting(
    hass: HomeAssistant,
    question: str,
    chosen: list[Fact],
    by_ai: Collection[Fact],
    texts: Mapping[str, Any],
    when: str | None,
    original: str = "",
) -> list[Fact]:
    """Leave out what only shares the room with the question, or is elsewhere.

    Asked since when the bedroom is that warm, a small model takes the time when
    the bedroom window was opened.
    """
    asked = question.lower()
    areas = areas_in(hass, question)
    if not areas:
        return chosen
    topics = _topics(question, texts)
    if not {*re.findall(r"\w+", (original or asked).lower())} & {*texts["everywhere"]}:
        there = {fact: areas_in(hass, fact.label) for fact in chosen}
        if any(found & areas for found in there.values()):
            chosen = [f for f in chosen if not there[f] or there[f] & areas]
        if (
            any(there[f] and f.kind in topics & _ROOM for f in chosen)
            and WEATHER not in topics
            and not any(word in asked for word in texts["garden"])
        ):
            # Groups of thermostats are in no room, but they are not this one
            chosen = [f for f in chosen if there[f] or f.kind not in _ROOM]
    registry = ar.async_get(hass)
    rest = asked
    for area_id in areas:
        if area := registry.async_get_area(area_id):
            for name in sorted((area.name, *area.aliases), key=len, reverse=True):
                rest = re.sub(rf"\b{re.escape(name.lower())}\b", " ", rest)
    kept = [
        fact
        for fact in chosen
        if fact.kind in topics or fact in by_ai or _fit(rest, fact)[0]
    ]
    if when == PAST and any(fact.kind == TEMPERATURE for fact in kept):
        # Its thermostat says the same once more, but not as exactly
        kept = [f for f in kept if f.kind != CLIMATE or _fit(rest, f)[0]]
    return kept or chosen


def without_neighbours(
    hass: HomeAssistant,
    question: str,
    chosen: list[Fact],
    pack: Mapping[str, Any],
    wanted: Collection[str] = (),
) -> list[Fact]:
    """Leave out the lamp at the fireplace if it is about the fireplace.

    And the fireplace if it is about the lamp. Only if there is something with that
    name on either side, and nobody asked for both.
    """
    texts = pack["understanding"]
    asked, lamps = question.lower(), texts["lamps"]
    about_lamp = any(lamp in asked for lamp in lamps)
    if {*re.findall(r"\w+", asked)} & {*pack["local"]["and"]}:
        return chosen
    said = {*content(hass, question, texts)}
    if len(said) > 1 and (
        exact := [f for f in chosen if said <= {*WORD.findall(f.label.lower())}]
    ):
        # Called by its full name: four other floor lamps only confuse
        return [f for f in chosen if f in exact or f.entity_id in wanted]
    words = {word for word in said if not any(lamp in word for lamp in lamps)}

    def is_lamp(fact: Fact) -> bool:
        return fact.kind == "light" or any(lamp in fact.label.lower() for lamp in lamps)

    def named(fact: Fact) -> set[str]:
        return words & {*WORD.findall(fact.label.lower())}

    meant = {w for f in chosen if is_lamp(f) == about_lamp for w in named(f)}
    return [
        fact
        for fact in chosen
        if fact.entity_id in wanted
        or is_lamp(fact) == about_lamp
        or not named(fact) & meant
    ]


def picked(
    by_ai: list[Fact], question: str, facts: list[Fact], texts: Mapping[str, Any]
) -> list[Fact]:
    """The values the AI picked, and those that look like the question."""
    chosen = [facts.index(fact) for fact in by_ai]
    result = [
        facts[n]
        for n in dict.fromkeys(
            [*about(question, facts, texts), *chosen, *similar(question, facts)]
        )
    ]
    asked = question.lower()
    if any(fact.kind == OPENING for fact in result) and not any(
        word in asked for word in texts["covers"]
    ):
        result = [fact for fact in result if fact.kind != COVER]
    return result


def _alike(facts: list[Fact]) -> list[str]:
    """One line for all that are the same: "Off (all 8): ..."."""
    same: dict[str, list[Fact]] = {}
    for fact in facts:
        if not fact.more and not _numbers(fact.value):
            same.setdefault(fact.value, []).append(fact)
    lines = []
    for fact in facts:
        group = same.get(fact.value, [])
        if fact not in group or len(group) < _MANY:
            lines.append(str(fact))
        elif fact is group[0]:
            lines.append(f"{fact.value}: {', '.join(f.label for f in group)}")
    return lines


def answering(
    question: str,
    facts: list[Fact],
    texts: Mapping[str, Any],
    *,
    speaker_area: str | None,
    hints: str,
    now: datetime,
    address: str = "",
    when: str | None = None,
    why: bool = False,
) -> str:
    """Request to answer from the values."""
    if when == PAST:
        # What fits best comes first. Sizes of now do not matter
        values = [f"{texts['values_past']}:", *(f"- {line}" for line in _alike(facts))]
    else:
        values = [
            f"{texts['values']}:",
            *(f"- {line}" for line in _alike(by_size(facts))),
            *(f"- {line}" for line in extremes(facts, texts)),
        ]
    rules = [*texts["rules"], address]
    if why:
        rules.append(texts["rule_why"])
    lines = [
        texts["answer"],
        *(f"- {rule}" for rule in rules if rule),
        "",
    ]
    if hints.strip():
        lines += [f"{texts['hints']}: {hints.strip()}", ""]
    lines += [
        f"{texts['now']}: {texts['weekdays'][now.weekday()]} {now:%d.%m.%Y %H:%M}",
        f"{texts['speaker_area']}: {speaker_area or texts['unknown']}",
        "",
        *values,
        "",
        f"{texts['question']}: {question}",
    ]
    return "\n".join(lines)


def _numbers(text: str) -> list[tuple[float, int]]:
    """All numbers of a text with their decimal places."""
    found = []
    for number in _NUMBER.findall(text):
        parts = re.split(r"[.,]", number)
        if len(parts) == 2:
            found.append((float(".".join(parts)), len(parts[1])))
        else:  # Dates such as 24.12.2026
            found += [(float(part), 0) for part in parts]
    return found


def _days(question: str, texts: Mapping[str, Any]) -> tuple[int, ...]:
    """The days a question is about: today, yesterday or both."""
    words = {*re.findall(r"\w+", question.lower())}
    named = tuple(back for back in DAYS if texts["days"][str(-back)] in words)
    return named or DAYS


def _times(text: str) -> set[tuple[int, int]]:
    return {(int(hour), int(minute)) for hour, minute in _TIME.findall(text)}


def invented(answer: str, facts: Iterable[Fact], *sources: str) -> bool:
    """Return whether the answer has a number that comes from nowhere."""
    facts = list(facts)
    known = [
        value for text in (*map(str, facts), *sources) for value, _ in _numbers(text)
    ]
    # Prices are kept per unit but spoken in cents, and lengths in metres
    known += [value * 100 for value in known if value % 1]
    # "3 windows are open": as many as there are with the same value
    counts = set(Counter(fact.value for fact in facts).values())
    return not all(
        (places == 0 and number in counts)
        or any(abs(round(value, places) - number) < 1e-9 for value in known)
        or any(places == 0 and int(value) == number for value in known)
        for number, places in _numbers(answer)
    )


async def _async_ask(
    hass: HomeAssistant, entity_id: str, context: Context, instructions: str
) -> str:
    """Ask the AI. Small models do better without a form to fill in."""
    result = await hass.services.async_call(
        "ai_task",
        "generate_data",
        {
            "task_name": "Assist Butler question",
            "entity_id": entity_id,
            "instructions": as_typed(hass, entity_id, instructions),
        },
        blocking=True,
        return_response=True,
        context=context,
    )
    data = (result or {}).get("data")
    return " ".join(data.split()) if isinstance(data, str) else ""


async def _async_pick(
    hass: HomeAssistant, entity_id: str, context: Context, request: str
) -> str:
    """Have values picked. What looks like the question is often enough, too."""
    try:
        async with asyncio.timeout(PICK_TIMEOUT):
            return await _async_ask(hass, entity_id, context, request)
    except (HomeAssistantError, TimeoutError) as err:
        _LOGGER.debug("Picking values failed: %s", err)
        return ""


def contradicts(answer: str, facts: Iterable[Fact], texts: Mapping[str, Any]) -> bool:
    """Whether something is said to be on although everything is off.

    Or not to be on although everything is.
    """
    facts = list(facts)
    if any(fact.more for fact in facts):
        # It may be about yesterday
        return False
    values = {
        # "Off, not hot" is off
        fact.value.lower().partition(",")[0]
        for fact in facts
        if not _numbers(fact.value)
    }
    first, comma, rest = answer.lower().partition(",")
    if comma and first.strip() in texts["negations"]:
        # "No, it is on" says that it is on
        answer = rest
    words = {*re.findall(r"\w+", answer.lower())}
    if words & {*texts["negations"]}:
        # "No window is open" is right if all are closed, but not if all are open
        return any(
            values & {*one}
            and not values & {*other}
            and words & {*one}
            and not words & {*other}
            for pair in texts["contrary"]
            for one, other in (pair, pair[::-1])
        )
    return any(
        values & {*one}
        and not values & {*other}
        and words & {*other}
        # "Off" is said, too: then it is about more than one thing
        and not words & {*one}
        for pair in texts["contrary"]
        for one, other in (pair, pair[::-1])
    )


def check(
    answer: str,
    facts: list[Fact],
    texts: Mapping[str, Any],
    *sources: str,
    why: bool = False,
) -> str:
    """Return the answer, or raise QuestionError if it cannot be trusted."""
    if not answer or "UNKNOWN" in answer.upper():
        raise QuestionError("the values were not enough")
    if answer.rstrip().endswith("?"):
        raise QuestionError("the AI only asked something itself")
    if any(words in answer.lower() for words in texts["no_idea"]):
        raise QuestionError("the AI did not know")
    # Read aloud, nobody wants to hear stars, or where the answer comes from
    answer = " ".join(_MARKUP.sub("", answer).split())
    answer = " ".join(_SENTENCE.split(answer)[:2])
    if len(answer) > MAX_ANSWER:
        raise QuestionError("the answer was a speech")
    if invented(answer, facts, *sources):
        raise QuestionError("the answer had a number that was made up")
    if contradicts(answer, facts, texts):
        raise QuestionError("the answer says the opposite of the values")
    if why and {*re.findall(r"\w+", answer.lower())} & {*texts["because"]}:
        raise QuestionError("the answer had a reason that was made up")
    if why and re.search(rf"\b({texts['nothing_else']})\b", answer.lower()):
        # The AI only knows a few values, not all that is running
        raise QuestionError("the answer claims more than is known")
    known = {time for text in (*map(str, facts), *sources) for time in _times(text)}
    if not _times(answer) <= known:
        # 08:18 can also be put together from 8 degrees and 18 percent
        raise QuestionError("the answer had a time that was made up")
    return tidy_numbers(answer, texts)


def _warmth(fact: Fact) -> int | None:
    """How warm a room feels, from 0 to 4. None if it is no room."""
    if fact.kind not in _ROOM or not (numbers := _numbers(fact.value)):
        return None
    return sum(numbers[0][0] >= limit for limit in _FELT)


def felt(
    question: str, facts: list[Fact], texts: Mapping[str, Any]
) -> tuple[list[Fact], str]:
    """Tell how warm it feels, and whether the question has it wrong.

    A small model finds 29 degrees cold if it is asked why it is that cold.
    """
    asked = question.lower()
    words = texts["felt"]
    if any(word in asked for word in words["light"]):
        return [
            replace(
                fact,
                value=f"{fact.value} ("
                f"{words['seen'][sum(numbers[0][0] >= limit for limit in _SEEN)]})",
            )
            if fact.kind == ILLUMINANCE and (numbers := _numbers(fact.value))
            else fact
            for fact in facts
        ], ""
    if TEMPERATURE not in _topics(question, texts) or not any(
        re.search(rf"\b{word}", asked) for word in (*words["cold"], *words["warm"])
    ):
        return facts, ""
    levels = {fact: _warmth(fact) for fact in facts}
    known = {level for level in levels.values() if level is not None}
    said = [
        replace(fact, value=f"{fact.value} ({words['levels'][level]})")
        if (level := levels[fact]) is not None
        else fact
        for fact in facts
    ]
    wrong = ""
    if is_why(question, texts) and known:
        cold = any(word in asked for word in words["cold"])
        warm = any(word in asked for word in words["warm"])
        if cold and not warm and min(known) >= 3:
            wrong = words["not_cold"]
        elif warm and not cold and max(known) <= 1:
            wrong = words["not_warm"]
    return said, wrong


async def _async_explain(
    hass: HomeAssistant,
    question: str,
    facts: list[Fact],
    speaker_area: str | None,
    texts: Mapping[str, Any],
    when: str | None,
    tip: str = "",
    *,
    targets: bool = False,
) -> list[Fact]:
    """Add what is known besides the state, for those that fit best."""
    here = (speaker_area or "").lower()

    def fits(fact: Fact) -> tuple[int, float, bool]:
        return (
            *_fit(f"{question} {tip}", fact),
            bool(here) and here in fact.label.lower(),
        )

    best = sorted(facts, key=fits, reverse=True)
    more = await async_background(
        hass,
        (f.entity_id for f in best),
        texts,
        when,
        days=_days(question, texts),
        temperatures=TEMPERATURE in _topics(question, texts),
        targets=targets,
    )
    return [
        replace(
            fact,
            more=tuple(tidy_numbers(t, texts) for t in more.get(fact.entity_id, ())),
        )
        for fact in best
    ]


async def async_answer(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    question: str,
    extra: Iterable[str],
    excluded: Collection[str] = (),
    hints: str,
    speaker_area: str | None,
    context: Context,
    address: str = "",
    when: str | None = None,
    wanted: Collection[str] = (),
    who: str = "",
    tip: str = "",
) -> str:
    """Answer a question about the home. Raises QuestionError.

    What is wanted by its id has a part in the answer in any case.
    """
    from .advice import about_time, named

    texts = pack["questions"]
    facts = collect(hass, extra, texts, excluded)
    # Where to look, in the words of the user
    advised = named(tip, facts) if tip else []
    if tip:
        hints = f"{hints}\n{pack['advice']['tip']}: {tip}"
        if when == NOW and about_time(tip, pack):
            when = None
    # What a thermostat is set to is asked for on purpose
    targets = bool(re.search(texts["targets"], question.lower()))
    asked_for = holidays(question, dt_util.now(), texts, past=when == PAST)
    notes = [
        f"{name} = {texts['weekdays'][day.weekday()]} {day:%d.%m.%Y}"
        for name, day in asked_for.items()
    ]
    who = ", ".join(filter(None, (who, *notes)))
    question = explain_areas(hass, question, speaker_area, texts["here"], who)
    if when == NOW and _days(question, texts) != DAYS:
        # "The lowest today" sounds like now to a small model, but may be over
        when = None
    numbers: list[str] = []
    why = is_why(question, texts)
    original, wrong = question, ""
    if why:
        # That a scene is set to automatic is no reason for anything
        facts = [f for f in facts if f.kind not in _CHOICES or _fit(question, f)[0] > 1]
    try:
        async with asyncio.timeout(TIMEOUT):
            if why:
                question = await _async_facts_only(
                    hass, entity_id, context, question, texts
                )
            if people := _only_about(hass, question, facts, pack["understanding"]):
                facts = people
            # No need to pick if the topic already says which values it takes
            if nearby := chosen_here(hass, question, facts, speaker_area, texts):
                facts = nearby
            # A short list, and a small model finds what is meant by "bright"
            room = [] if nearby else _in_the_room(hass, original, facts, texts)
            requests = (
                []
                if nearby or people or (about(question, facts, texts) and not why)
                else picking(
                    question, room or facts, texts, hints, explained=bool(room)
                )
            )
            # All at once: whoever asked is waiting
            for answer in await asyncio.gather(
                *(_async_pick(hass, entity_id, context, r) for r in requests)
            ):
                numbers.append(answer)
            by_ai = [(room or facts)[n] for n in _picked_by_ai(numbers, room or facts)]
            by_ai += [fact for fact in facts if fact.entity_id in wanted]
            if any(word in question.lower() for word in texts["felt"]["light"]):
                by_ai += [f for f in room if f.kind == ILLUMINANCE and f not in by_ai]
            if targets:
                by_ai += [f for f in room if f.kind == CLIMATE and f not in by_ai]
            chosen = picked(by_ai, question, facts, texts)
            chosen = fitting(
                hass,
                question,
                chosen,
                by_ai,
                texts,
                None if targets else when,
                original,
            )
            chosen = without_neighbours(hass, question, chosen, pack, wanted)
            if not targets:
                chosen = timely(question, chosen, facts, texts, when)
            chosen = list(dict.fromkeys([*advised, *chosen]))
            if not chosen:
                raise QuestionError("no values that fit")
            chosen = await _async_explain(
                hass, question, chosen, speaker_area, texts, when, tip, targets=targets
            )
            if when == PAST:
                # What is only known about now would be taken for an answer
                chosen = [fact for fact in chosen if fact.more]
                if not chosen:
                    raise QuestionError("nothing is known about that time")
            if when != FUTURE and _days(original, texts) == DAYS:
                chosen, wrong = felt(original, chosen, texts)
            now = dt_util.now()

            def request(question: str) -> str:
                return answering(
                    question,
                    chosen,
                    texts,
                    speaker_area=speaker_area,
                    hints=hints,
                    now=now,
                    address=address,
                    when=PAST if when is None and any(f.more for f in chosen) else when,
                    why=why,
                )

            # About the past, the time of now is never the answer
            past = when == PAST or (when is None and any(f.more for f in chosen))
            sources = (
                question,
                tip,
                f"{now:%d.%m.%Y}" if past else f"{now:%d.%m.%Y %H:%M}",
            )

            def checked(answer: str) -> str:
                """The answer, if it only has rooms that it can know about."""
                known = " ; ".join(
                    [question, tip, speaker_area or "", *map(str, chosen)]
                )
                answer = check(answer, chosen, texts, *sources, why=why)
                if _wrong_day(answer, asked_for.values(), texts):
                    raise QuestionError("the answer was about another day")
                if areas_in(hass, answer) - areas_in(hass, known):
                    raise QuestionError("the answer had a room that was made up")
                return f"{wrong} {answer}".strip()

            answer = await _async_ask(hass, entity_id, context, request(question))
            try:
                return checked(answer)
            except QuestionError as err:
                if "UNKNOWN" in answer.upper():
                    raise
                # A small model often gets it right the second time
                _LOGGER.debug("Once more, because %s", err)
            if why:
                # How it is, at least, without what may have to do with it
                question = f"{question.partition(texts['two_questions'])[0]}?"
                question = question.replace("??", "?")
            answer = await _async_ask(hass, entity_id, context, request(question))
    except TimeoutError as err:
        raise TooSlowError("no answer in time") from err
    except HomeAssistantError as err:
        raise QuestionError(str(err) or type(err).__name__) from err
    return checked(answer)
