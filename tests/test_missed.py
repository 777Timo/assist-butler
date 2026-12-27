"""Saying later what a sentence was about."""

from datetime import timedelta

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.assist_butler.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.assist_butler.missed import (
    MAX_SENTENCES,
    MissedSentences,
    similarity,
)

from .pages import open_page
from .test_interpreter import AI, command
from .test_learning import device, handled_by, say  # noqa: F401

HEARD = "Brighten the cooking place"
ON = "Turn on the lights in the kitchen"


def texts(entry):
    """What is on the list."""
    return [item.text for item in entry.runtime_data.missed.latest]


async def pick(home, entry, **answer):
    """Choose the latest sentence and say what it meant."""
    flows = home.config_entries.options
    step = await open_page(home, entry, "missed")
    key = entry.runtime_data.missed.latest[0].key
    step = await flows.async_configure(
        step["flow_id"], {"sentence": key, "keep_missed": True}
    )
    assert step["step_id"] == "meant"
    shown = step["data_schema"]({})
    step = await flows.async_configure(step["flow_id"], {**shown, **answer})
    await home.async_block_till_done()
    return step


async def test_say_it_differently(home, setup_butler, light_on, device):  # noqa: F811
    """One sentence is enough, and the next time it works."""
    entry = await setup_butler()
    assert handled_by(await say(home, f"{HEARD}!", device("Office"))) == "nobody"
    (item,) = entry.runtime_data.missed.latest
    assert (item.text, item.area) == (HEARD, "Office")

    step = await pick(home, entry, command="Do something nice")
    assert step["errors"] == {"command": "unknown_command"}
    assert texts(entry) == [HEARD]
    step = await pick(home, entry, command=ON)
    assert step["type"] is FlowResultType.CREATE_ENTRY
    assert texts(entry) == []
    assert handled_by(await say(home, HEARD)) == "phrase"
    assert len(light_on) == 1


async def test_same_as(home, setup_butler, light_on):
    """A misheard own sentence is recognized as such."""
    entry = await setup_butler(
        phrases=[
            {
                "sentences": ["good night"],
                "commands": ["Close the blinds in the kitchen"],
            },
            {"sentences": ["[please] light up the kitchen"], "commands": [ON]},
        ]
    )
    await say(home, "Bite up the chicken")
    await pick(home, entry)
    assert entry.options["phrases"][1]["sentences"][-1] == "Bite up the chicken"
    assert entry.options["phrases"][0]["sentences"] == ["good night"]
    assert handled_by(await say(home, "bite up the chicken")) == "phrase"
    assert len(light_on) == 1


async def test_something_new_and_not_important(home, setup_butler):
    """Building blocks start with the sentence; dropping leaves nothing behind."""
    entry = await setup_butler()
    await say(home, HEARD)
    step = await pick(home, entry, meaning="new")
    assert step["step_id"] == "phrase"
    assert HEARD in step["description_placeholders"]["overview"]
    # Not saved, so it is still there
    assert texts(entry) == [HEARD]
    step = await pick(home, entry, meaning="drop")
    assert step["step_id"] == "missed"
    assert texts(entry) == []


@pytest.mark.parametrize(
    "answer", [{"kind": "unclear"}, {"kind": "chatter"}, {"kind": "impossible"}]
)
async def test_what_the_ai_gave_up_on(home, setup_butler, ai, answer):
    """The AI may take a misheard command for a scrap of conversation."""
    entry = await setup_butler(interpreter=AI)
    ai.answers = [{**command(), **answer}]
    await say(home, HEARD)
    assert texts(entry) == [HEARD]


async def test_not_everything_is_kept(home, setup_butler, ai, light_on):
    """Nothing that worked, no filtered scraps, nothing long."""
    entry = await setup_butler(interpreter=AI)
    ai.answers = [command(ON), {**command(), "kind": "unclear"}]
    await say(home, HEARD)
    await say(home, "Turn on the lamp")
    await say(home, "yeah right")
    await say(home, "and " * 13 + "so on")
    assert texts(entry) == []
    assert len(light_on) == 2


async def test_turned_off(home, setup_butler):
    """Turning it off deletes everything and keeps nothing new."""
    entry = await setup_butler()
    await say(home, HEARD)
    diagnostics = await async_get_config_entry_diagnostics(home, entry)
    assert diagnostics["missed"] == 1
    assert "cooking" not in str(diagnostics)
    step = await open_page(home, entry, "missed")
    await home.config_entries.options.async_configure(
        step["flow_id"], {"keep_missed": False}
    )
    await home.async_block_till_done()
    assert texts(entry) == []
    await say(home, HEARD)
    assert texts(entry) == []


async def test_only_for_a_few_days(home, setup_butler, freezer, hass_storage):
    """Survives a restart, but not a week, even if nobody looks."""
    entry = await setup_butler()
    await say(home, HEARD)
    await say(home, HEARD)
    await home.config_entries.async_reload(entry.entry_id)
    await home.async_block_till_done()
    assert entry.runtime_data.missed.latest[0].count == 2
    freezer.tick(timedelta(days=7, hours=7))
    async_fire_time_changed(home, dt_util.utcnow())
    await home.async_block_till_done()
    freezer.tick(timedelta(seconds=15))
    async_fire_time_changed(home, dt_util.utcnow())
    await home.async_block_till_done()
    stored = hass_storage["assist_butler.missed"]["data"]
    assert stored == {"sentences": []}
    await home.config_entries.async_remove(entry.entry_id)
    assert "assist_butler.missed" not in hass_storage


async def test_limits(home):
    """The oldest ones go first, and brackets have no meaning."""
    missed = MissedSentences(home)
    for number in range(MAX_SENTENCES + 2):
        missed.note(f"sentence {number}", "")
    assert len(missed.latest) == MAX_SENTENCES
    assert missed.latest[-1].text == "sentence 2"
    missed.note("play (that|this) {thing}?", "")
    assert missed.latest[0].text == "play that this thing"


def test_similarity():
    """What was really misheard, and something else."""
    own = ["Spiel meine Lieblingsmusik"]
    assert similarity("Spüll meine Lieblingstiefen", own) > 0.6
    assert similarity("Mach das Licht aus", own) < 0.6
