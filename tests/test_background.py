"""What is known besides the state: since when, before that, and what next."""

from datetime import timedelta

from homeassistant.core import Context, State, SupportsResponse
from homeassistant.helpers import intent
from homeassistant.util import dt as dt_util
import pytest

from custom_components.assist_butler import background
from custom_components.assist_butler.background import (
    FUTURE,
    NOW,
    PAST,
    ago,
    async_background,
    runs,
)
from custom_components.assist_butler.questions import (
    Fact,
    QuestionError,
    async_answer,
    similar,
    timely,
)
from custom_components.assist_butler.responses import load_languages

from .test_fallback import say, spoken
from .test_questions import AI, LOCAL, OPTIONS, ai  # noqa: F401

TEXTS = load_languages()["en"]["questions"]
# Monday
TODAY = "2026-12-28 19:00:00+00:00"


def at(entity_id, state, hours):
    """A state that began some hours ago."""
    when = dt_util.utcnow() - timedelta(hours=hours)
    return State(entity_id, state, last_changed=when, last_updated=when)


@pytest.fixture
def past(hass, monkeypatch, freezer):
    """Pretend that something was recorded."""
    freezer.move_to(TODAY)
    hass.config.components.add("recorder")
    rows = {}

    class Instance:
        async def async_add_executor_job(self, job, *args):
            return job(*args)

    monkeypatch.setattr(
        "homeassistant.components.recorder.get_instance", lambda _: Instance()
    )
    monkeypatch.setattr(
        "homeassistant.components.recorder.history.state_changes_during_period",
        lambda hass, start, end, entity_id, **_: {entity_id: rows.get(entity_id, [])},
    )

    def record(entity_id, *states):
        rows[entity_id] = [at(entity_id, *state) for state in states]
        last = rows[entity_id][-1]
        hass.states.async_set_internal(
            entity_id, last.state, {}, False, None, None, last.last_changed.timestamp()
        )

    return record


async def test_person(hass, past):
    """When somebody came, and whether they have been away."""
    past("person.tom", ("home", 60), ("not_home", 9), ("home", 6))
    lines = (await async_background(hass, ["person.tom"], TEXTS, PAST))["person.tom"]
    text = "\n".join(lines)
    since = background.moment(
        dt_util.utcnow() - timedelta(hours=6), dt_util.now(), TEXTS
    )
    assert since in text
    assert TEXTS["people"]["not_home"] in lines[0]
    assert TEXTS["people"]["not_home"] not in lines[-1]


async def test_yesterday_only(hass, past):
    """Asked about yesterday, today would only confuse."""
    past("person.tom", ("home", 60), ("not_home", 9), ("home", 6))
    found = await async_background(hass, ["person.tom"], TEXTS, PAST, days=(1,))
    assert len(found["person.tom"]) == 1
    assert TEXTS["people"]["not_home"] not in found["person.tom"][0]


async def test_yesterday_has_times(hass, past):
    """Otherwise a small model answers with the time it is now."""
    past("person.tom", ("home", 60), ("not_home", 31), ("home", 28))
    found = await async_background(hass, ["person.tom"], TEXTS, PAST, days=(1,))
    line = found["person.tom"][0]
    for hours in (31, 28):
        when = dt_util.as_local(dt_util.utcnow() - timedelta(hours=hours))
        assert f"{when:%H:%M}" in line
    assert line.index("left home") < line.index("came home")


async def test_often_yesterday(hass, past):
    """Nobody wants to hear them all."""
    changes = [("on" if n % 2 else "off", 34 - n) for n in range(12)]
    past("binary_sensor.door", ("off", 90), *changes, ("off", 2))
    found = await async_background(hass, ["binary_sensor.door"], TEXTS, PAST, days=(1,))
    line = found["binary_sensor.door"][0]
    first, last = (
        f"{dt_util.as_local(dt_util.utcnow() - timedelta(hours=hours)):%H:%M}"
        for hours in (33, 23)
    )
    assert "6 times" in line
    assert line.index(first) < line.index(last)


async def test_not_the_time_of_now(home, past, setup_butler, ai):  # noqa: F811
    """It is always there, but never the answer about yesterday."""
    past("light.lamp", ("on", 60), ("off", 31), ("on", 28))
    home.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    now = f"{dt_util.now():%H:%M}"
    ai.local = ["1", *[f"The lamp came on at {now}."] * 9]
    with pytest.raises(QuestionError, match="made up"):
        await async_answer(
            home,
            LOCAL,
            pack=load_languages()["en"],
            question="When did the lamp come on yesterday?",
            extra=[],
            hints="",
            speaker_area=None,
            context=Context(),
            when=PAST,
        )


async def test_only_the_last_time(hass, past):
    """A small model mixes up times if there are several."""
    past(
        "input_select.scene",
        ("Off", 80),
        ("Movie", 7),
        ("Off", 5),
        ("Movie", 3),
        ("Off", 1),
    )
    found = await async_background(hass, ["input_select.scene"], TEXTS, PAST)
    assert sum("Movie" in line and "from" in line for line in found.popitem()[1]) == 1


async def test_only_what_was_asked_for(hass, past):
    """The past is no answer to a question about now or later."""
    past("person.tom", ("home", 60), ("not_home", 9), ("home", 6))
    for when in (NOW, FUTURE):
        found = await async_background(hass, ["person.tom"], TEXTS, when)
        assert found == {"person.tom": []}


def test_runs(freezer):
    """A restart changes nothing, a short opening counts."""
    freezer.move_to(TODAY)
    states = [
        at("person.tom", "home", 5),
        at("person.tom", "unavailable", 4),
        at("person.tom", "home", 3),
    ]
    assert [value for value, _ in runs(states)] == ["home"]
    second = 1 / 3600
    for entity_id, expected in (
        ("binary_sensor.door", ["off", "on", "off"]),
        ("climate.group", ["off"]),
    ):
        states = [
            at(entity_id, "off", 5),
            at(entity_id, "on", 1),
            at(entity_id, "off", 1 - second),
        ]
        assert [value for value, _ in runs(states)] == expected


def test_ago(freezer):
    """Models cannot work out how long something has been."""
    freezer.move_to(TODAY)
    now = dt_util.utcnow()
    assert ago(now - timedelta(minutes=1), now, TEXTS).startswith("1 ")
    assert "2" in ago(now - timedelta(hours=2), now, TEXTS)
    assert "4" in ago(now - timedelta(days=4), now, TEXTS)


async def test_forecast(hass, freezer):
    """The weather of the next days, from one service only."""
    freezer.move_to(TODAY)
    asked = []

    async def forecasts(call):
        asked.append(call.data["entity_id"])
        day = {"datetime": "2026-12-31T12:00:00+00:00", "condition": "rainy"}
        return {call.data["entity_id"]: {"forecast": [{**day, "temperature": 6.2}]}}

    hass.services.async_register(
        "weather",
        "get_forecasts",
        forecasts,
        supports_response=SupportsResponse.ONLY,
    )
    for name in ("one", "two"):
        hass.states.async_set(f"weather.{name}", "cloudy")
    found = await async_background(hass, ["weather.one", "weather.two"], TEXTS, FUTURE)
    assert asked == ["weather.one"]
    assert "31.12.2026" in found["weather.one"][0]
    assert "6.2" in found["weather.one"][0]


async def test_nothing_recorded(hass, past, monkeypatch):
    """A failure leaves the state as the answer."""

    def fail(*_, **__):
        raise ValueError

    monkeypatch.setattr(
        "homeassistant.components.recorder.history.state_changes_during_period", fail
    )
    past("person.tom", ("home", 5))
    assert await async_background(hass, ["person.tom"], TEXTS, PAST) == {
        "person.tom": []
    }


def test_timely():
    """A thermometer indoors knows neither the weather nor tomorrow."""
    room = Fact("Kitchen", "21 °C", "temperature")
    outside = Fact("Garden", "4 °C", "temperature")
    weather = Fact("Home", "rainy", "weather")
    facts = [room, outside, weather]
    question = "How warm was it outside yesterday"
    assert timely(question, facts, facts, TEXTS, PAST) == [outside, weather]
    assert timely(question, facts, facts, TEXTS, NOW) == facts
    question = "How cold will it be tonight"
    assert timely(question, [room], facts, TEXTS, FUTURE) == [weather]
    assert timely("How warm was the kitchen", [room], facts, TEXTS, PAST) == [room]


def test_person_before_their_room():
    """Whoever is asked for comes before everything named after them."""
    facts = [Fact(f"Lamp {n} office Tom", "off") for n in range(20)]
    facts.append(Fact("Person Tom", "home", "person"))
    assert similar("When did Tom come home", facts)[0] == 20


@pytest.mark.parametrize("kind", ["chatter", "unclear"])
async def test_question_about_home_is_answered(home, setup_butler, ai, kind):  # noqa: F811
    """Rather look it up in vain than not to answer at all."""
    await setup_butler(**OPTIONS)
    ai.kinds = [{"kind": kind}]
    ai.local = ["1", "It is 164 km."]
    assert spoken(await say(home, "Does the car have range?")) == "It is 164 km."
    ai.kinds = [{"kind": kind}]
    ai.local = ["1", "UNKNOWN"]
    assert spoken(await say(home, "Does the car have range?")) == "I do not know that."


@pytest.mark.parametrize(
    "sentence", ["Did you buy the milk?", "I like the car a lot today"]
)
async def test_people_among_themselves(home, setup_butler, ai, sentence):  # noqa: F811
    """What is not about the home, or no question, stays between them."""
    await setup_butler(**OPTIONS)
    ai.kinds = [{"kind": "chatter"}]
    assert not spoken(await say(home, sentence))
    assert not ai.asked[LOCAL]
    assert len(ai.asked[AI]) == 1


async def test_nothing_known_about_the_past(home, setup_butler, ai):  # noqa: F811
    """What is only known about now is no answer about yesterday."""
    await setup_butler(**OPTIONS)
    ai.kinds = [{"kind": "home", "when": "past"}]
    ai.local = ["1", "It was 164 km."]
    result = await say(home, "what range did the car have yesterday")
    assert spoken(result) == "I do not know that."


@pytest.mark.parametrize(
    ("sentence", "attributes", "expected"),
    [
        ("What is the heating set to", {"temperature": 21}, "21"),
        ("What is the heating set to", {}, "19.5"),
        ("How warm is it", {"temperature": 21}, "19.5"),
    ],
)
async def test_set_or_measured(home, setup_butler, sentence, attributes, expected):
    """Home Assistant says what is measured even if asked what is set."""
    entry = await setup_butler(style="neutral")
    entity = home.data["conversation"].get_entity(
        next(e for e in home.states.async_entity_ids("conversation") if "butler" in e)
    )
    response = intent.IntentResponse(language="en")
    response.response_type = intent.IntentResponseType.QUERY_ANSWER
    response.async_set_speech("19.5 degrees")
    response.async_set_states(
        [State("climate.home", "heat", {"current_temperature": 19.5, **attributes})]
    )
    asked = type("Input", (), {"text": sentence, "language": "en"})()
    entity._tell_target(response, asked)
    assert expected in response.speech["plain"]["speech"]
    assert entry.runtime_data


def test_restart(freezer):
    """The fireplace was on all the time, and Tom was at home."""
    freezer.move_to(TODAY)
    minute = 1 / 60

    def fire(*states):
        return [at("binary_sensor.fireplace", *state) for state in states]

    start = dt_util.utcnow() - timedelta(hours=1)
    blip = fire(("off", 9), ("on", 3), ("off", 1), ("on", 1 - minute))
    assert [value for value, _ in runs(blip)] == ["on", "off", "on", "off"]
    seen = runs(blip, [start])
    assert [value for value, _ in seen] == ["on", "off"]
    assert seen[0][1] == blip[1].last_changed
    # It went out, or it was at some other time
    out = fire(("on", 3), ("off", 1), ("on", 1 - 5 * minute))
    assert len(runs(out, [start])) == 3
    assert len(runs(blip, [start - timedelta(hours=1)])) == 4
    # The latest state is never left out
    assert runs(blip[:3], [start])[0][0] == "off"


async def test_starts(hass, monkeypatch):
    """Without a recorder, or if it is of no help, there is still an answer."""
    assert await background.async_starts(hass) == []
    hass.config.components.add("recorder")

    class Instance:
        async def async_add_executor_job(self, job, *args):
            raise ValueError

    monkeypatch.setattr(
        "homeassistant.components.recorder.get_instance", lambda _: Instance()
    )
    assert await background.async_starts(hass) == []
