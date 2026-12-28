"""What is missing in a home, and the switch for the daylight."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_butler.checkup import check

from .test_blocks import Dialog
from .test_covers import WORDS, moved, office, put, talk  # noqa: F401  # noqa: F401
from .test_fallback import spoken
from .test_learning import device, say  # noqa: F401
from .test_switching import add


def satellite(home, name, area_id):
    """A voice device, in a room or not."""
    owner = MockConfigEntry(domain="test")
    owner.mock_state(home, ConfigEntryState.LOADED)
    owner.add_to_hass(home)
    found = dr.async_get(home).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", name)}
    )
    dr.async_get(home).async_update_device(found.id, area_id=area_id)
    entity = er.async_get(home).async_get_or_create(
        "assist_satellite", "test", name, device_id=found.id, suggested_object_id=name
    )
    home.states.async_set(entity.entity_id, "idle", {"friendly_name": name})


async def test_checkup(home, setup_butler):
    """Shows it, and changes nothing."""
    kitchen = ar.async_get(home).async_get_area_by_name("Kitchen").id
    entry = await setup_butler()
    page = Dialog(home, entry)
    step = await page.start("checkup")
    assert step["description_placeholders"]["result"].count("✅") == 3
    add(home, "light.lost", "Lost lamp", exposed=True)
    er.async_get(home).async_update_entity("light.lost", area_id=None)
    add(home, "light.hidden", "Hidden lamp")
    add(home, "switch.twin", "lamp", exposed=True)
    er.async_get(home).async_update_entity("switch.twin", area_id=kitchen)
    satellite(home, "here", kitchen)
    satellite(home, "nowhere", None)
    found = check(home, entry)
    assert found.devices == ["Lost lamp (light.lost)"]
    assert found.satellites == ["nowhere (assist_satellite.nowhere)"]
    assert [(area, ids) for _, area, ids in found.doubles] == [
        ("Kitchen", ["light.lamp", "switch.twin"])
    ]
    result = (await page.start("checkup"))["description_placeholders"]["result"]
    assert "✅" not in result
    assert "light.lost" in result
    assert "light.hidden" not in result
    assert (await page.fill())["step_id"] == "improve"


async def test_no_offer(home, setup_butler, office, device, moved):  # noqa: F811
    """Not everybody wants to be asked about the shutters."""
    await setup_butler(responses=WORDS, offer_daylight=False)
    put(home, "window", "Shutter Office", "Office", 0)
    home.states.async_set("sun.sun", "above_horizon")
    result = await say(home, "brighter", device("Office"))
    assert "shutter" not in spoken(result)
