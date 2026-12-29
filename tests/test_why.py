"""Asked why, the butler says how it is. Nobody recorded a reason."""

from homeassistant.components import conversation
from homeassistant.components.conversation import AssistantContent, async_get_chat_log
from homeassistant.core import Context
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.chat_session import async_get_chat_session
import pytest

from custom_components.assist_butler.questions import (
    Fact,
    QuestionError,
    _alike,
    _in_the_room,
    async_answer,
    check,
    contradicts,
    is_why,
    picking,
)
from custom_components.assist_butler.responses import load_languages

from .test_fallback import AGENT, OTHER, spoken
from .test_learning import device, handled_by, say  # noqa: F401
from .test_local import AI, HOME, LOCAL, OPTIONS, ais  # noqa: F401
from .test_questions import agent  # noqa: F401

PACKS = load_languages()
TEXTS = PACKS["en"]["questions"]
WHY = "Why is the blind shut?"
PLAIN = "Is the blind shut, and is it dark?"
MORE = "That is all I know about it. Shall I ask the AI?"


@pytest.mark.parametrize(
    ("language", "question", "expected"),
    [
        ("de", "Warum ist es in der Garage so hell?", True),
        ("de", "Und warum ist es so warm?", True),
        ("de", "Wie kann es denn dann jetzt hell sein?", True),
        ("de", "Weißt du, wann es warm wird?", False),
        ("de", "Wie warm ist es?", False),
        ("en", "Why is it that bright?", True),
        ("en", "How come it is cold?", True),
        ("en", "How cold is it?", False),
    ],
)
def test_is_why(language, question, expected):
    """Found by how a question begins."""
    assert is_why(question, PACKS[language]["questions"]) == expected


async def test_facts_and_an_offer(home, setup_butler, ais, agent):  # noqa: F811
    """How it is, and the agent for more. What was said can be followed up."""
    entry = await setup_butler(**OPTIONS, fallback_agent=OTHER)
    ais.answers[LOCAL] = [HOME, PLAIN, "1", "The blind is closed."]
    result = await say(home, WHY)
    assert spoken(result) == f"The blind is closed. {MORE}"
    assert result.continue_conversation
    assert WHY not in ais.asked[LOCAL][-1]
    assert PLAIN in ais.asked[LOCAL][-1]
    latest = entry.runtime_data.asked.latest(result.conversation_id)
    assert [(item.question, item.answer) for item in latest] == [
        (WHY, "The blind is closed.")
    ]
    result = await conversation.async_converse(
        home, "yes", result.conversation_id, Context(), language="en", agent_id=AGENT
    )
    assert agent.heard == [WHY]


async def test_without_agent(home, setup_butler, ais):  # noqa: F811
    """Nothing is offered that is not there. Made up reasons are not spoken."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [
        HOME,
        PLAIN,
        "1",
        "It is closed because of the wind.",
        "The blind is closed.",
    ]
    result = await say(home, WHY)
    assert spoken(result) == "The blind is closed."
    assert not result.continue_conversation


async def test_answered_by_an_automation(home, setup_butler, ais):  # noqa: F811
    """Its answers are only in the chat log, but can be followed up, too."""
    entry = await setup_butler(**OPTIONS)
    with (
        async_get_chat_session(home, None, context=Context()) as session,
        async_get_chat_log(
            home,
            session,
            conversation.ConversationInput(
                text="Are the lamps on?",
                context=Context(),
                conversation_id=session.conversation_id,
                device_id=None,
                satellite_id=None,
                language="en",
                agent_id=AGENT,
            ),
        ) as chat_log,
    ):
        chat_log.async_add_assistant_content_without_tools(
            AssistantContent(agent_id="sentence_trigger", content="Yes, in the hall.")
        )
    ais.answers[LOCAL] = [
        {"relation": "follow", "number": 1},
        "Is the lamp in the kitchen on?",
        HOME,
        "1",
        "The lamp is off.",
    ]
    result = await conversation.async_converse(
        home,
        "And in the kitchen?",
        session.conversation_id,
        Context(),
        language="en",
        agent_id=AGENT,
    )
    assert "Are the lamps on? → Yes, in the hall." in ais.asked[LOCAL][0]
    assert spoken(result) == "The lamp is off."
    questions = [
        item.question
        for item in entry.runtime_data.asked.latest(session.conversation_id)
    ]
    assert questions == ["Is the lamp in the kitchen on?", "Are the lamps on?"]


OFF = [Fact(f"Lamp {name}", "Off", "light") for name in "ABC"]


@pytest.mark.parametrize(
    ("answer", "facts", "expected"),
    [
        ("All lamps are on.", OFF, True),
        ("No lamp is on.", OFF, False),
        ("All lamps are off.", OFF, False),
        ("Lamp D is on.", [*OFF, Fact("Lamp D", "On", "light")], False),
        ("It was on.", [Fact("A", "Off", more=("yesterday there was: On",))], False),
        ("The window is open.", [Fact("Window", "Closed")], True),
    ],
)
def test_contradicts(answer, facts, expected):
    """The opposite of what everything is cannot be true."""
    assert contradicts(answer, facts, TEXTS) == expected
    if expected:
        with pytest.raises(QuestionError, match="opposite"):
            check(answer, facts, TEXTS)


def test_same_values_in_one_line():
    """Easier to read for a small model."""
    warm = Fact("Sensor", "20 °C")
    assert _alike([warm, *OFF]) == ["Sensor: 20 °C", "Off: Lamp A, Lamp B, Lamp C"]
    assert _alike(OFF[:2]) == ["Lamp A: Off", "Lamp B: Off"]


async def test_only_the_room(hass):
    """A short list, with what each value is."""
    ar.async_get(hass).async_create("Garage")
    lux = Fact("Motion Garage 2", "0 lx", what="Illuminance")
    facts = [lux, Fact("Lamp (Hall)", "On")]
    assert _in_the_room(hass, "Is it bright in the garage?", facts, TEXTS) == [lux]
    assert _in_the_room(hass, "Is it bright?", facts, TEXTS) == []
    assert (
        "1: Motion Garage 2 (Illuminance)"
        in picking("q", [lux], TEXTS, explained=True)[0]
    )


async def test_not_a_wish(home, setup_butler, ais):  # noqa: F811
    """Why it is cold is no command. And nobody knows all that is running."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [
        {"kind": "command", "when": "now"},
        PLAIN,
        "1",
        "The blind is closed, and no devices are running.",
        "The blind is closed.",
    ]
    assert spoken(await say(home, WHY)) == "The blind is closed."
    assert not ais.asked[AI]
    assert "Question: Is the blind shut?" in ais.asked[LOCAL][-1]
    assert "is it dark" not in ais.asked[LOCAL][-1]


async def test_never_switches(home, setup_butler, ais, light_on):  # noqa: F811
    """Even if the other AI takes the question for a command."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [{"kind": "chatter", "when": "now"}, PLAIN, "1", "It is dark."]
    ais.answers[AI] = [
        {"kind": "command", "commands": ["Turn on the lights in the kitchen"]}
    ]
    assert spoken(await say(home, "How can it be that bright?")) == "It is dark."
    assert not light_on
    ais.answers[LOCAL] = [
        {"kind": "chatter", "when": "now"},
        "Is it dark in the kitchen?",
        "1",
        "It is dark.",
    ]
    result = await say(home, "How can it be that bright in the kitchen?")
    assert spoken(result) == "It is dark."
    assert len(ais.asked[AI]) == 1


async def test_never_switches_without_home_ai(home, setup_butler, ais, light_on):  # noqa: F811
    """Then there is just no answer."""
    await setup_butler(interpreter=AI, style="neutral")
    ais.answers[AI] = [
        {"kind": "command", "commands": ["Turn on the lights in the kitchen"]}
    ]
    assert spoken(await say(home, WHY)) == "I do not know that."
    assert not light_on


async def test_just_allowed(home, setup_butler, ais):  # noqa: F811
    """What somebody has just allowed to be read is used in any case."""
    home.states.async_set("sensor.xy", "0.0", {"unit_of_measurement": "lx"})
    ais.answers[LOCAL] = ["0", "It is 0 lx."]
    await setup_butler(**OPTIONS)
    answer = await async_answer(
        home,
        LOCAL,
        pack=PACKS["en"],
        question="Is it bright?",
        extra=["sensor.xy"],
        hints="",
        speaker_area=None,
        context=Context(),
        wanted=["sensor.xy"],
    )
    assert answer == "It is 0 lx."
    assert "xy: 0" in ais.asked[LOCAL][-1]
