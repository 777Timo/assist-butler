"""Remember what sentences turned out to mean, so nobody has to be asked again.

Everything stays in Home Assistant's own storage.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from time import monotonic
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN

# As often as an AI has to come to the same result, in a row
ENOUGH = 2
# Sentences to remember. The ones not heard for longest go first.
MAX_SENTENCES = 500
MAX_WORDS = 100
MAX_TIPS = 100
# How long "wrong!" is about the sentence before
OBJECT_WITHIN = 60
_SAVE_DELAY = 10


@dataclass(slots=True)
class Learned:
    """A sentence, said in an area, and what it means."""

    sentence: str
    area: str
    language: str
    commands: list[str] = field(default_factory=list)
    count: int = 0
    # What it does not mean, as somebody objected
    wrong: list[list[str]] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str, str]:
        """What makes it unique."""
        return (self.sentence, self.area, self.language)

    @property
    def known(self) -> bool:
        """Whether it is certain enough to be used."""
        return self.count >= ENOUGH and bool(self.commands)

    @property
    def label(self) -> str:
        """How it is shown in the settings."""
        place = f" ({self.area})" if self.area else ""
        return f"{self.sentence}{place} → {' | '.join(self.commands)}"


def store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Where it is kept."""
    return Store(hass, 1, f"{DOMAIN}.learned", private=True)


class Memory:
    """All learned sentences, the one heard last at the end."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start with nothing."""
        self._store = store(hass)
        self._items: dict[tuple[str, str, str], Learned] = {}
        # What goes by another name here: "Ofen" is the "Kamin"
        self._words: dict[tuple[str, str, str], Learned] = {}
        # Where to look for the answer to a question
        self._tips: dict[tuple[str, str, str], Learned] = {}
        # By device: when, and which sentence was carried out
        self._last: dict[str | None, tuple[float, tuple[str, str, str]]] = {}

    async def async_load(self) -> None:
        """Read what was learned before."""
        data = await self._store.async_load() or {}
        for raw in data.get("sentences", []):
            item = Learned(**raw)
            self._items[item.key] = item
        for raw in data.get("words", []):
            item = Learned(**raw)
            self._words[item.key] = item
        for raw in data.get("tips", []):
            item = Learned(**raw)
            self._tips[item.key] = item

    async def async_save(self) -> None:
        """Write now."""
        await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        data = {"sentences": [asdict(item) for item in self._items.values()]}
        if self._words:
            data["words"] = [asdict(item) for item in self._words.values()]
        if self._tips:
            data["tips"] = [asdict(item) for item in self._tips.values()]
        return data

    @callback
    def _changed(self) -> None:
        self._store.async_delay_save(self._data, _SAVE_DELAY)

    @callback
    def call(self, word: str, name: str, language: str) -> None:
        """Remember what somebody calls something. They said so themselves."""
        item = Learned(word.lower(), "", language, [name], ENOUGH)
        self._words.pop(item.key, None)
        self._words[item.key] = item
        while len(self._words) > MAX_WORDS:
            del self._words[next(iter(self._words))]
        self._changed()

    def names(self, language: str) -> dict[str, str]:
        """What is meant by a word."""
        return {
            item.sentence: item.commands[0]
            for item in self._words.values()
            if item.language == language
        }

    @callback
    def advise(self, question: str, tip: str, language: str) -> None:
        """Remember a tip that led to the right answer."""
        item = Learned(question, "", language, [tip], ENOUGH)
        self._tips.pop(item.key, None)
        self._tips[item.key] = item
        while len(self._tips) > MAX_TIPS:
            del self._tips[next(iter(self._tips))]
        self._changed()

    def tips(self, language: str) -> list[tuple[str, str]]:
        """Questions, and where to look for the answer. The latest at the end."""
        return [
            (item.sentence, item.commands[0])
            for item in self._tips.values()
            if item.language == language
        ]

    @property
    def advice(self) -> list[Learned]:
        """The same for the settings."""
        return sorted(self._tips.values(), key=lambda item: item.key)

    @property
    def words(self) -> list[Learned]:
        """The same for the settings."""
        return sorted(self._words.values(), key=lambda item: item.key)

    @property
    def known(self) -> list[Learned]:
        """What is used, for the settings."""
        return sorted(
            (item for item in self._items.values() if item.known),
            key=lambda item: item.key,
        )

    @property
    def pending(self) -> list[Learned]:
        """What was understood once and has to be confirmed, the latest first."""
        return [
            item
            for item in reversed(self._items.values())
            if item.commands and 0 < item.count < ENOUGH
        ]

    @callback
    def confirm(self, shown: Iterable[Learned]) -> None:
        """Rely on sentences right away, if they still mean what was shown."""
        for old in shown:
            item = self._items.get(old.key)
            if item and item.count and item.commands == old.commands:
                item.count = ENOUGH
        self._changed()

    @callback
    def recall(self, key: tuple[str, str, str]) -> tuple[str, ...] | None:
        """Return the commands for a sentence, if they are certain."""
        item = self._items.get(key)
        return tuple(item.commands) if item and item.known else None

    @property
    def usable(self) -> list[Learned]:
        """What new sentences can be compared with: one command nobody objected to."""
        return [
            item
            for item in self._items.values()
            if item.count and len(item.commands) == 1
        ]

    @callback
    def meant(self, key: tuple[str, str, str]) -> bool:
        """Whether a sentence was a command before, however certain."""
        item = self._items.get(key)
        return item is not None and bool(item.count and item.commands)

    @callback
    def objected(self, key: tuple[str, str, str], commands: Iterable[str]) -> bool:
        """Whether somebody said that a sentence does not mean this."""
        item = self._items.get(key)
        return item is not None and list(commands) in item.wrong

    @callback
    def learn(
        self, key: tuple[str, str, str], commands: Iterable[str], device: str | None
    ) -> None:
        """Note what a sentence meant after it was carried out."""
        commands = list(commands)
        item = self._items.pop(key, None) or Learned(*key)
        self._items[key] = item
        if commands in item.wrong:
            # Carried out, but never to be relied on
            item.count = 0
        elif commands == item.commands:
            item.count = min(item.count + 1, ENOUGH)
        else:
            item.commands, item.count = commands, 1
        while len(self._items) > MAX_SENTENCES:
            del self._items[next(iter(self._items))]
        self._last[device] = (monotonic(), key)
        self._changed()

    @callback
    def forget(self, keys: Iterable[tuple[str, str, str]]) -> None:
        """Start from scratch with some sentences."""
        for key in keys:
            self._items.pop(key, None)
            self._words.pop(key, None)
            self._tips.pop(key, None)
        self._changed()

    @callback
    def can_object(self, device: str | None) -> bool:
        """Whether a sentence was just carried out for this device."""
        last = self._last.get(device)
        return last is not None and monotonic() - last[0] < OBJECT_WITHIN

    @callback
    def object(self, device: str | None) -> None:
        """The last sentence did not mean that."""
        item = self._items.get(self._last.pop(device)[1])
        if item is None:
            return
        if item.commands and item.commands not in item.wrong:
            item.wrong.append(item.commands)
        item.commands, item.count = [], 0
        self._changed()
