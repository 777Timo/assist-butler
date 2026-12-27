"""Building blocks of own sentences: what to do with which devices.

Picked in the settings instead of written, so there is nothing to misspell.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers import target as target_helper
import probatio

from .labels import never
from .readable import SENSITIVE_COVERS, area_of, secures

if TYPE_CHECKING:
    from . import ButlerConfigEntry

_LOGGER = logging.getLogger(__name__)

LIGHT = "light"
COVER = "cover"
CLIMATE = "climate"
MUSIC = "music"
DEVICE = "device"
SCENE = "scene"
KINDS = [LIGHT, COVER, CLIMATE, MUSIC, DEVICE, SCENE]

ON = "on"
OFF = "off"
OPEN = "open"
CLOSE = "close"
POSITION = "position"
KEEP = "keep"
# What can be done, by kind
CHOICES = {
    LIGHT: [ON, OFF],
    COVER: [OPEN, CLOSE, POSITION],
    CLIMATE: ["heat", "cool", "auto", "heat_cool", KEEP, OFF],
    DEVICE: [ON, OFF],
}
DEVICE_DOMAINS = [
    "fan",
    "humidifier",
    "input_boolean",
    "media_player",
    "switch",
    "vacuum",
]
SCENE_DOMAINS = ["scene", "script"]
_WINDOW_COVERS = {"awning", "blind", "curtain", "shade", "shutter"}

type Block = Mapping[str, Any]
type Call = tuple[str, str, dict[str, Any]]


class BlockError(HomeAssistantError):
    """There is nothing this could be done with."""


def is_gate(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether this opens the home. Lamps next to a door do not."""
    state = hass.states.get(entity_id)
    if state is None or state.domain not in ("cover", "switch", "input_boolean"):
        return False
    kind = state.attributes.get("device_class")
    if state.domain == "cover" and kind in _WINDOW_COVERS:
        # The shutter in front of the patio door
        return False
    return kind in SENSITIVE_COVERS or secures(
        hass, state, er.async_get(hass).async_get(entity_id)
    )


def gates(hass: HomeAssistant, block: Block) -> list[str]:
    """Devices that were picked by name, but had better not be switched by voice."""
    picked = block.get("entities") or block.get("target", {}).get("entity_id") or []
    picked = [picked] if isinstance(picked, str) else picked
    return [entity_id for entity_id in picked if is_gate(hass, entity_id)]


def entities(hass: HomeAssistant, entry: ButlerConfigEntry, block: Block) -> list[str]:
    """What a block is about right now: areas may have got new devices."""
    if target := block.get("target"):
        selected = target_helper.async_extract_referenced_entity_ids(
            hass, target_helper.TargetSelection(dict(target)), expand_group=False
        )
        found = {
            entity_id
            for entity_id in selected.referenced | selected.indirectly_referenced
            if entity_id.split(".")[0] == block["type"]
        }
    else:
        found = set(block.get("entities", []))
    excluded = never(hass, entry)
    return sorted(
        entity_id
        for entity_id in found
        if entity_id not in excluded and not is_gate(hass, entity_id)
    )


def _player(
    hass: HomeAssistant, entry: ButlerConfigEntry, block: Block, device_id: str | None
) -> str:
    """The player to use: the one that was picked, or its sibling in this room."""
    picked: str = block["media"]["entity_id"]
    registry = er.async_get(hass)
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    if not block.get("here") or device is None or device.area_id is None:
        return picked
    own = registry.async_get(picked)
    if own is None or area_of(hass, own) == device.area_id:
        return picked
    excluded = never(hass, entry)
    here = sorted(
        entity.entity_id
        for entity in registry.entities.values()
        if entity.domain == "media_player"
        and entity.platform == own.platform
        and entity.entity_id not in excluded
        and area_of(hass, entity) == device.area_id
        and (state := hass.states.get(entity.entity_id))
        and state.state != STATE_UNAVAILABLE
    )
    if not here:
        # Better no music than music in the bedroom
        raise BlockError(f"No player like {picked} in the area of the speaker")
    return here[0]


def calls(
    hass: HomeAssistant, entry: ButlerConfigEntry, block: Block, device_id: str | None
) -> list[Call]:
    """Translate a block into actions of Home Assistant. Raises BlockError."""
    kind, do = block["type"], block.get("do")
    if kind == MUSIC:
        media = block["media"]
        data = {key: media[key] for key in ("media_content_id", "media_content_type")}
        player = _player(hass, entry, block, device_id)
        if player in never(hass, entry):
            raise BlockError(f"{player} is excluded")
        return [("media_player", "play_media", {"entity_id": player, **data})]

    if not (found := entities(hass, entry, block)):
        raise BlockError("None of the devices is available")
    ids = {"entity_id": found}
    if kind == LIGHT:
        if do == OFF:
            return [("light", "turn_off", ids)]
        level = block.get("brightness")
        extra = {} if level is None else {"brightness_pct": level}
        return [("light", "turn_on", {**ids, **extra})]
    if kind == COVER:
        if do == POSITION:
            place = {"position": block.get("position", 50)}
            return [("cover", "set_cover_position", {**ids, **place})]
        return [("cover", f"{do}_cover", ids)]
    if kind == CLIMATE:
        result: list[Call] = []
        if do != KEEP:
            result.append(("climate", "set_hvac_mode", {**ids, "hvac_mode": do}))
        if do != OFF and (degrees := block.get("temperature")) is not None:
            result.append(
                ("climate", "set_temperature", {**ids, "temperature": degrees})
            )
        return result
    # Each domain has its own action, e.g. a vacuum starts instead of turning on
    result = []
    for domain in dict.fromkeys(entity_id.split(".")[0] for entity_id in found):
        some = {"entity_id": [e for e in found if e.startswith(f"{domain}.")]}
        service = "turn_off" if do == OFF else "turn_on"
        if domain == "vacuum":
            service = "return_to_base" if do == OFF else "start"
        result.append((domain, service, some))
    return result


async def async_run(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    blocks: Iterable[Block],
    device_id: str | None,
    context: Context,
) -> bool:
    """Do everything in turn. One that fails does not stop the others."""
    worked = True
    for block in blocks:
        try:
            for domain, service, data in calls(hass, entry, block, device_id):
                await hass.services.async_call(
                    domain, service, data, blocking=True, context=context
                )
        except (HomeAssistantError, probatio.Invalid) as err:
            _LOGGER.error("A step of an own sentence failed: %s", err)
            worked = False
    return worked


def _names(hass: HomeAssistant, block: Block) -> str:
    """What was picked, by the names people know."""
    names = []
    target = block.get("target") or {"entity_id": block.get("entities", [])}
    areas, floors = ar.async_get(hass), fr.async_get(hass)
    devices, labels = dr.async_get(hass), lr.async_get(hass)
    for key, ids in target.items():
        for item in [ids] if isinstance(ids, str) else ids:
            found: Any = None
            if key == "entity_id":
                found = hass.states.get(item)
            elif key == "area_id":
                found = areas.async_get_area(item)
            elif key == "floor_id":
                found = floors.async_get_floor(item)
            elif key == "label_id":
                found = labels.async_get_label(item)
            elif key == "device_id" and (device := devices.async_get(item)):
                names.append(device.name_by_user or device.name or item)
                continue
            names.append(found.name if found else item)
    return ", ".join(names)


def describe(hass: HomeAssistant, block: Block, texts: Mapping[str, Any]) -> str:
    """One line for the settings: "Lights on: Kitchen (30 %)"."""
    kind, do = block["type"], block.get("do")
    words = texts["blocks"]
    if kind == MUSIC:
        media = block["media"]
        title = (media.get("metadata") or {}).get("title") or media["media_content_id"]
        state = hass.states.get(media["entity_id"])
        place = state.name if state else media["entity_id"]
        if block.get("here"):
            place = words["here"]
        return f"{words[kind]}: {title} → {place}"
    if kind == SCENE:
        return f"{words[kind]}: {_names(hass, block)}"
    extra = ""
    if kind == LIGHT and do == ON and block.get("brightness") is not None:
        extra = f" ({block['brightness']} %)"
    elif do == POSITION:
        extra = f" ({block.get('position', 50)} %)"
    elif kind == CLIMATE and do != OFF and block.get("temperature") is not None:
        extra = f" ({block['temperature']}°)"
    return f"{words[kind]} {words['do'][do]}: {_names(hass, block)}{extra}"
