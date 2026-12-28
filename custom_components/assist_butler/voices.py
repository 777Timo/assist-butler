"""Which speaker belongs to which voice device.

Usually that is what is in the same area. Whoever wants it different says so for
a single voice device: what plays the music, and what has to be quiet meanwhile.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_QUIET_PLAYERS, CONF_VOICES, VOICE_PLAY, VOICE_QUIET


def play_on(
    hass: HomeAssistant, options: Mapping[str, Any], device_id: str | None
) -> str | None:
    """The speaker picked for a voice device. None if the area decides."""
    registry = er.async_get(hass)
    for satellite, choice in options.get(CONF_VOICES, {}).items():
        entry = registry.async_get(satellite)
        if device_id and entry and entry.device_id == device_id:
            return choice.get(VOICE_PLAY)
    return None


def quiet_for(options: Mapping[str, Any], satellite: str) -> list[str] | None:
    """What is turned down for a voice device. None if the area decides."""
    return options.get(CONF_VOICES, {}).get(satellite, {}).get(VOICE_QUIET)


def all_quiet(options: Mapping[str, Any]) -> list[str]:
    """Everything that is turned down for anybody, each of them once."""
    players = list(options.get(CONF_QUIET_PLAYERS, []))
    for choice in options.get(CONF_VOICES, {}).values():
        players += choice.get(VOICE_QUIET, [])
    return list(dict.fromkeys(players))
