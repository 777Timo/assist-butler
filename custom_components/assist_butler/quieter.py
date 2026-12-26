"""Turn the television down while somebody talks to a voice satellite.

A satellite and a media player belong together if they are in the same area.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.media_player import (
    ATTR_MEDIA_VOLUME_LEVEL,
    ATTR_MEDIA_VOLUME_MUTED,
)
from homeassistant.const import (
    EVENT_HOMEASSISTANT_STOP,
    STATE_OFF,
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

if TYPE_CHECKING:
    from . import ButlerConfigEntry

_LOGGER = logging.getLogger(__name__)

SATELLITE = "assist_satellite"
_ACTIVE = {"listening", "processing", "responding"}
_NOT_PLAYING = {STATE_OFF, STATE_STANDBY, STATE_UNAVAILABLE, STATE_UNKNOWN}

# A satellite is idle for a moment between its question and listening
RESTORE_AFTER = 2
# In case a satellite never says that it is done
AT_MOST = 120
_SAME = 0.006


@dataclass(slots=True)
class _Lowered:
    """A player that is quiet because of us."""

    before: float
    level: float


@dataclass(slots=True)
class _Area:
    """What is going on in an area."""

    active: set[str] = field(default_factory=set)
    timer: CALLBACK_TYPE | None = None


def level_of(entry: ButlerConfigEntry, player: str) -> int:
    """How loud a player may be meanwhile, in percent."""
    return int(
        entry.options.get(CONF_QUIET_LEVELS, {}).get(player, DEFAULT_QUIET_LEVEL)
    )


class Quieter:
    """Watches the satellites and turns players down and up again."""

    def __init__(self, hass: HomeAssistant, entry: ButlerConfigEntry) -> None:
        """Nothing is lowered yet."""
        self._hass = hass
        self._entry = entry
        self._areas: dict[str, _Area] = {}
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
        for area in self._areas.values():
            if area.timer:
                area.timer()
        self._areas.clear()
        for player in list(self._lowered):
            await self._async_restore(player)

    async def _async_stopping(self, _: Event) -> None:
        for player in list(self._lowered):
            await self._async_restore(player)

    def _area_of(self, entity_id: str) -> str | None:
        return area_of(self._hass, er.async_get(self._hass).async_get(entity_id))

    def _players(self, area_id: str) -> list[str]:
        return [
            player
            for player in self._entry.options.get(CONF_QUIET_PLAYERS, [])
            if self._area_of(player) == area_id
        ]

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        """A satellite started or stopped doing something."""
        satellite = event.data["entity_id"]
        if (area_id := self._area_of(satellite)) is None:
            return
        area = self._areas.setdefault(area_id, _Area())
        was_active = bool(area.active)
        state = event.data["new_state"]
        if state is not None and state.state in _ACTIVE:
            area.active.add(satellite)
        else:
            area.active.discard(satellite)
            if area.active or not was_active:
                return
        if area.timer:
            area.timer()

        @callback
        def _restore(_: Any) -> None:
            area.timer = None
            for player in self._players_lowered(area_id):
                self._hass.async_create_task(self._async_restore(player))

        area.timer = async_call_later(
            self._hass, AT_MOST if area.active else RESTORE_AFTER, _restore
        )
        if area.active and self._entry.options.get(CONF_QUIETER, True):
            for player in self._players(area_id):
                self._lower(player)

    def _players_lowered(self, area_id: str) -> list[str]:
        return [p for p in self._lowered if self._area_of(p) in (area_id, None)]

    @callback
    def _lower(self, player: str) -> None:
        """Turn a player down, unless it is quiet already."""
        state = self._hass.states.get(player)
        if player in self._lowered or state is None or state.state in _NOT_PLAYING:
            return
        volume = state.attributes.get(ATTR_MEDIA_VOLUME_LEVEL)
        level = level_of(self._entry, player) / 100
        if (
            volume is None
            or state.attributes.get(ATTR_MEDIA_VOLUME_MUTED)
            or volume <= level + _SAME
        ):
            return
        self._lowered[player] = _Lowered(volume, level)
        self._hass.async_create_task(self._async_set(player, level))

    async def _async_restore(self, player: str) -> None:
        """Turn a player up again, unless somebody changed the volume."""
        if (lowered := self._lowered.pop(player, None)) is None:
            return
        state = self._hass.states.get(player)
        if state is None or state.state in _NOT_PLAYING:
            return
        volume = state.attributes.get(ATTR_MEDIA_VOLUME_LEVEL)
        # Some players take a while to report a new volume, so the old one is fine
        if volume is None or any(
            abs(volume - ours) < _SAME for ours in (lowered.level, lowered.before)
        ):
            await self._async_set(player, lowered.before)

    async def _async_set(self, player: str, volume: float) -> None:
        try:
            await self._hass.services.async_call(
                "media_player",
                "volume_set",
                {"entity_id": player, ATTR_MEDIA_VOLUME_LEVEL: volume},
                blocking=True,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Could not set the volume of %s: %s", player, err)
