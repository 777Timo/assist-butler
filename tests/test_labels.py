"""Labels that allow reading or exclude, wherever they were added."""

from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_butler.labels import (
    NEVER,
    READ,
    add,
    listed,
    never,
    readable,
    reported,
)
from custom_components.assist_butler.questions import collect
from custom_components.assist_butler.responses import load_languages

from .pages import open_page
from .test_switching import add as add_entity
from .test_switching import say


@pytest.fixture
def car(home):
    """A device with two values and a setting."""
    owner = MockConfigEntry()
    owner.add_to_hass(home)
    device = dr.async_get(home).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "car")}, name="Car"
    )
    registry = er.async_get(home)
    for name, category in (("range", None), ("charge", None), ("signal", "diagnostic")):
        registry.async_get_or_create(
            "sensor",
            "test",
            name,
            suggested_object_id=f"car_{name}",
            device_id=device.id,
            entity_category=er.EntityCategory(category) if category else None,
        )
        home.states.async_set(f"sensor.car_{name}", "1", {"friendly_name": name})
    return device


async def test_own_labels(home, setup_butler, car):
    """Labels picked in the options count, on entities and on devices."""
    labels = lr.async_get(home)
    ours = labels.async_create("Voice").label_id
    hands_off = labels.async_create("Private").label_id
    entry = await setup_butler(read_labels=[ours], never_labels=[hands_off])
    assert readable(home, entry) == []
    dr.async_get(home).async_update_device(car.id, labels={ours})
    assert readable(home, entry) == ["sensor.car_charge", "sensor.car_range"]
    registry = er.async_get(home)
    registry.async_update_entity("sensor.car_range", labels={hands_off})
    assert readable(home, entry) == ["sensor.car_charge"]
    # By voice, too, the label of the user is used
    add(home, entry, NEVER, ["sensor.car_charge"])
    assert registry.async_get("sensor.car_charge").labels == {hands_off}
    assert labels.async_get_label_by_name("Assist Butler: never") is None


async def test_whole_area(home, setup_butler):
    """An area can be excluded, and what is exposed is not read either."""
    hands_off = lr.async_get(home).async_create("Private").label_id
    entry = await setup_butler(never_labels=[hands_off])
    texts = load_languages()["en"]["questions"]
    assert any("Lamp" in f.label for f in collect(home, [], texts, never(home, entry)))
    areas = ar.async_get(home)
    kitchen = areas.async_get_area_by_name("Kitchen").id
    areas.async_update(kitchen, labels={hands_off})
    assert "light.lamp" in never(home, entry)
    assert collect(home, [], texts, never(home, entry)) == []


async def test_label_stops_the_offer(home, setup_butler):
    """No need to say no first."""
    add_entity(home, "light.desk", "Desk lamp")
    hands_off = lr.async_get(home).async_create("Private").label_id
    await setup_butler(suggest="switching", never_labels=[hands_off])
    assert (await say(home, "turn on the desk lamp")).continue_conversation
    er.async_get(home).async_update_entity("light.desk", labels={hands_off})
    assert not (await say(home, "turn on the desk lamp")).continue_conversation


async def test_deleted_label(home, setup_butler):
    """A label that is gone is replaced when one is needed."""
    entry = await setup_butler(read_labels=["gone"])
    add(home, entry, READ, ["light.lamp"])
    label = lr.async_get(home).async_get_label_by_name("Assist Butler")
    assert entry.options["read_labels"] == [label.label_id]
    assert listed(home, entry, READ) == ["light.lamp"]


async def test_lists_become_labels(home, setup_butler):
    """Saving the page moves old lists to labels. Other labels stay."""
    other = lr.async_get(home).async_create("Other").label_id
    registry = er.async_get(home)
    registry.async_update_entity("light.lamp", labels={other})
    entry = await setup_butler(
        home_entities=["light.lamp", "sensor.yaml"], declined=["cover.blind"]
    )
    flow = home.config_entries.options

    async def save(**values):
        step = await open_page(home, entry, "readable")
        await flow.async_configure(step["flow_id"], {"suggest": "reading", **values})
        await home.async_block_till_done()

    await save(home_entities=["light.lamp", "sensor.yaml"], declined=["cover.blind"])
    assert entry.options["home_entities"] == ["sensor.yaml"]
    assert entry.options["declined"] == []
    assert readable(home, entry) == ["sensor.yaml", "light.lamp"]
    assert never(home, entry) == {"cover.blind"}
    await save(home_entities=[], declined=[])
    assert registry.async_get("light.lamp").labels == {other}
    assert not never(home, entry)


async def test_report(home, setup_butler, car):
    """Ours is there from the start. Diagnostic values count, too."""
    entry = await setup_butler()
    label = lr.async_get(home).async_get_label_by_name("Assist Butler: report")
    assert reported(home, entry) == set()
    dr.async_get(home).async_update_device(car.id, labels={label.label_id})
    found = reported(home, entry)
    assert found > {"sensor.car_charge", "sensor.car_range"}
    assert readable(home, entry) == []
    add(home, entry, NEVER, ["sensor.car_range"])
    assert reported(home, entry) == found - {"sensor.car_range"}


async def test_report_label_is_made_once(home, setup_butler):
    """Whoever deletes it does not want it."""
    entry = await setup_butler()
    labels = lr.async_get(home)
    labels.async_delete(entry.data["report_label"])
    await home.config_entries.async_reload(entry.entry_id)
    await home.async_block_till_done()
    assert labels.async_get_label_by_name("Assist Butler: report") is None


async def test_page(home, setup_butler):
    """Pick labels in the settings."""
    label = lr.async_get(home).async_create("Private").label_id
    entry = await setup_butler()
    flow = home.config_entries.options
    step = await open_page(home, entry, "labels")
    await flow.async_configure(step["flow_id"], {"never_labels": [label]})
    assert entry.options["never_labels"] == [label]
    assert entry.options["read_labels"] == []
