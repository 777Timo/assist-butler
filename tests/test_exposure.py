"""Finding what is exposed to Assist but had better not be."""

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from custom_components.assist_butler.exposure import doubtful

from .test_blocks import Dialog
from .test_switching import add, exposed


async def test_check_and_withdraw(home, setup_butler):
    """Only what is excluded is selected, the rest is up to the user."""
    label = lr.async_get(home).async_create("No").label_id
    add(home, "switch.fridge", "Fridge", exposed=True)
    add(home, "switch.yard", "Yard gate opener", exposed=True)
    add(home, "switch.freezer", "Freezer")
    add(home, "cover.patio", "Patio door", exposed=True, device_class="shutter")
    for entity_id in ("switch.fridge", "switch.freezer"):
        er.async_get(home).async_update_entity(entity_id, labels={label})
    entry = await setup_butler(never_labels=[label])
    assert doubtful(home, entry) == {
        "lock.front_door": "sensitive",
        "switch.fridge": "excluded",
        "switch.yard": "sensitive",
    }
    d = Dialog(home, entry)
    step = await d.start("exposure")
    assert "3" in step["description_placeholders"]["result"]
    assert step["data_schema"]({}) == {"withdraw": ["switch.fridge"]}
    assert exposed(home, "switch.fridge")
    step = await d.fill(withdraw=["switch.fridge", "switch.yard", "lock.front_door"])
    assert step["type"] is FlowResultType.MENU
    assert not exposed(home, "switch.fridge")
    assert not exposed(home, "switch.yard")
    assert exposed(home, "light.lamp")
    step = await d.start("exposure")
    assert step["description_placeholders"]["result"].startswith("✅")
    assert (await d.fill())["type"] is FlowResultType.MENU
