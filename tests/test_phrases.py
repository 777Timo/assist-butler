"""Own sentences and routines."""

import asyncio

from homeassistant.core import SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import phrases
from custom_components.assist_butler.interpreter import CommandError
from custom_components.assist_butler.phrases import compile_sentence

from .test_fallback import spoken
from .test_learning import handled_by, say

BED = "[we are] going to (bed|sleep)"


def phrase(*sentences, **what):
    """Settings of one entry."""
    return {
        "sentences": list(sentences),
        "commands": [],
        "actions": [],
        "replies": [],
        **what,
    }


@pytest.fixture
def light_off(home):
    """Record calls to light.turn_off."""
    return async_mock_service(home, "light", "turn_off")


def test_sentences():
    """Optional words, choices and punctuation."""
    pattern = compile_sentence("[Okay,] gute Nacht (Haus|zusammen)!")
    assert pattern.fullmatch("gute nacht haus")
    assert pattern.fullmatch("okay gute nacht zusammen")
    assert not pattern.fullmatch("gute nacht")
    for wrong in ("", "(a|b", "good {text}", "a | b"):
        with pytest.raises(CommandError):
            compile_sentence(wrong)


async def test_everything_at_once(home, setup_butler, light_off):
    """Commands, then actions, then an own reply."""
    calls = async_mock_service(home, "test", "scene")
    await setup_butler(
        phrases=[
            phrase(
                BED,
                "Night night",
                commands=["Turn off the lights in the kitchen"],
                actions=[{"action": "test.scene", "data": {"heard": "{{ sentence }}"}}],
                replies=["Sleep well."],
            )
        ]
    )
    result = await say(home, "We are going to sleep.")
    assert (spoken(result), handled_by(result)) == ("Sleep well.", "phrase")
    assert len(light_off) == 1
    assert calls[0].data == {"heard": "We are going to sleep."}
    assert spoken(await say(home, "night, night")) == "Sleep well."


@pytest.mark.parametrize(
    ("what", "text"),
    [
        ({"commands": ["Turn off the lights in the kitchen"]}, "The light is off."),
        ({"actions": [{"action": "test.scene"}]}, "Done."),
        ({"actions": [{"action": "test.scene"}], "replies": ["-"]}, ""),
        ({"replies": ["Hi!"]}, "Hi!"),
        ({"commands": ["Paint the shed"], "replies": ["Hi!"]}, None),
    ],
)
async def test_replies(home, setup_butler, light_off, what, text):
    """The usual words, unless there are own ones. Failures are not hidden."""
    async_mock_service(home, "test", "scene")
    await setup_butler(style="neutral", phrases=[phrase(BED, **what)])
    said = spoken(await say(home, "going to bed"))
    assert said == text if text is not None else said not in ("", "Hi!")


async def test_comes_before_home_assistant(home, setup_butler, light_on):
    """An own sentence may give a command another meaning."""
    await setup_butler(phrases=[phrase("Turn on Lamp", replies=["Not today."])])
    assert spoken(await say(home, "turn on Lamp")) == "Not today."
    assert not light_on


async def test_commands_do_not_go_in_circles(home, setup_butler, light_on):
    """A sentence whose command is the sentence itself is just that command."""
    await setup_butler(phrases=[phrase("Turn on Lamp", commands=["Turn on Lamp"])])
    await say(home, "turn on Lamp")
    assert len(light_on) == 1


async def test_actions_do_not_go_in_circles(home, setup_butler, light_on):
    """Actions may say the same sentence, which then is an ordinary one."""
    again = {
        "action": "conversation.process",
        "data": {"text": "turn on Lamp", "agent_id": "conversation.assist_butler"},
    }
    await setup_butler(phrases=[phrase("Turn on Lamp", actions=[again])])
    await say(home, "turn on Lamp")
    await home.async_block_till_done()
    assert len(light_on) == 1


async def test_failing_actions(home, setup_butler, caplog):
    """Say that it did not work."""

    async def _fail(call):
        raise HomeAssistantError("broken")

    home.services.async_register(
        "test", "scene", _fail, supports_response=SupportsResponse.NONE
    )
    await setup_butler(
        style="neutral", phrases=[phrase(BED, actions=[{"action": "test.scene"}])]
    )
    assert spoken(await say(home, "going to bed")) != "Done."
    assert "broken" in caplog.text


async def test_long_actions_do_not_block(home, setup_butler, monkeypatch):
    """Reply now, finish later. Unloading stops them."""
    monkeypatch.setattr(phrases, "REPLY_AFTER", 0.01)
    gate, seen = asyncio.Event(), []

    async def _slow(call):
        seen.append("start")
        await gate.wait()
        seen.append("end")

    home.services.async_register("test", "scene", _slow)
    await setup_butler(
        style="neutral", phrases=[phrase(BED, actions=[{"action": "test.scene"}])]
    )
    assert spoken(await say(home, "going to bed")) == "Done."
    assert seen == ["start"]
    gate.set()
    await home.async_block_till_done()
    assert seen == ["start", "end"]


async def test_a_broken_one_does_not_stop_the_others(home, setup_butler):
    """An entry that became invalid is left out."""
    await setup_butler(
        phrases=[
            phrase("one", actions=[{"nonsense": 1}]),
            phrase("two", replies=["Works."]),
        ]
    )
    assert spoken(await say(home, "two")) == "Works."


async def test_settings(home, setup_butler):
    """Add, refuse mistakes, change and delete."""
    entry = await setup_butler()
    options = home.config_entries.options

    async def start():
        flow = await options.async_init(entry.entry_id)
        return await options.async_configure(
            flow["flow_id"], {"next_step_id": "phrases"}
        )

    flow = await start()
    assert flow["step_id"] == "phrase"
    for wrong, errors in (
        ({"sentences": ["(oops"], "replies": ["x"]}, {"sentences": "invalid_command"}),
        ({"sentences": [" "], "replies": ["x"]}, {"sentences": "no_sentence"}),
        ({"sentences": ["hello"]}, {"base": "does_nothing"}),
        (
            {"sentences": ["hello"], "actions": [{"nonsense": 1}]},
            {"actions": "invalid_actions"},
        ),
    ):
        flow = await options.async_configure(flow["flow_id"], wrong)
        assert flow["errors"] == errors
    flow = await options.async_configure(
        flow["flow_id"], {"sentences": ["Hello"], "replies": ["Hi!", " "]}
    )
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await home.async_block_till_done()
    assert entry.options["phrases"] == [phrase("Hello", replies=["Hi!"])]
    assert spoken(await say(home, "hello")) == "Hi!"

    flow = await start()
    assert flow["step_id"] == "phrases"
    flow = await options.async_configure(flow["flow_id"], {"phrase": "new"})
    await options.async_configure(
        flow["flow_id"], {"sentences": ["Bye"], "replies": ["Bye!"]}
    )
    await home.async_block_till_done()

    flow = await start()
    flow = await options.async_configure(flow["flow_id"], {"phrase": "0"})
    await options.async_configure(
        flow["flow_id"], {"sentences": ["Hello"], "replies": ["Hey!"]}
    )
    await home.async_block_till_done()
    assert spoken(await say(home, "hello")) == "Hey!"
    assert spoken(await say(home, "bye")) == "Bye!"

    flow = await start()
    flow = await options.async_configure(flow["flow_id"], {"phrase": "0"})
    await options.async_configure(
        flow["flow_id"], {"sentences": ["Hello"], "delete": True}
    )
    await home.async_block_till_done()
    assert [p["sentences"] for p in entry.options["phrases"]] == [["Bye"]]
