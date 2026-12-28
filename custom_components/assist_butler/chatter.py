"""Tell scraps of conversation from something meant for the assistant.

Runs locally on the recognized text only. It is deliberately cautious: a real
command taken for chatter is worse than chatter that is looked at once more.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from difflib import SequenceMatcher
import re
from typing import Any

from .const import FILTER_OFF, FILTER_STRICT

_WORDS = re.compile(r"[^\w']+")
_SENTENCES = re.compile(r"[.!?…]+")
_TWICE = re.compile(r"(.+?)(?: \1)+")
# How much has to be the same, and by how much more than the next one
_ALIKE = 0.7
_AHEAD = 0.1
_SHORTEST = 4
_MAX_WORDS = 3
# Another spelling of the same name
_SAME_NAME = 0.8
_NAME_FROM = 5


def normalize(text: str) -> str:
    """Lower case, no punctuation, single spaces."""
    return _WORDS.sub(" ", text.lower()).strip()


def without_wake_word(text: str, pack: Mapping[str, Any]) -> str:
    """Within a conversation "Alexa, stop the shutter" is said out of habit."""
    words = "|".join(re.escape(word) for word in pack["wake"])
    rest = re.sub(rf"^\W*(?:{words})\b[\W_]+", "", text, flags=re.IGNORECASE)
    return rest if normalize(rest) else text


def once(text: str) -> str:
    """ "Darker darker" is "darker". Some say it again to be sure."""
    return found[1] if (found := _TWICE.fullmatch(text)) else text


def is_number(text: str, pack: Mapping[str, Any]) -> bool:
    """Whether a sentence is nothing but a number."""
    said = normalize(text).replace(" ", "")
    return said.isdigit() or bool(re.fullmatch(pack["number"], said))


def is_chatter(text: str, *, mode: str, fillers: Iterable[str], max_words: int) -> bool:
    """Return whether a sentence is most likely not meant for us."""
    if mode == FILTER_OFF:
        return False
    words = normalize(text).split()
    if not words or len(words) > max_words:
        return True

    # Speech-to-text tends to loop on noise: the same sentence over and over
    sentences = [s for part in _SENTENCES.split(text) if (s := normalize(part))]
    if (
        len(sentences) > 1
        and len(set(sentences)) == 1
        and len(sentences[0].split()) > 2
    ):
        return True

    known = {normalize(filler) for filler in fillers}
    others = [word for word in words if word not in known]
    if not others:
        return True
    # Strict: a long sentence that is nearly all filler words
    return mode == FILTER_STRICT and len(words) >= 5 and len(others) == 1


def for_agent(text: str, verbs: Iterable[str], names: Iterable[str]) -> str | None:
    """Return what somebody is to be asked: "Ask Jeeves why ..." -> "why ..."."""
    names = [re.escape(name.strip()) for name in names if name.strip()]
    if not names:
        return None
    match = re.fullmatch(
        rf"\W*(?:{'|'.join(map(re.escape, verbs))})\s+(?:\w+\s+)??"
        rf"(?:{'|'.join(names)})\b[\s,:.]*(\w.*)",
        text.strip(),
        re.IGNORECASE | re.DOTALL,
    )
    return match[1] if match else None


def alike(heard: str, known: Iterable[str]) -> str | None:
    """The known word that was most likely meant: "Stefanie" is "Stephanie"."""
    found = {
        word: ratio
        for word in known
        if min(len(heard), len(word)) >= _NAME_FROM
        and heard[0] == word[0]
        and (ratio := SequenceMatcher(None, heard, word).ratio()) >= _SAME_NAME
    }
    return max(found, key=found.__getitem__) if found else None


def closest(said: str, known: Mapping[str, Iterable[str]]) -> str | None:
    """The only one that looks like what was heard: "hexabon" is "hexagon"."""
    words = normalize(said).split()
    heard = "".join(words)
    if len(heard) < _SHORTEST or len(words) > _MAX_WORDS:
        return None
    ranked = sorted(
        (
            (
                max(
                    (
                        SequenceMatcher(
                            None, heard, normalize(name).replace(" ", "")
                        ).ratio()
                        for name in names
                    ),
                    default=0.0,
                ),
                key,
            )
            for key, names in known.items()
        ),
        reverse=True,
    )
    if not ranked or ranked[0][0] < _ALIKE:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < _AHEAD:
        return None
    return ranked[0][1]


def last_question(asked: str) -> str:
    """The question itself, without what was said before it."""
    before, mark, _ = asked.rstrip().rpartition("?")
    if not mark:
        return asked.strip()
    start = max(before.rfind(end) for end in (". ", "! ", "? ")) + 1
    return f"{before[start:].strip()}?"
