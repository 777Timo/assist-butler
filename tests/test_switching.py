"""Offering to switch devices that are not exposed yet."""

from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
    async_should_expose,
)
from homeassistant.const import EntityCategory
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_butler.labels import never
from custom_components.assist_butler.readable import _SECURES

from .test_fallback import say, spoken
from .test_interpreter import AI, command

DESK = "light.desk"
ASKED = "Desk lamp is not exposed. Expose the device?"


def add(home, entity_id, name, *, area="Office", exposed=False, **attributes):
    """Add a device to an area."""
    domain, object_id = entity_id.split(".")
    registry = er.async_get(home)
    areas = ar.async_get(home)
    place = areas.async_get_area_by_name(area) or areas.async_create(area)
    registry.async_get_or_create(
        domain, "test", object_id, suggested_object_id=object_id
    )
    registry.async_update_entity(entity_id, area_id=place.id, name=name)
    home.states.async_set(entity_id, "off", {"friendly_name": name, **attributes})
    async_expose_entity(home, "conversation", entity_id, exposed)


def exposed(home, entity_id=DESK):
    """Whether Assist may use it."""
    return async_should_expose(home, "conversation", entity_id)


@pytest.fixture
def desk(home):
    """A lamp that is not exposed."""
    add(home, DESK, "Desk lamp")


async def test_yes(home, setup_butler, light_on, desk):
    """It is exposed and switched at once, without any AI."""
    await setup_butler(style="neutral", suggest="switching")
    result = await say(home, "turn on the desk lamp!")
    assert spoken(result) == ASKED
    assert result.continue_conversation
    assert result.response.speech_slots["assist_butler"] == "suggestion"
    assert not exposed(home)
    assert not light_on
    result = await say(home, "yes please", result.conversation_id)
    assert spoken(result) == "The light is on."
    assert not result.continue_conversation
    assert exposed(home)
    assert [call.data["entity_id"] for call in light_on] == [[DESK]]
    # Nobody has to ask next time
    assert spoken(await say(home, "turn on the desk lamp!")) == "The light is on."


async def test_no(home, setup_butler, light_on, desk):
    """What was declined is not offered again."""
    entry = await setup_butler(style="neutral", suggest="switching")
    result = await say(home, "turn on the desk lamp")
    assert spoken(await say(home, "no", result.conversation_id)) == ""
    assert never(home, entry) == {DESK}
    assert not (await say(home, "turn on the desk lamp")).continue_conversation
    assert not exposed(home)


@pytest.mark.parametrize("answer", ["dinner is ready now", "yes but not today", ""])
async def test_only_a_clear_yes(home, setup_butler, light_on, desk, answer):
    """Anything else allows nothing."""
    entry = await setup_butler(suggest="switching")
    result = await say(home, "turn on the desk lamp")
    await say(home, answer, result.conversation_id)
    assert not exposed(home)
    assert not light_on
    assert not never(home, entry)


@pytest.mark.parametrize("mode", [None, True, False, "off", "reading"])
async def test_not_by_default(home, setup_butler, desk, mode):
    """Only for those who turned it on. True and False are from 0.4.2."""
    await setup_butler(**({} if mode is None else {"suggest": mode}))
    result = await say(home, "turn on the desk lamp")
    assert not result.continue_conversation
    assert not exposed(home)


async def test_never_offered(home, setup_butler):
    """Neither what is dangerous, nor what is not meant for people."""
    add(home, "lock.shed", "Shed lock")
    add(home, "cover.garage", "Big door", device_class="garage")
    add(home, "cover.drive", "Drive gate", device_class="gate")
    add(home, "switch.setup", "Child lock")
    er.async_get(home).async_update_entity(
        "switch.setup", entity_category=EntityCategory.CONFIG
    )
    add(home, "switch.twin_1", "Twin")
    add(home, "switch.twin_2", "Twin", area="Hall")
    add(home, "switch.yard", "Yard gate opener")
    add(home, "switch.relay_1", "Opener")
    add(home, "lock.relay", "Relay")
    registry = er.async_get(home)
    entry = MockConfigEntry()
    entry.add_to_hass(home)
    device = dr.async_get(home).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "relay")}, name="Relay"
    )
    for entity_id in ("switch.relay_1", "lock.relay"):
        registry.async_update_entity(entity_id, device_id=device.id)
    await setup_butler(suggest="switching")
    for sentence in (
        "turn on the yard gate opener",
        "turn on the opener",
        "turn on the shed lock",
        "unlock the shed lock",
        "open the big door",
        "open the drive gate",
        "turn on the child lock",
        "turn on the twin",
        "is the desk lamp on",
        "turn on the unicorn",
    ):
        result = await say(home, sentence)
        assert result.response.speech_slots["assist_butler"] != "suggestion"
        assert not result.continue_conversation, sentence


async def test_with_an_ai(home, setup_butler, ai, light_on, desk):
    """A device that was named clearly does not need the AI."""
    await setup_butler(interpreter=AI, style="neutral", suggest="switching")
    result = await say(home, "turn on the desk lamp")
    assert spoken(result) == ASKED
    result = await say(home, "yes", result.conversation_id)
    assert spoken(result) == "The light is on."
    assert not ai.asked


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Torsteuerung", True),
        ("Garagentor", True),
        ("Haustür", True),
        ("Schloss Werkstatt", True),
        ("Yard gate", True),
        ("Front door", True),
        ("Ventilator", False),
        ("Motor", False),
        ("Schaltaktor", False),
        ("Indicator", False),
        ("Door lock", True),
        ("Stehlampe", False),
        ("Living room clock", False),
        ("Kaffeemaschine", False),
        ("Desk lamp", False),
    ],
)
def test_names(name, expected):
    """Gates and locks can be recognized by their name."""
    assert bool(_SECURES.search(name)) is expected


async def test_question_is_no_command(home, setup_butler, desk):
    """Asking whether it is on does not allow switching it."""
    await setup_butler(suggest="switching")
    assert not (await say(home, "is the desk lamp on")).continue_conversation


async def test_rewritten_command(home, setup_butler, ai, light_on, desk):
    """The only lamp of a room, after an AI made sense of the sentence."""
    # The AI may only name areas with something in them
    add(home, "sensor.office", "Office damp", exposed=True)
    await setup_butler(interpreter=AI, style="neutral", suggest="switching")
    ai.answers = [command("Turn on the lights in the office")]
    result = await say(home, "it is so dark in the office")
    assert spoken(result) == ASKED
    assert result.response.speech_slots["assist_butler"] == "suggestion"
    result = await say(home, "yes", result.conversation_id)
    assert spoken(result) == "The light is on."
    assert [call.data["entity_id"] for call in light_on] == [[DESK]]


@pytest.mark.parametrize(
    ("answer", "kind", "expected"),
    [
        ("it is it", "chatter", "I did not understand that. Which room?"),
        ("it is it", "unclear", "I did not understand that. Which room?"),
        ("no", "chatter", ""),
        ("no", "unclear", ""),
    ],
)
async def test_no_silence_after_a_question(
    home,
    setup_butler,
    ai,
    answer,
    kind,
    expected,
):
    """Whoever answers us was talking to us."""
    await setup_butler(interpreter=AI, style="neutral", unrecognized="reply")
    ai.answers = [{"kind": "question", "question": "Which room?"}, {"kind": kind}]
    result = await say(home, "make it brighter somewhere")
    assert spoken(result) == "Which room?"
    assert spoken(await say(home, answer, result.conversation_id)) == expected
    ai.answers = [{"kind": "chatter"}]
    result = await say(home, "dinner is ready now")
    assert spoken(result) in ("Do you mean me?", "Can I do something?")
