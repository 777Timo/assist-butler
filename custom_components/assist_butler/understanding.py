"""Whether what a question is about can be read at all.

A small model answers with whatever it gets. Asked whether the fireplace is on, it
takes the lamp next to it if that is all it may read. So the names in the home are
compared here first, without any AI. Only if a word of the question leads nowhere
is the AI asked what the question is about. It never decides what happens then.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from . import local
from .labels import never, readable
from .questions import OPENING, QuestionError, is_why
from .readable import (
    MAX_SUGGESTIONS,
    WORD,
    Suggestion,
    areas_in,
    content,
    may_read,
    may_suggest,
    names_of_areas,
    spoken_name,
)

if TYPE_CHECKING:
    from . import ButlerConfigEntry
    from .asked import Asked

ON_OFF = "on_off"
OPEN_CLOSED = "open_closed"
OTHER = "other"
# What one can look up -> device classes that tell
_CLASSES = {
    "temperature": {"temperature"},
    "brightness": {"illuminance"},
    "humidity": {"humidity", "moisture"},
    "battery": {"battery"},
    "power": {"power"},
    "energy": {"energy"},
    "gas": {"gas"},
    "weather": set(),
}
QUANTITIES = [ON_OFF, OPEN_CLOSED, *_CLASSES, OTHER]
_OPENINGS = {"door", "garage_door", OPENING, "window"}
# These say best whether something is on
_RUNNING = {"running", "heat", "power", "plug"}
# And these are about something else
_NOT_RUNNING = {"battery", "connectivity", "problem", "tamper", "update", *_OPENINGS}
# Whether these are on can be told, but only if they are available
_DEVICES = {"climate", "fan", "light", "media_player", "switch", "water_heater"}
# Shorter words are part of too many others: "Tor" and "Monitor"
_PART = 4


@dataclass(slots=True, frozen=True)
class Meant:
    """Something that goes by another name than the one in the question."""

    word: str
    name: str


class UnsureError(QuestionError):
    """Somebody has to be asked before there can be an answer."""

    def __init__(
        self,
        *,
        offers: list[Suggestion] | None = None,
        meant: Meant | None = None,
        answer: str = "",
    ) -> None:
        """Values that may not be read yet, another name, or a doubtful answer."""
        super().__init__("not certain what the question is about")
        self.offers = offers or []
        self.meant = meant
        self.answer = answer


class ClosedError(QuestionError):
    """There is something, but it may not be read."""

    def __init__(self, name: str) -> None:
        """With the word from the question."""
        super().__init__("what was asked may not be read")
        self.name = name


@dataclass(slots=True)
class _Named:
    """What has a word in its name."""

    known: bool = False
    # There is one, but it must not be offered either
    closed: bool = False
    hidden: list[State] | None = None
    alike: str = ""
    # Longer words that end with it: "Backofen" for "Ofen"
    known_parts: set[str] | None = None
    hidden_parts: set[str] | None = None


def _stem(word: str, endings: Iterable[str]) -> str:
    """Without the ending of the plural."""
    if len(word) > 5:
        for ending in endings:
            if word.endswith(ending):
                return word.removesuffix(ending)
    return word


def _is(word: str, token: str, endings: Iterable[str]) -> bool:
    return token == word or _stem(token, endings) == _stem(word, endings)


def _search(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    word: str,
    lamps: Collection[str],
    texts: Mapping[str, Any],
) -> _Named:
    """Look a word up in the names of everything there is."""
    endings = texts["endings"]
    stem = _stem(word, endings)
    allowed = set(readable(hass, entry))
    declined = never(hass, entry)
    registry = er.async_get(hass)
    found = _Named(hidden=[], known_parts=set(), hidden_parts=set())
    for state in hass.states.async_all():
        entity = registry.async_get(state.entity_id)
        aliases = [a for a in entity.aliases if isinstance(a, str)] if entity else []
        names = [name for name in (state.name, *aliases) if stem in name.lower()]
        if not names or state.state == STATE_UNAVAILABLE:
            continue
        known = may_read(hass, state, allowed) and state.entity_id not in declined
        if not known and not may_suggest(state, entity, declined):
            if state.domain in _DEVICES and not (entity and entity.hidden_by):
                found.closed |= any(
                    _is(word, token, endings)
                    for name in names
                    for token in WORD.findall(name.lower())
                )
            continue
        for name in names:
            tokens = WORD.findall(name.lower())
            if any(_is(word, token, endings) for token in tokens):
                # The lamp at the fireplace is not the fireplace
                if lamps and any(lamp in token for token in tokens for lamp in lamps):
                    if known:
                        found.alike = found.alike or name
                elif known:
                    found.known = True
                elif state.state != STATE_UNKNOWN:
                    found.hidden.append(state)
            elif len(word) >= _PART:
                parts = {t for t in tokens if t.endswith((word, stem))}
                (found.known_parts if known else found.hidden_parts).update(parts)
    return found


def _tells(state: State, quantity: str) -> bool:
    """Whether a value is about what was asked."""
    kind = state.attributes.get("device_class")
    if quantity == ON_OFF:
        return state.domain == "binary_sensor" and kind not in _NOT_RUNNING
    if quantity == OPEN_CLOSED:
        return kind in _OPENINGS
    return quantity == OTHER or kind in _CLASSES[quantity]


def _best(
    states: Iterable[State],
    quantity: str,
    areas: Collection[str],
    asked: Collection[str] = (),
) -> list[Suggestion]:
    """The values that tell most, by name. Two at most.

    Asked for the level of the tank, its pump is not what is wanted.
    """

    def rank(state: State) -> tuple[int, bool, int, str]:
        name = spoken_name(state).lower()
        fits = sum(word in name for word in asked)
        for area in areas:
            name = name.replace(area, " ")
        clear = state.attributes.get("device_class") in _RUNNING
        return (-fits, quantity == ON_OFF and not clear, len(WORD.findall(name)), name)

    fitting = {s.entity_id: s for s in states if _tells(s, quantity)}
    ordered = sorted(fitting.values(), key=rank)
    ordered = [s for s in ordered if rank(s)[:3] == rank(ordered[0])[:3]]
    return [Suggestion(s.entity_id, spoken_name(s)) for s in ordered[:MAX_SUGGESTIONS]]


async def async_check(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    ai: str,
    *,
    pack: Mapping[str, Any],
    question: str,
    context: Context,
) -> None:
    """Raise UnsureError if the question is about something we only know by name.

    Most questions are about what can be read, and take no AI and no time here.
    """
    texts = pack["understanding"]
    if is_why(question, pack["questions"]):
        # That is about how it is, not about a single thing
        return
    asked = question.lower()
    lamps = [] if any(lamp in asked for lamp in texts["lamps"]) else texts["lamps"]
    unclear: dict[str, _Named] = {}
    for word in content(hass, question, texts):
        found = _search(hass, entry, word, lamps, texts)
        if not found.known and (
            found.hidden
            or found.alike
            or found.closed
            or (len(found.hidden_parts) == 1 and not found.known_parts)
        ):
            unclear[word] = found
    if not unclear:
        return
    device, quantity = await local.async_subject(
        hass, ai, pack=pack, question=question, quantities=QUANTITIES, context=context
    )
    if quantity not in QUANTITIES:
        quantity = OTHER
    named = set(WORD.findall(device.lower()))
    said = {word.lower(): word for word in WORD.findall(question)}
    for word, found in unclear.items():
        if word not in named:
            continue
        if found.hidden and (
            offers := _best(
                found.hidden,
                quantity,
                names_of_areas(hass),
                content(hass, question, texts),
            )
        ):
            raise UnsureError(offers=offers)
        if found.alike:
            raise UnsureError(meant=Meant(said[word], found.alike))
        if found.hidden_parts and not found.hidden and not found.known_parts:
            part = next(iter(found.hidden_parts))
            raise UnsureError(meant=Meant(said[word], part.capitalize()))
        if found.closed and quantity == ON_OFF:
            raise ClosedError(said[word])


def other_name(hass: HomeAssistant, answer: str, pack: Mapping[str, Any]) -> str | None:
    """What was meant instead: "No, the fireplace". None if it is no such answer."""
    texts = pack["understanding"]
    refused = {*pack["no"], *pack["wrong"]}
    words = [w for w in content(hass, answer, texts) if w not in refused]
    if not 0 < len(words) <= 3 or answer.strip().endswith("?"):
        return None
    names = [state.name.lower() for state in hass.states.async_all()]
    if not all(any(word in name for name in names) for word in words):
        return None
    said = {word.lower(): word for word in WORD.findall(answer)}
    return " ".join(said.get(word, word) for word in words)


def heard_of(hass: HomeAssistant, question: str, pack: Mapping[str, Any]) -> bool:
    """Whether anything in the home has a name from the question, readable or not."""
    words = [
        w for w in content(hass, question, pack["understanding"]) if len(w) > _PART
    ]
    return any(
        word in state.name.lower()
        for state in hass.states.async_all()
        for word in words
    )


def rename(question: str, words: Mapping[str, str]) -> str:
    """Use the names of the home for what goes by another name here."""
    return re.sub(r"\w+", lambda found: words.get(found[0].lower(), found[0]), question)


def only_why(hass: HomeAssistant, sentence: str, pack: Mapping[str, Any]) -> bool:
    """Whether a sentence is a mere "Why?", about whatever was said before."""
    return is_why(sentence, pack["questions"]) and not (
        content(hass, sentence, pack["understanding"]) or areas_in(hass, sentence)
    )


def in_the_same_room(
    hass: HomeAssistant, question: str, asked: Iterable[Asked], pack: Mapping[str, Any]
) -> str:
    """Add the room of the last question: "Is it cold or warm?".

    Only for questions about how it is in a room, and if nothing else is named.
    """
    texts = pack["understanding"]
    everywhere = {*pack["questions"]["everywhere"], *pack["questions"]["garden"]}
    words = content(hass, question, texts)
    if (
        not words
        or areas_in(hass, question)
        or {*re.findall(r"\w+", question.lower())} & everywhere
        or not all(any(felt in word for felt in texts["room"]) for word in words)
    ):
        return question
    for item in asked:
        said = item.question.lower()
        for name in names_of_areas(hass):
            if found := re.search(rf"\b{re.escape(name)}\b", said):
                room = item.question[found.start() : found.end()]
                return f"{question.rstrip(' ?.!')} ({room})?"
    return question
