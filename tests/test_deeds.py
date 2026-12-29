""" "Back" and "once more": about what was done last."""

import asyncio

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, State
from homeassistant.setup import async_setup_component
import pytest

from custom_components.assist_butler import deeds
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_follow import DESK, LAMP, lights  # noqa: F401
from .test_learning import device, say  # noqa: F401
from .test_phrase_rooms import phrase

PACKS = load_languages()
TV = "media_player.box"


async def talk(home, place, *texts):
    """One conversation after the other, unless something was asked."""
    conversation = None
    for text in texts:
        result = await say(home, text, device_id=place, conversation_id=conversation)
        await home.async_block_till_done()
        conversation = result.conversation_id if result.continue_conversation else None
    return result


@pytest.fixture
def box(home):
    """A television that changes its channel."""
    log = []

    def put(source, state="playing", volume=0.3):
        home.states.async_set(
            TV,
            state,
            {
                "friendly_name": "Box",
                "source": source,
                "media_channel": source,
                "volume_level": volume,
            },
        )

    async def select(call):
        log.append(call.data["source"])
        put(call.data["source"])

    home.services.async_register("media_player", "select_source", select)
    put("One")
    home.box = put
    return log


def channel(**what):
    """The own sentence for that."""
    return phrase(
        "Go to channel {name}",
        actions=[
            {
                "action": "media_player.select_source",
                "target": {"entity_id": TV},
                "data": {"source": "{{ slots.name | title }}"},
            }
        ],
        replies=["Okay."],
        **what,
    )


@pytest.mark.parametrize(
    ("language", "text", "wish"),
    [
        ("de", "Zurück.", "undo"),
        ("de", "Mach's rückgängig", "undo"),
        ("de", "Mach’s rückgängig!", "undo"),
        ("de", "Mach das bitte rückgängig", "undo"),
        ("de", "Rückgängig machen", "undo"),
        ("de", "Schalte wieder zurück", "undo"),
        ("de", "Macht das rückgängig.", "undo"),
        ("de", "Rückängig.", "undo"),
        ("de", "Mach es wieder rückgänig", "undo"),
        ("de", "Mach das Licht rückgängig", "undo"),
        ("de", "Macht das nochmal", "again"),
        ("de", "Nochma", "again"),
        ("de", "Normal", None),
        ("de", "Das ist abhängig", None),
        ("de", "Mach das Licht wieder an", None),
        ("de", "Kann man den Kauf rückgängig machen", None),
        ("de", "Nochmal", "again"),
        ("de", "Noch mal bitte.", "again"),
        ("de", "Mach's nochmal", "again"),
        ("de", "Mach das noch einmal", "again"),
        ("de", "Und nochmal", "again"),
        ("de", "Wann kommt Tom zurück", None),
        ("de", "Zurück zum Sender", None),
        ("de", "Mach das Licht nochmal an", None),
        ("de", "Abbrechen", None),
        ("en", "Go back", "undo"),
        ("en", "Undo that, please", "undo"),
        ("en", "Do it again", "again"),
        ("en", "Turn it off again", None),
        ("en", "When is Tom back", None),
    ],
)
def test_understand(language, text, wish):
    assert deeds.understand(text, PACKS[language]) == wish


async def test_undo_light(home, setup_butler, lights, device):  # noqa: F811
    """It asks first, and only what was changed is put back."""
    home.states.async_set("sun.sun", "below_horizon")
    await setup_butler()
    place = device("Kitchen")
    result = await talk(home, place, "turn on Lamp", "back")
    assert spoken(result) == "Shall I turn the lamp off again?"
    assert result.continue_conversation
    assert home.states.get(LAMP).state == "on"
    await talk(home, place, "back", "yes")
    assert home.states.get(LAMP).state == "off"
    assert home.states.get(DESK).state == "on"
    # Nothing left to come back to
    result = await talk(home, place, "back")
    assert not result.continue_conversation
    assert "switched anything" in spoken(result)


@pytest.mark.parametrize("answer", ["no", "cancel", "stop"])
async def test_not_undone(home, setup_butler, lights, device, answer):  # noqa: F811
    home.states.async_set("sun.sun", "below_horizon")
    await setup_butler()
    place = device("Kitchen")
    await talk(home, place, "turn on Lamp", "undo")
    result = await talk(home, place, "undo", answer)
    assert home.states.get(LAMP).state == "on"
    assert not result.continue_conversation


async def test_channel(home, setup_butler, box, device):  # noqa: F811
    """Two channels further, and back again one by one."""
    await setup_butler(phrases=[channel()])
    place = device("Kitchen")
    await talk(home, place, "Go to channel two")
    await talk(home, place, "Go to channel three")
    result = await talk(home, place, "back")
    assert spoken(result) == "Shall I switch back to Two?"
    await talk(home, place, "back", "yes")
    assert box == ["Two", "Three", "Two"]
    await talk(home, place, "back", "yes")
    assert box[-1] == "One"


async def test_through_a_script(home, setup_butler, box, device):  # noqa: F811
    """A script that is started has a context of its own."""
    sequence = [
        {
            "action": "media_player.select_source",
            "target": {"entity_id": TV},
            "data": {"source": "Two"},
        }
    ]
    await async_setup_component(
        home, "script", {"script": {"zap": {"sequence": sequence}}}
    )
    start = {"action": "script.turn_on", "target": {"entity_id": "script.zap"}}
    await setup_butler(phrases=[phrase("Zap", actions=[start], replies=["Okay."])])
    place = device("Kitchen")
    await talk(home, place, "Zap")
    assert box == ["Two"]
    await talk(home, place, "back", "yes")
    assert box == ["Two", "One"]


async def test_again_elsewhere(home, setup_butler, box, device):  # noqa: F811
    """Said in another room and confirmed. That is not asked twice."""
    from homeassistant.helpers import area_registry as ar

    area = ar.async_get(home).async_get_or_create("Garage").id
    await setup_butler(phrases=[channel(areas=[area])])
    place = device("Kitchen")
    await talk(home, place, "Go to channel two", "yes")
    home.box("One")
    result = await talk(home, place, "once more")
    # Not: Shall I do "yes" again?
    assert "Go to channel two" in spoken(result)
    await talk(home, place, "once more", "yes")
    assert box == ["Two", "Two"]


def lit(entity_id, state, **attributes):
    return State(entity_id, state, attributes)


@pytest.mark.parametrize(
    ("sentence", "way", "expected"),
    [
        (
            "Deckenlicht an.",
            deeds.Way([lit("light.a", "off")]),
            "Soll ich das Deckenlicht wieder ausschalten?",
        ),
        (
            "Schalte die Stehlampe aus",
            deeds.Way([lit("light.a", "on")]),
            "Soll ich die Stehlampe wieder einschalten?",
        ),
        (
            "zu dunkel",
            deeds.Way([lit("light.a", "on", brightness=77)], dimmed=True),
            "Soll ich das Licht wieder auf 30 Prozent stellen?",
        ),
        (
            "licht im bad an",
            deeds.Way([lit("light.a", "off"), lit("light.b", "off")]),
            "Soll ich das Licht im bad wieder ausschalten?",
        ),
        (
            "Rollladen runter",
            deeds.Way([lit("cover.a", "open", current_position=100)]),
            "Soll ich den Rollladen wieder öffnen?",
        ),
        (
            "Alles zu",
            deeds.Way([lit("cover.a", "open"), lit("cover.b", "closed")]),
            "Soll ich die Rollläden wieder so einstellen wie vorher?",
        ),
        (
            "Heizung auf 23 Grad",
            deeds.Way(calls=[("set_temperature", "climate.a", {"temperature": 21.5})]),
            "Soll ich die Heizung wieder auf 21,5 Grad stellen?",
        ),
        (
            "Schalte auf ZDF",
            deeds.Way(calls=[("select_source", TV, {"source": "ProSieben HD"})]),
            "Soll ich wieder auf ProSieben HD schalten?",
        ),
        (
            "lauter",
            deeds.Way(volumes={TV: 0.2}),
            "Soll ich die Lautstärke wieder auf 20 Prozent stellen?",
        ),
        # Too much for one question
        (
            "Filmabend",
            deeds.Way([lit("light.a", "on"), lit("cover.a", "open")]),
            None,
        ),
        ("Grill an", deeds.Way([lit("switch.a", "off")]), None),
    ],
)
def test_question(sentence, way, expected):
    """What it was like before, in the words of whoever asks."""
    deed = deeds.Deed("x", sentence, 0)
    words = PACKS["de"]["deeds"]
    assert deeds.question(deed, way, words, ["Bad", "Küche"]) == expected


def test_misheard():
    """Named after what it was understood as."""
    deed = deeds.Deed("x", "Deckenlist an", 0)
    deed.commands = ("Schalte das Deckenlicht im Bad an",)
    way = deeds.Way([lit("light.a", "off")])
    asked = deeds.question(deed, way, PACKS["de"]["deeds"], ["Bad"])
    assert asked == "Soll ich das Deckenlicht wieder ausschalten?"


async def test_other_room(home, setup_butler, lights, device):  # noqa: F811
    """Every room has its own past."""
    await setup_butler()
    home.states.async_set("sun.sun", "below_horizon")
    await talk(home, device("Kitchen"), "turn on Lamp")
    result = await talk(home, device("Bathroom"), "back")
    assert not result.continue_conversation


async def test_already_on(home, setup_butler, lights, device):  # noqa: F811
    """What changed nothing is not the last thing somebody did."""
    home.states.async_set("sun.sun", "below_horizon")
    await setup_butler()
    place = device("Kitchen")
    await talk(home, place, "turn on Lamp")
    await talk(home, place, "turn on Desk")
    assert "the lamp off" in spoken(await talk(home, place, "back"))


async def test_lock(home, setup_butler, device):  # noqa: F811
    """Never for a door."""
    calls = []
    home.states.async_set("lock.front", "locked", {"friendly_name": "Front"})
    async_expose_entity(home, "conversation", "lock.front", True)

    async def unlock(call):
        calls.append(call.service)
        home.states.async_set("lock.front", "unlocked")

    for service in ("lock", "unlock"):
        home.services.async_register("lock", service, unlock)
    action = {"action": "lock.unlock", "target": {"entity_id": "lock.front"}}
    await setup_butler(phrases=[phrase("Open sesame", actions=[action])])
    place = device("Kitchen")
    await talk(home, place, "Open sesame")
    result = await talk(home, place, "back")
    assert "cannot undo" in spoken(result) or "can't undo" in spoken(result)
    assert not result.continue_conversation
    assert calls == ["unlock"]


async def test_own_sentence_first(home, setup_butler, lights, device):  # noqa: F811
    home.states.async_set("sun.sun", "below_horizon")
    await setup_butler(phrases=[phrase("Back", replies=["Mine."])])
    result = await talk(home, device("Kitchen"), "turn on Lamp", "back")
    assert spoken(result) == "Mine."


async def test_devices(home, setup_butler):
    """Shutter, heating and volume, without a conversation."""
    entry = await setup_butler()
    found = entry.runtime_data.deeds
    calls = []

    async def note(call):
        calls.append((call.service, {**call.data}))

    for domain, names in {
        "cover": ("set_cover_position", "open_cover", "close_cover"),
        "climate": ("set_temperature", "set_hvac_mode"),
        "media_player": ("volume_set", "media_stop", "media_play"),
    }.items():
        for name in names:
            home.services.async_register(domain, name, note)

    def put(position, warm, volume, playing):
        home.states.async_set(
            "cover.blind",
            "open" if position else "closed",
            {"current_position": position, "supported_features": 7},
        )
        home.states.async_set("climate.room", "heat", {"temperature": warm})
        home.states.async_set(
            "media_player.radio",
            "playing" if playing else "idle",
            {"volume_level": volume},
        )

    put(40, 20, 0.2, playing=True)
    context = Context()
    found.begin(context, "x", "everything")
    for domain, service, entity_id, data in (
        ("cover", "close_cover", "cover.blind", {}),
        ("climate", "set_temperature", "climate.room", {"temperature": 25}),
        ("media_player", "volume_set", "media_player.radio", {"volume_level": 0.8}),
        ("media_player", "media_stop", "media_player.radio", {}),
    ):
        await home.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, True, context
        )
    put(0, 25, 0.8, playing=False)
    # Somebody else does something
    await home.services.async_call(
        "cover", "open_cover", {"entity_id": "cover.blind"}, True, Context()
    )
    calls.clear()
    deed, way = found.way_back("x")
    assert not way.partly
    assert await found.async_undo(deed, way, Context())
    await asyncio.sleep(0)
    done = dict(calls)
    assert done["set_cover_position"]["position"] == 40
    assert done["set_temperature"]["temperature"] == 20
    assert done["volume_set"]["volume_level"] == 0.2
    assert "media_play" in done
    assert found.way_back("x") is None
