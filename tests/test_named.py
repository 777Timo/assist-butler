"""Names of devices as speech-to-text writes them."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.named import complete, once_more
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_interpreter import AI
from .test_learning import device, say  # noqa: F401
from .test_phrases import phrase

PACKS = load_languages()
LIGHTS = {
    "Deckenlicht Büro Tom": "Büro Tom",
    "Deckenlicht Küche": "Küche",
    "Licht Büro Tom Decke": "Büro Tom",
    "Stehlampe Wohnzimmer": "Wohnzimmer",
    "Ceiling lamp hall": "Hall",
    "Ceiling lamp attic": "Attic",
}


@pytest.fixture
def lights(home):
    """Lights in several rooms."""
    registry = er.async_get(home)
    for i, (name, area) in enumerate(LIGHTS.items()):
        area_id = ar.async_get(home).async_get_or_create(area).id
        entry = registry.async_get_or_create(
            "light", "test", f"n{i}", suggested_object_id=f"n{i}"
        )
        registry.async_update_entity(entry.entity_id, area_id=area_id, name=name)
        home.states.async_set(entry.entity_id, "off", {"friendly_name": name})
        async_expose_entity(home, "conversation", entry.entity_id, True)


@pytest.mark.parametrize(
    ("text", "area", "expected"),
    [
        ("Deckenlichtbüro an.", "Büro Tom", "Schalte Deckenlicht Büro Tom an"),
        ("Decken Lichtbüro aus.", "Küche", "Schalte Deckenlicht Büro Tom aus"),
        ("Deckenlicht an", "Küche", "Schalte Deckenlicht Küche an"),
        ("Mach bitte das Deckenlicht aus", "Küche", "Schalte Deckenlicht Küche aus"),
        ("Deckenlicht im Büro an", "Küche", "Schalte Deckenlicht Büro Tom an"),
        ("Stehlampe an", "Küche", "Schalte Stehlampe Wohnzimmer an"),
        (
            "Deckenlicht 50 Prozent.",
            "Büro Tom",
            "Deckenlicht Büro Tom auf 50 Prozent",
        ),
        ("Dimme das Deckenlicht auf 5 %", "Küche", "Deckenlicht Küche auf 5 Prozent"),
        ("Deckenlicht 500 Prozent", "Küche", None),
        ("Deckenlicht an 50 Prozent", "Küche", None),
        ("Licht 50 Prozent", "Küche", None),
        # Two of them, none here: ask
        ("Deckenlicht an", "Wohnzimmer", "?"),
        # About all lights, half a word, no direction, or both
        ("Licht Büro an", "Büro Tom", None),
        ("Licht an", "Büro Tom", None),
        ("Decken an", "Küche", None),
        ("Deckenlicht", "Küche", None),
        ("Deckenlicht an und aus", "Küche", None),
        ("Ist das Deckenlicht an", "Küche", None),
    ],
)
def test_german(home, lights, device, text, area, expected):  # noqa: F811
    """The one that is meant, or none."""
    found = complete(home, text, PACKS["de"], device(area))
    assert (found and (found.command or "?")) == expected


async def test_asks_for_the_room(home, setup_butler, lights, light_on, device):  # noqa: F811
    """Nobody has to say the name again."""
    entry = await setup_butler(
        responses={"ask_room": ["Which room?"], "light_on": ["On."]}
    )
    kitchen = device("Kitchen")
    result = await say(home, "ceilinglamp on", kitchen)
    assert (spoken(result), result.continue_conversation) == ("Which room?", True)
    assert not light_on
    result = await say(
        home, "in the attic", kitchen, conversation_id=result.conversation_id
    )
    assert spoken(result) == "On."
    assert light_on[0].data["entity_id"] == ["light.n5"]

    # One word of the room is enough
    result = await say(home, "ceilinglamp on", kitchen)
    ar.async_get(home).async_get_or_create("Blue salon")
    hall = ar.async_get(home).async_get_area_by_name("Hall")
    ar.async_get(home).async_update(hall.id, name="Grand hall")
    result = await say(home, "hall", kitchen, conversation_id=result.conversation_id)
    assert light_on.pop().data["entity_id"] == ["light.n4"]

    # "No" ends it
    result = await say(home, "ceilinglamp on", kitchen)
    result = await say(home, "no", kitchen, conversation_id=result.conversation_id)
    assert not spoken(result)
    assert len(light_on) == 1

    found = await async_examine(home, entry, "ceilinglamp on", kitchen)
    assert found.key == "ask_room"
    found = await async_examine(home, entry, "ceilinglamphall on", kitchen)
    assert found.understood


async def test_not_exposed(home, setup_butler, lights, light_on, device):  # noqa: F811
    """What Assist may not switch is not found."""
    await setup_butler()
    async_expose_entity(home, "conversation", "light.n4", False)
    async_expose_entity(home, "conversation", "light.n5", False)
    await say(home, "ceilinglamphall on", device("Hall"))
    assert not light_on


async def test_brightness(home, setup_butler, lights, device):  # noqa: F811
    """Also right after a question, without the AI."""
    home.states.async_set(
        "light.n4",
        "on",
        {"friendly_name": "Ceiling lamp hall", "supported_color_modes": ["brightness"]},
    )
    calls = async_mock_service(home, "light", "turn_on")
    await setup_butler(interpreter=AI)
    hall = device("Hall")
    await say(home, "ceilinglamp 50%", hall)
    assert calls[0].data["brightness_pct"] == 50


async def test_after_a_question(home, setup_butler, lights, light_on, device, ai):  # noqa: F811
    """A whole command is no answer the AI has to think about."""
    await setup_butler(interpreter=AI)
    ai.answers = [{"kind": "question", "question": "Which one?"}]
    hall = device("Hall")
    result = await say(home, "do the thing over there", hall)
    assert result.continue_conversation
    await say(home, "ceilinglamp on", hall, conversation_id=result.conversation_id)
    assert light_on[0].data["entity_id"] == ["light.n4"]
    assert len(ai.asked) == 1


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("Schalte das Deckenlicht wieder aus.", "Schalte das Deckenlicht aus."),
        ("Mach das Licht wieder an", "Mach das Licht an"),
        ("Klima wieder aus", "Klima aus"),
        # About what? And other words
        ("Mach es wieder aus", None),
        ("Wieder an", None),
        ("Wieder 50 Prozent", None),
        ("Schalte das Deckenlicht aus", None),
        ("Erwiedere das Licht", None),
    ],
)
def test_once_more(text, plain):
    """Home Assistant does not know "wieder"."""
    assert once_more(text, PACKS["de"]) == plain


async def test_again(home, setup_butler, lights, light_on, device, ai):  # noqa: F811
    """Nobody has to ask the AI because of one word."""
    entry = await setup_butler(interpreter=AI)
    hall = device("Hall")
    for text in ("turn on the ceilinglamp again", "turn on Ceiling lamp hall again"):
        found = await async_examine(home, entry, text, hall)
        assert found.understood, text
        await say(home, text, hall)
        assert light_on.pop().data["entity_id"] == ["light.n4"]
    # Also in a conversation
    ai.answers = [{"kind": "question", "question": "Which one?"}]
    result = await say(home, "do the thing over there", hall)
    await say(
        home,
        "turn on Ceiling lamp hall again",
        hall,
        conversation_id=result.conversation_id,
    )
    assert light_on.pop().data["entity_id"] == ["light.n4"]
    assert len(ai.asked) == 1


async def test_again_in_an_own_sentence(home, setup_butler, lights, light_on, device):  # noqa: F811
    """What somebody made up is more important than what we make of it."""
    own = phrase("ceiling lamp hall on again", replies=["Party!"])
    await setup_butler(phrases=[own])
    result = await say(home, "ceiling lamp hall on again", device("Hall"))
    assert spoken(result) == "Party!"
    assert not light_on


@pytest.fixture
def offices(home):
    """Two of them, each with a lamp that is called like all of its lights."""
    registry, rooms = er.async_get(home), ar.async_get(home)
    for person in ("Tom", "Nora"):
        area = rooms.async_get_or_create(f"Büro {person}")
        rooms.async_update(area.id, aliases={f"{person}s Büro"})
        for lamp, state in (("Licht", "off"), ("Stehlampe", "on")):
            name = f"{lamp} Büro {person}"
            entry = registry.async_get_or_create(
                "light", "test", name, suggested_object_id=f"{lamp}_{person}".lower()
            )
            registry.async_update_entity(entry.entity_id, area_id=area.id, name=name)
            home.states.async_set(entry.entity_id, state, {"friendly_name": name})
            async_expose_entity(home, "conversation", entry.entity_id, True)
    return async_mock_service(home, "light", "turn_off")


async def test_the_whole_room(home, setup_butler, offices, device):  # noqa: F811
    """Asked which office, all lights there are meant and not the lamp of that name."""
    await setup_butler(responses={"ask_room": ["Welcher Raum?"], "light_off": ["Aus."]})
    kitchen = device("Kitchen")
    first = await say(home, "Licht im Büro aus.", kitchen, language="de")
    assert spoken(first) == "Welcher Raum?"
    result = await say(
        home,
        "Noras Büro",
        kitchen,
        language="de",
        conversation_id=first.conversation_id,
    )
    assert spoken(result) != "Welcher Raum?"
    switched = [e for call in offices for e in call.data["entity_id"]]
    assert switched == ["light.stehlampe_nora"]


async def test_the_lamp_was_off(home, setup_butler, offices, device):  # noqa: F811
    """The lamp of that name is off, but the light in the room is not."""
    await setup_butler(responses={"light_already_off": ["Schon aus."]})
    kitchen = device("Kitchen")
    result = await say(home, "Licht Büro Nora aus", kitchen, language="de")
    assert spoken(result) != "Schon aus."
    assert offices[-1].data["entity_id"] == ["light.stehlampe_nora"]
    # Nothing left to do
    home.states.async_set("light.stehlampe_nora", "off")
    result = await say(home, "Licht Büro Nora aus", kitchen, language="de")
    assert spoken(result).startswith("Schon aus.")
