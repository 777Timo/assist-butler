"""With a real recorder."""

from homeassistant.components.recorder import get_instance
from homeassistant.util import dt as dt_util
import pytest

from custom_components.assist_butler.background import async_starts


@pytest.fixture(autouse=True)
def _custom_integrations():
    """Nothing may come before the recorder."""


async def test_starts(recorder_mock, hass):
    """This start of Home Assistant is known."""
    await get_instance(hass).async_block_till_done()
    (start,) = await async_starts(hass)
    assert start.tzinfo and abs((dt_util.utcnow() - start).total_seconds()) < 60
