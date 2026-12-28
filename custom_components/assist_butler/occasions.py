"""Work out which occasion a Home Assistant intent response belongs to.

Anything not listed here keeps the text Home Assistant came up with. That is on
purpose: answers to questions carry information, and for some domains "turn on"
means something else entirely (turning on a lock locks it).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import State
from homeassistant.helpers import intent

_ON_OFF = {
    "light": ("light_on", "light_off"),
    "cover": ("cover_open", "cover_close"),
    "scene": ("scene_on", None),
    "script": ("scene_on", None),
}
# Domains for which "is on" / "is off" is a true statement
_PLAIN_DEVICES = {
    "fan",
    "humidifier",
    "input_boolean",
    "light",
    "media_player",
    "switch",
}

_SIMPLE = {
    "HassSetPosition": "cover_position",
    "HassClimateSetTemperature": "climate_temperature",
    "HassMediaNext": "media_next",
    "HassMediaPrevious": "media_previous",
    "HassMediaPause": "media_pause",
    "HassMediaUnpause": "media_resume",
    "HassSetVolume": "volume",
    "HassSetVolumeRelative": "volume",
    "HassCancelTimer": "timer_cancel",
    "HassPauseTimer": "timer_pause",
    "HassUnpauseTimer": "timer_resume",
    "HassListAddItem": "list_add",
    "HassShoppingListAddItem": "list_add",
}
# What to say instead if nothing had to be done
_ALREADY = {
    "light_on": "light_already_on",
    "light_all_on": "light_already_on",
    "device_on": "already_on",
    "light_off": "light_already_off",
    "light_all_off": "light_already_off",
    "device_off": "already_off",
    "cover_open": "already_open",
    "cover_close": "already_closed",
    "cover_position": "already_set",
    "light_brightness": "already_set",
    "climate_temperature": "already_set",
}
ALREADY = frozenset(_ALREADY.values())
_SLOTS = ("area", "name", "brightness", "position", "temperature", "item")


@dataclass(slots=True)
class Occasion:
    """An occasion together with what is known about it."""

    key: str
    values: dict[str, str] = field(default_factory=dict)


def _slot_text(slot: Any) -> str | None:
    if not isinstance(slot, dict):
        return None
    text = slot.get("text") or slot.get("value")
    if isinstance(text, float) and text.is_integer():
        text = int(text)
    return str(text).strip() if text not in (None, "") else None


def _domains(response: intent.IntentResponse) -> set[str]:
    """Domains of the entities that were actually targeted."""
    return {
        target.id.split(".", 1)[0]
        for target in (*response.success_results, *response.failed_results)
        if target.type is intent.IntentResponseTargetType.ENTITY and target.id
    }


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def _was_so(key: str, values: Mapping[str, str], state: State) -> bool:
    """Whether a device was as wanted before. If in doubt it was not."""
    attributes = state.attributes
    if attributes.get("assumed_state"):
        return False
    if key in ("already_on", "light_already_on"):
        # A player is "playing" or "idle" rather than "on"
        if state.domain == "media_player":
            return state.state in ("on", "idle", "playing", "paused", "buffering")
        return state.state == "on"
    if key in ("already_off", "light_already_off"):
        return state.state == "off"
    position = _number(attributes.get("current_position"))
    if key == "already_open":
        # Without a position it may be open just a little
        return state.state == "open" and position == 100
    if key == "already_closed":
        return state.state == "closed" and position in (None, 0)
    if "brightness" in values:
        brightness = _number(attributes.get("brightness"))
        wanted = _number(values["brightness"])
        return (
            state.state == "on"
            and brightness is not None
            and round(brightness / 255 * 100) == wanted
        )
    if "position" in values:
        return (
            state.state in ("open", "closed")
            and position is not None
            and position == _number(values["position"])
        )
    temperature = _number(attributes.get("temperature"))
    return temperature is not None and temperature == _number(values.get("temperature"))


def already(
    response: intent.IntentResponse, before: Mapping[str, State]
) -> Occasion | None:
    """The occasion if everything was as wanted before the command."""
    if (occasion := find_occasion(response)) is None:
        return None
    if (key := _ALREADY.get(occasion.key)) is None:
        return None
    targets = [
        target.id
        for target in response.success_results
        if target.type is intent.IntentResponseTargetType.ENTITY and target.id
    ]
    if targets and all(
        (state := before.get(entity_id)) and _was_so(key, occasion.values, state)
        for entity_id in targets
    ):
        return Occasion(key, occasion.values)
    return None


def find_occasion(response: intent.IntentResponse) -> Occasion | None:
    """Return the occasion of a response, or None to keep its own text."""
    if (
        response.response_type is not intent.IntentResponseType.ACTION_DONE
        or response.intent is None
    ):
        return None

    slots = response.intent.slots
    values = {name: text for name in _SLOTS if (text := _slot_text(slots.get(name)))}
    if response.failed_results:
        # The area counts as a success even if nothing in it did what it should
        worked = any(
            target.type is intent.IntentResponseTargetType.ENTITY
            for target in response.success_results
        )
        return Occasion("partly_failed" if worked else "failed")

    name = response.intent.intent_type
    if name in (intent.INTENT_TURN_ON, intent.INTENT_TURN_OFF):
        domains = _domains(response)
        index = 0 if name == intent.INTENT_TURN_ON else 1
        key: str | None = None
        if len(domains) == 1 and (single := next(iter(domains))) in _ON_OFF:
            key = _ON_OFF[single][index]
            # "All lights" comes without saying which ones
            if single == "light" and not {"area", "floor", "name"} & slots.keys():
                key = ("light_all_on", "light_all_off")[index]
        elif domains and domains <= _PLAIN_DEVICES:
            key = ("device_on", "device_off")[index]
        return Occasion(key, values) if key else None

    if name == "HassLightSet":
        if "brightness" in values:
            return Occasion("light_brightness", values)
        return Occasion("light_color", values)

    if key := _SIMPLE.get(name):
        return Occasion(key, values)
    return None
