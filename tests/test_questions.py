"""Answering open questions about the home."""

from homeassistant.components import conversation
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import questions
from custom_components.assist_butler.questions import (
    Fact,
    QuestionError,
    by_size,
    check,
    collect,
    explain_areas,
    invented,
    picked,
    picking,
    similar,
    tidy_numbers,
)
from custom_components.assist_butler.responses import load_languages

from .test_fallback import OTHER, FakeAgent, say, spoken

AI = "ai_task.translator"
LOCAL = "ai_task.local"
TEXTS = load_languages()["en"]["questions"]


@pytest.fixture
def agent(home):
    """Register an agent for general questions."""
    fake = FakeAgent(home)
    conversation.agent_manager.get_agent_manager(home).async_set_agent(OTHER, fake)
    return fake


@pytest.fixture
def ai(home):
    """Two AIs: one says what a sentence is, the other one answers."""

    class FakeAIs:
        def __init__(self):
            self.kinds = []
            self.local = []
            self.asked = {AI: [], LOCAL: []}

        async def answer(self, call):
            entity_id = call.data["entity_id"]
            self.asked[entity_id].append(call.data["instructions"])
            data = (self.kinds if entity_id == AI else self.local).pop(0)
            if isinstance(data, Exception):
                raise data
            return {"data": data}

    fake = FakeAIs()
    home.services.async_register(
        "ai_task", "generate_data", fake.answer, supports_response=SupportsResponse.ONLY
    )
    home.states.async_set(
        "sensor.car_range",
        "164.0",
        {"friendly_name": "Car_range", "unit_of_measurement": "km"},
    )
    home.states.async_set("sensor.secret", "42", {"friendly_name": "Secret"})
    return fake


OPTIONS = {
    "interpreter": AI,
    "home_ai": LOCAL,
    "home_entities": ["sensor.car_range"],
    "style": "neutral",
}
HOME = {"kind": "home"}


async def test_answer(home, setup_butler, ai):
    """Values only go to the AI that was picked for them."""
    turn_on = async_mock_service(home, "light", "turn_on")
    await setup_butler(**OPTIONS)
    ai.kinds = [HOME]
    ai.local = ["1, 2, 3, 4", "You can still go 164.0 km."]
    result = await say(home, "how far will the car get me")
    assert spoken(result) == "You can still go 164 km."
    assert result.response.speech_slots == {"assist_butler": "home_ai"}
    pick, answer = ai.asked[LOCAL]
    assert "Car range" in pick
    assert "164" not in pick
    assert "Car range: 164 km" in answer
    assert "164" not in ai.asked[AI][0]
    assert "Secret" not in pick
    assert not turn_on


async def test_only_offered_if_set_up(home, setup_butler, ai):
    """Without an AI for it the interpreter does not hear of such questions."""
    await setup_butler(interpreter=AI)
    ai.kinds = [{"kind": "unclear"}]
    await say(home, "how far will the car get me")
    assert "- home:" not in ai.asked[AI][0]


@pytest.mark.parametrize(
    "local",
    [
        ["1", "UNKNOWN"],
        ["1", "It costs 23.9 cents."],
        ["1", ""],
        ["1", {"no": "text"}],
        ["1", "word " * 100],
        ["1", HomeAssistantError("out of memory")],
    ],
)
async def test_no_certain_answer(home, setup_butler, ai, local):
    """Rather no answer than a wrong one."""
    await setup_butler(**OPTIONS)
    ai.kinds = [HOME]
    # Whatever is no answer is asked for once more
    ai.local = [*local, local[1]]
    result = await say(home, "how far will the car get me")
    assert spoken(result) == "I do not know that."
    assert not result.continue_conversation


async def test_picking_fails(home, setup_butler, ai):
    """Values that look like the question are enough."""
    await setup_butler(**OPTIONS)
    ai.kinds = [HOME]
    ai.local = [HomeAssistantError("oops"), "Another 164 km."]
    result = await say(home, "what range does it have")
    assert spoken(result) == "Another 164 km."


async def test_too_slow(home, setup_butler, monkeypatch):
    """Nobody waits forever."""

    async def answer(call):
        if call.data["entity_id"] == AI:
            return {"data": HOME}
        return await home.loop.create_future()

    home.services.async_register(
        "ai_task", "generate_data", answer, supports_response=SupportsResponse.ONLY
    )
    monkeypatch.setattr(questions, "TIMEOUT", 0.01)
    await setup_butler(**OPTIONS)
    assert spoken(await say(home, "is the lamp fine")) == "I do not know that."


async def offered(home, setup_butler, ai):
    """Get to the point where the butler offers to ask the agent."""
    await setup_butler(**OPTIONS, fallback_agent=OTHER)
    ai.kinds = [HOME]
    ai.local = ["0", "UNKNOWN"]
    result = await say(home, "what does the car weigh")
    assert spoken(result).endswith("Shall I ask the AI?")
    assert result.continue_conversation
    return result.conversation_id


@pytest.mark.parametrize("yes", ["Yes.", "Yes, please", "okay"])
async def test_offer_accepted(home, setup_butler, ai, agent, yes):
    """The agent gets the question, not the yes, and no values."""
    conversation_id = await offered(home, setup_butler, ai)
    assert agent.heard == []
    result = await say(home, yes, conversation_id)
    assert spoken(result) == "heard what does the car weigh"
    assert agent.heard == ["what does the car weigh"]
    assert result.response.speech_slots["assist_butler"] == "agent"


async def test_offer_declined(home, setup_butler, ai, agent):
    """No means silence."""
    conversation_id = await offered(home, setup_butler, ai)
    result = await say(home, "No, never mind", conversation_id)
    if ai.asked[AI][1:]:
        pytest.fail("a plain no does not need an AI")
    assert spoken(result) == ""
    assert agent.heard == []


async def test_offer_explained(home, setup_butler, ai, agent):
    """The person may also explain what they meant."""
    conversation_id = await offered(home, setup_butler, ai)
    ai.kinds = [HOME]
    ai.local = ["1", "Another 164 km."]
    result = await say(home, "I meant its range", conversation_id)
    assert spoken(result) == "Another 164 km."
    assert "what does the car weigh" in ai.asked[AI][1]
    assert agent.heard == []


async def test_collect(home):
    """Values as people read them, and only those that may be read."""
    home.states.async_set("weather.home", "sunny", {"temperature": 21.0})
    home.states.async_set("sensor.gone", "unavailable")
    soon = dt_util.now().replace(hour=22, minute=15)
    home.states.async_set(
        "sensor.next", soon.isoformat(), {"device_class": "timestamp"}
    )
    home.states.async_set("person.tim", "home", {"friendly_name": "Tim"})
    extra = ["weather.home", "sensor.gone", "sensor.next", "person.tim"]
    facts = [str(fact) for fact in collect(home, extra, TEXTS)]
    assert "Lamp (Kitchen): off" in [f.replace("Off", "off") for f in facts]
    assert any(f.startswith("next: today 22:15") for f in facts)
    assert any(f.startswith("Person Tim: ") for f in facts)
    assert any(f.endswith("temperature 21") for f in facts)
    assert not any("gone" in f for f in facts)


def test_areas_by_other_names(home):
    """Nicknames of areas and "here" are explained."""
    ar.async_get(home).async_create("Bathroom", aliases={"Washroom"})
    assert explain_areas(home, "Is it warm in the washroom?", None, "here") == (
        "Is it warm in the washroom? (Washroom = Bathroom)"
    )
    assert explain_areas(home, "Is it warm here?", "Attic", "here") == (
        "Is it warm here? (here = Attic)"
    )
    assert explain_areas(home, "Is it warm there?", "Attic", "here") == (
        "Is it warm there?"
    )


@pytest.mark.parametrize(
    ("answer", "wrong"),
    [
        ("It is 21 degrees.", False),
        ("It is 21.3 degrees.", False),
        ("It is 23 degrees.", True),
        ("Power is 26 cents.", False),
        ("Power is 26.2 cents.", False),
        ("Power is 23.9 cents.", True),
        ("At 22:15.", False),
        ("At 23:15.", True),
        ("2 windows are open.", False),
        ("7 windows are open.", True),
        ("No numbers at all.", False),
    ],
)
def test_invented(answer, wrong):
    """Every number has to come from somewhere."""
    facts = [
        Fact("Kitchen", "21.3 °C"),
        Fact("Price", "0.2617 EUR/kWh"),
        Fact("Start", "today 22:15"),
        Fact("Left", "open"),
        Fact("Right", "open"),
    ]
    assert invented(answer, facts) is wrong


def test_small_helpers():
    """Sorting, finding, splitting and writing numbers."""
    facts = [Fact("Kitchen", "19"), Fact("Terrace window", "closed"), Fact("Car", "30")]
    assert [f.label for f in by_size(facts)] == ["Car", "Kitchen", "Terrace window"]
    assert similar("is the terrace door closed", facts) == [1]
    assert picked([facts[2]], "terrace", facts, TEXTS) == [facts[2], facts[1]]
    door = Fact("Terrace door", "closed", "opening")
    blind = Fact("Terrace blind", "open", "cover")
    assert picked([], "is the terrace door shut", [door, blind], TEXTS) == [door]
    assert blind in picked([], "is the terrace blind up", [door, blind], TEXTS)
    many = [Fact(f"Something number {n}", "1") for n in range(1000)]
    parts = picking("q", many, TEXTS)
    assert len(parts) > 3
    assert all(len(part) < 6500 for part in parts)
    assert "1000: Something number 999" in parts[-1]
    comma = {**TEXTS, "decimal_comma": True}
    text = "21.0 °C, 0.2 kWh, 24.12.2026 at 22:15"
    assert tidy_numbers(text, comma) == "21 °C, 0,2 kWh, 24.12.2026 at 22:15"
    with pytest.raises(QuestionError):
        check("unknown", facts, TEXTS)


async def test_corrected_question(home, setup_butler, ai):
    """The local AI gets the question without recognition mistakes."""
    await setup_butler(**OPTIONS)
    ai.kinds = [{"kind": "home", "question": "How far will the car go?"}]
    ai.local = ["1, 2, 3, 4", "It can go 164 km."]
    assert spoken(await say(home, "how far will the cat go")) == "It can go 164 km."
    assert all("the car go?" in text for text in ai.asked[LOCAL])
    assert "the cat go" not in ai.asked[LOCAL][1]


@pytest.mark.parametrize(
    ("style", "rule"),
    [("casual", "Be casual"), ("butler", "Be formal"), ("neutral", "matter-of-fact")],
)
async def test_address(home, setup_butler, ai, style, rule):
    """Both AIs speak to people the way the chosen style does."""
    await setup_butler(**{**OPTIONS, "style": style})
    ai.kinds = [HOME]
    ai.local = ["1", "UNKNOWN"]
    await say(home, "how far will the car get me")
    assert rule in ai.asked[AI][0]
    assert rule in ai.asked[LOCAL][1]


async def test_picking_takes_too_long(home, setup_butler, monkeypatch):
    """A model that lists numbers forever does not use up all the time."""
    calls = []

    async def answer(call):
        if call.data["entity_id"] == AI:
            return {"data": HOME}
        calls.append(call)
        if len(calls) == 1:
            return await home.loop.create_future()
        return {"data": "It is off."}

    home.services.async_register(
        "ai_task", "generate_data", answer, supports_response=SupportsResponse.ONLY
    )
    monkeypatch.setattr(questions, "PICK_TIMEOUT", 0.01)
    await setup_butler(**OPTIONS)
    assert spoken(await say(home, "is the lamp fine")) == "It is off."


def test_topics():
    """People and temperatures are found whatever they are called."""
    facts = [
        Fact("Person Tim", "Home", "person"),
        Fact("Thermostat (Hall)", "heat, measured 16", "temperature"),
        Fact("Power", "900 W", "sensor"),
    ]
    assert picked([], "is anyone at home", facts, TEXTS) == [facts[0]]
    assert picked([], "which room is the coldest", facts, TEXTS) == [facts[1]]


def test_extremes():
    """Comparing is not left to the AI."""
    rooms = [
        Fact(name, f"heat, measured {value}, set to 30", "temperature")
        for name, value in (("Hall", 16), ("Attic", 21), ("Cellar", 16))
    ]
    warmest, coldest = questions.extremes(rooms, TEXTS)
    assert warmest.startswith("Warmest: Attic")
    assert "Hall" in coldest
    assert "Cellar" in coldest
    assert "Attic" not in coldest
    assert questions.extremes(rooms[:2], TEXTS) == []
    thermostats = [Fact(f"Room {n}", f"measured {n}", "climate") for n in (18, 19, 20)]
    warmest, coldest = questions.extremes([*rooms, *thermostats], TEXTS)
    assert warmest.startswith("Warmest: Room 20")
    assert coldest.startswith("Coldest: Room 18")


def test_no_idea_in_other_words():
    """Saying so in a sentence is still no answer."""
    with pytest.raises(QuestionError):
        check("I don't know how full it is.", [], TEXTS)


async def test_topic_needs_no_picking(home, setup_butler, ai):
    """If the topic says which values it takes, the AI is asked only once."""
    home.states.async_set("person.tim", "home", {"friendly_name": "Tim"})
    await setup_butler(**{**OPTIONS, "home_entities": ["person.tim"]})
    ai.kinds = [HOME]
    ai.local = ["Tim is at home."]
    assert spoken(await say(home, "is anyone at home")) == "Tim is at home."
    assert len(ai.asked[LOCAL]) == 1
    assert "Person Tim: " in ai.asked[LOCAL][0]
