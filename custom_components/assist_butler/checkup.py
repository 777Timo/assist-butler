"""Why something in this home may not listen: what has no area, or no name of its own."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .chatter import normalize
from .labels import never
from .named import names_of

if TYPE_CHECKING:
    from . import ButlerConfigEntry

# What people switch by room. A sensor works without one
_DOMAINS = (
    "light",
    "switch",
    "cover",
    "climate",
    "fan",
    "media_player",
    "input_select",
    "select",
)


@dataclass(slots=True)
class Checkup:
    """What was found, as names to show."""

    exposed: int = 0
    devices: list[str] = field(default_factory=list)
    satellites: list[str] = field(default_factory=list)
    # Name, area if any, and the entities that share it
    doubles: list[tuple[str, str | None, list[str]]] = field(default_factory=list)


def check(hass: HomeAssistant, entry: ButlerConfigEntry) -> Checkup:
    """Look at everything Assist may switch, and at the satellites."""
    found, excluded = Checkup(), never(hass, entry)
    same: dict[tuple[str, str | None], set[str]] = defaultdict(set)
    spelled: dict[str, str] = {}
    for state in sorted(hass.states.async_all(_DOMAINS), key=lambda s: s.name):
        entity_id = state.entity_id
        if entity_id in excluded or not async_should_expose(
            hass, conversation.DOMAIN, entity_id
        ):
            continue
        found.exposed += 1
        names, area_id = names_of(hass, entity_id)
        if area_id is None:
            found.devices.append(f"{state.name} ({entity_id})")
        for name in names:
            if key := normalize(name):
                spelled.setdefault(key, name)
                same[key, area_id].add(entity_id)
    areas = ar.async_get(hass)
    for (key, area_id), entities in sorted(same.items(), key=lambda item: item[0][0]):
        if len(entities) > 1:
            area = areas.async_get_area(area_id) if area_id else None
            found.doubles.append(
                (spelled[key], area.name if area else None, sorted(entities))
            )
    for state in hass.states.async_all("assist_satellite"):
        # The device counts, that is all a sentence tells about where it was said
        entity = er.async_get(hass).async_get(state.entity_id)
        device = (
            dr.async_get(hass).async_get(entity.device_id)
            if entity and entity.device_id
            else None
        )
        if device is None or device.area_id is None:
            found.satellites.append(f"{state.name} ({state.entity_id})")
    return found
