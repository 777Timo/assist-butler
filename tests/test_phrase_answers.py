"""Own sentences whose reply depends on how things are."""

import asyncio
import json

from homeassistant.helpers import area_registry as ar
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import phrases
from custom_components.assist_butler.interpreter import CommandError
from custom_components.assist_butler.phrases import (
    compile_sentence,
    in_order,
    speaks,
)

from .test_fallback import spoken
from .test_learning import device, handled_by, say  # noqa: F401
from .test_phrases import phrase

MOVIE = [
    {
        "if": "{{ is_state('input_boolean.movie', 'on') }}",
        "then": [{"set_conversation_response": "It is running already."}],
        "else": [
            {"set_conversation_response": "Enjoy the film."},
            {"action": "test.movie"},
        ],
    }
]


async def test_depends_on_state(home, setup_butler):
    """If this, then say that: the way automations do it."""
    calls = async_mock_service(home, "test", "movie")
    await setup_butler(phrases=[phrase("movie night", actions=MOVIE, replies=["No."])])
    result = await say(home, "Movie night!")
    assert (spoken(result), handled_by(result)) == ("Enjoy the film.", "phrase")
    home.states.async_set("input_boolean.movie", "on")
    assert spoken(await say(home, "movie night")) == "It is running already."
    assert len(calls) == 1


async def test_usual_reply(home, setup_butler):
    """If the actions say nothing in the end, the own reply is used."""
    actions = [{"if": "{{ false }}", "then": [{"set_conversation_response": "A"}]}]
    await setup_butler(phrases=[phrase("hey you", actions=actions, replies=["B"])])
    assert spoken(await say(home, "hey you")) == "B"


async def test_words_inside(home, setup_butler):
    """Some words can be anything, and an exact sentence comes first."""
    answer = "{{ trigger.slots.channel }}, {{ slots.channel }}, {{ trigger.sentence }}"
    await setup_butler(
        phrases=[
            phrase(
                "[please] switch to {channel} [now]",
                actions=[{"set_conversation_response": answer}],
            ),
            phrase("switch to nothing", replies=["Fine."]),
        ]
    )
    result = await say(home, "Please switch to Channel Four now")
    assert (
        spoken(result)
        == "channel four, channel four, Please switch to Channel Four now"
    )
    assert spoken(await say(home, "switch to nothing")) == "Fine."


def test_not_everything():
    """A sentence needs a word of its own."""
    for wrong in ("{text}", "[please] {what}", "{a} and {a}", "go {to", "go {1}"):
        with pytest.raises(CommandError):
            compile_sentence(wrong)
    assert not compile_sentence("which windows {are}").fullmatch("which windowsills")
    assert speaks(MOVIE)
    assert not speaks([{"action": "test.movie"}])


async def test_slow_answer(home, setup_butler, monkeypatch):
    """An answer is worth waiting for, other actions are not."""
    monkeypatch.setattr(phrases, "REPLY_AFTER", 0.01)
    slow = [{"delay": {"milliseconds": 50}}]
    said = [*slow, {"set_conversation_response": "At last."}]
    await setup_butler(
        phrases=[
            phrase("tell me", actions=said),
            phrase("do it", actions=slow, replies=["Started."]),
        ]
    )
    assert spoken(await say(home, "tell me")) == "At last."
    assert spoken(await say(home, "do it")) == "Started."
    await asyncio.sleep(0.1)


@pytest.mark.parametrize("answer", ["know", "banana"])
async def test_misheard_no(home, setup_butler, device, answer):  # noqa: F811
    """A single word that is no answer is never something new."""
    area_id = ar.async_get(home).async_get_or_create("Garage").id
    await setup_butler(phrases=[phrase("tinker", replies=["Fun."], areas=[area_id])])
    bath = device("Bathroom")
    first = await say(home, "tinker", device_id=bath)
    assert first.continue_conversation
    result = await say(
        home, answer, device_id=bath, conversation_id=first.conversation_id
    )
    assert (spoken(result), result.continue_conversation) == ("", False)


async def test_variables_after_a_restart(home, setup_butler):
    """Home Assistant sorts by name when it saves, but one needs the other."""
    actions = [
        {
            "if": "{{ true }}",
            "then": [
                {"variables": {"names": {"a": "Anna"}, "found": "{{ names.a }}"}},
                {"set_conversation_response": "{{ found }}"},
            ],
        }
    ]
    saved = json.loads(json.dumps(in_order(actions), sort_keys=True))
    await setup_butler(phrases=[phrase("who is it", actions=saved)])
    assert spoken(await say(home, "who is it")) == "Anna"
    # Variables for a script are no steps
    call = [{"action": "script.turn_on", "data": {"variables": {"b": 1, "a": 2}}}]
    assert in_order(call) == call
