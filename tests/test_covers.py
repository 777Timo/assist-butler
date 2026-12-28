"""Shutters without an AI, and daylight instead of lamps."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import covers, dim
from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.responses import load_languages

from .test_dim import CEILING, FLOOR, TEXTS, office  # noqa: F401
from .test_fallback import spoken
from .test_interpreter import AI
from .test_learning import device, say  # noqa: F401

PACKS = load_languages()
SHUTTERS = {
    "left": ("Rollladen Büro Tom links", "Büro Tom"),
    "right": ("Rollladen Büro Tom rechts", "Büro Tom"),
    "nora": ("Rollladen Büro Nora", "Büro Nora"),
    "kitchen": ("Rollladen Küche", "Küche"),
    "bed_left": ("Rollladen Schlafzimmer DG links", "Schlafzimmer"),
    "bed_middle": ("Rollladen Schlafzimmer DG Mitte links", "Schlafzimmer"),
    "bed_right": ("Rollladen Schlafzimmer rechts", "Schlafzimmer"),
    "couch": ("Rollladen Wohnzimmer Couch", "Wohnzimmer"),
    "terrace": ("Rollladen Wohnzimmer Terrasse", "Wohnzimmer"),
    "small": ("Rollladen Partykeller klein", "Partykeller"),
}
TOM, BED = {"left", "right"}, {"bed_left", "bed_middle", "bed_right"}
WORDS = {
    **TEXTS,
    "ask_open": ["Open {name}?"],
    "cover_open": ["Up."],
    "cover_close": ["Down."],
    "cover_position": ["To {position}."],
    "already_open": ["Is open."],
    "already_closed": ["Is closed."],
    "partly_failed": ["Partly."],
    "failed": ["Failed."],
}


def put(home, key, name, area, position, **more):
    """One more shutter that can be spoken to."""
    entity_id = f"cover.{key}"
    registry = er.async_get(home)
    registry.async_get_or_create("cover", "test", key, suggested_object_id=key)
    area_id = ar.async_get(home).async_get_or_create(area).id
    registry.async_update_entity(entity_id, area_id=area_id, name=name)
    async_expose_entity(home, "conversation", entity_id, True)
    home.states.async_set(
        entity_id,
        "open" if position else "closed",
        {
            "friendly_name": name,
            "current_position": position,
            "supported_features": 15,
            **more,
        },
    )


@pytest.fixture
def moved(home):
    """Remembers what was moved, and moves it."""
    calls = []

    async def handle(call):
        position = {"open_cover": 100, "close_cover": 0}.get(call.service)
        if position is None:
            position = call.data["position"]
        for entity_id in call.data["entity_id"]:
            calls.append((entity_id[6:], position))
            state = home.states.get(entity_id)
            home.states.async_set(
                entity_id,
                "open" if position else "closed",
                {**state.attributes, "current_position": position},
            )

    for service in ("open_cover", "close_cover", "set_cover_position"):
        home.services.async_register("cover", service, handle)
    return calls


@pytest.fixture
def house(home):
    """All shutters of a real house, half open."""
    for key, (name, area) in SHUTTERS.items():
        put(home, key, name, area, 50)
    put(home, "gate", "Rollladen Garage", "Garage", 50, device_class="garage")


@pytest.mark.parametrize(
    ("text", "expected", "position"),
    [
        ("Rollladen Büro schließen.", TOM, 0),
        ("Rollladen Büro Tom schließen", TOM, 0),
        ("Schließe die Rollläden im Büro", TOM, 0),
        ("Rollladen links zu", {"left"}, 0),
        ("Rollladen Büro Tom rechts auf", {"right"}, 100),
        ("Rolladen Büro Nora hoch", {"nora"}, 100),
        ("Rollladenküche hoch.", {"kitchen"}, 100),
        ("Rollladenöffnung.", TOM, 100),
        ("Rollladenschließung", TOM, 0),
        ("Mach bitte den Rollladen in der Küche ganz auf", {"kitchen"}, 100),
        ("Rollladen Küche auf 30 Prozent", {"kitchen"}, 30),
        ("Rollladen Küche halb runter", {"kitchen"}, 50),
        ("Rollladen runter", TOM, 0),
        ("Rollladen auf", TOM, 100),
        ("Rollos runter", TOM, 0),
        ("Jalousien im Büro hoch", TOM, 100),
        ("Rollläden hier runter", TOM, 0),
        ("Alle Rollläden hier runter", TOM, 0),
        ("Alle Rollläden im Schlafzimmer runter", BED, 0),
        ("Rollladen Schlafzimmer links runter", {"bed_left"}, 0),
        ("Rollladen Schlafzimmer Mitte links runter", {"bed_middle"}, 0),
        ("Rollladen Couch runter", {"couch"}, 0),
        ("Rollladen Terrasse hoch", {"terrace"}, 100),
        ("Alle Rollläden runter", set(SHUTTERS), 0),
        ("Rollladen Garage auf", set(), 0),
        ("Ist der Rollladen in der Küche zu?", set(), 0),
        ("Sind alle Rollläden zu", set(), 0),
        ("Rollladen Küche um acht runter", set(), 0),
        ("Rollladen Küche nicht runter", set(), 0),
        ("Rollladen Küche", set(), 0),
        ("Mach auf", set(), 0),
        ("Fenster Küche zu", set(), 0),
    ],
)
def test_understand(home, house, device, text, expected, position):  # noqa: F811
    """The names of a real house, spoken in the office."""
    wish = covers.understand(home, text, PACKS["de"], device("Büro Tom"))
    if expected:
        # The blind comes with the test home
        assert {e[6:] for e in wish.entities} - {"blind"} == expected
        assert wish.position == position
    else:
        assert wish is None


def test_two_offices(home, house, device):  # noqa: F811
    """From the kitchen it is not clear which one."""
    kitchen = device("Küche")
    assert not covers.understand(home, "Rollladen Büro zu", PACKS["de"], kitchen)


async def test_moves(home, setup_butler, house, moved, device, ai):  # noqa: F811
    """And says so, without an AI."""
    entry = await setup_butler(responses=WORDS, interpreter=AI)
    place = device("Büro Tom")

    async def heard(text):
        return spoken(await say(home, text, place, language="de"))

    assert await heard("Rollladen Büro schließen") == "Down."
    assert set(moved) == {("left", 0), ("right", 0)}
    moved.clear()
    assert await heard("Rollladen Büro schließen") == "Büro Tom: Is closed."
    assert await heard("Rollladen Küche auf 30 Prozent") == "Küche: To 30."
    assert moved == [("kitchen", 30)]
    assert not ai.asked
    home.config.language = "de"
    found = await async_examine(home, entry, "Rollladen Küche hoch", place)
    assert found.key in ("cover", "intent")


async def test_not_reachable(home, setup_butler, house, moved, device):  # noqa: F811
    """No pretending."""
    await setup_butler(responses=WORDS)
    place = device("Büro Tom")
    home.states.async_set("cover.left", "unavailable")
    result = await say(home, "Rollladen Büro schließen", place, language="de")
    assert spoken(result) == "Büro Tom: Partly."
    assert moved == [("right", 0)]
    home.states.async_set("cover.right", "unavailable")
    result = await say(home, "Rollladen Büro öffnen", place, language="de")
    assert spoken(result) == "Büro Tom: Failed."


@pytest.fixture
async def talk(home, setup_butler, office, device, moved):  # noqa: F811
    """The office has two lights on, and a closed shutter."""
    await setup_butler(responses=WORDS)
    put(home, "window", "Shutter Office", "Office", 0)
    home.states.async_set("sun.sun", "above_horizon")
    office.on(CEILING, FLOOR)
    place, conversation = device("Office"), {}

    async def _talk(text, new=False):
        if new:
            conversation.clear()
        result = await say(home, text, place, **conversation)
        conversation["conversation_id"] = result.conversation_id
        return spoken(result), result.continue_conversation

    return _talk


@pytest.mark.parametrize("wish", ["brighter", "It's too dark", "more light"])
@pytest.mark.parametrize("answer", ["yes", "open", "the shutter", "open the shutter"])
async def test_daylight(talk, moved, office, wish, answer):  # noqa: F811
    """Better than a lamp."""
    assert await talk(wish) == ("Open the shutter?", True)
    await talk(answer)
    assert moved == [("window", 100)]
    assert not office.calls


async def test_rather_the_lamps(talk, moved, office):  # noqa: F811
    """ "No" is about the shutter only, and it is not offered again."""
    await talk("brighter")
    assert await talk("no") == ("Ceiling lamp, Floorlamp or all?", True)
    await talk("all")
    assert {light for light, _ in office.calls} == {CEILING, FLOOR}
    office.calls.clear()
    await talk("brighter", new=True)
    assert not moved


async def test_lamp_as_an_answer(talk, moved, office):  # noqa: F811
    """No need to say "no" first."""
    await talk("brighter")
    await talk("the floorlamp")
    assert [light for light, _ in office.calls] == [FLOOR]
    assert not moved


@pytest.mark.parametrize(
    ("position", "sun", "text"),
    [
        (0, "below_horizon", "brighter"),
        (80, "above_horizon", "brighter"),
        (0, "above_horizon", "darker"),
        (0, "above_horizon", "floorlamp brighter"),
        (0, "above_horizon", "lights brighter"),
    ],
)
async def test_no_daylight(home, talk, position, sun, text):
    """At night, if it is open, or if somebody wants the lamps."""
    put(home, "window", "Shutter Office", "Office", position)
    home.states.async_set("sun.sun", sun)
    assert "shutter" not in (await talk(text))[0]


async def test_also_after_the_lamps(talk, moved, office):  # noqa: F811
    """A closed shutter comes first, whatever was dimmed before."""
    await talk("darker")
    await talk("all")
    office.calls.clear()
    assert await talk("brighter") == ("Open the shutter?", True)
    await talk("no")
    assert {light for light, _ in office.calls} == {CEILING, FLOOR}
    assert not moved


async def test_on_its_way(home, talk, device):  # noqa: F811
    """Many report that they are open until they have arrived."""
    sent = async_mock_service(home, "cover", "close_cover")
    opened = async_mock_service(home, "cover", "open_cover")
    put(home, "window", "Shutter Office", "Office", 100)
    await talk("close the shutter")
    assert len(sent) == 1
    assert await talk("brighter", new=True) == ("Open the shutter?", True)
    # Though it still says that it is open
    await talk("yes")
    assert opened[0].data["entity_id"] == ["cover.window"]
    # And now it is on its way up
    put(home, "window", "Shutter Office", "Office", 0)
    assert "shutter" not in (await talk("brighter", new=True))[0]


@pytest.mark.parametrize("answer", ["yes", "no"])
async def test_before_an_automation(home, talk, device, moved, answer):  # noqa: F811
    """It turns on the light if it is too dark, but only after a "no"."""
    calls = async_mock_service(home, "test", "light")
    assert await async_setup_component(
        home,
        "automation",
        {
            "automation": {
                "trigger": {"platform": "conversation", "command": "it's too dark"},
                "action": {"action": "test.light"},
            }
        },
    )
    entry = home.config_entries.async_entries("assist_butler")[0]
    found = await async_examine(home, entry, "it's too dark", device("Office"))
    assert found.key == "dim_says"
    assert await talk("It's too dark") == ("Open the shutter?", True)
    await talk(answer)
    await home.async_block_till_done()
    assert (len(calls), len(moved)) == ((0, 1) if answer == "yes" else (1, 0))


async def test_turned_off_is_not_the_last_light(talk, office):  # noqa: F811
    """Turned off by voice, then on by hand: "darker" has to ask which one."""
    await talk("turn off the lights in the office")
    office.on(CEILING, FLOOR)
    office.calls.clear()
    assert await talk("darker", new=True) == ("Ceiling lamp, Floorlamp or all?", True)
    assert not office.calls


@pytest.mark.parametrize(
    ("text", "expected", "position"),
    [
        ("Shutters down", {"desk", "wall"}, 0),
        ("Close the office shutters", {"desk", "wall"}, 0),
        ("Kitchen shutter down", {"sink"}, 0),
        ("Kitchen shutter to 30%", {"sink"}, 30),
        ("All shutters down", {"desk", "wall", "sink"}, 0),
        ("Is the kitchen shutter closed?", set(), 0),
    ],
)
def test_english(home, device, text, expected, position):  # noqa: F811
    """The examples in the documentation."""
    put(home, "desk", "Office shutter desk", "Office", 50)
    put(home, "wall", "Office shutter terrace", "Office", 50)
    put(home, "sink", "Kitchen shutter", "Kitchen", 50)
    wish = covers.understand(home, text, PACKS["en"], device("Office"))
    assert ({e[6:] for e in wish.entities} - {"blind"} if wish else set()) == expected
    assert not wish or wish.position == position


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Es ist zu dunkel", "de"),
        ("mehr Licht", "de"),
        ("heller", "de"),
        ("It's too dark", "en"),
        ("more light", "en"),
    ],
)
def test_wants_more(text, language):
    """What the documentation promises to be about daylight."""
    assert dim.wants_more(text, PACKS[language])
