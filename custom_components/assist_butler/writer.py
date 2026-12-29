"""Who is typing. In a chat window, Home Assistant knows it for certain.

Nobody is told by the butler: the name stays in Home Assistant, and only an AI that
runs at home learns who "I" is. For all others, what was said stays as it was typed.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
import random
import re
from typing import Any

from homeassistant.components.conversation import (
    AssistantContent,
    ChatLog,
    ConversationInput,
    ToolResultContent,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er

from .const import CONF_PERSON_STYLES, CONF_STYLE

# Everything else may be on the internet, whatever it says
_LOCAL_PLATFORMS = {"ollama"}
_CLOUD_MODEL = "cloud"
_WORD = re.compile(r"[\w'’-]+")
# A sentence that ends like this already speaks to somebody: "Of course, Sir."
_SPEAKS_TO = re.compile(r",\s*\w+[.!]?$")
# Nobody uses a name in a long explanation
_LONGEST = 120
HIDDEN = "…"


@dataclass(slots=True)
class Writer:
    """Somebody with an account of their own."""

    person: str
    name: str
    # What was typed
    said: str
    # What was put for "my office", and how it was typed
    swaps: tuple[tuple[str, str], ...] = ()


_WRITER: ContextVar[Writer | None] = ContextVar("assist_butler_writer", default=None)


def current() -> Writer | None:
    """Who is typing right now, if anybody."""
    return _WRITER.get()


@contextmanager
def typing(writer: Writer | None) -> Iterator[None]:
    """Remember who is typing until the answer is there."""
    token = _WRITER.set(writer)
    try:
        yield
    finally:
        _WRITER.reset(token)


def people(hass: HomeAssistant) -> dict[str, State]:
    """Everybody with an account, by person entity."""
    return {
        state.entity_id: state
        for state in hass.states.async_all("person")
        if state.attributes.get("user_id")
    }


def find(
    hass: HomeAssistant, user_input: ConversationInput, excluded: Collection[str]
) -> Writer | None:
    """Who typed it. None if it was spoken, or if the account is not a person's."""
    user_id = user_input.context.user_id
    if user_input.satellite_id is not None or user_id is None:
        return None
    for person, state in people(hass).items():
        if state.attributes["user_id"] == user_id and person not in excluded:
            if not (words := state.name.split()):
                return None
            return Writer(person, words[0], user_input.text)
    return None


def with_style(options: Mapping[str, Any]) -> Mapping[str, Any]:
    """The options, with the style for whoever is typing."""
    if (writer := current()) and (
        style := options.get(CONF_PERSON_STYLES, {}).get(writer.person)
    ):
        return {**options, CONF_STYLE: style}
    return options


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


def resolve(
    hass: HomeAssistant,
    text: str,
    writer: Writer,
    things: Collection[str],
    texts: Mapping[str, Any],
) -> str:
    """Put the proper name for "my office", if exactly one thing is called that."""
    names = {writer.name.lower() + end for end in ("", "s", "'s", "'")}
    called: dict[str, dict[str, None]] = {}
    areas = ar.async_get(hass).async_list_areas()
    for groups in (
        [(area.name, (area.name, *area.aliases)) for area in areas],
        [(thing, (thing,)) for thing in things],
    ):
        found: dict[str, dict[str, None]] = {}
        for proper, known in groups:
            for name in known:
                words = _words(name)
                rest = [word for word in words if word not in names]
                if len(words) == 2 and len(rest) == 1:
                    found.setdefault(rest[0], {})[proper] = None
        # A room comes before a device of the same name
        called = {**found, **called}
    mine = "|".join(texts["mine"])
    before = "|".join(texts["joins"]) or "(?!)"
    pattern = re.compile(rf"\b(?:({before})|(?:{mine}))\s+([\w-]+)", re.IGNORECASE)

    def proper(match: re.Match[str]) -> str:
        fits = list(called.get(match[2].lower(), {}))
        if len(fits) != 1:
            return match[0]
        join = texts["joins"].get((match[1] or "").lower(), "")
        put = f"{join} {fits[0]}".strip()
        writer.swaps = (*writer.swaps, (put, match[0]))
        return put

    return pattern.sub(proper, text)


def says_i(text: str, texts: Mapping[str, Any]) -> bool:
    """Whether a sentence is about whoever says it."""
    return bool({*_words(text)} & {*texts["i"], *texts["mine"]})


def at_home(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether an AI certainly runs at home."""
    entity = er.async_get(hass).async_get(entity_id)
    if entity is None or entity.platform not in _LOCAL_PLATFORMS:
        return False
    entry = hass.config_entries.async_get_entry(entity.config_entry_id or "")
    part = entry and entry.subentries.get(entity.config_subentry_id or "")
    # Ollama passes these on to its own servers
    return not (part and _CLOUD_MODEL in str(part.data.get("model", "")).lower())


def as_typed(hass: HomeAssistant, entity_id: str, request: str) -> str:
    """A request without the names we have put for "my office"."""
    writer = current()
    if writer and writer.swaps and not at_home(hass, entity_id):
        for put, typed in writer.swaps:
            request = request.replace(put, typed)
    return request


def outside(
    hass: HomeAssistant, entity_id: str, sentence: str, texts: Mapping[str, Any]
) -> str:
    """A sentence for an AI: without the name of the writer, unless they typed it."""
    writer = current()
    if writer is None or at_home(hass, entity_id):
        return sentence
    sentence = as_typed(hass, entity_id, sentence)
    name = re.compile(rf"\b{re.escape(writer.name)}\b", re.IGNORECASE)
    if name.search(writer.said):
        return sentence
    return name.sub(texts["i"][0], sentence)


def _names(hass: HomeAssistant) -> re.Pattern[str] | None:
    """Everybody who lives here."""
    names = {
        name
        for state in hass.states.async_all("person")
        for name in (state.name, *state.name.split())
        if len(name) > 1
    }
    if not names:
        return None
    known = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"\b(?:{known})(?:['’]?s)?\b", re.IGNORECASE)


def without_names(hass: HomeAssistant, text: str) -> str:
    """Hide who lives here."""
    names = _names(hass)
    return names.sub(HIDDEN, text) if names else text


def hide_names(hass: HomeAssistant, chat_log: ChatLog) -> None:
    """Hide who lives here in everything but what people typed themselves.

    An agent reads the whole conversation: our answers, and what Home Assistant noted
    about each command.
    """
    if (names := _names(hass)) is None:
        return

    def hide(value: Any) -> Any:
        if isinstance(value, str):
            return names.sub(HIDDEN, value)
        if isinstance(value, Mapping):
            return {key: hide(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [hide(item) for item in value]
        return value

    for index, item in enumerate(chat_log.content):
        if isinstance(item, AssistantContent):
            calls = item.tool_calls
            chat_log.content[index] = replace(
                item,
                content=hide(item.content),
                tool_calls=calls
                and [replace(call, tool_args=hide(call.tool_args)) for call in calls],
            )
        elif isinstance(item, ToolResultContent):
            if hasattr(item, "result"):
                hidden = {"result": replace(item.result, data=hide(item.result.data))}
            else:  # Before Home Assistant 2026.12
                hidden = {"tool_result": hide(item.tool_result)}
            chat_log.content[index] = replace(item, **hidden)


def call_by_name(text: str, name: str, share: int) -> str:
    """Add the name to a short statement, now and then."""
    text = text.rstrip()
    if (
        not text
        or len(text) > _LONGEST
        or text[-1] in "?…:"
        or name.lower() in _words(text)
        or _SPEAKS_TO.search(text)
        or random.random() * 100 >= share
    ):
        return text
    end = text[-1] if text[-1] in ".!" else ""
    return f"{text.removesuffix(end) if end else text}, {name}{end or '.'}"
