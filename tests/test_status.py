"""Questions about lights and shutters, and lights of several rooms. No AI."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import covers, rooms, status
from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_learning import device, say  # noqa: F401

DE, EN = load_languages()["de"], load_languages()["en"]
THINGS = {
    "cover.left": ("Rollladen Arbeitszimmer Nord links", "Arbeitszimmer Nord", 0),
    "cover.right": ("Rollladen Arbeitszimmer Nord rechts", "Arbeitszimmer Nord", 30),
    "cover.sink": ("Rollladen Küche", "Küche", 0),
    "cover.bed_1": ("Rollladen Schlafzimmer links", "Schlafzimmer", 100),
    "cover.bed_2": ("Rollladen Schlafzimmer rechts", "Schlafzimmer", 100),
    "light.ceiling": ("Deckenlicht Arbeitszimmer Nord", "Arbeitszimmer Nord", "off"),
    "light.floor": ("Stehlampe", "Arbeitszimmer Nord", "on"),
    "light.table": ("Esstisch", "Küche", "off"),
    "light.south": ("Deckenlicht Süd", "Arbeitszimmer Süd", "on"),
    "light.up": ("Deko oben", "Flur Dachgeschoss", "off"),
    "light.down": ("Deko unten", "Flur Erdgeschoss", "on"),
}
NORTH, KITCHEN, BED = "Arbeitszimmer Nord", "Küche", "Schlafzimmer"


@pytest.fixture
def flat(home):
    """Shutters and lights in some rooms."""
    async_expose_entity(home, "conversation", "cover.blind", False)
    registry = er.async_get(home)
    for entity_id, (name, area, value) in THINGS.items():
        domain, key = entity_id.split(".")
        registry.async_get_or_create(domain, "test", key, suggested_object_id=key)
        area_id = ar.async_get(home).async_get_or_create(area).id
        registry.async_update_entity(entity_id, area_id=area_id, name=name)
        async_expose_entity(home, "conversation", entity_id, True)
        state, more = value, {"supported_color_modes": ["brightness"]}
        if domain == "cover":
            state = "open" if value else "closed"
            more = {"current_position": value, "supported_features": 15}
        home.states.async_set(entity_id, state, {"friendly_name": name, **more})


@pytest.mark.parametrize(
    ("text", "area", "expected"),
    [
        ("Sind die Rollladen geschlossen?", KITCHEN, "Ja, zu."),
        (
            "Sind die Rollläden geschlossen?",
            NORTH,
            "Nein. Offen: rechts (30 Prozent).",
        ),
        ("Sind die Rollläden offen?", BED, "Ja, alle offen."),
        ("Sind die Rollläden zu?", BED, "Nein, alle offen."),
        ("Ist der Rollladen in der Küche offen?", BED, "Nein, zu."),
        ("Ist der Rollladen in der Küche auf?", BED, "Nein, zu."),
        ("Sind im Schlafzimmer die Rollläden unten?", KITCHEN, "Nein, alle offen."),
        ("Ist der Rollladen rechts zu?", NORTH, "Nein, 30 Prozent offen."),
        ("Wie weit ist der Rollladen rechts offen?", NORTH, "30 Prozent offen."),
        (
            "Wie weit sind die Rollläden offen?",
            NORTH,
            "links zu, rechts 30 Prozent offen.",
        ),
        ("Welche Rollläden sind hier offen?", KITCHEN, "Kein Rollladen ist offen."),
        (
            "Ist hier noch ein Rollladen offen?",
            NORTH,
            "Ja. Offen: rechts (30 Prozent).",
        ),
        (
            "Welche Rollläden sind noch zu?",
            BED,
            "Zu: Rollladen Arbeitszimmer Nord links, Rollladen Küche.",
        ),
        # Nobody can know what is meant
        ("Ist der Rollladen in der Werkstatt zu?", KITCHEN, None),
        ("Ist der Rollladen kaputt?", KITCHEN, None),
        ("Wann geht der Rollladen zu?", KITCHEN, None),
        ("Warum ist der Rollladen zu?", KITCHEN, None),
        ("Ist der Rollladen auf 50 Prozent?", KITCHEN, None),
        ("Rollladen zu", KITCHEN, None),
        # Lights
        ("Ist das Licht an?", NORTH, "Ja. An: Stehlampe."),
        ("Ist das Licht aus?", NORTH, "Nein. An: Stehlampe."),
        ("Ist das Licht an?", KITCHEN, "Nein, aus."),
        ("Ist in der Küche noch Licht an?", NORTH, "Nein, aus."),
        ("Brennt in der Küche Licht?", NORTH, "Nein, aus."),
        ("Ist das Deckenlicht an?", NORTH, "Nein, aus."),
        ("Ist die Stehlampe aus?", KITCHEN, "Nein, an."),
        (
            "Welche Lichter sind an?",
            KITCHEN,
            "An: Stehlampe, Deckenlicht Süd, Deko unten.",
        ),
        (
            "Sind alle Lichter aus?",
            KITCHEN,
            "Nein. An: Stehlampe, Deckenlicht Süd, Deko unten.",
        ),
        ("Ist das Licht im Flur an?", KITCHEN, None),
        ("Ist die Waschmaschine an?", KITCHEN, None),
        ("Ist mein Licht am Ende des Tunnels an?", KITCHEN, None),
        ("Licht an", KITCHEN, None),
    ],
)
def test_german(home, flat, device, text, area, expected):  # noqa: F811
    """Yes or no, and which one it is not."""
    assert status.answer(home, text, DE, device(area)) == expected


def test_other_states(home, flat, device):  # noqa: F811
    """No guessing if one does not answer, and no endless lists."""
    named = {"friendly_name": "Rollladen Schlafzimmer rechts"}
    home.states.async_set("cover.bed_2", "unavailable", named)
    ask = "Sind die Rollläden im Schlafzimmer offen?"
    said = status.answer(home, ask, DE, None)
    assert said == "Offen: links. Nicht erreichbar: rechts."
    named = {"friendly_name": "Rollladen Schlafzimmer links"}
    home.states.async_set("cover.bed_1", "unavailable", named)
    assert status.answer(home, ask, DE, None) == "Nicht erreichbar: links, rechts."
    for i in range(9):
        async_expose_entity(home, "conversation", f"light.more{i}", True)
        home.states.async_set(f"light.more{i}", "on", {"friendly_name": f"L{i}"})
    said = status.answer(home, "Welche Lichter sind an?", DE, None)
    assert said.endswith("und 7 weitere.")
    # A group is not one more light
    home.states.async_set(
        "light.ceiling",
        "on",
        {"friendly_name": "Alle", "entity_id": ["light.floor"]},
    )
    assert status.answer(home, "Ist das Licht an?", DE, device(NORTH)) == "Ja, an."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Are the shutters closed?", "No, all open."),
        ("Is the shutter left open?", "Yes, open."),
        ("How far open are the shutters?", "Open."),
        ("Which lights are on?", "On: Stehlampe, Deckenlicht Süd, Deko unten."),
        ("Is any light on?", "Yes. On: Stehlampe, Deckenlicht Süd, Deko unten."),
        ("Is the washing machine on?", None),
    ],
)
def test_english(home, flat, device, text, expected):  # noqa: F811
    """The same in English."""
    names = {"cover.bed_1": "Shutter left", "cover.bed_2": "Shutter right"}
    for entity_id, name in names.items():
        er.async_get(home).async_update_entity(entity_id, name=name)
        state = home.states.get(entity_id)
        home.states.async_set(
            entity_id, "open", {**state.attributes, "friendly_name": name}
        )
    assert status.answer(home, text, EN, device(BED)) == expected


def lights(plan):
    """What would be switched, and how."""
    if plan is None:
        return None
    if plan.named:
        return "?", set(plan.named.choice)
    if plan.step is None:
        return plan.say.key, set()
    how = f"{plan.step.action} {plan.step.percent or ''}".strip()
    return how, {e[6:] for e in plan.step.entities}


@pytest.mark.parametrize(
    ("text", "area", "expected"),
    [
        ("Küchenlicht an", NORTH, ("on", {"table"})),
        ("Schalte Küche an", NORTH, ("on", {"table"})),
        ("Schalte Küche aus", NORTH, ("light_already_off", set())),
        ("Arbeitszimmerlicht aus", NORTH, ("off", {"floor"})),
        (
            "Licht im Arbeitszimmer Süd und im Flur Erdgeschoss aus",
            KITCHEN,
            ("off", {"south", "down"}),
        ),
        (
            "Licht im Arbeitszimmer Süd und in der Küche auf 30 Prozent",
            BED,
            ("set 30", {"south"}),
        ),
        ("Licht im ganzen Haus aus", KITCHEN, ("off", {"floor", "south", "down"})),
        # Two of them, none here
        ("Licht im Flur an", KITCHEN, ("?", {"Flur Dachgeschoss", "Flur Erdgeschoss"})),
        (
            "Licht im Flur auf 30 Prozent",
            KITCHEN,
            ("?", {"Flur Dachgeschoss", "Flur Erdgeschoss"}),
        ),
        # About something else
        ("Licht und Musik aus", KITCHEN, None),
        ("Klima Küche aus", KITCHEN, None),
        ("Küche 30 Prozent", KITCHEN, None),
        ("Flur an", KITCHEN, None),
        ("Haus aus", KITCHEN, None),
        ("Licht aus", KITCHEN, None),
        ("Licht Küche an und aus", KITCHEN, None),
        ("Ist das Licht in der Küche an", KITCHEN, None),
        ("Licht in der Küche nicht an", KITCHEN, None),
    ],
)
def test_rooms(home, flat, device, text, area, expected):  # noqa: F811
    """One room, several, or all of them."""
    assert lights(rooms.understand(home, text, DE, device(area))) == expected


@pytest.mark.parametrize(
    ("text", "position"),
    [
        ("Rollladen rechts ein bisschen hoch", 55),
        ("Rollladen rechts etwas runter", 5),
        ("Mach den Rollladen links ein Stück auf", 25),
        ("Rollladen links ein bisschen runter", 0),
    ],
)
def test_a_bit(home, flat, device, text, position):  # noqa: F811
    """Not all the way."""
    wish = covers.understand(home, text, DE, device(NORTH))
    assert (wish.position, wish.exact) == (position, True)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Rollladen Stopp.", {"left", "right"}),
        ("Stoppt den Rollladen", {"left", "right"}),
        ("Halte den Rollladen an", {"left", "right"}),
        ("Rollladen halt", {"left", "right"}),
        ("Stoppe den Rollladen im Schlafzimmer", {"bed_1", "bed_2"}),
        ("Rollladen halt runter", None),
        ("Rollladen stopp hoch", None),
    ],
)
def test_stop(home, flat, device, text, expected):  # noqa: F811
    """Whatever speech-to-text makes of it."""
    wish = covers.understand(home, text, DE, device(NORTH))
    stopped = {e[6:] for e in wish.entities} if wish and wish.stop else None
    assert stopped == expected


async def test_stop_the_one_that_moves(home, setup_butler, flat, device):  # noqa: F811
    """Even if it is somewhere else."""
    await setup_butler()
    async_mock_service(home, "cover", "close_cover")
    stopped = async_mock_service(home, "cover", "stop_cover")
    north = device(NORTH)
    await say(home, "Rollladen Schlafzimmer links runter", north, language="de")
    result = await say(home, "Stoppt den Rollladen", north, language="de")
    assert stopped.pop().data["entity_id"] == ["cover.bed_1"]
    assert spoken(result) == "Schlafzimmer links: Angehalten."


@pytest.mark.parametrize(
    "text", ["Alexa, stopp.", "Stopp", "Halt an", "Alexa stoppt den Rollladen."]
)
async def test_just_stop(home, setup_butler, flat, device, text):  # noqa: F811
    """While a shutter is on its way, it is about the shutter."""
    await setup_butler(responses={"cover_close": ["Down. More?"]})
    async_mock_service(home, "cover", "close_cover")
    stopped = async_mock_service(home, "cover", "stop_cover")
    north = device(NORTH)
    result = await say(
        home, "Rollladen Schlafzimmer links runter", north, language="de"
    )
    more = {"language": "de", "conversation_id": result.conversation_id}
    result = await say(home, text, north, **more)
    assert stopped.pop().data["entity_id"] == ["cover.bed_1"]
    assert spoken(result) == "Schlafzimmer links: Angehalten."
    # It stands still now
    assert spoken(await say(home, "Stopp", north, **more)) == ""
    assert not stopped


async def test_stop_elsewhere(home, setup_butler, flat, device):  # noqa: F811
    """Another room can still say stop to its music."""
    await setup_butler()
    async_mock_service(home, "cover", "close_cover")
    stopped = async_mock_service(home, "cover", "stop_cover")
    place = device(NORTH)
    await say(home, "Rollladen Schlafzimmer links runter", place, language="de")
    await say(home, "Stopp", device("Küche"), language="de")
    await say(home, "Ruhe", place, language="de")
    assert not stopped


async def test_still_about_that_one(home, setup_butler, flat, device):  # noqa: F811
    """Nobody has to say the room again, but the answer does."""
    words = {
        "cover_open": ["Up."],
        "cover_close": ["Down."],
        "already_open": ["Is."],
        "already_closed": ["Shut."],
    }
    await setup_butler(responses=words)
    moved = async_mock_service(home, "cover", "open_cover")
    async_mock_service(home, "cover", "close_cover")
    north = device(NORTH)

    async def talk(text):
        return spoken(await say(home, text, north, language="de"))

    async def opened(text):
        said = await talk(text)
        return said, sorted(moved.pop().data["entity_id"]) if moved else []

    # In this room it is clear, but not what is open already
    assert await opened("Rollladen hoch") == ("Up.", ["cover.left", "cover.right"])
    assert await talk("Rollladen Schlafzimmer hoch") == "Schlafzimmer: Is."
    assert await talk("Rollladen in der Küche runter") == "Küche: Shut."
    assert await opened("Öffne den Rollladen ganz") == ("Küche: Up.", ["cover.sink"])
    assert await talk("Ist der Rollladen offen?") == "Küche: Ja, offen."
    # Until somebody says something else
    assert await talk("Rollladen hier runter") == "Down."
    assert await opened("Rollladen hoch") == ("Up.", ["cover.left", "cover.right"])
    # Or until it was too long ago
    await talk("Rollladen in der Küche runter")
    last = home.data[covers._LAST]
    last[north] = (last[north][0] - 200, last[north][1])
    assert (await opened("Rollladen hoch"))[0] in ("Up.", "Arbeitszimmer Nord: Is.")


def test_other_spelling(home, flat, device):  # noqa: F811
    """Nobody can hear how a name is written."""
    er.async_get(home).async_update_entity(
        "light.south",
        area_id=ar.async_get(home).async_get_or_create("Stephanies Büro").id,
    )
    place = device(KITCHEN)
    plan = rooms.understand(home, "Licht in Stefanis Büro aus", DE, place)
    assert lights(plan) == ("off", {"south"})
    text = "Rollladen im Schlaffzimmer auf 50 Prozent"
    assert set(covers.understand(home, text, DE, place).entities) == {
        "cover.bed_1",
        "cover.bed_2",
    }
    text = "Ist der Rollladen in der Werkstatt offen?"
    assert status.answer(home, text, DE, place) is None


async def test_talk(home, setup_butler, flat, device):  # noqa: F811
    """From the sentence to the answer."""
    entry = await setup_butler(responses={"ask_room": ["Which room?"]})
    stopped = async_mock_service(home, "cover", "stop_cover")
    off = async_mock_service(home, "homeassistant", "turn_off")
    north = device(NORTH)

    async def talk(text, **more):
        return await say(home, text, north, language="de", **more)

    assert spoken(await talk("Ist der Rollladen in der Küche zu?")) == "Ja, zu."
    assert spoken(await talk("Rollladen stopp")) == "Angehalten."
    assert set(stopped[0].data["entity_id"]) == {"cover.left", "cover.right"}

    await talk("Licht im Arbeitszimmer Süd und in der Küche aus")
    assert off.pop().data["entity_id"] == ["light.south"]
    result = await talk("Licht im Flur aus")
    assert spoken(result) == "Which room?"
    await talk("Erdgeschoss", conversation_id=result.conversation_id)
    assert off.pop().data["entity_id"] in ("light.down", ["light.down"])

    home.config.language = "de"
    for text, key in {
        "Ist der Rollladen in der Küche zu?": "dim_says",
        "Rollladen stopp": "cover",
        "Licht im Flur aus": "ask_room",
        "Licht im Arbeitszimmer Süd und in der Küche aus": "lights",
        "Schalte das Licht im Arbeitszimmer Süd und in der Küche wieder aus": "lights",
    }.items():
        assert (await async_examine(home, entry, text, north)).key == key, text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Küche and Arbeitszimmer Süd lights on", ("on", {"table"})),
        ("Arbeitszimmer Süd and Küche lights to 30%", ("set 30", {"south"})),
        ("Lights in the whole house off", ("off", {"floor", "south", "down"})),
        ("Turn the lights off", None),
    ],
)
def test_rooms_in_english(home, flat, device, text, expected):  # noqa: F811
    """What the documentation promises."""
    plan = rooms.understand(home, text, EN, device("Schlafzimmer"))
    assert lights(plan) == expected


def test_shutters_in_english(home, flat, device):  # noqa: F811
    """The same for shutters."""
    state = home.states.get("cover.sink")
    more = {**state.attributes, "friendly_name": "Shutter kitchen"}
    home.states.async_set("cover.sink", state.state, more)
    place = device(KITCHEN)
    assert covers.understand(home, "Shutter up a bit", EN, place).position == 25
    assert covers.understand(home, "Shutters stop", EN, place).stop
    assert status.answer(home, "Is the kitchen shutter closed?", EN, None) == (
        "Yes, closed."
    )
