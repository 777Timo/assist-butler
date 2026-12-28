"""How loud players may be while somebody talks to a satellite."""

from __future__ import annotations

from typing import override

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry
from .const import (
    CONF_ASK_MORE,
    CONF_QUIET_LEVELS,
    CONF_REMARKS,
    DEFAULT_ASK_MORE,
    DEFAULT_REMARKS,
)
from .entity import ButlerSetting
from .quieter import level_of
from .voices import all_quiet

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one number for each player, and remove those not needed any more."""
    registry = er.async_get(hass)
    players = all_quiet(entry.options)
    numbers: list[QuietLevel | Share] = [
        Share(entry, CONF_REMARKS, DEFAULT_REMARKS),
        Share(entry, CONF_ASK_MORE, DEFAULT_ASK_MORE),
        *(QuietLevel(hass, entry, player) for player in players),
    ]
    needed = {number.unique_id for number in numbers}
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (entity.domain == Platform.NUMBER and entity.unique_id not in needed) or (
            entity.domain == Platform.SWITCH and not players
        ):
            registry.async_remove(entity.entity_id)
    async_add_entities(numbers)


class Share(ButlerSetting, NumberEntity):
    """How often something follows a confirmation."""

    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, entry: ButlerConfigEntry, key: str, default: int) -> None:
        """Belong to a setting."""
        super().__init__(entry, key)
        self._attr_translation_key = key
        self._key = key
        self._default = default

    @property
    @override
    def native_value(self) -> int:
        """Return the setting."""
        return self._entry.options.get(self._key, self._default)

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Change the setting, from the next answer on."""
        self._save({self._key: int(value)})
        self._entry.runtime_data.responder.use(self._entry.options)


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
