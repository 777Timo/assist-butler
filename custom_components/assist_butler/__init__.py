"""Assist Butler: friendlier replies for Assist, and silence when nobody asked."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from . import announce
from .announce import Announcer
from .asked import LastQuestions
from .asking import async_register
from .assistants import async_reconcile
from .climate import Climate
from .const import (
    CONF_ASSISTANTS,
    CONF_PHRASES,
    DATA_ORIGINALS,
    DOMAIN,
)
from .deeds import Deeds
from .follow import Recent
from .fresh import Fresh
from .fresh import store as fresh_store
from .labels import offer_report_label
from .learning import Memory, store
from .missed import MissedSentences
from .missed import store as missed_store
from .music import Music
from .phrases import Phrase, async_prepare
from .quieter import Quieter
from .responses import Responder, load_languages, pick_language
from .speakers import Speakers
from .speakers import store as speakers_store
from .used import Used
from .used import store as used_store
from .volume import Volumes

PLATFORMS = [
    Platform.CONVERSATION,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.STT,
    Platform.SWITCH,
]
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
    music: Music
    climate: Climate
    volumes: Volumes
    recent: Recent
    deeds: Deeds
    fresh: Fresh
    asked: LastQuestions
    announcer: Announcer
    speakers: Speakers
    # Tries out an own sentence before it is saved. Set by the agent
    try_out: Callable[[Phrase, str | None, str | None], Awaitable[str]] | None = None

    def pack(self, language: str) -> dict[str, Any]:
        """The texts for a language."""
        return self.packs[pick_language(self.packs, language)]


type ButlerConfigEntry = ConfigEntry[ButlerData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Offer our actions."""
    async_register(hass)
    announce.async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ButlerConfigEntry) -> bool:
    """Set up Assist Butler."""
    packs = await hass.async_add_executor_job(load_languages)
    offer_report_label(hass, entry)
    memory = Memory(hass)
    await memory.async_load()
    used = Used(hass)
    await used.async_load()
    missed = MissedSentences(hass)
    await missed.async_load()
    entry.async_on_unload(
        async_track_time_interval(
            hass, missed.expire, timedelta(hours=6), cancel_on_shutdown=True
        )
    )
    speakers = Speakers(hass, entry.options)
    await speakers.async_load()
    volumes = Volumes(hass)
    quieter = Quieter(hass, entry, volumes)
    phrases = await async_prepare(hass, entry, entry.options.get(CONF_PHRASES, []))
    fresh = Fresh(hass, packs, entry.options, used)
    await fresh.async_load()
    responder = Responder(packs, entry.options, used, fresh)
    entry.runtime_data = ButlerData(
        packs,
        responder,
        memory,
        missed,
        phrases,
        quieter,
        Music(hass, entry.options, quieter, volumes),
        Climate(hass, entry.options),
        volumes,
        Recent(hass),
        Deeds(hass, quieter, volumes),
        fresh,
        LastQuestions(),
        Announcer(hass, entry, responder, used),
        speakers,
    )
    announce.async_describe(hass, entry.options)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.runtime_data.quieter.async_start()
    if stop_writing := fresh.async_start():
        entry.async_on_unload(stop_writing)
    for stop in entry.runtime_data.deeds.async_start():
        entry.async_on_unload(stop)
    if starting := speakers.async_start():

        @callback
        def stop_starting() -> None:
            # What cancel returns would be taken for something to wait for
            starting.cancel()

        entry.async_on_unload(stop_starting)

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
    entry.runtime_data.volumes.async_stop()
    await entry.runtime_data.speakers.async_stop()
    # The settings may have been changed, so the next one reads it again
    await entry.runtime_data.memory.async_save()
    await entry.runtime_data.missed.async_save()
    await entry.runtime_data.fresh.async_save()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ButlerConfigEntry) -> None:
    """Give all assistants back, and forget everything."""
    await store(hass).async_remove()
    await missed_store(hass).async_remove()
    await used_store(hass).async_remove()
    await fresh_store(hass).async_remove()
    await speakers_store(hass).async_remove()
    await async_reconcile(hass, None, [], entry.data.get(DATA_ORIGINALS, {}))
