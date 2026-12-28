"""A speaker to play on and one to turn down for each voice device, and "stop"."""

from datetime import timedelta

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.assist_butler.responses import load_languages
from custom_components.assist_butler.volume import Volumes

from .pages import open_page
from .test_fallback import spoken
from .test_interpreter import AI, command
from .test_learning import device, say  # noqa: F401
from .test_music import OWN, STATIONS, butler, speakers  # noqa: F401

SATELLITE = "assist_satellite.kitchen"
DEN = "media_player.den"


@pytest.fixture
def satellite(home, speakers):  # noqa: F811
    """The voice device in the kitchen."""
    er.async_get(home).async_get_or_create(
        "assist_satellite",
        "test",
        "kitchen",
        suggested_object_id="kitchen",
        device_id=speakers.device,
    )
    home.states.async_set(SATELLITE, "idle")


async def go(home, *states):
    """What the satellite does."""
    for state in states:
        home.states.async_set(SATELLITE, state)
        await home.async_block_till_done()


async def later(home, seconds=3):
    """Let time pass."""
    async_fire_time_changed(home, dt_util.utcnow() + timedelta(seconds=seconds))
    await home.async_block_till_done()


def volumes(speakers):  # noqa: F811
    """All volumes that were set."""
    return [
        (players[0], data["volume_level"])
        for service, players, data in speakers.calls
        if service == "volume_set"
    ]


async def test_plays_elsewhere(home, speakers, satellite, butler):  # noqa: F811
    """The picked speaker is used, even from another room."""
    await butler(voices={SATELLITE: {"play": DEN}})
    await say(home, "radio on", speakers.device)
    assert speakers.calls[-1][:2] == ("play_media", ["den"])
    speakers.set("den", "unavailable")
    await say(home, "radio on", speakers.device)
    assert speakers.calls[-1][:2] == ("play_media", ["kitchen"])


async def test_without_a_list(home, speakers, satellite, setup_butler):  # noqa: F811
    """A picked speaker is enough to play music."""
    await setup_butler(stations=STATIONS, voices={SATELLITE: {"play": DEN}})
    await say(home, "radio on", speakers.device)
    assert speakers.calls[-1][:2] == ("play_media", ["den"])


async def test_turns_down_the_picked_one(
    home,
    speakers,  # noqa: F811
    satellite,
    butler,  # noqa: F811
):
    """The speaker is quiet while somebody talks, although it is elsewhere."""
    await butler(voices={SATELLITE: {"play": DEN, "quiet": [DEN]}})
    # Nothing to be heard
    await go(home, "listening", "idle")
    await later(home)
    assert volumes(speakers) == []
    speakers.set("den", "playing")
    await go(home, "listening", "processing", "responding", "idle")
    assert volumes(speakers) == [("den", 0.05)]
    await later(home)
    assert volumes(speakers) == [("den", 0.05), ("den", 0.5)]


async def test_speaker_that_reports_nothing(
    home,
    speakers,  # noqa: F811
    satellite,
    butler,  # noqa: F811
):
    """It always says 50 percent, but every "quieter" makes it quieter."""
    await butler(voices={SATELLITE: {"play": DEN, "quiet": [DEN]}})
    speakers.set("den", "playing")
    for expected in (0.4, 0.3, 0.25):
        speakers.calls.clear()
        await go(home, "listening", "processing")
        assert spoken(await say(home, "quieter", speakers.device)) == "Down."
        # Not while somebody is talking
        assert volumes(speakers) == [("den", 0.05)]
        await go(home, "responding", "idle")
        await later(home)
        assert volumes(speakers) == [("den", 0.05), ("den", expected)]
    speakers.calls.clear()
    assert spoken(await say(home, "volume 10 percent", speakers.device)) == "Set."
    assert spoken(await say(home, "louder", speakers.device)) == "Up."
    assert volumes(speakers) == [("den", 0.1), ("den", 0.15)]


async def test_stopped_meanwhile(home, speakers, satellite, butler):  # noqa: F811
    """After "stop" the volume is as before."""
    await butler(voices={SATELLITE: {"play": DEN, "quiet": [DEN]}})
    speakers.set("den", "playing")
    await go(home, "listening", "processing")
    assert spoken(await say(home, "stop", speakers.device)) == "Stopped."
    speakers.set("den", "idle")
    await go(home, "idle")
    await later(home)
    assert volumes(speakers) == [("den", 0.05), ("den", 0.5)]


async def test_volumes(home, speakers, freezer):  # noqa: F811
    """What counts is the last one who changed it."""
    known = Volumes(home)
    assert known.level(DEN) == 0.5
    assert known.level("media_player.none") is None
    await known.async_set(DEN, 0.2)
    assert known.level(DEN) == 0.2
    # The old value once more, then ours, a little rounded
    speakers.set("den", "playing", volume_level=0.5)
    await home.async_block_till_done()
    assert known.level(DEN) == 0.2
    speakers.set("den", "playing", volume_level=0.21)
    await home.async_block_till_done()
    assert known.level(DEN) == 0.2
    # Somebody turned the knob
    speakers.set("den", "playing", volume_level=0.7)
    await home.async_block_till_done()
    assert known.level(DEN) == 0.7
    await known.async_set(DEN, 0.2)
    known.async_stop()
    assert known.level(DEN) == 0.7


@pytest.mark.parametrize(
    "text", ["Stop.", "stopp", "Ruhe jetzt!", "Aus.", "Halt die Klappe", "Es reicht."]
)
async def test_hush_in_german(home, speakers, butler, text):  # noqa: F811
    """Stops the music. Without music it says nothing."""
    home.config.language = "de"
    await butler()
    result = await say(home, text, speakers.device, language="de")
    assert spoken(result) == ""
    assert not result.continue_conversation
    assert speakers.calls == []
    speakers.set("kitchen", "playing")
    result = await say(home, text, speakers.device, language="de")
    assert spoken(result) == "Stopped."
    assert not result.continue_conversation
    assert speakers.calls[-1][0] == "media_stop"


async def test_hush_ends_a_conversation(home, speakers, butler):  # noqa: F811
    """After "Anything else?" both "stop" and "thanks" are the end."""
    await butler()
    for text in ("stop", "off", "thanks", "never mind"):
        first = await say(home, "music off", speakers.device)
        assert first.continue_conversation
        last = await say(
            home, text, speakers.device, conversation_id=first.conversation_id
        )
        assert spoken(last) == ""
        assert not last.continue_conversation


async def test_hush_ends_a_question(home, speakers, butler, ai):  # noqa: F811
    """ "Stop" is no answer, but "off" may be one."""
    ask = {"kind": "question", "question": "Which lamp?"}
    await butler(interpreter=AI)
    for text, asked in (("stop", 0), ("off", 1)):
        ai.answers = [ask]
        first = await say(home, "the lamp thing please", speakers.device)
        assert spoken(first) == "Which lamp?"
        before = len(ai.asked)
        ai.answers = [command("turn off the lights")]
        await say(home, text, speakers.device, conversation_id=first.conversation_id)
        assert len(ai.asked) - before == asked


def test_words_are_normal():
    """Words with signs in them would never be found."""
    for pack in load_languages().values():
        for words in pack["hush"].values():
            assert all(
                w == w.casefold() and w.replace(" ", "").isalnum() for w in words
            )


async def test_settings(home, speakers, satellite, setup_butler):  # noqa: F811
    """Pick a voice device, then its speakers, and take them back."""
    entry = await setup_butler()
    flows = home.config_entries.options
    step = await open_page(home, entry, "voices")
    assert step["description_placeholders"]["list"].startswith("Nothing")
    step = await flows.async_configure(step["flow_id"], {"satellite": SATELLITE})
    assert step["step_id"] == "voice"
    await flows.async_configure(step["flow_id"], {"play": DEN, "quiet": [DEN]})
    await home.async_block_till_done()
    assert entry.options["voices"] == {SATELLITE: {"play": DEN, "quiet": [DEN]}}
    numbers = [s for s in home.states.async_entity_ids("number") if "den" in s]
    assert len(numbers) == 1
    step = await open_page(home, entry, "voices")
    assert "den" in step["description_placeholders"]["list"]
    step = await flows.async_configure(step["flow_id"], {"satellite": SATELLITE})
    await flows.async_configure(step["flow_id"], {})
    await home.async_block_till_done()
    assert entry.options["voices"] == {}
