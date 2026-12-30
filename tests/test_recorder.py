"""With a real recorder."""

from homeassistant.components.recorder import get_instance
from homeassistant.util import dt as dt_util
import pytest

from custom_components.assist_butler.background import async_background, async_starts
from custom_components.assist_butler.responses import load_languages


@pytest.fixture(autouse=True)
def _custom_integrations():
    """Nothing may come before the recorder."""


async def test_starts(recorder_mock, hass):
    """This start of Home Assistant is known."""
    await get_instance(hass).async_block_till_done()
    (start,) = await async_starts(hass)
    assert start.tzinfo and abs((dt_util.utcnow() - start).total_seconds()) < 60


async def test_numbers_without_statistics(recorder_mock, hass):
    """The level of a tank, from a sensor that does not say what it measures."""
    attributes = {"unit_of_measurement": "%"}
    # A little up and down is no change
    for value in ("42", "unknown", "99.3", "99.6", "99.28"):
        hass.states.async_set("sensor.tank", value, attributes)
        await get_instance(hass).async_block_till_done()
    await hass.async_block_till_done()
    await get_instance(hass).async_block_till_done()
    texts = load_languages()["en"]["questions"]
    found = await async_background(hass, ["sensor.tank"], texts, "past")
    lines = found["sensor.tank"]
    assert lines[0].startswith("about 99.3 %, like that since today")
    assert lines[1].startswith("before that about 42.0 %")
