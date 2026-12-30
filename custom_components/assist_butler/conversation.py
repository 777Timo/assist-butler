"""The conversation agent."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from itertools import pairwise
import logging
import random
from time import monotonic
from typing import Any, Literal, override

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
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import intent
from homeassistant.helpers.chat_session import async_get_chat_session
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import (
    ButlerConfigEntry,
    choices,
    covers,
    deeds,
    dim,
    local,
    rooms,
    status,
    styles,
)
from .advice import Consulting, is_tip, knows_nothing, recall, without_no
from .asked import WITHIN, Asked
from .asking import declines, yes_or_no
from .certain import (
    absence,
    another_time,
    async_home_or_away,
    async_times,
    async_was_home,
    last_absence,
    updates,
    while_away,
)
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
    CONF_ASK_ADVICE,
    CONF_DAYLIGHT,
    CONF_EXTRA_COMMANDS,
    CONF_EXTRA_FILLERS,
    CONF_FALLBACK_AGENT,
    CONF_FILTER,
    CONF_HINTS,
    CONF_HOME_AI,
    CONF_HOME_AI_FIRST,
    CONF_INTERPRETER,
    CONF_KEEP_MISSED,
    CONF_LEARN,
    CONF_MAX_WORDS,
    CONF_NAME_SHARE,
    CONF_THINK_ALOUD,
    CONF_UNRECOGNIZED,
    DEFAULT_ASK_ADVICE,
    DEFAULT_MAX_WORDS,
    DEFAULT_NAME_SHARE,
    DOMAIN,
    FILTER_NORMAL,
    SILENT_MARK,
    SUGGEST_OFF,
    SUGGEST_SWITCHING,
    UNRECOGNIZED_REPLY,
    UNRECOGNIZED_SILENT,
)
from .deeds import Deed
from .examine import as_input, async_ask_home_assistant
from .expect import ANSWER_SOON, async_elsewhere
from .follow import Step
from .interpreter import (
    CHATTER,
    COMMAND,
    HOME,
    IMPOSSIBLE,
    KNOWLEDGE,
    QUESTION,
    UNCLEAR,
    InterpreterError,
    allowed_commands,
    allowed_patterns,
    async_interpret,
    compile_command,
    speaker_area_name,
)
from .labels import NEVER, READ, add, never, readable, reported
from .music import Request, async_play
from .named import Named, choose, complete, once_more
from .news import async_news
from .occasions import ALREADY, Occasion, already, find_occasion
from .phrases import QUIET, Phrase, area_names, find_phrase
from .questions import (
    Fact,
    QuestionError,
    TooSlowError,
    about,
    async_answer,
    collect,
    is_why,
    similar,
)
from .readable import (
    WORD,
    Suggestion,
    areas_in,
    async_named_device,
    by_id,
    chosen,
    content,
    expose,
    fits_all,
    may_offer,
    may_read,
    mentioned,
    names_of_areas,
    not_exposed,
    suggest,
    suggest_mode,
)
from .responses import pick_language
from .styles import address, base_of, characters
from .thinking import ThinkingAloud
from .understanding import (
    ClosedError,
    Meant,
    UnsureError,
    async_check,
    heard_of,
    in_the_same_room,
    only_why,
    other_name,
    rename,
)
from .writer import (
    at_home,
    call_by_name,
    current,
    find,
    hide_names,
    outside,
    resolve,
    says_i,
    typing,
    with_style,
    without_names,
)

_LOGGER = logging.getLogger(__name__)
# "The fireplace sensor?" is an answer, more words are a question
_SHORT = 3
# So often we ask for a tip about the same question
_MAX_TIPS = 2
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
_NEWS = "news"
_SMALL_TALK = "small_talk"
# Only between our own methods: people are talking to each other
_CHATTER = "chatter"
# Speech slot with what the interpreter made of a sentence
_COMMANDS = f"{DOMAIN}_commands"
# Speech slot for what was understood without the interpreter
_LOCAL = f"{DOMAIN}_local"
# Instead of a question the AI in the home could not answer: do not ask it again
_TOO_SLOW = ("", None)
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


def _with_prompt(user_input: ConversationInput, more: str) -> ConversationInput:
    """Tell an agent more about a sentence than what was said."""
    before = user_input.extra_system_prompt
    return replace(
        user_input, extra_system_prompt=f"{before}\n{more}" if before else more
    )


# Being called by name all the time is like a call centre
_NAME_PAUSE = 600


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


class _Watching:
    """Notices whether a chat window shows some of the answer already."""

    def __init__(self, chat_log: ChatLog) -> None:
        self._chat_log = chat_log
        self._listener = getattr(chat_log, "delta_listener", None)
        self._role = ""
        self.shown = False

    def __enter__(self) -> _Watching:
        if self._listener:
            self._chat_log.delta_listener = self._listen
        return self

    def __exit__(self, *_: object) -> None:
        if self._listener:
            self._chat_log.delta_listener = self._listener

    @callback
    def _listen(self, chat_log: ChatLog, delta: dict[str, Any]) -> None:
        self._role = delta.get("role", self._role)
        self.shown |= self._role == "assistant" and bool(delta.get("content"))
        assert self._listener
        self._listener(chat_log, delta)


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
        # What was meant by "And yesterday?", and an answer somebody objected to
        self._meant: dict[str, str] = {}
        self._disputed: dict[str, str] = {}
        # What was said about a "why", without the offer that follows
        self._facts: dict[str, str] = {}
        # What is known about a "why" the agent is going to be asked
        self._reasons: dict[str, str] = {}
        # What the user was asked for a tip about
        self._consulting: dict[str, Consulting] = {}
        # What we did not understand when we asked "Do you mean me?", and whether
        # it was chatter
        self._doubts: dict[str, tuple[float, str, bool]] = {}
        # Values we asked to be allowed to read, and the question they are for
        self._readings: dict[str, tuple[str, list[Suggestion]]] = {}
        # A name we asked about, "Do you mean ...?", and the question it is for
        self._names: dict[str, tuple[str, Meant]] = {}
        # Devices we asked to be allowed to switch, and the command they are for
        self._switching: dict[str, tuple[str, Suggestion]] = {}
        # Devices we asked about: "What should I do with the lamp?"
        self._unfinished: dict[str, str] = {}
        # What we asked about undoing
        self._undoing: dict[str, Deed] = {}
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
        # When somebody was last called by their name
        self._called: dict[str, float] = {}
        # What was said to them, without the name
        self._unnamed: dict[str, str] = {}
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
        """Handle a sentence, and remember it if it was a question."""
        conversation_id = chat_log.conversation_id
        self._note_others(user_input, chat_log)
        before = self._questions.get(conversation_id, (0.0, []))[1]
        writer = find(self.hass, user_input, never(self.hass, self._entry))
        with typing(writer), _Watching(chat_log) as watching:
            result = await self._async_handle(self._resolved(user_input), chat_log)
            if not watching.shown:
                self._add_name(result)
        meant = self._meant.pop(conversation_id, None)
        self._disputed.pop(conversation_id, None)
        facts = self._facts.pop(conversation_id, None)
        response = result.response
        speech = response.speech.get("plain", {}).get("speech") or ""
        # What is remembered may be read by an AI, and does not have the name
        speech = self._unnamed.pop(conversation_id, speech)
        handled_by = response.speech_slots.get(DOMAIN)
        if (
            not speech
            and handled_by == _NOBODY
            and user_input.satellite_id is None
            and self._yes_or_no(user_input) is False
        ):
            # In a chat window, silence looks like a failure
            pack = self._entry.runtime_data.pack(user_input.language)
            response.async_set_speech(random.choice(pack["talk"]["fine"]))
        if (
            speech
            and (facts or not result.continue_conversation)
            and response.response_type is not intent.IntentResponseType.ERROR
            and (
                handled_by in (_HOME_AI, _AGENT)
                or (handled_by == _PHRASE and user_input.text.strip().endswith("?"))
                or response.response_type is intent.IntentResponseType.QUERY_ANSWER
            )
        ):
            # An answer to our question belongs to the question before
            question = meant or (before[0][0] if before else user_input.text.strip())
            self._entry.runtime_data.asked.note(
                _place(user_input, chat_log), question, facts or speech
            )
        return result

    def _resolved(self, user_input: ConversationInput) -> ConversationInput:
        """With the proper name for "my office", if we know whose it is."""
        writer = current()
        texts = self._pack(user_input)["me"]
        if (
            writer is None
            or self._phrase(user_input.text)
            or not says_i(user_input.text, texts)
        ):
            return user_input
        allowed = readable(self.hass, self._entry)
        excluded = never(self.hass, self._entry)
        things = {
            state.name
            for state in self.hass.states.async_all()
            if state.entity_id not in excluded and may_read(self.hass, state, allowed)
        }
        text = resolve(self.hass, user_input.text, writer, things, texts)
        return replace(user_input, text=text)

    def _add_name(self, result: ConversationResult) -> None:
        """Say the name now and then. Added last, so that no AI gets to see it."""
        writer, response = current(), result.response
        speech = response.speech.get("plain", {}).get("speech")
        if (
            writer is None
            or not speech
            or response.speech.get("ssml")
            or response.response_type is intent.IntentResponseType.ERROR
        ):
            return
        now = monotonic()
        if now - self._called.get(writer.person, -_NAME_PAUSE) < _NAME_PAUSE:
            return
        share = self._entry.options.get(CONF_NAME_SHARE, DEFAULT_NAME_SHARE)
        text = call_by_name(speech, writer.name, share)
        if text != speech.rstrip():
            self._called[writer.person] = now
            self._unnamed[result.conversation_id or ""] = speech
            response.async_set_speech(text)

    def _note_others(self, user_input: ConversationInput, chat_log: ChatLog) -> None:
        """Remember questions an automation has answered in the meantime.

        They never get here, but "And in the garage?" may be about them.
        """
        found: list[tuple[str, str, float]] = []
        for before, reply in pairwise(chat_log.content):
            if reply.role != "assistant":
                continue
            if reply.agent_id == self.entity_id:
                found.clear()
            elif (
                before.role == "user"
                and reply.content
                and before.content.strip().endswith("?")
            ):
                ago = (dt_util.utcnow() - reply.created).total_seconds()
                found.append((before.content.strip(), reply.content, ago))
        for question, answer, ago in found:
            if ago < WITHIN:
                self._entry.runtime_data.asked.note(
                    _place(user_input, chat_log), question, answer, ago
                )

    async def _async_handle(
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
        reason = self._reasons.pop(chat_log.conversation_id, None)
        doubt = self._take_doubt(chat_log.conversation_id)
        undoing = self._undoing.pop(chat_log.conversation_id, None)
        self._entry.runtime_data.deeds.begin(
            user_input.context,
            _place(user_input, chat_log),
            # The answer to a question belongs to the sentence before
            (history[0][0] if history else user_input.text).strip(),
        )
        reading = self._readings.pop(chat_log.conversation_id, None)
        name = self._names.pop(chat_log.conversation_id, None)
        consulting = self._consulting.pop(chat_log.conversation_id, None)
        switching = self._switching.pop(chat_log.conversation_id, None)
        unfinished = self._unfinished.pop(chat_log.conversation_id, None)
        room = self._rooms.pop(chat_log.conversation_id, None)
        lights = self._dims.pop(chat_log.conversation_id, None)
        closed = self._closed.pop(chat_log.conversation_id, None)
        asked_again = self._asked_before(self._again, chat_log.conversation_id)
        # "It's off already. What else can I do?"
        anything_else = self._asked_before(self._more, chat_log.conversation_id)
        if (
            (doubt or offer or switching or closed or unsure or anything_else)
            and not waiting
            and sentence in self._pack(user_input)["misheard_no"]
        ):
            # Speech-to-text likes numbers: "Nein" becomes "Neun"
            sentence = self._pack(user_input)["no"][0]
            user_input = replace(user_input, text=sentence)
        asked = waiting or bool(history) or doubt is not None
        # Whoever types, or said that we were meant
        sure, confirmed = user_input.satellite_id is None, False
        if (asked or anything_else or asked_again) and (
            result := await self._async_hush(user_input, chat_log, asked)
        ):
            return self._finish(result, _NOBODY, chat_log)

        if doubt and (
            (answer := self._yes_or_no(user_input)) is not None
            # Whoever says it once more really wants it
            or (
                not undoing
                and sentence == normalize(doubt[0])
                and self._phrase(sentence)
            )
        ):
            if answer is False:
                quiet = self._quiet(user_input.language, chat_log)
                return self._finish(quiet, _NOBODY, chat_log)
            if undoing:
                result = await self._async_undo(undoing, user_input, chat_log)
                return self._finish(result, _HOME_ASSISTANT, chat_log)
            text, idle = doubt
            user_input, sure = replace(user_input, text=text), True
            confirmed = True
            sentence = normalize(text)
            if not self._phrase(text) and (idle or self._is_chatter(user_input)):
                result, handled_by = await self._async_small_talk(
                    user_input, chat_log, confirmed=True
                )
                return self._finish(result, handled_by, chat_log)

        if (
            history
            and name
            and (result := await self._async_named(*name, user_input, chat_log))
        ):
            return result
        if history and consulting:
            if result := await self._async_advised(
                consulting, history, user_input, chat_log
            ):
                return result
            # Something new
            history, asked = [], False
        if (
            history
            and (name or reading)
            and user_input.text.rstrip().endswith("?")
            and len(sentence.split()) > _SHORT
        ):
            # A question of its own instead of an answer
            history, asked_again = [], False
            offer = reading = None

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
            if reason:
                texts = self._entry.runtime_data.pack(user_input.language)["talk"]
                agent = self._fallback_agent
                if agent and not at_home(self.hass, agent):
                    reason = without_names(self.hass, reason)
                user_input = _with_prompt(user_input, texts["why"].format(facts=reason))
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

        if not history:
            # By now it is known what was meant
            self._entry.runtime_data.deeds.begin(
                user_input.context,
                _place(user_input, chat_log),
                user_input.text.strip(),
            )
        area_id = dim.speaker_area(self.hass, user_input.device_id)
        if sentence and not expected and (phrase := self._phrase(sentence, area_id)):
            if not confirmed and not phrase.belongs(area_id):
                result = self._elsewhere(phrase, user_input, chat_log)
                return self._finish(result, _NOBODY, chat_log)
            # Its own actions may say the same sentence to us
            with _asking(_PHRASE, phrase.name) as allowed:
                if allowed:
                    result = await self._async_do_phrase(phrase, user_input, chat_log)
                    return self._finish(result, _PHRASE, chat_log)

        if (
            sentence
            and not expected
            and not history
            and (result := self._come_back(user_input, chat_log))
        ):
            return self._finish(result, _NOBODY, chat_log)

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
                self._tell_target(result.response, user_input)

        if result is None and not expected and self._objects(user_input):
            self._entry.runtime_data.memory.object(user_input.device_id)
            result = self._say("forgotten", user_input.language, chat_log)
            return self._finish(result, _LEARNED, chat_log)

        if (
            result is None
            and doubt is not None
            and not sure
            and " " not in sentence
            and mentioned(self.hass, sentence, never(self.hass, self._entry)) is None
        ):
            # Neither yes nor no, and no AI should make something of a single word
            quiet = self._quiet(user_input.language, chat_log)
            return self._finish(quiet, _NOBODY, chat_log)

        meant_for_us = bool(sentence) and (
            expected or bool(history) or not self._is_chatter(user_input)
        )
        ask_agent, chatter = meant_for_us, False
        if (
            result is None
            and not expected
            # "That is not right" is an objection
            and sentence.partition(" ")[0] in self._pack(user_input)["no"]
            and self._yes_or_no(user_input) is False
        ):
            # "No, you need not", although nothing was asked any more
            quiet = self._quiet(user_input.language, chat_log)
            return self._finish(quiet, _NOBODY, chat_log)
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
                    chatter = handled_by == _CHATTER
                    if result is None:
                        handled_by = _NOBODY

        if result is None and ask_agent and self._fallback_agent:
            if meant := self._meant.get(chat_log.conversation_id):
                user_input = replace(user_input, text=meant)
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
        if result is None and doubt is not None and not sure:
            # Asked once is enough: that is the television, or people talking
            result = self._quiet(user_input.language, chat_log)
        if result is None and sentence and not expected and not asked_again:
            if confirmed or (sure and chatter):
                result, handled_by = await self._async_small_talk(
                    user_input, chat_log, confirmed=confirmed
                )
            elif not sure:
                result = self._ask_addressed(user_input, chat_log, chatter)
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
        place, pack = _place(user_input, chat_log), packs[pack_language]
        asked = [] if history else self._entry.runtime_data.asked.latest(place)
        if not history and (
            found := await self._async_certain(user_input.text, asked, user_input)
        ):
            text, handled_by = found
            return self._exactly(text, language, chat_log), handled_by
        if (
            asked
            and asked[0].fresh
            and self._asks_advice
            and is_tip(
                self.hass, user_input.text, self._facts_known(pack_language), pack
            )
        ):
            # "Look at the plug", right after an answer
            return await self._async_try_tip(
                Consulting(asked[0].question), user_input.text, user_input, chat_log
            )
        before = asked
        if any(normalize(i.question) == normalize(user_input.text) for i in asked):
            # Asked again: nobody complains by saying the same
            asked = []
        if asked and self._home_ai_first:
            meant = await self._async_complete(user_input, asked)
            if meant:
                self._meant[chat_log.conversation_id] = meant
                user_input = replace(user_input, text=meant)
                asked, key = [], None
        if asked and self._home_ai_first:
            refers = await local.async_refer(
                self.hass,
                options[CONF_HOME_AI],
                pack=packs[pack_language],
                sentence=user_input.text.strip(),
                asked=asked,
                context=user_input.context,
            )
            if normalize(refers.question) == normalize(user_input.text):
                # Nothing was added, so it has nothing to do with the last one
                refers = local.Reference()
            if refers.question:
                self._meant[chat_log.conversation_id] = refers.question
                user_input = replace(user_input, text=refers.question)
                asked = []
            elif refers.complaint and (
                await local.async_about(
                    self.hass,
                    options[CONF_HOME_AI],
                    pack=packs[pack_language],
                    sentence=user_input.text.strip(),
                    context=user_input.context,
                )
                == local.BUTLER
            ):
                # "Have you gone mute?" is no objection to the last answer
                return await self._async_small_talk(user_input, chat_log)
            elif refers.complaint:
                self._disputed[chat_log.conversation_id] = asked[0].answer
                question = asked[0].question
                if found := await self._async_certain(question, asked[1:], user_input):
                    self._meant[chat_log.conversation_id] = question
                    same = asked[0].answer.endswith(found[0])
                    text = packs[pack_language]["certain"][
                        "stays" if same else "looked_again"
                    ].format(text=found[0])
                    return self._exactly(text, language, chat_log), found[1]
            if refers.question or refers.complaint:
                # Means something else after every other question
                key = None
        if (meant := self._meant.get(chat_log.conversation_id)) and (
            found := await self._async_certain(meant, before, user_input)
        ):
            # "And at eleven?"
            text, handled_by = found
            return self._exactly(text, language, chat_log), handled_by
        # What the AI in the home already failed to answer
        tried: tuple[str, str | None] | None = None
        if (
            not history
            and self._home_ai_first
            and chat_log.conversation_id not in self._disputed
        ):
            done, tried = await self._async_try_at_home(key, user_input, chat_log)
            if done is not None:
                return done
        pack_me = packs[pack_language]["me"]
        hide = not at_home(self.hass, self._interpreter)
        # What was just switched, for sentences we do not know ourselves
        recent = self._entry.runtime_data.recent
        hints, about = options.get(CONF_HINTS) or "", []
        if own_words := recent.names(place):
            follow = packs[pack_language]["follow"]
            names = "|".join(own_words)
            state = follow["on" if recent.is_on(place) else "off"]
            hints += "\n" + follow["context"].format(
                names=", ".join(own_words), state=state
            )
            about = [follow["command"].replace("{names}", names)]
        if asked:
            # Only the questions: the values stay at home
            hints += "\n" + packs[pack_language]["local"]["asked"].format(
                questions="; ".join(
                    f"„{outside(self.hass, self._interpreter, i.question, pack_me)}“"
                    for i in asked
                )
            )
        try:
            meaning = await async_interpret(
                self.hass,
                self._interpreter,
                pack=packs[pack_language],
                own_language=language.lower().startswith(pack_language),
                language=language,
                extra_commands=[*self._extra_commands(language), *about],
                hints=hints,
                history=[
                    (
                        outside(self.hass, self._interpreter, said, pack_me),
                        without_names(self.hass, question) if hide else question,
                    )
                    for said, question in history
                ],
                sentence=self._for_others(self._interpreter, user_input),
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
        if meaning.kind == COMMAND and is_why(
            user_input.text, packs[pack_language]["questions"]
        ):
            # Whoever asks why does not want anything to be switched
            if not options.get(CONF_HOME_AI):
                return self._say("no_answer", language, chat_log), _INTERPRETER
            return await self._async_ask_home_ai(
                user_input.text.strip(),
                None,
                user_input,
                chat_log,
                in_vain=tried is not None,
            )
        if (
            meaning.kind in (CHATTER, UNCLEAR)
            and user_input.satellite_id is None
            and chat_log.conversation_id in self._disputed
        ):
            # In a chat window, silence looks like a failure
            if text := await self._async_look_again(asked, user_input, chat_log):
                # Whoever objects again means the same question
                self._meant[chat_log.conversation_id] = asked[0].question
                return self._exactly(text, language, chat_log), _HOME_AI
            text = packs[pack_language]["questions"]["objection"]
            if asked and self._asks_advice:
                return (
                    self._ask_advice(asked[0].question, text, user_input, chat_log),
                    _HOME_AI,
                )
            return self._exactly(text, language, chat_log), _INTERPRETER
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
            self._meant[chat_log.conversation_id] = question
            result = self._suggest(
                question, meaning.measure, user_input, chat_log, unless_known=True
            )
            if result is not None:
                return result, _SUGGESTION
            return await self._async_ask_home_ai(
                question,
                meaning.measure,
                user_input,
                chat_log,
                when=meaning.when,
                in_vain=tried in (_TOO_SLOW, (normalize(question), meaning.when)),
            )
        if meaning.kind == IMPOSSIBLE:
            if not history:
                self._note_missed(user_input)
            return self._say("not_possible", language, chat_log), _INTERPRETER
        if (
            meaning.kind in (CHATTER, UNCLEAR)
            and not history
            and self._about_home(user_input)
        ):
            # Rather look it up in vain than not to answer a question at all
            return await self._async_ask_home_ai(
                user_input.text.strip(), None, user_input, chat_log, offer=False
            )
        if meaning.kind == CHATTER and not history:
            return None, _CHATTER
        return None, _AGENT if meaning.kind == KNOWLEDGE else _NOBODY

    @property
    def _home_ai_first(self) -> bool:
        """Whether the AI in the home gets a try before the interpreter."""
        options = self._entry.options
        home_ai = options.get(CONF_HOME_AI)
        return (
            bool(home_ai)
            and home_ai != self._interpreter
            and options.get(CONF_HOME_AI_FIRST, True)
        )

    async def _async_try_at_home(
        self,
        key: tuple[str, str, str] | None,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> tuple[tuple[ConversationResult, str] | None, tuple[str, str | None] | None]:
        """Do without the interpreter if the AI in the home is enough.

        Returns the result and who is responsible, and a question that it could
        not answer. Whatever is not certain is left to the interpreter.
        """
        pack = self._entry.runtime_data.pack(user_input.language)
        sentence = user_input.text.strip()
        ai = self._entry.options[CONF_HOME_AI]
        kind = await local.async_sort(
            self.hass, ai, pack=pack, sentence=sentence, context=user_input.context
        )
        if kind is None:
            return None, None
        if key and self._entry.runtime_data.memory.meant(key):
            # Even a question can be a command: "What is going on at home?"
            kind = local.Sorted(COMMAND)
        if is_why(sentence, pack["questions"]) and (
            kind.kind == COMMAND
            # People ask each other, too, but rarely about a room
            or (kind.kind in (CHATTER, UNCLEAR) and areas_in(self.hass, sentence))
        ):
            # "Why is it so cold?" is no wish for more heating
            kind = replace(kind, kind=HOME)
        if (
            kind.kind != COMMAND
            and chat_log.conversation_id not in self._meant
            and not self._names_something(user_input)
            # "Since when have I been here?" is about a person, too
            and not (
                kind.kind == HOME
                and current()
                and says_i(sentence, {**pack["me"], "mine": []})
            )
        ):
            topic = await local.async_about(
                self.hass, ai, pack=pack, sentence=sentence, context=user_input.context
            )
            if topic == local.NEWS:
                return (await self._async_news(user_input, chat_log), _NEWS), None
            # "Is everything shut?" is about the home, whatever a small model says
            state = normalize(sentence).split()[0] in pack["status"]["starts"]
            if topic == local.BUTLER and not (kind.kind == HOME and state):
                return await self._async_small_talk(user_input, chat_log), None
        if kind.kind in (COMMAND, CHATTER) and chat_log.conversation_id in self._meant:
            # Completed with the question before, so it is one itself
            kind = replace(kind, kind=HOME)
        # Only what sounds like a question: people also talk about their home. But
        # not to a chat window, and there hardly anybody types a question mark
        if kind.kind == HOME and (
            sentence.endswith("?") or user_input.satellite_id is None
        ):
            with self._thinking_aloud("thinking_home", user_input, chat_log) as aloud:
                try:
                    text = await self._async_answer_at_home(
                        sentence, user_input, kind.when
                    )
                except UnsureError as err:
                    result = self._ask_first(err, sentence, user_input, chat_log)
                    aloud.answer(result)
                    return (result, _HOME_AI if err.answer else _SUGGESTION), None
                except ClosedError as err:
                    # Nobody else can know, either
                    result = self._closed_to_us(err, user_input, chat_log)
                    aloud.answer(result)
                    return (result, _HOME_AI), None
                except QuestionError as err:
                    _LOGGER.debug("Not answered at home: %s", err)
                    if isinstance(err, TooSlowError):
                        return None, _TOO_SLOW
                    return None, (normalize(sentence), kind.when)
                result = self._answer(text, sentence, user_input, chat_log)
                result.response.async_set_speech_slots({_LOCAL: True})
                aloud.answer(result)
            return (result, _HOME_AI), None
        if kind.kind != COMMAND or key is None:
            return None, None
        command = await self._async_similar(key, user_input, pack)
        if command is None:
            return None, None
        result, flawless = await self._async_carry_out((command,), user_input, chat_log)
        result.response.async_set_speech_slots(
            {**result.response.speech_slots, _LOCAL: True}
        )
        if flawless:
            self._entry.runtime_data.memory.learn(key, [command], user_input.device_id)
        offered = chat_log.conversation_id in self._switching
        return (result, _SUGGESTION if offered else _LEARNED), None

    async def _async_similar(
        self,
        key: tuple[str, str, str],
        user_input: ConversationInput,
        pack: Mapping[str, Any],
    ) -> str | None:
        """The command for a sentence like one that was learned."""
        memory = self._entry.runtime_data.memory
        _, area, language = key
        item = await local.async_match(
            self.hass,
            self._entry.options[CONF_HOME_AI],
            pack=pack,
            sentence=user_input.text.strip(),
            area=area,
            learned=[i for i in memory.usable if i.language == language],
            context=user_input.context,
        )
        if item is None:
            return None
        command = local.adapt(self.hass, pack, user_input.text, area, item)
        if command is None or memory.objected(key, [command]):
            _LOGGER.debug("Alike, but not the same: %s", item.label)
            return None
        packs = self._entry.runtime_data.packs
        pack_language = pick_language(packs, language)
        allowed = allowed_patterns(
            self.hass,
            allowed_commands(
                pack,
                language.lower().startswith(pack_language),
                self._extra_commands(language),
            ),
        )
        if not any(p.fullmatch(command) for p in allowed):
            return None
        if command != item.commands[0]:
            # There may be no such thing in the other room
            found = await async_ask_home_assistant(
                self.hass, replace(user_input, text=command)
            )
            if found is None or found.key == "no_device":
                return None
        return command

    def _pack(self, user_input: ConversationInput) -> Mapping[str, Any]:
        return self._entry.runtime_data.pack(user_input.language)

    def _names_something(self, user_input: ConversationInput) -> bool:
        """Whether a room, a device or something measured is named.

        "Is everything all right at home?" is about none of them.
        """
        pack, text = self._pack(user_input), user_input.text
        if areas_in(self.hass, text) or is_why(text, pack["questions"]):
            return True
        words = content(self.hass, text, pack["understanding"])
        facts = collect(
            self.hass,
            readable(self.hass, self._entry),
            pack["questions"],
            never(self.hass, self._entry),
        )
        return bool(about(text, facts, pack["questions"])) or any(
            word in WORD.findall(fact.label.lower()) for word in words for fact in facts
        )

    def _about_home(self, user_input: ConversationInput) -> bool:
        """Whether a question names something the home knows about.

        Speech-to-text hears whether something is a question.
        """
        if not self._entry.options.get(CONF_HOME_AI) or not (
            user_input.text.strip().endswith("?")
        ):
            return False
        packs = self._entry.runtime_data.packs
        facts = collect(
            self.hass,
            readable(self.hass, self._entry),
            packs[pick_language(packs, user_input.language)]["questions"],
            never(self.hass, self._entry),
        )
        return bool(similar(user_input.text, facts))

    def _phrase(self, sentence: str, area_id: str | None = None) -> Phrase | None:
        """The own sentence that was said."""
        return find_phrase(self._entry.runtime_data.phrases, sentence, area_id)

    def _elsewhere(
        self, phrase: Phrase, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Said in a room it is not for: probably the television."""
        language = user_input.language
        # In a chat window, silence looks like a failure
        if phrase.elsewhere == QUIET and user_input.satellite_id is not None:
            return self._quiet(language, chat_log)
        joint = self._pack(user_input)["talk"]["or"]
        text = self._talk("elsewhere", language).format(
            areas=area_names(self.hass, phrase.areas, joint)
        )
        key = chat_log.conversation_id
        self._doubts[key] = (monotonic(), user_input.text, False)
        response = intent.IntentResponse(language=language)
        response.async_set_speech(text)
        return ConversationResult(response, key, continue_conversation=True)

    def _come_back(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult | None:
        """ "Back" or "once more": ask whether the last thing is meant."""
        language, done = user_input.language, self._entry.runtime_data.deeds
        wish = deeds.understand(user_input.text, self._pack(user_input))
        if wish is None:
            return None
        place = _place(user_input, chat_log)
        if wish == deeds.AGAIN:
            deed, way = done.latest(place), None
        else:
            deed, way = done.way_back(place) or (None, None)
        if deed is None:
            return self._exactly(
                self._talk("nothing_done", language), language, chat_log
            )
        said = deed.sentence.strip().rstrip(".!?")
        if wish == deeds.UNDO and not way:
            text = self._talk("cannot_undo", language).format(sentence=said)
            return self._exactly(text, language, chat_log)
        key = chat_log.conversation_id
        self._doubts[key] = (monotonic(), deed.sentence, False)
        if wish == deeds.UNDO:
            self._undoing[key] = deed
        response = intent.IntentResponse(language=language)
        text = None
        if way:
            text = deeds.question(
                deed, way, self._pack(user_input)["deeds"], names_of_areas(self.hass)
            )
        response.async_set_speech(
            text or self._talk(f"ask_{wish}", language).format(sentence=said)
        )
        return ConversationResult(response, key, continue_conversation=True)

    async def _async_undo(
        self, deed: Deed, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Put back what somebody did not want after all."""
        language, data = user_input.language, self._entry.runtime_data
        data.recent.other(_place(user_input, chat_log))
        way = data.deeds.way(deed)
        if not await data.deeds.async_undo(deed, way, user_input.context):
            return self._done(None, language, chat_log)
        key = "undone_partly" if way.partly else "undone"
        return self._exactly(self._talk(key, language), language, chat_log)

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
        slots = phrase.slots(user_input.text) or {}
        worked, said = await phrase.async_run(
            {
                # The way automations know it, so that their actions can be used
                "trigger": {
                    "platform": "conversation",
                    "sentence": user_input.text.strip(),
                    "slots": slots,
                    "device_id": user_input.device_id,
                    "satellite_id": user_input.satellite_id,
                },
                "slots": slots,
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
        if flawless and (reply := said or phrase.reply()) is not None:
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
        return ThinkingAloud(
            self.hass, chat_log, choose_text if wanted else None, self._add_name
        )

    async def _async_ask_home_ai(
        self,
        question: str,
        measure: str | None,
        user_input: ConversationInput,
        chat_log: ChatLog,
        *,
        offer: bool = True,
        when: str | None = None,
        in_vain: bool = False,
        wanted: Collection[str] = (),
    ) -> tuple[ConversationResult, str]:
        """Have a question about the home answered from its values."""
        with self._thinking_aloud("thinking_home", user_input, chat_log) as thinking:
            result, handled_by = await self._async_read_and_answer(
                question,
                measure,
                user_input,
                chat_log,
                offer=offer,
                when=when,
                in_vain=in_vain,
                wanted=wanted,
            )
            thinking.answer(result)
        return result, handled_by

    async def _async_answer_at_home(
        self,
        question: str,
        user_input: ConversationInput,
        when: str | None,
        wanted: Collection[str] = (),
        tip: str = "",
    ) -> str:
        """Have the AI for the home answer. Raises QuestionError."""
        options = self._entry.options
        packs = self._entry.runtime_data.packs
        pack_language = pick_language(packs, user_input.language)
        question = rename(
            question, self._entry.runtime_data.memory.names(user_input.language)
        )
        pack = packs[pack_language]
        advised = bool(tip)
        if not tip:
            memory = self._entry.runtime_data.memory
            tip = recall(self.hass, question, memory.tips(user_input.language), pack)
        if not wanted and not tip:
            try:
                await async_check(
                    self.hass,
                    self._entry,
                    options[CONF_HOME_AI],
                    pack=packs[pack_language],
                    question=question,
                    context=user_input.context,
                )
            except UnsureError as err:
                if err.offers and suggest_mode(options) == SUGGEST_OFF:
                    # Better no answer than one about something else
                    raise ClosedError(err.offers[0].name) from err
                raise
        rule, who = self._address(pack_language), ""
        me = packs[pack_language]["me"]
        if (writer := current()) and says_i(question, me):
            question = self._resolved(replace(user_input, text=question)).text
            if at_home(self.hass, options[CONF_HOME_AI]):
                who = me["note"].format(name=writer.name)
                rule = f"{rule} {me['rule'].format(name=writer.name)}"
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
            address=rule,
            when=when,
            wanted=wanted,
            who=who,
            tip=tip,
        )
        if writer and self._may_know(writer.person):
            pack = packs[pack_language]
            text = await async_home_or_away(
                self.hass,
                writer.person,
                question,
                text,
                pack["certain"],
                pack["questions"],
            )
        if (
            self._asks_advice
            and not advised
            and not tip
            and not wanted
            and not is_why(question, pack["questions"])
            and not await local.async_fits(
                self.hass,
                options[CONF_HOME_AI],
                pack=pack,
                question=question,
                answer=text,
                context=user_input.context,
            )
        ):
            raise UnsureError(answer=text)
        return text

    async def _async_read_and_answer(
        self,
        question: str,
        measure: str | None,
        user_input: ConversationInput,
        chat_log: ChatLog,
        *,
        offer: bool = True,
        when: str | None = None,
        in_vain: bool = False,
        wanted: Collection[str] = (),
    ) -> tuple[ConversationResult, str]:
        """Ask the AI for the home. If it does not know, offer something else."""
        language = user_input.language
        try:
            if in_vain:
                raise QuestionError("asked before")
            text = await self._async_answer_at_home(question, user_input, when, wanted)
            if text == self._disputed.get(chat_log.conversation_id):
                raise QuestionError("the same answer again")
        except UnsureError as err:
            return (
                self._ask_first(err, question, user_input, chat_log),
                _HOME_AI if err.answer else _SUGGESTION,
            )
        except QuestionError as err:
            _LOGGER.info("A question about the home was not answered: %s", err)
            suggestion = self._suggest(
                question, measure, user_input, chat_log, unless_known=False
            )
            if suggestion is not None:
                return suggestion, _SUGGESTION
            if isinstance(err, ClosedError):
                return self._closed_to_us(err, user_input, chat_log), _HOME_AI
            if (
                offer
                and self._asks_advice
                and not isinstance(err, TooSlowError)
                and (
                    self._names_something(replace(user_input, text=question))
                    or heard_of(self.hass, question, self._pack(user_input))
                )
            ):
                # An agent does not know the home, but who lives there does
                said = self._words(Occasion("no_answer"), language) or ""
                return (
                    self._ask_advice(question, said, user_input, chat_log),
                    _HOME_AI,
                )
            if not self._fallback_agent or not offer:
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
        return self._answer(text, question, user_input, chat_log), _HOME_AI

    def _answer(
        self,
        text: str,
        question: str,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Say it. Who asks why may want to know more than the home does."""
        language = user_input.language
        conversation_id = chat_log.conversation_id
        response = intent.IntentResponse(language=language)
        texts = self._entry.runtime_data.pack(language)["questions"]
        offer = self._fallback_agent is not None and is_why(question, texts)
        if offer:
            self._facts[conversation_id] = text
            self._offers[conversation_id] = question
            self._reasons[conversation_id] = text
            self._questions[conversation_id] = (
                monotonic(),
                [(question, texts["why_more"])],
            )
            text = f"{text} {texts['why_more']}"
        response.async_set_speech(text)
        return ConversationResult(
            response, conversation_id, continue_conversation=offer
        )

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
        return self._offer_reading(question, found, user_input, chat_log)

    def _offer_reading(
        self,
        question: str,
        found: list[Suggestion],
        user_input: ConversationInput,
        chat_log: ChatLog,
        which: str = "",
    ) -> ConversationResult | None:
        """Ask whether these values may be read. None if there are none."""
        if not found:
            return None
        names = {"name": found[0].name, "other": found[-1].name}
        key = "offer_reading" if len(found) == 1 else "offer_reading_choice"
        text = which.format(**names) or (
            self._words(Occasion(key, names), user_input.language) or ""
        )
        conversation_id = chat_log.conversation_id
        self._questions[conversation_id] = (monotonic(), [(question, text)])
        self._readings[conversation_id] = (question, found)
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(text)
        return ConversationResult(response, conversation_id, continue_conversation=True)

    def _ask_first(
        self,
        unsure: UnsureError,
        question: str,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Ask instead of answering a question about something else."""
        if result := self._offer_reading(question, unsure.offers, user_input, chat_log):
            return result
        if unsure.answer:
            return self._ask_right(
                Consulting(question, answered=True),
                self._pack(user_input)["advice"]["unsure"],
                unsure.answer,
                user_input,
                chat_log,
            )
        assert unsure.meant is not None
        texts = self._entry.runtime_data.pack(user_input.language)["understanding"]
        text = texts["ask"].format(word=unsure.meant.word, name=unsure.meant.name)
        conversation_id = chat_log.conversation_id
        self._questions[conversation_id] = (monotonic(), [(question, text)])
        self._names[conversation_id] = (question, unsure.meant)
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(text)
        return ConversationResult(response, conversation_id, continue_conversation=True)

    @property
    def _asks_advice(self) -> bool:
        """Whether the user may be asked for help."""
        options = self._entry.options
        return bool(options.get(CONF_HOME_AI)) and options.get(
            CONF_ASK_ADVICE, DEFAULT_ASK_ADVICE
        )

    def _closed_to_us(
        self, err: ClosedError, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """Say that there is something, but that it may not be read."""
        text = self._pack(user_input)["advice"]["closed"].format(name=err.name)
        return self._exactly(text, user_input.language, chat_log)

    def _facts_known(self, pack_language: str) -> list[Fact]:
        """Everything that may be read."""
        return collect(
            self.hass,
            readable(self.hass, self._entry),
            self._entry.runtime_data.packs[pack_language]["questions"],
            never(self.hass, self._entry),
        )

    def _consult(
        self,
        about: Consulting,
        text: str,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Say this and wait for the answer."""
        conversation_id = chat_log.conversation_id
        self._questions[conversation_id] = (monotonic(), [(about.question, text)])
        self._consulting[conversation_id] = about
        result = self._exactly(text, user_input.language, chat_log)
        return ConversationResult(
            result.response, conversation_id, continue_conversation=True
        )

    def _ask_advice(
        self,
        question: str,
        said: str,
        user_input: ConversationInput,
        chat_log: ChatLog,
        tries: int = 1,
    ) -> ConversationResult:
        """Ask where to look."""
        ask = random.choice(self._pack(user_input)["advice"]["ask"])
        about = Consulting(question, tries=tries)
        return self._consult(about, f"{said} {ask}".strip(), user_input, chat_log)

    def _ask_right(
        self,
        about: Consulting,
        frame: str,
        answer: str,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Give an answer, and ask whether it is the right one."""
        # What "And yesterday?" and "That is wrong" are about
        self._facts[chat_log.conversation_id] = answer
        self._meant[chat_log.conversation_id] = about.question
        text = frame.format(text=answer)
        return self._consult(about, text, user_input, chat_log)

    async def _async_advised(
        self,
        about: Consulting,
        history: list[tuple[str, str]],
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult | None:
        """Handle what was said to that. None if it is about something else."""
        pack, language = self._pack(user_input), user_input.language
        said = user_input.text.strip()
        answer = self._yes_or_no(user_input)
        texts = pack["advice"]
        if about.answered:
            if answer:
                text = random.choice(pack["talk"]["fine"])
                if about.tip:
                    memory = self._entry.runtime_data.memory
                    memory.advise(about.question, about.tip, language)
                    text = random.choice(texts["noted"])
                return self._finish(
                    self._exactly(text, language, chat_log), _LEARNED, chat_log
                )
            tip = without_no(said, pack)
            if answer is False and not is_tip(
                self.hass, tip, self._facts_known(self._pack_language(language)), pack
            ):
                if about.tries >= _MAX_TIPS:
                    text = texts["give_up"]
                    result = self._exactly(text, language, chat_log)
                    return self._finish(result, _HOME_AI, chat_log)
                result = self._ask_advice(
                    about.question, "", user_input, chat_log, about.tries + 1
                )
                return self._finish(result, _HOME_AI, chat_log)
            if tip == said and not is_tip(
                self.hass, tip, self._facts_known(self._pack_language(language)), pack
            ):
                return None
        else:
            if answer is False or knows_nothing(said, pack):
                return self._finish(self._quiet(language, chat_log), _NOBODY, chat_log)
            if answer:
                result = self._consult(about, texts["go_on"], user_input, chat_log)
                return self._finish(result, _HOME_AI, chat_log)
            tip = without_no(said, pack)
        if not tip or said.endswith("?") or self._phrase(said):
            return None
        if await async_elsewhere(self.hass, self._entry, user_input, history, set()):
            # A command
            return None
        result, handled_by = await self._async_try_tip(about, tip, user_input, chat_log)
        return self._finish(result, handled_by, chat_log)

    async def _async_try_tip(
        self,
        about: Consulting,
        tip: str,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> tuple[ConversationResult, str]:
        """Answer once more, now that we know where to look."""
        pack, language = self._pack(user_input), user_input.language
        tip = without_no(tip, pack)
        self._meant[chat_log.conversation_id] = about.question
        with self._thinking_aloud("thinking_home", user_input, chat_log) as thinking:
            try:
                text = await self._async_answer_at_home(
                    about.question, user_input, None, tip=tip
                )
            except QuestionError as err:
                _LOGGER.debug("The tip did not help: %s", err)
                # What it is about may not be read yet
                result = self._suggest(
                    tip, None, user_input, chat_log, unless_known=False
                )
                if result is not None:
                    question = self._readings[chat_log.conversation_id]
                    self._readings[chat_log.conversation_id] = (
                        about.question,
                        question[1],
                    )
                    thinking.answer(result)
                    return result, _SUGGESTION
                result = self._exactly(pack["advice"]["no_use"], language, chat_log)
            else:
                result = self._ask_right(
                    replace(about, tip=tip, answered=True),
                    pack["advice"]["right"],
                    text,
                    user_input,
                    chat_log,
                )
            thinking.answer(result)
        return result, _HOME_AI

    def _pack_language(self, language: str) -> str:
        return pick_language(self._entry.runtime_data.packs, language)

    async def _async_named(
        self,
        question: str,
        meant: Meant,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult | None:
        """Learn what a name stands for. None if it was no answer to that."""
        pack = self._entry.runtime_data.pack(user_input.language)
        name = other_name(self.hass, user_input.text, pack)
        if name is None:
            answer = self._yes_or_no(user_input)
            if answer is None:
                return None
            if not answer:
                return self._finish(
                    self._quiet(user_input.language, chat_log), _NOBODY, chat_log
                )
            name = meant.name
        self._entry.runtime_data.memory.call(meant.word, name, user_input.language)
        result, handled_by = await self._async_ask_home_ai(
            question, None, user_input, chat_log
        )
        return self._finish(result, handled_by, chat_log)

    async def _async_complete(
        self, user_input: ConversationInput, asked: list[Asked]
    ) -> str | None:
        """A mere "Why?", or a question without the room that was just talked about."""
        pack = self._entry.runtime_data.pack(user_input.language)
        sentence = user_input.text.strip()
        if only_why(self.hass, sentence, pack):
            return await local.async_rewrite(
                self.hass,
                self._entry.options[CONF_HOME_AI],
                pack=pack,
                sentence=sentence,
                old=asked[0].question,
                context=user_input.context,
            )
        if speaker_area_name(self.hass, user_input.device_id):
            # There, it is about the room of the speaker
            return None
        if not sentence.endswith("?") and user_input.satellite_id:
            return None
        full = in_the_same_room(self.hass, sentence, asked, pack)
        return full if full != sentence else None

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
        picked = by_id(self.hass, self._entry, user_input.text) or chosen(
            user_input.text, suggestions, packs[pick_language(packs, language)]
        )
        if not picked:
            answer = self._yes_or_no(user_input)
            texts = packs[pick_language(packs, language)]["understanding"]
            if answer is None and fits_all(
                self.hass, user_input.text, suggestions, texts
            ):
                result = self._offer_reading(
                    question, suggestions, user_input, chat_log, which=texts["which"]
                )
                return self._finish(result, _SUGGESTION, chat_log) if result else None
            if answer is None:
                return None
            if not answer:
                add(self.hass, self._entry, NEVER, [s.entity_id for s in suggestions])
                return self._finish(self._quiet(language, chat_log), _NOBODY, chat_log)
            picked = suggestions
        add(self.hass, self._entry, READ, [s.entity_id for s in picked])
        result, handled_by = await self._async_ask_home_ai(
            question,
            None,
            user_input,
            chat_log,
            wanted=[s.entity_id for s in picked],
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
        options = with_style(self._entry.options)
        return address(options, packs[pack_language], packs.values())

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
        answer = yes_or_no(user_input.text, pack)
        if answer is None and declines(user_input.text, pack):
            excluded = never(self.hass, self._entry)
            if (
                not areas_in(self.hass, user_input.text)
                and mentioned(self.hass, user_input.text, excluded) is None
            ):
                return False
        return answer

    def _take_doubt(self, conversation_id: str) -> tuple[str, bool] | None:
        """What we were not sure about, if that was only a moment ago."""
        found = self._doubts.pop(conversation_id, None)
        if found is None or monotonic() - found[0] > _ANSWER_WITHIN:
            return None
        return found[1:]

    def _talk(self, key: str, language: str) -> str:
        """One of our own short texts, the way the style speaks to people."""
        packs = self._entry.runtime_data.packs
        texts = packs[pick_language(packs, language)]["talk"][key]
        options = with_style(self._entry.options)
        return random.choice(texts[base_of(options, packs.values())])

    def _ask_addressed(
        self, user_input: ConversationInput, chat_log: ChatLog, chatter: bool
    ) -> ConversationResult | None:
        """ "Do you mean me?" None if silence is wanted, or if nothing was wanted."""
        pack = self._entry.runtime_data.pack(user_input.language)
        said = normalize(user_input.text)
        if (
            self._entry.options.get(CONF_UNRECOGNIZED, UNRECOGNIZED_SILENT)
            != UNRECOGNIZED_REPLY
            or self._yes_or_no(user_input) is not None
            or said in {*pack["hush"]["stop"], *pack["hush"]["enough"]}
        ):
            return None
        conversation_id = chat_log.conversation_id
        self._doubts[conversation_id] = (
            monotonic(),
            user_input.text.strip(),
            chatter,
        )
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(self._talk("addressed", user_input.language))
        return ConversationResult(response, conversation_id, continue_conversation=True)

    async def _async_small_talk(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
        *,
        confirmed: bool = False,
    ) -> tuple[ConversationResult, str]:
        """Answer somebody who talks to us about nothing in particular."""
        language = user_input.language
        packs = self._entry.runtime_data.packs
        pack_language = pick_language(packs, language)
        response = intent.IntentResponse(language=language)
        if not self._is_chatter(user_input):
            if self._fallback_agent:
                # A small model knows who is meant, but has nothing sensible to say
                result = await self._async_pass_on(
                    _with_prompt(user_input, packs[pack_language]["talk"]["small"]),
                    chat_log,
                )
                return result, _SMALL_TALK
            if home_ai := self._entry.options.get(CONF_HOME_AI):
                text = await local.async_small_talk(
                    self.hass,
                    home_ai,
                    pack=packs[pack_language],
                    sentence=user_input.text.strip(),
                    address=self._address(pack_language),
                    context=user_input.context,
                )
                if text:
                    response.async_set_speech(text)
                    return (
                        ConversationResult(response, chat_log.conversation_id),
                        _SMALL_TALK,
                    )
        # Meant for us, but nothing one could answer
        text = self._talk("again", language)
        if not confirmed:
            text = self._words(Occasion("not_understood"), language) or text
        response.async_set_speech(text)
        return (
            ConversationResult(
                response, chat_log.conversation_id, continue_conversation=True
            ),
            _NOBODY,
        )

    def _exactly(
        self, text: str, language: str, chat_log: ChatLog
    ) -> ConversationResult:
        """Say exactly this."""
        response = intent.IntentResponse(language=language)
        response.async_set_speech(text)
        return ConversationResult(response, chat_log.conversation_id)

    def _may_know(self, person: str) -> bool:
        """Whether the butler may read where somebody is."""
        state = self.hass.states.get(person)
        return state is not None and may_read(
            self.hass, state, readable(self.hass, self._entry)
        )

    async def _async_certain(
        self, sentence: str, asked: Sequence[Asked], user_input: ConversationInput
    ) -> tuple[str, str] | None:
        """What Home Assistant knows without an AI, and who is responsible for it."""
        if not self._entry.options.get(CONF_HOME_AI):
            return None
        sentence = sentence.strip()
        pack = self._entry.runtime_data.pack(user_input.language)
        texts, words = pack["certain"], pack["questions"]
        excluded = never(self.hass, self._entry)
        if text := updates(self.hass, sentence, excluded, texts):
            return text, _HOME_AI
        writer = current()
        if writer is None or not self._may_know(writer.person):
            return None
        if asked and (question := another_time(sentence, asked[0].question, texts)):
            sentence = question
        answers = [item.answer for item in asked]
        if text := await async_was_home(
            self.hass, writer.person, sentence, answers, texts, words
        ):
            return text, _HOME_AI
        if not while_away(sentence, texts):
            return None
        between = last_absence(await async_times(self.hass, writer.person))
        if (
            between is None
            or await local.async_about(
                self.hass,
                self._entry.options[CONF_HOME_AI],
                pack=pack,
                sentence=sentence,
                context=user_input.context,
            )
            != local.NEWS
        ):
            return None
        news = await async_news(
            self.hass,
            readable(self.hass, self._entry),
            excluded,
            pack["news"],
            words,
            reported=reported(self.hass, self._entry),
            between=between,
        )
        return f"{absence(*between, texts, words)} {news}", _NEWS

    async def _async_look_again(
        self, asked: Sequence[Asked], user_input: ConversationInput, chat_log: ChatLog
    ) -> str | None:
        """Answer the last question once more. None if nothing else comes out."""
        if not asked or not self._entry.options.get(CONF_HOME_AI):
            return None
        question, before = asked[0].question, asked[0].answer
        if found := await self._async_certain(question, asked[1:], user_input):
            text = found[0]
        else:
            with self._thinking_aloud("thinking_home", user_input, chat_log):
                try:
                    text = await self._async_answer_at_home(question, user_input, None)
                except (UnsureError, QuestionError) as err:
                    _LOGGER.debug("Nothing else was found: %s", err)
                    return None
        if before.endswith(text):
            return None
        pack = self._entry.runtime_data.pack(user_input.language)
        return pack["certain"]["looked_again"].format(text=text)

    async def _async_news(
        self, user_input: ConversationInput, chat_log: ChatLog
    ) -> ConversationResult:
        """ "Did anything happen today?" """
        pack = self._entry.runtime_data.pack(user_input.language)
        yesterday = pack["questions"]["days"]["-1"] in user_input.text.lower()
        text = await async_news(
            self.hass,
            readable(self.hass, self._entry),
            never(self.hass, self._entry),
            pack["news"],
            pack["questions"],
            reported=reported(self.hass, self._entry),
            yesterday=yesterday,
        )
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(text)
        return ConversationResult(response, chat_log.conversation_id)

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
        self._entry.runtime_data.deeds.meant(user_input.context, commands)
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
        if (
            result is not None
            and (occasion := already(result.response, before))
            and occasion.key == "light_already_off"
            and (plan := self._lights_of_room(user_input))
            and plan.step
            and (more := await self._async_follow_plan(plan, user_input, chat_log))
        ):
            # "Light office off" was only about the lamp with that name
            return more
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

    def _lights_of_room(self, user_input: ConversationInput) -> dim.Plan | None:
        """What to do with the lights there, if it is about a room."""
        return rooms.understand(
            self.hass,
            user_input.text,
            self._pack(user_input),
            user_input.device_id,
            never(self.hass, self._entry),
        )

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
            plan = self._lights_of_room(user_input)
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
        if (
            named.room
            and (plan := self._lights_of_room(user_input))
            and (result := await self._async_follow_plan(plan, user_input, chat_log))
        ):
            return self._finish(result, _HOME_ASSISTANT, chat_log)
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
        if asked is not None and said in words["enough"]:
            # "Cancel" is about our question, not about the music
            return self._quiet(user_input.language, chat_log)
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
        text = self._for_others(agent_id, user_input)
        if agent_id != HOME_ASSISTANT_AGENT and not at_home(self.hass, agent_id):
            # An agent reads the whole conversation, and what we have answered in it
            hide_names(self.hass, chat_log)
        return await conversation.async_converse(
            hass=self.hass,
            text=text,
            conversation_id=chat_log.conversation_id,
            context=user_input.context,
            language=user_input.language,
            agent_id=agent_id,
            device_id=user_input.device_id,
            satellite_id=user_input.satellite_id,
            extra_system_prompt=user_input.extra_system_prompt,
        )

    def _for_others(self, agent_id: str, user_input: ConversationInput) -> str:
        """The sentence as an AI may read it."""
        text = user_input.text.strip()
        if agent_id == HOME_ASSISTANT_AGENT:
            return text
        return outside(self.hass, agent_id, text, self._pack(user_input)["me"])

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

    def _tell_target(
        self, response: intent.IntentResponse, user_input: ConversationInput
    ) -> None:
        """Home Assistant always says what is measured, even if asked what is set."""
        if response.response_type != intent.IntentResponseType.QUERY_ANSWER:
            return
        packs = self._entry.runtime_data.packs
        texts = packs[pick_language(packs, user_input.language)]["climate"]
        thermostats = [s for s in response.matched_states if s.domain == "climate"]
        if len(thermostats) != 1 or not (
            {*normalize(user_input.text).split()} & {*texts["asks_target"]}
        ):
            return
        target = thermostats[0].attributes.get("temperature")
        measured = thermostats[0].attributes.get("current_temperature")
        if target is None:
            return
        key = "target" if measured is None else "target_and_measured"
        values = {"target": target, "measured": measured}
        response.async_set_speech(
            texts[key].format(
                **{
                    name: f"{value:g}".replace(".", texts["decimal"])
                    for name, value in values.items()
                    if value is not None
                }
            )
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
