"""What the AI in the home can do before the interpreter is asked.

A small model writes poor commands, but it sorts and compares well. So it only
says what kind of sentence it is, and which learned sentence means the same. What
is carried out never comes from the model: it is a command that worked before,
changed at most in area, direction or number, and checked here without any AI.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher
import logging
import re
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .asked import Asked
from .background import TIMES
from .chatter import normalize
from .interpreter import CHATTER, COMMAND, HOME, KNOWLEDGE, known_areas
from .learning import Learned
from .readable import content
from .writer import as_typed

_LOGGER = logging.getLogger(__name__)

KINDS = [COMMAND, HOME, KNOWLEDGE, CHATTER]
# About nothing in particular: what has happened, or the butler itself
NEWS, BUTLER, _OTHER = "news", "butler", "other"
# The interpreter still has to be asked if this leads nowhere
_TIMEOUT = 4
# So many learned sentences fit into a small model
_MOST = 40
_ALIKE = 0.8
# Nobody asks for news in fewer words without naming them
_ASKED = 3
# Shorter words are too often alike by chance
_LONG = 4
_NEW, _FOLLOW, _COMPLAINT = "new", "follow", "complaint"
# So much of an answer tells what the question was about
_ANSWER = 150
_QUESTION = 200
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


@dataclass(slots=True, frozen=True)
class Sorted:
    """What kind of sentence it is, and what time a question is about."""

    kind: str
    when: str | None = None


@dataclass(slots=True, frozen=True)
class Reference:
    """What a sentence has to do with the questions before.

    Either a complete question, or somebody may be complaining.
    """

    question: str = ""
    complaint: bool = False


async def _async_ask(
    hass: HomeAssistant,
    entity_id: str,
    context: Context,
    request: str,
    structure: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Ask the AI. Returns nothing if it does not work: others can be asked."""
    data = await _async_generate(hass, entity_id, context, request, structure)
    return data if isinstance(data, Mapping) else {}


async def _async_generate(
    hass: HomeAssistant,
    entity_id: str,
    context: Context,
    request: str,
    structure: Mapping[str, Any] | None = None,
) -> Any:
    try:
        async with asyncio.timeout(_TIMEOUT):
            result = await hass.services.async_call(
                "ai_task",
                "generate_data",
                {
                    "task_name": "Assist Butler sorting",
                    "entity_id": entity_id,
                    "instructions": as_typed(hass, entity_id, request),
                    **({"structure": structure} if structure else {}),
                },
                blocking=True,
                return_response=True,
                context=context,
            )
    except (HomeAssistantError, TimeoutError) as err:
        _LOGGER.debug("Sorting failed: %s", err)
        return None
    return (result or {}).get("data")


async def async_sort(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    sentence: str,
    context: Context,
) -> Sorted | None:
    """Have a sentence sorted, not answered."""
    texts = pack["local"]
    data = await _async_ask(
        hass,
        entity_id,
        context,
        f"{texts['sort']}\n\n{texts['sentence']}: {sentence}",
        {
            "kind": {
                "required": True,
                "selector": {"select": {"options": KINDS}},
            },
            "when": {
                "required": True,
                "selector": {"select": {"options": TIMES}},
            },
        },
    )
    if (kind := data.get("kind")) not in KINDS:
        return None
    return Sorted(kind, when if (when := data.get("when")) in TIMES else None)


async def async_refer(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    sentence: str,
    asked: list[Asked],
    context: Context,
) -> Reference:
    """Whether a sentence is about one of the last questions, the latest first."""
    texts = pack["local"]
    lines = [
        texts["refer"],
        "",
        *(
            f"{number}: {item.question} → {item.answer[:_ANSWER]}"
            for number, item in enumerate(asked, 1)
        ),
        "",
        f"{texts['new_sentence']}: {sentence}",
    ]
    data = await _async_ask(
        hass,
        entity_id,
        context,
        "\n".join(lines),
        {
            "relation": {
                "required": True,
                "selector": {"select": {"options": [_NEW, _FOLLOW, _COMPLAINT]}},
            },
            "number": {
                "required": True,
                "selector": {"number": {"min": 0, "max": len(asked), "step": 1}},
            },
        },
    )
    relation = data.get("relation")
    if relation == _COMPLAINT:
        words = {*re.findall(r"\w+", sentence.lower())}
        doubts = {*pack["no"], *pack["wrong"], *texts["doubts"]}
        if not sentence.rstrip().endswith("?") or words & doubts:
            return Reference(complaint=asked[0].fresh)
        # "Is Tom there?" does not say that anything was wrong
        if content(hass, sentence, pack["understanding"]) and not (
            words & {*texts["and"]}
        ):
            return Reference()
        relation = _FOLLOW
    if relation != _FOLLOW:
        return Reference()
    try:
        number = min(max(int(data.get("number", 1)), 1), len(asked))
    except TypeError, ValueError:
        number = 1
    old = asked[number - 1].question
    text = await async_rewrite(
        hass, entity_id, pack=pack, sentence=sentence, old=old, context=context
    )
    if not text:
        return Reference()
    if normalize(text) == normalize(old):
        # Nothing new was asked. Whoever understands more may know what is wrong
        return Reference(complaint=True)
    return Reference(f"{text.rstrip(' .!?')}?")


async def async_rewrite(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    sentence: str,
    old: str,
    context: Context,
) -> str:
    """Complete a sentence with what was asked before. Empty if that fails."""
    texts = pack["local"]
    text = await _async_generate(
        hass,
        entity_id,
        context,
        f"{texts['rewrite']}\n\n{texts['old_question']}: {old}\n"
        f"{texts['new_sentence']}: {sentence}\n{texts['new_question']}:",
    )
    if not isinstance(text, str) or "\n" in (text := text.strip()):
        return ""
    return text if len(text) <= _QUESTION else ""


async def async_about(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    sentence: str,
    context: Context,
) -> str:
    """Whether a sentence is about the butler, or about what has happened.

    A question of its own: with two kinds more, a small model sorts everything
    else worse.
    """
    data = await _async_ask(
        hass,
        entity_id,
        context,
        f"{pack['talk']['about']}\n\n{pack['local']['sentence']}: {sentence}",
        {
            "about": {
                "required": True,
                "selector": {"select": {"options": [NEWS, BUTLER, _OTHER]}},
            }
        },
    )
    about = str(data.get("about") or _OTHER)
    if about == NEWS and not _asks_for_news(sentence, pack["talk"]["news_words"]):
        return _OTHER
    return about


def _asks_for_news(sentence: str, words: Collection[str]) -> bool:
    """Whether this can be about news at all.

    A small model has to choose something, and takes "Back." or "Yes." for it.
    """
    text = normalize(sentence)
    return any(re.search(rf"\b{re.escape(word)}", text) for word in words) or (
        sentence.rstrip().endswith("?") and len(text.split()) >= _ASKED
    )


async def async_small_talk(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    sentence: str,
    address: str,
    context: Context,
) -> str:
    """A short answer to "How are you?". Empty if there is none worth saying."""
    texts = pack["local"]
    text = await _async_generate(
        hass,
        entity_id,
        context,
        f"{pack['talk']['small']}\n- {address}\n\n{texts['sentence']}: {sentence}",
    )
    if not isinstance(text, str):
        return ""
    text = " ".join(text.replace("*", "").split()).strip('"„“ ')
    # A question would have to be answered, and a number is made up
    if not text or len(text) > _QUESTION or "?" in text or _NUMBER.search(text):
        return ""
    return text


async def async_subject(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    question: str,
    quantities: list[str],
    context: Context,
) -> tuple[str, str]:
    """What a question is about, in its own words, and what has to be looked up."""
    data = await _async_ask(
        hass,
        entity_id,
        context,
        f"{pack['understanding']['subject']}\n\n"
        f"{pack['questions']['question']}: {question}",
        {
            "device": {"required": True, "selector": {"text": {}}},
            "quantity": {
                "required": True,
                "selector": {"select": {"options": quantities}},
            },
        },
    )
    return str(data.get("device") or ""), str(data.get("quantity") or "")


async def async_fits(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    question: str,
    answer: str,
    context: Context,
) -> bool:
    """Whether an answer is about what was asked. If in doubt, it is.

    Asked in two ways: a small model often doubts what is right, but hardly ever
    both times. It cannot tell whether the content is true.
    """
    texts = pack["advice"]
    both = f"{pack['questions']['question']}: {question}\n{texts['answer']}: {answer}"
    yes_no = {"required": True, "selector": {"select": {"options": ["yes", "no"]}}}
    text = {"required": True, "selector": {"text": {}}}
    data = await _async_ask(
        hass, entity_id, context, f"{texts['fits']}\n\n{both}", {"fits": yes_no}
    )
    if data.get("fits") != "no":
        return True
    data = await _async_ask(
        hass,
        entity_id,
        context,
        f"{both}\n\n{texts['helps']}",
        {"asked": text, "told": text, "helps": yes_no},
    )
    return data.get("helps") != "no"


async def async_match(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    sentence: str,
    area: str,
    learned: Iterable[Learned],
    context: Context,
) -> Learned | None:
    """The learned sentence that means the same, as far as the AI can tell."""
    texts = pack["local"]
    spoken = normalize(sentence)
    items = sorted(
        learned,
        key=lambda item: SequenceMatcher(None, spoken, item.sentence).ratio(),
        reverse=True,
    )[:_MOST]
    if not items:
        return None
    lines = [
        texts["match"],
        f"{texts['speaker_area']}: {area or '-'}",
        "",
        f"0: {texts['none']}",
        *(
            f"{number}: „{item.sentence}“ = {item.commands[0]}"
            for number, item in enumerate(items, 1)
        ),
        "",
        f"{texts['sentence']}: {sentence}",
    ]
    data = await _async_ask(
        hass,
        entity_id,
        context,
        "\n".join(lines),
        {
            "number": {
                "required": True,
                "selector": {"number": {"min": 0, "max": len(items), "step": 1}},
            }
        },
    )
    try:
        number = int(data.get("number", 0))
    except TypeError, ValueError:
        return None
    return items[number - 1] if 0 < number <= len(items) else None


def _alike(one: str, other: str) -> bool:
    """Whether two words are the same, misheard, or one is part of the other."""
    if one == other:
        return True
    if min(len(one), len(other)) < _LONG:
        return False
    return (
        one in other
        or other in one
        or SequenceMatcher(None, one, other).ratio() >= _ALIKE
    )


def _in(word: str, words: Iterable[str]) -> bool:
    return any(_alike(word, other) for other in words)


def _area_words(areas: Mapping[str, list[str]]) -> set[str]:
    return {
        word
        for names in areas.values()
        for name in names
        for word in normalize(name).split()
        if len(word) > 2
    }


def _heard(part: str, words: Iterable[str]) -> set[str]:
    """The spoken words that stand for a part of the name of an area."""
    return {
        word
        for word in words
        if word == part
        # "Officelight", but not the "bath" in "bathing"
        or (len(part) > _LONG and part in word)
        or (
            min(len(word), len(part)) > _LONG
            and SequenceMatcher(None, word, part).ratio() >= _ALIKE
        )
    }


def _areas_meant(
    words: Collection[str], areas: Mapping[str, list[str]]
) -> set[str] | None:
    """Areas that fit best to what was said, several if a word fits to all of them.

    Returns None if different areas were named: "kitchen and bedroom".
    """
    found: dict[str, tuple[int, set[str]]] = {}
    for area_id, names in areas.items():
        for name in names:
            parts = {part for part in normalize(name).split() if len(part) > 2}
            heard = [spoken for part in parts if (spoken := _heard(part, words))]
            if heard and len(heard) > found.get(area_id, (0, set()))[0]:
                found[area_id] = (len(heard), set().union(*heard))
    if not found:
        return set()
    best = max(score for score, _ in found.values())
    winners = {area: heard for area, (score, heard) in found.items() if score == best}
    explained = set.intersection(*winners.values())
    if any(heard - explained for _, heard in found.values()):
        return None
    return set(winners)


def _sides(words: Collection[str], pairs: Iterable[list[list[str]]]) -> list[set[int]]:
    """For every pair of opposites, which of the two were said."""
    return [
        {side for side, group in enumerate(pair) if set(group) & set(words)}
        for pair in pairs
    ]


def adapt(
    hass: HomeAssistant,
    pack: Mapping[str, Any],
    sentence: str,
    area: str,
    item: Learned,
) -> str | None:
    """The command for a sentence that means the same as a learned one.

    Area, direction and number are taken from what was said now. Returns None if
    anything else differs: then somebody who understands more has to be asked.
    """
    if len(item.commands) != 1:
        return None
    texts = pack["local"]
    command = item.commands[0]
    said, before = normalize(sentence), item.sentence
    words, old_words = said.split(), before.split()
    command_words = normalize(command).split()
    if any(part in f"{said} {command.lower()}" for part in texts["guarded"]):
        return None
    # "Too bright" and "brighter" are no opposites, but not the same either
    if any((mark in said) != (mark in before) for mark in texts["marks"]):
        return None

    areas = {key: names for key, names in known_areas(hass).items() if names}
    command = _with_area(command, words, old_words, area, item, areas)
    if command is None:
        return None
    changed = _with_direction(command, words, old_words, texts)
    if changed is None:
        return None
    command, directed = changed

    numbers, old_numbers = _NUMBER.findall(said), _NUMBER.findall(before)
    if numbers != old_numbers:
        in_command = _NUMBER.findall(command)
        if not len(numbers) == len(old_numbers) == len(in_command) == 1:
            return None
        command = _NUMBER.sub(numbers[0], command)

    ignored = _area_words(areas) | {
        word for pair in texts["opposites"] for group in pair for word in group
    }
    # "Ceiling light": whatever was named before has to be named now
    for word in command_words:
        if (
            len(word) >= _LONG
            and word not in ignored
            and _in(word, old_words)
            and not _in(word, words)
        ):
            return None
    if directed:
        # Whatever is named only now, or not any more, may be another device
        small = {*pack["fillers"], *texts["polite"], *ignored}

        def unexplained(these: list[str], known: list[str]) -> bool:
            return any(
                len(word) >= _LONG
                and word not in small
                and not _in(word, known)
                and not _areas_meant([word], areas)
                for word in these
            )

        if unexplained(words, [*old_words, *command_words]) or unexplained(
            old_words, words
        ):
            return None
    elif SequenceMatcher(None, said, before).ratio() < texts["close_enough"]:
        return None
    return command


def _with_area(
    command: str,
    words: list[str],
    old_words: list[str],
    area: str,
    item: Learned,
    areas: Mapping[str, list[str]],
) -> str | None:
    """Put in the area that was said, or the one of the speaker."""
    names = sorted(
        ((name, area_id) for area_id, all_ in areas.items() for name in all_),
        key=lambda pair: -len(pair[0]),
    )
    inside = next(
        (
            (name, area_id)
            for name, area_id in names
            if re.search(rf"\b{re.escape(name)}\b", command, re.IGNORECASE)
        ),
        None,
    )
    here = next((key for key, all_ in areas.items() if area in all_), None)
    meant, before = _areas_meant(words, areas), _areas_meant(old_words, areas)
    if meant is None or before is None:
        return None
    if len(meant) > 1:
        meant &= {here}
        if not meant:
            return None
    if inside is None:
        # A device by its name. Another area would be another device
        return None if meant and not before & meant else command
    name, old = inside
    if not meant:
        # The word for it may only be known in that room
        if before or item.area != area:
            return None
        return command
    (target,) = meant
    if target == old:
        return command
    return re.sub(
        rf"\b{re.escape(name)}\b", lambda _: areas[target][0], command, flags=re.I
    )


def _with_direction(
    command: str, words: list[str], old_words: list[str], texts: Mapping[str, Any]
) -> tuple[str, bool] | None:
    """Turn it around if the opposite was said. Also whether it has a direction."""
    pairs = texts["opposites"]
    now, before = _sides(words, pairs), _sides(old_words, pairs)
    for number, swap in enumerate(texts["swaps"]):
        side = next(
            (
                side
                for side, word in enumerate(swap)
                if re.search(rf"\b{word}\b", command, re.IGNORECASE)
            ),
            None,
        )
        if side is None:
            continue
        said = now[number]
        if len(said) > 1 or bool(said) != bool(before[number]):
            return None
        if said and side not in said:
            command = re.sub(
                rf"\b{swap[side]}\b", swap[1 - side], command, flags=re.IGNORECASE
            )
        return command, True
    return (command, False) if now == before else None
