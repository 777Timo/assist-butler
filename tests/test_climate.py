"""Heating and air conditioning to any temperature."""

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.assist_butler.climate import Climate
from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.responses import load_languages

from .pages import open_page
from .test_fallback import spoken
from .test_learning import device, say  # noqa: F401

PACKS = load_languages()
AC = "climate.ac"
MODES = ["off", "heat_cool", "cool", "heat", "fan_only"]
OWN = {
    "climate_temperature": ["{name} {temperature}."],
    "climate_range": ["{min} to {max}."],
    "device_off": ["{name} off."],
    "already_off": ["Off already. Else?"],
    "already_set": ["Set already. Else?"],
    "not_available": ["Gone."],
    "failed": ["Failed."],
}


class Garage:
    """An air conditioner in the garage, a heater next to it."""

    def __init__(self, hass, device):  # noqa: F811
        self.hass = hass
        self.calls = []
        self.fails = False
        self.device = device("Garage")
        self.kitchen = device("Kitchen")
        for name in ("ac", "hall"):
            entry = er.async_get(hass).async_get_or_create(
                "climate", "test", name, suggested_object_id=name
            )
            area_id = ar.async_get(hass).async_get_or_create("Garage").id
            er.async_get(hass).async_update_entity(entry.entity_id, area_id=area_id)
        self.set("off")
        hass.states.async_set("climate.hall", "off", {"hvac_modes": ["off", "heat"]})
        for service in ("set_temperature", "turn_off"):
            hass.services.async_register("climate", service, self._called)

    def set(self, state, temperature=25.0):
        """Change the air conditioner."""
        self.hass.states.async_set(
            AC,
            state,
            {
                "hvac_modes": MODES,
                "min_temp": 17.0,
                "max_temp": 30.0,
                "temperature": temperature,
                "friendly_name": "Cooler",
            },
        )

    async def _called(self, call):
        if self.fails:
            raise HomeAssistantError("no")
        self.calls.append((call.service, dict(call.data)))


@pytest.fixture
async def garage(home, device):  # noqa: F811
    """Everything is off."""
    assert await async_setup_component(home, "climate", {})
    return Garage(home, device)


@pytest.fixture
def butler(setup_butler):
    """Set up the butler with the air conditioner only."""

    async def _setup(**options):
        return await setup_butler(responses=OWN, climate_devices=[AC], **options)

    return _setup


@pytest.mark.parametrize(
    ("text", "temperature", "mode"),
    [
        ("Stell die Garage auf 21 Grad", 21, None),
        ("Stelle die Garage auf 21,5 Grad.", 21.5, None),
        ("Heize die Garage auf 22 Grad", 22, "heat"),
        ("Kühle die Garage auf 19 Grad", 19, "cool"),
        ("Mach die Klima in der Garage auf 23 Grad an", 23, None),
        ("Mach die Garage 22 Grad warm", 22, "heat"),
        ("Garagenklima auf 20 Grad", 20, None),
        ("Klima Garage 21°C", 21, None),
        ("Klima auf 24 Grad", 24, None),
        ("Stelle die Temperatur auf 20", 20, None),
        ("Cooler auf 18 Grad", 18, None),
        ("Stelle die Klima hier auf 18 Grad", 18, None),
        ("Klima aus", None, None),
        ("Schalte die Klima in der Garage aus", None, None),
        ("Mach die Heizung aus", None, None),
        ("Klimaanlage in der Garage ausschalten", None, None),
    ],
)
async def test_german(home, garage, text, temperature, mode):
    """The usual ways to say it."""
    climate = Climate(home, {"climate_devices": [AC]})
    wish = climate.understand(text, PACKS["de"], garage.device)
    assert wish is not None
    assert (wish.device, wish.temperature, wish.mode) == (AC, temperature, mode)


@pytest.mark.parametrize(
    "text",
    [
        "Garage aus",
        "Mach die Garage aus",
        "Licht in der Garage aus",
        "Stelle die Küche auf 21 Grad",
        "Stelle die Klima in der Küche auf 21 Grad",
        "Stelle das Licht auf 50 Prozent",
        "Stelle den Timer auf 10",
        "Stelle die Lautstärke auf 20",
        "Klima an",
        "Musik aus",
        "Wie warm ist es in der Garage",
        "Stelle die Garage auf 50 Prozent",
    ],
)
async def test_not_ours(home, garage, text):
    """Lights, other rooms and questions are left alone."""
    climate = Climate(home, {"climate_devices": [AC]})
    assert climate.understand(text, PACKS["de"], garage.device) is None


async def test_only_where_it_is(home, garage):
    """Without a room it is the one of the voice device."""
    climate = Climate(home, {"climate_devices": [AC]})
    assert climate.understand("Klima aus", PACKS["de"], garage.kitchen) is None
    assert climate.understand("Klima aus", PACKS["de"], None) is None
    assert climate.understand("Klima Garage aus", PACKS["de"], garage.kitchen)
    assert not Climate(home, {}).understand("Klima aus", PACKS["de"], garage.device)


async def test_does_it(home, garage, butler):
    """Turns it on, and says what is not possible or not necessary."""
    await butler()

    async def answer(text):
        garage.calls.clear()
        return spoken(await say(home, text, garage.device))

    assert await answer("set the garage to 21.5 degrees") == "Cooler 21.5."
    assert garage.calls == [
        (
            "set_temperature",
            {"entity_id": AC, "temperature": 21.5, "hvac_mode": "heat"},
        )
    ]
    garage.set("heat", 21.5)
    result = await say(home, "set the garage to 21.5 degrees", garage.device)
    assert spoken(result) == "Set already. Else?"
    assert result.continue_conversation
    # It goes on cooling if it does
    garage.set("cool", 25)
    assert await answer("set the garage to 20 degrees") == "Cooler 20."
    assert garage.calls[0][1] == {"entity_id": AC, "temperature": 20}
    assert await answer("heat the garage to 20 degrees") == "Cooler 20."
    assert garage.calls[0][1]["hvac_mode"] == "heat"
    garage.set("fan_only")
    assert await answer("cool the garage to 20 degrees") == "Cooler 20."
    assert garage.calls[0][1]["hvac_mode"] == "cool"
    assert await answer("set the garage to 40 degrees") == "17 to 30."
    assert garage.calls == []
    assert await answer("turn off the air conditioning") == "Cooler off."
    assert garage.calls == [("turn_off", {"entity_id": AC})]
    garage.set("off")
    assert await answer("turn off the air conditioning") == "Off already. Else?"
    assert garage.calls == []
    garage.set("unavailable")
    assert await answer("turn off the air conditioning") == "Gone."
    garage.set("heat")
    garage.fails = True
    assert await answer("turn off the air conditioning") == "Failed."


async def test_settings(home, garage, setup_butler):
    """Pick the devices, and test a sentence."""
    entry = await setup_butler()
    step = await open_page(home, entry, "climate")
    assert step["step_id"] == "climate"
    await home.config_entries.options.async_configure(
        step["flow_id"], {"climate_devices": [AC]}
    )
    await home.async_block_till_done()
    assert entry.options["climate_devices"] == [AC]
    found = await async_examine(home, entry, "AC to 20 degrees", garage.device)
    assert (found.key, found.values) == ("climate", {"what": "20°", "name": "Cooler"})
    found = await async_examine(home, entry, "AC off", garage.device)
    assert found.values["what"] == "off"
