"""Turn things of the butler on and off."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry
from .const import CONF_QUIET_PLAYERS, CONF_QUIETER
from .entity import ButlerSetting

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch, if there is anything to switch."""
    if entry.options.get(CONF_QUIET_PLAYERS):
        async_add_entities([QuieterSwitch(entry, CONF_QUIETER)])


class QuieterSwitch(ButlerSetting, SwitchEntity):
    """Whether players are turned down while a satellite is active."""

    _attr_translation_key = "quieter"

    @property
    @override
    def is_on(self) -> bool:
        """Return the setting."""
        return self._entry.options.get(CONF_QUIETER, True)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn players down from now on."""
        self._save({CONF_QUIETER: True})

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Leave players alone."""
        self._save({CONF_QUIETER: False})
