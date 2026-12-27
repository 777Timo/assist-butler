"""Building blocks, checking sentences and trying them out."""

import json
from pathlib import Path

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.assist_butler.blocks import CHOICES, KINDS, BlockError, calls
from custom_components.assist_butler.examine import (
    async_examine,
    clashes,
    sample,
    variants,
)
from custom_components.assist_butler.responses import load_languages

from .pages import open_page
from .test_fallback import spoken
from .test_learning import say
from .test_phrases import phrase
from .test_switching import add

SONG = {"media_content_id": "library://playlist/25", "media_content_type": "playlist"}


@pytest.fixture
def players(home):
    """The same kind of player in two rooms, and a satellite in one of them."""
    owner = MockConfigEntry()
    owner.add_to_hass(home)
    areas, registry = ar.async_get(home), er.async_get(home)
    for name in ("Office", "Bedroom"):
        area = areas.async_get_or_create(name)
        entity = registry.async_get_or_create(
            "media_player", "music", name, suggested_object_id=name.lower()
        )
        registry.async_update_entity(entity.entity_id, area_id=area.id)
        home.states.async_set(entity.entity_id, "idle", {"friendly_name": name})
    devices = dr.async_get(home)
    device = devices.async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "sat")}
    )
    devices.async_update_device(
        device.id, area_id=areas.async_get_area_by_name("Office").id
    )
    registry.async_get_or_create(
        "assist_satellite", "test", "s", suggested_object_id="s", device_id=device.id
    )
    return device.id


class Dialog:
    """Click through the settings."""

    def __init__(self, home, entry):
        self.flow, self.entry, self.home = home.config_entries.options, entry, home

    async def start(self, page="phrases"):
        self.step = await open_page(self.home, self.entry, page)
        return self.step

    async def go(self, page):
        return await self.fill(next_step_id=page)

    async def fill(self, **values):
        self.step = await self.flow.async_configure(self.step["flow_id"], values)
        await self.home.async_block_till_done()
        return self.step

    @property
    def overview(self):
        return self.step["description_placeholders"]["overview"]


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        (
            {"type": "light", "do": "on", "brightness": 30, "target": {"area_id": "a"}},
            [("light", "turn_on", {"entity_id": ["light.desk"], "brightness_pct": 30})],
        ),
        (
            {"type": "cover", "do": "position", "position": 0, "target": "cover"},
            [
                (
                    "cover",
                    "set_cover_position",
                    {"entity_id": ["cover.blind"], "position": 0},
                )
            ],
        ),
        (
            {
                "type": "climate",
                "do": "heat",
                "temperature": 21.5,
                "entities": ["climate.x"],
            },
            [
                (
                    "climate",
                    "set_hvac_mode",
                    {"entity_id": ["climate.x"], "hvac_mode": "heat"},
                ),
                (
                    "climate",
                    "set_temperature",
                    {"entity_id": ["climate.x"], "temperature": 21.5},
                ),
            ],
        ),
        (
            {
                "type": "climate",
                "do": "off",
                "temperature": 20,
                "entities": ["climate.x"],
            },
            [
                (
                    "climate",
                    "set_hvac_mode",
                    {"entity_id": ["climate.x"], "hvac_mode": "off"},
                )
            ],
        ),
        (
            {"type": "device", "do": "on", "entities": ["vacuum.v", "switch.s"]},
            [
                ("switch", "turn_on", {"entity_id": ["switch.s"]}),
                ("vacuum", "start", {"entity_id": ["vacuum.v"]}),
            ],
        ),
        (
            {"type": "scene", "entities": ["script.night"]},
            [("script", "turn_on", {"entity_id": ["script.night"]})],
        ),
    ],
)
async def test_calls(home, setup_butler, block, expected):
    """What Home Assistant is told to do."""
    entry = await setup_butler()
    add(home, "light.desk", "Desk")
    # Only lights, even though the area has more
    add(home, "switch.heater", "Heater")
    if target := block.get("target"):
        place = (
            {"area_id": [ar.async_get(home).async_get_area_by_name("Office").id]}
            if isinstance(target, dict)
            else {"entity_id": ["cover.blind"]}
        )
        block = {**block, "target": place}
    assert calls(home, entry, block, None) == expected


async def test_gates_and_excluded_are_left_out(home, setup_butler):
    """An area may have a garage door, or something with the label."""
    label = lr.async_get(home).async_create("No").label_id
    entry = await setup_butler(never_labels=[label])
    add(home, "cover.office", "Blind")
    add(home, "cover.big", "Big door", device_class="garage")
    office = ar.async_get(home).async_get_area_by_name("Office").id
    block = {"type": "cover", "do": "open", "target": {"area_id": [office]}}
    assert calls(home, entry, block, None) == [
        ("cover", "open_cover", {"entity_id": ["cover.office"]})
    ]
    er.async_get(home).async_update_entity("cover.office", labels={label})
    with pytest.raises(BlockError):
        calls(home, entry, block, None)


async def test_music_follows(home, setup_butler, players):
    """Where somebody speaks, or always the same player."""
    entry = await setup_butler()
    media = {"entity_id": "media_player.bedroom", **SONG}

    def player(device, **extra):
        block = {"type": "music", "media": media, **extra}
        ((_, _, data),) = calls(home, entry, block, device)
        assert data["media_content_id"] == SONG["media_content_id"]
        return data["entity_id"]

    assert player(players, here=True) == "media_player.office"
    assert player(players) == "media_player.bedroom"
    assert player(None, here=True) == "media_player.bedroom"
    # Not in another room instead
    home.states.async_set("media_player.office", "unavailable")
    with pytest.raises(BlockError):
        player(players, here=True)


async def test_one_failure_does_not_stop_the_rest(home, setup_butler, light_on):
    """But it is not kept quiet."""
    blocks = [
        {"type": "device", "do": "on", "entities": ["fan.none"]},
        {"type": "light", "do": "on", "target": {"entity_id": ["light.lamp"]}},
    ]
    await setup_butler(
        style="neutral", phrases=[phrase("cosy", blocks=blocks, replies=["Enjoy."])]
    )
    assert spoken(await say(home, "cosy")) not in ("Enjoy.", "")
    assert light_on[0].data["entity_id"] == ["light.lamp"]


async def test_dialog(home, setup_butler, light_on, players):
    """From a sentence to a tested, saved entry, and all the way back."""
    entry = await setup_butler(style="neutral")
    d = Dialog(home, entry)
    assert (await d.start())["step_id"] == "phrase_sentences"
    assert (await d.fill(sentences=["(oops"]))["errors"] == {
        "sentences": "invalid_command"
    }
    assert (await d.fill(sentences=[" "]))["errors"] == {"sentences": "no_sentence"}
    assert (await d.fill(sentences=["Play my music"]))["step_id"] == "phrase_variants"
    step = await d.fill(variants=["(play|start) my music"])
    assert step["type"] is FlowResultType.MENU
    assert "(play|start) my music" in d.overview
    # Nothing to save yet
    assert (await d.go("phrase_save"))["type"] is FlowResultType.MENU
    assert "nothing to save" in d.overview

    await d.go("phrase_commands")
    await d.fill(commands=["Paint the shed", "Turn on Lamp"])
    assert "„Paint the shed“ – ❌" in d.overview
    assert "„Turn on Lamp“ – ✅" in d.overview
    await d.go("phrase_commands")
    await d.fill()

    await d.go("block_light")
    await d.fill(target={"entity_id": ["light.lamp"]}, do="on", brightness=30)
    assert "1. Lights on: Lamp (30 %)" in d.overview
    await d.go("block_cover")
    # Changed their mind
    await d.fill(do="open")
    assert "2." not in d.overview
    assert not light_on

    await d.go("phrase_try")
    await d.fill(satellite="assist_satellite.s")
    assert "Tried out: Reply: Done." in d.overview
    assert light_on[0].data["brightness_pct"] == 30
    assert "phrases" not in entry.options
    step = await d.go("phrase_save")
    assert step["type"] is FlowResultType.CREATE_ENTRY
    json.dumps(dict(entry.options))
    assert spoken(await say(home, "start my music")) == "Done."
    assert len(light_on) == 2

    # Change the block, but do not save: nothing happens
    await d.start()
    await d.fill(phrase="0")
    await d.go("block_change")
    assert (await d.fill(block="0"))["step_id"] == "block_light"
    await d.fill(target={"entity_id": ["light.lamp"]}, do="off")
    assert "Lights off: Lamp" in d.overview
    assert entry.options["phrases"][0]["blocks"][0]["do"] == "on"
    await d.go("block_change")
    await d.fill(block="0")
    await d.fill(do="on", remove=True)
    assert "Nothing yet" in d.overview

    await d.start()
    await d.fill(phrase="new")
    await d.fill(sentences=["my music"])
    await d.go("phrase_replies")
    await d.fill(replies=["Hi!", " "])
    await d.go("phrase_save")
    assert entry.options["phrases"][1]["replies"] == ["Hi!"]

    await d.start()
    await d.fill(phrase="0")
    await d.go("phrase_delete")
    assert len(entry.options["phrases"]) == 2
    await d.fill()
    assert [p["sentences"] for p in entry.options["phrases"]] == [["my music"]]


async def test_dialog_refuses(home, setup_butler):
    """Gates, missing numbers and broken actions."""
    add(home, "switch.yard", "Yard gate opener")
    d = Dialog(home, await setup_butler())
    await d.start()
    await d.fill(sentences=["go"])
    await d.go("block_device")
    step = await d.fill(entities=["switch.yard"], do="on")
    assert step["errors"] == {"base": "gate"}
    await d.fill(do="on")
    await d.go("block_cover")
    step = await d.fill(target={"entity_id": ["cover.blind"]}, do="position")
    assert step["errors"] == {"position": "no_number"}
    await d.fill(do="open")
    await d.go("phrase_actions")
    step = await d.fill(actions=[{"nonsense": 1}])
    assert step["errors"] == {"actions": "invalid_actions"}


async def test_old_entries_stay(home, setup_butler):
    """Entries from before the building blocks can be opened and saved."""
    old = phrase("Hello", replies=["Hi!"])
    entry = await setup_butler(phrases=[old])
    d = Dialog(home, entry)
    await d.start()
    await d.fill(phrase="0")
    await d.go("phrase_save")
    assert entry.options["phrases"] == [{**old, "blocks": []}]


async def test_examine(home, setup_butler, light_on):
    """Who takes a sentence, without doing anything."""
    ran = async_mock_service(home, "test", "ran")
    config = [
        {
            "alias": name,
            "triggers": {"trigger": "conversation", "command": command},
            "actions": {"action": "test.ran"},
        }
        for name, command in (("Party", "party time"), ("Music", "play {what}"))
    ]
    assert await async_setup_component(home, "automation", {"automation": config})
    add(home, "light.desk", "Desk lamp")
    entry = await setup_butler(
        phrases=[phrase("good night", replies=["-"])], suggest="switching"
    )

    async def key(text):
        return (await async_examine(home, entry, text)).key

    assert await key("Good night!") == "phrase"
    assert await key("party time") == "trigger"
    found = await async_examine(home, entry, "play my favourites")
    assert found.key == "trigger_any"
    assert found.values == {"name": "Music", "heard": "my favourites"}
    assert await key("turn on Lamp") == "intent"
    assert await key("turn on the desk lamp") == "offer"
    assert await key("yeah") == "chatter"
    assert await key("paint the shed") == "nobody"
    assert not ran
    assert not light_on
    # Asking does not spoil the real thing
    await say(home, "turn on Lamp")
    assert len(light_on) == 1


async def test_test_page(home, setup_butler, ai, light_on):
    """The result is shown in the form, and the AI is not bothered."""
    home.states.async_set("ai_task.test", "unknown")
    d = Dialog(home, await setup_butler(interpreter="ai_task.test"))
    await d.start("test")
    step = await d.fill(sentence="turn on Lamp")
    assert "✅" in step["description_placeholders"]["result"]
    step = await d.fill(sentence="it is gloomy in here")
    assert "The AI would" in step["description_placeholders"]["result"]
    assert not ai.asked
    assert not light_on
    assert (await d.fill())["type"] is FlowResultType.MENU


def test_sentences():
    """Samples, usual variants and sentences that are taken."""
    assert sample("[we are] going to (bed|sleep)") == "going to bed"
    assert sample("(a [b]|c) d") == "a d"
    pairs = load_languages()["de"]["word_pairs"]
    assert variants(["Spiel meine Musik", "Guten Abend", "(a|b)"], pairs) == [
        "(spiel|spiele) meine Musik"
    ]
    others = [phrase("[all] lights (on|off)")]
    assert clashes(["Lights on", "blinds"], others) == [
        ("Lights on", "[all] lights (on|off)")
    ]


@pytest.mark.parametrize("language", ["de", "en"])
def test_texts_are_complete(language):
    """Every choice has a name, in the overview and in the form."""
    root = Path(__file__).parent.parent / "custom_components/assist_butler"
    strings = json.loads((root / f"translations/{language}.json").read_text("utf-8"))
    words = load_languages()[language]["dialog"]["blocks"]
    assert set(KINDS) < set(words)
    menu = strings["options"]["step"]["phrase"]["menu_options"]
    for kind in KINDS:
        assert f"block_{kind}" in menu
        assert f"block_{kind}" in strings["options"]["step"]
    for kind, choices in CHOICES.items():
        assert set(choices) <= set(words["do"])
        assert set(strings["selector"][f"do_{kind}"]["options"]) == set(choices)
    assert set(load_languages()["en"]["dialog"]["findings"]) == set(
        load_languages()[language]["dialog"]["findings"]
    )


async def test_music_only_on_players(home, setup_butler, players):
    """Not everything in the room plays music, and not every player can search."""
    await async_setup_component(home, "media_player", {})
    office = ar.async_get(home).async_get_area_by_name("Office")
    add(home, "light.desk", "Desk", exposed=True, supported_features=0)
    add(home, "media_player.radio", "Radio", exposed=True, supported_features=512)
    for entity_id in ("light.desk", "media_player.radio"):
        er.async_get(home).async_update_entity(entity_id, area_id=office.id)
    entry = await setup_butler()
    sentence = "play rock in the office"
    found = await async_examine(home, entry, sentence)
    assert found.key != "intent"
    add(
        home,
        "media_player.library",
        "Library",
        exposed=True,
        supported_features=512 | 4194304,
    )
    er.async_get(home).async_update_entity("media_player.library", area_id=office.id)
    found = await async_examine(home, entry, sentence)
    assert (found.key, found.values["name"]) == ("intent", "Library")
