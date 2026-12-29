"""Sentences about the questions before: "And yesterday?"."""

from homeassistant.components import conversation
from homeassistant.core import Context
import pytest

from custom_components.assist_butler import asked
from custom_components.assist_butler.asked import LastQuestions

from .test_fallback import AGENT, OTHER, spoken
from .test_learning import device, handled_by, say  # noqa: F401
from .test_local import AI, COMMAND, HOME, LOCAL, OPTIONS, ais  # noqa: F401
from .test_questions import agent  # noqa: F401

QUESTION = "Did somebody shut the blind today"
NEW = {"relation": "new", "number": 0}
FOLLOW = {"relation": "follow", "number": 1}
COMPLAINT = {"relation": "complaint", "number": 1}
PAST = {"kind": "home", "when": "now"}


def test_memory(monkeypatch):
    """A few questions for a few minutes, the latest first, for each room."""
    now = [1000.0]
    monkeypatch.setattr(asked, "monotonic", lambda: now[0])
    memory = LastQuestions()
    for number in range(7):
        memory.note("office", f"question {number}", "yes")
    memory.note("office", "question 5", "no")
    latest = memory.latest("office")
    assert [item.question[-1] for item in latest] == ["5", "6", "4", "3", "2"]
    assert latest[0].answer == "no"
    assert latest[0].fresh
    assert memory.latest("kitchen") == []
    now[0] += 300
    assert not memory.latest("office")[0].fresh
    memory.note("office", "late", "yes")
    now[0] += 400
    assert [item.question for item in memory.latest("office")] == ["late"]
    now[0] += 400
    assert memory.latest("office") == []


@pytest.fixture
async def answered(home, setup_butler, ais, device):  # noqa: F811
    """A question that has just been answered in the kitchen."""
    entry = await setup_butler(**OPTIONS)
    here = device("Kitchen")
    ais.answers[LOCAL] = [HOME, "1", "The blind was shut at noon."]
    result = await say(home, QUESTION, here, satellite_id=None)
    assert spoken(result) == "The blind was shut at noon."
    for requests in ais.asked.values():
        requests.clear()
    return entry, here


async def test_follow_up(home, ais, answered):  # noqa: F811
    """An incomplete question is completed, and can be followed up itself."""
    entry, here = answered
    ais.answers[LOCAL] = [
        FOLLOW,
        "Did somebody shut the blind yesterday?",
        PAST,
        "1",
        "The blind was not open.",
    ]
    result = await say(home, "And yesterday", here, satellite_id=None)
    assert (spoken(result), handled_by(result)) == (
        "The blind was not open.",
        "home_ai",
    )
    assert not ais.asked[AI]
    assert "at noon" in ais.asked[LOCAL][0]
    latest = [item.question for item in entry.runtime_data.asked.latest(here)]
    assert latest == ["Did somebody shut the blind yesterday?", QUESTION]
    assert not entry.runtime_data.memory.pending


async def test_not_about_another_room(home, ais, answered, device):  # noqa: F811
    """What was asked in the kitchen is nobody's business in the office."""
    ais.answers[LOCAL] = [{"kind": "chatter", "when": "now"}]
    ais.answers[AI] = [{"kind": "unclear"}]
    await say(home, "And yesterday", device("Office"))
    assert QUESTION not in ais.asked[AI][0]
    assert len(ais.asked[LOCAL]) == 1


async def test_new_sentence(home, ais, answered, light_on):  # noqa: F811
    """A command stays a command. The other AI hears of questions, not answers."""
    _, here = answered
    ais.answers[LOCAL] = [NEW, COMMAND]
    ais.answers[AI] = [
        {"kind": "command", "commands": ["Turn on the lights in the kitchen"]}
    ]
    await say(home, "kitchen lamb on", here, satellite_id=None)
    assert light_on
    assert QUESTION in ais.asked[AI][0]
    assert "at noon" not in ais.asked[AI][0]


async def test_complaint(home, ais, answered):  # noqa: F811
    """A wrong answer is not repeated, but another one is welcome."""
    entry, here = answered
    again = {"kind": "home", "question": f"{QUESTION}?", "when": "now"}
    ais.answers[LOCAL] = [COMPLAINT, "1", "The blind was shut at noon."]
    ais.answers[AI] = [again]
    result = await say(home, "That is not what I asked", here, satellite_id=None)
    assert spoken(result) == "I do not know that."
    ais.answers[LOCAL] = [COMPLAINT, "1", "The blind was shut at one."]
    ais.answers[AI] = [again]
    result = await say(home, "That is not what I asked", here, satellite_id=None)
    assert spoken(result) == "The blind was shut at one."
    assert not entry.runtime_data.memory.pending


async def test_only_sounds_like_a_complaint(home, ais, answered):  # noqa: F811
    """The other AI knows better when people talk to each other."""
    _, here = answered
    ais.answers[LOCAL] = [COMPLAINT]
    ais.answers[AI] = [{"kind": "chatter"}]
    result = await conversation.async_converse(
        home,
        "No, we will do that later on",
        None,
        Context(),
        language="en",
        agent_id=AGENT,
        device_id=here,
        satellite_id="assist_satellite.kitchen",
    )
    assert not spoken(result)
    # Nobody talks to somebody else in a chat window
    ais.answers[LOCAL] = [COMPLAINT, "", "", ""]
    ais.answers[AI] = [{"kind": "chatter"}]
    result = await say(home, "Shut at noon is not that bad", here, satellite_id=None)
    assert spoken(result) == (
        "That may be. I have looked again, but I do not know for certain."
    )
    # Something else came out, although nobody asked for it
    ais.answers[LOCAL] = [COMPLAINT, "1", "The blind was shut at one."]
    ais.answers[AI] = [{"kind": "chatter"}]
    result = await say(home, "Noon is earlier than that", here, satellite_id=None)
    assert spoken(result) == "I have looked again: The blind was shut at one."


@pytest.mark.parametrize(
    "answers",
    [
        [{"relation": "nonsense", "number": 1}],
        [FOLLOW, ""],
        [FOLLOW, "Two\nlines"],
        [FOLLOW, f"{QUESTION}?"],
        [FOLLOW, "word " * 100],
        [{"relation": "follow", "number": "x"}, ""],
    ],
)
async def test_not_completed(home, ais, answered, answers):  # noqa: F811
    """Then the other AI is asked, with the questions before."""
    _, here = answered
    ais.answers[LOCAL] = [*answers, {"kind": "chatter", "when": "now"}, "", ""]
    ais.answers[AI] = [{"kind": "unclear"}]
    await say(home, "And yesterday", here, satellite_id=None)
    assert len(ais.asked[AI]) == 1
    assert QUESTION in ais.asked[AI][0]


async def test_number_out_of_range(home, ais, answered):  # noqa: F811
    """Small models count badly."""
    _, here = answered
    ais.answers[LOCAL] = [
        {"relation": "follow", "number": 9},
        "Who shut the blind",
        HOME,
        "1",
        "Nobody did.",
    ]
    assert spoken(await say(home, "And who", here, satellite_id=None)) == "Nobody did."


async def test_knowledge(home, setup_butler, ais, agent, device):  # noqa: F811
    """The agent gets the whole question, too."""
    await setup_butler(**OPTIONS, fallback_agent=OTHER)
    here = device("Kitchen")
    know = {"kind": "knowledge", "when": "now"}
    ais.answers[LOCAL] = [know]
    ais.answers[AI] = [{"kind": "knowledge"}]
    await say(home, "Who invented the telephone?", here, satellite_id=None)
    ais.answers[LOCAL] = [FOLLOW, "Who invented the radio?", know]
    ais.answers[AI] = [{"kind": "knowledge"}]
    await say(home, "And the radio?", here, satellite_id=None)
    assert agent.heard[-1] == "Who invented the radio?"


@pytest.mark.parametrize(("satellite", "at_home"), [(None, True), ("a.b", False)])
async def test_question_mark(home, setup_butler, ais, satellite, at_home):  # noqa: F811
    """Nobody types it, but spoken statements are often no questions."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, "1", "The blind was shut at noon."]
    ais.answers[AI] = [{"kind": "chatter"}]
    await conversation.async_converse(
        home,
        QUESTION,
        None,
        Context(),
        language="en",
        agent_id=AGENT,
        satellite_id=satellite,
    )
    assert bool(ais.asked[AI]) != at_home
