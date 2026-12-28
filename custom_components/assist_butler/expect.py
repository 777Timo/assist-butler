"""What fits a question that is still open, and what probably was not said at all.

Speech-to-text turns a short "all" into "hallo", or even into a whole command that
nobody gave. Whoever was just asked which lamp to dim rarely means the shutter.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.components.conversation import ConversationInput
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar

from .chatter import is_number, normalize
from .examine import async_examine
from .named import DOMAINS, names_of

if TYPE_CHECKING:
    from . import ButlerConfigEntry

# Seconds after a question in which a sentence is most likely the answer
ANSWER_SOON = 25
_COMMANDS = ("phrase", "trigger", "climate", "music", "intent", "dim", "cover")
_SHORTEST = 4


def _touch(some: Iterable[str], others: Iterable[str]) -> bool:
    """Whether they have a word in common. "Light" is part of "nightlight"."""
    others = [word for word in others if len(word) >= _SHORTEST]
    return any(
        len(word) >= _SHORTEST and any(word in o or o in word for o in others)
        for word in some
    )


def _kind(entity_id: str) -> str:
    """Lamps are often plugged into a switch."""
    domain = entity_id.partition(".")[0]
    return "light" if domain in DOMAINS else domain


def _topics(
    hass: HomeAssistant, history: list[tuple[str, str]], pack: Mapping[str, Any]
) -> set[str]:
    """What kinds of devices a conversation is about."""
    text = f" {normalize(' '.join(t for turn in history for t in turn))} "
    return {
        kind
        for kind, words in pack["topics"].items()
        if any(word in text for word in words)
    } | {
        _kind(state.entity_id)
        for state in hass.states.async_all((*DOMAINS, "cover", "climate"))
        if any(
            f" {name} " in text
            for name in map(normalize, names_of(hass, state.entity_id)[0])
            if len(name) >= _SHORTEST
        )
    }


async def async_elsewhere(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    user_input: ConversationInput,
    history: list[tuple[str, str]],
    about: set[str] | None,
) -> bool:
    """Whether this is a command for something the question was not about.

    "about" are the devices to choose from. None if we do not know them, as the
    question came from an AI or was what to do with a device.
    """
    pack = entry.runtime_data.pack(user_input.language)
    # Never passed on anyway
    if is_number(user_input.text, pack):
        return False
    found = await async_examine(
        hass, entry, user_input.text, user_input.device_id, user_input.satellite_id
    )
    if found.key not in _COMMANDS or found.asks:
        return False
    if about and about & set(found.entities):
        return False
    talk = {w for turn in history for text in turn for w in normalize(text).split()}
    ignored = {*pack["dim"]["all"], *pack["named"]["skip"]}
    names: set[str] = set()
    places: set[str] = set()
    for entity_id in found.entities:
        known, area_id = names_of(hass, entity_id)
        area = ar.async_get(hass).async_get_area(area_id) if area_id else None
        if area:
            for name in (area.name, *area.aliases):
                places.update(normalize(name).split())
        for name in known:
            names.update(normalize(name).split())
    # The same room does not make it the same device
    if _touch(names - places - ignored, talk):
        return False
    if about is not None:
        return True
    # "Which light?" - "Dining table on". After "which one?" anything may be right
    topics = _topics(hass, history, pack)
    if not topics or topics & {_kind(e) for e in found.entities}:
        return False
    # "To 21 degrees" may well be the answer, "kitchen shutter up" is not
    said = set(normalize(user_input.text).split()) - ignored
    return found.key in ("music", "phrase", "trigger") or _touch(names | places, said)
