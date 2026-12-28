"""The agent, talking to the real Home Assistant agent."""

from homeassistant.components import conversation
from homeassistant.core import Context
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import async_mock_service

AGENT = "conversation.assist_butler"


async def say(hass, text, agent=AGENT, language="en"):
    """Say something, return the spoken text."""
    result = await conversation.async_converse(
        hass, text, None, Context(), language=language, agent_id=agent
    )
    return result.response.speech["plain"]["speech"]


async def test_command_gets_own_text(home, setup_butler, light_on):
    """A command is carried out and answered in our words."""
    await setup_butler(responses={"light_on": ["Shine, {name}!"]})
    assert await say(home, "turn on Lamp") == "Shine, Lamp!"
    assert len(light_on) == 1


async def test_command_can_be_silent(home, setup_butler, light_on):
    """A minus carries out the command without a word."""
    await setup_butler(responses={"light_on": ["-"]})
    assert await say(home, "turn on Lamp") == ""
    assert len(light_on) == 1


async def test_german(home, setup_butler, light_on):
    """Commands and texts work in German."""
    await setup_butler(style="neutral")
    assert await say(home, "Schalte Lamp ein", language="de") == "Licht ist an."
    assert len(light_on) == 1


async def test_all_lights(home, setup_butler):
    """Switching everything off gets its own text."""
    async_mock_service(home, "light", "turn_off")
    await setup_butler(style="neutral")
    home.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    assert await say(home, "turn off all the lights") == "All lights are off."
    assert await say(home, "turn off the lights in the kitchen") == "The light is off."


async def test_cover_is_not_a_light(home, setup_butler):
    """Covers use the same intent as lights but get their own text."""
    calls = async_mock_service(home, "cover", "open_cover")
    await setup_butler(style="neutral")
    assert await say(home, "open Blind") == "Opening."
    assert len(calls) == 1


async def test_lock_keeps_original_text(home, setup_butler):
    """Turning on a lock locks it: never answer that with "turned on"."""
    async_mock_service(home, "lock", "lock")
    await setup_butler(responses={"device_on": ["WRONG"], "light_on": ["WRONG"]})
    assert "WRONG" not in await say(home, "lock Front door")


async def test_question_keeps_answer(home, setup_butler):
    """Answers to questions carry information and stay as they are."""
    await setup_butler()
    expected = await say(home, "is Lamp on?", conversation.HOME_ASSISTANT_AGENT)
    assert expected
    assert await say(home, "is Lamp on?") == expected


async def test_failure_is_not_success(home, setup_butler):
    """If the command fails, no cheerful text."""

    async def fail(call):
        raise ValueError("broken")

    home.services.async_register("light", "turn_on", fail)
    await setup_butler(responses={"light_on": ["Done!"]})
    assert await say(home, "turn on Lamp") != "Done!"


@pytest.mark.parametrize(
    ("options", "text", "spoken"),
    [
        ({}, "who was Mozart", False),
        ({"unrecognized": "reply"}, "who was Mozart", True),
        ({"unrecognized": "reply"}, "yeah, right", False),
        ({"unrecognized": "reply"}, "", False),
    ],
)
async def test_not_understood(home, setup_butler, options, text, spoken):
    """Silence by default; chatter is never answered."""
    await setup_butler(**options)
    assert bool(await say(home, text)) is spoken


async def test_helpful_error_is_kept(home, setup_butler):
    """Without an agent, Home Assistant explains what it could not find."""
    await setup_butler()
    assert "garden" in await say(home, "turn on the lights in the garden")


async def test_sentence_trigger_keeps_text(home, setup_butler):
    """Own automations answer in their own words, and run once."""
    calls = async_mock_service(home, "test", "ran")
    assert await async_setup_component(
        home,
        "automation",
        {
            "automation": {
                "trigger": {"platform": "conversation", "command": "party time"},
                "action": [
                    {"service": "test.ran"},
                    {"set_conversation_response": "Let's go"},
                ],
            }
        },
    )
    await home.async_block_till_done()
    await setup_butler()
    assert await say(home, "party time") == "Let's go"
    assert len(calls) == 1


async def test_no_endless_loop(home, setup_butler):
    """An automation may hand its sentence back to us."""
    assert await async_setup_component(
        home,
        "automation",
        {
            "automation": {
                "trigger": {"platform": "conversation", "command": "ask {rest}"},
                "action": [
                    {
                        "service": "conversation.process",
                        "data": {
                            "text": "{{ trigger.sentence }}",
                            "agent_id": AGENT,
                        },
                        "response_variable": "r",
                    },
                    {
                        "set_conversation_response": "back:{{ r.response.speech.plain.speech }}"
                    },
                ],
            }
        },
    )
    await home.async_block_till_done()
    await setup_butler()
    assert await say(home, "ask something odd") == "back:"
