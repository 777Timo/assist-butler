"""How loud players may be while somebody talks to a satellite."""

from __future__ import annotations

from typing import override

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry
from .const import CONF_QUIET_LEVELS, CONF_QUIET_PLAYERS
from .entity import ButlerSetting
from .quieter import level_of

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one number for each player, and remove those not needed any more."""
    registry = er.async_get(hass)
    numbers = [
        QuietLevel(hass, entry, player)
        for player in entry.options.get(CONF_QUIET_PLAYERS, [])
    ]
    needed = {number.unique_id for number in numbers}
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (entity.domain == Platform.NUMBER and entity.unique_id not in needed) or (
            entity.domain == Platform.SWITCH and not numbers
        ):
            registry.async_remove(entity.entity_id)
    async_add_entities(numbers)


class QuietLevel(ButlerSetting, NumberEntity):
    """The volume of one player."""

    _attr_translation_key = "quiet_level"
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.BOX

    def __init__(
        self, hass: HomeAssistant, entry: ButlerConfigEntry, player: str
    ) -> None:
        """Belong to a player."""
        registered = er.async_get(hass).async_get(player)
        super().__init__(entry, f"level_{registered.id if registered else player}")
        self._player = player
        state = hass.states.get(player)
        name = state.name if state else None
        if name is None and registered:
            name = registered.name or registered.original_name
        self._attr_translation_placeholders = {"player": name or player}

    @property
    @override
    def native_value(self) -> int:
        """Return the setting."""
        return level_of(self._entry, self._player)

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Change the setting."""
        levels = self._entry.options.get(CONF_QUIET_LEVELS, {})
        self._save({CONF_QUIET_LEVELS: {**levels, self._player: int(value)}})
