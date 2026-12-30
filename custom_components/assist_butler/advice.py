"""Advice of the user: "Look at the plug in the basement".

If the butler has no answer, or doubts that it is the right one, it asks for a tip
and tries again. Only what turned out to be right is remembered, for questions
about the same thing in the same room.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import re
from typing import Any

from homeassistant.core import HomeAssistant

from .questions import Fact, is_why, similar
from .readable import areas_in, content

# As much as two questions have to have in common
_ALIKE = 0.6
# So many values can be meant by a tip
_MOST = 4
_LONGEST = 200


@dataclass(slots=True, frozen=True)
class Consulting:
    """What the user was asked."""

    question: str
    # The advice that led to an answer, if there was one
    tip: str = ""
    # Whether it was an answer to agree to, or a request for a tip
    answered: bool = False
    # How often there was a request
    tries: int = 0


def is_tip(
    hass: HomeAssistant, sentence: str, facts: list[Fact], pack: Mapping[str, Any]
) -> bool:
    """Whether somebody says where to look, without being asked.

    "Look for yesterday" is the same question about another day.
    """
    texts, said = pack["advice"], sentence.strip().lower()
    if said.endswith("?") or not (found := re.match(texts["starts"], said)):
        return False
    if about_time(said, pack):
        return True
    rest = said[found.end() :]
    days = {*pack["questions"]["days"].values()}
    days |= {day.lower() for day in pack["questions"]["weekdays"]}
    if days & {*re.findall(r"\w+", rest)}:
        return False
    words = " ".join(content(hass, rest, pack["understanding"]))
    return bool(words and similar(words, facts))


def about_time(tip: str, pack: Mapping[str, Any]) -> bool:
    """Whether what was before matters, too: "Compare the timestamps"."""
    return bool(re.search(pack["advice"]["time"], tip.lower()))


def without_no(sentence: str, pack: Mapping[str, Any]) -> str:
    """The advice in "No, look at the plug"."""
    refusals = "|".join(map(re.escape, (*pack["no"], *pack["wrong"])))
    rest = re.sub(rf"^((?:{refusals})\b[\s,.!]*)+", "", sentence.strip(), flags=re.I)
    return rest[:_LONGEST].strip()


def knows_nothing(sentence: str, pack: Mapping[str, Any]) -> bool:
    """Whether the user does not know either."""
    return bool(re.search(pack["advice"]["no_idea"], sentence.lower()))


def named(tip: str, facts: list[Fact]) -> list[Fact]:
    """The values a tip is about: those with most of its words in their name."""
    found = [facts[index] for index in similar(tip, facts)]
    return found[:_MOST]


def _gist(
    hass: HomeAssistant, question: str, pack: Mapping[str, Any]
) -> tuple[set[str], set[str], bool]:
    """What a question is about, where, and whether it asks for a reason."""
    return (
        {*content(hass, question, pack["understanding"])},
        {*areas_in(hass, question)},
        is_why(question, pack["questions"]),
    )


def recall(
    hass: HomeAssistant,
    question: str,
    tips: Iterable[tuple[str, str]],
    pack: Mapping[str, Any],
) -> str:
    """The tip for a question like this one, or nothing. The latest one counts."""
    words, areas, why = _gist(hass, question, pack)
    best, result = 0.0, ""
    for known, tip in tips:
        its_words, its_areas, its_why = _gist(hass, known, pack)
        if its_areas != areas or its_why != why or not words & its_words:
            continue
        alike = len(words & its_words) / len(words | its_words)
        if alike >= max(_ALIKE, best):
            best, result = alike, tip
    return result
