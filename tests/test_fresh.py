"""New remarks at night: only when wanted, only good ones, nothing private."""

from datetime import timedelta

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.assist_butler.fresh import MOST, FreshError, store

from .pages import open_page

AI = "ai_task.writer"
WANTED = {"fresh": True, "fresh_ai": AI, "remarks_share": 100}
GOOD = ["Nobody needs to squint now", "What a splendid idea!"]


@pytest.fixture
def writer(home, ai):
    """An AI that writes."""
    home.states.async_set(AI, "unknown")
    return ai


async def _night(hass, days=1):
    now = dt_util.now().replace(hour=2, minute=59, second=0) + timedelta(days=days)
    for minutes in range(0, 63):
        async_fire_time_changed(hass, now + timedelta(minutes=minutes, seconds=59.9))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_every_night(home, setup_butler, writer):
    """For what was said, and then it is said, too."""
    entry = await setup_butler(**WANTED)
    data = entry.runtime_data
    await _night(home)
    assert not writer.asked

    data.responder.follow("light_on", "en", "On.")
    writer.answers = [{"remark_light_on": GOOD}]
    await _night(home, 2)
    assert len(writer.asked) == 1
    assert "remark_light_on" in writer.asked[0]
    assert "Kitchen" not in writer.asked[0]
    assert "Lamp" not in writer.asked[0]
    said = {data.responder.follow("light_on", "en", "On.")[0] for _ in range(40)}
    # A full stop is added
    assert {"Nobody needs to squint now.", "What a splendid idea!"} <= said
    assert (await store(home).async_load())["styles"]["casual"]["remark_light_on"]


async def test_not_wanted(home, setup_butler, writer):
    """Off by default: an AI may cost something."""
    entry = await setup_butler(fresh_ai=AI, remarks_share=100)
    entry.runtime_data.responder.follow("light_on", "en", "On.")
    await _night(home)
    assert not writer.asked


async def test_only_good_ones(home, setup_butler, writer):
    """Everything else is dropped, and names never come in or go out."""
    assert await async_setup_component(
        home, "person", {"person": [{"id": "1", "name": "Zelda"}]}
    )
    style = {
        "base": "casual",
        "sound": "like the best friend of Zelda",
        "responses": {"remark_light_on": ["Shiny as ever.", "Zelda likes it."]},
    }
    entry = await setup_butler(**WANTED, style="Buddy", own_styles={"Buddy": style})
    fresh = entry.runtime_data.fresh
    fresh.note("remark_light_on")
    writer.answers = [
        {
            "remark_light_on": [
                "Shiny as ever!",
                "Is that better?",
                "One | Two",
                "It is 5 degrees.",
                "Zelda will be happy.",
                "This one goes on and on and on and on and on and on and on.",
                "Hello {name}.",
                7,
                "Edison would be proud.",
            ]
        }
    ]
    assert await fresh.async_write() == 1
    assert [item.text for item in fresh.remarks()] == ["Edison would be proud."]
    assert "Zelda" not in writer.asked[0]
    assert "Shiny as ever." in writer.asked[0]


async def test_room_for_new_ones(home, setup_butler, writer):
    """Those heard most often go first."""
    entry = await setup_butler(**WANTED)
    fresh, used = entry.runtime_data.fresh, entry.runtime_data.responder._used
    words = "apple brick cloud daisy eagle fudge grape horse igloo jelly kayak lemon"
    old = [f"{word.capitalize()}." for word in words.split()]
    assert len(old) == MOST
    fresh._styles = {"casual": {"remark_light_on": list(old)}}
    fresh.note("remark_light_on")
    used._counts = {f"remark_light_on|{old[3]}": 2}
    writer.answers = [{"remark_light_on": ["What a splendid idea!"]}]
    assert await fresh.async_write() == 1
    texts = fresh.texts("casual", "remark_light_on")
    assert len(texts) == MOST
    assert old[3] not in texts
    assert texts[-1] == "What a splendid idea!"


@pytest.mark.parametrize("answer", [HomeAssistantError("broke"), {}, {"remark": "?"}])
async def test_failures(home, setup_butler, writer, answer, caplog):
    """Nothing is lost, and the next night is another chance."""
    entry = await setup_butler(**WANTED)
    entry.runtime_data.fresh.note("remark")
    writer.answers = [answer, answer]
    await _night(home)
    assert "No new remarks tonight" in caplog.text
    assert entry.runtime_data.fresh._said
    home.states.async_remove(AI)
    with pytest.raises(FreshError):
        await entry.runtime_data.fresh.async_write()


async def test_sober_style(home, setup_butler, writer):
    """A style without remarks does not get any."""
    entry = await setup_butler(**WANTED, style="neutral")
    entry.runtime_data.fresh.note("remark")
    await _night(home)
    assert not writer.asked
    with pytest.raises(FreshError):
        await entry.runtime_data.fresh.async_write()


async def test_page(home, setup_butler, writer):
    """Try it out, take some off the list, and switch it on."""
    entry = await setup_butler()
    configure = home.config_entries.options.async_configure
    flow = await open_page(home, entry, "fresh")
    assert "None written yet" in flow["description_placeholders"]["status"]
    flow = await configure(flow["flow_id"], {"fresh": True, "now": False})
    assert flow["errors"] == {"fresh_ai": "no_ai"}

    entry.runtime_data.fresh._said = {"remark": 9}
    # Remarks and fillers are asked for separately
    broken = HomeAssistantError("broke")
    writer.answers = [{"remark": GOOD}, broken, broken, broken]
    choice = {"fresh": True, "fresh_ai": AI}
    flow = await configure(flow["flow_id"], {**choice, "now": True})
    assert "Just written: 2" in flow["description_placeholders"]["status"]
    options = flow["data_schema"].schema["kept"].config["options"]
    assert options[0]["label"] == "Everywhere: Nobody needs to squint now."
    flow = await configure(flow["flow_id"], {**choice, "now": True, "kept": ["0", "1"]})
    assert "broke" in flow["description_placeholders"]["status"]
    flow = await configure(flow["flow_id"], {**choice, "now": False, "kept": ["1"]})
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await home.async_block_till_done()
    assert entry.options["fresh"] is True
    assert entry.options["fresh_ai"] == AI

    fresh = entry.runtime_data.fresh
    assert [item.text for item in fresh.remarks()] == ["What a splendid idea!"]
    flow = await open_page(home, entry, "fresh")
    assert "1 new remarks" in flow["description_placeholders"]["status"]
    # What was taken off does not come back
    fresh.note("remark")
    writer.answers = [{"remark": GOOD}]
    with pytest.raises(FreshError):
        await fresh.async_write()


async def test_fillers(home, setup_butler, writer):
    """What is said while thinking is renewed as well, if it was heard."""
    entry = await setup_butler(**WANTED)
    data = entry.runtime_data
    data.responder.choose("thinking_home", "en")
    writer.answers = [{"thinking_home": ["The cupboards are being searched."]}]
    await _night(home)
    assert len(writer.asked) == 1
    assert "still looking for the answer" in writer.asked[0]
    assert "thinking_agent" not in writer.asked[0]
    assert "remark" not in writer.asked[0]
    said = {data.responder.choose("thinking_home", "en") for _ in range(60)}
    assert "The cupboards are being searched." in said
    more = {data.responder.choose("thinking_agent", "en") for _ in range(60)}
    assert "The cupboards are being searched." not in more
    # A remark needs a confirmation it can follow
    kinds = {item.kind for item in data.fresh.remarks()}
    assert kinds == {"thinking_home"}
