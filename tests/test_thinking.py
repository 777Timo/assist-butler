"""Saying something while an AI is still working."""

import asyncio

from homeassistant.components import conversation
from homeassistant.core import Context, SupportsResponse
from homeassistant.helpers import chat_session, intent
import pytest

from custom_components.assist_butler import thinking
from custom_components.assist_butler.responses import load_languages

from .test_fallback import AGENT, OTHER, say, spoken

AI = "ai_task.test"
LOCAL = "ai_task.local"
STYLE = load_languages()["en"]["styles"]["casual"]
OPTIONS = {
    "interpreter": AI,
    "home_ai": LOCAL,
    "fallback_agent": OTHER,
    "think_aloud": True,
}


@pytest.fixture(autouse=True)
def _no_delay(monkeypatch):
    monkeypatch.setattr(thinking, "DELAY", 0.01)


async def listen(hass, text, user=None):
    """Say something to a satellite. Returns the result and what it would play."""
    heard = []

    def listener(chat_log, delta):
        if delta.get("content"):
            heard.append(delta["content"])

    user_input = conversation.ConversationInput(
        text=text,
        context=Context(user_id=user),
        conversation_id=None,
        device_id=None,
        satellite_id=None,
        language="en",
        agent_id=AGENT,
    )
    with (
        chat_session.async_get_chat_session(
            hass, None, context=user_input.context
        ) as session,
        conversation.async_get_chat_log(
            hass, session, user_input, chat_log_delta_listener=listener
        ) as chat_log,
    ):
        result = await conversation.async_converse(
            hass,
            text,
            session.conversation_id,
            user_input.context,
            "en",
            agent_id=AGENT,
        )
        assert chat_log.delta_listener is listener
        # Nothing of it ends up in what an AI gets to see later
        assert not any(
            t in str(c) for c in chat_log.content for t in STYLE["thinking_home"]
        )
    return result, heard


@pytest.fixture
def ai(home):
    """Two AIs, of which the local one is slow."""

    class FakeAI:
        pause = 0.05

        def __init__(self):
            self.kind = {"kind": "home", "question": "How warm is the kitchen?"}

        async def answer(self, call):
            if call.data["entity_id"] == AI:
                return {"data": self.kind}
            await asyncio.sleep(self.pause)
            return {"data": "1" if not hasattr(self, "picked") else "It is warm."}

    fake = FakeAI()
    home.services.async_register(
        "ai_task", "generate_data", fake.answer, supports_response=SupportsResponse.ONLY
    )
    return fake


class SlowAgent(conversation.AbstractConversationAgent):
    """Takes its time, and may write its answer bit by bit."""

    supported_languages = "*"
    pause = 0.05
    streams = False
    error = None

    def __init__(self, hass):
        """Set up the agent."""
        self.hass = hass

    async def async_process(self, user_input):
        """Answer a sentence."""
        if self.streams:
            log = conversation.chat_log.current_chat_log.get()
            log.delta_listener(log, {"role": "assistant"})
            log.delta_listener(log, {"content": "Because "})
        await asyncio.sleep(self.pause)
        if self.error:
            raise self.error
        if self.streams:
            log.delta_listener(log, {"content": "of physics."})
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech("Because of physics.")
        return conversation.ConversationResult(response, user_input.conversation_id)


@pytest.fixture
def agent(home):
    """Register a slow agent."""
    fake = SlowAgent(home)
    conversation.agent_manager.get_agent_manager(home).async_set_agent(OTHER, fake)
    return fake


async def test_agent(home, setup_butler, ai, agent):
    """First something to bridge the silence, then the answer."""
    ai.kind = {"kind": "knowledge"}
    await setup_butler(**OPTIONS)
    result, heard = await listen(home, "why is the sky blue")
    assert spoken(result) == "Because of physics."
    assert len(heard) == 2
    assert heard[0].strip() in STYLE["thinking_agent"]
    # Enough for Assist to start early, and spoken without waiting for more
    assert len(heard[0]) > 60
    assert "\n\n" in heard[0]
    assert heard[1] == "Because of physics."


async def test_agent_that_streams(home, setup_butler, ai, agent):
    """Whoever is already talking needs no help, and is not repeated."""
    ai.kind = {"kind": "knowledge"}
    agent.streams = True
    await setup_butler(**OPTIONS)
    _, heard = await listen(home, "why is the sky blue")
    assert heard == ["Because ", "of physics."]


async def test_agent_fails(home, setup_butler, ai, agent):
    """The apology is spoken, too."""
    ai.kind = {"kind": "knowledge"}
    agent.error = RuntimeError
    await setup_butler(**OPTIONS)
    result, heard = await listen(home, "why is the sky blue")
    assert len(heard) == 2
    assert heard[1] == spoken(result) in STYLE["failed"]


async def test_home(home, setup_butler, ai, agent):
    """Questions about the home have texts of their own."""
    await setup_butler(**OPTIONS)
    result, heard = await listen(home, "how warm is it over there")
    assert heard[0].strip() in STYLE["thinking_home"]
    assert heard[1:] == [spoken(result)]


async def test_fast(home, setup_butler, ai, agent, monkeypatch):
    """No bridge without a gap."""
    ai.kind = {"kind": "knowledge"}
    monkeypatch.setattr(thinking, "DELAY", 5)
    await setup_butler(**OPTIONS)
    assert (await listen(home, "why is the sky blue"))[1] == []


async def test_never_for_commands_or_chatter(
    home, setup_butler, ai, agent, light_on, monkeypatch
):
    """Neither what is done at once, nor what was not meant for us."""
    monkeypatch.setattr(thinking, "DELAY", 0)
    await setup_butler(**OPTIONS)
    assert (await listen(home, "turn on the lamp"))[1] == []
    assert light_on
    ai.kind = {"kind": "chatter"}
    assert (await listen(home, "dinner is ready now"))[1] == []


async def test_off_or_typed(home, setup_butler, ai, agent):
    """Only if wanted, and only if there is something to hear."""
    ai.kind = {"kind": "knowledge"}
    await setup_butler(**{**OPTIONS, "think_aloud": False})
    assert (await listen(home, "why is the sky blue"))[1] == []
    assert spoken(await say(home, "why is the sky blue")) == "Because of physics."


@pytest.mark.parametrize("language", ["de", "en"])
def test_texts(language):
    """Many, and short enough to bridge a gap instead of being one."""
    for style, texts in load_languages()[language]["styles"].items():
        for occasion in ("thinking_home", "thinking_agent"):
            assert len(texts[occasion]) >= (12 if style == "casual" else 3)
            assert all(len(text) <= 60 for text in texts[occasion])


@pytest.mark.parametrize("streams", [False, True])
async def test_not_shown_twice(home, setup_butler, ai, agent, streams):
    """A chat window adds the final answer if it is not what was shown last."""
    home.states.async_set(
        "person.tom", "home", {"friendly_name": "Tom", "user_id": "tom1"}
    )
    ai.kind = {"kind": "knowledge"}
    agent.streams = streams
    entry = await setup_butler(**OPTIONS, name_share=100)
    result, heard = await listen(home, "why is the sky blue", user="tom1")
    if streams:
        assert "".join(heard).endswith(spoken(result))
        assert spoken(result) == "Because of physics."
    else:
        assert heard[-1] == spoken(result) == "Because of physics, Tom."
    # What an AI may read later does not have the name
    assert "Tom" not in str(entry.runtime_data.asked.__dict__)
