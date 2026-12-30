"""Lights of one room, of several or of the whole house, without an AI.

"Kitchen light off" is something Home Assistant knows. This is for what it does
not: "office and kitchen lights off", or "hall light on" if there are two halls.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar

from .chatter import alike, normalize
from .dim import Plan, dimmable, lights_in, speaker_area
from .follow import Step
from .named import PERCENT, Named
from .occasions import Occasion


def lights(
    hass: HomeAssistant, areas: Iterable[str] | None, excluded: set[str]
) -> list[str]:
    """All lights there, or everywhere. No groups, they would count twice."""
    if areas is None:
        found = [
            state.entity_id
            for state in hass.states.async_all("light")
            if state.state in ("on", "off")
            and state.entity_id not in excluded
            and async_should_expose(hass, "conversation", state.entity_id)
        ]
    else:
        found = [e for area_id in areas for e in lights_in(hass, area_id, excluded)]
    known = {*found}
    return [
        e
        for e in found
        if (state := hass.states.get(e))
        and not known & {*(state.attributes.get("entity_id") or ())}
    ]


def areas(
    hass: HomeAssistant,
    words: Iterable[str],
    pack: Mapping[str, Any],
    here: str | None,
    excluded: set[str],
) -> list[str]:
    """Areas with lights that are called like that. More than one: not clear."""
    skip = pack["named"]["skip"]
    heard = "".join(word for word in words if word not in skip)
    if len(heard) < 3:
        return []
    exact, begins = [], []
    known: dict[str, list[str]] = {}
    for area in ar.async_get(hass).async_list_areas():
        names = [
            "".join(w for w in normalize(name).split() if w not in skip)
            for name in (area.name, *area.aliases)
        ]
        for name in names:
            known.setdefault(name, []).append(area.id)
        # "Küchenlicht" has one letter more than "Küche"
        if heard in names or heard.removesuffix("n") in names:
            exact.append(area.id)
        elif any(name.startswith(heard) for name in names):
            begins.append(area.id)
    if not exact and not begins and (meant := alike(heard, known)):
        exact = known[meant]
    found = [a for a in exact or begins if lights_in(hass, a, excluded)]
    return [here] if here in found else found


def understand(
    hass: HomeAssistant,
    text: str,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> Plan | None:
    """What to do. None if it is about something else."""
    named, words = pack["named"], pack["rooms"]
    generic, percent = named["generic"], PERCENT.search(text)
    said = []
    for word in normalize(PERCENT.sub(" ", text)).split():
        # "Bürolicht"
        end = next((g for g in generic if word != g and word.endswith(g)), None)
        said += [word.removesuffix(end), end] if end else [word]
    on = bool({*said} & {*named["on"]})
    off = bool({*said} & {*named["off"]})
    light = bool({*said} & {*generic})
    if on + off + bool(percent) != 1 or (percent and not light):
        return None
    if percent and int(percent[1]) > 100:
        return None
    ignored = {*named["on"], *named["off"], *named["skip"], *generic, *words["skip"]}
    parts: list[list[str]] = [[]]
    for word in said:
        if word in pack["dim"]["and"]:
            parts.append([])
        elif word not in ignored:
            parts[-1].append(word)
    parts = [part for part in parts if part]
    excluded = {*excluded}
    here = speaker_area(hass, device_id)
    if not parts:
        return None
    if light and len(parts) == 1 and " ".join(parts[0]) in words["house"]:
        found = lights(hass, None, excluded)
    else:
        places: list[str] = []
        for part in parts:
            matches = areas(hass, part, pack, here, excluded)
            if len(matches) > 1 and len(parts) == 1 and light:
                return _ask(hass, matches, percent and percent[1], on, pack)
            if len(matches) != 1:
                return None
            places += matches
        found = lights(hass, dict.fromkeys(places), excluded)
    if percent:
        found = [e for e in found if dimmable(hass, e)]
        burning = [e for e in found if hass.states.is_state(e, "on")]
        value = int(percent[1])
        step = Step(burning or found, "set" if value else "off", value)
        return Plan(True, step=step) if found else None
    if not found:
        return None
    state = "on" if on else "off"
    if todo := [e for e in found if not hass.states.is_state(e, state)]:
        return Plan(True, step=Step(todo, state))
    return Plan(True, say=Occasion(f"light_already_{state}"))


def _ask(
    hass: HomeAssistant,
    matches: list[str],
    percent: str | None,
    on: bool,
    pack: Mapping[str, Any],
) -> Plan:
    """There are several halls."""
    registry, words = ar.async_get(hass), pack["rooms"]
    found = [area for a in matches if (area := registry.async_get_area(a))]
    if percent:
        pattern = words["percent"].replace("{percent}", percent)
    else:
        pattern = words["command"][0 if on else 1]
    choice = {area.name: area.id for area in found}
    return Plan(True, named=Named(None, choice, pattern, room=True))
