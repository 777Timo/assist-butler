"""Sentences about what was switched just before."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.assist_butler import follow
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_interpreter import AI, command
from .test_learning import device, say  # noqa: F401

LAMP, DESK = "light.lamp", "light.desk"


@pytest.fixture
def lights(home):
    """Two lights in the kitchen that really change, and a log of the calls."""
    area = ar.async_get(home).async_get_area_by_name("Kitchen")
    registry = er.async_get(home)
    entry = registry.async_get_or_create(
        "light", "test", "desk", suggested_object_id="desk"
    )
    registry.async_update_entity(entry.entity_id, area_id=area.id, name="Desk")
    async_expose_entity(home, "conversation", DESK, True)
    log = []

    def put(entity_id, state, brightness=255):
        attributes = {
            "friendly_name": entity_id[6:].capitalize(),
            "supported_color_modes": ["brightness"],
        }
        if state == "on":
            attributes["brightness"] = brightness
        home.states.async_set(entity_id, state, attributes)

    async def handle(call):
        ids = call.data["entity_id"]
        for entity_id in [ids] if isinstance(ids, str) else ids:
            pct = call.data.get("brightness_pct")
            log.append((entity_id, call.service, pct))
            put(
                entity_id,
                call.service[5:],
                255 if pct is None else round(pct * 2.55),
            )

    for domain in ("light", "homeassistant"):
        for service in ("turn_on", "turn_off"):
            home.services.async_register(domain, service, handle)
    put(LAMP, "off")
    put(DESK, "on")
    home.put = put
    return log


async def chat(home, *texts, place):
    """Say one after the other, return the last answer."""
    for text in texts:
        result = await say(home, text, place)
    return result


async def test_only_what_was_turned_on(home, setup_butler, lights, device):  # noqa: F811
    """The desk was on before, so it is not too bright because of that."""
    # By day the closed blind in the kitchen would come first
    home.states.async_set("sun.sun", "below_horizon")
    await setup_butler(responses={"light_off": ["{name} off."]})
    kitchen = device("Kitchen")
    result = await chat(home, "turn on Lamp", "it's too bright", place=kitchen)
    assert spoken(result) == "Lamp off."
    assert lights[-1] == (LAMP, "turn_off", None)
    assert home.states.get(DESK).state == "on"
    # And back
    await chat(home, "turn it on again", place=kitchen)
    assert lights[-1] == (LAMP, "turn_on", None)
    await chat(home, "turn it off again", place=kitchen)
    assert lights[-1] == (LAMP, "turn_off", None)
    await chat(home, "too dark", place=kitchen)
    assert lights[-1] == (LAMP, "turn_on", None)


async def test_whole_room(home, setup_butler, lights, device):  # noqa: F811
    """If the room was turned on, only what was off before goes off again."""
    await setup_butler()
    await chat(
        home,
        "turn on the lights in the kitchen",
        "too bright",
        place=device("Kitchen"),
    )
    assert home.states.get(LAMP).state == "off"
    assert home.states.get(DESK).state == "on"


async def test_brightness(home, setup_butler, lights, device):  # noqa: F811
    """Step by step, never off, and it says so at the end."""
    # By day the closed blind in the kitchen would come first
    home.states.async_set("sun.sun", "below_horizon")
    await setup_butler(responses={"already_set": ["That's all."]})
    kitchen = device("Kitchen")
    await chat(home, "turn on Lamp", "a bit darker please", place=kitchen)
    assert lights[-1] == (LAMP, "turn_on", 75)
    # It was dimmed, so this is not about turning it off
    await chat(home, "still too bright", "too bright", place=kitchen)
    assert lights[-1] == (LAMP, "turn_on", 50)
    await chat(home, "darker", "darker", place=kitchen)
    assert lights[-1] == (LAMP, "turn_on", 5)
    count = len(lights)
    assert spoken(await chat(home, "darker", place=kitchen)) == "That's all."
    assert len(lights) == count
    await chat(home, "brighter", place=kitchen)
    assert lights[-1] == (LAMP, "turn_on", 30)


async def test_nothing_to_refer_to(
    home,
    setup_butler,
    lights,
    device,  # noqa: F811
    monkeypatch,
):
    """Another room, too late, switched by hand or not allowed: hands off."""
    # What is done for the room instead has its own tests
    monkeypatch.setattr(
        "custom_components.assist_butler.dim.understand", lambda *args: None
    )
    await setup_butler()
    kitchen, attic = device("Kitchen"), device("Attic")
    await chat(home, "turn on Lamp", place=kitchen)
    count = len(lights)
    await chat(home, "too bright", place=attic)
    home.put(LAMP, "off")
    await chat(home, "too bright", place=kitchen)
    home.put(LAMP, "on")
    async_expose_entity(home, "conversation", LAMP, False)
    await chat(home, "too bright", place=kitchen)
    async_expose_entity(home, "conversation", LAMP, True)
    now = follow.monotonic()
    monkeypatch.setattr(follow, "monotonic", lambda: now + follow.WITHIN + 1)
    await chat(home, "too bright", place=kitchen)
    assert len(lights) == count


async def test_something_else_in_between(home, setup_butler, lights, device):  # noqa: F811
    """ "It" is what was done last, but only lights can be too bright."""
    entry = await setup_butler()
    kitchen = device("Kitchen")
    await chat(home, "turn on Lamp", place=kitchen)
    entry.runtime_data.recent.other(kitchen)
    count = len(lights)
    await chat(home, "turn it off again", place=kitchen)
    assert len(lights) == count
    await chat(home, "too bright", place=kitchen)
    assert lights[-1] == (LAMP, "turn_off", None)


async def test_ai_knows(home, setup_butler, lights, device, ai):  # noqa: F811
    """Other words go to the AI, with what they may be about, and are not learned."""
    entry = await setup_butler(interpreter=AI, learn=True)
    kitchen = device("Kitchen")
    ai.answers = [command("Turn off Lamp")] * 2
    for _ in range(2):
        await chat(home, "turn on Lamp", "my poor eyes hurt", place=kitchen)
        assert lights[-1] == (LAMP, "turn_off", None)
    assert "Just turned on by voice: Lamp." in ai.asked[0]
    assert "Turn (on|off) (Lamp)" in ai.asked[0]
    assert not entry.runtime_data.memory.known


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("Zu hell", "off"),
        ("Es ist zu hell.", "off"),
        ("Das ist mir aber viel zu hell!", "off"),
        ("Das blendet mich", "off"),
        ("Mach es wieder aus", "off"),
        ("Mach das Licht wieder aus", "off"),
        ("Mach das rückgängig", "off"),
        ("Etwas dunkler bitte", "darker"),
        ("Mach mal heller", "brighter"),
        ("Zu dunkel", "brighter"),
        ("Wieder an", None),
        ("Im Flur ist es zu hell", None),
        ("Mach das Licht aus", None),
        ("Aus", None),
        ("Zu warm", None),
    ],
)
def test_german(home, lights, text, action):
    """After a lamp was turned on."""
    recent = follow.Recent(home)
    recent._remember("x", [LAMP], True, dimmed=False)
    home.put(LAMP, "on")
    step = recent.understand("x", text, load_languages()["de"])
    assert (step.action if step else None) == action
