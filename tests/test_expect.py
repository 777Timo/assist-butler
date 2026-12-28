"""What fits an open question, and what probably was not said."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import conversation as butler
from custom_components.assist_butler.chatter import closest, last_question
from custom_components.assist_butler.responses import load_languages

from .test_dim import CEILING, FLOOR, PLUG, TEXTS, office  # noqa: F401
from .test_fallback import spoken
from .test_interpreter import AI
from .test_learning import device, say  # noqa: F401

SHUTTER, HEATING = "cover.shutter", "climate.office"
WORDS = {
    **TEXTS,
    "ask_meant": ["Did you say {sentence}?"],
    "not_understood": ["Pardon?"],
    "ask_room": ["I am everywhere. Which room?"],
    "cover_open": ["Up."],
}
WHICH = "Ceiling lamp, Floorlamp or all?"
OPEN = "Open the kitchen shutter"


@pytest.fixture
def moved(home):
    """A shutter in the kitchen, and what happened to it."""
    calls = []

    async def handle(call):
        calls.append(call.service)

    for service in ("open_cover", "close_cover"):
        home.services.async_register("cover", service, handle)
    area = ar.async_get(home).async_get_or_create("Kitchen").id
    registry = er.async_get(home)
    entry = registry.async_get_or_create(
        "cover", "test", "shutter", suggested_object_id="shutter"
    )
    registry.async_update_entity(entry.entity_id, area_id=area, name="Kitchen shutter")
    async_expose_entity(home, "conversation", SHUTTER, True)
    home.states.async_set(
        SHUTTER,
        "closed",
        {"friendly_name": "Kitchen shutter", "supported_features": 3},
    )
    return calls


@pytest.fixture
async def talk(home, setup_butler, office, device, moved):  # noqa: F811
    """One conversation in the office, two lights are on."""
    await setup_butler(responses=WORDS, unrecognized="reply")
    office.on(CEILING, FLOOR, PLUG)
    place, conversation = device("Office"), {}

    async def _talk(text):
        result = await say(home, text, place, **conversation)
        conversation["conversation_id"] = result.conversation_id
        return spoken(result), result.continue_conversation

    return _talk


async def test_asks_before_it_moves(talk, moved, office):  # noqa: F811
    """ "Which lamp?" - "Shutter up": the lamp can still be chosen."""
    assert await talk("brighter") == (WHICH, True)
    assert await talk(f"{OPEN}.") == (f"Did you say {OPEN}?", True)
    assert not moved
    await talk("all")
    assert {light for light, _ in office.calls} == {CEILING, FLOOR}
    assert not moved


@pytest.mark.parametrize("answer", ["yes", OPEN])
async def test_really_meant(talk, moved, office, answer):  # noqa: F811
    """Confirmed, or simply said once more."""
    await talk("brighter")
    await talk(OPEN)
    await talk(answer)
    assert moved == ["open_cover"]
    assert not office.calls


async def test_not_meant(talk, moved, office):  # noqa: F811
    """ "No" leads back to the question."""
    await talk("brighter")
    await talk(OPEN)
    assert await talk("no") == (WHICH, True)
    await talk("floorlamp")
    assert [light for light, _ in office.calls] == [FLOOR]
    assert not moved


async def test_later_it_is_a_new_command(talk, moved, monkeypatch):
    """Nobody answered. Some time later it is not about the lamp any more."""
    await talk("brighter")
    monkeypatch.setattr(butler, "ANSWER_SOON", 0)
    await talk(OPEN)
    assert moved == ["open_cover"]


async def test_without_a_question(talk, moved):
    """No need to ask."""
    await talk(OPEN)
    assert moved == ["open_cover"]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Hall.", {CEILING, FLOOR}),
        ("Alll", {CEILING, FLOOR}),
        ("Flurlamp", {FLOOR}),
        ("Sealing lamp", {CEILING}),
    ],
)
async def test_sounds_like_an_answer(talk, office, answer, expected):  # noqa: F811
    """Speech-to-text was only nearly right."""
    await talk("brighter")
    await talk(answer)
    assert {light for light, _ in office.calls} == expected


async def test_other_command_for_the_lamp(talk, office):  # noqa: F811
    """No need to ask: it is one of the lamps, but it is not the answer."""
    await talk("brighter")
    await talk("floorlamp office off")
    assert office.calls == [(FLOOR, 0)]


async def test_repeats_the_choice(talk, office):  # noqa: F811
    """Whoever did not hear it the first time."""
    await talk("brighter")
    assert await talk("giraffe") == (f"Pardon? {WHICH}", True)
    await talk("both")
    assert len(office.calls) == 2


async def test_what_about_it(home, setup_butler, office, device, moved, ai):  # noqa: F811
    """ "What should I do with the floorlamp?" - "Shutter up"."""
    await setup_butler(
        responses={**WORDS, "ask_what": ["What about {name}?"]}, interpreter=AI
    )
    ai.answers = [{"kind": "unclear"}]
    place = device("Office")
    first = await say(home, "Floorlamp Office, Armin.", place)
    assert spoken(first) == "What about Floorlamp Office?"
    again = {"conversation_id": first.conversation_id}
    assert spoken(await say(home, OPEN, place, **again)) == f"Did you say {OPEN}?"
    assert not moved
    await say(home, "on", place, **again)
    assert [light for light, _ in office.calls] == [FLOOR]
    assert not moved


async def test_ai_question(home, setup_butler, office, device, moved, ai):  # noqa: F811
    """An AI asked about the shutter, and a lamp was heard."""
    await setup_butler(responses=WORDS, interpreter=AI)
    ai.answers = [{"kind": "question", "question": "How far should the shutter go?"}]
    place = device("Office")
    first = await say(home, "do something about the sun", place)
    again = {"conversation_id": first.conversation_id}
    heard = "Turn on the ceiling lamp hall"
    assert spoken(await say(home, heard, place, **again)) == f"Did you say {heard}?"
    assert not office.calls
    ai.answers = [{"kind": "command", "commands": ["Open the kitchen shutter"]}]
    # "Open the shutter" fits, so the AI gets it
    await say(home, OPEN, place, **again)
    assert len(ai.asked) == 2
    assert not office.calls


@pytest.mark.parametrize("heard", ["Rollladen Küche hoch.", "30 Grad"])
async def test_german(home, setup_butler, office, device, moved, heard):  # noqa: F811
    """What really happened on a Monday morning."""
    home.config.language = "de"
    registry = er.async_get(home)
    registry.async_update_entity(SHUTTER, name="Rollladen Küche")
    heating = registry.async_get_or_create(
        "climate", "test", "office", suggested_object_id="office"
    )
    office_id = ar.async_get(home).async_get_or_create("Office").id
    registry.async_update_entity(heating.entity_id, area_id=office_id)
    async_expose_entity(home, "conversation", HEATING, True)
    home.states.async_set(
        HEATING, "heat", {"friendly_name": "Thermostat", "supported_features": 1}
    )
    warmer = async_mock_service(home, "climate", "set_temperature")
    await setup_butler(responses={**WORDS, "ask_meant": ["{sentence}?"]})
    office.on(CEILING, FLOOR)
    place = device("Office")
    first = await say(home, "Mach es heller", place, language="de")
    again = {"conversation_id": first.conversation_id, "language": "de"}
    asked = await say(home, heard, place, **again)
    assert spoken(asked) == f"{heard.rstrip('.')}?"
    await say(home, "Hallo.", place, **again)
    assert {light for light, _ in office.calls} == {CEILING, FLOOR}
    assert not moved
    assert not warmer


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("Hexabon.", "Hexagon"),
        ("Hexatom", "Hexagon"),
        ("Gehlampe", "WLED-Stehlampe"),
        ("LED Streif", "LED-Streifen"),
        ("Egalo", "any"),
        ("Aller", "all"),
        ("Amen", None),
        ("Vielen Dank", None),
        ("Rollladen Küche hoch", None),
        ("Ja", None),
    ],
)
def test_closest(heard, expected):
    """With the words that were really heard."""
    pack = load_languages()["de"]["dim"]
    known = {
        "Hexagon": ["Hexagon"],
        "WLED-Stehlampe": ["WLED-Stehlampe", "wled", "stehlampe"],
        "LED-Streifen": ["LED-Streifen", "streifen"],
        "all": pack["all"],
        "any": pack["any"],
    }
    assert closest(heard, known) == expected


@pytest.mark.parametrize(
    ("asked", "expected"),
    [
        ("Ich warte. Hexagon oder alle?", "Hexagon oder alle?"),
        ("In welchem Raum? Welchen meinst du?", "Welchen meinst du?"),
        ("Welcher Raum?", "Welcher Raum?"),
        ("Sag den Raum.", "Sag den Raum."),
    ],
)
def test_last_question(asked, expected):
    """Without the remarks around it."""
    assert last_question(asked) == expected
