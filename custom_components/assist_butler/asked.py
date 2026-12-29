"""The last questions of a place, so that "And yesterday?" can be about them.

Only in memory, only for a few minutes, and never mixed with other rooms.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

from homeassistant.core import callback

# How long somebody may refer to a question, and to how many
WITHIN = 600
_MOST = 5
# An objection comes right away
OBJECT_WITHIN = 120


@dataclass(slots=True, frozen=True)
class Asked:
    """A question and its answer."""

    when: float
    question: str
    answer: str

    @property
    def fresh(self) -> bool:
        """Whether an objection can be about it."""
        return monotonic() - self.when < OBJECT_WITHIN


class LastQuestions:
    """Remembers for each voice device what was asked."""

    def __init__(self) -> None:
        """Start with nothing."""
        self._items: dict[str, list[Asked]] = {}

    @callback
    def note(
        self, place: str, question: str, answer: str, seconds_ago: float = 0
    ) -> None:
        """Remember an answered question. The same one only once."""
        kept = [item for item in self.latest(place) if item.question != question]
        self._items[place] = [
            Asked(monotonic() - seconds_ago, question, answer),
            *kept,
        ][:_MOST]

    @callback
    def latest(self, place: str) -> list[Asked]:
        """What can be referred to, the latest first."""
        now = monotonic()
        self._items = {
            key: items
            for key, items in self._items.items()
            if items and now - items[0].when < WITHIN
        }
        return [item for item in self._items.get(place, ()) if now - item.when < WITHIN]
