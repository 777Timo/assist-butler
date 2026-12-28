"""Announcements with a number."""

import asyncio
from datetime import time

from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.service import SERVICE_DESCRIPTION_CACHE
import pytest

from custom_components.assist_butler import announce
from custom_components.assist_butler.const import DOMAIN

from .test_blocks import Dialog

KITCHEN, OFFICE = "assist_satellite.kitchen", "assist_satellite.office"
PRESETS = [
    {"id": 1, "name": "Dishes", "texts": ["Dishes done."], "satellites": [KITCHEN]},
    {"id": 2, "name": "Window", "texts": ["Close {window}."], "important": True},
    {"id": 3, "name": "Both", "items": [1, 2], "satellites": [OFFICE], "chime": False},
    {"id": 4, "name": "Any", "items": [1, 1], "any": True, "satellites": [OFFICE]},
    {"id": 6, "name": "Nice", "texts": ["Hi."], "remark": True, "satellites": [OFFICE]},
    {"id": 7, "name": "Gone", "items": [9]},
]


@pytest.fixture
def spoken(home, monkeypatch):
    """Two satellites, and what they said."""
    monkeypatch.setattr(announce, "_SETTLE", 0.02)
    said = []

    async def _announce(call):
        found = call.data["entity_id"]
        for entity_id in [found] if isinstance(found, str) else found:
            if entity_id == getattr(home, "broken", None):
                raise HomeAssistantError("Broken")
            said.append((entity_id, call.data["message"], call.data["preannounce"]))

    home.services.async_register("assist_satellite", "announce", _announce)
    for satellite in (KITCHEN, OFFICE):
        home.states.async_set(satellite, "idle")
    return said


async def run(home, preset, response=True, **data):
    """Call the action as an automation would."""
    return await home.services.async_call(
        DOMAIN,
        "announce",
        {"preset": preset, **data},
        blocking=True,
        return_response=response,
    )


async def test_announce(home, setup_butler, spoken):
    """Text, place and chime come from the butler."""
    await setup_butler(announcements=PRESETS)
    supports = home.services.supports_response(DOMAIN, "announce")
    assert supports is SupportsResponse.OPTIONAL
    # The editor hands over a text
    assert await run(home, "1") == {
        "text": "Dishes done.",
        "satellites": {KITCHEN: "spoken"},
    }
    await run(home, 2, values={"window": ["Kitchen", "Bath"]}, response=False)
    assert spoken == [
        (KITCHEN, "Dishes done.", True),
        (KITCHEN, "Close Kitchen, Bath.", True),
        (OFFICE, "Close Kitchen, Bath.", True),
    ]
    spoken.clear()
    await run(home, 3, values={"window": "Bath"})
    await run(home, 1, entity_id=OFFICE)
    await run(home, 4)
    assert spoken == [
        (OFFICE, "Dishes done. Close Bath.", False),
        (OFFICE, "Dishes done.", True),
        (OFFICE, "Dishes done.", True),
    ]


async def test_mistakes(home, setup_butler, spoken):
    """Better an error than nonsense."""
    await setup_butler(announcements=PRESETS)
    for preset, values, key in (
        (5, {}, "unknown_announcement"),
        (2, {}, "missing_value"),
        (2, {"window": " "}, "missing_value"),
        (3, {}, "missing_value"),
        (7, {}, "empty_announcement"),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await run(home, preset, values=values)
        assert err.value.translation_key == key
    assert not spoken


async def test_repeated_and_unavailable(home, setup_butler, spoken):
    """Once is enough, but only if it was heard."""
    await setup_butler(announcements=PRESETS)
    home.states.async_set(KITCHEN, "unavailable")
    assert (await run(home, 1))["satellites"] == {KITCHEN: "unavailable"}
    home.states.async_set(KITCHEN, "idle")
    home.broken = KITCHEN
    assert (await run(home, 1))["satellites"] == {KITCHEN: "failed"}
    home.broken = None
    assert (await run(home, 1))["satellites"] == {KITCHEN: "spoken"}
    assert (await run(home, 1))["satellites"] == {KITCHEN: "repeated"}
    await run(home, 2, values={"window": "Bath"})
    result = await run(home, 2, values={"window": "Attic"})
    assert set(result["satellites"].values()) == {"spoken"}


async def test_waits_for_a_conversation(home, setup_butler, spoken, monkeypatch):
    """Nobody is cut off, and nobody waits for themselves."""
    await setup_butler(announcements=PRESETS)
    home.states.async_set(KITCHEN, "processing")
    # Returns at once, as this may be part of that conversation
    async with asyncio.timeout(1):
        await run(home, 1, response=False)
    await asyncio.sleep(0.05)
    assert not spoken
    # Only idle until the next question
    home.states.async_set(KITCHEN, "idle")
    await asyncio.sleep(0)
    home.states.async_set(KITCHEN, "listening")
    await asyncio.sleep(0.05)
    assert not spoken
    home.states.async_set(KITCHEN, "idle")
    await asyncio.sleep(0.1)
    assert spoken == [(KITCHEN, "Dishes done.", True)]
    monkeypatch.setattr(announce, "_PATIENCE", 0.05)
    home.states.async_set(OFFICE, "listening")
    result = await run(home, 1, entity_id=OFFICE)
    assert result["satellites"] == {OFFICE: "busy"}


async def test_quiet_hours(home, setup_butler, spoken, monkeypatch):
    """Only what is important."""
    hours = {"from": "22:00:00", "to": "07:00:00"}
    await setup_butler(announcements=PRESETS, quiet_hours=hours)
    monkeypatch.setattr(announce, "is_quiet", lambda hours, now: bool(hours))
    assert (await run(home, 1))["satellites"] == {KITCHEN: "quiet_hours"}
    assert not spoken
    await run(home, 2, values={"window": "Bath"})
    assert len(spoken) == 2


@pytest.mark.parametrize(
    ("start", "end", "now", "quiet"),
    [
        ("22:00:00", "07:00:00", time(23), True),
        ("22:00:00", "07:00:00", time(6, 59), True),
        ("22:00:00", "07:00:00", time(7), False),
        ("13:00:00", "15:00:00", time(14), True),
        ("13:00:00", "15:00:00", time(22), False),
        ("13:00:00", "13:00:00", time(13), False),
    ],
)
def test_is_quiet(start, end, now, quiet):
    """Also past midnight."""
    assert announce.is_quiet({"from": start, "to": end}, now) is quiet
    assert not announce.is_quiet(None, now)


async def test_remark(home, setup_butler, spoken):
    """In the current style, if it has any."""
    await setup_butler(announcements=PRESETS, responses={"remark": ["Cheers."]})
    assert (await run(home, 6))["text"] == "Hi. Cheers."


async def test_pages(home, setup_butler, spoken):
    """Create, try, change and delete them. Numbers are never used twice."""
    entry = await setup_butler()
    d = Dialog(home, entry)
    more = {"chime": True, "remark": False, "important": False}
    await d.start("announcement_new")
    step = await d.fill(name="Window", texts=[" "], **more)
    assert step["errors"] == {"texts": "no_text"}
    step = await d.fill(name="Window", texts=["Close {a.b}"], **more)
    assert step["errors"] == {"texts": "invalid_braces"}
    await d.fill(name="Window", texts=["Close {window}."], satellites=[OFFICE], **more)
    assert "preset: 1" in d.overview
    assert "window:" in d.overview
    await d.go("announcement_try")
    await home.async_block_till_done(wait_background_tasks=True)
    assert spoken == [(OFFICE, "Close window.", True)]
    await d.go("announcement_save")
    assert entry.options["announcements"][0]["texts"] == ["Close {window}."]

    await d.start("sequence_new")
    step = await d.fill(name="All", items=[], any=False, **more)
    assert step["errors"] == {"items": "no_items"}
    await d.fill(name="All", items=["1"], any=False, **more)
    assert "preset: 2" in d.overview
    await d.go("announcement_save")
    assert entry.options["announcements"][1]["items"] == [1]

    described = home.data[SERVICE_DESCRIPTION_CACHE][DOMAIN, "announce"]
    field = described["fields"]["preset"]
    assert field["selector"]["select"]["options"] == [
        {"value": "1", "label": "1: Window"},
        {"value": "2", "label": "2: All"},
    ]
    for number in ("2", "1"):
        await d.start("announcement_pick")
        await d.fill(announcement=number)
        await d.go("announcement_delete")
        await d.fill()
    assert entry.options["announcements"] == []
    await d.start("announcement_new")
    await d.fill(name="New", texts=["Hi."], **more)
    assert "preset: 3" in d.overview


async def test_delete_from_sequence(home, setup_butler, spoken):
    """The sequence goes on without it."""
    entry = await setup_butler(announcements=PRESETS)
    d = Dialog(home, entry)
    await d.start("announcement_pick")
    await d.fill(announcement="1")
    await d.go("announcement_delete")
    await d.fill()
    assert announce.find(entry.options, 3)["items"] == [2]


async def test_quiet_hours_page(home, setup_butler):
    """Off by default."""
    entry = await setup_butler()
    d = Dialog(home, entry)
    await d.start("quiet_hours")
    await d.fill(quiet_on=True, quiet_from="21:00:00", quiet_to="06:30:00")
    assert entry.options["quiet_hours"] == {"from": "21:00:00", "to": "06:30:00"}
    await d.start("quiet_hours")
    await d.fill(quiet_on=False, quiet_from="21:00:00", quiet_to="06:30:00")
    assert entry.options["quiet_hours"] is None
