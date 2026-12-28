"""What the volume of a player is, even if it is slow to say so.

Some players do as they are told, but go on reporting the old volume for a long
time. Whoever counts on that would turn them down to the same volume each time.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

from homeassistant.components.media_player import ATTR_MEDIA_VOLUME_LEVEL
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import async_track_state_change_event

SAME = 0.006
# A first report that soon is about our change, even if the player rounds it
_OURS_WITHIN = 5
_ROUNDED = 0.05


@dataclass(slots=True)
class _Set:
    """A volume we asked for."""

    volume: float
    # What the player reported then, and later about our change
    before: float | None
    at: float
    stop: Callable[[], None]
    reported: float | None = None


class Volumes:
    """Remembers what players were asked for until they report something new."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Nothing was asked for yet."""
        self._hass = hass
        self._set: dict[str, _Set] = {}

    def _reported(self, player: str) -> float | None:
        state = self._hass.states.get(player)
        return state.attributes.get(ATTR_MEDIA_VOLUME_LEVEL) if state else None

    def level(self, player: str) -> float | None:
        """The volume from 0 to 1. None if the player does not have one."""
        if (reported := self._reported(player)) is None:
            return None
        known = self._set.get(player)
        return reported if known is None else known.volume

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        player = event.data["entity_id"]
        if (known := self._set.get(player)) is None:
            return
        if (reported := self._reported(player)) is None:
            return
        if known.reported is None:
            if known.before is not None and abs(reported - known.before) < SAME:
                return
            off = abs(reported - known.volume)
            soon = monotonic() - known.at < _OURS_WITHIN
            if off < SAME or (soon and off < _ROUNDED):
                known.reported = reported
                return
        elif abs(reported - known.reported) < SAME:
            return
        # Somebody else changed it
        self._forget(player)

    def _forget(self, player: str) -> None:
        if known := self._set.pop(player, None):
            known.stop()

    async def async_set(
        self, player: str, volume: float, context: Context | None = None
    ) -> None:
        """Change the volume. Raises HomeAssistantError."""
        self._forget(player)
        self._set[player] = _Set(
            volume,
            self._reported(player),
            monotonic(),
            async_track_state_change_event(self._hass, [player], self._changed),
        )
        try:
            await self._hass.services.async_call(
                "media_player",
                "volume_set",
                {"entity_id": [player], ATTR_MEDIA_VOLUME_LEVEL: volume},
                blocking=True,
                context=context,
            )
        except BaseException:
            self._forget(player)
            raise

    @callback
    def async_stop(self) -> None:
        """Forget everything."""
        for player in list(self._set):
            self._forget(player)
