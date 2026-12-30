"""What else is known about a value: since when, before that, what else, and what next.

A state alone answers "is it on?". Questions come in any wording, so this does not
look at them at all: it gathers what Home Assistant knows about the few values a
question is about, and leaves the rest to whoever words the answer.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
import logging
from math import isfinite
from typing import Any

from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.translation import async_translate_state
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

# More than a few, and a small model loses the thread
MOST = 10
# Home Assistant forgets after ten days, unless told otherwise
_DAYS = 9
# A thermostat reports every bit of a degree, so many rows are the same state
_ROWS = 400
# While starting, everything changes
_STARTING = timedelta(minutes=5)
_BLINK = timedelta(seconds=5)
# After a restart, a template says "off" until its sensors are back
_LOADING = timedelta(minutes=2)
_BEGINS = timedelta(seconds=30)
# However short a door was open, it was open
_REAL = {"binary_sensor", "cover", "lock"}
# What people ask about: "How often was the door open?"
_ACTIVE = {"on", "open", "unlocked", "not_home"}
_BEFORE = 3
_WORDS = 8
# Today and yesterday, as days ago
DAYS = (0, 1)
# A list to choose from, read aloud
_CHOICES = 20
_FORECAST_DAYS = 8
_TIMEOUT = 5
# What a question can be about
NOW, PAST, FUTURE = TIMES = ["now", "past", "future"]
# How it was now, before that, and before that
_RANGES = 3
_OUTLIER = timedelta(minutes=15)
_NOTHING = {STATE_UNAVAILABLE, STATE_UNKNOWN, ""}


@dataclass(slots=True, frozen=True)
class Measured:
    """What was measured in a few minutes."""

    start: datetime
    low: float
    high: float
    mean: float


def moment(value: datetime, now: datetime, texts: Mapping[str, Any]) -> str:
    """Write a date the way people say it."""
    local = dt_util.as_local(value)
    return f"{day(local, now, texts)} {local:%H:%M}"


def day(value: datetime, now: datetime, texts: Mapping[str, Any]) -> str:
    """Today, on Friday, or the date."""
    days = (value.date() - now.date()).days
    if name := texts["days"].get(str(days)):
        return name
    date = f"{value:%d.%m.%Y}"
    return f"{texts['weekdays'][value.weekday()]} {date}" if abs(days) < 10 else date


def ago(value: datetime, now: datetime, texts: Mapping[str, Any]) -> str:
    """How long it has been. Models cannot work that out."""
    minutes = max(0, int((now - value).total_seconds() // 60))
    if minutes < 90:
        count, unit = minutes, "minutes"
    elif minutes < 36 * 60:
        count, unit = round(minutes / 60), "hours"
    else:
        count, unit = round(minutes / 1440), "days"
    return texts["amounts"][unit][count != 1].format(count=count)


async def async_starts(hass: HomeAssistant) -> list[datetime]:
    """When Home Assistant was started in the last days."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.db_schema import RecorderRuns
    from homeassistant.helpers.recorder import session_scope

    since = dt_util.utcnow() - timedelta(days=_DAYS)

    def read() -> list[datetime]:
        with session_scope(hass=hass, read_only=True) as session:
            rows = session.query(RecorderRuns.start).filter(RecorderRuns.start >= since)
            return [
                start if start.tzinfo else start.replace(tzinfo=dt_util.UTC)
                for (start,) in rows
            ]

    try:
        return await get_instance(hass).async_add_executor_job(read)
    except Exception:
        # Not worth going without an answer
        _LOGGER.debug("The restarts are not known", exc_info=True)
        return []


def _without_restarts(
    seen: list[tuple[str, datetime]], starts: Collection[datetime]
) -> list[tuple[str, datetime]]:
    """Leave out what was only different until everything was loaded again."""
    result: list[tuple[str, datetime]] = []
    for value, begin in seen:
        if (
            len(result) > 1
            and result[-2][0] == value
            and begin - result[-1][1] <= _LOADING
            and any(-_BEGINS <= result[-1][1] - s <= _LOADING for s in starts)
        ):
            result.pop()
        else:
            result.append((value, begin))
    return result


def runs(
    states: Iterable[State], starts: Collection[datetime] = ()
) -> list[tuple[str, datetime]]:
    """States and when they began, the latest first.

    A restart of Home Assistant or a lost connection changes nothing: whoever was
    at home before is still at home.
    """
    result: list[tuple[str, datetime]] = []
    for state in sorted(states, key=lambda s: s.last_changed):
        if state.state in _NOTHING:
            continue
        if (
            result
            # States from the recorder do not know their domain
            and state.entity_id.partition(".")[0] not in _REAL
            and state.last_changed - result[-1][1] < _BLINK
        ):
            # Something only came along, for example while switching a group
            result.pop()
        if not result or result[-1][0] != state.state:
            result.append((state.state, state.last_changed))
    return _without_restarts(result, starts)[::-1]


def class_word(state: State, value: str, texts: Mapping[str, Any]) -> str | None:
    """What on and off mean for this device class. None if the usual word will do.

    Home Assistant calls a fireplace that is off "normal", and a room without motion
    "clear". On a dashboard there is an icon next to it, a model only gets the word.
    """
    if state.domain != "binary_sensor" or value not in (STATE_ON, STATE_OFF):
        return None
    words = texts["classes"].get(state.attributes.get("device_class"))
    return words[value == STATE_OFF] if words else None


def _word(
    hass: HomeAssistant, state: State, value: str, texts: Mapping[str, Any]
) -> str:
    """Name a state the way people ask about it. Nobody asks who is "away"."""
    if state.domain == "person" and (word := texts["people"].get(value)):
        return word
    if word := class_word(state, value, texts):
        return word
    return async_translate_state(
        hass,
        value,
        state.domain,
        None,
        None,
        state.attributes.get("device_class"),
    )


async def _async_history(
    hass: HomeAssistant,
    state: State,
    now: datetime,
    texts: Mapping[str, Any],
    days: Collection[int],
) -> list[str]:
    """Since when it is like that, and what was before."""
    from homeassistant.components.recorder import get_instance, history

    start = dt_util.utcnow() - timedelta(days=_DAYS)
    found = await get_instance(hass).async_add_executor_job(
        partial(
            history.state_changes_during_period,
            hass,
            start,
            None,
            state.entity_id,
            no_attributes=True,
            descending=True,
            limit=_ROWS,
            include_start_time_state=False,
        )
    )
    rows = found.get(state.entity_id, [])
    if not rows:
        # Not recorded. Then only what happened since the start is certain
        begin = min(s.last_changed for s in hass.states.async_all())
        if state.last_changed - begin < _STARTING:
            return []
    seen = runs([*rows, state], await async_starts(hass))
    if not seen or seen[0][0] != state.state:
        return []
    since = seen[0][1]
    by_day = _by_day(hass, state, seen, now, texts)
    if tuple(days) == (1,) and by_day:
        # Whatever is about today would be taken for the answer
        if 1 in by_day and (times := _with_times(hass, state, seen, texts)):
            # Without them, a small model takes the time from the clock
            return [times]
        return [line for back, line in by_day.items() if back]
    by_day = {back: line for back, line in by_day.items() if back in days}
    if len(seen) == 1:
        if len(rows) >= _ROWS:
            return []
        if rows:
            return [texts["since_long"].format(count=(now - since).days or 1)]
    lines = [
        texts["since"].format(
            when=moment(since, now, texts), ago=ago(since, now, texts)
        )
    ]
    if len(seen) == 1:
        return lines
    lines[0] += texts["changed"].format(
        old=_word(hass, state, seen[1][0], texts),
        new=_word(hass, state, seen[0][0], texts),
    )
    # Only the last time of each: a small model mixes up more than that
    last: dict[str, str] = {}
    for index, (value, begin) in enumerate(seen[1:]):
        if value == state.state or value in last:
            continue
        last[value] = texts["last"].format(
            value=_word(hass, state, value, texts),
            start=moment(begin, now, texts),
            end=moment(seen[index][1], now, texts),
        )
        if len(last) == _BEFORE:
            break
    today = [by_day.pop(0)] if 0 in by_day else []
    return [*today, *lines, *last.values(), *by_day.values()]


def _with_times(
    hass: HomeAssistant,
    state: State,
    seen: list[tuple[str, datetime]],
    texts: Mapping[str, Any],
) -> str | None:
    """What changed yesterday, and when. None if nothing did, or too much."""
    midnight = dt_util.start_of_local_day()
    start = midnight - timedelta(days=1)
    words = texts["changes"]
    moved = words["people"] if state.domain == "person" else {}
    events = [
        words["at"].format(
            time=f"{dt_util.as_local(begin):%H:%M}",
            what=moved.get(value)
            or words["became"].format(value=_word(hass, state, value, texts)),
        )
        # The first one we know of may have begun long before
        for value, begin in seen[:-1]
        if start < begin < midnight
    ]
    if not events:
        return None
    if len(events) > _WORDS:
        # Like the front door: how often, and the first and the last time
        times = [
            f"{dt_util.as_local(begin):%H:%M}"
            for value, begin in seen[:-1]
            if value in _ACTIVE and start < begin < midnight
        ]
        if len(times) < 2:
            return None
        active = next(value for value, _ in seen if value in _ACTIVE)
        return words["often"].format(
            day=texts["days"]["-1"],
            count=len(times),
            value=_word(hass, state, active, texts),
            first=times[-1],
            last=times[0],
        )
    # What happened, in order: a small model mixes up "until" and "from"
    return f"{texts['days']['-1']}: {'; '.join(reversed(events))}"


def _by_day(
    hass: HomeAssistant,
    state: State,
    seen: list[tuple[str, datetime]],
    now: datetime,
    texts: Mapping[str, Any],
) -> dict[int, str]:
    """Every state there was today and yesterday: "Has it been open today?"."""
    midnight = dt_util.start_of_local_day()
    lines = {}
    for back in (0, 1):
        start = midnight - timedelta(days=back)
        end = now if not back else midnight
        if seen[-1][1] > start:
            # Not known from the beginning of the day
            break
        words = dict.fromkeys(
            _word(hass, state, value, texts)
            for index, (value, begin) in enumerate(seen)
            if begin < end and (not index or seen[index - 1][1] > start)
        )
        if len(words) > _WORDS:
            # A text that changes all the time, such as a price
            continue
        name = texts["days"][str(-back)]
        key = "all_day" if len(words) == 1 else "in_a_day"
        lines[back] = texts[key].format(day=name, values=" + ".join(reversed(words)))
    return lines


async def _async_statistics(
    hass: HomeAssistant,
    states: list[State],
    now: datetime,
    texts: Mapping[str, Any],
    days: Collection[int],
) -> dict[str, list[str]]:
    """How it was today and yesterday, for whatever is measured or counted."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    start = dt_util.start_of_local_day() - timedelta(days=1)
    result: dict[str, list[str]] = {}
    for period, types, wanted in (
        ("5minute", {"min", "max", "mean"}, [s for s in states if _is_measured(s)]),
        ("hour", {"change"}, [s for s in states if not _is_measured(s)]),
    ):
        if not wanted:
            continue
        found = await get_instance(hass).async_add_executor_job(
            statistics_during_period,
            hass,
            start,
            None,
            {state.entity_id for state in wanted},
            period,
            None,
            types,
        )
        for state in wanted:
            rows = found.get(state.entity_id, [])
            unit = state.attributes.get("unit_of_measurement") or ""
            if _is_measured(state):
                values = [
                    Measured(
                        dt_util.utc_from_timestamp(row["start"]),
                        row["min"],
                        row["max"],
                        row["mean"],
                    )
                    for row in rows
                    if row.get("mean") is not None
                ]
                lines = _course(values, state.state, state, unit, now, texts, days)
            else:
                lines = _counted(rows, unit, now, texts, days)
            if lines:
                result[state.entity_id] = lines
    return result


def _is_measured(state: State) -> bool:
    return str(state.attributes.get("state_class")).startswith("measurement")


def _counted(
    rows: Iterable[Mapping[str, Any]],
    unit: str,
    now: datetime,
    texts: Mapping[str, Any],
    days: Collection[int],
) -> list[str]:
    """How much it was today and yesterday."""
    lines = []
    for back in days:
        date = (now - timedelta(days=back)).date()
        changes = [
            change
            for row in rows
            if (change := row.get("change")) is not None
            and dt_util.as_local(dt_util.utc_from_timestamp(row["start"])).date()
            == date
        ]
        if changes:
            lines.append(
                texts["counted"].format(
                    day=texts["days"][str(-back)],
                    amount=_round(sum(changes)),
                    unit=unit,
                )
            )
    return lines


async def _async_temperatures(
    hass: HomeAssistant,
    state: State,
    now: datetime,
    texts: Mapping[str, Any],
    days: Collection[int],
) -> list[str]:
    """How warm it was, according to a thermostat."""
    from homeassistant.components.recorder import get_instance, history

    found = await get_instance(hass).async_add_executor_job(
        partial(
            history.get_significant_states,
            hass,
            dt_util.as_utc(dt_util.start_of_local_day() - timedelta(days=1)),
            None,
            [state.entity_id],
            include_start_time_state=False,
            significant_changes_only=False,
        )
    )
    values = [
        Measured(row.last_updated, value, value, value)
        for row in found.get(state.entity_id, [])
        if isinstance(value := row.attributes.get("current_temperature"), int | float)
    ]
    current = state.attributes.get("current_temperature")
    unit = hass.config.units.temperature_unit
    return _course(values, current, state, unit, now, texts, days)


async def _async_values(
    hass: HomeAssistant,
    state: State,
    now: datetime,
    texts: Mapping[str, Any],
    days: Collection[int],
) -> list[str]:
    """How it was, for a number that has no statistics."""
    from homeassistant.components.recorder import get_instance, history

    found = await get_instance(hass).async_add_executor_job(
        partial(
            history.get_significant_states,
            hass,
            dt_util.as_utc(dt_util.start_of_local_day() - timedelta(days=1)),
            None,
            [state.entity_id],
            include_start_time_state=True,
            significant_changes_only=False,
            no_attributes=True,
        )
    )
    values = []
    for row in found.get(state.entity_id, []):
        try:
            value = float(row.state)
        except ValueError:
            continue
        if isfinite(value):
            values.append(Measured(row.last_updated, value, value, value))
    unit = state.attributes["unit_of_measurement"]
    return _course(values, state.state, state, unit, now, texts, days)


async def _async_targets(
    hass: HomeAssistant,
    state: State,
    now: datetime,
    texts: Mapping[str, Any],
    days: Collection[int],
) -> list[str]:
    """What a thermostat was set to, one line for each day."""
    from homeassistant.components.recorder import get_instance, history

    begin = dt_util.start_of_local_day() - timedelta(days=1)
    found = await get_instance(hass).async_add_executor_job(
        partial(
            history.get_significant_states,
            hass,
            dt_util.as_utc(begin),
            None,
            [state.entity_id],
            include_start_time_state=True,
            significant_changes_only=False,
        )
    )
    changes: list[tuple[datetime, float]] = []
    for row in found.get(state.entity_id, []):
        value = row.attributes.get("temperature")
        if not isinstance(value, int | float):
            continue
        if not changes or changes[-1][1] != value:
            changes.append((max(dt_util.as_local(row.last_updated), begin), value))
    lines = []
    for back in sorted(days):
        start = dt_util.start_of_local_day() - timedelta(days=back)
        before = [value for when, value in changes if when <= start]
        its = [(start, before[-1])] if before else []
        its += [
            (when, value)
            for when, value in changes
            if start < when < start + timedelta(days=1)
        ]
        if not its:
            continue
        steps = [
            texts["target_from"].format(
                time=f"{when:%H:%M}",
                value=_round(value),
                unit=hass.config.units.temperature_unit,
            )
            for when, value in its[-_CHOICES:]
        ]
        lines.append(
            texts["target_on"].format(
                day=texts["days"][str(-back)], values=", ".join(steps)
            )
        )
    return lines


def _course(
    values: list[Measured],
    current: Any,
    state: State,
    unit: str,
    now: datetime,
    texts: Mapping[str, Any],
    days: Collection[int] = DAYS,
) -> list[str]:
    """Since when it is about the same, what was before, highest and lowest.

    Each with its own line and time: from "17 to 19" a small model takes any.
    """
    try:
        value = float(current)
    except TypeError, ValueError:
        return []
    # The statistics are up to five minutes late
    begin = state.last_updated
    if values:
        begin = min(now, max(begin, values[-1].start + timedelta(minutes=5)))
    values = [*values, Measured(begin, value, value, value)]
    if len(values) < 2:
        return []

    lines = []
    ranges = _alike_ranges(values, _tolerance(values, str(current), unit))
    since = ranges[0][1]
    key = "about_at_least" if since == values[0].start else "about"
    lines.append(
        texts[key].format(
            value=_round(value),
            unit=unit,
            when=moment(since, now, texts),
            ago=ago(since, now, texts),
        )
    )
    lines += [
        texts["about_before"].format(
            value=_round(mean),
            unit=unit,
            start=moment(start, now, texts),
            end=moment(ranges[index][1], now, texts),
        )
        for index, (mean, start) in enumerate(ranges[1:])
    ]
    if 0 not in days:
        lines = []
    for back in days:
        date = (now - timedelta(days=back)).date()
        ones = [v for v in values if dt_util.as_local(v.start).date() == date]
        if not ones:
            continue
        low = min(ones, key=lambda v: v.low)
        high = max(ones, key=lambda v: v.high)
        name = texts["days"][str(-back)]
        for which, one, number in (
            ("lowest_on", low, low.low),
            ("highest_on", high, high.high),
        ):
            lines.append(
                texts[which].format(
                    day=name,
                    value=_round(number),
                    unit=unit,
                    time=f"{dt_util.as_local(one.start):%H:%M}",
                )
            )
    return lines


def _tolerance(values: list[Measured], current: str, unit: str = "") -> float:
    """What still counts as the same, whatever is measured."""
    decimals = min(len(current.partition(".")[2]), 2)
    spread = max(v.high for v in values) - min(v.low for v in values)
    # Half a percent is nothing, however exactly it is measured
    least = 0.5 if unit == "%" else 0
    return max(0.5 * 10**-decimals, spread / 10, least)


def _alike_ranges(
    values: list[Measured], tolerance: float
) -> list[tuple[float, datetime]]:
    """Values and when they began, the latest first, without short outliers."""
    ranges: list[tuple[float, datetime]] = []
    index = len(values) - 1
    while index >= 0 and len(ranges) < _RANGES:
        level, first = values[index].mean, index
        for one in range(index - 1, -1, -1):
            if abs(values[one].mean - level) <= tolerance + 1e-9:
                first = one
            elif values[first].start - values[one].start > _OUTLIER:
                break
        ranges.append((level, values[first].start))
        index = first - 1
    return ranges


def _round(value: float) -> str:
    if abs(value) >= 100:
        return f"{value:.0f}"
    # 0.03 kWh is little, but not nothing
    return f"{value:.2f}" if 0 < abs(value) < 1 else f"{value:.1f}"


async def _async_weather(
    hass: HomeAssistant, state: State, now: datetime, texts: Mapping[str, Any]
) -> list[str]:
    """What the weather was like today and yesterday."""
    from homeassistant.components.recorder import get_instance, history

    found = await get_instance(hass).async_add_executor_job(
        partial(
            history.get_significant_states,
            hass,
            dt_util.as_utc(dt_util.start_of_local_day() - timedelta(days=1)),
            None,
            [state.entity_id],
            include_start_time_state=False,
            significant_changes_only=False,
        )
    )
    unit = state.attributes.get("temperature_unit") or ""
    lines = []
    for back in (0, 1):
        date = (now - timedelta(days=back)).date()
        rows = [
            row
            for row in found.get(state.entity_id, [])
            if row.state not in _NOTHING
            and dt_util.as_local(row.last_updated).date() == date
        ]
        measured = [
            value
            for row in rows
            if isinstance(value := row.attributes.get("temperature"), int | float)
        ]
        if not measured:
            continue
        # No average: the service reports whenever it likes
        line = texts["outside"].format(
            day=texts["days"][str(-back)],
            low=_round(min(measured)),
            high=_round(max(measured)),
            unit=unit,
        )
        conditions = dict.fromkeys(_word(hass, state, row.state, texts) for row in rows)
        lines.append(f"{line}, {', '.join(conditions)}")
    return lines


async def _async_forecast(
    hass: HomeAssistant, state: State, now: datetime, texts: Mapping[str, Any]
) -> list[str]:
    """What the weather will be like."""
    reply = await hass.services.async_call(
        "weather",
        "get_forecasts",
        {"entity_id": state.entity_id, "type": "daily"},
        blocking=True,
        return_response=True,
    )
    days = ((reply or {}).get(state.entity_id) or {}).get("forecast") or []
    lines = []
    for item in days[:_FORECAST_DAYS]:
        if not (when := dt_util.parse_datetime(str(item.get("datetime")))):
            continue
        parts = []
        if condition := item.get("condition"):
            parts.append(_word(hass, state, condition, texts))
        for key in ("temperature", "templow", "precipitation"):
            if (value := item.get(key)) is not None:
                parts.append(texts["forecast"][key].format(value=_round(value)))
        if (chance := item.get("precipitation_probability")) is not None:
            parts.append(texts["forecast"]["chance"].format(value=_round(chance)))
        local = dt_util.as_local(when)
        name = day(local, now, texts)
        if name in texts["days"].values():
            name += f" ({texts['weekdays'][local.weekday()]} {local:%d.%m.%Y})"
        lines.append(f"{name}: {', '.join(parts)}")
    return [f"{texts['forecast']['title']}: {'; '.join(lines)}"] if lines else []


async def async_background(
    hass: HomeAssistant,
    entity_ids: Iterable[str],
    texts: Mapping[str, Any],
    when: str | None = None,
    *,
    days: Collection[int] = DAYS,
    temperatures: bool = False,
    targets: bool = False,
) -> dict[str, list[str]]:
    """Everything worth knowing about a few entities, one list of lines for each.

    Only about the time that was asked for: too much confuses a small model. With
    temperatures, thermostats tell how warm it was, and not when they were turned off.
    Whatever cannot be found out is left out: the state is still an answer.
    """
    states = [
        state
        for entity_id in list(dict.fromkeys(entity_ids))[:MOST]
        if (state := hass.states.get(entity_id))
    ]
    now = dt_util.now()
    result: dict[str, list[str]] = {state.entity_id: [] for state in states}
    jobs = {}
    counted = []
    recorder = "recorder" in hass.config.components
    # Several weather services only contradict each other
    weather = next((s for s in states if s.domain == "weather"), None)
    for state in states:
        if (
            when != PAST
            and (choices := state.attributes.get("options"))
            and isinstance(choices, list)
        ):
            text = ", ".join(map(str, choices[:_CHOICES]))
            result[state.entity_id].append(f"{texts['choices']}: {text}")
        if state is weather and when in (FUTURE, None):
            jobs[state.entity_id] = _async_forecast(hass, state, now, texts)
        elif not recorder or when in (NOW, FUTURE):
            continue
        elif state.domain == "weather":
            if state is weather:
                jobs[state.entity_id] = _async_weather(hass, state, now, texts)
        elif targets and state.domain == "climate":
            jobs[state.entity_id] = _async_targets(hass, state, now, texts, days)
        elif temperatures and state.domain == "climate":
            jobs[state.entity_id] = _async_temperatures(hass, state, now, texts, days)
        elif state.attributes.get("state_class"):
            counted.append(state)
        elif state.attributes.get("unit_of_measurement"):
            # Without a state class there are no statistics, but every single value
            jobs[state.entity_id] = _async_values(hass, state, now, texts, days)
        else:
            jobs[state.entity_id] = _async_history(hass, state, now, texts, days)
    if counted:
        jobs[""] = _async_statistics(hass, counted, now, texts, days)
    try:
        async with asyncio.timeout(_TIMEOUT):
            found = await asyncio.gather(*jobs.values(), return_exceptions=True)
    except TimeoutError:
        _LOGGER.debug("Looking up what was before took too long")
        return result
    for entity_id, lines in zip(jobs, found, strict=True):
        if isinstance(lines, HomeAssistantError | ValueError | KeyError | TypeError):
            _LOGGER.debug("Nothing more about %s: %s", entity_id, lines)
        elif isinstance(lines, BaseException):
            raise lines
        elif isinstance(lines, dict):
            for one, its in lines.items():
                result[one] += its
        else:
            result[entity_id] += lines
    return result
