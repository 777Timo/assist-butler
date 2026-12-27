"""What the setup can find out itself, so it does not have to ask."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from homeassistant.components import assist_pipeline, conversation
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration

from .blocks import WINDOW_COVERS
from .const import DOMAIN
from .examine import as_input, async_ask_home_assistant

NO_AI = "none"
# Agent and translator do not belong together
MIXED = "mixed"
_EXAMPLES = 3
# Asking Home Assistant takes a moment in a large home
_ATTEMPTS = 3


@dataclass(slots=True)
class AI:
    """What one integration offers: an agent that talks, and one for tasks."""

    name: str
    # True: in the home. False: on the internet. None: Home Assistant does not know
    local: bool | None
    agents: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)

    def pick(self, agent: str | None = None) -> tuple[str | None, str | None]:
        """An agent, preferably this one, and one for tasks."""
        if agent not in self.agents:
            agent = next(iter(self.agents), None)
        return agent, next(iter(self.tasks), None)


def _name(hass: HomeAssistant, title: str, platform: str) -> str:
    """Some integrations use an address as title, which tells nobody anything."""
    if "://" not in title:
        return title
    try:
        return async_get_loaded_integration(hass, platform).name
    except IntegrationNotLoaded:
        return title


def _is_local(hass: HomeAssistant, platform: str | None) -> bool | None:
    try:
        kind = async_get_loaded_integration(hass, platform or "").iot_class or ""
    except IntegrationNotLoaded:
        return None
    if kind.startswith("local"):
        return True
    return False if kind.startswith("cloud") else None


def available(hass: HomeAssistant) -> dict[str, AI]:
    """Every AI that is set up, by config entry."""
    registry = er.async_get(hass)
    found: dict[str, AI] = {}
    for entity_id in sorted(hass.states.async_entity_ids(("conversation", "ai_task"))):
        entity = registry.async_get(entity_id)
        if entity_id == conversation.HOME_ASSISTANT_AGENT or (
            entity and entity.platform == DOMAIN
        ):
            continue
        key = entity_id
        state = hass.states.get(entity_id)
        name = state.name if state else entity_id
        if entity and entity.config_entry_id:
            key = entity.config_entry_id
            if owner := hass.config_entries.async_get_entry(key):
                name = _name(hass, owner.title, entity.platform)
        ai = found.setdefault(
            key, AI(name, _is_local(hass, entity.platform if entity else None))
        )
        kind = ai.agents if entity_id.startswith("conversation.") else ai.tasks
        kind.append(entity_id)
    # Two servers of the same kind still have to be told apart
    names = [ai.name for ai in found.values()]
    for key, ai in found.items():
        owner = hass.config_entries.async_get_entry(key)
        if owner and names.count(ai.name) > 1 and owner.title != ai.name:
            ai.name = f"{ai.name}, {owner.title}"
    return found


def current(ais: Mapping[str, AI], agent: str | None, task: str | None) -> str:
    """Which AI the settings stand for."""
    if not agent and not task:
        return NO_AI
    for key, ai in ais.items():
        if (agent in ai.agents if ai.agents else not agent) and (
            task in ai.tasks if ai.tasks else not task
        ):
            return key
    return MIXED


def preferred_assistant(hass: HomeAssistant) -> tuple[str | None, str | None]:
    """The assistant used by default, and its agent."""
    try:
        pipeline = assist_pipeline.async_get_pipeline(hass)
    except assist_pipeline.PipelineNotFound:
        return None, None
    return pipeline.id, pipeline.conversation_engine


async def async_examples(
    hass: HomeAssistant, templates: Mapping[str, str]
) -> list[str]:
    """Sentences to begin with, about devices of this home. All of them work."""
    exposed = [
        state
        for state in hass.states.async_all(tuple(templates))
        if async_should_expose(hass, conversation.DOMAIN, state.entity_id)
        and state.state != "unavailable"
        # Somebody will try it at once, so no windows, doors or gates
        and (
            state.domain != "cover"
            or state.attributes.get("device_class") in WINDOW_COVERS
        )
    ]
    found = []
    for domain, template in templates.items():
        states = [state for state in exposed if state.domain == domain]
        for state in states[:_ATTEMPTS]:
            sentence = template.format(name=state.name)
            result = await async_ask_home_assistant(hass, as_input(hass, sentence))
            if result and result.understood:
                found.append(sentence)
                break
        if len(found) == _EXAMPLES:
            break
    return found
