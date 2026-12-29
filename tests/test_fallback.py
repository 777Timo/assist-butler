"""Passing on what Home Assistant does not understand."""

from homeassistant.components import conversation
from homeassistant.core import Context
from homeassistant.helpers import intent
import pytest

from custom_components.assist_butler.chatter import for_agent

from .pages import open_page

AGENT = "conversation.assist_butler"
OTHER = "test_agent"


class FakeAgent(conversation.AbstractConversationAgent):
    """Repeats what it hears."""

    supported_languages = "*"

    def __init__(self, hass):
        """Set up the agent."""
        self.hass = hass
        self.heard = []
        self.ask_back = False
        self.error = None
        self.hand_back = False

    async def async_process(self, user_input):
        """Answer a sentence."""
        self.heard.append(user_input.text)
        if self.error:
            raise self.error
        if self.hand_back:
            return await conversation.async_converse(
                self.hass, user_input.text, None, user_input.context, agent_id=AGENT
            )
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(f"heard {user_input.text}")
        response.async_set_speech_slots({"extra": 1})
        return conversation.ConversationResult(
            response, user_input.conversation_id, continue_conversation=self.ask_back
        )


@pytest.fixture
def agent(home):
    """Register another agent."""
    fake = FakeAgent(home)
    conversation.agent_manager.get_agent_manager(home).async_set_agent(OTHER, fake)
    return fake


# Somebody speaks. Without one, it is typed in a chat window
SATELLITE = "assist_satellite.test"


async def say(hass, text, conversation_id=None, satellite_id=SATELLITE):
    """Say something, return the result."""
    return await conversation.async_converse(
        hass,
        text,
        conversation_id,
        Context(),
        language="en",
        agent_id=AGENT,
        satellite_id=satellite_id,
    )


def spoken(result):
    """Return the text of a result."""
    return result.response.speech["plain"]["speech"]


async def test_order(home, setup_butler, agent, light_on):
    """Commands stay here, chatter goes nowhere, the rest is passed on."""
    await setup_butler(fallback_agent=OTHER, responses={"light_on": ["Hi"]})
    assert spoken(await say(home, "turn on Lamp")) == "Hi"
    assert spoken(await say(home, "yeah, right")) == ""
    assert agent.heard == []
    result = await say(home, "who was Mozart")
    assert spoken(result) == "heard who was Mozart"
    assert agent.heard == ["who was Mozart"]
    assert result.response.speech_slots == {"extra": 1, "assist_butler": "agent"}


async def test_no_guessing(home, setup_butler, agent, light_on):
    """A command for an unknown area is for the agent, not an error."""
    await setup_butler(fallback_agent=OTHER)
    text = "turn on the lights in the garden"
    assert spoken(await say(home, text)) == f"heard {text}"
    assert not light_on


async def test_answer_to_a_question(home, setup_butler, agent):
    """After a question even "yes" is passed on, but only once."""
    await setup_butler(fallback_agent=OTHER)
    agent.ask_back = True
    first = await say(home, "make it cosy")
    assert first.continue_conversation
    agent.ask_back = False
    second = await say(home, "yes", first.conversation_id)
    assert spoken(second) == "heard yes"
    assert not second.continue_conversation
    assert spoken(await say(home, "yes", first.conversation_id)) == ""


async def test_agent_fails(home, setup_butler, agent):
    """A crash is admitted, not hidden."""
    agent.error = RuntimeError("broken")
    await setup_butler(fallback_agent=OTHER, style="neutral")
    assert spoken(await say(home, "who was Mozart")) == "That did not work."


async def test_agent_is_gone(home, setup_butler):
    """Commands still work when the agent was deleted."""
    await setup_butler(fallback_agent="conversation.gone", style="neutral")
    assert spoken(await say(home, "who was Mozart")) == "That did not work."


@pytest.mark.parametrize("picked", [AGENT, "conversation.home_assistant"])
async def test_pointless_agent_is_ignored(home, setup_butler, picked):
    """Asking ourselves or Home Assistant again leads nowhere."""
    await setup_butler(fallback_agent=picked)
    assert spoken(await say(home, "who was Mozart")) == ""


async def test_agent_hands_back(home, setup_butler, agent):
    """An agent that asks us in turn does not start an endless loop."""
    agent.hand_back = True
    await setup_butler(fallback_agent=OTHER)
    assert spoken(await say(home, "who was Mozart")) == ""
    assert agent.heard == ["who was Mozart"]


async def test_can_be_cleared(home, setup_butler, agent):
    """Clearing the field in the options removes the agent."""
    entry = await setup_butler(fallback_agent=OTHER)
    options = home.config_entries.options
    flow = await open_page(home, entry, "interpreter")
    await options.async_configure(
        flow["flow_id"], {"think_aloud": False, "advanced": {}}
    )
    await home.async_block_till_done()
    assert spoken(await say(home, "who was Mozart")) == ""
    assert agent.heard == []


@pytest.mark.parametrize(
    ("sentence", "request_"),
    [
        ("Ask Jeeves why the sky is blue", "why the sky is blue"),
        ("ask old jeeves: what is 2 + 2?", "what is 2 + 2?"),
        ("Ask Mr. X, please", None),
        ("Ask Jeeves", None),
        ("Did you ask Jeeves about it", None),
    ],
)
def test_ask_by_name(sentence, request_):
    """Only what comes after the name is passed on."""
    assert for_agent(sentence, ["ask"], ["Jeeves", " "]) == request_
    assert for_agent(sentence, ["ask"], []) is None


async def test_agent_is_asked_by_name(home, setup_butler):
    """Then nobody else is asked, not even Home Assistant."""
    fake = FakeAgent(home)
    conversation.agent_manager.get_agent_manager(home).async_set_agent(OTHER, fake)
    await setup_butler(fallback_agent=OTHER, agent_names=["Jeeves"])
    result = await say(home, "Ask Jeeves to turn on the lamp")
    assert spoken(result) == "heard to turn on the lamp"
    assert result.response.speech_slots["assist_butler"] == "agent"
