"""Sentences nobody understood, so somebody can say what they were about.

Only for a few days, and only in Home Assistant's own storage.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher
import re
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .chatter import normalize
from .const import DOMAIN
from .examine import sample

KEEP_DAYS = 7
MAX_SENTENCES = 30
# Whoever talks to the butler is brief. The rest is television
MAX_WORDS = 12
# How similar an own sentence has to be to be suggested
SIMILAR = 0.6
_SAVE_DELAY = 10
_SYNTAX = re.compile(r"[()\[\]{}|]+")


@dataclass(slots=True)
class Missed:
    """A sentence, where it was said, and when for the last time."""

    text: str
    area: str
    when: str
    count: int = 1

    @property
    def key(self) -> str:
        """What makes it unique."""
        return normalize(self.text)

    @property
    def time(self) -> datetime:
        """When it was heard, in local time."""
        return dt_util.as_local(datetime.fromisoformat(self.when))


def store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Where it is kept."""
    return Store(hass, 1, f"{DOMAIN}.missed", private=True)


class MissedSentences:
    """The latest ones, the last at the end."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start with nothing."""
        self._store = store(hass)
        self._items: dict[str, Missed] = {}

    async def async_load(self) -> None:
        """Read what was missed before."""
        data = await self._store.async_load() or {}
        for raw in data.get("sentences", []):
            item = Missed(**raw)
            self._items[item.key] = item
        self.expire()

    async def async_save(self) -> None:
        """Write now."""
        await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        return {"sentences": [asdict(item) for item in self._items.values()]}

    @callback
    def expire(self, _now: datetime | None = None) -> None:
        """Forget what is too old."""
        limit = dt_util.utcnow() - timedelta(days=KEEP_DAYS)
        self.forget([key for key, item in self._items.items() if item.time < limit])

    @property
    def latest(self) -> list[Missed]:
        """For the settings, the last one first."""
        self.expire()
        return list(reversed(self._items.values()))

    @callback
    def note(self, text: str, area: str) -> None:
        """Remember a sentence nobody understood."""
        text = " ".join(_SYNTAX.sub(" ", text).split()).rstrip(".!?… ")
        if not normalize(text) or len(text.split()) > MAX_WORDS:
            return
        item = Missed(text, area, dt_util.utcnow().isoformat())
        if before := self._items.pop(item.key, None):
            item.count += before.count
        self._items[item.key] = item
        while len(self._items) > MAX_SENTENCES:
            del self._items[next(iter(self._items))]
        self._store.async_delay_save(self._data, _SAVE_DELAY)

    @callback
    def forget(self, keys: Iterable[str]) -> None:
        """Take sentences off the list."""
        if [key for key in keys if self._items.pop(key, None)]:
            self._store.async_delay_save(self._data, _SAVE_DELAY)

    @callback
    def clear(self) -> None:
        """Forget all of them."""
        self.forget(list(self._items))


def similarity(text: str, sentences: Iterable[str]) -> float:
    """How close a sentence comes to one of the own ones, from 0 to 1."""
    heard = normalize(text)
    return max(
        (SequenceMatcher(None, heard, sample(s)).ratio() for s in sentences),
        default=0,
    )
