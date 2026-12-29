"""How the butler talks: the styles that come with it, and your own.

There are three basic ones in every language. Characters have their own texts and
build on a basic one: whatever they have no text for is said the way of that one.
Some come with the butler for a language, and people can add their own.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_OWN_STYLES,
    CONF_PERSON_STYLES,
    CONF_STYLE,
    CONF_USUAL_STYLE,
    DEFAULT_STYLE,
    DOMAIN,
    STYLES,
)
from .music import compiled, plain
from .occasions import Occasion
from .writer import current

if TYPE_CHECKING:
    from . import ButlerConfigEntry

SIGNAL_STYLE = f"{DOMAIN}_style"
# A few words for the list of styles. The AI gets the sound instead
ABOUT = "about"
BASE = "base"
CHARACTERS = "characters"
SOUND = "sound"
TEXTS = "responses"

_VOWELS = "aeiouyäöü"
_SIMILAR = str.maketrans("bdgcqvwzß", "ptkkkffss")

# Letters, digits, spaces and hyphens: it is also part of a command for the AI
_NAME = re.compile(r"\w[\w -]{0,38}\w")


def own_styles(options: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The styles somebody added, by name."""
    return options.get(CONF_OWN_STYLES, {})


def characters(options: Mapping[str, Any], pack: Mapping[str, Any]) -> list[str]:
    """Those for a language and the own ones, by name."""
    return list(dict.fromkeys([*pack[CHARACTERS], *own_styles(options)]))


def all_styles(options: Mapping[str, Any], pack: Mapping[str, Any]) -> list[str]:
    """Everything there is to choose from."""
    return [*STYLES, *characters(options, pack)]


def labels(options: Mapping[str, Any], pack: Mapping[str, Any]) -> dict[str, str]:
    """All styles as shown in a list, with a few words about them."""
    found = {}
    for style in all_styles(options, pack):
        about = (character(style, options, [pack]) or {}).get(ABOUT)
        found[style] = f"{style}: {about}" if about else style
    return found


def character(
    style: str, options: Mapping[str, Any], packs: Iterable[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    """What makes a style special. None for the basic ones. Own ones come first."""
    found = (pack[CHARACTERS].get(style) for pack in packs)
    return own_styles(options).get(style) or next((c for c in found if c), None)


def current_style(
    options: Mapping[str, Any], packs: Iterable[Mapping[str, Any]]
) -> str:
    """The chosen style, or the default if it is gone."""
    style = options.get(CONF_STYLE, DEFAULT_STYLE)
    known = style in STYLES or character(style, options, packs)
    return style if known else DEFAULT_STYLE


def base_of(options: Mapping[str, Any], packs: Iterable[Mapping[str, Any]]) -> str:
    """The basic style behind the chosen one."""
    style = options.get(CONF_STYLE, DEFAULT_STYLE)
    base = (character(style, options, packs) or {}).get(BASE, style)
    return base if base in STYLES else DEFAULT_STYLE


def usable_name(
    name: str, options: Mapping[str, Any], packs: Mapping[str, Any], before: str | None
) -> bool:
    """Whether a style may be called that. It has to be unique, also when spoken."""
    if not _NAME.fullmatch(name):
        return False
    # The first ones are entries on the page, next to the own styles
    taken = {
        "new",
        "import",
        "export",
        # One that comes with the butler can be replaced by an own version
        *(plain(s) for s in (*STYLES, *own_styles(options)) if s != before),
    }
    for pack in packs.values():
        for names in pack["style"]["names"].values():
            taken |= {plain(known) for known in names}
        taken |= {plain(word) for word in pack["style"]["usual"]}
    return plain(name) not in taken


def spoken_name(style: str, pack: Mapping[str, Any]) -> str:
    """What to call a style."""
    names = pack["style"]["names"].get(style)
    return names[0] if names else style


def address(
    options: Mapping[str, Any],
    pack: Mapping[str, Any],
    packs: Iterable[Mapping[str, Any]],
) -> str:
    """How the chosen style speaks to people, as a rule for an AI."""
    rule = pack["address"][base_of(options, packs)]
    style = current_style(options, packs)
    if (own := character(style, options, packs)) is None:
        return rule
    sound = own.get(SOUND) or style
    return f"{rule} {pack['style']['sound'].format(sound=sound)}"


@callback
def switch_style(hass: HomeAssistant, entry: ButlerConfigEntry, style: str) -> None:
    """Talk like that from now on."""
    packs = entry.runtime_data.packs.values()
    own = entry.options.get(CONF_PERSON_STYLES, {})
    if (writer := current()) and writer.person in own:
        # The others keep theirs
        options = {**entry.options, CONF_PERSON_STYLES: {**own, writer.person: style}}
        hass.config_entries.async_update_entry(entry, options=options)
        entry.runtime_data.responder.use(entry.options)
        return
    changes = {CONF_STYLE: style}
    if style in STYLES:
        changes[CONF_USUAL_STYLE] = style
    elif (before := current_style(entry.options, packs)) in STYLES:
        changes[CONF_USUAL_STYLE] = before
    hass.config_entries.async_update_entry(entry, options={**entry.options, **changes})
    entry.runtime_data.responder.use(entry.options)
    async_dispatcher_send(hass, f"{SIGNAL_STYLE}_{entry.entry_id}")


@dataclass(slots=True, frozen=True)
class Change:
    """What somebody wants to know or to have."""

    # None to hear which ones there are
    style: str | None
    # What was asked for, if there is no such style
    unknown: str = ""


def _sound(name: str) -> str:
    """Roughly how a name sounds: "HAL", "Hall" and "hell" are the same."""
    text = plain(name).replace("ph", "f").replace("x", "ks").translate(_SIMILAR)
    text = text[:1] + text[1:].replace("h", "")
    return re.sub(r"(.)\1+", r"\1", "".join(c for c in text if c not in _VOWELS))


def _similar(
    said: str, options: Mapping[str, Any], pack: Mapping[str, Any]
) -> str | None:
    """The only character that sounds like it. Speech-to-text guesses names."""
    wanted = _sound(said)
    # One consonant is not enough to tell
    found = [name for name in characters(options, pack) if _sound(name) == wanted]
    return found[0] if len(wanted) > 1 and len(found) == 1 else None


def _find(said: str, options: Mapping[str, Any], pack: Mapping[str, Any]) -> str | None:
    """The style that was meant. "Piraten" is "Pirat", too."""
    wanted = plain(said)
    words = pack["style"]
    if wanted in {plain(word) for word in words["usual"]}:
        usual = options.get(CONF_USUAL_STYLE, base_of(options, [pack]))
        return usual if usual in STYLES else DEFAULT_STYLE
    for style in all_styles(options, pack):
        for name in (style, *words["names"].get(style, [])):
            known = plain(name)
            if wanted == known or (
                len(known) > 2 and wanted in {known + end for end in words["endings"]}
            ):
                return style
    return None


def understand(
    text: str, options: Mapping[str, Any], pack: Mapping[str, Any]
) -> Change | None:
    """What a sentence asks for. None if it is not about the style."""
    text = " ".join(text.split()).strip(" .?!,")
    if (change := _understand(text, options, pack)) is None:
        # "Talk. Talk like a pirate."
        last = re.split(r"[.!?]\s+", text)[-1]
        if last != text:
            change = _understand(last, options, pack)
    return change


def _understand(
    text: str, options: Mapping[str, Any], pack: Mapping[str, Any]
) -> Change | None:
    sentences = pack["style"]["sentences"]
    for sentence in sentences["list"]:
        if compiled(sentence).fullmatch(text):
            return Change(None)
    # These name the style, so an unknown one deserves an answer
    for kind in ("clear", "loose", "like"):
        for sentence in sentences[kind]:
            if match := compiled(sentence).fullmatch(text):
                said = match["text"].strip()
                if style := _find(said, options, pack):
                    return Change(style)
                # Not for loose ones: "party mode" is not about a pirate
                if kind != "loose" and (style := _similar(said, options, pack)):
                    return Change(style)
                if kind == "clear":
                    return Change(None, said)
    return None


@callback
def async_change(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    change: Change,
    pack: Mapping[str, Any],
) -> Occasion:
    """Do it and return what to say, already in the new style."""
    if change.style is None:
        names = ", ".join(spoken_name(s, pack) for s in all_styles(entry.options, pack))
        if change.unknown:
            return Occasion("style_unknown", {"name": change.unknown, "styles": names})
        return Occasion("style_list", {"styles": names})
    switch_style(hass, entry, change.style)
    return Occasion("style_changed", {"name": spoken_name(change.style, pack)})
