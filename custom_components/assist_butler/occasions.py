"""Work out which occasion a Home Assistant intent response belongs to.

Anything not listed here keeps the text Home Assistant came up with. That is on
purpose: answers to questions carry information, and for some domains "turn on"
means something else entirely (turning on a lock locks it).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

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
