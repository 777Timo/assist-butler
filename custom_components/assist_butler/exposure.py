"""Compare what is exposed to Assist with what should not be."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
    async_should_expose,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .blocks import is_gate
from .labels import never

if TYPE_CHECKING:
    from . import ButlerConfigEntry

EXCLUDED = "excluded"
SENSITIVE = "sensitive"
_SENSITIVE_DOMAINS = {"alarm_control_panel", "lock"}


def doubtful(hass: HomeAssistant, entry: ButlerConfigEntry) -> dict[str, str]:
    """Exposed entities that are excluded or open the home, and which of the two."""
    excluded = never(hass, entry)
    known = {*hass.states.async_entity_ids(), *er.async_get(hass).entities}
    found = {}
    for entity_id in sorted(known):
        if not async_should_expose(hass, conversation.DOMAIN, entity_id):
            continue
        if entity_id in excluded:
            found[entity_id] = EXCLUDED
        elif entity_id.split(".")[0] in _SENSITIVE_DOMAINS or is_gate(hass, entity_id):
            found[entity_id] = SENSITIVE
    return found


def withdraw(hass: HomeAssistant, entity_id: str) -> None:
    """The same as switching it off under Voice assistants > Expose."""
    async_expose_entity(hass, conversation.DOMAIN, entity_id, False)
