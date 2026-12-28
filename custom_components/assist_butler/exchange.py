"""Responses as text: to share, to import, and to have them written by an AI."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import json
import re
from typing import Any

import yaml

from .const import DEFAULT_STYLE, PLACEHOLDERS, STYLES
from .responses import ResponseError, clean_responses, pick_language

MAX_SIZE = 100_000
MAX_TEXT = 200

_FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.DOTALL | re.MULTILINE)
_OCCASION = re.compile(r"^([a-z_]+):\s*(.*)$")
_ITEM = re.compile(r"^\s*-(?:\s+(.*))?$")


def to_text(responses: Mapping[str, list[str]]) -> str:
    """Write responses as YAML with every text in quotes."""
    lines: list[str] = []
    for occasion in PLACEHOLDERS:
        if texts := responses.get(occasion):
            lines.append(f"{occasion}:")
            lines += [f"  - {json.dumps(text, ensure_ascii=False)}" for text in texts]
    return "\n".join(lines)


def _scalar(raw: str) -> Any:
    """Read one value. Only quoted texts and lists are treated as YAML."""
    raw = raw.strip()
    if raw[:1] in ('"', "'", "["):
        try:
            return yaml.safe_load(raw)
        except yaml.YAMLError as err:
            raise ResponseError("invalid_format", raw[:80]) from err
    return raw


def _unfenced(text: str) -> str:
    """Only the code blocks, if there are any."""
    fenced = _FENCE.findall(text.replace("\r\n", "\n"))
    return "\n".join(fenced) if fenced else text


def style_to_text(
    name: str, base: str, sound: str, texts: Mapping[str, Any], about: str = ""
) -> str:
    """Write a whole style: who it is, and what it says."""
    head = {"name": name, "about": about, "base": base, "sound": sound}
    lines = [
        f"{key}: {json.dumps(value, ensure_ascii=False)}"
        for key, value in head.items()
        if value or key != "about"
    ]
    return "\n".join([*lines, to_text(texts)]).rstrip()


def style_from_text(text: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Read a whole style. Responses alone are fine, too. Raises ResponseError."""
    if len(text) > MAX_SIZE:
        raise ResponseError("too_long", text[:40])
    about: dict[str, str] = {}
    rest: list[str] = []
    for line in _unfenced(text).splitlines():
        match = _OCCASION.match(line)
        if match and match[1] in ("name", "about", "base", "sound"):
            about[match[1]] = str(_scalar(match[2])).strip()
        else:
            rest.append(line)
    if about.get("base", DEFAULT_STYLE) not in STYLES:
        raise ResponseError("invalid_format", f"base: {about['base']}"[:80])
    if about and all(not x.strip() or x.lstrip().startswith("#") for x in rest):
        return about, {}
    return about, from_text("\n".join(rest))


def from_text(text: str) -> dict[str, list[str]]:
    """Read responses written by a person or an AI. Raises ResponseError.

    Not a YAML parser on purpose: "- {name} is on" and "- Done: light" are what
    people write, and YAML would turn both into something else.
    """
    if len(text) > MAX_SIZE:
        raise ResponseError("too_long", text[:40])
    text = _unfenced(text)
    result: dict[str, list[Any]] = {}
    current: list[Any] | None = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or line.strip() == "---":
            continue
        if match := _OCCASION.match(line):
            current = result.setdefault(match[1], [])
            if match[2]:
                value = _scalar(match[2])
                current.extend(value if isinstance(value, list) else [value])
        elif current is not None and (match := _ITEM.match(line)):
            # A lone "- -" is an item too: the mark for staying silent
            current.append(_scalar(match[1] or ""))
        else:
            raise ResponseError("invalid_format", line.strip()[:80])
    if not result:
        raise ResponseError("nothing_found", "")
    return clean_responses(result)


def merge(
    own: Mapping[str, list[str]], new: Mapping[str, list[str]]
) -> dict[str, list[str]]:
    """Add new texts to the existing ones, without duplicates."""
    return {
        occasion: list(dict.fromkeys([*own.get(occasion, []), *new.get(occasion, [])]))
        for occasion in PLACEHOLDERS
        if occasion in own or occasion in new
    }


def usable(raw: Any) -> tuple[dict[str, list[str]], int]:
    """Keep what can be used of an AI's answer, count what cannot."""
    result: dict[str, list[str]] = {}
    dropped = 0
    if not isinstance(raw, Mapping):
        return result, dropped
    for occasion, texts in raw.items():
        if occasion not in PLACEHOLDERS:
            continue
        for text in texts if isinstance(texts, list) else [texts]:
            try:
                if not isinstance(text, str) or len(text) > MAX_TEXT:
                    raise ResponseError("invalid_format", str(text)[:80])
                cleaned = clean_responses({occasion: [text]})
            except ResponseError:
                dropped += 1
                continue
            result = merge(result, cleaned)
    return result, dropped


def _describe(pack: Mapping[str, Any], occasion: str) -> str:
    """Say what an occasion is about, and what can be used in it."""
    text = pack["occasions"][occasion]
    if placeholders := PLACEHOLDERS[occasion]:
        names = ", ".join(f"{{{name}}}" for name in placeholders)
        text += f" ({pack['prompt']['placeholders']}: {names})"
    return text


def _instructions(
    packs: Mapping[str, Any], language: str, wish: str, lines: Iterable[str]
) -> str:
    prompt = packs[pick_language(packs, language)]["prompt"]
    return "\n".join(
        [
            prompt["task"],
            f"{prompt['language']}: {language}",
            f"{prompt['wish']}: {wish}",
            "",
            *(f"- {rule}" for rule in prompt["rules"]),
            "",
            *lines,
        ]
    )


def request_for_any_ai(packs: Mapping[str, Any], language: str) -> str:
    """Text to paste into any chat, with everything it needs to know."""
    pack = packs[pick_language(packs, language)]
    lines = [pack["prompt"]["format"], "", "```yaml"]
    for occasion in PLACEHOLDERS:
        example = pack["styles"][DEFAULT_STYLE][occasion][0]
        lines += [
            f"# {_describe(pack, occasion)}",
            f"{occasion}:",
            f"  - {json.dumps(example, ensure_ascii=False)}",
        ]
    return _instructions(packs, language, pack["prompt"]["your_wish"], [*lines, "```"])


def ai_task_data(packs: Mapping[str, Any], language: str, wish: str) -> dict[str, Any]:
    """Data for ai_task.generate_data. Contains nothing about the home."""
    pack = packs[pick_language(packs, language)]
    return {
        "task_name": "Assist Butler responses",
        "instructions": _instructions(
            packs,
            language,
            wish,
            [f"{occasion}: {_describe(pack, occasion)}" for occasion in PLACEHOLDERS],
        ),
        "structure": {
            occasion: {
                "description": _describe(pack, occasion),
                "required": True,
                "selector": {"text": {"multiple": True}},
            }
            for occasion in PLACEHOLDERS
        },
    }
