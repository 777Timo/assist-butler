"""Remembering what sentences mean."""

from dataclasses import replace

from homeassistant.components import conversation
from homeassistant.core import Context
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.assist_butler import learning
from custom_components.assist_butler.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .pages import open_page
from .test_fallback import AGENT, spoken
from .test_interpreter import AI, command

DARK = "I can't see a thing in the kitchen"
ON = command("Turn on the lights in the kitchen")
OFF = command("Turn off the lights in the kitchen")


# Somebody speaks. Without one, it is typed in a chat window
SATELLITE = "assist_satellite.test"


async def say(
    hass,
    text,
    device_id=None,
    *,
    language="en",
    conversation_id=None,
    satellite_id=SATELLITE,
):
    """Say something, wherever the device is."""
    return await conversation.async_converse(
        hass,
        text,
        conversation_id,
        Context(),
        language=language,
        agent_id=AGENT,
        device_id=device_id,
        satellite_id=satellite_id,
    )


def handled_by(result):
    """Who was responsible."""
    return result.response.speech_slots["assist_butler"]


@pytest.fixture
def device(home):
    """Return a function that puts a voice satellite into an area."""

    def _device(area):
        entry = MockConfigEntry(domain="test")
        entry.add_to_hass(home)
        registry = dr.async_get(home)
        found = registry.async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={("test", area)}
        )
        area_id = ar.async_get(home).async_get_or_create(area).id
        registry.async_update_device(found.id, area_id=area_id)
        return found.id

    return _device


async def test_learns_after_two(home, setup_butler, ai, light_on):
    """The third time nobody has to be asked, even after a restart."""
    entry = await setup_butler(interpreter=AI, learn=True)
    ai.answers = [ON, ON]
    for _ in range(2):
        assert handled_by(await say(home, DARK)) == "interpreter"
    result = await say(home, f"{DARK}!")
    assert handled_by(result) == "learned"
    assert (len(ai.asked), len(light_on)) == (2, 3)

    await home.config_entries.async_reload(entry.entry_id)
    await home.async_block_till_done()
    assert handled_by(await say(home, DARK)) == "learned"
    assert len(light_on) == 4


async def test_off_by_default(home, setup_butler, ai, light_on):
    """Nothing is remembered unless somebody wants it."""
    entry = await setup_butler(interpreter=AI)
    ai.answers = [ON] * 3
    for _ in range(3):
        await say(home, DARK)
    assert len(ai.asked) == 3
    assert entry.runtime_data.memory._data() == {"sentences": []}


async def test_different_results_are_not_certain(
    home,
    setup_butler,
    ai,
    light_on,
):
    """It has to be the same twice in a row."""
    async_mock_service(home, "light", "turn_off")
    await setup_butler(interpreter=AI, learn=True)
    ai.answers = [ON, OFF, ON, ON]
    for _ in range(4):
        assert handled_by(await say(home, DARK)) == "interpreter"
    assert handled_by(await say(home, DARK)) == "learned"


async def test_other_area_other_meaning(
    home,
    setup_butler,
    ai,
    light_on,
    device,
):
    """What is learned in one area does not count in another."""
    await setup_butler(interpreter=AI, learn=True)
    kitchen, office = device("Kitchen"), device("Office")
    ai.answers = [ON] * 3
    for _ in range(2):
        await say(home, "it is dark", kitchen)
    assert handled_by(await say(home, "it is dark", office)) == "interpreter"
    assert handled_by(await say(home, "it is dark", kitchen)) == "learned"


async def test_what_refers_back_is_not_learned(
    home,
    setup_butler,
    ai,
    light_on,
):
    """ "The same again" is something else every time."""
    entry = await setup_butler(interpreter=AI, learn=True)
    ai.answers = [ON] * 3
    for _ in range(3):
        assert (
            handled_by(await say(home, "do the same over there again")) == "interpreter"
        )
    assert not entry.runtime_data.memory.known


async def test_failures_are_not_learned(home, setup_butler, ai):
    """Only what worked is worth remembering."""
    entry = await setup_butler(interpreter=AI, learn=True)
    ai.answers = [command("Turn on the lights in the cellar")] * 3
    for _ in range(3):
        await say(home, "light in the cellar would be nice")
    assert not entry.runtime_data.memory.known


async def test_objection(home, setup_butler, ai, light_on):
    """ "Wrong" forgets a meaning for good."""
    await setup_butler(interpreter=AI, learn=True, style="neutral")
    ai.answers = [ON] * 4
    for _ in range(3):
        await say(home, DARK)
    result = await say(home, "That was wrong!")
    assert spoken(result) == "That is forgotten."
    # The AI makes the same mistake again, and is not believed
    for _ in range(2):
        assert handled_by(await say(home, DARK)) == "interpreter"


async def test_objection_needs_something_to_object_to(
    home,
    setup_butler,
    ai,
    light_on,
    monkeypatch,
    device,
):
    """A "no" out of the blue, too late or elsewhere is still ignored."""
    entry = await setup_butler(interpreter=AI, learn=True)
    kitchen, office = device("Kitchen"), device("Office")
    assert spoken(await say(home, "no", kitchen)) == ""
    ai.answers = [ON, ON]
    for _ in range(2):
        await say(home, DARK, kitchen)
    assert spoken(await say(home, "no", office)) == ""
    now = learning.monotonic()
    monkeypatch.setattr(learning, "monotonic", lambda: now + learning.OBJECT_WITHIN + 1)
    assert spoken(await say(home, "no", kitchen)) == ""
    assert len(entry.runtime_data.memory.known) == 1


async def test_renamed_area(home, setup_butler, ai, light_on):
    """A learned command that is not allowed any more is not carried out."""
    await setup_butler(interpreter=AI, learn=True)
    ai.answers = [ON, ON, {"kind": "impossible"}]
    for _ in range(2):
        await say(home, DARK)
    areas = ar.async_get(home)
    areas.async_update(areas.async_get_area_by_name("Kitchen").id, name="Bistro")
    assert handled_by(await say(home, DARK)) == "interpreter"
    assert len(light_on) == 2


def test_memory_is_limited(hass, monkeypatch):
    """The sentence not heard for longest goes first."""
    monkeypatch.setattr(learning, "MAX_SENTENCES", 2)
    memory = learning.Memory(hass)
    monkeypatch.setattr(memory, "_changed", lambda: None)
    for sentence in ("a", "b", "a", "c"):
        memory.learn((sentence, "", "en"), ["x"], None)
    assert [item["sentence"] for item in memory._data()["sentences"]] == ["a", "c"]


async def test_settings(home, setup_butler, ai, light_on):
    """Learned sentences are shown, and can be taken off the list."""
    entry = await setup_butler(interpreter=AI, learn=True)
    home.states.async_set(AI, "unknown")
    ai.answers = [ON] * 4
    for text in (DARK, "kitchen is dark"):
        for _ in range(2):
            await say(home, text)
    diagnostics = await async_get_config_entry_diagnostics(home, entry)
    assert diagnostics["learned"] == 2
    assert "dark" not in str(diagnostics)

    options = home.config_entries.options
    flow = await open_page(home, entry, "learned")
    field = flow["data_schema"].schema["sentences"]
    assert [option["label"] for option in field.config["options"]] == [
        "i can't see a thing in the kitchen → Turn on the lights in the kitchen",
        "kitchen is dark → Turn on the lights in the kitchen",
    ]
    flow = await options.async_configure(
        flow["flow_id"], {"learn": True, "sentences": ["1"]}
    )
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    known = entry.runtime_data.memory.known
    assert [item.sentence for item in known] == ["kitchen is dark"]


async def test_learn_right_away(home, setup_butler, ai, light_on):
    """The page explains why it is empty, and one tick is enough to learn."""
    entry = await setup_butler(interpreter=AI, learn=True)
    home.states.async_set(AI, "unknown")
    options = home.config_entries.options
    flow = await open_page(home, entry, "learned")
    assert set(flow["data_schema"].schema) == {"learn"}
    assert "Nothing learned yet" in flow["description_placeholders"]["status"]
    options.async_abort(flow["flow_id"])

    ai.answers = [ON]
    await say(home, DARK)
    flow = await open_page(home, entry, "learned")
    assert set(flow["data_schema"].schema) == {"learn", "pending"}
    # Without a tick nothing changes
    await options.async_configure(flow["flow_id"], {"learn": True})
    await home.async_block_till_done()
    assert entry.runtime_data.memory.known == []

    flow = await open_page(home, entry, "learned")
    await options.async_configure(flow["flow_id"], {"learn": True, "pending": ["0"]})
    await home.async_block_till_done()
    # The AI has no answers left, so it cannot have been asked
    assert handled_by(await say(home, DARK)) == "learned"


async def test_confirm_only_what_was_shown(home):
    """A meaning that changed while the page was open is not confirmed."""
    memory = learning.Memory(home)
    key = ("a", "", "en")
    memory.learn(key, ["x"], None)
    shown = [replace(item) for item in memory.pending]
    memory.learn(key, ["y"], None)
    memory.confirm(shown)
    assert memory.recall(key) is None
    memory.confirm(memory.pending)
    assert memory.recall(key) == ("y",)


async def test_removing_forgets_everything(
    home,
    setup_butler,
    ai,
    light_on,
    hass_storage,
):
    """Nothing stays behind."""
    entry = await setup_butler(interpreter=AI, learn=True)
    ai.answers = [ON]
    await say(home, DARK)
    await home.config_entries.async_unload(entry.entry_id)
    assert "assist_butler.learned" in hass_storage
    await home.config_entries.async_remove(entry.entry_id)
    assert "assist_butler.learned" not in hass_storage
