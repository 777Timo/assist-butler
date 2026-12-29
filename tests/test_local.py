"""What the AI in the home does before the interpreter is asked."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import local
from custom_components.assist_butler.learning import Learned
from custom_components.assist_butler.questions import TooSlowError, tidy_numbers
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_learning import device, handled_by, say  # noqa: F401

AI = "ai_task.translator"
LOCAL = "ai_task.local"
PACKS = load_languages()
OPTIONS = {
    "interpreter": AI,
    "home_ai": LOCAL,
    "home_ai_first": True,
    "learn": True,
    "style": "neutral",
}
ON = {"kind": "command", "commands": ["Turn on the lights in the kitchen"]}
COMMAND = {"kind": "command", "when": "now"}
HOME = {"kind": "home", "when": "now"}
CHATTER = {"kind": "chatter", "when": "now"}


@pytest.fixture
def bedroom(home):
    """Another room with a light."""
    area = ar.async_get(home).async_create("Bedroom")
    entry = er.async_get(home).async_get_or_create(
        "light", "test", "bed", suggested_object_id="bed"
    )
    er.async_get(home).async_update_entity(
        entry.entity_id, area_id=area.id, name="Bed light"
    )
    home.states.async_set(entry.entity_id, "off", {"friendly_name": "Bed light"})
    async_expose_entity(home, "conversation", entry.entity_id, True)
    return area


@pytest.fixture
def ais(home):
    """An AI in the home and one outside, with the answers in a list."""

    class FakeAIs:
        def __init__(self):
            self.answers = {AI: [], LOCAL: []}
            self.asked = {AI: [], LOCAL: []}

        async def answer(self, call):
            entity_id = call.data["entity_id"]
            following = self.answers[entity_id][:1]
            if "about" in call.data.get("structure", {}) and not (
                following and isinstance(following[0], dict) and "about" in following[0]
            ):
                # Only a few tests are about small talk
                return {"data": {"about": "other"}}
            self.asked[entity_id].append(call.data["instructions"])
            data = self.answers[entity_id].pop(0)
            if isinstance(data, Exception):
                raise data
            return {"data": data}

    fake = FakeAIs()
    home.services.async_register(
        "ai_task", "generate_data", fake.answer, supports_response=SupportsResponse.ONLY
    )
    return fake


def learned(sentence, command, area="Kitchen", language="en"):
    """A sentence that was understood once."""
    return Learned(sentence, area, language, [command], 1)


LIGHT = learned("kitchen lamb on", "Turn on the lights in the kitchen")
BLIND = learned("open the blends", "Open the blinds in the kitchen")
DIM = learned("lights at 50 percent", "Set the brightness in the kitchen to 50 percent")


@pytest.mark.parametrize(
    ("sentence", "item", "expected"),
    [
        ("Lamb in the kitchen on", LIGHT, "Turn on the lights in the kitchen"),
        # Direction, area and number are what was said now
        ("kitchen lamb off", LIGHT, "Turn off the lights in the kitchen"),
        ("bedroom lamb on", LIGHT, "Turn on the lights in the Bedroom"),
        ("bedroom lamb off", LIGHT, "Turn off the lights in the Bedroom"),
        ("close the blends", BLIND, "Close the blinds in the kitchen"),
        (
            "lights at 30 percent",
            DIM,
            "Set the brightness in the kitchen to 30 percent",
        ),
        # What is not certain
        ("kitchen lamb", LIGHT, None),
        ("kitchen lamb on and off", LIGHT, None),
        ("kitchen lamb on 50", LIGHT, None),
        ("kitchen and bedroom lamb on", LIGHT, None),
        ("kitchen coffeemaker lamb on", LIGHT, None),
        ("kitchen on", LIGHT, None),
        ("too bright kitchen lamb on", LIGHT, None),
        ("lights at percent", DIM, None),
        ("open the door", BLIND, None),
    ],
)
async def test_adapt(home, bedroom, sentence, item, expected):
    """Only what was really said is changed."""
    assert local.adapt(home, PACKS["en"], sentence, "Kitchen", item) == expected


async def test_adapt_elsewhere(home, bedroom):
    """What was learned in one room without naming it says nothing about another."""
    pack = PACKS["en"]
    assert local.adapt(home, pack, "open the blends", "Bedroom", BLIND) is None
    many = Learned("both", "Kitchen", "en", ["Turn on", "Turn off"], 2)
    assert local.adapt(home, pack, "both", "Kitchen", many) is None


async def test_adapt_other_station(home):
    """Another station is another wish."""
    item = learned("spüll nordfunk", "Spiele Nordfunk", language="de")
    pack = PACKS["de"]
    assert local.adapt(home, pack, "spüll nordfunk", "Kitchen", item)
    assert local.adapt(home, pack, "spüll südwelle", "Kitchen", item) is None


async def test_question_stays_at_home(home, setup_butler, ais):
    """The AI outside does not hear of a question about the home."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, "1", "The blind is closed."]
    result = await say(home, "Did somebody shut the blind today or not?")
    assert spoken(result) == "The blind is closed."
    assert handled_by(result) == "home_ai"
    assert not ais.asked[AI]


async def test_question_without_an_answer(home, setup_butler, ais):
    """The other AI may understand it, but nobody answers the same thing twice."""
    await setup_butler(**OPTIONS)
    sentence = "Did somebody shut the blind today or not?"
    ais.answers[LOCAL] = [HOME, "1", "UNKNOWN"]
    ais.answers[AI] = [{"kind": "home", "question": sentence, "when": "now"}]
    assert spoken(await say(home, sentence)) == "I do not know that."
    assert (len(ais.asked[LOCAL]), len(ais.asked[AI])) == (3, 1)


async def test_too_slow(home, setup_butler, ais, monkeypatch):
    """Nobody waits twice for the same AI, even for another wording."""

    async def slow(*_, **__):
        asked.append(1)
        raise TooSlowError("no answer in time")

    asked = []
    monkeypatch.setattr(
        "custom_components.assist_butler.conversation.async_answer", slow
    )
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME]
    ais.answers[AI] = [{"kind": "home", "question": "Is the blind shut now?"}]
    result = await say(home, "Did somebody shut the blind today or not?")
    assert spoken(result) == "I do not know that."
    assert len(asked) == 1


async def test_similar_command(home, setup_butler, ais, light_on, bedroom):
    """Once understood, others like it need no AI outside."""
    off = async_mock_service(home, "light", "turn_off")
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [COMMAND]
    ais.answers[AI] = [ON]
    assert handled_by(await say(home, "kitchen lamb on")) == "interpreter"
    ais.answers[LOCAL] = [COMMAND, {"number": 1}, COMMAND, {"number": 1.0}]
    result = await say(home, "kitchen lamb off")
    assert handled_by(result) == "learned"
    assert result.response.speech_slots["assist_butler_local"]
    await say(home, "bedroom lamb off")
    assert [call.data["entity_id"] for call in off] == [["light.lamp"], ["light.bed"]]
    assert (len(ais.asked[AI]), len(light_on)) == (1, 1)


@pytest.mark.parametrize(
    "answers",
    [
        [HomeAssistantError("out of memory")],
        [{"kind": "nonsense"}],
        [CHATTER],
        [COMMAND, {"number": 0}],
        [COMMAND, {"number": 7}],
        [COMMAND, {"number": "x"}],
        [COMMAND, HomeAssistantError("out of memory")],
    ],
)
async def test_whatever_is_not_certain(home, setup_butler, ais, light_on, answers):
    """Then the interpreter is asked as before."""
    entry = await setup_butler(**OPTIONS)
    entry.runtime_data.memory.learn(LIGHT.key, LIGHT.commands, None)
    ais.answers[LOCAL] = answers
    ais.answers[AI] = [ON]
    assert handled_by(await say(home, "kitchen lamb of")) == "interpreter"
    assert len(light_on) == 1


async def test_no_such_thing_there(home, setup_butler, ais, light_on):
    """A room without a light is not worth a try."""
    entry = await setup_butler(**OPTIONS)
    ar.async_get(home).async_create("Attic")
    entry.runtime_data.memory.learn(LIGHT.key, LIGHT.commands, None)
    ais.answers[LOCAL] = [COMMAND, {"number": 1}]
    ais.answers[AI] = [{"kind": "unclear"}]
    await say(home, "attic lamb on")
    assert not light_on
    assert len(ais.asked[AI]) == 1


async def test_objection(home, setup_butler, ais, light_on, device):  # noqa: F811
    """Whoever says "wrong" is not misunderstood the same way again."""
    entry = await setup_butler(**OPTIONS)
    here = device("Kitchen")
    entry.runtime_data.memory.learn(LIGHT.key, LIGHT.commands, None)
    ais.answers[LOCAL] = [COMMAND, {"number": 1}]
    assert handled_by(await say(home, "lamb kitchen on", here)) == "learned"
    await say(home, "wrong", here)
    ais.answers[LOCAL] = [COMMAND, {"number": 1}]
    ais.answers[AI] = [{"kind": "unclear"}]
    await say(home, "lamb kitchen on", here)
    assert (len(ais.asked[AI]), len(light_on)) == (1, 1)


async def test_question_that_is_a_command(home, setup_butler, ais, light_on):
    """What was a command before is not answered as a question."""
    entry = await setup_butler(**OPTIONS)
    item = Learned("shall we see any light", "", "en", LIGHT.commands, 1)
    entry.runtime_data.memory.learn(item.key, item.commands, None)
    ais.answers[LOCAL] = [HOME, {"number": 1}]
    assert handled_by(await say(home, "Shall we see any light?")) == "learned"
    assert light_on


@pytest.mark.parametrize("change", [{"home_ai_first": False}, {"interpreter": LOCAL}])
async def test_not_first(home, setup_butler, ais, light_on, change):
    """Turned off, or there is only one AI anyway."""
    options = {**OPTIONS, **change}
    await setup_butler(**options)
    ais.answers[options["interpreter"]] = [ON]
    assert handled_by(await say(home, "kitchen lamb on")) == "interpreter"
    assert sum(map(len, ais.asked.values())) == 1


def test_languages():
    """Every language has the same texts, and a swap for every pair."""
    assert PACKS["de"]["local"].keys() == PACKS["en"]["local"].keys()
    for pack in PACKS.values():
        assert len(pack["local"]["swaps"]) == len(pack["local"]["opposites"])


def test_small_numbers():
    """A little is not nothing."""
    texts = PACKS["en"]["questions"]
    assert tidy_numbers("0.0307 kWh", texts) == "0.03 kWh"
    assert tidy_numbers("11.7320203781128 °C", texts) == "11.7 °C"


async def test_today_is_not_only_now(home, setup_butler, ais, monkeypatch):
    """What was today counts, even if the AI takes the question for one about now."""
    asked = []

    async def background(hass, entity_ids, texts, when=None, **_):
        asked.append(when)
        return {}

    monkeypatch.setattr(
        "custom_components.assist_butler.questions.async_background", background
    )
    await setup_butler(**OPTIONS)
    for question in (
        "What about the blind right now?",
        "Which was the lowest blind today?",
    ):
        ais.answers[LOCAL] = [HOME, "1", "The blind is shut."]
        await say(home, question)
    assert asked == ["now", None]
