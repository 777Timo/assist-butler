"""Diagnostics. Contains no sentences and none of the user's own texts."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import ButlerConfigEntry
from .const import (
    CONF_AGENT_NAMES,
    CONF_ASSISTANTS,
    CONF_CLIMATE_DEVICES,
    CONF_DECLINED,
    CONF_EXTRA_COMMANDS,
    CONF_EXTRA_FILLERS,
    CONF_FALLBACK_AGENT,
    CONF_HIGH_VOICES,
    CONF_HINTS,
    CONF_HOME_AI,
    CONF_HOME_ENTITIES,
    CONF_INTERPRETER,
    CONF_LOW_VOICES,
    CONF_MUSIC_PLAYERS,
    CONF_NEVER_LABELS,
    CONF_PERSON_STYLES,
    CONF_PHRASES,
    CONF_QUIET_LEVELS,
    CONF_READ_LABELS,
    CONF_REPORT_LABELS,
    CONF_RESPONSES,
    CONF_SPEECH_ENGINE,
    CONF_STATIONS,
    CONF_VOICES,
    DATA_ORIGINALS,
)
from .labels import never, readable, reported
from .styles import own_styles
from .voices import all_quiet


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ButlerConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    private = (
        CONF_RESPONSES,
        CONF_EXTRA_FILLERS,
        CONF_ASSISTANTS,
        CONF_FALLBACK_AGENT,
        CONF_INTERPRETER,
        CONF_EXTRA_COMMANDS,
        CONF_HINTS,
        CONF_HOME_AI,
        CONF_HOME_ENTITIES,
        CONF_DECLINED,
        CONF_READ_LABELS,
        CONF_NEVER_LABELS,
        CONF_PERSON_STYLES,
        CONF_REPORT_LABELS,
        CONF_AGENT_NAMES,
        CONF_PHRASES,
        CONF_QUIET_LEVELS,
        CONF_CLIMATE_DEVICES,
        CONF_VOICES,
        CONF_MUSIC_PLAYERS,
        CONF_STATIONS,
        CONF_SPEECH_ENGINE,
        CONF_LOW_VOICES,
        CONF_HIGH_VOICES,
    )
    return {
        "options": {k: v for k, v in entry.options.items() if k not in private},
        "own_responses": {
            occasion: len(texts)
            for occasion, texts in entry.options.get(CONF_RESPONSES, {}).items()
        },
        "fallback_agent": bool(entry.options.get(CONF_FALLBACK_AGENT)),
        "interpreter": bool(entry.options.get(CONF_INTERPRETER)),
        "home_ai": bool(entry.options.get(CONF_HOME_AI)),
        "home_entities": len(readable(hass, entry)),
        "reported": len(reported(hass, entry)),
        "declined": len(never(hass, entry)),
        "learned": len(entry.runtime_data.memory.known),
        "music_players": len(entry.options.get(CONF_MUSIC_PLAYERS, [])),
        "climate_devices": len(entry.options.get(CONF_CLIMATE_DEVICES, [])),
        "own_styles": len(own_styles(entry.options)),
        "voices": len(entry.options.get(CONF_VOICES, {})),
        "stations": len(entry.options.get(CONF_STATIONS, [])),
        "missed": len(entry.runtime_data.missed.latest),
        "quiet_players": len(all_quiet(entry.options)),
        "phrases": len(entry.options.get(CONF_PHRASES, [])),
        "extra_commands": len(entry.options.get(CONF_EXTRA_COMMANDS, [])),
        "extra_fillers": len(entry.options.get(CONF_EXTRA_FILLERS, [])),
        "assistants": len(entry.options.get(CONF_ASSISTANTS, [])),
        "assistants_taken_over": len(entry.data.get(DATA_ORIGINALS, {})),
        "languages": sorted(entry.runtime_data.packs),
    }
