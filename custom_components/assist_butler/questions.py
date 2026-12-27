"""Answer open questions about the home from what Home Assistant knows.

Reading only: the AI gets no tools. It first picks the values it needs from a
list of names, then words an answer from those values. An answer with a number
that is not among them is thrown away, because small models like to invent some.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
import logging
import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

# Somebody is standing there, waiting; a local model may take a while
TIMEOUT = 25
# Small models sometimes go on listing numbers forever
PICK_TIMEOUT = 6
MAX_PICKED = 25
MAX_SIMILAR = 12
# Local models forget the beginning of long texts
MAX_LIST = 5000
MAX_ANSWER = 400

# Nothing to learn from their states
_SKIPPED = {
    "assist_satellite",
    "automation",
    "button",
    "conversation",
    "event",
    "image",
    "input_button",
    "scene",
    "script",
    "stt",
    "tts",
    "wake_word",
}
# An open blind next to a closed door is too much for a small model
_OPENINGS = {"door", "garage_door", "opening", "window"}
OPENING = "opening"
COVER = "cover"
PERSON = "person"
TEMPERATURE = "temperature"
CLIMATE = "climate"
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
_WORD = re.compile(r"[^\W\d_]{4,}")
_ZEROS = re.compile(r"(?<=\d)[.,]0+(?!\d)")
_DECIMAL = re.compile(r"(?<![\d.])(\d+)\.(\d+)(?!\.?\d)")


class QuestionError(Exception):
    """No answer that can be trusted."""


@dataclass(slots=True, frozen=True)
class Fact:
    """Something known about the home."""

    label: str
    value: str
    kind: str = ""

    def __str__(self) -> str:
        """Return one line for the AI."""
        return f"{self.label}: {self.value}"


def _moment(value: datetime, now: datetime, texts: Mapping[str, Any]) -> str:
    """Write a date the way people say it."""
    local = dt_util.as_local(value)
    days = (local.date() - now.date()).days
    day = texts["days"].get(str(days)) or local.strftime("%d.%m.%Y")
    return f"{day} {local:%H:%M}"


def _value(hass: HomeAssistant, state: State, texts: Mapping[str, Any]) -> str:
    """Return the state in words, as shown on a dashboard."""
    now = dt_util.now()
    if state.state == STATE_UNKNOWN:
        value = texts["unknown"]
    elif state.attributes.get("device_class") in ("timestamp", "date") and (
        moment := dt_util.parse_datetime(state.state)
    ):
        value = _moment(moment, now, texts)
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


def tidy_numbers(text: str, texts: Mapping[str, Any]) -> str:
    """Write 21.0 as 21, and 0.2 with the decimal mark of the language."""
    text = _ZEROS.sub("", text)
    return _DECIMAL.sub(r"\1,\2", text) if texts["decimal_comma"] else text


def explain_areas(
    hass: HomeAssistant, question: str, speaker_area: str | None, here: str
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
    return f"{question} ({', '.join(notes)})" if notes else question


def by_size(facts: Iterable[Fact]) -> list[Fact]:
    """Largest first. Small models cannot compare, but they can read a list."""

    def size(fact: Fact) -> float:
        # Of a thermostat the measured temperature, which comes before the target
        numbers = _numbers(fact.value)
        return numbers[0][0] if numbers else float("-inf")

    return sorted(facts, key=size, reverse=True)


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
    facts = []
    for state in sorted(hass.states.async_all(), key=lambda s: s.entity_id):
        if state.entity_id in excluded:
            continue
        if state.entity_id not in added and (
            state.domain in _SKIPPED
            or not async_should_expose(hass, "conversation", state.entity_id)
        ):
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
        facts.append(Fact(label, _value(hass, state, texts), kind))
    return list(dict.fromkeys(facts))


def about(question: str, facts: list[Fact], texts: Mapping[str, Any]) -> list[int]:
    """Facts that belong to the topic of a question, whatever they are called."""
    asked = question.lower()
    kinds = {
        kind
        for topic in texts["topics"]
        if any(word in asked for word in topic["words"])
        for kind in topic["kinds"]
    }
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


def _alike(word: str, label: str) -> bool:
    """Compare a word, also as a part of compounds such as Terrassentür."""
    return word in label or any(
        len(part) > 4 and part in word for part in _WORD.findall(label)
    )


def similar(question: str, facts: list[Fact]) -> list[int]:
    """Facts that share words with the question, best first."""
    words = {word.lower() for word in _WORD.findall(question)}
    scores = {
        index: score
        for index, fact in enumerate(facts)
        if (score := sum(_alike(word, fact.label.lower()) for word in words))
    }
    return sorted(scores, key=lambda index: -scores[index])[:MAX_SIMILAR]


def picking(
    question: str, facts: list[Fact], texts: Mapping[str, Any], hints: str = ""
) -> list[str]:
    """Requests to pick values, each with a part of the list. Names only."""
    parts: list[list[str]] = [[]]
    size = 0
    for number, fact in enumerate(facts, 1):
        line = f"{number}: {fact.label}"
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


def picked(
    answers: Iterable[str], question: str, facts: list[Fact], texts: Mapping[str, Any]
) -> list[Fact]:
    """The values the AI picked, and those that look like the question."""
    numbers = [int(n) - 1 for a in answers for n in re.findall(r"\d{1,5}", a)]
    chosen = [n for n in dict.fromkeys(numbers) if 0 <= n < len(facts)][:MAX_PICKED]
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


def answering(
    question: str,
    facts: list[Fact],
    texts: Mapping[str, Any],
    *,
    speaker_area: str | None,
    hints: str,
    now: datetime,
    address: str = "",
) -> str:
    """Request to answer from the values."""
    lines = [
        texts["answer"],
        *(f"- {rule}" for rule in (*texts["rules"], address) if rule),
        "",
    ]
    if hints.strip():
        lines += [f"{texts['hints']}: {hints.strip()}", ""]
    lines += [
        f"{texts['now']}: {texts['weekdays'][now.weekday()]} {now:%d.%m.%Y %H:%M}",
        f"{texts['speaker_area']}: {speaker_area or texts['unknown']}",
        "",
        f"{texts['values']}:",
        *(f"- {fact}" for fact in by_size(facts)),
        *(f"- {line}" for line in extremes(facts, texts)),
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
            "instructions": instructions,
        },
        blocking=True,
        return_response=True,
        context=context,
    )
    data = (result or {}).get("data")
    return " ".join(data.split()) if isinstance(data, str) else ""


def check(
    answer: str, facts: list[Fact], texts: Mapping[str, Any], *sources: str
) -> str:
    """Return the answer, or raise QuestionError if it cannot be trusted."""
    if not answer or "UNKNOWN" in answer.upper():
        raise QuestionError("the values were not enough")
    if any(words in answer.lower() for words in texts["no_idea"]):
        raise QuestionError("the AI did not know")
    if len(answer) > MAX_ANSWER:
        raise QuestionError("the answer was a speech")
    if invented(answer, facts, *sources):
        raise QuestionError("the answer had a number that was made up")
    return tidy_numbers(answer, texts)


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
) -> str:
    """Answer a question about the home. Raises QuestionError."""
    texts = pack["questions"]
    facts = collect(hass, extra, texts, excluded)
    question = explain_areas(hass, question, speaker_area, texts["here"])
    numbers: list[str] = []
    try:
        async with asyncio.timeout(TIMEOUT):
            # No need to pick if the topic already says which values it takes
            requests = (
                []
                if about(question, facts, texts)
                else picking(question, facts, texts, hints)
            )
            for request in requests:
                try:
                    async with asyncio.timeout(PICK_TIMEOUT):
                        numbers.append(
                            await _async_ask(hass, entity_id, context, request)
                        )
                except (HomeAssistantError, TimeoutError) as err:
                    # What looks like the question is often enough
                    _LOGGER.debug("Picking values failed: %s", err)
            chosen = picked(numbers, question, facts, texts)
            if not chosen:
                raise QuestionError("no values that fit")
            now = dt_util.now()
            request = answering(
                question,
                chosen,
                texts,
                speaker_area=speaker_area,
                hints=hints,
                now=now,
                address=address,
            )
            answer = await _async_ask(hass, entity_id, context, request)
    except TimeoutError as err:
        raise QuestionError("no answer in time") from err
    except HomeAssistantError as err:
        raise QuestionError(str(err) or type(err).__name__) from err
    return check(answer, chosen, texts, question, f"{now:%d.%m.%Y %H:%M}")
