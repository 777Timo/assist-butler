"""The conversation agent."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import logging
from typing import Literal, override

from homeassistant.components import conversation
from homeassistant.components.conversation import (
    HOME_ASSISTANT_AGENT,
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
    CONF_FALLBACK_AGENT,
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

# Who is being asked about which sentence in this call chain. An automation or
# agent may hand its sentence back to us; asking the same one again would go on
# forever.
_ASKING: ContextVar[frozenset[tuple[str, str]]] = ContextVar(
    f"{DOMAIN}_asking", default=frozenset()
)
_HOME_ASSISTANT = "home_assistant"
_AGENT = "agent"
_NOBODY = "nobody"


@contextmanager
def _asking(who: str, sentence: str) -> Iterator[bool]:
    """Yield whether they may be asked, and remember it meanwhile."""
    asking = _ASKING.get()
    if (who, sentence) in asking:
        yield False
        return
    token = _ASKING.set(asking | {(who, sentence)})
    try:
        yield True
    finally:
        _ASKING.reset(token)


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
        # Conversations in which the agent is waiting for an answer
        self._waiting: set[str] = set()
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
        sentence = normalize(user_input.text)
        result: ConversationResult | None = None
        handled_by = _NOBODY

        # The agent asked something back: even a mere "yes" is for them
        waiting = chat_log.conversation_id in self._waiting
        self._waiting.discard(chat_log.conversation_id)

        if sentence and not waiting:
            with _asking(_HOME_ASSISTANT, sentence) as allowed:
                if allowed:
                    result = await self._async_ask_home_assistant(user_input, chat_log)
            if result is not None:
                handled_by = _HOME_ASSISTANT
                self._reword(result.response, user_input.language)

        if (
            result is None
            and sentence
            and self._fallback_agent
            and (waiting or not self._is_chatter(user_input))
        ):
            with _asking(_AGENT, sentence) as allowed:
                if allowed:
                    result = await self._async_ask_agent(user_input, chat_log)
                    handled_by = _AGENT

        if result is None:
            result = ConversationResult(
                self._unrecognized(user_input), chat_log.conversation_id
            )

        response = result.response
        # For anyone who evaluates pipeline runs; never spoken
        response.async_set_speech_slots({**response.speech_slots, DOMAIN: handled_by})
        speech = response.speech.get("plain", {}).get("speech") or ""
        if chat_log.content[-1].role != "assistant":
            chat_log.async_add_assistant_content_without_tools(
                AssistantContent(agent_id=user_input.agent_id, content=speech)
            )
        return ConversationResult(
            response=response,
            conversation_id=chat_log.conversation_id,
            continue_conversation=result.continue_conversation,
        )

    @property
    def _fallback_agent(self) -> str | None:
        """The agent for everything Home Assistant does not understand."""
        agent = self._entry.options.get(CONF_FALLBACK_AGENT)
        return None if agent in (self.entity_id, HOME_ASSISTANT_AGENT) else agent

    async def _async_ask_home_assistant(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Let Home Assistant handle the sentence. None if it did not get it."""
        text = await conversation.async_handle_sentence_triggers(
            self.hass, user_input, chat_log
        )
        if text is not None:
            response = intent.IntentResponse(language=user_input.language)
            response.async_set_speech(text)
            return ConversationResult(response, chat_log.conversation_id)

        # Exact matches only if there is an agent that can do better than guessing,
        # the same order as in a voice assistant without us. Never try both here:
        # Home Assistant caches a failed exact match and then stops looking.
        if self._fallback_agent:
            matched = await conversation.async_handle_intents(
                self.hass, user_input, chat_log
            )
            return (
                ConversationResult(matched, chat_log.conversation_id)
                if matched
                else None
            )

        result = await self._async_converse(user_input, chat_log, HOME_ASSISTANT_AGENT)
        if result.response.error_code is intent.IntentResponseErrorCode.NO_INTENT_MATCH:
            return None
        return result

    async def _async_ask_agent(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Pass the sentence on to the agent the user picked."""
        agent = self._fallback_agent
        assert agent is not None
        try:
            result = await self._async_converse(user_input, chat_log, agent)
        except Exception:
            # Whatever happens in there, the person deserves an answer
            _LOGGER.exception("Agent %s failed", agent)
            response = intent.IntentResponse(language=user_input.language)
            responder = self._entry.runtime_data.responder
            response.async_set_error(
                intent.IntentResponseErrorCode.UNKNOWN,
                responder.choose("failed", user_input.language) or "",
            )
            return ConversationResult(response, chat_log.conversation_id)
        if result.continue_conversation:
            self._waiting.add(chat_log.conversation_id)
        return result

    async def _async_converse(
        self, user_input: ConversationInput, chat_log: ChatLog, agent_id: str
    ) -> ConversationResult:
        """Hand the sentence to another agent."""
        return await conversation.async_converse(
            hass=self.hass,
            text=user_input.text,
            conversation_id=chat_log.conversation_id,
            context=user_input.context,
            language=user_input.language,
            agent_id=agent_id,
            device_id=user_input.device_id,
            satellite_id=user_input.satellite_id,
            extra_system_prompt=user_input.extra_system_prompt,
        )

    def _reword(self, response: intent.IntentResponse, language: str) -> None:
        """Replace the text of a successful command."""
        if (occasion := find_occasion(response)) is None:
            return
        text = self._entry.runtime_data.responder.choose(
            occasion.key, language, occasion.values
        )
        if text is not None:
            response.async_set_speech(text)

    def _is_chatter(self, user_input: ConversationInput) -> bool:
        """Return whether nobody was talking to us."""
        options = self._entry.options
        packs = self._entry.runtime_data.packs
        pack = packs[pick_language(packs, user_input.language)]
        return is_chatter(
            user_input.text,
            mode=options.get(CONF_FILTER, FILTER_NORMAL),
            fillers=[*pack["fillers"], *options.get(CONF_EXTRA_FILLERS, [])],
            max_words=options.get(CONF_MAX_WORDS, DEFAULT_MAX_WORDS),
        )

    def _unrecognized(self, user_input: ConversationInput) -> intent.IntentResponse:
        """Answer something nobody understood, usually by saying nothing."""
        response = intent.IntentResponse(language=user_input.language)
        text = ""
        if (
            self._entry.options.get(CONF_UNRECOGNIZED, UNRECOGNIZED_SILENT)
            == UNRECOGNIZED_REPLY
            and normalize(user_input.text)
            and not self._is_chatter(user_input)
        ):
            responder = self._entry.runtime_data.responder
            text = responder.choose("not_understood", user_input.language) or ""
        # An empty text makes the pipeline skip speech altogether
        response.async_set_speech(text)
        return response
