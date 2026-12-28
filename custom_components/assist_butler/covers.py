"""Shutters and blinds without an AI: "Rollladen Büro schließen"."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import logging
from time import monotonic
from typing import Any

from homeassistant.components.cover import CoverEntityFeature
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util.hass_dict import HassKey

from .chatter import alike, normalize
from .named import PERCENT, names_of, short_name
from .occasions import Occasion
from .readable import SENSITIVE_COVERS, secures

_LOGGER = logging.getLogger(__name__)

# That much open still counts as closed, for the slits
_NEARLY_CLOSED = 20
# Some only report back when they have arrived
_PATIENCE = 3
# While they move, many still report where they were. When we sent them where
_MOVING: HassKey[dict[str, tuple[float, int]]] = HassKey("assist_butler_moving")
_MOVES_FOR = 90
# What "the shutter" means for a voice device: the ones it has just moved
_LAST: HassKey[dict[str, tuple[float, list[str]]]] = HassKey("assist_butler_covers")
_REMEMBER = 180
# "A bit up"
_STEP = 25
_SERVICES = {100: "open_cover", 0: "close_cover"}


@dataclass(slots=True, frozen=True)
class Wish:
    """Which ones, and how far open they should be."""

    entities: list[str]
    position: int
    # "To 100 percent" is a position, "up" is not
    exact: bool = False
    # Stay where they are
    stop: bool = False


@dataclass(slots=True, frozen=True)
class _Cover:
    entity_id: str
    name: set[str]
    area_id: str | None
    area: set[str]


def _covers(
    hass: HomeAssistant, pack: Mapping[str, Any], excluded: Iterable[str]
) -> list[_Cover]:
    """All that may be moved, never gates or garage doors."""
    ignored = {*pack["cover"]["one"], *pack["cover"]["many"], *pack["named"]["skip"]}
    excluded, found = set(excluded), []
    for state in hass.states.async_all("cover"):
        entity_id = state.entity_id
        if (
            entity_id in excluded
            or not async_should_expose(hass, "conversation", entity_id)
            or state.attributes.get("device_class") in SENSITIVE_COVERS
            or secures(hass, state, er.async_get(hass).async_get(entity_id))
        ):
            continue
        names, area_id = names_of(hass, entity_id)
        area = ar.async_get(hass).async_get_area(area_id) if area_id else None
        places = (area.name, *area.aliases) if area else ()
        found.append(
            _Cover(
                entity_id,
                {w for name in names for w in normalize(name).split()} - ignored,
                area_id,
                {w for name in places for w in normalize(name).split()} - ignored,
            )
        )
    return found


def _here(hass: HomeAssistant, device_id: str | None) -> str | None:
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    return device.area_id if device else None


def split(text: str, nouns: list[str]) -> list[str]:
    """ "Rollladenküche" is what speech-to-text makes of two words."""
    words = []
    for word in normalize(text).split():
        # "Shutters" is a word of its own, not "shutter" and "s"
        noun = next(
            (n for n in nouns if word not in nouns and word.startswith(n)), None
        )
        words += [noun, word.removeprefix(noun)] if noun else [word]
    return words


def understand(
    hass: HomeAssistant,
    text: str,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> Wish | None:
    """What to do. None if it is about something else, or not clear."""
    words = pack["cover"]
    nouns = sorted((*words["one"], *words["many"]), key=len, reverse=True)
    percent = PERCENT.search(text)
    said = split(PERCENT.sub(" ", text), nouns)
    if not set(said) & set(nouns):
        return None
    ways = {way: set(said) & set(words[way]) for way in ("open", "close", "half")}
    done = {*nouns, *words["skip"], *pack["named"]["skip"], *words["all"]}
    known = done.union(*ways.values(), words["both"], words["stop"])
    little = not percent and bool(set(said) & set(words["little"]))
    if little:
        known |= {*words["little"]}
    stop = set(said) & set(words["stop"])
    if percent or any(ways.values()):
        # "Halt" is also just a filler
        if stop - {*pack["fillers"]}:
            return None
        stop = set()
    if stop:
        # "Halte den Rollladen an"
        known |= {*pack["named"]["on"]}
        position, exact = 0, False
    elif percent or ways["half"]:
        position, exact = int(percent[1]) if percent else 50, True
    else:
        # "Auf" is also just a preposition
        opens = ways["open"] - ({*words["both"]} if ways["close"] else set())
        if bool(opens) == bool(ways["close"]):
            return None
        position, exact = 100 if opens else 0, False
    if position > 100:
        return None
    rest = {w for w in said if w not in known}
    here = _here(hass, device_id)
    entities = _find(
        _covers(hass, pack, excluded),
        rest - {*words["here"]},
        here,
        everywhere=bool(set(said) & set(words["all"]))
        and not rest & set(words["here"]),
    )
    if not rest and not set(said) & set(words["all"]):
        entities = last_moved(hass, device_id) or entities
    if stop:
        if not rest and (going := _going(hass)):
            # Whoever says "stop" means the one that moves, wherever it is
            entities = going
        return Wish(entities, 0, stop=True) if entities else None
    if little and not exact:
        now = [
            p
            for e in entities
            if (state := hass.states.get(e))
            and (p := position_of(hass, state)) is not None
        ]
        if not now:
            return None
        middle = round(sum(now) / len(now))
        position = max(0, min(100, middle + (_STEP if position else -_STEP)))
        exact = True
    if exact:
        entities = [
            e
            for e in entities
            if (state := hass.states.get(e))
            and state.attributes.get("supported_features", 0)
            & CoverEntityFeature.SET_POSITION
        ]
    return Wish(entities, position, exact) if entities else None


def _find(
    covers: list[_Cover], rest: set[str], here: str | None, everywhere: bool
) -> list[str]:
    """Those with all these words in their name or area."""
    if not rest:
        return [
            c.entity_id for c in covers if everywhere or (here and c.area_id == here)
        ]
    # Speech-to-text has its own idea of how to write names
    known = {word for c in covers for word in c.name | c.area}
    rest = {w if w in known else alike(w, known) or w for w in rest}
    found = [c for c in covers if rest <= c.name | c.area]
    if near := [c for c in found if here and c.area_id == here]:
        found = near
    elif len({c.area_id for c in found}) > 1:
        # Two offices, and nobody said which one
        return []
    if any(rest - c.area for c in found):
        # "Left" is not "middle left", if there is both
        spare = {c.entity_id: len(c.name - c.area - rest) for c in found}
        found = [c for c in found if spare[c.entity_id] == min(spare.values())]
    return [c.entity_id for c in found]


def find(
    hass: HomeAssistant,
    words: set[str],
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
    *,
    everywhere: bool = False,
) -> list[str]:
    """Those that are called like that, here, or everywhere."""
    here = _here(hass, device_id)
    return _find(_covers(hass, pack, excluded), words, here, everywhere)


def position_of(hass: HomeAssistant, state: State) -> int | None:
    """How far open it is or will be. None if it does not answer."""
    if state.state not in ("open", "closed", "opening", "closing"):
        return None
    position = _heading(hass, state)
    if position is None:
        position = _position(state)
    return (0 if state.state == "closed" else 100) if position is None else position


async def async_stop(hass: HomeAssistant, wish: Wish, context: Context) -> bool:
    """Leave them where they are. False if it did not work."""
    moving = hass.data.get(_MOVING, {})
    for entity_id in wish.entities:
        moving.pop(entity_id, None)
    try:
        await hass.services.async_call(
            "cover",
            "stop_cover",
            {"entity_id": wish.entities},
            blocking=True,
            context=context,
        )
    except Exception as err:
        _LOGGER.warning("%s did not stop: %s", ", ".join(wish.entities), err)
        return False
    return True


def _position(state: State) -> int | None:
    position = state.attributes.get("current_position")
    return None if position is None else round(position)


def _heading(hass: HomeAssistant, state: State) -> int | None:
    """Where it will be soon. None if it is not on its way."""
    moving = hass.data.get(_MOVING, {})
    if sent := moving.get(state.entity_id):
        since, position = sent
        arrived = _position(state)
        if arrived is None:
            arrived = {"open": 100, "closed": 0}.get(state.state)
        if monotonic() - since < _MOVES_FOR and arrived != position:
            return position
        del moving[state.entity_id]
    return {"opening": 100, "closing": 0}.get(state.state)


def remember(hass: HomeAssistant, device_id: str | None, entities: list[str]) -> None:
    """ "Open the shutter" is about these now, wherever they are."""
    if device_id:
        hass.data.setdefault(_LAST, {})[device_id] = (monotonic(), entities)


def last_moved(hass: HomeAssistant, device_id: str | None) -> list[str]:
    """What was moved from there a moment ago."""
    since, entities = hass.data.get(_LAST, {}).get(device_id or "", (0.0, []))
    if not entities or monotonic() - since > _REMEMBER:
        return []
    return [e for e in entities if hass.states.get(e)]


def where(
    hass: HomeAssistant,
    entities: list[str],
    pack: Mapping[str, Any],
    excluded: Iterable[str] = (),
) -> str:
    """What to call them: the room, and which ones if there are more. Or ""."""
    every = _covers(hass, pack, excluded)
    areas = {c.area_id for c in every if c.entity_id in entities}
    if len(areas) != 1 or (area_id := next(iter(areas))) is None:
        return ""
    if (area := ar.async_get(hass).async_get_area(area_id)) is None:
        return ""
    there = [c for c in every if c.area_id == area_id]
    if len(there) == len(entities) or len(entities) > 1:
        return area.name
    nouns = {*pack["cover"]["one"], *pack["cover"]["many"]}
    rooms = [area.name, *area.aliases]
    name = short_name(names_of(hass, entities[0])[0], rooms, pack)
    which = " ".join(w for w in name.split() if normalize(w) not in nouns)
    return f"{area.name} {which}".strip()


def is_here(hass: HomeAssistant, entities: list[str], device_id: str | None) -> bool:
    """Whether all of them are where the speaker is."""
    here = _here(hass, device_id)
    return here is not None and {names_of(hass, e)[1] for e in entities} == {here}


def _going(hass: HomeAssistant) -> list[str]:
    """Those we have sent somewhere, and that have not arrived."""
    return [
        entity_id
        for entity_id in [*hass.data.get(_MOVING, {})]
        if (state := hass.states.get(entity_id))
        and _heading(hass, state) is not None
        and state.state != "unavailable"
    ]


def stopping(
    hass: HomeAssistant, text: str, pack: Mapping[str, Any], device_id: str | None
) -> Wish | None:
    """A mere "stop" is about the shutter that was sent off from there."""
    said = {*normalize(text).split()} - {*pack["hush"]["polite"]}
    stop = {*pack["cover"]["stop"]}
    # "Halt an"
    if not said & stop or said - stop - {*pack["named"]["on"]}:
        return None
    going = {*_going(hass)} & {*last_moved(hass, device_id)}
    return Wish(sorted(going), 0, stop=True) if going else None


def _is_there(hass: HomeAssistant, state: State, wish: Wish) -> bool:
    """Whether nothing would move. If in doubt it would."""
    if state.attributes.get("assumed_state") or _heading(hass, state) not in (
        None,
        wish.position,
    ):
        return False
    position = _position(state)
    if not wish.exact and wish.position == 0:
        return state.state == "closed" and position in (None, 0)
    return state.state in ("open", "closed") and position == wish.position


async def async_move(hass: HomeAssistant, wish: Wish, context: Context) -> Occasion:
    """Do it and return what to say."""
    states = [state for e in wish.entities if (state := hass.states.get(e))]
    reachable = [state for state in states if state.state != "unavailable"]
    if not reachable:
        return Occasion("failed")
    values = _values(hass, wish)
    todo = [state.entity_id for state in reachable if not _is_there(hass, state, wish)]
    if todo:
        service = "set_cover_position" if wish.exact else _SERVICES[wish.position]
        data: dict[str, Any] = {"entity_id": todo}
        if wish.exact:
            data["position"] = wish.position
        task = hass.async_create_task(
            hass.services.async_call(
                "cover", service, data, blocking=True, context=context
            )
        )
        moving = hass.data.setdefault(_MOVING, {})
        moving.update(dict.fromkeys(todo, (monotonic(), wish.position)))
        done, _ = await asyncio.wait({task}, timeout=_PATIENCE)
        if done and (err := task.exception()):
            _LOGGER.warning("%s did not move: %s", ", ".join(todo), err)
            for entity_id in todo:
                moving.pop(entity_id, None)
            return Occasion("failed" if len(todo) == 1 else "partly_failed")
    if len(reachable) < len(wish.entities):
        # One of them does not answer, so do not pretend
        return Occasion("partly_failed")
    if wish.exact:
        return Occasion("cover_position" if todo else "already_set", values)
    if wish.position:
        return Occasion("cover_open" if todo else "already_open", values)
    return Occasion("cover_close" if todo else "already_closed", values)


def _values(hass: HomeAssistant, wish: Wish) -> dict[str, str]:
    values = {"position": str(wish.position)} if wish.exact else {}
    areas = {names_of(hass, e)[1] for e in wish.entities}
    area = (
        ar.async_get(hass).async_get_area(area_id)
        if len(areas) == 1 and (area_id := next(iter(areas)))
        else None
    )
    if area:
        values["area"] = area.name
    if len(wish.entities) == 1 and (state := hass.states.get(wish.entities[0])):
        values["name"] = state.name
    return values


def _is_closed(hass: HomeAssistant, state: State) -> bool:
    """Whether it is dark behind it, or will be in a moment."""
    position = _heading(hass, state)
    if position is None:
        position = _position(state)
    return state.state == "closed" if position is None else position <= _NEARLY_CLOSED


def closed_here(
    hass: HomeAssistant,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> list[str]:
    """What keeps the daylight out of the room of the speaker."""
    sun = hass.states.get("sun.sun")
    here = _here(hass, device_id)
    if here is None or (sun and sun.state == "below_horizon"):
        return []
    return [
        cover.entity_id
        for cover in _covers(hass, pack, excluded)
        if cover.area_id == here
        and (state := hass.states.get(cover.entity_id))
        and state.state in ("open", "closed", "opening", "closing")
        and _is_closed(hass, state)
    ]
