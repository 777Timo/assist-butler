"""Asking back if a device was named, but the rest got lost."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
import pytest

from custom_components.assist_butler.readable import mentioned

from .test_fallback import say, spoken

AI = "ai_task.test"
CHATTER = {"kind": "chatter"}


@pytest.mark.parametrize("answer", ["On", "on, please", "Turn the lamp on"])
async def test_asked_and_answered(home, setup_butler, ai, light_on, answer):
    """The answer is put together with the device."""
    ai.answers = [CHATTER]
    await setup_butler(interpreter=AI)
    result = await say(home, "Lamp, Armin.")
    assert "Lamp" in spoken(result)
    assert result.continue_conversation
    assert not light_on
    result = await say(home, answer, conversation_id=result.conversation_id)
    assert len(light_on) == 1
    assert len(ai.asked) == 1
    assert not result.continue_conversation


async def test_never_mind(home, setup_butler, ai, light_on):
    """No is not a reason to go on."""
    ai.answers = [CHATTER]
    await setup_butler(interpreter=AI)
    result = await say(home, "Lamp Armin")
    result = await say(home, "No", conversation_id=result.conversation_id)
    assert spoken(result) == ""
    assert not result.continue_conversation
    assert not light_on
    assert len(ai.asked) == 1


async def test_other_answers_go_to_the_ai(home, setup_butler, ai):
    """It gets to know what was asked."""
    ai.answers = [{"kind": "unclear"}, {"kind": "impossible"}]
    await setup_butler(interpreter=AI)
    result = await say(home, "Lamp Armin")
    asked = spoken(result)
    await say(home, "make it dance", conversation_id=result.conversation_id)
    assert asked in ai.asked[1]


async def test_without_ai(home, setup_butler):
    """Then Home Assistant guesses and answers itself."""
    await setup_butler()
    result = await say(home, "Lamp Armin")
    assert result.response.speech_slots == {"assist_butler": "home_assistant"}


async def test_conversations_are_left_alone(home, setup_butler, ai):
    """Many words, no device, or one that has to do with security."""
    ai.answers = [CHATTER] * 3
    await setup_butler(interpreter=AI)
    for sentence in (
        "I bought that lamp in a little shop",
        "Hello Armin",
        "Front door Armin",
    ):
        result = await say(home, sentence)
        assert spoken(result) == ""
        assert not result.continue_conversation


async def test_mentioned(home):
    """Whole words only, and the longest name."""
    home.states.async_set("light.desk", "on", {"friendly_name": "Desk"})
    async_expose_entity(home, "conversation", "light.desk", False)
    assert mentioned(home, "the lamp") == "Lamp"
    assert mentioned(home, "lampshade") is None
    assert mentioned(home, "") is None
    assert mentioned(home, "Desk Armin") is None
