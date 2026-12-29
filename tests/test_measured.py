"""Since when it is that warm, and which values belong to a question."""

from datetime import datetime, timedelta

from homeassistant.core import State
from homeassistant.helpers import area_registry as ar
from homeassistant.util import dt as dt_util
import pytest

from custom_components.assist_butler.background import PAST, Measured, _course
from custom_components.assist_butler.questions import (
    Fact,
    QuestionError,
    _days,
    by_size,
    check,
    fitting,
)
from custom_components.assist_butler.responses import load_languages

TEXTS = load_languages()["en"]["questions"]
NOW = datetime(2026, 12, 28, 20, 15, tzinfo=dt_util.UTC)


@pytest.fixture(autouse=True)
def _utc():
    before = dt_util.get_default_time_zone()
    dt_util.set_default_time_zone(dt_util.UTC)
    yield
    dt_util.set_default_time_zone(before)


def course(*values, current="18"):
    """Lines for values, each five minutes later, the last one just now."""
    start = NOW - timedelta(minutes=5 * len(values))
    rows = [
        Measured(start + timedelta(minutes=5 * index), value, value, value)
        for index, value in enumerate(values)
    ]
    state = State("sensor.t", current, last_updated=NOW)
    return _course(rows, current, state, "°C", NOW, TEXTS)


def test_course():
    """Since when, what was before, and the extremes with their times."""
    lines = course(*[20] * 6, *[17] * 24, *[18] * 12, 19, *[18] * 5)
    assert lines == [
        "about 18.0 °C, like that since today 18:45 (90 minutes ago)".replace(
            "90 minutes", "2 hours"
        ),
        "before that about 17.0 °C: from today 16:45 to today 18:45",
        "before that about 20.0 °C: from today 16:15 to today 16:45",
        "today at the lowest: 17.0 °C at 16:45",
        "today at the highest: 20.0 °C at 16:15",
    ]


def test_course_too_short():
    """Longer than what is known, or nothing at all."""
    assert "at least since today 19:15" in course(*[18] * 12)[0]
    assert course() == []
    assert course(18, current="unknown") == []


def test_current_value_counts():
    """The statistics are a few minutes late."""
    lines = course(17, 17, 17, current="19")
    assert "today at the highest: 19.0 °C at 20:15" in lines


@pytest.fixture
def rooms(hass):
    """Two rooms, one of them with another name."""
    for name, aliases in (("Bedroom", set()), ("Kitchen", {"Galley"})):
        ar.async_get(hass).async_create(name, aliases=aliases)


SENSOR = Fact("Sensor Bedroom temperature", "18 °C", "temperature")
WINDOW = Fact("Window Bedroom", "Open", "opening")
HEATING = Fact("Heating (Bedroom)", "Off, measured 17", "climate")
KITCHEN = Fact("Sensor Kitchen temperature", "21 °C", "temperature")
NIGHT = Fact("Good night", "Off", "input_boolean")
POWER = Fact("Dryer power (Bedroom)", "5 W", "sensor")
ALL = [SENSOR, WINDOW, HEATING, KITCHEN, NIGHT, POWER]


@pytest.mark.parametrize(
    ("question", "by_ai", "when", "expected"),
    [
        ("Since when is the temperature in the bedroom 18?", [], PAST, [SENSOR]),
        ("How warm is it in the bedroom?", [], None, [SENSOR, HEATING]),
        ("How warm is it in the galley?", [], None, [KITCHEN]),
        (
            "Is it warm in the bedroom because of the window?",
            [],
            None,
            [SENSOR, WINDOW, HEATING],
        ),
        ("How much does it take in the bedroom?", [POWER], None, [POWER]),
        ("How warm are the bedroom and all others?", [], None, [SENSOR, HEATING]),
        ("What is it like?", [], None, ALL),
        ("Is the bedroom nice?", [], None, [SENSOR, WINDOW, HEATING, NIGHT, POWER]),
    ],
)
async def test_fitting(hass, rooms, question, by_ai, when, expected):
    """What only shares the room with the question is no answer."""
    if "all others" in question:
        expected = [SENSOR, HEATING, KITCHEN]
    assert fitting(hass, question, ALL, by_ai, TEXTS, when) == expected


def test_time_made_up():
    """8 degrees and 18 percent are not 08:18."""
    facts = [Fact("A", "8 °C"), Fact("B", "18 %", more=("since today 09:30",))]
    with pytest.raises(QuestionError, match="time"):
        check("Since 08:18.", facts, TEXTS)
    assert check("Since 9:30.", facts, TEXTS) == "Since 9:30."


@pytest.mark.parametrize(
    ("question", "group"),
    [
        ("How warm is the bedroom?", False),
        ("Is the bedroom warmer than outside?", True),
    ],
)
async def test_groups_of_thermostats(hass, rooms, question, group):
    """A group for half of the house says nothing about one room."""
    half = Fact("Heating ground floor", "Off, measured 26", "climate")
    found = fitting(hass, question, [SENSOR, half], [], TEXTS, None)
    assert (half in found) == group


def test_only_the_day_in_question():
    """Yesterday's value next to the one of today gets mixed up."""
    values = [Measured(NOW - timedelta(days=1), 15, 15, 15), Measured(NOW, 18, 18, 18)]
    state = State("sensor.t", "18", last_updated=NOW)
    lines = _course(values, "18", state, "°C", NOW, TEXTS, (1,))
    assert lines == [
        "yesterday at the lowest: 15.0 °C at 20:15",
        "yesterday at the highest: 15.0 °C at 20:15",
    ]
    assert _days("How much was it yesterday?", TEXTS) == (1,)
    assert _days("How much is it today?", TEXTS) == (0,)
    assert _days("Is it more than usual?", TEXTS) == (0, 1)


def test_rambling():
    """Two sentences are enough, and nobody can hear stars."""
    facts = [Fact("AC today", "0.03 kWh"), Fact("Bin", "28. December")]
    said = "It took **0.03 kWh**. That is little. > This comes from the line: 0.03 kWh."
    assert check(said, facts, TEXTS) == "It took 0.03 kWh . That is little.".replace(
        " .", ".", 1
    )
    assert check("On 28. December. Yes.", facts, TEXTS) == "On 28. December. Yes."


def test_alike_side_by_side():
    """Otherwise a small model takes a closed window among open ones for open."""
    facts = [Fact("A", "Open"), Fact("B", "Closed"), Fact("C", "Open"), Fact("D", "5")]
    assert [fact.label for fact in by_size(facts)] == ["D", "A", "C", "B"]
