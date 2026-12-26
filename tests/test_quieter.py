"""Turning players down while somebody talks to a satellite."""

from datetime import timedelta

from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.assist_butler.quieter import AT_MOST, RESTORE_AFTER

SATELLITE = "assist_satellite.kitchen"
TV = "media_player.tv"
SWITCH = "switch.assist_butler_quieter_while_listening"
NUMBER = "number.assist_butler_quiet_volume_tv"


class Room:
    """A satellite and a television."""

    def __init__(self, hass):
        self.hass = hass
        self.volumes = []
        self.broken = False
        registry = er.async_get(hass)
        kitchen = ar.async_get(hass).async_get_area_by_name("Kitchen").id
        for domain, name, area in (
            ("assist_satellite", "kitchen", kitchen),
            ("assist_satellite", "office", None),
            ("media_player", "tv", kitchen),
        ):
            entry = registry.async_get_or_create(
                domain, "test", name, suggested_object_id=name
            )
            registry.async_update_entity(entry.entity_id, area_id=area)
        self.tv(0.3)
        hass.services.async_register("media_player", "volume_set", self._set)

    async def _set(self, call):
        if self.broken:
            raise HomeAssistantError("broken")
        self.volumes.append(call.data["volume_level"])
        self.tv(call.data["volume_level"])

    def tv(self, volume, state="on", muted=False):
        """Set the state of the television."""
        self.hass.states.async_set(
            TV,
            state,
            {
                "volume_level": volume,
                "is_volume_muted": muted,
                "friendly_name": "TV",
            },
        )

    async def satellite(self, *states, entity_id=SATELLITE):
        """Go through some states."""
        for state in states:
            self.hass.states.async_set(entity_id, state)
            await self.hass.async_block_till_done()

    async def later(self, seconds=RESTORE_AFTER + 1):
        """Let time pass."""
        async_fire_time_changed(
            self.hass, dt_util.utcnow() + timedelta(seconds=seconds)
        )
        await self.hass.async_block_till_done()


@pytest.fixture
def room(home):
    """Return a room with a satellite and a television."""
    return Room(home)


async def test_down_and_up_again(room, setup_butler):
    """Quiet while it is active, also between question and answer."""
    await setup_butler(quiet_players=[TV], quiet_levels={TV: 2})
    await room.satellite("idle", "responding", "idle", "listening", "processing")
    assert room.volumes == [0.02]
    await room.satellite("idle")
    assert room.volumes == [0.02]
    await room.later()
    assert room.volumes == [0.02, 0.3]


@pytest.mark.parametrize(
    "tv", [{"state": "off"}, {"muted": True}, {"volume": 0.05}, {"volume": None}]
)
async def test_left_alone(room, setup_butler, tv):
    """Nothing to turn down."""
    await setup_butler(quiet_players=[TV])
    room.tv(**{"volume": 0.3, **tv})
    await room.satellite("listening", "idle")
    await room.later()
    assert room.volumes == []


async def test_only_in_the_same_area(room, setup_butler):
    """A satellite somewhere else does not matter."""
    await setup_butler(quiet_players=[TV])
    await room.satellite("listening", entity_id="assist_satellite.office")
    assert room.volumes == []


async def test_changed_by_hand(room, setup_butler):
    """Whoever changes the volume meanwhile knows best."""
    await setup_butler(quiet_players=[TV])
    await room.satellite("listening")
    room.tv(0.5)
    await room.satellite("idle")
    await room.later()
    assert room.volumes == [0.05]


async def test_slow_to_report(room, setup_butler):
    """A player that still reports the old volume is turned up again, too."""
    await setup_butler(quiet_players=[TV])
    await room.satellite("listening")
    room.tv(0.3)
    await room.satellite("idle")
    await room.later()
    assert room.volumes == [0.05, 0.3]


async def test_turned_off_meanwhile(room, setup_butler):
    """Setting the volume could turn it on again."""
    await setup_butler(quiet_players=[TV])
    await room.satellite("listening")
    room.tv(None, state="off")
    await room.satellite("idle")
    await room.later()
    assert room.volumes == [0.05]


async def test_satellite_gets_stuck(room, setup_butler):
    """It does not stay quiet forever."""
    await setup_butler(quiet_players=[TV])
    await room.satellite("listening")
    await room.later(AT_MOST + 1)
    assert room.volumes == [0.05, 0.3]


async def test_satellite_vanishes(room, setup_butler):
    """Unavailable is as good as idle."""
    await setup_butler(quiet_players=[TV])
    await room.satellite("listening", "unavailable")
    await room.later()
    assert room.volumes == [0.05, 0.3]


async def test_unloading_restores(room, setup_butler):
    """Nothing stays quiet without us."""
    entry = await setup_butler(quiet_players=[TV])
    await room.satellite("listening")
    await room.hass.config_entries.async_unload(entry.entry_id)
    assert room.volumes == [0.05, 0.3]


async def test_failure(room, setup_butler, caplog):
    """A player that refuses is only a warning."""
    await setup_butler(quiet_players=[TV])
    room.broken = True
    await room.satellite("listening", "idle")
    await room.later()
    assert "Could not set the volume of media_player.tv: broken" in caplog.text


async def test_entities(room, setup_butler):
    """Both settings can be changed without the settings pages."""
    entry = await setup_butler(quiet_players=[TV])
    hass = room.hass
    assert hass.states.get(SWITCH).state == "on"
    assert hass.states.get(NUMBER).state == "5"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": NUMBER, "value": 10}, blocking=True
    )
    assert entry.options["quiet_levels"] == {TV: 10}
    await room.satellite("listening", "idle")
    await room.later()
    assert room.volumes == [0.1, 0.3]

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": SWITCH}, blocking=True
    )
    assert hass.states.get(SWITCH).state == "off"
    await room.satellite("listening", "idle")
    await room.later()
    assert room.volumes == [0.1, 0.3]
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": SWITCH}, blocking=True
    )
    assert entry.options["quieter"] is True


async def test_settings(room, setup_butler):
    """Entities come and go with the players."""
    hass = room.hass
    entry = await setup_butler()
    assert hass.states.get(SWITCH) is None

    async def pick(*players):
        options = hass.config_entries.options
        flow = await options.async_init(entry.entry_id)
        flow = await options.async_configure(
            flow["flow_id"], {"next_step_id": "quieter"}
        )
        flow = await options.async_configure(
            flow["flow_id"], {"quieter": True, "quiet_players": list(players)}
        )
        assert flow["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    await pick(TV)
    assert hass.states.get(NUMBER).state == "5"
    await pick()
    registry = er.async_get(hass)
    assert registry.async_get(NUMBER) is None
    assert registry.async_get(SWITCH) is None
