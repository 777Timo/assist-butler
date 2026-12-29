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
from .speakers import SIGNAL_SPEAKER, residents
from .styles import SIGNAL_STYLE, all_styles, current_style, switch_style

PARALLEL_UPDATES = 0
NOBODY = "nobody"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the choice."""
    entities: list[ButlerSetting] = [StyleSelect(entry, CONF_STYLE)]
    if entry.runtime_data.speakers.active:
        entities.append(TeachSelect(entry, "teach"))
    async_add_entities(entities)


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


class TeachSelect(ButlerSetting, SelectEntity):
    """Whose voice is taught right now."""

    _attr_translation_key = "teach"

    @override
    async def async_added_to_hass(self) -> None:
        """Notice when it has heard enough."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_SPEAKER, self.async_write_ha_state
            )
        )

    @property
    def _names(self) -> dict[str, str]:
        """Everybody who lives here, by name."""
        return {
            state.name if (state := self.hass.states.get(person)) else person: person
            for person in residents(self._entry.options)
        }

    @property
    @override
    def options(self) -> list[str]:
        """Return everybody."""
        return [NOBODY, *self._names]

    @property
    @override
    def current_option(self) -> str:
        """Return who it is."""
        teaching = self._entry.runtime_data.speakers.teaching
        return next((k for k, v in self._names.items() if v == teaching), NOBODY)

    @override
    async def async_select_option(self, option: str) -> None:
        """Start, or stop."""
        self._entry.runtime_data.speakers.async_teach(self._names.get(option))
