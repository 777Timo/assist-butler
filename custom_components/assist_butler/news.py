"""What was unusual today: "Did anything happen?".

Found without an AI, so nothing can be made up: alarms and problems, what has been
open for hours, what has stopped answering, and rooms that were warmer or colder
than all week. Only from what the butler may read, and from what has the label for it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .background import async_starts, class_word, moment, runs
from .readable import area_of, may_read

# What nobody wants to miss
_ALARMS = {"carbon_monoxide", "gas", "moisture", "problem", "safety", "smoke", "tamper"}
_OPENINGS = {"door", "garage_door", "opening", "window"}
_BATTERY = "battery"
_PANEL = "alarm_control_panel"
_TRIGGERED = "triggered"
# Airing does not take that long
_OPEN_FOR = timedelta(hours=3)
# A restart is no failure
_GONE_FOR = timedelta(minutes=15)
_WEEK = 7
# So much warmer or colder than all week
_DEGREES = 1.5
# More than that nobody can remember
_MOST = 3


@dataclass(slots=True, frozen=True)
class _News:
    rank: int
    text: str
    # Only for what is open: several are one thing to say
    name: str = ""
    # Only for what is gone: a device is one thing, however many values it has
    device: str | None = None
    when: str | None = None


async def async_news(
    hass: HomeAssistant,
    allowed: Iterable[str],
    excluded: Iterable[str],
    texts: Mapping[str, Any],
    words: Mapping[str, Any],
    *,
    reported: Collection[str] = (),
    yesterday: bool = False,
    between: tuple[datetime, datetime | None] | None = None,
) -> str:
    """Return what to say. Never empty: nothing unusual is an answer, too.

    Between two times, only what happened then counts. Without an end, until now.
    """
    now = dt_util.now()
    midnight = dt_util.start_of_local_day()
    start = midnight - timedelta(days=1) if yesterday else midnight
    end = midnight if yesterday else now
    if between:
        start, end = between[0], between[1] or now
    allowed, excluded = {*allowed}, {*excluded}
    states = [
        state
        for state in hass.states.async_all()
        if state.entity_id not in excluded
        and (state.entity_id in reported or may_read(hass, state, allowed))
    ]
    # A group says the same as what is in it
    known = {state.entity_id for state in states}
    states = [s for s in states if not {*(_members(s))} & known]
    found: list[_News] = []
    for state in states:
        if item := await _async_look(
            hass, state, start, end, now, texts, words, state.entity_id in reported
        ):
            found.append(item)
    found = _by_device(hass, found, texts)
    # The chip of a socket is no room
    rooms = [s for s in states if may_read(hass, s, allowed)]
    found += await _async_rooms(hass, rooms, start, end, texts)
    if len(opened := [item.name for item in found if item.name]) > 1:
        text = texts["open_many"].format(names=", ".join(opened))
        found = [item for item in found if not item.name] + [_News(1, text)]
    if not found and between:
        return texts["nothing_then"]
    if not found:
        return texts["nothing_yesterday" if yesterday else "nothing"]
    found.sort(key=lambda item: item.rank)
    said = [item.text for item in found[:_MOST]]
    if (more := len(found) - _MOST) > 0:
        said.append(texts["more" if more > 1 else "one_more"].format(count=more))
    return " ".join(said)


def _by_device(
    hass: HomeAssistant, found: list[_News], texts: Mapping[str, Any]
) -> list[_News]:
    """One sentence for a device that is gone, not one for each of its values."""
    kept, gone = [], defaultdict(list)
    for item in found:
        if item.device:
            gone[item.device].append(item)
        else:
            kept.append(item)
    for device_id, items in gone.items():
        device = dr.async_get(hass).async_get(device_id)
        name = device and (device.name_by_user or device.name)
        if len(items) > 1 and name:
            when = next((item.when for item in items if item.when), None)
            kept.append(_gone(texts, name, when))
        else:
            kept += items
    return kept


def _gone(
    texts: Mapping[str, Any], name: str, when: str | None, device: str | None = None
) -> _News:
    key = "gone" if when else "gone_long"
    return _News(2, texts[key].format(name=name, when=when), device=device, when=when)


def _members(state: State) -> list[str]:
    found = state.attributes.get("entity_id")
    return list(found) if isinstance(found, list | tuple | set) else []


async def _async_look(
    hass: HomeAssistant,
    state: State,
    start: datetime,
    end: datetime,
    now: datetime,
    texts: Mapping[str, Any],
    words: Mapping[str, Any],
    wanted_here: bool,
) -> _News | None:
    """What there is to say about one device, if anything."""
    kind = state.attributes.get("device_class")
    name = " ".join(state.name.replace("_", " ").split())
    current = end == now
    if state.state == STATE_UNAVAILABLE:
        if not current:
            return None
        rows = await async_rows(hass, state, start - timedelta(days=1))
        entity = er.async_get(hass).async_get(state.entity_id)
        device = entity.device_id if entity else None
        if not any(row.state != STATE_UNAVAILABLE for row in rows):
            # Stored away, like the lights for Christmas. But a smoke detector that
            # was picked to be watched must not be missing without a word
            return _gone(texts, name, None, device) if wanted_here else None
        last = max(rows, key=lambda row: row.last_changed)
        if last.state != STATE_UNAVAILABLE:
            last = state
        gone = _gone_since(rows, last)
        if now - gone < _GONE_FOR:
            return None
        return _gone(texts, name, moment(gone, now, words), device)
    if state.state == STATE_UNKNOWN:
        return None
    alarm = kind in _ALARMS or (wanted_here and kind is None)
    if state.domain == _PANEL or (state.domain == "binary_sensor" and alarm):
        wanted = _TRIGGERED if state.domain == _PANEL else STATE_ON
        if state.state != wanted and state.last_changed < start:
            return None
        rows = await async_rows(hass, state, start)
        seen = runs([*rows, state], await async_starts(hass))
        for index, (value, begin) in enumerate(seen):
            until = seen[index - 1][1] if index else now
            if value != wanted or begin >= end or until <= start:
                continue
            word = class_word(state, STATE_ON, words) or texts["triggered"]
            if state.domain != _PANEL and kind == "moisture":
                word = texts["wet"]
            key = "still" if not index and current else "was"
            return _News(
                0,
                texts[key].format(
                    name=name, state=word, when=moment(begin, now, words)
                ),
            )
        return None
    if state.domain != "binary_sensor" or state.state != STATE_ON or not current:
        return None
    if kind == _BATTERY:
        return _News(3, texts["battery"].format(name=name))
    if kind in _OPENINGS:
        rows = await async_rows(hass, state, start - timedelta(days=1))
        seen = runs([*rows, state], await async_starts(hass))
        since = seen[0][1]
        if kind == "door" and _open_before(seen, start) >= _OPEN_FOR:
            # Doors between rooms are always open
            return None
        if now - since >= _OPEN_FOR:
            when = moment(since, now, words)
            return _News(1, texts["open"].format(name=name, when=when), name)
    return None


def _open_before(seen: list[tuple[str, datetime]], start: datetime) -> timedelta:
    """How long it was open on the day before."""
    total, until = timedelta(), start
    for value, begin in seen:
        if begin >= start:
            continue
        begin = max(begin, start - timedelta(days=1))
        if value == STATE_ON:
            total += until - begin
        until = begin
    return total


def _gone_since(rows: list[State], last: State) -> datetime:
    """When it was there for the last time. A restart does not count."""
    there = [row for row in rows if row.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)]
    if not there:
        return last.last_changed
    latest = max(row.last_changed for row in there)
    after = [row.last_changed for row in [*rows, last] if row.last_changed > latest]
    return min(after, default=last.last_changed)


async def async_rows(hass: HomeAssistant, state: State, start: datetime) -> list[State]:
    """What the recorder knows, with the state it began with. Maybe nothing."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance, history

    found = await get_instance(hass).async_add_executor_job(
        partial(
            history.state_changes_during_period,
            hass,
            dt_util.as_utc(start),
            None,
            state.entity_id,
            no_attributes=True,
            include_start_time_state=True,
        )
    )
    return list(found.get(state.entity_id, []))


async def _async_rooms(
    hass: HomeAssistant,
    states: Iterable[State],
    start: datetime,
    end: datetime,
    texts: Mapping[str, Any],
) -> list[_News]:
    """Rooms that were warmer or colder than on any day of the week before."""
    registry = er.async_get(hass)
    rooms = {
        state.entity_id: state
        for state in states
        if state.attributes.get("device_class") == "temperature"
        and state.attributes.get("state_class") == "measurement"
        and area_of(hass, registry.async_get(state.entity_id))
    }
    if not rooms or "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.as_utc(start - timedelta(days=_WEEK)),
        dt_util.as_utc(end),
        {*rooms},
        "hour",
        None,
        {"mean"},
    )
    found = []
    for entity_id, state in rooms.items():
        values = [
            (dt_util.utc_from_timestamp(row["start"]), row["mean"])
            for row in rows.get(entity_id, [])
            if row.get("mean") is not None
        ]
        before = [value for when, value in values if when < start]
        day = [value for when, value in values if when >= start]
        # Two days say nothing about what is usual
        if len(before) < 24 * (_WEEK - 2) or not day:
            continue
        name = " ".join(state.name.replace("_", " ").split())
        for key, value, unusual in (
            ("warm", max(day), max(day) >= max(before) + _DEGREES),
            ("cold", min(day), min(day) <= min(before) - _DEGREES),
        ):
            if unusual:
                number = f"{value:.0f}"
                found.append(_News(4, texts[key].format(name=name, value=number)))
    return found
