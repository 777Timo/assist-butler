"""Values that may be read, and offering those that may not be read yet."""

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
import pytest

from custom_components.assist_butler.labels import NEVER, listed, never, readable
from custom_components.assist_butler.readable import (
    Suggestion,
    areas_in,
    chosen,
    not_exposed,
    suggest,
)
from custom_components.assist_butler.responses import load_languages

from .test_fallback import OTHER, FakeAgent, say, spoken
from .test_questions import AI, LOCAL, OPTIONS, ai  # noqa: F401

DAMP = {"kind": "home", "question": "How damp is the garage?", "measure": "humidity"}


@pytest.fixture
def garage(home):
    """Two sensors in the garage that are not available to Assist."""
    area = ar.async_get(home).async_create("Garage")
    registry = er.async_get(home)
    ids = []
    for name, value in (
        ("Garage gate humidity", "74"),
        ("Garage clock humidity", "34"),
    ):
        entry = registry.async_get_or_create(
            "sensor", "test", name, suggested_object_id=name.lower().replace(" ", "_")
        )
        registry.async_update_entity(entry.entity_id, area_id=area.id)
        home.states.async_set(
            entry.entity_id,
            value,
            {
                "friendly_name": name,
                "device_class": "humidity",
                "unit_of_measurement": "%",
            },
        )
        async_expose_entity(home, "conversation", entry.entity_id, False)
        ids.append(entry.entity_id)
    return ids


async def offered(home, setup_butler, ai, **options):  # noqa: F811
    """Ask for something that cannot be read yet."""
    entry = await setup_butler(**OPTIONS, **options)
    ai.kinds = [DAMP]
    result = await say(home, "how damp is it in the garage")
    assert "Garage clock humidity" in spoken(result)
    assert "Garage gate humidity" in spoken(result)
    assert result.continue_conversation
    assert result.response.speech_slots["assist_butler"] == "suggestion"
    # Neither AI got to know what else there is
    assert not ai.asked[LOCAL]
    assert "Clock" not in ai.asked[AI][0]
    return entry, result.conversation_id


async def test_allow_one(home, setup_butler, ai, garage):  # noqa: F811
    """The chosen one gets the label, and the question is answered at once."""
    entry, conversation_id = await offered(home, setup_butler, ai)
    ai.local = ["1", "It is 74 % in the garage."]
    result = await say(home, "The garage gate", conversation_id)
    assert spoken(result) == "It is 74 % in the garage."
    assert "How damp is the garage?" in ai.asked[LOCAL][-1]
    assert "74 %" in ai.asked[LOCAL][-1]
    assert readable(home, entry) == ["sensor.car_range", garage[0]]
    label = lr.async_get(home).async_get_label_by_name("Assist Butler")
    assert er.async_get(home).async_get(garage[0]).labels == {label.label_id}


async def test_no(home, setup_butler, ai, garage):  # noqa: F811
    """What was declined is not offered again."""
    entry, conversation_id = await offered(home, setup_butler, ai)
    assert spoken(await say(home, "no thanks", conversation_id)) == ""
    assert readable(home, entry) == ["sensor.car_range"]
    assert never(home, entry) == set(garage)
    assert "declined" not in entry.options
    ai.kinds = [DAMP]
    ai.local = ["1", "UNKNOWN"]
    result = await say(home, "how damp is it in the garage")
    assert spoken(result) == "I do not know that."


async def test_something_else(home, setup_butler, ai, garage):  # noqa: F811
    """Another sentence allows nothing."""
    entry, conversation_id = await offered(home, setup_butler, ai)
    ai.kinds = [{"kind": "chatter"}]
    assert spoken(await say(home, "dinner is ready now", conversation_id)) == ""
    assert readable(home, entry) == ["sensor.car_range"]
    assert not never(home, entry)


async def test_without_registry_entry(home, setup_butler, ai):  # noqa: F811
    """Some entities cannot have a label. They go on the list."""
    home.states.async_set(
        "sensor.tank", "80", {"friendly_name": "Rain tank", "device_class": "volume"}
    )
    entry = await setup_butler(**OPTIONS)
    ai.kinds = [{"kind": "home", "question": "Rain tank?", "measure": "volume"}]
    result = await say(home, "how full is the rain tank")
    assert "Rain tank" in spoken(result)
    ai.local = ["1", "It is 80."]
    assert spoken(await say(home, "yes", result.conversation_id)) == "It is 80."
    assert entry.options["home_entities"] == ["sensor.car_range", "sensor.tank"]


async def test_switched_off(home, setup_butler, ai, garage):  # noqa: F811
    """Suggestions are optional."""
    await setup_butler(**OPTIONS, suggest=False)
    ai.kinds = [DAMP]
    ai.local = ["1", "UNKNOWN"]
    assert spoken(await say(home, "how damp is it there")) == "I do not know that."


async def test_before_the_agent(home, setup_butler, ai, garage):  # noqa: F811
    """If the AI finds nothing, look for a sensor before asking elsewhere."""
    fake = FakeAgent(home)
    conversation.agent_manager.get_agent_manager(home).async_set_agent(OTHER, fake)
    await setup_butler(**OPTIONS, fallback_agent=OTHER)
    ai.kinds = [{"kind": "home", "question": "What does the garage gate say?"}]
    ai.local = ["1", "UNKNOWN"]
    result = await say(home, "what does the garage gate say")
    assert "Garage gate humidity" in spoken(result)


async def test_never_suggested(home, setup_butler, garage):
    """Nobody can unlock by voice whether a door is open or somebody is in."""
    entry = await setup_butler(**OPTIONS)
    registry = er.async_get(home)
    area_id = registry.async_get(garage[0]).area_id
    for domain, device_class in (
        ("binary_sensor", "door"),
        ("binary_sensor", "occupancy"),
        ("lock", None),
        ("person", None),
        ("camera", None),
    ):
        entity = registry.async_get_or_create(domain, "test", f"{device_class}")
        registry.async_update_entity(entity.entity_id, area_id=area_id)
        home.states.async_set(
            entity.entity_id,
            "on",
            {"friendly_name": "Garage side door", "device_class": device_class},
        )
    question = "is the garage side door open"
    assert suggest(home, entry, question, None, unless_known=False) == []


async def test_known_kind_is_enough(home, setup_butler, garage):
    """No suggestion if such a value can be read in that room already."""
    entry = await setup_butler(**{**OPTIONS, "home_entities": [garage[0]]})
    question = "How damp is the garage?"
    assert suggest(home, entry, question, "humidity", unless_known=True) == []
    other = suggest(home, entry, question, "humidity", unless_known=False)
    assert [s.entity_id for s in other] == [garage[1]]


async def test_best_match_only(home, setup_butler, garage):
    """If one fits better, the others are not mentioned."""
    entry = await setup_butler(**OPTIONS)
    question = "What is the humidity at the garage gate?"
    found = suggest(home, entry, question, "humidity", unless_known=True)
    assert [s.entity_id for s in found] == [garage[0]]


async def test_gate_is_not_mentioned(home):
    """Nobody should be nudged into exposing the garage door."""
    registry = er.async_get(home)
    area = ar.async_get(home).async_create("Garage")
    entity = registry.async_get_or_create("cover", "test", "gate")
    registry.async_update_entity(entity.entity_id, area_id=area.id)
    home.states.async_set(entity.entity_id, "closed", {"device_class": "garage"})
    async_expose_entity(home, "conversation", entity.entity_id, False)
    domains = load_languages()["en"]["domains"]
    assert not_exposed(home, "Open the blinds in the garage", domains) is None


async def test_areas(home, garage):
    """Longer names win, parts of words do not count."""
    areas = ar.async_get(home)
    small = areas.async_create("Garage small", aliases={"shed"})
    garage_id = areas.async_get_area_by_name("Garage").id
    assert areas_in(home, "Is it damp in the garage small?") == {small.id}
    assert areas_in(home, "in the shed") == {small.id}
    assert areas_in(home, "garage and garage small") == {small.id, garage_id}
    assert areas_in(home, "all garages") == set()


@pytest.mark.parametrize(
    ("answer", "index"),
    [
        ("the first one", [0]),
        ("the second", [1]),
        ("both of them", [0, 1]),
        ("the clock please", [1]),
        ("humidity", []),
        ("yes", []),
    ],
)
def test_choice(answer, index):
    """By number or by name."""
    options = [Suggestion("a", "Gate humidity"), Suggestion("b", "Clock humidity")]
    pack = load_languages()["en"]
    assert chosen(answer, options, pack) == [options[i] for i in index]


async def test_not_exposed(home, setup_butler, ai):  # noqa: F811
    """Name the device that would have to be exposed."""
    registry = er.async_get(home)
    area = ar.async_get(home).async_create("Attic")
    ar.async_get(home).async_create("Hall")
    entity = registry.async_get_or_create("light", "test", "attic")
    registry.async_update_entity(entity.entity_id, area_id=area.id)
    home.states.async_set(entity.entity_id, "off", {"friendly_name": "Attic lamp"})
    async_expose_entity(home, "conversation", entity.entity_id, False)
    sensor = registry.async_get_or_create("sensor", "test", "attic")
    registry.async_update_entity(sensor.entity_id, area_id=area.id)
    home.states.async_set(sensor.entity_id, "1")
    async_expose_entity(home, "conversation", sensor.entity_id, True)
    await setup_butler(interpreter=AI, style="neutral")
    ai.kinds = [{"kind": "command", "commands": ["Turn on the lights in the attic"]}]
    result = await say(home, "it is dark in the attic")
    assert spoken(result) == "Attic lamp is not exposed to Assist."


async def test_edit_list(home, setup_butler, garage, ai):  # noqa: F811
    """Whatever was allowed by voice can be taken back in the options."""
    entry, conversation_id = await offered(home, setup_butler, ai)
    ai.local = ["1", "Both."]
    await say(home, "both", conversation_id)
    home.states.async_set(AI, "unknown")
    flow = home.config_entries.options
    result = await flow.async_init(entry.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "readable"})
    shown = {
        str(key): (key.description or {}).get("suggested_value")
        for key in result["data_schema"].schema
    }
    assert shown["home_entities"] == ["sensor.car_range", *sorted(garage)]
    await flow.async_configure(
        result["flow_id"],
        {"home_entities": [garage[0]], "suggest": "switching", "declined": garage},
    )
    await home.async_block_till_done()
    assert readable(home, entry) == [garage[0]]
    assert entry.options["home_entities"] == []
    assert entry.options["suggest"] == "switching"
    assert listed(home, entry, NEVER) == [garage[1]]
    assert entry.options["declined"] == []
    assert er.async_get(home).async_get(garage[1]).labels == {"assist_butler_never"}
