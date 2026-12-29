"""What needs no AI, because Home Assistant knows it for certain.

Whether somebody was at home at a certain time, when they were away, and which updates
there are. A small model is bad at comparing times, and one wrong answer leads to the
next.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from datetime import datetime, timedelta
import re
from typing import Any

from homeassistant.const import STATE_HOME, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .background import async_starts, moment, runs
from .news import async_rows

# How far back somebody may have been away
_DAYS = 2
# A phone that loses its connection for a moment
_SHORT = timedelta(minutes=10)
_CLOCK = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
# "11 Uhr", "at 11", "3 pm"
_HOUR = re.compile(
    r"\b(?:(?:um|at) (\d{1,2})(?![\d:.])(?: uhr)?|(\d{1,2}) uhr)(?: (am|pm)\b)?"
    r"|\b(\d{1,2}) ?(am|pm)\b"
)
_DATE = re.compile(r"\b\d{1,2}\.\d{1,2}\.|\b\d{4}-\d{2}-\d{2}\b")
# More than that nobody can remember
_MOST = 5
_SHORT_QUESTION = 5

type Times = list[tuple[bool, datetime, datetime | None]]


def _matches(texts: Mapping[str, Any], key: str, sentence: str) -> bool:
    return re.search(texts[key], sentence.lower().replace("’", "'")) is not None


def while_away(sentence: str, texts: Mapping[str, Any]) -> bool:
    """Whether a sentence is about the time somebody was not at home."""
    return _matches(texts, "while_away", sentence)


async def async_times(hass: HomeAssistant, person: str) -> Times:
    """When somebody was at home or not, the latest first: (home, from, until)."""
    if (state := hass.states.get(person)) is None:
        return []
    start = dt_util.start_of_local_day() - timedelta(days=_DAYS)
    rows = await async_rows(hass, state, start)
    seen = runs([*rows, state], await async_starts(hass))
    result: Times = []
    # From one place to another is still away
    for value, begin in reversed(seen):
        home = value == STATE_HOME
        if result and result[-1][0] == home:
            continue
        if result:
            before = result.pop()
            if len(result) and not before[0] and begin - before[1] < _SHORT:
                # Was at home all the time
                result[-1] = (*result[-1][:2], None)
                continue
            result.append((*before[:2], begin))
        result.append((home, begin, None))
    return result[::-1]


def last_absence(times: Times) -> tuple[datetime, datetime | None] | None:
    """When somebody was away for the last time, or since when they are."""
    # What was before the first change is not known
    for home, begin, end in times[:-1]:
        if not home:
            return begin, end
    return None


def absence(
    begin: datetime,
    end: datetime | None,
    texts: Mapping[str, Any],
    words: Mapping[str, Any],
) -> str:
    """Say when somebody was away."""
    now = dt_util.now()
    start = moment(begin, now, words)
    if end is None:
        return texts["away_since"].format(start=start)
    same = dt_util.as_local(begin).date() == dt_util.as_local(end).date()
    until = f"{dt_util.as_local(end):%H:%M}" if same else moment(end, now, words)
    return texts["was_away"].format(start=start, end=until)


def _digits(text: str) -> str:
    """Write every time as 11:00."""

    def written(match: re.Match[str]) -> str:
        hour = int(match[1] or match[2] or match[4])
        half = match[3] or match[5]
        if half:
            hour = hour % 12 + 12 * (half == "pm")
        return f"{hour:02}:00" if hour < 24 else match[0]

    return _HOUR.sub(written, text.lower())


def another_time(sentence: str, before: str, texts: Mapping[str, Any]) -> str | None:
    """Put the time of "And at 11?" into the question "Was I at home at 9?"."""
    new = _digits(sentence)
    if (
        len(found := _CLOCK.findall(new)) != 1
        or len(sentence.split()) > _SHORT_QUESTION
        or not _matches(texts, "was_i", before)
        or _matches(texts, "was_i", sentence)
    ):
        return None
    old, time = _digits(before), ":".join(found[0])
    if _CLOCK.search(old):
        return _CLOCK.sub(time, old, count=1)
    return f"{old.rstrip(' ?')} {time}?"


def _clocks(text: str, words: Mapping[str, Any]) -> list[datetime]:
    """The times in a text. None if they are not from today or yesterday."""
    lower = text = _digits(text)
    if _DATE.search(text) or any(day.lower() in lower for day in words["weekdays"]):
        return []
    today, yesterday = (words["days"][key].lower() in lower for key in ("0", "-1"))
    if today and yesterday:
        return []
    midnight = dt_util.start_of_local_day() - timedelta(days=yesterday)
    found = [
        midnight.replace(hour=int(match[1]), minute=int(match[2]))
        for match in _CLOCK.finditer(text)
    ]
    return [when for when in dict.fromkeys(found) if when <= dt_util.now()]


def _where(
    clocks: Iterable[datetime], times: Times, texts: Mapping[str, Any]
) -> tuple[list[bool], str] | None:
    """Whether somebody was at home at these times, and how to say it."""
    homes, said = [], []
    for clock in clocks:
        home = next(
            (
                home
                for home, begin, end in times
                # Until the minute is over: both are said without seconds
                if begin.replace(second=0, microsecond=0) <= clock
                and (end is None or clock < end)
            ),
            None,
        )
        if home is None:
            return None
        if not homes or homes[-1] != home:
            said.append(
                texts["you_home" if home else "you_away"].format(time=f"{clock:%H:%M}")
            )
            homes.append(home)
    return (homes, " ".join(said)) if homes else None


async def async_was_home(
    hass: HomeAssistant,
    person: str,
    sentence: str,
    answers: Iterable[str],
    texts: Mapping[str, Any],
    words: Mapping[str, Any],
) -> str | None:
    """Answer "Was I at home then?". None if it is not asked, or not known."""
    if not _matches(texts, "was_i", sentence):
        return None
    clocks = _clocks(sentence, words)
    if not clocks:
        if _CLOCK.search(_digits(sentence)) or not _matches(texts, "then", sentence):
            return None
        clocks = _clocks(next(iter(answers), ""), words)
    if (found := _where(clocks, await async_times(hass, person), texts)) is None:
        return None
    homes, said = found
    if len(homes) > 1:
        return said
    asked_away = _matches(texts, "away", sentence)
    return texts["no" if homes[0] == asked_away else "yes"].format(text=said)


async def async_home_or_away(
    hass: HomeAssistant,
    person: str,
    question: str,
    answer: str,
    texts: Mapping[str, Any],
    words: Mapping[str, Any],
) -> str:
    """Add whether somebody was at home at the times of an answer, if asked."""
    if not _matches(texts, "home_or_away", question):
        return answer
    clocks = _clocks(answer, words)
    found = _where(clocks, await async_times(hass, person), texts) if clocks else None
    return f"{answer} {found[1]}" if found else answer


def updates(
    hass: HomeAssistant,
    sentence: str,
    excluded: Collection[str],
    texts: Mapping[str, Any],
) -> str | None:
    """Answer "Are there any updates?". None if it is not asked."""
    if not _matches(texts, "updates", sentence):
        return None
    if not (known := hass.states.async_all("update")):
        return None
    found = [
        " ".join(
            str(part)
            for part in (
                state.attributes.get("title") or state.name,
                state.attributes.get("latest_version"),
            )
            if part
        )
        for state in known
        if state.state == STATE_ON and state.entity_id not in excluded
    ]
    if not found:
        return texts["up_to_date"]
    names = ", ".join(sorted(found)[:_MOST])
    if (more := len(found) - _MOST) > 0:
        names += texts["and_more"].format(count=more)
    key = "one_update" if len(found) == 1 else "many_updates"
    return texts[key].format(count=len(found), names=names)
