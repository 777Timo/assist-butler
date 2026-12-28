"""Turn the television down while somebody talks to a voice satellite.

A satellite and a media player belong together if they are in the same area, or
if somebody picked the player for this satellite.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.media_player import ATTR_MEDIA_VOLUME_MUTED
from homeassistant.const import (
    EVENT_HOMEASSISTANT_STOP,
    STATE_IDLE,
    STATE_OFF,
    STATE_PAUSED,
    STATE_STANDBY,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    TrackStates,
    async_call_later,
    async_track_state_change_filtered,
)

from .const import (
    CONF_QUIET_LEVELS,
    CONF_QUIET_PLAYERS,
    CONF_QUIETER,
    DEFAULT_QUIET_LEVEL,
)
from .readable import area_of
from .voices import quiet_for
from .volume import SAME, Volumes

if TYPE_CHECKING:
    from . import ButlerConfigEntry

_LOGGER = logging.getLogger(__name__)

SATELLITE = "assist_satellite"
_ACTIVE = {"listening", "processing", "responding"}
_NOT_PLAYING = {STATE_OFF, STATE_STANDBY, STATE_UNAVAILABLE, STATE_UNKNOWN}
# Nothing to be heard, so there is nothing to turn down
_SILENT = _NOT_PLAYING | {STATE_IDLE, STATE_PAUSED}

# A satellite is idle for a moment between its question and listening
RESTORE_AFTER = 2
# In case a satellite never says that it is done
AT_MOST = 120


@dataclass(slots=True)
class _Lowered:
    """A player that is quiet because of us."""

    before: float
    level: float
    # What it was, even if it is meant to be different afterwards
    original: float


@dataclass(slots=True)
class _Watched:
    """A player, and the satellites it has to be quiet for."""

    active: set[str] = field(default_factory=set)
    timer: CALLBACK_TYPE | None = None


def level_of(entry: ButlerConfigEntry, player: str) -> int:
    """How loud a player may be meanwhile, in percent."""
    return int(
        entry.options.get(CONF_QUIET_LEVELS, {}).get(player, DEFAULT_QUIET_LEVEL)
    )


class Quieter:
    """Watches the satellites and turns players down and up again."""

    def __init__(
        self, hass: HomeAssistant, entry: ButlerConfigEntry, volumes: Volumes
    ) -> None:
        """Nothing is lowered yet."""
        self._hass = hass
        self._entry = entry
        self._volumes = volumes
        self._watched: dict[str, _Watched] = {}
        self._lowered: dict[str, _Lowered] = {}
        self._remove: list[Callable[[], None]] = []

    @callback
    def async_start(self) -> None:
        """Start watching."""
        self._remove = [
            async_track_state_change_filtered(
                self._hass, TrackStates(False, set(), {SATELLITE}), self._changed
            ).async_remove,
            self._hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._async_stopping),
        ]

    async def async_stop(self) -> None:
        """Stop watching and leave nothing quiet."""
        while self._remove:
            self._remove.pop()()
        for watched in self._watched.values():
            if watched.timer:
                watched.timer()
        self._watched.clear()
        for player in list(self._lowered):
            await self._async_restore(player)

    async def _async_stopping(self, _: Event) -> None:
        for player in list(self._lowered):
            await self._async_restore(player)

    def before(self, player: str) -> float | None:
        """How loud a player will be again. None if it is not turned down."""
        lowered = self._lowered.get(player)
        return lowered.before if lowered else None

    def change_before(self, player: str, volume: float) -> None:
        """Have a player that is turned down come back at another volume."""
        self._lowered[player].before = volume

    def _area_of(self, entity_id: str) -> str | None:
        return area_of(self._hass, er.async_get(self._hass).async_get(entity_id))

    def _players(self, satellite: str) -> list[str]:
        """What has to be quiet for a satellite."""
        options = self._entry.options
        if (picked := quiet_for(options, satellite)) is not None:
            return picked
        if (area_id := self._area_of(satellite)) is None:
            return []
        return [
            player
            for player in options.get(CONF_QUIET_PLAYERS, [])
            if self._area_of(player) == area_id
        ]

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        """A satellite started or stopped doing something."""
        satellite = event.data["entity_id"]
        state = event.data["new_state"]
        if state is not None and state.state in _ACTIVE:
            for player in self._players(satellite):
                self._watched.setdefault(player, _Watched()).active.add(satellite)
                self._wait(player, AT_MOST)
                if self._entry.options.get(CONF_QUIETER, True):
                    self._lower(player)
            return
        for player, watched in self._watched.items():
            if satellite in watched.active:
                watched.active.discard(satellite)
                if not watched.active:
                    self._wait(player, RESTORE_AFTER)

    @callback
    def _wait(self, player: str, seconds: float) -> None:
        """Turn a player up again after a while."""
        watched = self._watched[player]
        if watched.timer:
            watched.timer()

        @callback
        def _restore(_: Any) -> None:
            watched.timer = None
            self._hass.async_create_task(self._async_restore(player))

        watched.timer = async_call_later(self._hass, seconds, _restore)

    @callback
    def _lower(self, player: str) -> None:
        """Turn a player down, unless it is quiet already."""
        state = self._hass.states.get(player)
        if player in self._lowered or state is None or state.state in _SILENT:
            return
        volume = self._volumes.level(player)
        level = level_of(self._entry, player) / 100
        if (
            volume is None
            or state.attributes.get(ATTR_MEDIA_VOLUME_MUTED)
            or volume <= level + SAME
        ):
            return
        self._lowered[player] = _Lowered(volume, level, volume)
        self._hass.async_create_task(self._async_set(player, level))

    async def _async_restore(self, player: str) -> None:
        """Turn a player up again, unless somebody changed the volume."""
        if (lowered := self._lowered.pop(player, None)) is None:
            return
        state = self._hass.states.get(player)
        if state is None or state.state in _NOT_PLAYING:
            return
        volume = self._volumes.level(player)
        # Some players take a while to report a new volume, so the old one is fine
        if volume is None or any(
            abs(volume - ours) < SAME for ours in (lowered.level, lowered.original)
        ):
            await self._async_set(player, lowered.before)

    async def _async_set(self, player: str, volume: float) -> None:
        try:
            await self._volumes.async_set(player, volume)
        except HomeAssistantError as err:
            _LOGGER.warning("Could not set the volume of %s: %s", player, err)
