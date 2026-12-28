"""Brighter, darker and percent: for one light, or for the room.

"Desk lamp darker" is about that one. "Lights darker" is about all in the room that
are on. Just "darker" asks which one, unless there is only one to choose from, or
one was switched just before: that is up to `follow`. Needs no AI.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import random
import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.light import brightness_supported
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr

from .chatter import closest, normalize, once
from .follow import Step, at_limit
from .named import DOMAINS, PERCENT, Named, find, names_of, short_name
from .occasions import Occasion

_KINDS = {
    "too_bright": "darker",
    "too_dark": "brighter",
    "brighter": "brighter",
    "darker": "darker",
}
# More names than that are hard to listen to
_MOST_NAMES = 3


@dataclass(slots=True, frozen=True)
class Plan:
    """What to do at once, or what to say or ask instead."""

    # A light or "the lights" were named, so it is not about the last one
    addressed: bool
    step: Step | None = None
    say: Occasion | None = None
    # The device exists in several rooms
    named: Named | None = None
    # To choose from after a question, and what "yes" means
    lights: list[str] = field(default_factory=list)
    agreed: list[str] = field(default_factory=list)
    action: str = ""
    percent: int = 0


@dataclass(slots=True, frozen=True)
class _Wish:
    action: str
    percent: int
    # Said about the light without a name
    room: bool
    rest: str
    # How it would be said with a name
    pattern: str
    complaint: bool = False


def _read(text: str, pack: Mapping[str, Any]) -> _Wish | None:
    """Take a sentence apart."""
    words, follow = pack["named"], pack["follow"]
    ignored = {*follow["fillers"], *words["skip"]} - {*words["generic"]}

    def rest(said: Iterable[str]) -> str:
        left = [word for word in said if word not in ignored]
        # "The lights" is no name, but "ceiling lamp" is
        return "" if {*left} <= {*words["generic"]} else " ".join(left)

    if percent := PERCENT.search(text):
        value = int(percent[1])
        said = normalize(PERCENT.sub(" ", text)).split()
        room = any(word in words["generic"] for word in said)
        if value > 100 or not (room or rest(said)):
            return None
        pattern = words["percent"].replace("{percent}", percent[1])
        return _Wish("set", value, room, rest(said), pattern)
    said = normalize(text).split()
    fillers = {*follow["fillers"]} - {*words["generic"]}
    clean = once(" ".join(word for word in said if word not in fillers))
    for kind, action in _KINDS.items():
        phrases = follow["wishes"][kind]
        for phrase in sorted(phrases, key=len, reverse=True):
            found = re.fullmatch(rf"(.*?)\b{re.escape(phrase)}\b(.*)", clean)
            if found and not (found[1].strip() and found[2].strip()):
                others = (found[1] + found[2]).split()
                name = rest(others)
                # "More light" is not yet about the lamps
                room = any(word in words["generic"] for word in others)
                pattern = f"{{name}} {phrases[0]}"
                complaint = kind.startswith("too")
                return _Wish(action, 0, room, name, pattern, complaint)
    return None


def wants_more(text: str, pack: Mapping[str, Any]) -> bool:
    """Whether it should be brighter here, no matter how."""
    wish = _read(text, pack)
    return (
        wish is not None
        and wish.action == "brighter"
        and not wish.rest
        and (wish.complaint or not wish.room)
    )


def speaker_area(hass: HomeAssistant, device_id: str | None) -> str | None:
    """Where somebody is."""
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    return device.area_id if device else None


def lights_in(hass: HomeAssistant, area_id: str, excluded: set[str]) -> list[str]:
    """What is there to be switched in an area."""
    return [
        state.entity_id
        for state in hass.states.async_all("light")
        if state.state in ("on", "off")
        and state.entity_id not in excluded
        and async_should_expose(hass, "conversation", state.entity_id)
        and names_of(hass, state.entity_id)[1] == area_id
    ]


def dimmable(hass: HomeAssistant, entity_id: str) -> bool:
    state = hass.states.get(entity_id)
    modes = state.attributes.get("supported_color_modes") if state else None
    return entity_id.startswith("light.") and brightness_supported(modes)


def _is_on(hass: HomeAssistant, entity_id: str) -> bool:
    return (state := hass.states.get(entity_id)) is not None and state.state == "on"


def _area(hass: HomeAssistant, heard: str, pack: Mapping[str, Any]) -> str | None:
    """The area that was named."""
    skip = pack["named"]["skip"]
    generic = pack["named"]["generic"]
    heard = "".join(word for word in heard.split() if word not in generic)
    for area in ar.async_get(hass).async_list_areas():
        for name in (area.name, *area.aliases):
            if heard == "".join(w for w in normalize(name).split() if w not in skip):
                return area.id
    return None


def short(hass: HomeAssistant, entity_id: str, pack: Mapping[str, Any]) -> str:
    names, area_id = names_of(hass, entity_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    rooms = [area.name, *area.aliases] if area else []
    # The usual name comes first in the list, but aliases are meant for this
    return short_name([*names[1:], *names[:1]] or [entity_id], rooms, pack)


def _step(hass: HomeAssistant, lights: list[str], action: str, percent: int) -> Step:
    """Making a light brighter that is off means to turn it on."""
    if action == "brighter" and not any(_is_on(hass, e) for e in lights):
        action = "on"
    elif action == "set" and not percent:
        action = "off"
    return Step(lights, action, percent)


def understand(
    hass: HomeAssistant,
    text: str,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> Plan | None:
    """What to do. None if it is about something else."""
    if (wish := _read(text, pack)) is None:
        return None
    excluded = set(excluded)
    here = speaker_area(hass, device_id)
    if not wish.rest:
        return _room(hass, wish, here, excluded, pack) if here else None
    if area_id := _area(hass, wish.rest, pack):
        return _room(hass, wish, area_id, excluded, pack, named=True)
    found = find(hass, wish.rest.replace(" ", ""), pack, excluded, DOMAINS)
    if not found:
        return None
    near = [e for e, (_, area_id) in found.items() if here and area_id == here]
    if len(near) == 1 or len(found) == 1:
        return _one(hass, wish, (near or list(found))[0], excluded, pack)
    if near:
        lights = [e for e in near if dimmable(hass, e)]
        return _ask_which(hass, wish, lights, pack, addressed=True) if lights else None
    areas = [area_id for _, area_id in found.values() if area_id]
    if len(set(areas)) < len(found):
        return None
    choice = {name: area_id for name, area_id in found.values() if area_id}
    return Plan(True, named=Named(None, choice, wish.pattern))


def _one(
    hass: HomeAssistant,
    wish: _Wish,
    entity_id: str,
    excluded: set[str],
    pack: Mapping[str, Any],
) -> Plan:
    """The one that was named, or another one if that cannot be dimmed."""
    name = short(hass, entity_id, pack)
    if dimmable(hass, entity_id):
        if wish.action == "darker" and not _is_on(hass, entity_id):
            return Plan(True, say=Occasion("light_already_off", {"name": name}))
        return Plan(True, step=_step(hass, [entity_id], wish.action, wish.percent))
    area_id = names_of(hass, entity_id)[1]
    others = [
        e
        for e in (lights_in(hass, area_id, excluded) if area_id else [])
        if dimmable(hass, e) and (wish.action != "darker" or _is_on(hass, e))
    ]
    if not others:
        return Plan(True, say=Occasion("cannot_dim", {"name": name}))
    # Rather one that is on already
    other = next((e for e in others if _is_on(hass, e)), _main(hass, others, pack))
    values = {"name": name, "other": short(hass, other, pack)}
    return Plan(
        True,
        say=Occasion("ask_other", values),
        lights=others,
        agreed=[other],
        action=wish.action,
        percent=wish.percent,
    )


def _main(hass: HomeAssistant, lights: list[str], pack: Mapping[str, Any]) -> str:
    """The light somebody most likely wants: the one at the ceiling."""
    return next(
        (
            e
            for e in lights
            if any(
                word in normalize(short(hass, e, pack)) for word in pack["dim"]["main"]
            )
        ),
        lights[0],
    )


def _room(
    hass: HomeAssistant,
    wish: _Wish,
    area_id: str,
    excluded: set[str],
    pack: Mapping[str, Any],
    named: bool = False,
) -> Plan | None:
    """The lights of a room."""
    addressed = named or (wish.room and not wish.complaint)
    every = lights_in(hass, area_id, excluded)
    lights = [e for e in every if dimmable(hass, e)]
    on = [e for e in lights if _is_on(hass, e)]
    if wish.action == "set":
        lights = on or lights
        step = _step(hass, lights, "set", wish.percent)
        return Plan(addressed, step=step) if lights else None
    if on:
        # Whoever says "brighter" does not mean one that is as bright as it gets
        on = [e for e in on if not at_limit(hass.states.get(e), wish.action)] or on
        if addressed or len(on) == 1:
            return Plan(addressed, step=Step(on, wish.action))
        return _ask_which(hass, wish, on, pack)
    if wish.action == "brighter":
        if not lights:
            return None
        light = _main(hass, lights, pack)
        return Plan(
            addressed,
            say=Occasion("ask_turn_on", {"name": short(hass, light, pack)}),
            lights=lights,
            agreed=[light],
            action=wish.action,
        )
    # Too bright without any light: that is the sun
    if wish.complaint or not every:
        return None
    if other := [short(hass, e, pack) for e in every if _is_on(hass, e)]:
        names = ", ".join(other[:_MOST_NAMES])
        return Plan(addressed, say=Occasion("cannot_dim", {"name": names}))
    return Plan(addressed, say=Occasion("nothing_on"))


def _ask_which(
    hass: HomeAssistant,
    wish: _Wish,
    lights: list[str],
    pack: Mapping[str, Any],
    addressed: bool = False,
) -> Plan:
    names = ", ".join(short(hass, e, pack) for e in lights)
    few = len(lights) <= _MOST_NAMES
    return Plan(
        addressed,
        say=Occasion("ask_which", {"names": names})
        if few
        else Occasion("ask_which_many"),
        lights=lights,
        agreed=lights,
        action=wish.action,
        percent=wish.percent,
    )


def answer(
    hass: HomeAssistant,
    plan: Plan,
    text: str,
    agrees: bool | None,
    pack: Mapping[str, Any],
    *,
    guess: bool = False,
) -> Step | None:
    """What was chosen. None if that is not clear.

    With "guess" also what only sounds like one of the answers.
    """
    words = pack["dim"]
    action, percent = plan.action, plan.percent
    # "All of them to 30 percent"
    if (number := PERCENT.search(text)) and int(number[1]) <= 100:
        action, percent = "set", int(number[1])
        text = PERCENT.sub(" ", text)
        agrees = agrees or not normalize(text) or None
    fillers = {*pack["follow"]["fillers"], *pack["named"]["skip"]}
    said = " ".join(w for w in normalize(text).split() if w not in fillers)
    if said in words["all"]:
        lights = plan.lights
    elif said in words["any"]:
        lights = [random.choice(plan.lights)]
    elif agrees is False:
        # Only now: "I don't care" is a no elsewhere, but here it is an answer
        return None
    elif agrees:
        lights = plan.agreed
    else:
        lights = _chosen(hass, plan.lights, text, pack)
        if not lights and guess:
            lights = _sounds_like(hass, plan.lights, said, pack)
    return _step(hass, lights, action, percent) if lights else None


def _sounds_like(
    hass: HomeAssistant, lights: list[str], said: str, pack: Mapping[str, Any]
) -> list[str]:
    """What speech-to-text may have made of an answer."""
    words, named = pack["dim"], pack["named"]
    if said in words["all_heard"]:
        return lights
    # "Lamp off" is a command
    if {*named["on"], *named["off"]} & set(said.split()):
        return []
    known: dict[str, list[str]] = {}
    for light in lights:
        called = normalize(short(hass, light, pack))
        known[light] = [
            called,
            *(w for w in called.split() if w not in named["generic"]),
        ]
    chosen = closest(said, {**known, "all": words["all"], "any": words["any"]})
    if chosen == "all":
        return lights
    if chosen == "any":
        return [random.choice(lights)]
    return [chosen] if chosen else []


def _chosen(
    hass: HomeAssistant, lights: list[str], text: str, pack: Mapping[str, Any]
) -> list[str]:
    """The lights by name, also two of them. Nothing if one is not clear."""
    skip = pack["named"]["skip"]
    parts = [[]]
    for word in normalize(text).split():
        if word in pack["dim"]["and"]:
            parts.append([])
        elif word not in skip:
            parts[-1].append(word)
    chosen = []
    known = {
        e: [
            normalize(name).replace(" ", "")
            for name in (short(hass, e, pack), *names_of(hass, e)[0])
        ]
        for e in lights
    }
    for part in ("".join(p) for p in parts):
        # "Floor lamp" is not "LED floor lamp" if there are both
        found = [e for e, names in known.items() if part in names] or [
            e
            for e, names in known.items()
            if len(part) > 2 and any(part in name for name in names)
        ]
        if len(found) != 1:
            return []
        chosen += found
    return list(dict.fromkeys(chosen))
