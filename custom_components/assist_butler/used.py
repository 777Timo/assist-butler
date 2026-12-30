"""Counts how often each response was said, so that all of them get their turn."""

from __future__ import annotations

from collections.abc import Sequence
import random
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN

# The ones not used for longest go first
MAX_TEXTS = 3000
_SAVE_DELAY = 60


def store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Where it is kept."""
    return Store(hass, 1, f"{DOMAIN}.used", private=True)


class Used:
    """Picks the response that was said least often."""

    def __init__(self, hass: HomeAssistant | None = None) -> None:
        """Without Home Assistant nothing is kept."""
        self._store = store(hass) if hass else None
        self._counts: dict[str, int] = {}
        self._last: dict[str, str] = {}

    async def async_load(self) -> None:
        """Read what was said before."""
        assert self._store
        self._counts = (await self._store.async_load() or {}).get("counts", {})

    async def async_save(self) -> None:
        """Write now."""
        assert self._store
        await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        return {"counts": self._counts}

    def count(self, occasion: str, text: str) -> int:
        """How often it was said, compared to the others."""
        return self._counts.get(f"{occasion}|{text}", 0)

    @callback
    def pick(self, occasion: str, texts: Sequence[str]) -> str:
        """Choose at random among the least used, never the same twice in a row."""
        if len(texts) == 1:
            return texts[0]
        keys = {text: f"{occasion}|{text}" for text in texts}
        known = [self._counts[key] for key in keys.values() if key in self._counts]
        # A new text begins like the others, or it would be the only one for days
        start = min(known, default=0)
        for key in keys.values():
            self._counts.setdefault(key, start)
        counts = {text: self._counts[key] for text, key in keys.items()}
        counts.pop(self._last.get(occasion, ""), None)
        lowest = min(counts.values())
        text = random.choice([t for t, count in counts.items() if count == lowest])
        self._last[occasion] = text
        self._counts.pop(keys[text], None)
        self._counts[keys[text]] = lowest + 1
        while len(self._counts) > MAX_TEXTS:
            del self._counts[next(iter(self._counts))]
        if self._store:
            self._store.async_delay_save(self._data, _SAVE_DELAY)
        return text
