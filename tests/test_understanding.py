"""What a question is about, before anything is answered."""

from time import monotonic

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, SupportsResponse
from homeassistant.helpers import area_registry as ar
import pytest

from custom_components.assist_butler import local, understanding
from custom_components.assist_butler.asked import Asked
from custom_components.assist_butler.learning import Memory
from custom_components.assist_butler.questions import Fact, contradicts, felt
from custom_components.assist_butler.readable import by_id
from custom_components.assist_butler.responses import load_languages
from custom_components.assist_butler.understanding import heard_of

from .test_fallback import AGENT, spoken
from .test_learning import device, handled_by, say  # noqa: F401
from .test_local import AI, HOME, LOCAL, OPTIONS, ais  # noqa: F401

PACKS = load_languages()
SUBJECT = {"device": "fireplace", "quantity": "on_off"}
QUESTION = "Is the fireplace on?"


@pytest.fixture
def lamp(home):
    """A lamp the butler knows, named after what it stands next to."""
    home.states.async_set("light.x", "on", {"friendly_name": "Floor lamp fireplace"})
    async_expose_entity(home, "conversation", "light.x", True)


@pytest.fixture
def fireplace(home):
    """The real one, which may not be read."""
    home.states.async_set(
        "binary_sensor.f",
        "on",
        {"friendly_name": "Fireplace detected", "device_class": "heat"},
    )


async def answer(home, before, text):
    """Say something in the same conversation."""
    return await conversation.async_converse(
        home, text, before.conversation_id, Context(), language="en", agent_id=AGENT
    )


async def test_may_not_be_read(home, setup_butler, ais, lamp, fireplace):  # noqa: F811
    """No answer about the lamp. Allowed, it is about the fireplace."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, SUBJECT]
    result = await say(home, QUESTION)
    assert "Fireplace detected" in spoken(result)
    assert result.continue_conversation
    assert handled_by(result) == "suggestion"
    ais.answers[LOCAL] = ["0", "Yes, the fireplace is on."]
    result = await answer(home, result, "yes")
    assert spoken(result) == "Yes, the fireplace is on."
    assert "Fireplace detected: " in ais.asked[LOCAL][-1]
    assert not ais.asked[AI]


async def test_nothing_to_suggest(home, setup_butler, ais, lamp, fireplace):  # noqa: F811
    """If suggestions are not wanted, there is no answer about something else."""
    await setup_butler(**OPTIONS, suggest="off")
    ais.answers[LOCAL] = [HOME, SUBJECT]
    result = await say(home, QUESTION)
    assert "not allowed to read it" in spoken(result)
    assert not result.continue_conversation
    assert not ais.asked[AI]


async def test_do_you_mean_that(home, setup_butler, ais, lamp):  # noqa: F811
    """Yes: then it is called like that from now on."""
    entry = await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, SUBJECT]
    result = await say(home, QUESTION)
    assert spoken(result) == (
        'For "fireplace" I only find "Floor lamp fireplace". Do you mean that?'
    )
    ais.answers[LOCAL] = ["1", "The floor lamp is on."]
    result = await answer(home, result, "yes")
    assert spoken(result) == "The floor lamp is on."
    memory = entry.runtime_data.memory
    assert memory.names("en") == {"fireplace": "Floor lamp fireplace"}
    assert [item.label for item in memory.words] == ["fireplace → Floor lamp fireplace"]
    ais.answers[LOCAL] = [HOME, "1", "The floor lamp is on."]
    assert spoken(await say(home, QUESTION)) == "The floor lamp is on."


async def test_something_else(home, setup_butler, ais, lamp):  # noqa: F811
    """No, the blind: that is learned, and asked right away."""
    entry = await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, SUBJECT]
    result = await say(home, QUESTION)
    ais.answers[LOCAL] = ["1", "The blind is closed."]
    result = await answer(home, result, "No, the blind")
    assert spoken(result) == "The blind is closed."
    assert entry.runtime_data.memory.names("en") == {"fireplace": "blind"}


async def test_just_no(home, setup_butler, ais, lamp):  # noqa: F811
    """Nothing is learned."""
    entry = await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, SUBJECT]
    result = await answer(home, await say(home, QUESTION), "no")
    # Typed, so there is at least a word
    assert spoken(result) in PACKS["en"]["talk"]["fine"]
    assert not entry.runtime_data.memory.words


async def test_the_ai_sees_it_differently(home, setup_butler, ais, lamp):  # noqa: F811
    """The word is not what the question is about."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, {"device": "blind"}, "1", "The blind is closed."]
    result = await say(home, "Is the blind next to the fireplace shut?")
    assert spoken(result) == "The blind is closed."


async def test_part_of_a_word(home, setup_butler, ais):  # noqa: F811
    """A longer word that ends with it, if there is only one."""
    home.states.async_set("binary_sensor.b", "on", {"friendly_name": "Backofen"})
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, {"device": "ofen", "quantity": "nonsense"}]
    result = await say(home, "Is the ofen on?")
    assert '"Backofen"' in spoken(result)


async def test_memory_of_words(hass, hass_storage):
    """Kept over a restart, and can be forgotten."""
    memory = Memory(hass)
    memory.call("Oven", "Stove", "en")
    await memory.async_save()
    again = Memory(hass)
    await again.async_load()
    assert again.names("en") == {"oven": "Stove"}
    assert again.names("de") == {}
    again.forget([item.key for item in again.words])
    assert not again.words
    for number in range(120):
        again.call(f"w{number}", "x", "en")
    assert len(again.words) == 100


@pytest.fixture
def rooms(hass):
    """Two areas."""
    for name in ("Wohnzimmer", "Garage"):
        ar.async_get(hass).async_create(name)
    return hass


@pytest.mark.parametrize(
    ("sentence", "before", "expected"),
    [
        ("Ist es kalt oder warm?", "Warum ist es im Wohnzimmer kalt?", "Wohnzimmer"),
        ("Ist das hell?", "Wie hell ist es in der Garage?", "Garage"),
        ("Wie viel Grad?", "Wie warm ist es in der Garage?", "Garage"),
        ("Wo ist es warm?", "Wie warm ist es in der Garage?", ""),
        ("Ist es draußen kalt?", "Wie warm ist es in der Garage?", ""),
        ("Ist der Kamin warm?", "Wie warm ist es in der Garage?", ""),
        ("Ist es im Wohnzimmer warm?", "Wie warm ist es in der Garage?", ""),
        ("Ist es warm?", "Wann kommt der Müll?", ""),
        ("Ja?", "Wie warm ist es in der Garage?", ""),
    ],
)
async def test_same_room(rooms, sentence, before, expected):
    """Only if nothing else is named."""
    asked = [Asked(0, before, "")]
    result = understanding.in_the_same_room(rooms, sentence, asked, PACKS["de"])
    assert result == (f"{sentence[:-1]} ({expected})?" if expected else sentence)


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("Warum?", True),
        ("Und wieso das denn?", True),
        ("Warum ist es im Wohnzimmer?", False),
        ("Warum brennt Licht?", False),
        ("Wann?", False),
    ],
)
async def test_only_why(rooms, sentence, expected):
    """Without anything it is about."""
    assert understanding.only_why(rooms, sentence, PACKS["de"]) == expected


async def test_why_and_the_room(home, setup_butler, ais):  # noqa: F811
    """A mere "Why?" is about the last question, without a guess by the AI."""
    entry = await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, "1", "The blind is closed."]
    result = await say(home, "Is the blind shut?")
    ais.answers[LOCAL] = [
        "Why is the blind shut?",
        HOME,
        "Is the blind shut?",
        "1",
        "The blind is shut.",
    ]
    result = await answer(home, result, "Why?")
    assert spoken(result) == "The blind is shut."
    latest = entry.runtime_data.asked.latest(result.conversation_id)
    assert latest[0].question == "Why is the blind shut?"


WARM = Fact("Wohnzimmer", "29 °C", "temperature")
COLD = Fact("Garage", "11,7 °C", "temperature")


@pytest.mark.parametrize(
    ("question", "fact", "value", "wrong"),
    [
        ("Warum ist es kalt?", WARM, "29 °C (sehr warm)", "Kalt ist es nicht."),
        ("Warum ist es so warm?", WARM, "29 °C (sehr warm)", ""),
        ("Warum ist es so warm?", COLD, "11,7 °C (kalt)", "Warm ist es nicht."),
        ("Ist es kalt oder warm?", COLD, "11,7 °C (kalt)", ""),
        ("Wie ist die Temperatur?", COLD, "11,7 °C", ""),
        ("Ist es warm?", Fact("Auto", "30 %", "sensor"), "30 %", ""),
    ],
)
def test_felt(question, fact, value, wrong):
    """The model is told what is warm. What the question has wrong is said first."""
    facts, said = felt(question, [fact], PACKS["de"]["questions"])
    assert (facts[0].value, said) == (value, wrong)


def test_not_on_although_it_is():
    """A "no" can be as wrong as a "yes"."""
    texts = PACKS["de"]["questions"]
    lamp = [Fact("Stehlampe Kamin", "Ein", "light")]
    assert contradicts("Nein, der Kamin ist nicht an.", lamp, texts)
    assert not contradicts("Nein, er ist aus, nicht an.", lamp, texts)
    shut = [Fact("Fenster", "Geschlossen")]
    assert not contradicts("Nein, kein Fenster ist offen.", shut, texts)


def test_languages():
    """Both have the same texts."""
    de, en = (PACKS[language]["understanding"] for language in ("de", "en"))
    assert de.keys() == en.keys()
    for text in (de["ask"], en["ask"]):
        assert "{word}" in text
        assert text.endswith("?")


async def test_another_question_instead(home, setup_butler, ais, lamp, fireplace):  # noqa: F811
    """Nobody has to answer. A new question is a new question."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, SUBJECT]
    result = await say(home, QUESTION)
    ais.answers[LOCAL] = [HOME, "1", "The blind is closed."]
    result = await answer(home, result, "Is the blind in the hall shut?")
    assert spoken(result) == "The blind is closed."


async def test_asked_twice(home, setup_butler, ais):  # noqa: F811
    """The same question again is no complaint."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, "1", "The blind is closed."]
    result = await say(home, "Did somebody shut the blind today?")
    ais.answers[LOCAL] = [HOME, "1", "The blind is closed."]
    result = await answer(home, result, "Did somebody shut the blind today?")
    assert spoken(result) == "The blind is closed."


async def test_not_even_offered(home, setup_butler, ais):  # noqa: F811
    """A switch nobody made available: no answer about something else."""
    home.states.async_set("switch.p", "on", {"friendly_name": "Heat pump"})
    async_expose_entity(home, "conversation", "switch.p", False)
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, {"device": "pump", "quantity": "on_off"}]
    expected = PACKS["en"]["advice"]["closed"].format(name="pump")
    assert spoken(await say(home, "Is the pump on?")) == expected


async def test_people_and_rooms(home, setup_butler, ais):  # noqa: F811
    """Tom is a person, even if a lamp has the same name."""
    home.states.async_set("person.tom", "home", {"friendly_name": "Tom"})
    home.states.async_set("light.t", "on", {"friendly_name": "Office Tom"})
    for entity_id in ("person.tom", "light.t"):
        async_expose_entity(home, "conversation", entity_id, True)
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, "Tom is at home."]
    assert spoken(await say(home, "Where is Tom right now?")) == "Tom is at home."
    assert "Office" not in ais.asked[LOCAL][-1]


def test_dark():
    """Zero lux is not bright."""
    texts = PACKS["de"]["questions"]
    lux = Fact("Sensor", "0 lx", "illuminance")
    assert felt("Ist es hell?", [lux], texts)[0][0].value == "0 lx (dunkel)"
    blind = [Fact("Rollladen", "Geschlossen", "cover")]
    assert contradicts("Nein, sie sind oben.", blind, texts)


@pytest.mark.parametrize(
    ("sentence", "asked"),
    [("Is Tom there?", 2), ("Since when?", 3), ("Are you sure?", 1)],
)
async def test_no_complaint(hass, sentence, asked):
    """A small model takes many questions for one."""
    seen = []
    answers = [{"relation": "complaint", "number": 1}, "Since when is it shut?"]

    async def answer(call):
        seen.append(call)
        return {"data": answers.pop(0)}

    hass.services.async_register(
        "ai_task", "generate_data", answer, supports_response=SupportsResponse.ONLY
    )
    result = await local.async_refer(
        hass,
        LOCAL,
        pack=PACKS["en"],
        sentence=sentence,
        asked=[Asked(monotonic(), "Is the blind shut?", "Yes.")],
        context=Context(),
    )
    expected = {
        1: local.Reference(complaint=True),
        2: local.Reference(),
        3: local.Reference("Since when is it shut?"),
    }
    assert result == expected[asked]


async def test_made_up_room(home, setup_butler, ais):  # noqa: F811
    """Nobody said that Tom is in the kitchen."""
    home.states.async_set("person.tom", "home", {"friendly_name": "Tom"})
    async_expose_entity(home, "conversation", "person.tom", True)
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, "Tom is in the kitchen.", "Tom is at home."]
    assert spoken(await say(home, "Where is Tom right now?")) == "Tom is at home."


@pytest.fixture
def tank(home):
    """Its level, and a pump with shorter names. Nothing of it may be read."""
    for entity_id, name in (
        ("pump_energy", "Pump tank energy"),
        ("pump_frequency", "Pump tank frequency"),
        ("tank_centimetres", "Level tank Water tank cm"),
        ("tank_percent", "Level tank Tank percent"),
        ("tank_litres", "Level tank Tank litres"),
        ("tank_used", "Level tank Tank used today"),
    ):
        home.states.async_set(f"sensor.{entity_id}", "92.8", {"friendly_name": name})


@pytest.mark.parametrize("said", [None, "percent", "sensor.tank_percent"])
async def test_what_fits_best(home, setup_butler, ais, tank, said):  # noqa: F811
    """The level, not the pump. Whoever knows the id may as well name that."""
    entry = await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [HOME, {"device": "tank", "quantity": "other"}]
    result = await say(home, "What is the level of the tank?")
    assert "Level tank litres" in spoken(result)
    assert "Level tank percent" in spoken(result)
    assert "Pump" not in spoken(result)
    if said is None:
        return
    ais.answers[LOCAL] = ["0", "The tank is 92.8 percent full."]
    result = await answer(home, result, said)
    assert spoken(result) == "The tank is 92.8 percent full."
    assert entry.options["home_entities"] == ["sensor.tank_percent"]


async def test_other_ids(home, setup_butler, ais, tank):  # noqa: F811
    """Not everything is for reading, whoever names it."""
    entry = await setup_butler(**OPTIONS)
    home.states.async_set("binary_sensor.d", "on", {"device_class": "door"})
    text = "binary_sensor.d sensor.nothing lock.front_door"
    assert by_id(home, entry, text) == []


def test_offered_without_an_ai(home, setup_butler, tank):
    """Several values with the same words, if there are not too many."""
    assert heard_of(home, "The level of the tank", PACKS["en"])
    assert not heard_of(home, "Who won the match?", PACKS["en"])
