"""Lists to choose from: scenes of a room, programs, modes. No AI."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler import choices
from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.named import Named
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_learning import device, say  # noqa: F401

PACKS = load_languages()
SCENES = ["Automatik", "Hell", "Gute Nacht", "Tageslicht (nur Uhr)", "An", "Aus"]
LISTS = {
    "input_select.office": ("Raumszene Büro", "Büro", [*SCENES, "Zocken"]),
    "input_select.kitchen": ("Raumszene Küche", "Küche", [*SCENES, "Kochen"]),
    "input_select.sleep": ("Raumszene Schlafzimmer", "Schlafzimmer", SCENES),
    "select.washer": ("Waschmaschine Programm", "Bad", ["eco_40", "quick", "Eco"]),
    "select.fan": ("Lüfter Modus", "Bad", ["Eco", "Hell"]),
    "select.hidden": ("Geheimnis", "Bad", ["Eco"]),
    "select.one": ("Ambiente", "Büro", ["Ruhig"]),
    "select.two": ("Ambiente", "Küche", ["Ruhig"]),
    "select.gate": ("Tor Status", "Garage", ["offen", "geschlossen"]),
    "select.small_garage_door": ("Nebeneingang", "Garage", ["offen"]),
    "select.nowhere": ("Raumszene Büro Nora", None, ["Automatik", "Lesen"]),
}


@pytest.fixture
def lists(home):
    """Some lists in some rooms."""
    registry = er.async_get(home)
    for entity_id, (name, area, options) in LISTS.items():
        domain, key = entity_id.split(".")
        registry.async_get_or_create(domain, "test", key, suggested_object_id=key)
        area_id = area and ar.async_get(home).async_get_or_create(area).id
        registry.async_update_entity(entity_id, area_id=area_id, name=name)
        async_expose_entity(home, "conversation", entity_id, key != "hidden")
        home.states.async_set(
            entity_id, options[0], {"friendly_name": name, "options": options}
        )


@pytest.mark.parametrize(
    ("text", "area", "expected"),
    [
        ("Raumszene Büro auf Zocken.", "Küche", ("office", "Zocken")),
        ("Stell die Raumszene Küche auf Kochen", "Büro", ("kitchen", "Kochen")),
        ("Büroszene Zocken", "Küche", ("office", "Zocken")),
        ("Büroszene Hell an", "Küche", ("office", "Hell")),
        ("Büroszene aus", "Küche", ("office", "Aus")),
        ("Raumszene Hell", "Küche", ("kitchen", "Hell")),
        ("Szene Hell", "Küche", ("kitchen", "Hell")),
        ("Küchenszene Kochen", "Büro", ("kitchen", "Kochen")),
        ("Büroszene auf Automatik", "Büro", ("office", "Automatik")),
        ("Mach die Schlafzimmerszene aus", "Büro", ("sleep", "Aus")),
        ("Garagenszene Hell", "Büro", None),
        ("Raumszene Kochen", "Büro", ("kitchen", "Kochen")),
        ("Raumszene Hell", "Garage", "?"),
        ("Raumszene Schlaffzimmer Gute Nacht", "Büro", ("sleep", "Gute Nacht")),
        ("Raumszene Büro Tageslicht", "Büro", ("office", "Tageslicht (nur Uhr)")),
        ("Waschmaschine Programm eco 40", "Büro", ("washer", "eco_40")),
        ("Waschmaschine auf quick", "Büro", ("washer", "quick")),
        # Not a name, not an option, or something else
        ("Büro auf Automatik", "Büro", None),
        ("Büro aus", "Büro", None),
        ("Licht im Büro aus", "Büro", None),
        ("Raumszene Büro auf Disco", "Büro", None),
        ("Raumszene Büro nicht auf Zocken", "Büro", None),
        ("Ist die Raumszene Büro auf Zocken?", "Büro", None),
        ("Geheimnis Eco", "Bad", None),
        ("Büroszene Nora Lesen", "Küche", ("nowhere", "Lesen")),
        ("Büro auf Lesen", "Küche", None),
        # What is known about a gate is not a choice
        ("Tor offen", "Garage", None),
        ("Tor Status geschlossen", "Büro", None),
        ("Nebeneingang offen", "Garage", None),
        ("Zocken", "Büro", None),
        ("Gute Nacht", "Schlafzimmer", None),
        ("Hell", "Büro", None),
    ],
)
def test_german(home, lists, device, text, area, expected):  # noqa: F811
    """The list and what to choose."""
    found = choices.understand(home, text, PACKS["de"], device(area))
    if isinstance(found, Named):
        found = "?"
    elif found:
        found = found.entity_id.split(".")[1], found.option
    assert found == expected


def test_english(home, lists, device):  # noqa: F811
    """The same words around it in English."""
    er.async_get(home).async_update_entity(
        "input_select.sleep", aliases=["bedroom scene"]
    )
    found = choices.understand(
        home, "Set the bedroom scene to Hell", PACKS["en"], device("Büro")
    )
    assert (found.entity_id, found.option) == ("input_select.sleep", "Hell")


async def test_talk(home, setup_butler, lists, device):  # noqa: F811
    """From the sentence to the list."""
    words = {
        "ask_room": ["Which room?"],
        "already_set": ["Is already."],
        "phrase_done": ["Done."],
    }
    entry = await setup_butler(responses=words)
    picked = async_mock_service(home, "input_select", "select_option")
    async_mock_service(home, "select", "select_option", raise_exception=ValueError())
    place = device("Garage")

    async def talk(text, **more):
        return await say(home, text, place, language="de", **more)

    assert spoken(await talk("Raumszene Büro auf Zocken")) == "Done."
    assert picked.pop().data == {
        "entity_id": "input_select.office",
        "option": "Zocken",
    }
    assert spoken(await talk("Raumszene Büro auf Automatik")) == "Is already."
    result = await talk("Raumszene Hell")
    assert spoken(result) == "Which room?"
    result = await talk("Küche", conversation_id=result.conversation_id)
    assert spoken(result) == "Done."
    assert picked.pop().data["entity_id"] == "input_select.kitchen"
    assert spoken(await talk("Waschmaschine auf quick")) not in ("Done.", "")

    home.config.language = "de"
    found = await async_examine(home, entry, "Raumszene Büro auf Zocken", place)
    assert found.key == "choice"
    assert "Zocken" in found.text(PACKS["de"]["dialog"])


@pytest.mark.parametrize(
    ("text", "area", "expected"),
    [
        ("Welche Szene läuft im Büro?", "Küche", "Raumszene Büro: Automatik."),
        ("Welche Szene ist hier an?", "Küche", "Raumszene Küche: Automatik."),
        ("Welche Szene läuft gerade?", "Küche", "Raumszene Küche: Automatik."),
        ("Was ist die aktuelle Büroszene?", "Küche", "Raumszene Büro: Automatik."),
        (
            "Wie steht das Waschmaschinenprogramm?",
            "Büro",
            "Waschmaschine Programm: eco_40.",
        ),
        ("Welche Szene läuft?", "Garage", None),
        ("Welches Licht ist an?", "Büro", None),
        ("Was läuft im Büro?", "Büro", None),
        ("Wie spät ist es?", "Büro", None),
        ("Was ist das Geheimnis?", "Bad", None),
        ("Wie ist der Tor Status?", "Garage", None),
        ("Raumszene Büro", "Büro", None),
    ],
)
def test_question(home, lists, device, text, area, expected):  # noqa: F811
    """What is selected right now."""
    assert choices.answer(home, text, PACKS["de"], device(area)) == expected


@pytest.mark.parametrize(
    ("text", "area", "expected"),
    [
        ("Set the office scene to movie", "Hall", "movie"),
        ("Scene bright", "Office", "bright"),
        ("Movie", "Office", None),
    ],
)
def test_as_documented(home, device, text, area, expected):  # noqa: F811
    """What the guide promises."""
    name, office = "Office scene", ar.async_get(home).async_get_or_create("Office").id
    registry = er.async_get(home)
    registry.async_get_or_create("input_select", "test", "s", suggested_object_id="s")
    registry.async_update_entity("input_select.s", area_id=office, name=name)
    async_expose_entity(home, "conversation", "input_select.s", True)
    more = {"friendly_name": name, "options": ["movie", "bright"]}
    home.states.async_set("input_select.s", "bright", more)
    found = choices.understand(home, text, PACKS["en"], device(area))
    assert (found and found.option) == expected
