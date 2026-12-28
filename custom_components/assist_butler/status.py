"""Answer whether lights are on and shutters are closed, without an AI.

Only from what can be spoken to anyway. Whatever is not clear is left to others.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant, State

from . import covers, rooms
from .dim import short, speaker_area
from .named import find, names_of

# More than that nobody can listen to
_MOST = 5
_OPPOSITE = {"open": "closed", "closed": "open", "on": "off", "off": "on"}


@dataclass(slots=True, frozen=True)
class _Question:
    asked: str
    # "Which ones?" and "is there any?" want a list
    which: bool
    some: bool


def answer(
    hass: HomeAssistant,
    text: str,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> str | None:
    """What to say. None if it is no question about lights or shutters."""
    words = pack["status"]
    nouns = {*pack["cover"]["one"], *pack["cover"]["many"]}
    said = covers.split(text, sorted(nouns, key=len, reverse=True))
    if not said or said[0] not in words["starts"]:
        return None
    if nouns & {*said}:
        return _covers(hass, said, nouns, pack, device_id, excluded)
    return _lights(hass, said, pack, device_id, excluded)


def _covers(
    hass: HomeAssistant,
    said: list[str],
    nouns: set[str],
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str],
) -> str | None:
    words, every = pack["status"], {*pack["cover"]["all"]}
    here = {*pack["cover"]["here"]}
    asked = [key for key in ("open", "closed") if {*said} & {*words[key]}]
    far = bool({*said} & {*words["far"]})
    if len(asked) != 1 and not (far and not asked):
        return None
    question = _question(said, asked[0] if asked else "open", words)
    known = _noise(pack, "open", "closed", "far") | nouns | every | here
    rest = {*said} - known
    everywhere = bool({*said} & every) or question.which or question.some
    found = covers.find(
        hass,
        rest,
        pack,
        device_id,
        excluded,
        everywhere=everywhere and not {*said} & here,
    )
    place = ""
    if not rest and not everywhere and not {*said} & here:
        # Still about the one that was just moved
        if last := covers.last_moved(hass, device_id):
            found = last
        if found and not covers.is_here(hass, found, device_id):
            place = covers.where(hass, found, pack, excluded)
    positions: dict[str, int | None] = {}
    for entity_id in found:
        if state := hass.states.get(entity_id):
            positions[entity_id] = covers.position_of(hass, state)
    if not positions:
        return None
    names = _names(hass, positions, pack, nouns)
    states = {e: _open(p) for e, p in positions.items()}
    details = {
        e: words["partly"].format(percent=p)
        for e, p in positions.items()
        if p is not None and 0 < p < 100
    }
    if far:
        text = _how_far(names, states, details, words)
    else:
        text = _say(question, names, states, details, words)
    return f"{place}: {text}" if place else text


def _open(position: int | None) -> str | None:
    if position is None:
        return None
    return "open" if position else "closed"


def _how_far(
    names: dict[str, str],
    states: dict[str, str | None],
    details: dict[str, str],
    words: Mapping[str, Any],
) -> str:
    texts = {
        e: details.get(e) or words["labels"][state or "missing"]
        for e, state in states.items()
    }
    if len({*texts.values()}) == 1:
        text = next(iter(texts.values()))
        return f"{text[:1].upper()}{text[1:]}."
    return f"{', '.join(f'{names[e]} {text}' for e, text in texts.items())}."


def _lights(
    hass: HomeAssistant,
    said: list[str],
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str],
) -> str | None:
    words, generic = pack["status"], {*pack["named"]["generic"]}
    asked = [key for key in ("on", "off") if {*said} & {*words[key]}]
    if len(asked) != 1:
        return None
    excluded = {*excluded}
    every, here = {*pack["cover"]["all"]}, {*pack["cover"]["here"]}
    known = _noise(pack, "on", "off") | every | here
    rest = [word for word in said if word not in known]
    area = speaker_area(hass, device_id)
    question = _question(said, asked[0], words)
    if generic & {*said}:
        place = [word for word in rest if word not in generic]
        everywhere = bool({*said} & every) or question.which or question.some
        if place:
            areas = rooms.areas(hass, place, pack, area, excluded)
            if len(areas) != 1:
                return None
            lights = rooms.lights(hass, areas, excluded)
        elif everywhere and not {*said} & here:
            lights = rooms.lights(hass, None, excluded)
        else:
            lights = rooms.lights(hass, [area] if area else [], excluded)
        # "Is the light on?" is true if one of them is
        if question.asked == "on" and not {*said} & every:
            question = _Question("on", question.which, some=True)
    else:
        found = find(hass, "".join(rest), pack, excluded, ("light", "fan"))
        lights = [e for e, (_, at) in found.items() if area and at == area] or [*found]
    states = {
        e: state.state if state.state in ("on", "off") else None
        for e in lights
        if (state := hass.states.get(e))
    }
    if not states:
        return None
    return _say(question, _names(hass, states, pack, set()), states, {}, words)


def _question(said: list[str], asked: str, words: Mapping[str, Any]) -> _Question:
    return _Question(asked, said[0] in words["which"], bool({*said} & {*words["some"]}))


def _noise(pack: Mapping[str, Any], *keys: str) -> set[str]:
    """What says nothing about where or which one."""
    words = pack["status"]
    lists = [words[key] for key in ("starts", "which", "some", "skip", *keys)]
    return {word for words in (*lists, pack["named"]["skip"]) for word in words}


def _say(
    question: _Question,
    names: dict[str, str],
    states: dict[str, str | None],
    details: dict[str, str],
    words: Mapping[str, Any],
) -> str:
    """Yes or no, and which ones."""
    asked, labels = question.asked, words["labels"]
    known = {e: state for e, state in states.items() if state}
    missing = [names[e] for e, state in states.items() if not state]
    lost = f"{words['missing'].format(names=_list(missing, words))}" if missing else ""
    if not known:
        return lost
    true = [e for e, state in known.items() if state == asked]
    false = [e for e in known if e not in true]

    def listed(entities: list[str], state: str) -> str:
        full = [
            f"{names[e]} ({details[e].rsplit(' ', 1)[0]})" if e in details else names[e]
            for e in entities
        ]
        label = labels[state]
        return f"{label[:1].upper()}{label[1:]}: {_list(full, words)}."

    if missing:
        # "All" would be a guess
        text = " ".join(
            listed(found, state)
            for found, state in ((true, asked), (false, _OPPOSITE[asked]))
            if found
        )
    elif len(states) == 1 and not question.which:
        entity_id, state = next(iter(known.items()))
        label = details.get(entity_id) or labels[state]
        text = f"{words['yes'] if true else words['no']}, {label}."
    elif question.which or question.some:
        if not true:
            text = words["none"][asked]
        elif question.which:
            text = listed(true, asked)
        else:
            text = f"{words['yes']}. {listed(true, asked)}"
    elif not false:
        text = words["all"].format(answer=words["yes"], state=labels[asked])
        if details and asked == "open":
            text += f" {listed([e for e in true if e in details], asked)}"
    elif not true and not details:
        text = words["all"].format(answer=words["no"], state=labels[_OPPOSITE[asked]])
    else:
        text = f"{words['no']}. {listed(false, _OPPOSITE[asked])}"
    return f"{text} {lost}".strip()


def _list(names: list[str], words: Mapping[str, Any]) -> str:
    if len(names) > _MOST + 1:
        more = words["more"].format(count=len(names) - _MOST)
        return f"{', '.join(names[:_MOST])} {more}"
    return ", ".join(names)


def _names(
    hass: HomeAssistant,
    entities: Iterable[str],
    pack: Mapping[str, Any],
    nouns: set[str],
) -> dict[str, str]:
    """Without the room if they are all in the same one."""
    entities = [*entities]
    if len({names_of(hass, e)[1] for e in entities}) > 1:
        return {e: _state(hass, e).name for e in entities}
    found = {}
    for entity_id in entities:
        name = short(hass, entity_id, pack)
        plain = [word for word in name.split() if word.lower() not in nouns]
        found[entity_id] = " ".join(plain) or name
    return found


def _state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None
    return state
