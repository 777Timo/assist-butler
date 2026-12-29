"""Turn loosely worded sentences into commands Home Assistant knows.

The AI only rewrites the sentence. It has no access to the home, and whatever it
writes is thrown away unless it matches one of the allowed commands. Carrying
them out is left to Home Assistant.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .background import TIMES
from .const import MAX_COMMANDS
from .readable import MEASURES

# Somebody is standing there, waiting
TIMEOUT = 15

COMMAND = "command"
QUESTION = "question"
KNOWLEDGE = "knowledge"
HOME = "home"
IMPOSSIBLE = "impossible"
CHATTER = "chatter"
UNCLEAR = "unclear"
KINDS = [COMMAND, QUESTION, HOME, KNOWLEDGE, IMPOSSIBLE, CHATTER, UNCLEAR]

_TOKENS = re.compile(r"\{\w*\}|[()\[\]|{}]|\s+|[^()\[\]|{}\s]+")
_OPEN = {"(": ")", "[": "]"}


class CommandError(ValueError):
    """An allowed command that is not written correctly."""


class InterpreterError(Exception):
    """The AI gave no usable answer."""


@dataclass(slots=True, frozen=True)
class Interpretation:
    """What the AI made of a sentence."""

    kind: str
    commands: tuple[str, ...] = ()
    question: str = ""
    measure: str | None = None
    # Whether a question is about now, earlier or later. None if nobody said so
    when: str | None = None


def _tidy(command: str) -> str:
    return " ".join(command.split()).rstrip(" .?!")


def compile_command(
    pattern: str, areas: Iterable[str] = (), *, named: bool = False
) -> re.Pattern[str]:
    """Translate an allowed command into a regular expression.

    (a|b) is a choice, [a] can be left out, {area}, {number} and {text} stand
    for the name of an area, a number and any short text. With named, whatever
    is in curly brackets stands for some words, and is known by that name.
    """
    names = "|".join(re.escape(a) for a in sorted(areas, key=len, reverse=True))
    slots = {
        # Up to two short words in front: "in the", "auf der", "dans la"
        "{area}": rf"(?:\w{{1,4}} ){{0,2}}(?:{names})" if names else r"(?!)",
        "{number}": r"\d{1,3}(?:[.,]\d)?",
        "{text}": r"(?P<text>[^\n]{1,60}?)",
    }
    pattern = _tidy(pattern)
    if named:
        slots = {
            f"{{{name}}}": rf"\b(?P<{name}>[^\n]{{1,60}}?)\b"
            for name in re.findall(r"\{([^\W\d]\w*)\}", pattern)
        }
    if not pattern or pattern.count("{text}") > 1:
        raise CommandError(pattern)
    result = ""
    closing: list[str] = []
    for token in _TOKENS.findall(pattern):
        if token in slots:
            result += slots[token]
        elif token in _OPEN:
            closing.append(_OPEN[token])
            result += "(?:"
        elif token in (")", "]"):
            if not closing or closing.pop() != token:
                raise CommandError(pattern)
            result += ")" if token == ")" else ")?"
        elif token == "|":
            if not closing:
                raise CommandError(pattern)
            result += "|"
        elif token[0] in "{}":
            raise CommandError(pattern)
        else:
            result += r"\s*" if token.isspace() else re.escape(token)
    if closing:
        raise CommandError(pattern)
    try:
        return re.compile(result, re.IGNORECASE)
    except re.error as err:  # The same name twice
        raise CommandError(pattern) from err


def clean_commands(commands: Iterable[str]) -> list[str]:
    """Drop empty ones and duplicates. Raises CommandError."""
    cleaned = list(dict.fromkeys(c.strip() for c in commands if c.strip()))
    for command in cleaned:
        compile_command(command)
    return cleaned


def known_areas(hass: HomeAssistant) -> dict[str, list[str]]:
    """Names of the areas with something Assist may use, by area id."""
    devices = dr.async_get(hass)
    used = set()
    for entity in er.async_get(hass).entities.values():
        area_id = entity.area_id
        if area_id is None and entity.device_id:
            device = devices.async_get(entity.device_id)
            area_id = device.area_id if device else None
        if (
            area_id
            and area_id not in used
            and async_should_expose(hass, "conversation", entity.entity_id)
        ):
            used.add(area_id)
    return {
        area.id: [area.name, *sorted(area.aliases)]
        for area in ar.async_get(hass).async_list_areas()
        if area.id in used
    }


def speaker_area_name(hass: HomeAssistant, device_id: str | None) -> str | None:
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    if device is None or device.area_id is None:
        return None
    area = ar.async_get(hass).async_get_area(device.area_id)
    return area.name if area else None


def instructions(
    pack: Mapping[str, Any],
    *,
    language: str,
    commands: Iterable[str],
    areas: Iterable[list[str]],
    speaker_area: str | None,
    hints: str,
    history: Iterable[tuple[str, str]],
    sentence: str,
    kinds: Iterable[str] = KINDS,
    address: str = "",
) -> str:
    """Everything the AI gets to know."""
    texts = pack["interpreter"]
    lines = [
        texts["task"],
        f"{texts['language']}: {language}",
        "",
        texts["kinds_title"],
        *(f"- {kind}: {texts['kinds'][kind]}" for kind in kinds),
        "",
        texts["commands_title"],
        *(f"- {command}" for command in commands),
        "",
        texts["areas_title"],
        *(f"- {' = '.join(names)}" for names in areas),
        "",
        texts["rules_title"],
        *(f"- {rule}" for rule in (*texts["rules"], address) if rule),
    ]
    if hints.strip():
        lines += ["", texts["hints_title"], hints.strip()]
    lines += ["", f"{texts['speaker_area']}: {speaker_area or texts['unknown']}"]
    now = dt_util.now()
    lines.append(
        f"{texts['today']}: {pack['questions']['weekdays'][now.weekday()]} {now:%d.%m.%Y}"
    )
    for said, asked in history:
        lines += [f"{texts['said_before']}: {said}", f"{texts['you_asked']}: {asked}"]
    lines.append(f"{texts['sentence']}: {sentence}")
    return "\n".join(lines)


def _read(data: Any, allowed: list[re.Pattern[str]]) -> Interpretation:
    """Check an answer. Nothing in it is trusted."""
    if not isinstance(data, Mapping) or (kind := data.get("kind")) not in KINDS:
        raise InterpreterError("not an answer in the requested format")
    if kind == QUESTION:
        question = data.get("question")
        if not isinstance(question, str) or not question.strip():
            raise InterpreterError("a question without a text")
        return Interpretation(kind, question=" ".join(question.split())[:200])
    if kind == HOME:
        # Without recognition mistakes, and complete if it was an answer to us
        question = data.get("question")
        text = " ".join(question.split())[:200] if isinstance(question, str) else ""
        measure = data.get("measure")
        return Interpretation(
            kind,
            question=text,
            measure=measure if measure in MEASURES else None,
            when=when if (when := data.get("when")) in TIMES else None,
        )
    if kind != COMMAND:
        return Interpretation(kind)

    raw = data.get("commands")
    if isinstance(raw, str):
        raw = raw.splitlines()
    if not isinstance(raw, list) or not all(isinstance(c, str) for c in raw):
        raise InterpreterError("a command without a text")
    commands = tuple(dict.fromkeys(c for text in raw if (c := _tidy(text))))
    if not 0 < len(commands) <= MAX_COMMANDS:
        raise InterpreterError(f"{len(commands)} commands")
    # One that is not allowed spoils them all: half a wish is not what was asked
    if not all(any(p.fullmatch(c) for p in allowed) for c in commands):
        raise InterpreterError("a command that is not allowed")
    return Interpretation(kind, commands)


def too_much(
    meaning: Interpretation, sentence: str, whole_home: Mapping[str, Any]
) -> bool:
    """Whether "all the lights in the hall" became all the lights."""
    everywhere = {command.lower() for command in whole_home["commands"]}
    return any(command.lower() in everywhere for command in meaning.commands) and (
        re.search(whole_home["place"], sentence, re.IGNORECASE) is not None
    )


def allowed_patterns(
    hass: HomeAssistant, commands: Iterable[str]
) -> list[re.Pattern[str]]:
    """What a command has to look like."""
    names = [name for group in known_areas(hass).values() for name in group]
    return [compile_command(command, names) for command in commands]


def allowed_commands(
    pack: Mapping[str, Any], own_language: bool, extra: Iterable[str]
) -> list[str]:
    """Built-in commands only help in the language they are written in."""
    return [*(pack["interpreter"]["commands"] if own_language else ()), *extra]


async def async_interpret(
    hass: HomeAssistant,
    entity_id: str,
    *,
    pack: Mapping[str, Any],
    own_language: bool,
    language: str,
    extra_commands: Iterable[str],
    hints: str,
    history: Iterable[tuple[str, str]],
    sentence: str,
    device_id: str | None,
    context: Context,
    home_questions: bool,
    address: str = "",
) -> Interpretation:
    """Ask the AI what was meant. Raises InterpreterError."""
    commands = allowed_commands(pack, own_language, extra_commands)
    areas = known_areas(hass)
    allowed = allowed_patterns(hass, commands)
    texts = pack["interpreter"]
    kinds = [kind for kind in KINDS if kind != HOME or home_questions]
    try:
        async with asyncio.timeout(TIMEOUT):
            result = await hass.services.async_call(
                "ai_task",
                "generate_data",
                {
                    "task_name": "Assist Butler interpreter",
                    "entity_id": entity_id,
                    "instructions": instructions(
                        pack,
                        language=language,
                        commands=commands,
                        areas=areas.values(),
                        speaker_area=speaker_area_name(hass, device_id),
                        hints=hints,
                        history=history,
                        sentence=sentence,
                        kinds=kinds,
                        address=address,
                    ),
                    "structure": {
                        "kind": {
                            "description": texts["kinds_title"],
                            "required": True,
                            "selector": {"select": {"options": kinds}},
                        },
                        "commands": {
                            "description": texts["commands_field"],
                            "selector": {"text": {"multiple": True}},
                        },
                        "question": {
                            "description": texts["question_field"],
                            "selector": {"text": {}},
                        },
                        **(
                            {
                                "when": {
                                    "description": texts["when_field"],
                                    "selector": {"select": {"options": TIMES}},
                                },
                                "measure": {
                                    "description": texts["measure_field"],
                                    "selector": {"select": {"options": MEASURES}},
                                },
                            }
                            if home_questions
                            else {}
                        ),
                    },
                },
                blocking=True,
                return_response=True,
                context=context,
            )
    except TimeoutError as err:
        raise InterpreterError("no answer in time") from err
    except HomeAssistantError as err:
        raise InterpreterError(str(err) or type(err).__name__) from err
    meaning = _read((result or {}).get("data"), allowed)
    if own_language and too_much(meaning, sentence, texts["whole_home"]):
        raise InterpreterError("the whole home instead of one area")
    return meaning
