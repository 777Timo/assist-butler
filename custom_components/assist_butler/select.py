"""Choose how the butler talks."""

from __future__ import annotations

from typing import override

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry
from .const import CONF_STYLE
from .entity import ButlerSetting
from .styles import SIGNAL_STYLE, all_styles, current_style, switch_style

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the choice."""
    async_add_entities([StyleSelect(entry, CONF_STYLE)])


class StyleSelect(ButlerSetting, SelectEntity):
    """The style, also for dashboards and automations."""

    _attr_translation_key = "style"

    @override
    async def async_added_to_hass(self) -> None:
        """Notice if somebody changes it by voice."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_STYLE}_{self._entry.entry_id}",
                self.async_write_ha_state,
            )
        )

    @property
    @override
    def options(self) -> list[str]:
        """Return all styles."""
        data = self._entry.runtime_data
        styles = all_styles(self._entry.options, data.pack(self.hass.config.language))
        # One for another language, chosen by voice
        return list(dict.fromkeys([*styles, self.current_option]))

    @property
    @override
    def current_option(self) -> str:
        """Return the chosen one."""
        packs = self._entry.runtime_data.packs.values()
        return current_style(self._entry.options, packs)

    @override
    async def async_select_option(self, option: str) -> None:
        """Talk like that from now on."""
        switch_style(self.hass, self._entry, option)
