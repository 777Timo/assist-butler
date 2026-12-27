"""Listening once more after a sentence nobody understood."""

from homeassistant.setup import async_setup_component
import pytest

from .test_fallback import say
from .test_switching import add, exposed

AI = "ai_task.test"
UNCLEAR = {"kind": "unclear"}
MUMBLED = "play my favourite teapots from the attic"


async def test_only_once(home, setup_butler, ai):
    """The radio must not keep it listening forever."""
    ai.answers = [UNCLEAR] * 3
    await setup_butler(interpreter=AI, unrecognized="reply")
    first = await say(home, MUMBLED)
    assert first.response.speech["plain"]["speech"]
    assert first.continue_conversation
    second = await say(home, MUMBLED, first.conversation_id)
    assert second.response.speech["plain"]["speech"]
    assert not second.continue_conversation
    # Woken up again, it starts from the beginning
    third = await say(home, MUMBLED, first.conversation_id)
    assert third.continue_conversation


async def test_second_try_works(home, setup_butler, ai, light_on):
    """The repeated sentence is a normal command."""
    ai.answers = [UNCLEAR]
    await setup_butler(interpreter=AI, unrecognized="reply")
    first = await say(home, MUMBLED)
    second = await say(home, "turn on the lamp", first.conversation_id)
    assert len(light_on) == 1
    assert not second.continue_conversation


@pytest.mark.parametrize(
    ("options", "answer"),
    [({}, UNCLEAR), ({"unrecognized": "reply"}, {"kind": "chatter"})],
)
async def test_silence_does_not_listen(home, setup_butler, ai, options, answer):
    """Neither if it stays silent, nor if nobody was talking to it."""
    ai.answers = [answer]
    await setup_butler(interpreter=AI, **options)
    result = await say(home, MUMBLED)
    assert result.response.speech["plain"]["speech"] == ""
    assert not result.continue_conversation


@pytest.mark.parametrize(
    ("declined", "offered"), [([], False), (["climate.car"], True)]
)
async def test_two_in_one_area(home, setup_butler, ai, declined, offered):
    """What must not be offered does not make the other one ambiguous."""
    assert await async_setup_component(home, "climate", {})
    await home.async_block_till_done()
    add(home, "climate.cooler", "Cooler", area="Garage")
    add(home, "climate.car", "Car", area="Garage")
    # The interpreter only knows areas with something in it
    add(home, "light.garage", "Garage lamp", area="Garage", exposed=True)
    ai.answers = [
        {
            "kind": "command",
            "commands": ["Set the temperature in the garage to 25 degrees"],
        }
    ]
    await setup_butler(
        interpreter=AI, style="neutral", suggest="switching", declined=declined
    )
    result = await say(home, "make it cosy where the car lives")
    assert result.continue_conversation is offered
    assert ("Cooler" in result.response.speech["plain"]["speech"]) is offered
    assert not exposed(home, "climate.cooler")
