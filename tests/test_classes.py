"""Tests for states that only make sense together with their device class."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import State
from homeassistant.helpers.translation import async_get_translations
import pytest

from custom_components.assist_butler.background import _word, class_word
from custom_components.assist_butler.questions import (
    Fact,
    collect,
    contradicts,
    without_neighbours,
)
from custom_components.assist_butler.responses import load_languages

from .test_understanding import (
    HOME,
    LOCAL,
    OPTIONS,
    QUESTION,
    SUBJECT,
    ais,  # noqa: F401
    answer,
    fireplace,  # noqa: F401
    handled_by,
    say,
    spoken,
)

PACKS = load_languages()
VAGUE = {"normal", "clear", "ok", "frei", "erkannt", "detected"}


@pytest.mark.parametrize("language", ["de", "en"])
async def test_no_vague_word_is_left(home, language):
    """Whatever Home Assistant adds: nothing may only be "normal" or "clear"."""
    texts = PACKS[language]["questions"]
    found = await async_get_translations(
        home, language, "entity_component", ["binary_sensor"]
    )
    for key, word in found.items():
        parts = key.split(".")
        if len(parts) != 6 or parts[4] != "state" or parts[3] == "_":
            continue
        state = State("binary_sensor.x", parts[5], {"device_class": parts[3]})
        said = class_word(state, parts[5], texts) or word
        assert said.lower() not in VAGUE, key


@pytest.mark.parametrize("language", ["de", "en"])
def test_both_states_differ(language):
    """On and off, and never the same."""
    for words in PACKS[language]["questions"]["classes"].values():
        assert len(words) == 2 and words[0] != words[1]


@pytest.mark.parametrize(
    ("state", "expected"), [("on", "on, hot"), ("off", "off, not hot")]
)
async def test_value_and_history_say_the_same(home, state, expected):
    """Now and earlier in the same words."""
    texts = PACKS["en"]["questions"]
    home.states.async_set("binary_sensor.f", state, {"device_class": "heat"})
    async_expose_entity(home, "conversation", "binary_sensor.f", True)
    facts = collect(home, [], texts)
    assert [f.value for f in facts if f.entity_id == "binary_sensor.f"] == [expected]
    assert _word(home, home.states.get("binary_sensor.f"), state, texts) == expected


def test_others_stay_as_they_are():
    """No device class, another domain, or not known: as before."""
    texts = PACKS["en"]["questions"]
    for entity_id, state, kind in (
        ("binary_sensor.x", "on", None),
        ("binary_sensor.x", "on", "window"),
        ("binary_sensor.x", "unknown", "heat"),
        ("sensor.x", "on", "battery"),
    ):
        assert (
            class_word(State(entity_id, state, {"device_class": kind}), state, texts)
            is None
        )


def test_contradicts_with_the_class():
    """ "Off, not hot" is off."""
    texts = PACKS["de"]["questions"]
    off = [Fact("Kamin erkannt", "aus, nicht heiß", "binary_sensor")]
    on = [Fact("Kamin erkannt", "an, heiß", "binary_sensor")]
    assert contradicts("Ja, der Kamin ist an.", off, texts)
    assert not contradicts("Nein, der Kamin ist aus.", off, texts)
    assert contradicts("Nein, der Kamin ist nicht an.", on, texts)
    assert not contradicts("Ja, der Kamin ist an.", on, texts)


@pytest.mark.parametrize(
    ("question", "labels"),
    [
        ("Ist der Kamin an?", ["Kamin erkannt"]),
        ("Ist die Lampe am Kamin an?", ["Stehlampe Kamin"]),
        ("Ist die Stehlampe Kamin an?", ["Stehlampe Kamin"]),
        ("Sind Lampe und Kamin an?", ["Kamin erkannt", "Stehlampe Kamin"]),
        ("Was ist gerade an?", ["Kamin erkannt", "Stehlampe Kamin"]),
    ],
)
async def test_lamp_next_to_it(home, question, labels):
    """Only left out if it is about the thing itself."""
    texts = PACKS["de"]
    facts = [
        Fact("Kamin erkannt", "aus, nicht heiß", "binary_sensor", "binary_sensor.k"),
        Fact("Stehlampe Kamin", "Ein", "light", "light.k"),
    ]
    found = without_neighbours(home, question, facts, texts)
    assert [fact.label for fact in found] == labels
    # Without the fireplace, the lamp is all there is
    assert without_neighbours(home, question, facts[1:], texts) == facts[1:]
    assert without_neighbours(home, question, facts[:1], texts) == facts[:1]
    # Somebody has picked it
    assert (
        without_neighbours(home, question, facts, texts, ["light.k", "binary_sensor.k"])
        == facts
    )


async def test_answer_fits_both(home, setup_butler, ais, fireplace):  # noqa: F811
    """ "The fireplace" does not say which one."""
    home.states.async_set(
        "binary_sensor.t",
        "off",
        {"friendly_name": "Thermostat fireplace", "device_class": "heat"},
    )
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, SUBJECT]
    result = await say(home, QUESTION)
    assert "Thermostat fireplace" in spoken(result)
    for _ in range(2):
        result = await answer(home, result, "The fireplace.")
        assert spoken(result).endswith("The first or the second?")
        assert result.continue_conversation
        assert handled_by(result) == "suggestion"
    ais.answers[LOCAL] = ["0", "Yes, the fireplace is on."]
    result = await answer(home, result, "the first")
    assert spoken(result) == "Yes, the fireplace is on."
    assert "on, hot" in ais.asked[LOCAL][-1]


async def test_full_name(home):
    """Four other floor lamps are only in the way."""
    lamps = [
        Fact(f"Stehlampe {name}", "Ein", "light", f"light.{name}")
        for name in ("Kamin", "Büro", "Flur")
    ]
    question = "Ist die Stehlampe Kamin an?"
    assert without_neighbours(home, question, lamps, PACKS["de"]) == lamps[:1]
    question = "Welche Stehlampe ist an?"
    assert without_neighbours(home, question, lamps, PACKS["de"]) == lamps
