"""Pick what to say."""

from __future__ import annotations

from collections.abc import Mapping
import json
from pathlib import Path
import random
from string import Formatter
from typing import Any

from .const import (
    DEFAULT_STYLE,
    FALLBACK_LANGUAGE,
    PLACEHOLDERS,
    SILENT_MARK,
)

LANGUAGE_DIR = Path(__file__).parent / "languages"


class ResponseError(ValueError):
    """A response that cannot be used. `key` is a translation key."""

    def __init__(self, key: str, text: str) -> None:
        """Remember what is wrong with which text."""
        super().__init__(f"{key}: {text}")
        self.key = key
        self.text = text


def load_languages() -> dict[str, dict[str, Any]]:
    """Read all language packs (blocking)."""
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(LANGUAGE_DIR.glob("*.json"))
    }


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


class Responder:
    """Chooses responses: own texts first, then the texts of the style."""

    def __init__(
        self,
        packs: Mapping[str, Any],
        style: str = DEFAULT_STYLE,
        own: Mapping[str, list[str]] | None = None,
    ) -> None:
        """Set up the responder."""
        self._packs = packs
        self._style = style
        self._own = own or {}
        self._last: dict[str, str] = {}

    def texts(self, occasion: str, language: str | None) -> list[str]:
        """All texts that can be used for an occasion."""
        if own := self._own.get(occasion):
            return own
        styles = self._packs[pick_language(self._packs, language)]["styles"]
        return styles.get(self._style, {}).get(occasion) or []

    def choose(
        self,
        occasion: str,
        language: str | None,
        values: Mapping[str, str] | None = None,
    ) -> str | None:
        """Return a text, "" to stay silent, or None if there is none to use."""
        values = values or {}
        usable = [
            text
            for text in self.texts(occasion, language)
            if used_placeholders(text) <= values.keys()
        ]
        if not usable:
            return None
        if len(usable) > 1 and self._last.get(occasion) in usable:
            usable.remove(self._last[occasion])
        text = random.choice(usable)
        self._last[occasion] = text
        return "" if text == SILENT_MARK else text.format(**values)
