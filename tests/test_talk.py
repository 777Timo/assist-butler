"""Somebody talks to the butler, or maybe to somebody else."""

import pytest

from custom_components.assist_butler.asking import declines
from custom_components.assist_butler.responses import load_languages

from .test_fallback import OTHER, agent, spoken  # noqa: F401
from .test_learning import handled_by, say
from .test_local import AI, CHATTER, LOCAL, OPTIONS, ais  # noqa: F401

PACKS = load_languages()
ASKED = PACKS["en"]["talk"]["addressed"]["neutral"]
AGAIN = PACKS["en"]["talk"]["again"]["neutral"][0]
FINE = PACKS["en"]["talk"]["fine"]
REPLY = {**OPTIONS, "unrecognized": "reply"}
IDLE = {"kind": "chatter"}
TALK = {"about": "butler"}
OTHER_TALK = {"about": "other"}
DINNER = "dinner is ready now everybody"


async def doubted(home, ais):  # noqa: F811
    """The butler has just asked whether it was meant."""
    ais.answers[LOCAL], ais.answers[AI] = [CHATTER, OTHER_TALK], [IDLE]
    result = await say(home, DINNER)
    assert spoken(result) in ASKED
    assert result.continue_conversation
    return result.conversation_id


async def test_yes(home, setup_butler, ais):  # noqa: F811
    """Then the sentence from before is answered, without asking outside again."""
    await setup_butler(**REPLY)
    conversation_id = await doubted(home, ais)
    ais.answers[LOCAL] = ["How nice, enjoy it."]
    result = await say(home, "yes", conversation_id=conversation_id)
    assert spoken(result) == "How nice, enjoy it."
    assert handled_by(result) == "small_talk"
    assert DINNER in ais.asked[LOCAL][-1]
    assert len(ais.asked[AI]) == 1


async def test_yes_but_no_idea(home, setup_butler, ais):  # noqa: F811
    """If there is nothing to say, it listens once more."""
    await setup_butler(**REPLY)
    conversation_id = await doubted(home, ais)
    ais.answers[LOCAL] = ["What do you mean?"]
    result = await say(home, "yes", conversation_id=conversation_id)
    assert spoken(result) == AGAIN
    assert result.continue_conversation


@pytest.mark.parametrize("answer", ["no", "No, never mind", "stop", "thanks"])
async def test_no(home, setup_butler, ais, answer):  # noqa: F811
    """Silence, and nobody else is asked."""
    await setup_butler(**REPLY)
    conversation_id = await doubted(home, ais)
    result = await say(home, answer, conversation_id=conversation_id)
    assert spoken(result) == ""
    assert not result.continue_conversation


async def test_a_command_instead(home, setup_butler, ais, light_on):  # noqa: F811
    """Right away, without a yes."""
    await setup_butler(**REPLY)
    conversation_id = await doubted(home, ais)
    await say(home, "turn on the lamp", conversation_id=conversation_id)
    assert len(light_on) == 1


async def test_only_asked_once(home, setup_butler, ais):  # noqa: F811
    """The television goes on talking."""
    await setup_butler(**REPLY)
    conversation_id = await doubted(home, ais)
    ais.answers[LOCAL], ais.answers[AI] = [CHATTER, OTHER_TALK], [IDLE]
    result = await say(home, DINNER, conversation_id=conversation_id)
    assert spoken(result) == ""
    assert not result.continue_conversation


@pytest.mark.parametrize("sentence", ["no no", "stop", "thanks"])
async def test_nothing_to_ask(home, setup_butler, ais, sentence):  # noqa: F811
    """That is an end, not a beginning."""
    await setup_butler(**REPLY)
    ais.answers[LOCAL], ais.answers[AI] = [CHATTER, OTHER_TALK], [IDLE]
    assert spoken(await say(home, sentence)) == ""


async def test_silence_is_kept(home, setup_butler, ais):  # noqa: F811
    """Whoever set it to be silent is not asked."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL], ais.answers[AI] = [CHATTER, OTHER_TALK], [IDLE]
    assert spoken(await say(home, DINNER)) == ""


async def test_typed(home, setup_butler, ais):  # noqa: F811
    """Nobody types in a chat window without meaning it."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL], ais.answers[AI] = (
        [CHATTER, OTHER_TALK, "Enjoy your meal."],
        [IDLE],
    )
    result = await say(home, DINNER, satellite_id=None)
    assert spoken(result) == "Enjoy your meal."


async def test_small_talk(home, setup_butler, ais):  # noqa: F811
    """How are you: that stays in the home."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [CHATTER, TALK, "All my wires are fine."]
    result = await say(home, "How are you?")
    assert spoken(result) == "All my wires are fine."
    assert not ais.asked[AI]


async def test_the_agent_talks(home, setup_butler, ais, agent):  # noqa: F811
    """A small model knows that the butler is meant, but others talk better."""
    await setup_butler(**OPTIONS, fallback_agent=OTHER)
    ais.answers[LOCAL] = [CHATTER, TALK]
    result = await say(home, "How are you?")
    assert spoken(result) == "heard How are you?"
    assert handled_by(result) == "small_talk"


@pytest.mark.parametrize("bad", ["It is 21 degrees.", "And you?", "", "x" * 300])
async def test_small_talk_gone_wrong(home, setup_butler, ais, bad):  # noqa: F811
    """No made up numbers, and no questions."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [CHATTER, TALK, bad]
    result = await say(home, "How are you?")
    assert spoken(result) == "I did not understand that."


async def test_yes_to_something_unclear(home, setup_butler, ais):  # noqa: F811
    """Tried once more, then talked about."""
    await setup_butler(**REPLY)
    ais.answers[LOCAL], ais.answers[AI] = [CHATTER], [{"kind": "unclear"}] * 2
    result = await say(home, DINNER)
    assert spoken(result) in ASKED
    ais.answers[LOCAL] = [CHATTER, "Enjoy it."]
    result = await say(home, "yes", conversation_id=result.conversation_id)
    assert spoken(result) == "Enjoy it."


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("de", "Nein, brauchst du nicht", True),
        ("de", "Nein, ist nicht nötig", True),
        ("de", "Nee, lass mal gut sein", True),
        ("de", "Nein danke, passt schon", True),
        ("de", "Nein, mach den Rollladen zu", False),
        ("de", "Nein, ich meine den Kamin", False),
        ("de", "Nein, musst du das nicht wissen?", False),
        ("de", "Brauchst du nicht", False),
        ("en", "No, you need not do that", True),
        ("en", "No, close the shutter", False),
    ],
)
def test_declines(language, text, expected):
    """No with a few words more, but nothing new."""
    assert declines(text, PACKS[language]) is expected


async def test_no_in_a_chat(home, setup_butler, ais):  # noqa: F811
    """A word at least, so that it does not look broken."""
    await setup_butler(**OPTIONS)
    result = await say(home, "No, you need not", satellite_id=None)
    assert spoken(result) in FINE


async def test_reason(home, setup_butler, ais, agent):  # noqa: F811
    """The agent gets what was measured, and is told that it is no command."""
    prompts = []
    original = agent.async_process

    async def process(user_input):
        prompts.append(user_input.extra_system_prompt)
        return await original(user_input)

    agent.async_process = process
    home.states.async_set("sensor.x", "11", {"friendly_name": "Garage warmth"})
    from homeassistant.components.homeassistant.exposed_entities import (
        async_expose_entity,
    )

    async_expose_entity(home, "conversation", "sensor.x", True)
    await setup_butler(**OPTIONS, fallback_agent=OTHER)
    ais.answers[LOCAL] = [
        {"kind": "home", "when": "now"},
        "How warm is it in the garage?",
        "1",
        "The garage is at 11.",
    ]
    result = await say(home, "Why is the garage that cold?")
    assert "The garage is at 11." in spoken(result)
    await say(home, "yes", conversation_id=result.conversation_id)
    assert "The garage is at 11." in prompts[-1]
    assert "no command" in prompts[-1]


async def test_a_question_about_the_home_is_none(home, setup_butler, ais):  # noqa: F811
    """ "Is everything shut?" is no small talk, whatever a small model thinks."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [{"kind": "home", "when": "now"}, TALK, "0", "UNKNOWN"]
    ais.answers[AI] = [{"kind": "unclear"}]
    result = await say(home, "Is everything shut?")
    assert handled_by(result) != "small_talk"


async def test_mute(home, setup_butler, ais, agent):  # noqa: F811
    """No objection to the answer before."""
    entry = await setup_butler(**OPTIONS, fallback_agent=OTHER)
    ais.answers[LOCAL] = [{"relation": "complaint", "number": 1}, TALK]
    first = await say(home, "thanks", satellite_id=None)
    entry.runtime_data.asked.note(first.conversation_id, "Is it cold?", "Yes.")
    result = await say(
        home,
        "Well, are you mute now",
        conversation_id=first.conversation_id,
        satellite_id=None,
    )
    assert handled_by(result) == "small_talk"


async def test_objection_is_no_no(home, setup_butler, ais):  # noqa: F811
    """ "That is not right" still goes to somebody who can do something about it."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL], ais.answers[AI] = [CHATTER], [{"kind": "unclear"}]
    await say(home, "that is not right", satellite_id=None)
    assert ais.asked[AI]


async def test_sorted_wrongly(home, setup_butler, ais, agent):  # noqa: F811
    """ "What's up" sounds like a question about the home to a small model."""
    await setup_butler(**OPTIONS, fallback_agent=OTHER)
    ais.answers[LOCAL] = [{"kind": "home", "when": "now"}, TALK]
    assert handled_by(await say(home, "What's up")) == "small_talk"
