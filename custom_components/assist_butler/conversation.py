"""The conversation agent."""

from __future__ import annotations

from contextvars import ContextVar
import logging
from typing import Literal, override

from homeassistant.components import conversation
from homeassistant.components.conversation import (
    AssistantContent,
    ChatLog,
    ConversationEntity,
    ConversationInput,
    ConversationResult,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry
from .chatter import is_chatter, normalize
from .const import (
    CONF_EXTRA_FILLERS,
    CONF_FILTER,
    CONF_MAX_WORDS,
    CONF_UNRECOGNIZED,
    DEFAULT_MAX_WORDS,
    DOMAIN,
    FILTER_NORMAL,
    UNRECOGNIZED_REPLY,
    UNRECOGNIZED_SILENT,
)
from .occasions import find_occasion
from .responses import pick_language

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0

# Sentences being handled in this call chain. An automation with a sentence
# trigger may hand its sentence back to us; asking Home Assistant again would
# trigger the same automation, forever.
_IN_PROGRESS: ContextVar[frozenset[str]] = ContextVar(
    f"{DOMAIN}_in_progress", default=frozenset()
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the agent."""
    async_add_entities([ButlerEntity(entry)])


class ButlerEntity(ConversationEntity):
    """Lets Home Assistant do the work and takes care of the manners."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry: ButlerConfigEntry) -> None:
        """Initialize the agent."""
        self._entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    @override
    def supported_languages(self) -> list[str] | Literal["*"]:
        """Commands work in every language Home Assistant knows."""
        return "*"

    @override
    async def _async_handle_message(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Handle a sentence."""
        in_progress = _IN_PROGRESS.get()
        key = normalize(user_input.text)
        result: ConversationResult | None = None
        if key and key not in in_progress:
            token = _IN_PROGRESS.set(in_progress | {key})
            try:
                result = await self._async_ask_home_assistant(user_input, chat_log)
            finally:
                _IN_PROGRESS.reset(token)

        if result is None:
            response = self._unrecognized(user_input)
            continue_conversation = False
        else:
            response = result.response
            continue_conversation = result.continue_conversation
            self._reword(response, user_input.language)

        speech = response.speech.get("plain", {}).get("speech") or ""
        if chat_log.content[-1].role != "assistant":
            chat_log.async_add_assistant_content_without_tools(
                AssistantContent(agent_id=user_input.agent_id, content=speech)
            )
        return ConversationResult(
            response=response,
            conversation_id=chat_log.conversation_id,
            continue_conversation=continue_conversation,
        )

    async def _async_ask_home_assistant(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Let Home Assistant handle the sentence. None if it did not get it."""
        if response := await conversation.async_handle_intents(
            self.hass, user_input, chat_log
        ):
            return ConversationResult(response, chat_log.conversation_id)

        # Not an exact match: the full agent also knows sentence triggers and
        # is more forgiving about wording.
        result = await conversation.async_converse(
            hass=self.hass,
            text=user_input.text,
            conversation_id=chat_log.conversation_id,
            context=user_input.context,
            language=user_input.language,
            agent_id=conversation.HOME_ASSISTANT_AGENT,
            device_id=user_input.device_id,
            satellite_id=user_input.satellite_id,
        )
        if result.response.error_code is intent.IntentResponseErrorCode.NO_INTENT_MATCH:
            return None
        return result

    def _reword(self, response: intent.IntentResponse, language: str) -> None:
        """Replace the text of a successful command."""
        if (occasion := find_occasion(response)) is None:
            return
        text = self._entry.runtime_data.responder.choose(
            occasion.key, language, occasion.values
        )
        if text is not None:
            response.async_set_speech(text)

    def _unrecognized(self, user_input: ConversationInput) -> intent.IntentResponse:
        """Answer something nobody understood, usually by saying nothing."""
        options = self._entry.options
        data = self._entry.runtime_data
        pack = data.packs[pick_language(data.packs, user_input.language)]
        chatter = is_chatter(
            user_input.text,
            mode=options.get(CONF_FILTER, FILTER_NORMAL),
            fillers=[*pack["fillers"], *options.get(CONF_EXTRA_FILLERS, [])],
            max_words=options.get(CONF_MAX_WORDS, DEFAULT_MAX_WORDS),
        )
        _LOGGER.debug("Not recognized, taken for chatter: %s", chatter)
        response = intent.IntentResponse(language=user_input.language)
        text = ""
        if (
            not chatter
            and options.get(CONF_UNRECOGNIZED, UNRECOGNIZED_SILENT)
            == UNRECOGNIZED_REPLY
        ):
            text = data.responder.choose("not_understood", user_input.language) or ""
        # An empty text makes the pipeline skip speech altogether
        response.async_set_speech(text)
        return response
