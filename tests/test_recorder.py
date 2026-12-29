"""The past, looked up in a real database."""

import pytest
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.assist_butler.background import PAST, async_background
from custom_components.assist_butler.responses import load_languages

TEXTS = load_languages()["en"]["questions"]


@pytest.fixture(autouse=True)
def _custom_integrations(recorder_mock, enable_custom_integrations):
    """The recorder has to be there before anything else."""


async def test_real_recorder(hass):
    """The recorder is asked the way it wants to be."""
    hass.config.components.add("recorder")
    weather = {"temperature": 4.5, "temperature_unit": "°C"}
    hass.states.async_set("binary_sensor.door", "off")
    hass.states.async_set("weather.home", "rainy", weather)
    await async_wait_recording_done(hass)
    hass.states.async_set("binary_sensor.door", "on")
    hass.states.async_set("weather.home", "rainy", {**weather, "temperature": 7.5})
    hass.states.async_set(
        "sensor.power", "5", {"state_class": "measurement", "unit_of_measurement": "W"}
    )
    await async_wait_recording_done(hass)
    found = await async_background(
        hass, ["binary_sensor.door", "weather.home", "sensor.power"], TEXTS, PAST
    )
    assert any("off" in line for line in found["binary_sensor.door"])
    assert "4.5" in found["weather.home"][0]
    assert "7.5" in found["weather.home"][0]


async def test_thermostat(hass):
    """A thermostat tells how warm it was, not since when it is off."""
    hass.config.components.add("recorder")
    for warm in (17.5, 21.5, 19):
        hass.states.async_set("climate.bath", "off", {"current_temperature": warm})
        await async_wait_recording_done(hass)
    found = await async_background(
        hass, ["climate.bath"], TEXTS, PAST, temperatures=True
    )
    lines = "\n".join(found["climate.bath"])
    assert "lowest: 17.5" in lines
    assert "highest: 21.5" in lines
