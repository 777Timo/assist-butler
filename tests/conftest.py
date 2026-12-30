"""Shared fixtures: a small, made-up home."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import SupportsResponse
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.assist_butler.const import DOMAIN


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations, monkeypatch):
    """Allow loading the integration, without remarks that come by chance."""
    monkeypatch.setattr("custom_components.assist_butler.responses.DEFAULT_REMARKS", 0)


@pytest.fixture
async def home(hass):
    """Home Assistant with a light, a cover and a lock in the kitchen."""
    hass.config.language = "en"
    for component in ("homeassistant", "conversation", "intent", "light", "cover"):
        assert await async_setup_component(hass, component, {})
    area = ar.async_get(hass).async_create("Kitchen")
    registry = er.async_get(hass)
    for domain, name, state in (
        ("light", "Lamp", "off"),
        ("cover", "Blind", "closed"),
        ("lock", "Front door", "unlocked"),
    ):
        entry = registry.async_get_or_create(
            domain, "test", name, suggested_object_id=name.lower().replace(" ", "_")
        )
        registry.async_update_entity(entry.entity_id, area_id=area.id, name=name)
        hass.states.async_set(entry.entity_id, state, {"friendly_name": name})
        async_expose_entity(hass, "conversation", entry.entity_id, True)
    return hass


@pytest.fixture
def light_on(home):
    """Record calls to light.turn_on."""
    return async_mock_service(home, "light", "turn_on")


@pytest.fixture
def setup_butler(home):
    """Return a function that sets up the butler with some options."""

    async def _setup(**options):
        if "home_ai" in options:
            # Only where it is tested: the AIs are asked in another order, and doubts
            options = {"home_ai_first": False, "ask_advice": False, **options}
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Assist Butler",
            options=options,
        )
        entry.add_to_hass(home)
        assert await home.config_entries.async_setup(entry.entry_id)
        await home.async_block_till_done()
        return entry

    return _setup


@pytest.fixture
def ai(home):
    """Stand in for the AI: gives the answers in the list, remembers the requests."""

    class FakeAI:
        def __init__(self):
            self.answers = []
            self.asked = []

        async def answer(self, call):
            self.asked.append(call.data["instructions"])
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return {"data": answer}

    fake = FakeAI()
    home.services.async_register(
        "ai_task", "generate_data", fake.answer, supports_response=SupportsResponse.ONLY
    )
    return fake
