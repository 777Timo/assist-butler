"""Find the device in what speech-to-text made of its name.

"Desklampoffice on" is the desk lamp in the office, and "desk lamp on" is the one
in the room of the speaker. No AI and no guessing: only if there is just one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .chatter import closest, normalize

DOMAINS = ("light", "switch", "fan")
PERCENT = re.compile(r"\b(\d{1,3})\s*(?:%|percent\b|prozent\b)", re.IGNORECASE)
_SHORTEST = 5


@dataclass(slots=True, frozen=True)
class Named:
    """The command with the proper name, or the devices it may be about."""

    command: str | None
    # By name: the area. Only if the area decides
    choice: dict[str, str] = field(default_factory=dict)
    # The command without the name
    pattern: str = ""
    # Whether it is about all lights there. "Light office" may also be a single lamp
    room: bool = False


def short_name(
    names: Iterable[str], rooms: Iterable[str], pack: Mapping[str, Any]
) -> str:
    """The best name to say, without the room: everybody is there.

    Aliases are there to be spoken, "Hexagon_Light" is not. "Light" alone is no
    name if there is a better one.
    """
    skip, generic = pack["named"]["skip"], pack["named"]["generic"]
    known = []
    for name in names:
        short = " ".join(name.replace("_", " ").split())
        for room in sorted(rooms, key=len, reverse=True):
            short = re.sub(rf"(?<!\w){re.escape(room)}(?!\w)", " ", short, flags=re.I)
        parts = [part for part in short.split() if normalize(part)]
        while parts and normalize(parts[-1]) in skip:
            parts.pop()
        if parts:
            vague = {normalize(part) for part in parts} <= {*generic}
            odd = bool(re.search(r"[_()\[\]]", name))
            known.append((vague, odd, len(parts), " ".join(parts)))
    # The first one wins if there is nothing to choose between
    return min(known, key=lambda k: k[:3])[3] if known else next(iter(names), "")


def once_more(text: str, pack: Mapping[str, Any]) -> str | None:
    """The sentence without "again", which Home Assistant does not know.

    None if there is no such word, or if nothing says what it is about: "off again"
    may be anything.
    """
    again = "|".join(re.escape(word) for word in pack["again"])
    plain, found = re.subn(rf"\b(?:{again})\b", " ", text, flags=re.IGNORECASE)
    words = pack["named"]
    vague = {*pack["follow"]["fillers"], *words["skip"]} - {*words["generic"]}
    vague |= {*words["on"], *words["off"]}
    if not found or not set(normalize(PERCENT.sub(" ", plain)).split()) - vague:
        return None
    return " ".join(plain.split())


def names_of(hass: HomeAssistant, entity_id: str) -> tuple[list[str], str | None]:
    """All names of an entity, and its area."""
    state = hass.states.get(entity_id)
    names = [state.name] if state else []
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None:
        return names, None
    # Newer versions have a mark for "the usual name" among the aliases
    names += [alias for alias in entry.aliases if isinstance(alias, str)]
    area_id = entry.area_id
    if area_id is None and entry.device_id:
        device = dr.async_get(hass).async_get(entry.device_id)
        area_id = device.area_id if device else None
    return names, area_id


def find(
    hass: HomeAssistant,
    heard: str,
    pack: Mapping[str, Any],
    excluded: Iterable[str],
    domains: Iterable[str],
) -> dict[str, tuple[str, str | None]]:
    """Devices with that name, or with one that begins like it: name and area."""
    words = pack["named"]
    generic = words["generic"]
    if len(heard) < _SHORTEST or heard in generic:
        return {}
    exact: dict[str, tuple[str, str | None]] = {}
    begins: dict[str, tuple[str, str | None]] = {}
    excluded = set(excluded)
    for state in hass.states.async_all(tuple(domains)):
        entity_id = state.entity_id
        if entity_id in excluded or not async_should_expose(
            hass, "conversation", entity_id
        ):
            continue
        names, area_id = names_of(hass, entity_id)
        for name in names:
            parts = [w for w in normalize(name).split() if w not in words["skip"]]
            if heard == "".join(parts):
                exact.setdefault(entity_id, (name, area_id))
            # "Light office" is about all of them, not about "light office ceiling"
            elif (
                parts
                and parts[0] not in generic
                and heard in {"".join(parts[:n]) for n in range(1, len(parts))}
            ):
                begins.setdefault(entity_id, (name, area_id))
    return exact or begins


def complete(
    hass: HomeAssistant,
    text: str,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> Named | None:
    """Which device is meant. None if it is about something else."""
    words = pack["named"]
    said = normalize(text).split()
    on = any(word in words["on"] for word in said)
    off = any(word in words["off"] for word in said)
    percent = PERCENT.search(text)
    if on + off + bool(percent) != 1:
        return None
    if percent:
        if int(percent[1]) > 100:
            return None
        pattern = words["percent"].replace("{percent}", percent[1])
        said = normalize(PERCENT.sub(" ", text)).split()
    else:
        pattern = words["command"][0 if on else 1]
    ignored = {*words["on"], *words["off"], *words["skip"]}
    heard = "".join(word for word in said if word not in ignored)
    found = find(hass, heard, pack, excluded, ("light",) if percent else DOMAINS)
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    here = [
        name for name, area_id in found.values() if device and area_id == device.area_id
    ]
    if len(here) != 1:
        here = [name for name, _ in found.values()] if len(found) == 1 else []
    if here:
        return Named(pattern.format(name=here[0]))
    areas = [area_id for _, area_id in found.values() if area_id]
    if len(found) > 1 and len(set(areas)) == len(found):
        return Named(
            None, {name: area for name, area in found.values() if area}, pattern
        )
    return None


def choose(
    hass: HomeAssistant,
    named: Named,
    answer: str,
    pack: Mapping[str, Any],
    *,
    guess: bool = False,
) -> str | None:
    """The command for the area somebody answered with. None if that is not clear."""
    words = pack["named"]
    said = [w for w in normalize(answer).split() if w not in words["skip"]]
    place = "".join(said)
    if not place:
        return None
    areas = ar.async_get(hass)
    exact, begins, parts = [], [], []
    names: dict[str, list[str]] = {}
    for name, area_id in named.choice.items():
        if (area := areas.async_get_area(area_id)) is None:
            continue
        known = [
            "".join(w for w in normalize(n).split() if w not in words["skip"])
            for n in (area.name, *area.aliases)
        ]
        names[name] = known
        if place in known:
            exact.append(name)
        elif len(place) > 2 and any(n.startswith(place) for n in known):
            begins.append(name)
        elif len(place) > 2 and any(
            place in normalize(n).split() for n in (area.name, *area.aliases)
        ):
            parts.append(name)
    # "Tom" is enough for "Tom's office", if it is the only one
    found = exact or begins or parts
    if not found and guess and (alike := closest(" ".join(said), names)):
        found = [alike]
    return named.pattern.format(name=found[0]) if len(found) == 1 else None
