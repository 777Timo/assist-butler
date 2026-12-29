"""Not claiming to have done what was done before."""

from homeassistant.components import conversation
from homeassistant.core import Context, State
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler.occasions import already

from .test_fallback import AGENT, spoken
from .test_interpreter import AI, command
from .test_learning import say
from .test_occasions import make

OFF = "Turn off the lights in the kitchen"
ON = "Turn on the lights in the kitchen"
OWN = {
    "light_on": ["Did it."],
    "light_off": ["Did it."],
    "light_already_on": ["Was on."],
    "light_already_off": ["Was off."],
}


@pytest.mark.parametrize(
    ("response", "states", "expected"),
    [
        (
            make("HassTurnOff", ["light.a"], area="x"),
            [("off", {})],
            "light_already_off",
        ),
        (make("HassTurnOff", ["light.a"]), [("off", {})], "light_already_off"),
        (make("HassTurnOff", ["light.a"]), [("unavailable", {})], None),
        (make("HassTurnOff", ["light.a"]), [("off", {"assumed_state": True})], None),
        (
            make("HassTurnOff", ["light.a", "light.b"]),
            [("off", {})] * 2,
            "light_already_off",
        ),
        (make("HassTurnOff", ["light.a", "light.b"]), [("off", {}), ("on", {})], None),
        (make("HassTurnOff", ["light.a"]), [], None),
        (make("HassTurnOn", ["media_player.a"]), [("playing", {})], "already_on"),
        (make("HassTurnOn", ["media_player.a"]), [("standby", {})], None),
        (make("HassTurnOn", ["scene.a"]), [("on", {})], None),
        (make("HassTurnOn", ["cover.a"]), [("open", {})], None),
        (make("HassTurnOn", ["cover.a"]), [("open", {"current_position": 40})], None),
        (
            make("HassTurnOn", ["cover.a"]),
            [("open", {"current_position": 100})],
            "already_open",
        ),
        (make("HassTurnOff", ["cover.a"]), [("closed", {})], "already_closed"),
        (make("HassTurnOff", ["cover.a"]), [("closing", {})], None),
        (
            make("HassSetPosition", ["cover.a"], position=40),
            [("open", {"current_position": 40})],
            "already_set",
        ),
        (
            make("HassSetPosition", ["cover.a"], position=40),
            [("open", {"current_position": 60})],
            None,
        ),
        (
            make("HassLightSet", ["light.a"], brightness=50),
            [("on", {"brightness": 128})],
            "already_set",
        ),
        (
            make("HassLightSet", ["light.a"], brightness=50),
            [("off", {"brightness": None})],
            None,
        ),
        (make("HassLightSet", ["light.a"], color="red"), [("on", {})], None),
        (
            make("HassClimateSetTemperature", ["climate.a"], temperature=21.0),
            [("heat", {"temperature": 21})],
            "already_set",
        ),
        (
            make("HassClimateSetTemperature", ["climate.a"], temperature=21),
            [("heat", {"temperature": 20})],
            None,
        ),
        (make("HassTurnOff", ["light.a"], ["light.b"]), [("off", {})], None),
    ],
)
def test_already(response, states, expected):
    """Only if everything was that way for certain."""
    ids = [target.id for target in response.success_results]
    before = {
        entity_id: State(entity_id, state, attributes)
        for entity_id, (state, attributes) in zip(ids, states, strict=False)
    }
    found = already(response, before)
    assert (found and found.key) == expected


async def test_says_so(home, setup_butler, light_on):
    """The state before the command counts, and the command is still sent."""
    await setup_butler(responses=OWN)
    assert spoken(await say(home, ON)) == "Did it."
    home.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    assert spoken(await say(home, ON)) == "Was on."
    assert len(light_on) == 2


async def test_with_an_ai(home, setup_butler, ai, light_on):
    """The same for commands of the AI; what was done matters more."""
    await setup_butler(interpreter=AI, responses={**OWN, "cover_open": ["Up."]})
    home.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    async_mock_service(home, "cover", "open_cover")
    home.states.async_set("cover.blind", "closed", {"device_class": "blind"})
    ai.answers = [command(ON), command(ON, "Open the blinds in the kitchen")]
    assert spoken(await say(home, "I cannot see a thing in here")) == "Was on."
    assert spoken(await say(home, "I want light from everywhere")) == "Up."


async def listening(home, answer, **options):
    """Ask for light that is on already, then answer the question."""
    home.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    first = await say(home, ON)
    assert spoken(first) == "It's on. Anything else?"
    assert first.continue_conversation
    return await conversation.async_converse(
        home,
        answer,
        first.conversation_id,
        Context(),
        language="en",
        agent_id=AGENT,
        satellite_id="assist_satellite.test",
    )


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("No", ""),
        ("No thanks", ""),
        ("And that is why the penguins never came back", ""),
        (OFF, "Did it."),
    ],
)
async def test_asks_what_else(home, setup_butler, answer, expected):
    """A question listens for the answer, but does not talk to the television."""
    async_mock_service(home, "light", "turn_on")
    async_mock_service(home, "light", "turn_off")
    question = {"light_already_on": ["It's on. Anything else?"]}
    await setup_butler(responses={**OWN, **question})
    result = await listening(home, answer)
    assert spoken(result) == expected
    assert not result.continue_conversation


async def test_asks_with_an_ai(home, setup_butler, ai, light_on):
    """The same if the AI had to help."""
    question = {"light_already_on": ["It's on. Anything else?"]}
    await setup_butler(interpreter=AI, responses={**OWN, **question})
    home.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    ai.answers = [command(ON)]
    result = await say(home, "I cannot see a thing in here")
    assert spoken(result) == "It's on. Anything else?"
    assert result.continue_conversation


async def test_no_question_no_listening(home, setup_butler, light_on):
    """Only a question waits for an answer."""
    await setup_butler(responses=OWN)
    home.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    assert not (await say(home, ON)).continue_conversation


@pytest.mark.parametrize("text", ["Which room?", "Party!"])
async def test_automation_asks(home, setup_butler, text):
    """What an automation answers is listened to in the same way."""
    assert await async_setup_component(
        home,
        "automation",
        {
            "automation": {
                "triggers": {"trigger": "conversation", "command": "party time"},
                "actions": {"set_conversation_response": text},
            }
        },
    )
    await setup_butler()
    result = await say(home, "party time")
    assert spoken(result) == text
    assert result.continue_conversation is text.endswith("?")


async def test_own_sentence_asks(home, setup_butler):
    """And so are the replies of own sentences."""
    phrases = [{"sentences": ["good night"], "replies": ["Lights off, too?"]}]
    await setup_butler(phrases=phrases)
    assert (await say(home, "good night")).continue_conversation
