"""Assist Butler: friendlier replies for Assist, and silence when nobody asked."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .asking import async_register
from .assistants import async_reconcile
from .const import (
    CONF_ASSISTANTS,
    CONF_PHRASES,
    CONF_RESPONSES,
    CONF_STYLE,
    DATA_ORIGINALS,
    DEFAULT_STYLE,
    DOMAIN,
)
from .learning import Memory, store
from .missed import MissedSentences
from .missed import store as missed_store
from .phrases import Phrase, async_prepare
from .quieter import Quieter
from .responses import Responder, load_languages, pick_language

PLATFORMS = [Platform.CONVERSATION, Platform.NUMBER, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass(slots=True)
class ButlerData:
    """What the entities need."""

    packs: dict[str, dict[str, Any]]
    responder: Responder
    memory: Memory
    missed: MissedSentences
    phrases: list[Phrase]
    quieter: Quieter
    # Tries out an own sentence before it is saved. Set by the agent
    try_out: Callable[[Phrase, str | None, str | None], Awaitable[str]] | None = None

    def pack(self, language: str) -> dict[str, Any]:
        """The texts for a language."""
        return self.packs[pick_language(self.packs, language)]


type ButlerConfigEntry = ConfigEntry[ButlerData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Offer our actions."""
    async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ButlerConfigEntry) -> bool:
    """Set up Assist Butler."""
    packs = await hass.async_add_executor_job(load_languages)
    memory = Memory(hass)
    await memory.async_load()
    missed = MissedSentences(hass)
    await missed.async_load()
    entry.async_on_unload(
        async_track_time_interval(
            hass, missed.expire, timedelta(hours=6), cancel_on_shutdown=True
        )
    )
    phrases = await async_prepare(hass, entry, entry.options.get(CONF_PHRASES, []))
    entry.runtime_data = ButlerData(
        packs,
        Responder(
            packs,
            entry.options.get(CONF_STYLE, DEFAULT_STYLE),
            entry.options.get(CONF_RESPONSES),
        ),
        memory,
        missed,
        phrases,
        Quieter(hass, entry),
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.runtime_data.quieter.async_start()

    originals = entry.data.get(DATA_ORIGINALS, {})
    updated = await async_reconcile(
        hass,
        er.async_get(hass).async_get_entity_id(
            Platform.CONVERSATION, DOMAIN, entry.entry_id
        ),
        entry.options.get(CONF_ASSISTANTS, []),
        originals,
    )
    if updated != originals:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, DATA_ORIGINALS: updated}
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ButlerConfigEntry) -> bool:
    """Unload Assist Butler."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    for phrase in entry.runtime_data.phrases:
        await phrase.async_stop()
    await entry.runtime_data.quieter.async_stop()
    # The settings may have been changed, so the next one reads it again
    await entry.runtime_data.memory.async_save()
    await entry.runtime_data.missed.async_save()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ButlerConfigEntry) -> None:
    """Give all assistants back, and forget everything."""
    await store(hass).async_remove()
    await missed_store(hass).async_remove()
    await async_reconcile(hass, None, [], entry.data.get(DATA_ORIGINALS, {}))
