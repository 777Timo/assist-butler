"""Radio and music where somebody is talking."""

from homeassistant.core import SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.music import _Found, best, read_stations
from custom_components.assist_butler.responses import load_languages

from .pages import open_page
from .test_fallback import spoken
from .test_interpreter import AI, command
from .test_learning import device, say  # noqa: F401

PACKS = load_languages()
SEARCHES = 512 | 4194304 | 2097152
STATIONS = [
    "Rock Radio, Rock = https://example.org/rock",
    "News = http://example.org/n",
]
OWN = {
    "music_play": ["Playing {title}."],
    "music_stop": ["Stopped."],
    "music_nothing": ["Nothing on. Anything else?"],
    "music_running": ["Already on."],
    "music_not_found": ["No {title}."],
    "volume": ["Set."],
    "volume_up": ["Up."],
    "volume_down": ["Down."],
    "volume_max": ["Max."],
    "volume_min": ["Min."],
    "media_next": ["Next."],
    "media_pause": ["Paused."],
    "media_resume": ["Resumed."],
}


def item(title, kind, number):
    """What Music Assistant finds."""
    return {
        "title": title,
        "media_class": kind,
        "media_content_type": "music",
        "media_content_id": f"some://{kind}/{number}",
    }


FOUND = [
    item("Nena", "artist", 1),
    item("Nana", "artist", 2),
    item("Nena - 99 Luftballons", "album", 3),
    item("Nena - 99 Luftballons", "track", 4),
    item("Evening", "playlist", 5),
]


class Speakers:
    """Two rooms with speakers that remember what they had to do."""

    def __init__(self, hass, device):  # noqa: F811
        self.hass = hass
        self.calls = []
        self.searches = []
        self.device = device("Kitchen")
        self.nowhere = device("Attic")
        for name, area in (
            ("kitchen", "Kitchen"),
            ("simple", "Kitchen"),
            ("den", "Den"),
        ):
            entry = er.async_get(hass).async_get_or_create(
                "media_player", "test", name, suggested_object_id=name
            )
            area_id = ar.async_get(hass).async_get_or_create(area).id
            er.async_get(hass).async_update_entity(entry.entity_id, area_id=area_id)
            self.set(name, "idle")
        for service in (
            "play_media", "media_stop", "media_pause", "media_play",
            "media_next_track", "media_previous_track", "volume_set",
        ):  # fmt: skip
            hass.services.async_register("media_player", service, self._called)
        hass.services.async_register(
            "media_player", "search_media", self._search,
            supports_response=SupportsResponse.ONLY,
        )  # fmt: skip
        self.fails = False

    def set(self, name, state, **attributes):
        """Change a speaker."""
        features = 0 if name == "simple" else SEARCHES
        self.hass.states.async_set(
            f"media_player.{name}",
            state,
            {"supported_features": features, "volume_level": 0.5, **attributes},
        )

    async def _called(self, call):
        if self.fails:
            raise HomeAssistantError("no")
        data = dict(call.data)
        players = [p.split(".")[1] for p in data.pop("entity_id")]
        self.calls.append((call.service, players, data))

    async def _search(self, call):
        self.searches.append(dict(call.data))
        player = call.data["entity_id"]
        return {player if isinstance(player, str) else player[0]: {"result": FOUND}}


@pytest.fixture
async def speakers(home, device):  # noqa: F811
    """Speakers with nothing to do."""
    assert await async_setup_component(home, "media_player", {})
    return Speakers(home, device)


@pytest.fixture
def butler(setup_butler):
    """Set up the butler with music."""

    async def _setup(**options):
        return await setup_butler(
            responses=OWN,
            music_players=[
                "media_player.kitchen",
                "media_player.simple",
                "media_player.den",
            ],
            stations=STATIONS,
            **options,
        )

    return _setup


@pytest.mark.parametrize(
    ("text", "answer", "player", "content"),
    [
        ("Play Nena", "Playing Nena.", "kitchen", "some://artist/1"),
        ("Play 99 Luftballons by Nena in the den.", "Playing 99 Luftballons by Nena.", "den", "some://album/3"),
        ("play the song 99 luftballons", "Playing 99 Luftballons by Nena.", "kitchen", "some://track/4"),
        ("play my playlist evening", "Playing Evening.", "kitchen", "some://playlist/5"),
        ("I want to hear rock", "Playing Rock Radio.", "kitchen", "https://example.org/rock"),
        ("music on", "Playing Rock Radio.", "kitchen", "https://example.org/rock"),
        ("play some music", "Playing Rock Radio.", "kitchen", "https://example.org/rock"),
        ("start the news", "Playing News.", "kitchen", "http://example.org/n"),
        ("put on something by Nena", "Playing Nena.", "kitchen", "some://artist/1"),
    ],
)  # fmt: skip
async def test_play(home, speakers, butler, text, answer, player, content):
    """Stations by name, everything else by searching."""
    await butler()
    assert spoken(await say(home, text, speakers.device)) == answer
    ((service, players, data),) = speakers.calls
    assert (service, players) == ("play_media", [player])
    assert data["media_content_id"] == content
    assert data["enqueue"] == "replace"


@pytest.mark.parametrize(
    "text",
    [
        "start the dishwasher",
        "turn on the lamp",
        "playground",
        "turn on the lights in the kitchen",
    ],
)
async def test_not_music(home, speakers, butler, light_on, text):
    """Other sentences are left alone."""
    await butler()
    await say(home, text, speakers.device)
    assert speakers.calls == speakers.searches == []


async def test_not_here(home, speakers, butler):
    """A room without a speaker has no music, and neither has nobody."""
    entry = await butler()
    music, pack = entry.runtime_data.music, PACKS["en"]
    assert music.understand("Play Nena", pack, speakers.nowhere) is None
    assert music.understand("Play Nena", pack, None) is None
    assert music.understand("Play it", pack, speakers.device) is None
    assert music.understand("Play Nena in the den", pack, None).player.endswith("den")
    # Part of the title
    found = music.understand("Play a night in heaven", pack, speakers.device)
    assert found.title == "a night in heaven"


async def test_not_found(home, speakers, butler):
    """Nothing is played that sounds completely different."""
    await butler()
    assert spoken(await say(home, "Play Beethoven", speakers.device)) == "No Beethoven."
    assert speakers.calls == []


async def test_state_counts(home, speakers, butler):
    """Nobody is told that something happened when it did not."""
    await butler()

    async def answer(text):
        return spoken(await say(home, text, speakers.device))

    first = await say(home, "music off", speakers.device)
    assert spoken(first) == "Nothing on. Anything else?"
    assert first.continue_conversation
    assert await answer("next song") == "Nothing on. Anything else?"
    speakers.calls.clear()

    speakers.set("kitchen", "playing")
    assert await answer("resume the music") == "Already on."
    assert speakers.calls == []
    assert await answer("next song") == "Next."
    assert await answer("pause") == "Paused."
    assert await answer("music off") == "Stopped."
    assert [call[0] for call in speakers.calls] == [
        "media_next_track",
        "media_pause",
        "media_stop",
    ]
    # It has only just stopped, and our answer came out of the same speaker
    speakers.set("kitchen", "idle")
    speakers.set("simple", "playing")
    speakers.set("simple", "idle")
    assert await answer("music off") == "Nothing on. Anything else?"


ROCK = "builtin://radio/https://example.org/rock"


@pytest.mark.parametrize(
    ("text", "playing", "starts"),
    [
        ("radio on", ROCK, False),
        ("play rock", ROCK, False),
        ("music on", ROCK, False),
        ("play the news", ROCK, True),
        ("music on", "some://track/4", False),
        ("radio on", "some://track/4", True),
        ("Play Nena", "some://track/4", True),
        ("play the song 99 luftballons", "some://track/4", False),
    ],
)
async def test_does_not_start_again(home, speakers, butler, text, playing, starts):
    """What is playing already is not started once more."""
    await butler()
    speakers.set("kitchen", "playing", media_content_id=playing)
    said = spoken(await say(home, text, speakers.device))
    assert (said != "Already on.") is starts
    assert bool(speakers.calls) is starts
    speakers.calls.clear()
    # It is still known, but does not play any more
    speakers.set("kitchen", "idle", media_content_id=playing)
    await say(home, text, speakers.device)
    assert [call[0] for call in speakers.calls] == ["play_media"]


async def test_simple_speaker(home, speakers, butler):
    """A station on the other speaker is stopped, and makes room."""
    await butler()
    speakers.set("simple", "playing")
    assert spoken(await say(home, "pause", speakers.device)) == "Paused."
    assert speakers.calls == [("media_stop", ["simple"], {})]
    speakers.calls.clear()
    await say(home, "Play Nena", speakers.device)
    assert [call[:2] for call in speakers.calls] == [
        ("media_stop", ["simple"]),
        ("play_media", ["kitchen"]),
    ]


@pytest.mark.parametrize(
    ("text", "before", "after", "answer"),
    [
        ("louder", 0.5, 0.6, "Up."),
        ("louder", 0.2, 0.25, "Up."),
        ("louder", 1.0, None, "Max."),
        ("quieter", 0.5, 0.4, "Down."),
        ("quieter", 0.1, 0.05, "Down."),
        ("quieter", 0.05, None, "Min."),
    ],
)
async def test_volume(home, speakers, butler, text, before, after, answer):
    """In steps, and honest at the ends."""
    await butler()
    speakers.set("kitchen", "playing", volume_level=before)
    assert spoken(await say(home, text, speakers.device)) == answer
    levels = [call[2]["volume_level"] for call in speakers.calls]
    assert levels == ([] if after is None else [after])


async def test_failure(home, speakers, butler):
    """If the speaker does not want to, that is what is said."""
    await butler()
    speakers.fails = True
    result = await say(home, "music on", speakers.device)
    assert result.response.error_code == "failed_to_handle"
    assert "Playing" not in spoken(result)


async def test_with_an_ai(home, speakers, butler, ai):
    """The AI may ask for music, too."""
    await butler(interpreter=AI)
    ai.answers = [command("Play Nena")]
    result = await say(home, "I am in the mood for that balloon lady", speakers.device)
    assert spoken(result) == "Playing Nena."
    assert "Play {text}" in ai.asked[0]


async def test_automations_come_first(home, speakers, butler):
    """Somebody's own automation is not taken over."""
    assert await async_setup_component(
        home,
        "automation",
        {
            "automation": {
                "triggers": {"trigger": "conversation", "command": "play {what}"},
                "actions": {"set_conversation_response": "Mine."},
            }
        },
    )
    entry = await butler()
    assert spoken(await say(home, "Play Nena", speakers.device)) == "Mine."
    assert speakers.calls == []
    found = await async_examine(home, entry, "music off", speakers.device)
    assert (found.key, found.values["what"]) == ("music", "off")
    assert found.understood
    assert speakers.calls == []


async def test_settings(home, speakers, setup_butler):
    """Off by default; a station needs a name and an address."""
    entry = await setup_butler()
    assert not entry.runtime_data.music.wanted
    flows = home.config_entries.options
    step = await open_page(home, entry, "music")
    players = {"music_players": ["media_player.kitchen"]}
    step = await flows.async_configure(
        step["flow_id"], {**players, "stations": ["Rock"]}
    )
    assert step["errors"] == {"stations": "invalid_station"}
    assert step["description_placeholders"] == {"text": "Rock"}
    step = await flows.async_configure(
        step["flow_id"], {**players, "stations": [*STATIONS, " "]}
    )
    assert step["type"] is FlowResultType.CREATE_ENTRY
    await home.async_block_till_done()
    assert entry.options["stations"] == STATIONS
    assert entry.runtime_data.music.wanted


@pytest.mark.parametrize(
    ("text", "action", "what"),
    [
        ("Spiele Nena", "play", "Nena"),
        ("Spielrock Radio", "play", "Rock Radio"),
        ("Spüllradio", "play", "Rock Radio"),
        ("Spüll Rock", "play", "Rock Radio"),
        ("Spüllampe an", None, None),
        ("Spüle das Geschirr", None, None),
        ("Spielzeug aufräumen", None, None),
        ("Spielst du mit", None, None),
        ("Ich möchte Rock hören", "play", "Rock Radio"),
        ("Ich möchte nichts hören", None, None),
        ("Mach mal was von Nena an", "play", "Nena"),
        ("Mach das Licht an", None, None),
        ("Starte die Spülmaschine", None, None),
        ("Radio an in der Küche", "play", "Rock Radio"),
        ("Musik aus", "stop", ""),
        ("Mach die Musik leiser", "softer", ""),
        ("Spiel weiter", "resume", ""),
        ("Nächstes Lied", "next", ""),
    ],
)
async def test_german(home, speakers, butler, text, action, what):
    """What is really said here."""
    ar.async_get(home).async_update(
        ar.async_get(home).async_get_area_by_name("Kitchen").id, name="Küche"
    )
    entry = await butler()
    found = entry.runtime_data.music.understand(text, PACKS["de"], speakers.device)
    assert (found and found.action) == action
    if found:
        assert (found.station.names[0] if found.station else found.title) == what


def test_best():
    """What sounds closest wins, and playlists before artists."""
    items = [
        _Found("Nana", "", "artist", "1", "music"),
        _Found("Nena", "", "artist", "2", "music"),
        _Found("Nena", "Nena", "album", "3", "music"),
        _Found("Nena", "", "playlist", "4", "music"),
    ]
    assert best(items, ["nena"], None).content_id == "4"
    assert best(items, ["nena"], "artist").content_id == "2"
    assert best(items, ["Beethoven"], None) is None


async def test_my_playlist(home, speakers, butler):
    """ "My evening" is the playlist "Evening"."""
    await butler()
    said = spoken(await say(home, "play my evening", speakers.device))
    assert said == "Playing Evening."
    assert [s.get("media_filter_classes") for s in speakers.searches] == [
        None,
        None,
        ["playlist"],
    ]


def test_stations():
    """Empty lines do not matter."""
    first, second = read_stations(["", *STATIONS])
    assert first.names == ("Rock Radio", "Rock")
    assert second.url == "http://example.org/n"
