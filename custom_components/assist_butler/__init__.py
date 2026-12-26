"""Assist Butler: friendlier replies for Assist, and silence when nobody asked."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .asking import async_register
from .assistants import async_reconcile
from .const import (
    CONF_ASSISTANTS,
    CONF_RESPONSES,
    CONF_STYLE,
    DATA_ORIGINALS,
    DEFAULT_STYLE,
    DOMAIN,
)
from .responses import Responder, load_languages

PLATFORMS = [Platform.CONVERSATION]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass(slots=True)
class ButlerData:
    """What the entities need."""

    packs: dict[str, dict[str, Any]]
    responder: Responder


type ButlerConfigEntry = ConfigEntry[ButlerData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Offer our actions."""
    async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ButlerConfigEntry) -> bool:
    """Set up Assist Butler."""
    packs = await hass.async_add_executor_job(load_languages)
    entry.runtime_data = ButlerData(
        packs,
        Responder(
            packs,
            entry.options.get(CONF_STYLE, DEFAULT_STYLE),
            entry.options.get(CONF_RESPONSES),
        ),
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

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
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ButlerConfigEntry) -> None:
    """Give all assistants back."""
    await async_reconcile(hass, None, [], entry.data.get(DATA_ORIGINALS, {}))
