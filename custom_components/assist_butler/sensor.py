"""Shows who the butler thinks is speaking."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry
from .entity import ButlerSetting
from .speakers import SIGNAL_SPEAKER, TEACH, UNSURE, residents

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set it up for whoever wants this."""
    if entry.runtime_data.speakers.active:
        async_add_entities([SpeakerSensor(entry, "speaker")])


class SpeakerSensor(ButlerSetting, SensorEntity):
    """Who said the last sentence, and why the butler thinks so."""

    _attr_translation_key = "speaker"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @override
    async def async_added_to_hass(self) -> None:
        """Notice every sentence."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_SPEAKER, self._heard)
        )

    @callback
    def _heard(self) -> None:
        self.async_write_ha_state()

    def _name(self, person: str) -> str:
        state = self.hass.states.get(person) if person else None
        return state.name if state else person or "?"

    @property
    @override
    def available(self) -> bool:
        """Return whether anything can be recognized."""
        return self._entry.runtime_data.speakers.ready

    @property
    @override
    def native_value(self) -> str | None:
        """Return the name."""
        if not (last := self._entry.runtime_data.speakers.last):
            return None
        return UNSURE if last["name"] == UNSURE else self._name(last["name"])

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return all hints in plain words."""
        speakers = self._entry.runtime_data.speakers
        result: dict[str, Any] = {
            "taught": {
                self._name(person): f"{speakers.taught(person)}/{TEACH}"
                for person in residents(self._entry.options)
            }
        }
        if last := speakers.last:
            result |= {k: last[k] for k in ("when", "satellite", "seconds", "pitch")}
            for model, found in last["models"].items():
                chance = ", ".join(
                    f"{self._name(who)} {part:.0%}"
                    for who, part in found["chance"].items()
                )
                result[model] = f"{chance} ({found['ms']} ms)"
        return result
