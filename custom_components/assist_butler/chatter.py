"""Tell scraps of conversation from something meant for the assistant.

Runs locally on the recognized text only. It is deliberately cautious: a real
command taken for chatter is worse than chatter that is looked at once more.
"""

from __future__ import annotations

from collections.abc import Iterable
import re

from .const import FILTER_OFF, FILTER_STRICT

_WORDS = re.compile(r"[^\w']+")
_SENTENCES = re.compile(r"[.!?…]+")


def normalize(text: str) -> str:
    """Lower case, no punctuation, single spaces."""
    return _WORDS.sub(" ", text.lower()).strip()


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
