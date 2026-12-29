"""What was done last, so that it can be undone or done once more.

Whatever a sentence leads to is noted when it is called, however deep: a command,
an own sentence, or a script it starts. So the state before is known, too.
Only in memory.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import logging
from time import monotonic
from typing import Any

from homeassistant.const import (
    EVENT_CALL_SERVICE,
    STATE_OFF,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Context, Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.state import async_reproduce_state
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)

from .chatter import normalize
from .interpreter import compile_command
from .quieter import Quieter
from .volume import Volumes

_LOGGER = logging.getLogger(__name__)

UNDO, AGAIN = "undo", "again"
# How long somebody may come back to it
WITHIN = 600
# A script may still be busy after the answer
_BUSY = 120
_ALIKE = 0.8
_MOST = 5
# Nobody wants to wait for a shutter
_PATIENCE = 4
_AUTOMATION = "automation_triggered"
_MISSING = (STATE_UNAVAILABLE, STATE_UNKNOWN)
# These do nothing themselves
_NOTHING = {
    "ai_task",
    "assist_butler",
    "assist_satellite",
    "automation",
    "conversation",
    "logbook",
    "scene",
    "script",
    "system_log",
    "tts",
}
_READING = ("get_", "search", "browse_", "update_entity", "reload")
# Too important for a misheard word
_GUARDED = {"alarm_control_panel", "lock", "valve"}
_GUARDED_COVERS = {"door", "garage", "gate"}
# What Home Assistant can put back, and what tells that it has changed
_RESTORED: dict[str, tuple[str, ...]] = {
    "cover": ("current_position", "current_tilt_position"),
    "fan": ("percentage", "preset_mode", "oscillating", "direction"),
    "humidifier": ("humidity", "mode"),
    "input_boolean": (),
    "input_number": (),
    "input_select": (),
    "light": ("brightness", "color_temp_kelvin", "hs_color", "effect"),
    "number": (),
    "select": (),
    "switch": (),
}
_TEMPERATURES = ("temperature", "target_temp_low", "target_temp_high")
_VOLUME = {"volume_set", "volume_up", "volume_down"}
_PLAYING = ("playing", "buffering")
_SKIPS = {
    "media_next_track": "media_previous_track",
    "media_previous_track": "media_next_track",
}


@dataclass(slots=True)
class _Touched:
    """A device before it was changed, and what was called."""

    state: State
    volume: float | None
    services: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Deed:
    """What came of one sentence."""

    place: str
    sentence: str
    when: float
    touched: dict[str, _Touched] = field(default_factory=dict)
    # Something was done, although maybe not to a device
    done: bool = False


@dataclass(slots=True)
class Way:
    """How to get back."""

    states: list[State] = field(default_factory=list)
    # (service, entity, data)
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    volumes: dict[str, float] = field(default_factory=dict)
    # Something cannot be put back
    partly: bool = False

    def __bool__(self) -> bool:
        """Whether there is anything to do."""
        return bool(self.states or self.calls or self.volumes)


def understand(text: str, pack: Mapping[str, Any]) -> str | None:
    """Whether to undo it or to do it again. None if it is about something else."""
    words = pack["deeds"]
    said = normalize(text.replace("’", "'"))
    plain = " ".join(w for w in said.split() if w not in words["polite"])
    for wish in (UNDO, AGAIN):
        if any(compile_command(s).fullmatch(plain) for s in words[wish]):
            return wish
    # "Rückängig" is what speech-to-text makes of a long word
    around = {*words["around"]}
    for wish in (UNDO, AGAIN):
        others = [w for w in plain.split() if not _sounds_like(w, words["near"][wish])]
        if len(others) < len(plain.split()) and around.issuperset(others):
            return wish
    return None


def _sounds_like(word: str, known: Iterable[str]) -> bool:
    return any(SequenceMatcher(None, word, k).ratio() >= _ALIKE for k in known)


class Deeds:
    """Remembers for each voice device what was done."""

    def __init__(self, hass: HomeAssistant, quieter: Quieter, volumes: Volumes) -> None:
        """Start with nothing."""
        self._hass = hass
        self._quieter = quieter
        self._volumes = volumes
        self._deeds: list[Deed] = []
        # Which context belongs to which sentence
        self._known: dict[str, Deed] = {}

    @callback
    def async_start(self) -> list[Any]:
        """Start listening. Returns how to stop."""
        return [
            self._hass.bus.async_listen(EVENT_CALL_SERVICE, self._called),
            self._hass.bus.async_listen(_AUTOMATION, self._triggered),
        ]

    @callback
    def begin(self, context: Context, place: str, sentence: str) -> None:
        """From now on, everything in this context is because of this sentence."""
        now = monotonic()
        self._known = {k: d for k, d in self._known.items() if now - d.when < _BUSY}
        self._deeds = [d for d in self._deeds if now - d.when < WITHIN]
        if (deed := self._known.get(context.id)) and deed.place == place:
            deed.sentence = sentence
            return
        self._known[context.id] = Deed(place, sentence, now)

    @callback
    def forget(self, context: Context) -> None:
        """What happens in this context from now on is nothing to come back to."""
        self._known.pop(context.id, None)

    @callback
    def _triggered(self, event: Event) -> None:
        """An automation reacts to it: that is its own business."""
        self._known.pop(event.context.id, None)

    @callback
    def _called(self, event: Event) -> None:
        """Something is about to be done."""
        context = event.context
        deed = self._known.get(context.id)
        if deed is None:
            if (deed := self._known.get(context.parent_id or "")) is None:
                return
            # A script has a context of its own
            self._known[context.id] = deed
        domain, service = event.data["domain"], event.data["service"]
        if domain in _NOTHING or service.startswith(_READING):
            return
        if not deed.done:
            deed.done = True
            self._deeds.append(deed)
            mine = [d for d in self._deeds if d.place == deed.place]
            for old in mine[:-_MOST]:
                self._deeds.remove(old)
        data = event.data.get("service_data") or {}
        for entity_id in self._targets(data):
            if (state := self._hass.states.get(entity_id)) is None:
                continue
            touched = deed.touched.setdefault(
                entity_id, _Touched(state, self._volume(entity_id))
            )
            touched.services.append(service)

    def _targets(self, data: Mapping[str, Any]) -> Iterable[str]:
        try:
            found = async_extract_referenced_entity_ids(
                self._hass, TargetSelection(dict(data))
            )
        except (HomeAssistantError, TypeError, ValueError) as err:
            _LOGGER.debug("No targets in %s: %s", data, err)
            return ()
        return found.referenced | found.indirectly_referenced

    def _volume(self, entity_id: str) -> float | None:
        """How loud a player is when nobody is talking."""
        if not entity_id.startswith("media_player."):
            return None
        before = self._quieter.before(entity_id)
        return self._volumes.level(entity_id) if before is None else before

    def latest(self, place: str) -> Deed | None:
        """What was done last."""
        now = monotonic()
        for deed in reversed(self._deeds):
            if deed.place == place and now - deed.when < WITHIN:
                return deed
        return None

    def way_back(self, place: str) -> tuple[Deed, Way] | None:
        """The last deed that changed something, and how to undo it.

        The way is empty if that is not possible. None if nothing was changed.
        """
        now = monotonic()
        for deed in reversed(self._deeds):
            if deed.place != place or now - deed.when >= WITHIN:
                continue
            way = self.way(deed)
            # "It is off already" did not change anything
            if way or way.partly or not deed.touched:
                return deed, way
        return None

    def way(self, deed: Deed) -> Way:
        """How to undo it, as things are now."""
        way = Way()
        if any(self._guarded(touched.state) for touched in deed.touched.values()):
            way.partly = True
            return way
        for entity_id, touched in deed.touched.items():
            self._find(entity_id, touched, way)
        return way

    @staticmethod
    def _guarded(state: State) -> bool:
        return state.domain in _GUARDED or (
            state.domain == "cover"
            and state.attributes.get("device_class") in _GUARDED_COVERS
        )

    def _find(self, entity_id: str, touched: _Touched, way: Way) -> None:
        before, now = touched.state, self._hass.states.get(entity_id)
        if now is None or before.state in _MISSING:
            way.partly = True
        elif before.domain in _RESTORED:
            changed = before.state != now.state or any(
                before.attributes.get(key) != now.attributes.get(key)
                for key in _RESTORED[before.domain]
                # A light that is off has no brightness to compare
                if before.attributes.get(key) is not None
            )
            if changed:
                way.states.append(_at_rest(before))
        elif before.domain == "climate":
            _climate(before, now, way)
        elif before.domain == "media_player":
            self._player(touched, now, way)
        else:
            way.partly = True

    def _player(self, touched: _Touched, now: State, way: Way) -> None:
        before, services = touched.state, set(touched.services)
        player = before.entity_id
        if services & _VOLUME and touched.volume is not None:
            if self._volume(player) != touched.volume:
                way.volumes[player] = touched.volume
            services -= _VOLUME
        if "volume_mute" in services:
            muted = bool(before.attributes.get("is_volume_muted"))
            if muted != bool(now.attributes.get("is_volume_muted")):
                way.calls.append(("volume_mute", player, {"is_volume_muted": muted}))
            services.discard("volume_mute")
        if not services:
            return
        if before.state == STATE_OFF:
            if now.state != STATE_OFF:
                way.calls.append(("turn_off", player, {}))
            return
        if now.state == STATE_OFF:
            way.calls.append(("turn_on", player, {}))
            return
        source = before.attributes.get("source")
        if "select_source" in services or before.attributes.get("media_channel"):
            if source and source != now.attributes.get("source"):
                way.calls.append(("select_source", player, {"source": source}))
                return
            services.discard("select_source")
        for service in touched.services:
            if service in _SKIPS:
                way.calls.append((_SKIPS[service], player, {}))
                return
        playing = before.state in _PLAYING
        if playing != (now.state in _PLAYING):
            stop = "media_pause" if before.state == "paused" else "media_stop"
            way.calls.append(("media_play" if playing else stop, player, {}))
        elif services & {"play_media", "media_play"}:
            # What was on before is not known well enough
            way.partly = True

    async def async_undo(self, deed: Deed, way: Way, context: Context) -> bool:
        """Put everything back. Returns whether that worked, as far as we know."""
        self.forget(context)
        if deed in self._deeds:
            self._deeds.remove(deed)
        tasks = [
            self._hass.async_create_task(job)
            for job in (
                *(
                    self._hass.services.async_call(
                        "climate"
                        if entity_id.startswith("climate.")
                        else "media_player",
                        service,
                        {"entity_id": entity_id, **data},
                        blocking=True,
                        context=context,
                    )
                    for service, entity_id, data in way.calls
                ),
                *(
                    [async_reproduce_state(self._hass, way.states, context=context)]
                    if way.states
                    else []
                ),
                *(self._async_volume(*item) for item in way.volumes.items()),
            )
        ]
        if not tasks:
            return False
        done, busy = await asyncio.wait(tasks, timeout=_PATIENCE)
        for task in busy:
            task.add_done_callback(_failed)
        return not any([_failed(task) for task in done])

    async def _async_volume(self, player: str, volume: float) -> None:
        if self._quieter.before(player) is not None:
            # It is turned down while somebody talks
            self._quieter.change_before(player, volume)
        else:
            await self._volumes.async_set(player, volume)


def _failed(task: asyncio.Task[Any]) -> bool:
    if task.cancelled():
        return True
    if err := task.exception():
        _LOGGER.warning("Could not undo it: %s", err)
        return True
    return False


def _at_rest(before: State) -> State:
    """A shutter that was moving goes back to where it was."""
    if before.domain != "cover" or before.state in ("open", "closed"):
        return before
    position = before.attributes.get("current_position")
    if position is None:
        # "Opening" was closed, more or less
        position = 0 if before.state == "opening" else 100
    return State(
        before.entity_id, "open" if position else "closed", dict(before.attributes)
    )


def _climate(before: State, now: State, way: Way) -> None:
    if before.state != now.state:
        way.calls.append(
            ("set_hvac_mode", before.entity_id, {"hvac_mode": before.state})
        )
    wanted = {
        key: value
        for key in _TEMPERATURES
        if (value := before.attributes.get(key)) is not None
    }
    if before.state != STATE_OFF and any(
        now.attributes.get(key) != value for key, value in wanted.items()
    ):
        way.calls.append(("set_temperature", before.entity_id, wanted))
