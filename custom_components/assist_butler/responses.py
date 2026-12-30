"""Pick what to say."""

from __future__ import annotations

from collections.abc import Mapping
import json
from pathlib import Path
import random
import re
from string import Formatter
from typing import Any

import yaml

from .const import (
    CONF_ASK_MORE,
    CONF_REMARKS,
    CONF_RESPONSES,
    CONF_STYLE,
    DEFAULT_ASK_MORE,
    DEFAULT_REMARKS,
    DEFAULT_STYLE,
    FALLBACK_LANGUAGE,
    NO_QUESTION,
    PLACEHOLDERS,
    REMARKS,
    SILENT_MARK,
)
from .fresh import FILLERS, Fresh
from .styles import CHARACTERS, TEXTS, base_of, character
from .used import Used
from .writer import with_style

_SENTENCES = re.compile(r"[.!?]\s+\w")
LANGUAGE_DIR = Path(__file__).parent / "languages"
CHARACTER_DIR = Path(__file__).parent / "characters"


class ResponseError(ValueError):
    """A response that cannot be used. `key` is a translation key."""

    def __init__(self, key: str, text: str) -> None:
        """Remember what is wrong with which text."""
        super().__init__(f"{key}: {text}")
        self.key = key
        self.text = text


def load_languages() -> dict[str, dict[str, Any]]:
    """Read all language packs (blocking)."""
    packs = {}
    for path in sorted(LANGUAGE_DIR.glob("*.json")):
        packs[path.stem] = pack = json.loads(path.read_text(encoding="utf-8"))
        pack[CHARACTERS] = {}
        # The same files as people get from an export
        for file in sorted((CHARACTER_DIR / path.stem).glob("*.yaml")):
            raw = yaml.safe_load(file.read_text(encoding="utf-8"))
            about = {key: raw.pop(key) for key in ("name", "about", "base", "sound")}
            pack[CHARACTERS][about["name"]] = {**about, TEXTS: raw}
    return packs


def pick_language(packs: Mapping[str, Any], language: str | None) -> str:
    """Best language pack for a language code such as de-CH."""
    base = (language or "").replace("_", "-").split("-")[0].lower()
    return base if base in packs else FALLBACK_LANGUAGE


def used_placeholders(text: str) -> set[str]:
    """Return the placeholders of a text, or raise ResponseError."""
    try:
        parts = list(Formatter().parse(text))
    except ValueError as err:
        raise ResponseError("invalid_braces", text) from err
    found = set()
    for _, name, spec, conversion in parts:
        if name is None:
            continue
        # Only plain {name}: no attribute access, no indexes, no format specs
        if not name.isidentifier() or spec or conversion:
            raise ResponseError("invalid_braces", text)
        found.add(name)
    return found


def clean_responses(raw: Any) -> dict[str, list[str]]:
    """Validate own responses, dropping empty ones. Raises ResponseError."""
    if not raw:
        return {}
    if not isinstance(raw, Mapping):
        raise ResponseError("invalid_format", str(raw)[:80])
    result: dict[str, list[str]] = {}
    for occasion, texts in raw.items():
        if occasion not in PLACEHOLDERS:
            raise ResponseError("unknown_occasion", str(occasion))
        if isinstance(texts, str):
            texts = [texts]
        if texts is None:
            continue
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise ResponseError("invalid_format", str(occasion))
        cleaned = list(dict.fromkeys(t.strip() for t in texts if t.strip()))
        for text in cleaned:
            if used_placeholders(text) - set(PLACEHOLDERS[occasion]):
                raise ResponseError("unknown_placeholder", text)
        if cleaned:
            result[occasion] = cleaned
    return result


def _chance(percent: float) -> bool:
    return random.random() * 100 < percent


class Responder:
    """Chooses responses: the best source that has something to say."""

    def __init__(
        self,
        packs: Mapping[str, Any],
        options: Mapping[str, Any],
        used: Used | None = None,
        fresh: Fresh | None = None,
    ) -> None:
        """Set up the responder."""
        self._packs = packs
        self._fresh = fresh
        self._used = used or Used()
        self.use(options)

    def use(self, options: Mapping[str, Any]) -> None:
        """Talk as these options say."""
        self._options = options
        self._base = base_of(options, self._packs.values())
        self._remarks = options.get(CONF_REMARKS, DEFAULT_REMARKS)
        self._ask_more = options.get(CONF_ASK_MORE, DEFAULT_ASK_MORE)

    def _source(self, occasion: str, language: str | None) -> Mapping[str, list[str]]:
        """Where the texts for an occasion come from."""
        pack = self._packs[pick_language(self._packs, language)]
        # Those that come with the butler only speak their own language
        options = with_style(self._options)
        base = self._base
        if options is not self._options:
            base = base_of(options, self._packs.values())
        style = character(options.get(CONF_STYLE, ""), options, [pack])
        # A character knows best how it sounds. Then own responses for all styles
        sources = (
            (style or {}).get(TEXTS, {}),
            self._options.get(CONF_RESPONSES, {}),
            pack["styles"].get(base, {}),
        )
        return next((source for source in sources if source.get(occasion)), {})

    def follow(
        self, occasion: str, language: str | None, said: str = ""
    ) -> tuple[str, bool]:
        """What to say after a confirmation, and whether that is a question.

        Remarks come from where the confirmation is from: a pirate does not talk
        like a butler halfway through. Styles without remarks go without.
        """
        if (kind := REMARKS.get(occasion)) is None:
            return "", False
        parts = []
        source = self._source(occasion, language)
        remarks = [*source.get(kind, []), *source.get("remark", [])]
        if remarks:
            remarks += self._new_ones(kind)
        # Several sentences: that text has its own remark already
        if remarks and not _SENTENCES.search(said) and _chance(self._remarks):
            parts.append(self._used.pick(kind, list(dict.fromkeys(remarks))))
            if self._fresh:
                self._fresh.note(kind)
        asks = False
        if (
            occasion not in NO_QUESTION
            and _chance(self._ask_more)
            and (question := self.choose("ask_more", language))
        ):
            parts.append(question)
            asks = True
        return " ".join(part for part in parts if part != SILENT_MARK), asks

    def _new_ones(self, kind: str) -> list[str]:
        """What was written for this style at night."""
        if self._fresh is None:
            return []
        style = with_style(self._options).get(CONF_STYLE, DEFAULT_STYLE)
        return [
            *self._fresh.texts(style, kind),
            *(self._fresh.texts(style, "remark") if kind != "remark" else []),
        ]

    def choose(
        self,
        occasion: str,
        language: str | None,
        values: Mapping[str, str] | None = None,
    ) -> str | None:
        """Return a text, "" to stay silent, or None if there is none to use."""
        values = values or {}
        # Own texts that do not fit are no reason to talk like somebody else
        usable = [
            text
            for text in self._source(occasion, language).get(occasion, [])
            if used_placeholders(text) <= values.keys()
        ]
        if not usable:
            return None
        if self._fresh and occasion in FILLERS and usable != [SILENT_MARK]:
            style = with_style(self._options).get(CONF_STYLE, DEFAULT_STYLE)
            usable = list(dict.fromkeys([*usable, *self._fresh.texts(style, occasion)]))
            self._fresh.note(occasion)
        text = self._used.pick(occasion, usable)
        return "" if text == SILENT_MARK else text.format(**values)
