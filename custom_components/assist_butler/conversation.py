"""The conversation agent."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
import logging
from time import monotonic
from typing import Literal, override

from homeassistant.components import conversation
from homeassistant.components.conversation import (
    HOME_ASSISTANT_AGENT,
    AssistantContent,
    ChatLog,
    ConversationEntity,
    ConversationInput,
    ConversationResult,
    async_get_chat_log,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.chat_session import async_get_chat_session
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry, choices, covers, dim, rooms, status, styles
from .asking import yes_or_no
from .chatter import (
    for_agent,
    is_chatter,
    is_number,
    last_question,
    normalize,
    without_wake_word,
)
from .climate import async_set
from .const import (
    CONF_AGENT_NAMES,
    CONF_DAYLIGHT,
    CONF_EXTRA_COMMANDS,
    CONF_EXTRA_FILLERS,
    CONF_FALLBACK_AGENT,
    CONF_FILTER,
    CONF_HINTS,
    CONF_HOME_AI,
    CONF_INTERPRETER,
    CONF_KEEP_MISSED,
    CONF_LEARN,
    CONF_MAX_WORDS,
    CONF_THINK_ALOUD,
    CONF_UNRECOGNIZED,
    DEFAULT_MAX_WORDS,
    DOMAIN,
    FILTER_NORMAL,
    SILENT_MARK,
    SUGGEST_OFF,
    SUGGEST_SWITCHING,
    UNRECOGNIZED_REPLY,
    UNRECOGNIZED_SILENT,
)
from .examine import as_input
from .expect import ANSWER_SOON, async_elsewhere
from .follow import Step
from .interpreter import (
    CHATTER,
    COMMAND,
    HOME,
    IMPOSSIBLE,
    KNOWLEDGE,
    QUESTION,
    InterpreterError,
    allowed_commands,
    allowed_patterns,
    async_interpret,
    compile_command,
    speaker_area_name,
)
from .labels import NEVER, READ, add, never, readable
from .music import Request, async_play
from .named import Named, choose, complete, once_more
from .occasions import ALREADY, Occasion, already, find_occasion
from .phrases import Phrase
from .questions import QuestionError, async_answer
from .readable import (
    Suggestion,
    async_named_device,
    chosen,
    expose,
    may_offer,
    mentioned,
    not_exposed,
    suggest,
    suggest_mode,
)
from .responses import pick_language
from .styles import address, characters
from .thinking import ThinkingAloud

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0

# Who is being asked about which sentence in this call chain. An automation or
# agent may hand its sentence back to us; asking the same one again would go on
# forever.
_ASKING: ContextVar[frozenset[tuple[str, str]]] = ContextVar(
    f"{DOMAIN}_asking", default=frozenset()
)
_HOME_ASSISTANT = "home_assistant"
_INTERPRETER = "interpreter"
_HOME_AI = "home_ai"
_AGENT = "agent"
_SUGGESTION = "suggestion"
_LEARNED = "learned"
_PHRASE = "phrase"
_NOBODY = "nobody"
# Speech slot with what the interpreter made of a sentence
_COMMANDS = f"{DOMAIN}_commands"
# Speech slot for a command that changed nothing
_ALREADY = f"{DOMAIN}_already"
# Speech slot for a text that may ask something: if it does, listen
_MAY_ASK = f"{DOMAIN}_may_ask"
# What was confirmed in our words, so that a remark may follow
_OCCASION = f"{DOMAIN}_occasion"

# How long the interpreter waits for an answer to its question, and how often it asks
_ANSWER_WITHIN = 60
_MAX_QUESTIONS = 3
# Whoever wants the shutter closed does not want to be asked all the time
_KEEP_CLOSED = 3600


def _place(user_input: ConversationInput, chat_log: ChatLog) -> str:
    """Where somebody speaks. In a chat window that is the conversation."""
    return user_input.device_id or chat_log.conversation_id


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
        # Questions of the interpreter by conversation: when, and what was said
        self._questions: dict[str, tuple[float, list[tuple[str, str]]]] = {}
        # Sentences we offered to pass on to the agent
        self._offers: dict[str, str] = {}
        # Values we asked to be allowed to read, and the question they are for
        self._readings: dict[str, tuple[str, list[Suggestion]]] = {}
        # Devices we asked to be allowed to switch, and the command they are for
        self._switching: dict[str, tuple[str, Suggestion]] = {}
        # Devices we asked about: "What should I do with the lamp?"
        self._unfinished: dict[str, str] = {}
        # Conversations in which we asked to hear the sentence again, and when
        self._again: dict[str, float] = {}
        # Devices of the same name in several rooms
        self._rooms: dict[str, Named] = {}
        # Lights to choose from
        self._dims: dict[str, dim.Plan] = {}
        # Shutters we offered to open, and the sentence that was about light
        self._closed: dict[str, tuple[list[str], str]] = {}
        # Where they should rather stay closed, and since when
        self._keep_closed: dict[str, float] = {}
        # Conversations in which we asked what else there is to do, and when
        self._more: dict[str, float] = {}
        # Commands that did not fit our question, until somebody confirms them
        self._unsure: dict[str, str] = {}
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Be there for the settings, too."""
        await super().async_added_to_hass()
        self._entry.runtime_data.try_out = self._async_try_out

    async def _async_try_out(
        self, phrase: Phrase, device_id: str | None, satellite_id: str | None
    ) -> str:
        """Do what an own sentence is for, and return what would be said."""
        user_input = replace(
            as_input(self.hass, phrase.name, device_id, satellite_id),
            agent_id=self.entity_id,
        )
        with (
            async_get_chat_session(self.hass) as session,
            async_get_chat_log(self.hass, session, user_input) as chat_log,
            _asking(_PHRASE, phrase.name),
        ):
            result = await self._async_do_phrase(phrase, user_input, chat_log)
            # An offer to expose a device cannot be answered in the settings
            self._questions.pop(chat_log.conversation_id, None)
            self._switching.pop(chat_log.conversation_id, None)
        return result.response.speech.get("plain", {}).get("speech") or ""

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
        if not self._phrase(user_input.text):
            pack = self._entry.runtime_data.pack(user_input.language)
            said = without_wake_word(user_input.text, pack)
            user_input = replace(user_input, text=said)
        sentence = normalize(user_input.text)
        result: ConversationResult | None = None
        handled_by = _NOBODY

        # The agent asked something back: even a mere "yes" is for them
        waiting = chat_log.conversation_id in self._waiting
        self._waiting.discard(chat_log.conversation_id)
        asked_at = self._questions.get(chat_log.conversation_id, (0.0, []))[0]
        history = self._take_questions(chat_log.conversation_id)
        unsure = self._unsure.pop(chat_log.conversation_id, None)
        offer = self._offers.pop(chat_log.conversation_id, None)
        reading = self._readings.pop(chat_log.conversation_id, None)
        switching = self._switching.pop(chat_log.conversation_id, None)
        unfinished = self._unfinished.pop(chat_log.conversation_id, None)
        room = self._rooms.pop(chat_log.conversation_id, None)
        lights = self._dims.pop(chat_log.conversation_id, None)
        closed = self._closed.pop(chat_log.conversation_id, None)
        asked_again = self._asked_before(self._again, chat_log.conversation_id)
        # "It's off already. What else can I do?"
        anything_else = self._asked_before(self._more, chat_log.conversation_id)
        asked = waiting or bool(history)
        if (asked or anything_else or asked_again) and (
            result := await self._async_hush(user_input, chat_log, asked)
        ):
            return self._finish(result, _NOBODY, chat_log)

        def keep_open() -> None:
            """The question has not been answered yet."""
            key = chat_log.conversation_id
            self._questions[key] = (monotonic(), history)
            for open_ones, value in (
                (self._offers, offer),
                (self._readings, reading),
                (self._switching, switching),
                (self._unfinished, unfinished),
                (self._rooms, room),
                (self._dims, lights),
                (self._closed, closed),
            ):
                if value:
                    open_ones[key] = value

        if history and unsure:
            answer = self._yes_or_no(user_input)
            if answer or sentence == normalize(unsure):
                # As if nothing had been asked before
                user_input = replace(user_input, text=unsure)
                sentence = normalize(unsure)
                history, asked_again = [], False
                offer = reading = switching = unfinished = room = lights = None
                closed = None
            elif answer is False:
                keep_open()
                response = intent.IntentResponse(language=user_input.language)
                response.async_set_speech(last_question(history[-1][1]))
                return self._finish(
                    ConversationResult(
                        response, chat_log.conversation_id, continue_conversation=True
                    ),
                    _NOBODY,
                    chat_log,
                )
        if (
            history
            and switching
            and (answer := self._yes_or_no(user_input)) is not None
        ):
            return await self._async_switch(answer, *switching, user_input, chat_log)
        if (
            history
            and room
            and (result := await self._async_in_room(room, user_input, chat_log))
        ):
            return result
        if (
            history
            and lights
            and (result := await self._async_which(lights, user_input, chat_log))
        ):
            return result
        if (
            history
            and closed
            and (result := await self._async_open(*closed, user_input, chat_log))
        ):
            return result
        if (
            history
            and sentence
            and not waiting
            and await async_elsewhere(
                self.hass,
                self._entry,
                user_input,
                history,
                self._choice(lights, room, switching, closed),
            )
        ):
            soon = monotonic() - asked_at < ANSWER_SOON
            if soon and (result := self._ask_meant(user_input, chat_log)):
                keep_open()
                return self._finish(result, _NOBODY, chat_log)
            if not soon:
                # Nobody answered, and now it is about something new
                history, asked_again = [], False
                offer = reading = switching = unfinished = room = lights = None
                closed = None
        if history and (
            result := await self._async_guess(lights, room, user_input, chat_log)
        ):
            return result
        if (
            history
            and unfinished
            and (result := await self._async_finish(unfinished, user_input, chat_log))
        ):
            return result
        if (
            history
            and reading
            and (result := await self._async_decide(*reading, user_input, chat_log))
        ):
            return result
        if history and offer and (answer := self._yes_or_no(user_input)) is not None:
            if not answer:
                return self._finish(
                    self._quiet(user_input.language, chat_log), _NOBODY, chat_log
                )
            # "Yes" was meant for the question before
            user_input = replace(user_input, text=offer)
            sentence = normalize(offer)
            waiting = True
        elif (
            self._fallback_agent
            and not waiting
            and (request := self._for_agent(user_input))
        ):
            # "Ask Jeeves why the sky is blue"
            user_input = replace(user_input, text=request)
            sentence = normalize(request)
            waiting = True
        # Asked twice: that may be the answer, or the command from the beginning
        expected = waiting or (bool(history) and not asked_again)
        # Whoever says it again after a question does not need the AI for it
        if (
            history
            and not waiting
            and (result := self._change_style(user_input, chat_log))
        ):
            return self._finish(result, _HOME_ASSISTANT, chat_log)
        if (
            history
            and not waiting
            and (result := await self._async_dim(user_input, chat_log))
        ):
            return self._finish(result, _HOME_ASSISTANT, chat_log)
        if (
            history
            and not waiting
            and (result := await self._async_ask_with_name(user_input, chat_log))
        ):
            self._reword(result.response, user_input.language)
            return self._finish(result, _HOME_ASSISTANT, chat_log)
        if anything_else and self._yes_or_no(user_input) is False:
            return self._finish(
                self._quiet(user_input.language, chat_log), _NOBODY, chat_log
            )

        if sentence and not expected and (phrase := self._phrase(sentence)):
            # Its own actions may say the same sentence to us
            with _asking(_PHRASE, phrase.name) as allowed:
                if allowed:
                    result = await self._async_do_phrase(phrase, user_input, chat_log)
                    return self._finish(result, _PHRASE, chat_log)

        if sentence and not expected:
            with _asking(_HOME_ASSISTANT, sentence) as allowed:
                if allowed:
                    result = await self._async_ask_home_assistant(user_input, chat_log)
                    if result is None or result.response.error_code in (
                        intent.IntentResponseErrorCode.NO_INTENT_MATCH,
                        intent.IntentResponseErrorCode.NO_VALID_TARGETS,
                    ):
                        named = await self._async_ask_with_name(user_input, chat_log)
                        result = named or result
            if result is not None:
                offered = chat_log.conversation_id in self._switching
                handled_by = _SUGGESTION if offered else _HOME_ASSISTANT
                self._reword(result.response, user_input.language)

        if result is None and not expected and self._objects(user_input):
            self._entry.runtime_data.memory.object(user_input.device_id)
            result = self._say("forgotten", user_input.language, chat_log)
            return self._finish(result, _LEARNED, chat_log)

        meant_for_us = bool(sentence) and (
            expected or bool(history) or not self._is_chatter(user_input)
        )
        ask_agent = meant_for_us
        if result is None and meant_for_us and not expected:
            result = await self._async_offer_switching(user_input, chat_log)
            if result is not None:
                handled_by = _SUGGESTION
        if result is None and meant_for_us and self._interpreter and not waiting:
            # Not within itself: an automation may hand us the new sentence
            with _asking(_INTERPRETER, "") as allowed:
                if allowed:
                    result, handled_by = await self._async_ask_interpreter(
                        user_input, chat_log, history
                    )
                    ask_agent = handled_by == _AGENT
                    if result is None:
                        handled_by = _NOBODY

        if result is None and ask_agent and self._fallback_agent:
            with _asking(_AGENT, sentence) as allowed:
                if allowed:
                    result = await self._async_ask_agent(user_input, chat_log)
                    handled_by = _AGENT

        if (
            handled_by == _NOBODY
            and meant_for_us
            and not expected
            and (asked := self._ask_what(user_input, chat_log))
        ):
            result, handled_by = asked, _INTERPRETER

        if handled_by == _NOBODY and meant_for_us and not expected:
            self._note_missed(user_input)

        if result is None and anything_else:
            # Probably not an answer to our question, but the television
            result = self._quiet(user_input.language, chat_log)
        if result is None:
            response = self._unrecognized(user_input, answering=bool(history))
            speech = response.speech["plain"]["speech"]
            # Keep listening, but only once: it may be the radio
            listen = bool(speech) and not asked_again
            if listen:
                conversation_id = chat_log.conversation_id
                self._again[conversation_id] = monotonic()
                if history:
                    keep_open()
                    response.async_set_speech(
                        f"{speech} {last_question(history[-1][1])}"
                    )
            elif speech.rstrip().endswith("?"):
                # No question if nobody is going to listen
                text = self._words(Occasion("failed"), user_input.language)
                response.async_set_speech(text or "")
            result = ConversationResult(
                response, chat_log.conversation_id, continue_conversation=listen
            )

        return self._finish(result, handled_by, chat_log)

    def _note_missed(self, user_input: ConversationInput) -> None:
        """Keep a sentence for the settings, unless that is not wanted."""
        if self._entry.options.get(CONF_KEEP_MISSED, True):
            self._entry.runtime_data.missed.note(
                user_input.text,
                speaker_area_name(self.hass, user_input.device_id) or "",
            )

    def _ask_what(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Ask back if a device was named, but nobody knows what for."""
        excluded = never(self.hass, self._entry)
        if (name := mentioned(self.hass, user_input.text, excluded)) is None:
            return None
        language = user_input.language
        text = self._words(Occasion("ask_what", {"name": name}), language)
        if not text:
            return None
        conversation_id = chat_log.conversation_id
        self._questions[conversation_id] = (
            monotonic(),
            [(user_input.text.strip(), text)],
        )
        self._unfinished[conversation_id] = name
        response = intent.IntentResponse(language=language)
        response.async_set_speech(text)
        return ConversationResult(response, conversation_id, continue_conversation=True)

    async def _async_finish(
        self, name: str, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Put the device and the answer together: "lamp" and "on"."""
        language = user_input.language
        answer = normalize(user_input.text)
        if not answer or self._yes_or_no(user_input) is False:
            return self._finish(self._quiet(language, chat_log), _NOBODY, chat_log)
        # The answer may be complete: "turn the lamp on"
        if f" {normalize(name)} " not in f" {answer} ":
            answer = f"{name} {answer}"
        with _asking(_HOME_ASSISTANT, normalize(answer)) as allowed:
            result = (
                await self._async_ask_home_assistant(
                    replace(user_input, text=answer), chat_log
                )
                if allowed
                else None
            )
        if result is None:
            return None
        self._reword(result.response, language)
        return self._finish(result, _HOME_ASSISTANT, chat_log)

    def _finish(
        self, result: ConversationResult, handled_by: str, chat_log: ChatLog
    ) -> ConversationResult:
        """Note who was responsible, and keep the conversation complete."""
        response = result.response
        # For anyone who evaluates pipeline runs; never spoken
        slots = {**response.speech_slots, DOMAIN: handled_by}
        speech = response.speech.get("plain", {}).get("speech") or ""
        if speech and (occasion := slots.pop(_OCCASION, None)):
            more, asks = self._entry.runtime_data.responder.follow(
                occasion, response.language, speech
            )
            if more:
                speech = f"{speech} {more}"
                response.async_set_speech(speech)
            if asks:
                slots[_MAY_ASK] = True
        response.async_set_speech_slots(slots)
        listen = result.continue_conversation
        if _MAY_ASK in response.speech_slots and speech.rstrip().endswith("?"):
            self._more[chat_log.conversation_id] = monotonic()
            listen = True
        if chat_log.content[-1].role != "assistant":
            chat_log.async_add_assistant_content_without_tools(
                AssistantContent(agent_id=self.entity_id, content=speech)
            )
        return ConversationResult(
            response=response,
            conversation_id=chat_log.conversation_id,
            continue_conversation=listen,
        )

    @property
    def _fallback_agent(self) -> str | None:
        """The agent for everything Home Assistant does not understand."""
        agent = self._entry.options.get(CONF_FALLBACK_AGENT)
        return None if agent in (self.entity_id, HOME_ASSISTANT_AGENT) else agent

    @property
    def _interpreter(self) -> str | None:
        """The AI that rewrites what Home Assistant does not understand."""
        return self._entry.options.get(CONF_INTERPRETER)

    def _take_questions(self, conversation_id: str) -> list[tuple[str, str]]:
        """Return what the interpreter is waiting for, and forget old questions."""
        now = monotonic()
        self._questions = {
            key: value
            for key, value in self._questions.items()
            if now - value[0] < _ANSWER_WITHIN
        }
        return self._questions.pop(conversation_id, (now, []))[1]

    @staticmethod
    def _asked_before(asked: dict[str, float], conversation_id: str) -> bool:
        """Whether we asked in this conversation, and forget about the old ones."""
        now = monotonic()
        for key in [k for k, v in asked.items() if now - v >= _ANSWER_WITHIN]:
            del asked[key]
        return asked.pop(conversation_id, None) is not None

    async def _async_ask_interpreter(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
        history: list[tuple[str, str]],
    ) -> tuple[ConversationResult | None, str]:
        """Have the sentence rewritten and carried out.

        Returns the result and who is responsible for it. Without a result that
        is who should be asked next.
        """
        assert self._interpreter is not None
        options = self._entry.options
        packs = self._entry.runtime_data.packs
        language = user_input.language
        pack_language = pick_language(packs, language)
        key = None if history else self._learning_key(user_input)
        if key and (result := await self._async_recall(key, user_input, chat_log)):
            return result, _LEARNED
        # What was just switched, for sentences we do not know ourselves
        recent, place = self._entry.runtime_data.recent, _place(user_input, chat_log)
        hints, about = options.get(CONF_HINTS) or "", []
        if own_words := recent.names(place):
            follow = packs[pack_language]["follow"]
            names = "|".join(own_words)
            state = follow["on" if recent.is_on(place) else "off"]
            hints += "\n" + follow["context"].format(
                names=", ".join(own_words), state=state
            )
            about = [follow["command"].replace("{names}", names)]
        try:
            meaning = await async_interpret(
                self.hass,
                self._interpreter,
                pack=packs[pack_language],
                own_language=language.lower().startswith(pack_language),
                language=language,
                extra_commands=[*self._extra_commands(language), *about],
                hints=hints,
                history=history,
                sentence=user_input.text.strip(),
                device_id=user_input.device_id,
                context=user_input.context,
                home_questions=bool(options.get(CONF_HOME_AI)),
                address=self._address(pack_language),
            )
        except InterpreterError as err:
            # The sentence itself only goes into the log if somebody asks for it
            _LOGGER.warning("%s was no help: %s", self._interpreter, err)
            _LOGGER.debug("The sentence was: %s", user_input.text)
            if self._fallback_agent:
                return None, _AGENT
            return self._say("failed", language, chat_log), _INTERPRETER

        if any(
            compile_command(pattern).fullmatch(command)
            for pattern in about
            for command in meaning.commands
        ):
            # Next time it may be about another lamp
            key = None
        if meaning.kind == COMMAND:
            result, flawless = await self._async_carry_out(
                meaning.commands, user_input, chat_log
            )
            offered = chat_log.conversation_id in self._switching
            if not flawless and not offered and not history:
                self._note_missed(user_input)
            if key and flawless:
                self._entry.runtime_data.memory.learn(
                    key, meaning.commands, user_input.device_id
                )
            return result, _SUGGESTION if offered else _INTERPRETER
        if meaning.kind == QUESTION and len(history) < _MAX_QUESTIONS:
            self._questions[chat_log.conversation_id] = (
                monotonic(),
                [*history, (user_input.text.strip(), meaning.question)],
            )
            response = intent.IntentResponse(language=language)
            response.async_set_speech(meaning.question)
            return (
                ConversationResult(
                    response, chat_log.conversation_id, continue_conversation=True
                ),
                _INTERPRETER,
            )
        if meaning.kind == HOME and options.get(CONF_HOME_AI):
            question = meaning.question or user_input.text.strip()
            result = self._suggest(
                question, meaning.measure, user_input, chat_log, unless_known=True
            )
            if result is not None:
                return result, _SUGGESTION
            return await self._async_ask_home_ai(
                question, meaning.measure, user_input, chat_log
            )
        if meaning.kind == IMPOSSIBLE:
            if not history:
                self._note_missed(user_input)
            return self._say("not_possible", language, chat_log), _INTERPRETER
        if meaning.kind == CHATTER and not history:
            return self._quiet(language, chat_log), _NOBODY
        return None, _AGENT if meaning.kind == KNOWLEDGE else _NOBODY

    def _phrase(self, sentence: str) -> Phrase | None:
        """The own sentence that was said."""
        phrases = self._entry.runtime_data.phrases
        return next((p for p in phrases if p.matches(sentence)), None)

    async def _async_do_phrase(
        self, phrase: Phrase, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Do what an own sentence is for."""
        language = user_input.language
        result = self._say("phrase_done", language, chat_log)
        flawless = True
        if phrase.commands:
            result, flawless = await self._async_carry_out(
                phrase.commands, user_input, chat_log
            )
        worked = await phrase.async_run(
            {
                "sentence": user_input.text.strip(),
                "device_id": user_input.device_id,
                "satellite_id": user_input.satellite_id,
                "area": speaker_area_name(self.hass, user_input.device_id),
            },
            user_input.context,
        )
        if not worked:
            key = "partly_failed" if phrase.commands and flawless else "failed"
            return self._say(key, language, chat_log)
        if flawless and (reply := phrase.reply()) is not None:
            response = result.response
            response.async_set_speech("" if reply == SILENT_MARK else reply)
            response.async_set_speech_slots({**response.speech_slots, _MAY_ASK: True})
        return result

    def _learning_key(
        self, user_input: ConversationInput
    ) -> tuple[str, str, str] | None:
        """What a sentence is remembered by. None if it should not be."""
        if not self._entry.options.get(CONF_LEARN, False):
            return None
        packs = self._entry.runtime_data.packs
        sentence = normalize(user_input.text)
        pack = packs[pick_language(packs, user_input.language)]
        # "Turn it off again" is about something else every time
        if set(sentence.split()) & set(pack["refers_back"]):
            return None
        area = speaker_area_name(self.hass, user_input.device_id) or ""
        return (sentence, area, user_input.language)

    async def _async_recall(
        self,
        key: tuple[str, str, str],
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult | None:
        """Carry out what a sentence meant before. None if that is not known."""
        memory = self._entry.runtime_data.memory
        if (commands := memory.recall(key)) is None:
            return None
        packs = self._entry.runtime_data.packs
        pack_language = pick_language(packs, user_input.language)
        allowed = allowed_patterns(
            self.hass,
            allowed_commands(
                packs[pack_language],
                user_input.language.lower().startswith(pack_language),
                self._extra_commands(user_input.language),
            ),
        )
        if not all(any(p.fullmatch(c) for p in allowed) for c in commands):
            # An area was renamed, or the command is not allowed any more
            memory.forget([key])
            return None
        result, flawless = await self._async_carry_out(commands, user_input, chat_log)
        if flawless:
            memory.learn(key, commands, user_input.device_id)
        else:
            memory.forget([key])
        return result

    def _objects(self, user_input: ConversationInput) -> bool:
        """Whether somebody says that the sentence before was misunderstood."""
        if not self._entry.runtime_data.memory.can_object(user_input.device_id):
            return False
        packs = self._entry.runtime_data.packs
        pack = packs[pick_language(packs, user_input.language)]
        words = set(normalize(user_input.text).split())
        objections = {*pack["no"], *pack["wrong"]}
        return bool(words & objections) and words <= {
            *objections,
            *pack["wrong_more"],
            *pack["fillers"],
        }

    def _thinking_aloud(
        self, occasion: str, user_input: ConversationInput, chat_log: ChatLog
    ) -> ThinkingAloud:
        """Bridge the silence while an AI is working, if that is wanted."""

        def choose_text() -> str | None:
            return self._words(Occasion(occasion), user_input.language)

        wanted = self._entry.options.get(CONF_THINK_ALOUD, False)
        return ThinkingAloud(self.hass, chat_log, choose_text if wanted else None)

    async def _async_ask_home_ai(
        self,
        question: str,
        measure: str | None,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> tuple[ConversationResult, str]:
        """Have a question about the home answered from its values."""
        with self._thinking_aloud("thinking_home", user_input, chat_log) as thinking:
            result, handled_by = await self._async_read_and_answer(
                question, measure, user_input, chat_log
            )
            thinking.answer(result)
        return result, handled_by

    async def _async_read_and_answer(
        self,
        question: str,
        measure: str | None,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> tuple[ConversationResult, str]:
        """Ask the AI for the home. If it does not know, offer something else."""
        options = self._entry.options
        packs = self._entry.runtime_data.packs
        language = user_input.language
        pack_language = pick_language(packs, language)
        try:
            text = await async_answer(
                self.hass,
                options[CONF_HOME_AI],
                pack=packs[pack_language],
                question=question,
                extra=readable(self.hass, self._entry),
                excluded=never(self.hass, self._entry),
                hints=options.get(CONF_HINTS) or "",
                speaker_area=speaker_area_name(self.hass, user_input.device_id),
                context=user_input.context,
                address=self._address(pack_language),
            )
        except QuestionError as err:
            _LOGGER.info("A question about the home was not answered: %s", err)
            suggestion = self._suggest(
                question, measure, user_input, chat_log, unless_known=False
            )
            if suggestion is not None:
                return suggestion, _SUGGESTION
            if not self._fallback_agent:
                return self._say("no_answer", language, chat_log), _HOME_AI
            result = self._say("offer_agent", language, chat_log)
            asked = result.response.speech["plain"]["speech"]
            self._questions[chat_log.conversation_id] = (
                monotonic(),
                [(question, asked)],
            )
            self._offers[chat_log.conversation_id] = question
            return (
                ConversationResult(
                    result.response,
                    chat_log.conversation_id,
                    continue_conversation=True,
                ),
                _HOME_AI,
            )
        response = intent.IntentResponse(language=language)
        response.async_set_speech(text)
        return ConversationResult(response, chat_log.conversation_id), _HOME_AI

    def _suggest(
        self,
        question: str,
        measure: str | None,
        user_input: ConversationInput,
        chat_log: ChatLog,
        *,
        unless_known: bool,
    ) -> ConversationResult | None:
        """Offer to read a value that is not available yet. None if there is none."""
        if suggest_mode(self._entry.options) == SUGGEST_OFF:
            return None
        found = suggest(
            self.hass, self._entry, question, measure, unless_known=unless_known
        )
        if not found:
            return None
        names = {"name": found[0].name, "other": found[-1].name}
        key = "offer_reading" if len(found) == 1 else "offer_reading_choice"
        text = self._words(Occasion(key, names), user_input.language) or ""
        conversation_id = chat_log.conversation_id
        self._questions[conversation_id] = (monotonic(), [(question, text)])
        self._readings[conversation_id] = (question, found)
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(text)
        return ConversationResult(response, conversation_id, continue_conversation=True)

    async def _async_decide(
        self,
        question: str,
        suggestions: list[Suggestion],
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult | None:
        """Handle the answer to a suggestion. None if it was something else."""
        packs = self._entry.runtime_data.packs
        language = user_input.language
        picked = chosen(
            user_input.text, suggestions, packs[pick_language(packs, language)]
        )
        if not picked:
            answer = self._yes_or_no(user_input)
            if answer is None:
                return None
            if not answer:
                add(self.hass, self._entry, NEVER, [s.entity_id for s in suggestions])
                return self._finish(self._quiet(language, chat_log), _NOBODY, chat_log)
            picked = suggestions
        add(self.hass, self._entry, READ, [s.entity_id for s in picked])
        result, handled_by = await self._async_ask_home_ai(
            question, None, user_input, chat_log
        )
        return self._finish(result, handled_by, chat_log)

    async def _async_offer_switching(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
        device: Suggestion | None = None,
    ) -> ConversationResult | None:
        """Offer to switch a device that is not exposed. None if there is none."""
        if suggest_mode(self._entry.options) != SUGGEST_SWITCHING:
            return None
        device = await async_named_device(self.hass, self._entry, user_input) or device
        if device is None or not may_offer(self.hass, self._entry, device):
            return None
        language = user_input.language
        text = self._words(Occasion("offer_switching", {"name": device.name}), language)
        conversation_id = chat_log.conversation_id
        self._questions[conversation_id] = (
            monotonic(),
            [(user_input.text.strip(), text or "")],
        )
        self._switching[conversation_id] = (user_input.text, device)
        response = intent.IntentResponse(language=language)
        response.async_set_speech(text or "")
        return ConversationResult(response, conversation_id, continue_conversation=True)

    async def _async_switch(
        self,
        allowed: bool,
        command: str,
        device: Suggestion,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Expose the device and carry out the command, or do not ask again."""
        language = user_input.language
        if not allowed:
            add(self.hass, self._entry, NEVER, [device.entity_id])
            return self._finish(self._quiet(language, chat_log), _NOBODY, chat_log)
        expose(self.hass, device.entity_id)
        result = await self._async_ask_home_assistant(
            replace(user_input, text=command), chat_log
        )
        if result is None:
            result = self._say("failed", language, chat_log)
        else:
            self._reword(result.response, language)
        return self._finish(result, _HOME_ASSISTANT, chat_log)

    def _address(self, pack_language: str) -> str:
        """How the chosen style speaks to people, as a rule for an AI."""
        packs = self._entry.runtime_data.packs
        return address(self._entry.options, packs[pack_language], packs.values())

    def _for_agent(self, user_input: ConversationInput) -> str | None:
        """Return the request if somebody asked for the agent by name."""
        packs = self._entry.runtime_data.packs
        return for_agent(
            user_input.text,
            packs[pick_language(packs, user_input.language)]["ask"],
            self._entry.options.get(CONF_AGENT_NAMES, []),
        )

    def _yes_or_no(self, user_input: ConversationInput) -> bool | None:
        """Return whether a sentence agrees or declines, None if it says more."""
        packs = self._entry.runtime_data.packs
        pack = packs[pick_language(packs, user_input.language)]
        return yes_or_no(user_input.text, pack)

    def _quiet(self, language: str, chat_log: ChatLog) -> ConversationResult:
        """Say nothing at all."""
        response = intent.IntentResponse(language=language)
        response.async_set_speech("")
        return ConversationResult(response, chat_log.conversation_id)

    def _say(
        self, occasion: str, language: str, chat_log: ChatLog
    ) -> ConversationResult:
        """Answer without having done anything."""
        response = intent.IntentResponse(language=language)
        response.async_set_speech(self._words(Occasion(occasion), language) or "")
        return ConversationResult(response, chat_log.conversation_id)

    async def _async_carry_out(
        self,
        commands: tuple[str, ...],
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> tuple[ConversationResult, bool]:
        """Give commands to Home Assistant and sum up how it went.

        Also returns whether everything worked.
        """
        language = user_input.language
        responses: list[intent.IntentResponse] = []
        unavailable = problems = partly = 0
        for command in commands:
            result = None
            try:
                with _asking(_HOME_ASSISTANT, normalize(command)) as allowed:
                    if allowed:
                        result = await self._async_ask_home_assistant(
                            replace(user_input, text=command), chat_log
                        )
            except Exception:
                # The other rooms still want their light
                _LOGGER.exception("Carrying out a command failed")
                problems += 1
                continue
            if result is None:
                # The wording is fine, so there is nothing it applies to
                _LOGGER.debug("Nothing Assist may use for: %s", command)
                unavailable += 1
            elif result.response.response_type is intent.IntentResponseType.ERROR:
                problems += 1
            else:
                responses.append(result.response)

        if unavailable and len(commands) == 1:
            offer = await self._async_offer_switching(
                replace(user_input, text=commands[0]),
                chat_log,
                self._not_exposed(commands),
            )
            if offer is not None:
                return offer, False

        # The same occasion several times is mentioned once
        spoken: dict[str, tuple[Occasion, str]] = {}
        texts: list[str] = []
        for response in responses:
            occasion = self._occasion(response)
            text = response.speech.get("plain", {}).get("speech") or ""
            if occasion is None:
                texts.append(text)
            elif occasion.key in ("failed", "partly_failed"):
                problems += 1
                partly += occasion.key == "partly_failed"
            elif occasion.key in spoken:
                # So do not mention only the first of the rooms
                spoken[occasion.key] = (Occasion(occasion.key), text)
            else:
                spoken[occasion.key] = (occasion, text)
        if texts or not ALREADY.issuperset(spoken):
            # Something was done, so nobody needs to hear what was not necessary
            spoken = {k: v for k, v in spoken.items() if k not in ALREADY}
        for occasion, text in spoken.values():
            words = self._words(occasion, language)
            texts.append(text if words is None else words)

        summary = intent.IntentResponse(language=language)
        summary.async_set_results(
            success_results=[t for r in responses for t in r.success_results],
            failed_results=[t for r in responses for t in r.failed_results],
        )
        if problems or unavailable:
            if texts or spoken or partly:
                key = "partly_failed"
            else:
                key = "failed" if problems else "not_available"
            values = {}
            if key == "not_available" and (device := self._not_exposed(commands)):
                key, values = "not_exposed", {"name": device.name}
            texts.append(self._words(Occasion(key, values), language) or "")
        summary.async_set_speech(" ".join(dict.fromkeys(t for t in texts if t)))
        slots = {_COMMANDS: " | ".join(commands)}
        if spoken and not problems and not unavailable and ALREADY.issuperset(spoken):
            slots[_ALREADY] = next(iter(spoken))
            slots[_MAY_ASK] = True
        elif (
            len(commands) == len(responses) == 1
            and not problems
            and _MAY_ASK in responses[0].speech_slots
        ):
            # The answer of an automation is passed on as it is
            slots[_MAY_ASK] = True
        if len(spoken) == 1 and len(texts) == 1 and not problems and not unavailable:
            slots[_OCCASION] = next(iter(spoken))
        summary.async_set_speech_slots(slots)
        return (
            ConversationResult(summary, chat_log.conversation_id),
            not problems and not unavailable,
        )

    def _not_exposed(self, commands: tuple[str, ...]) -> Suggestion | None:
        """The device a single command was about, if it is not exposed."""
        packs = self._entry.runtime_data.packs
        pack = packs[pick_language(packs, self.hass.config.language)]
        if len(commands) != 1:
            return None
        declined = never(self.hass, self._entry)
        return not_exposed(self.hass, commands[0], pack["domains"], declined)

    async def _async_ask_home_assistant(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Let Home Assistant handle the sentence, and note if nothing changed."""
        before = {state.entity_id: state for state in self.hass.states.async_all()}
        result = await self._async_have_it_handled(user_input, chat_log)
        if result is not None:
            self._entry.runtime_data.recent.note(
                _place(user_input, chat_log), result.response, before
            )
        if result is not None and (occasion := already(result.response, before)):
            response = result.response
            response.async_set_speech_slots(
                {
                    **response.speech_slots,
                    _ALREADY: occasion.key,
                    _MAY_ASK: True,
                }
            )
        return result

    async def _async_ask_with_name(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Once more with the proper name of the device, if we recognize it."""
        pack = self._entry.runtime_data.pack(user_input.language)
        # "Turn off the light again" is "turn off the light"
        if (plain := once_more(user_input.text, pack)) and not self._phrase(
            user_input.text
        ):
            user_input = replace(user_input, text=plain)
            result = await self._async_ask_home_assistant(user_input, chat_log)
            if result and result.response.error_code is None:
                return result
        named = complete(
            self.hass,
            user_input.text,
            pack,
            user_input.device_id,
            never(self.hass, self._entry),
        )
        if named is None:
            plan = rooms.understand(
                self.hass,
                user_input.text,
                pack,
                user_input.device_id,
                never(self.hass, self._entry),
            )
            if plan is None:
                return None
            return await self._async_follow_plan(plan, user_input, chat_log)
        if named.command is None:
            return self._ask_room(named, user_input, chat_log)
        return await self._async_ask_home_assistant(
            replace(user_input, text=named.command), chat_log
        )

    def _ask_room(
        self, named: Named, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Ceiling light on", but there is none in this room."""
        result = self._say("ask_room", user_input.language, chat_log)
        if not result.response.speech["plain"]["speech"]:
            return None
        self._rooms[chat_log.conversation_id] = named
        return self._ask(result.response, user_input, chat_log)

    async def _async_in_room(
        self,
        named: Named,
        user_input: ConversationInput,
        chat_log: ChatLog,
        *,
        guess: bool = False,
    ) -> ConversationResult | None:
        """Switch the one in the room somebody answered with."""
        language = user_input.language
        if self._yes_or_no(user_input) is False:
            return self._finish(self._quiet(language, chat_log), _NOBODY, chat_log)
        pack = self._entry.runtime_data.pack(language)
        command = choose(self.hass, named, user_input.text, pack, guess=guess)
        if command is None:
            return None
        user_input = replace(user_input, text=command)
        result = await self._async_ask_home_assistant(user_input, chat_log)
        if result is None or result.response.error_code:
            named_one = await self._async_ask_with_name(user_input, chat_log)
            result = named_one or result
        if result is None:
            return None
        self._reword(result.response, language)
        return self._finish(result, _HOME_ASSISTANT, chat_log)

    async def _async_have_it_handled(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Let Home Assistant handle the sentence. None if it did not get it."""
        # Before an automation that turns on the light if it is too dark
        if offer := self._offer_daylight(user_input, chat_log):
            return offer
        text = await conversation.async_handle_sentence_triggers(
            self.hass, user_input, chat_log
        )
        recent, place = self._entry.runtime_data.recent, _place(user_input, chat_log)
        if text is not None:
            recent.other(place)
            response = intent.IntentResponse(language=user_input.language)
            response.async_set_speech(text)
            response.async_set_speech_slots({_MAY_ASK: True})
            return ConversationResult(response, chat_log.conversation_id)

        if result := (
            await self._async_hush(user_input, chat_log)
            or self._change_style(user_input, chat_log)
            or await self._async_dim(user_input, chat_log)
            or await self._async_move_covers(user_input, chat_log)
            or self._tell(user_input, chat_log)
            or await self._async_choose(user_input, chat_log)
        ):
            return result
        if result := (
            await self._async_set_climate(user_input, chat_log)
            or await self._async_play_music(user_input, chat_log)
        ):
            recent.other(place)
            return result

        # To Home Assistant, a mere "30" is a temperature for the whole room. It is
        # rather the answer to a question that is over, or the television.
        if is_number(
            user_input.text, self._entry.runtime_data.pack(user_input.language)
        ):
            return None

        # Exact matches only if there is an agent that can do better than guessing,
        # the same order as in a voice assistant without us. Never try both here:
        # Home Assistant caches a failed exact match and then stops looking.
        if self._fallback_agent or self._interpreter:
            matched = await conversation.async_handle_intents(
                self.hass, user_input, chat_log
            )
            return (
                ConversationResult(matched, chat_log.conversation_id)
                if matched
                else None
            )

        # Before it guesses: "desk lamp" is not just any lamp
        if offer := await self._async_offer_switching(user_input, chat_log):
            return offer
        result = await self._async_converse(user_input, chat_log, HOME_ASSISTANT_AGENT)
        if result.response.error_code is intent.IntentResponseErrorCode.NO_INTENT_MATCH:
            return None
        return result

    async def _async_hush(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
        asked: bool | None = None,
    ) -> ConversationResult | None:
        """ "Stop" ends the music, or else the conversation. None if not said.

        Within a conversation it matters whether we asked something particular.
        """
        data = self._entry.runtime_data
        pack = data.pack(user_input.language)
        if wish := covers.stopping(
            self.hass, user_input.text, pack, user_input.device_id
        ):
            return await self._async_move(wish, user_input, chat_log)
        words = pack["hush"]
        said = " ".join(
            w for w in normalize(user_input.text).split() if w not in words["polite"]
        )
        # "What should I do with the lamp?" - "Off"
        if said not in words["stop"] and (asked or said not in words["off"]):
            # "Thanks" is only the end of a conversation
            if asked is None or said not in words["enough"]:
                return None
        elif request := data.music.stop_here(user_input.device_id):
            return await self._async_do_music(request, user_input, chat_log)
        return self._quiet(user_input.language, chat_log)

    async def _async_dim(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Brighter and darker, and whatever else is about the last light."""
        data, language = self._entry.runtime_data, user_input.language
        plan = dim.understand(
            self.hass,
            user_input.text,
            data.pack(language),
            user_input.device_id,
            never(self.hass, self._entry),
        )
        if offer := self._offer_daylight(user_input, chat_log):
            return offer
        if (plan is None or not plan.addressed) and (
            result := await self._async_follow_up(user_input, chat_log)
        ):
            return result
        if plan is None:
            return None
        return await self._async_follow_plan(plan, user_input, chat_log)

    async def _async_follow_plan(
        self, plan: dim.Plan, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Switch the lights, or ask which ones."""
        language = user_input.language
        if plan.named:
            return self._ask_room(plan.named, user_input, chat_log)
        if plan.step:
            return await self._async_take(plan.step, user_input, chat_log)
        if not plan.lights:
            return self._done(plan.say, language, chat_log)
        response = intent.IntentResponse(language=language)
        asked = self._words(plan.say, language) if plan.say else None
        if not asked:
            return None
        response.async_set_speech(asked)
        self._dims[chat_log.conversation_id] = plan
        return self._ask(response, user_input, chat_log)

    def _offer_daylight(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Brighter", but the shutter is closed and the sun is up."""
        data, language = self._entry.runtime_data, user_input.language
        pack, place = data.pack(language), _place(user_input, chat_log)
        if not self._entry.options.get(CONF_DAYLIGHT, True):
            return None
        since = self._keep_closed.get(place)
        if since is not None and monotonic() - since < _KEEP_CLOSED:
            return None
        if not dim.wants_more(user_input.text, pack):
            return None
        closed = covers.closed_here(
            self.hass, pack, user_input.device_id, never(self.hass, self._entry)
        )
        if not closed:
            return None
        name = pack["cover"]["the_one" if len(closed) == 1 else "the_many"]
        text = self._words(Occasion("ask_open", {"name": name}), language)
        if not text:
            return None
        response = intent.IntentResponse(language=language)
        response.async_set_speech(text)
        self._closed[chat_log.conversation_id] = (closed, user_input.text)
        return self._ask(response, user_input, chat_log)

    async def _async_open(
        self,
        closed: list[str],
        wanted: str,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult | None:
        """The answer to that. None if it was something else."""
        language = user_input.language
        pack = self._entry.runtime_data.pack(language)
        words, answer = pack["cover"], self._yes_or_no(user_input)
        said = set(normalize(user_input.text).split())
        move = covers.understand(
            self.hass,
            user_input.text,
            pack,
            user_input.device_id,
            never(self.hass, self._entry),
        )
        if move and set(move.entities) & set(closed):
            return self._finish(
                await self._async_move(move, user_input, chat_log),
                _HOME_ASSISTANT,
                chat_log,
            )
        known = {*pack["yes"], *pack["fillers"], *words["skip"], *words["both"]}
        opening = {*words["one"], *words["many"], *words["open"]}
        if answer or (said & opening and said <= known | opening):
            return self._finish(
                await self._async_move(covers.Wish(closed, 100), user_input, chat_log),
                _HOME_ASSISTANT,
                chat_log,
            )
        before = replace(user_input, text=wanted)
        # "No" or "the light": it should still be brighter
        generic = {*pack["named"]["generic"]}
        if answer is False or (said & generic and said <= known | generic):
            self._keep_closed[_place(user_input, chat_log)] = monotonic()
            result = await self._async_have_it_handled(before, chat_log)
            return self._finish(
                result or self._quiet(language, chat_log), _HOME_ASSISTANT, chat_log
            )
        # "The floor lamp"
        plan = dim.understand(
            self.hass,
            wanted,
            pack,
            user_input.device_id,
            never(self.hass, self._entry),
        )
        if plan and plan.lights:
            return await self._async_which(plan, user_input, chat_log)
        return None

    async def _async_move(
        self, wish: covers.Wish, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Move shutters and say so."""
        self._entry.runtime_data.recent.other(_place(user_input, chat_log))
        covers.remember(self.hass, user_input.device_id, wish.entities)
        if wish.stop:
            if not await covers.async_stop(self.hass, wish, user_input.context):
                return self._done(None, user_input.language, chat_log)
            pack = self._entry.runtime_data.pack(user_input.language)
            result = self._plain(pack["status"]["stopped"], user_input, chat_log)
            return self._say_where(result, wish, user_input)
        occasion = await covers.async_move(self.hass, wish, user_input.context)
        result = self._done(occasion, user_input.language, chat_log)
        # "Is already open" would be a riddle: which one?
        riddle = occasion.key in ALREADY or occasion.key in ("failed", "partly_failed")
        return self._say_where(result, wish, user_input, always=riddle)

    def _say_where(
        self,
        result: ConversationResult,
        wish: covers.Wish,
        user_input: ConversationInput,
        *,
        always: bool = False,
    ) -> ConversationResult:
        """Name the room if it is another one, so that nobody has to look."""
        plain = result.response.speech.get("plain", {})
        text = plain.get("speech")
        device_id = user_input.device_id
        # In a chat window there is no other room
        if not text or (
            not always
            and (not device_id or covers.is_here(self.hass, wish.entities, device_id))
        ):
            return result
        pack = self._entry.runtime_data.pack(user_input.language)
        excluded = never(self.hass, self._entry)
        where = covers.where(self.hass, wish.entities, pack, excluded)
        # A text of a style may have it already
        if where and where.lower() not in text.lower():
            plain["speech"] = f"{where}: {text}"
        return result

    async def _async_move_covers(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Office shutter down". None if the sentence is about something else."""
        wish = covers.understand(
            self.hass,
            user_input.text,
            self._entry.runtime_data.pack(user_input.language),
            user_input.device_id,
            never(self.hass, self._entry),
        )
        return await self._async_move(wish, user_input, chat_log) if wish else None

    async def _async_choose(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Scene office to movie". None if it is about something else."""
        choice = choices.understand(
            self.hass,
            user_input.text,
            self._entry.runtime_data.pack(user_input.language),
            user_input.device_id,
            never(self.hass, self._entry),
        )
        if choice is None:
            return None
        if isinstance(choice, Named):
            return self._ask_room(choice, user_input, chat_log)
        self._entry.runtime_data.recent.other(_place(user_input, chat_log))
        occasion = await choices.async_choose(self.hass, choice, user_input.context)
        return self._done(occasion, user_input.language, chat_log)

    def _tell(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Are the shutters closed?" None if that was not the question."""
        about = (
            self.hass,
            user_input.text,
            self._entry.runtime_data.pack(user_input.language),
            user_input.device_id,
            never(self.hass, self._entry),
        )
        text = status.answer(*about) or choices.answer(*about)
        return self._plain(text, user_input, chat_log) if text else None

    def _plain(
        self, text: str, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """A fact, in no particular style."""
        response = intent.IntentResponse(language=user_input.language)
        response.response_type = intent.IntentResponseType.QUERY_ANSWER
        response.async_set_speech(text)
        response.async_set_speech_slots({_MAY_ASK: True})
        return ConversationResult(response, chat_log.conversation_id)

    async def _async_take(
        self, step: Step, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Switch or dim lights, and remember them for "a bit more"."""
        occasion = await self._entry.runtime_data.recent.async_do(
            _place(user_input, chat_log), step, user_input.context
        )
        return self._done(occasion, user_input.language, chat_log)

    def _ask(
        self,
        response: intent.IntentResponse,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Listen for an answer to what is said."""
        asked = response.speech["plain"]["speech"]
        self._questions[chat_log.conversation_id] = (
            monotonic(),
            [(user_input.text.strip(), asked)],
        )
        return ConversationResult(
            response, chat_log.conversation_id, continue_conversation=True
        )

    def _choice(
        self,
        lights: dim.Plan | None,
        room: Named | None,
        switching: tuple[str, Suggestion] | None,
        closed: tuple[list[str], str] | None,
    ) -> set[str] | None:
        """The devices our question was about, if we asked for one of them."""
        if lights:
            return {*lights.lights, *lights.agreed}
        if switching:
            return {switching[1].entity_id}
        if closed:
            return set(closed[0])
        # By name, as that is all we know. The names are part of the command
        return set() if room else None

    def _ask_meant(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Which lamp?" - "Shutter up": better ask before it moves."""
        said = user_input.text.strip().rstrip(".!")
        text = self._words(
            Occasion("ask_meant", {"sentence": said}), user_input.language
        )
        if not text:
            return None
        self._unsure[chat_log.conversation_id] = said
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(text)
        return ConversationResult(
            response, chat_log.conversation_id, continue_conversation=True
        )

    async def _async_guess(
        self,
        lights: dim.Plan | None,
        room: Named | None,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult | None:
        """Something that only sounds like one of the answers."""
        if lights:
            return await self._async_which(lights, user_input, chat_log, guess=True)
        if room:
            return await self._async_in_room(room, user_input, chat_log, guess=True)
        return None

    async def _async_which(
        self,
        plan: dim.Plan,
        user_input: ConversationInput,
        chat_log: ChatLog,
        *,
        guess: bool = False,
    ) -> ConversationResult | None:
        """Dim what somebody chose. None if they said something else."""
        language = user_input.language
        agrees = self._yes_or_no(user_input)
        pack = self._entry.runtime_data.pack(language)
        step = dim.answer(self.hass, plan, user_input.text, agrees, pack, guess=guess)
        if step is None:
            if agrees is False:
                return self._finish(self._quiet(language, chat_log), _NOBODY, chat_log)
            return None
        result = await self._async_take(step, user_input, chat_log)
        return self._finish(result, _HOME_ASSISTANT, chat_log)

    async def _async_follow_up(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Too bright" is about the lamp that was just turned on."""
        data, language = self._entry.runtime_data, user_input.language
        place = _place(user_input, chat_log)
        step = data.recent.understand(
            place, user_input.text, data.pack(language), never(self.hass, self._entry)
        )
        if step is None:
            return None
        occasion = await data.recent.async_do(place, step, user_input.context)
        return self._done(occasion, language, chat_log)

    def _change_style(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Talk like a pirate". None if the sentence is about something else."""
        language = user_input.language
        pack = self._entry.runtime_data.pack(language)
        change = styles.understand(user_input.text, self._entry.options, pack)
        if change is None:
            return None
        occasion = styles.async_change(self.hass, self._entry, change, pack)
        return self._done(occasion, language, chat_log)

    async def _async_set_climate(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Set a temperature. None if the sentence is about something else."""
        data = self._entry.runtime_data
        pack = data.pack(user_input.language)
        wish = data.climate.understand(user_input.text, pack, user_input.device_id)
        if wish is None:
            return None
        occasion = await async_set(data.climate, wish, pack, user_input.context)
        return self._done(occasion, user_input.language, chat_log)

    async def _async_play_music(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """Play or control music. None if the sentence is about something else."""
        data = self._entry.runtime_data
        pack = data.pack(user_input.language)
        request = data.music.understand(user_input.text, pack, user_input.device_id)
        if request is None:
            return None
        return await self._async_do_music(request, user_input, chat_log)

    async def _async_do_music(
        self, request: Request, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Do it and say so."""
        data = self._entry.runtime_data
        pack = data.pack(user_input.language)
        occasion = await async_play(data.music, request, pack, user_input.context)
        return self._done(occasion, user_input.language, chat_log)

    def _done(
        self, occasion: Occasion | None, language: str, chat_log: ChatLog
    ) -> ConversationResult:
        """Say what we did ourselves. None if it did not work."""
        response = intent.IntentResponse(language=language)
        if occasion is None:
            response.async_set_error(
                intent.IntentResponseErrorCode.FAILED_TO_HANDLE,
                self._words(Occasion("failed"), language) or "",
            )
        else:
            response.async_set_speech(self._words(occasion, language) or "")
            response.async_set_speech_slots({_MAY_ASK: True, _OCCASION: occasion.key})
        return ConversationResult(response, chat_log.conversation_id)

    def _extra_commands(self, language: str) -> list[str]:
        """What an AI may say besides the usual commands."""
        data = self._entry.runtime_data
        music = data.pack(language)["music"]["commands"] if data.music.wanted else []
        climate = (
            data.pack(language)["climate"]["commands"] if data.climate.wanted else []
        )
        words = data.pack(language)["style"]
        names = "|".join(characters(self._entry.options, data.pack(language)))
        style = [f"{words['command']} ({names})", words["normal"]] if names else []
        return [
            *music,
            *climate,
            *style,
            *self._entry.options.get(CONF_EXTRA_COMMANDS, []),
        ]

    async def _async_ask_agent(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Pass the sentence on to the agent the user picked."""
        with self._thinking_aloud("thinking_agent", user_input, chat_log) as thinking:
            result = await self._async_pass_on(user_input, chat_log)
            thinking.answer(result)
        return result

    async def _async_pass_on(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Get the answer of the agent, or say that it did not work."""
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

    def _occasion(self, response: intent.IntentResponse) -> Occasion | None:
        """What to talk about. Do not claim to have done what was done before."""
        occasion = find_occasion(response)
        if occasion and (key := response.speech_slots.get(_ALREADY)):
            return Occasion(key, occasion.values)
        return occasion

    def _reword(self, response: intent.IntentResponse, language: str) -> None:
        """Replace the text of a successful command."""
        if (occasion := self._occasion(response)) is None:
            return
        text = self._words(occasion, language)
        if text is not None:
            response.async_set_speech(text)
            response.async_set_speech_slots(
                {**response.speech_slots, _OCCASION: occasion.key}
            )

    def _words(self, occasion: Occasion, language: str) -> str | None:
        """Return what to say, "" for nothing, or None if there is no text."""
        return self._entry.runtime_data.responder.choose(
            occasion.key, language, occasion.values
        )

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

    def _unrecognized(
        self, user_input: ConversationInput, *, answering: bool
    ) -> intent.IntentResponse:
        """Answer something nobody understood, usually by saying nothing.

        Whoever is answering our question was talking to us, unless it is "no".
        """
        response = intent.IntentResponse(language=user_input.language)
        text = ""
        if (
            self._entry.options.get(CONF_UNRECOGNIZED, UNRECOGNIZED_SILENT)
            == UNRECOGNIZED_REPLY
            and normalize(user_input.text)
            and (
                self._yes_or_no(user_input) is not False
                if answering
                else not self._is_chatter(user_input)
            )
        ):
            responder = self._entry.runtime_data.responder
            text = responder.choose("not_understood", user_input.language) or ""
        # An empty text makes the pipeline skip speech altogether
        response.async_set_speech(text)
        return response
