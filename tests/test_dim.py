"""Brighter and darker for one light or a room, and the questions about it."""

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.assist_butler import dim
from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_interpreter import AI
from .test_learning import device, say  # noqa: F401

PACKS = load_languages()
CEILING, FLOOR, PLUG, TABLE, HALL = (
    "light.ceiling",
    "light.floor",
    "light.plug",
    "light.table",
    "light.hall",
)
NAMES = {
    CEILING: ("Ceiling lamp Office", "Office"),
    FLOOR: ("Floorlamp Office", "Office"),
    PLUG: ("Neon sign Office", "Office"),
    TABLE: ("Tablelamp Office", "Office"),
    HALL: ("Ceiling lamp Hall", "Hall"),
}
TEXTS = {
    "ask_which": ["{names} or all?"],
    "ask_which_many": ["All or one?"],
    "ask_turn_on": ["Turn on {name}?"],
    "ask_other": ["Not {name}. {other}?"],
    "cannot_dim": ["Not {name}."],
    "nothing_on": ["All off."],
    "light_brightness": ["Done."],
    "light_on": ["On."],
}


@pytest.fixture
def office(home):
    """Lights that really change. The neon sign is only on or off."""
    registry = er.async_get(home)
    log = []

    def put(entity_id, percent):
        mode = "onoff" if entity_id == PLUG else "brightness"
        attributes = {
            "friendly_name": NAMES[entity_id][0],
            "supported_color_modes": [mode],
        }
        if percent:
            attributes["brightness"] = round(percent * 2.55)
        home.states.async_set(entity_id, "on" if percent else "off", attributes)

    async def handle(call):
        ids = call.data["entity_id"]
        for entity_id in [ids] if isinstance(ids, str) else ids:
            percent = call.data.get("brightness_pct", 100)
            percent = percent if call.service == "turn_on" else 0
            log.append((entity_id, percent))
            put(entity_id, percent)

    for domain in ("light", "homeassistant"):
        for service in ("turn_on", "turn_off"):
            home.services.async_register(domain, service, handle)
    for entity_id, (name, area) in NAMES.items():
        area_id = ar.async_get(home).async_get_or_create(area).id
        entry = registry.async_get_or_create(
            "light", "test", entity_id, suggested_object_id=entity_id[6:]
        )
        registry.async_update_entity(entry.entity_id, area_id=area_id, name=name)
        async_expose_entity(home, "conversation", entity_id, True)
        put(entity_id, 0)

    def on(*lights):
        for light in lights:
            put(light, 50)

    log_on = type("Log", (), {"on": staticmethod(on), "calls": log})
    return log_on


@pytest.fixture
async def chat(home, setup_butler, office, device):  # noqa: F811
    """Talk in the office, and answer in the same conversation."""
    await setup_butler(responses=TEXTS)
    place = device("Office")

    async def talk(*texts):
        conversation = {}
        for text in texts:
            result = await say(home, text, place, **conversation)
            conversation = {"conversation_id": result.conversation_id}
        return spoken(result), result.continue_conversation

    return talk


async def test_only_one(chat, office):
    """Nothing to ask."""
    office.on(FLOOR, PLUG, HALL)
    assert await chat("darker") == ("Done.", False)
    assert await chat("too bright") == ("Done.", False)
    assert office.calls == [(FLOOR, 25), (FLOOR, 5)]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("the floorlamp", {FLOOR}),
        ("ceiling lamp and floorlamp", {CEILING, FLOOR}),
        ("both", {CEILING, FLOOR}),
        ("all of them", {CEILING, FLOOR}),
        ("yes", {CEILING, FLOOR}),
        ("no", set()),
    ],
)
async def test_which(chat, office, answer, expected):
    """Names without the room, and it is remembered."""
    office.on(CEILING, FLOOR, PLUG)
    assert await chat("darker") == ("Ceiling lamp, Floorlamp or all?", True)
    await chat("darker", answer)
    assert {light for light, _ in office.calls} == expected
    assert all(percent == 25 for _, percent in office.calls)
    if expected:
        office.calls.clear()
        assert await chat("a bit brighter") == ("Done.", False)
        assert {light for light, _ in office.calls} == expected


async def test_whatever(chat, office, monkeypatch):
    """Any one of them, but only one."""
    office.on(CEILING, FLOOR)
    monkeypatch.setattr("random.choice", lambda lights: lights[-1])
    await chat("darker", "I don't care")
    assert office.calls == [(FLOOR, 25)]


async def test_many(chat, office):
    """No long lists."""
    office.on(CEILING, FLOOR, TABLE)
    assert (await chat("darker"))[0].count(",") == 2
    extra = PACKS["en"]
    assert dim._MOST_NAMES == 3 and extra["dim"]["any"]


async def test_exact_name_wins(home, chat, office):
    """There is a lamp, and one with a longer name."""
    er.async_get(home).async_update_entity(TABLE, name="LED-Floorlamp Office")
    state = home.states.get(TABLE)
    attributes = {**state.attributes, "friendly_name": "LED-Floorlamp Office"}
    office.on(CEILING, FLOOR)
    home.states.async_set(TABLE, "on", {**attributes, "brightness": 128})
    await chat("darker", "the floorlamp")
    assert office.calls == [(FLOOR, 25)]


async def test_too_many(chat, office, monkeypatch):
    """Then names still work as an answer."""
    monkeypatch.setattr(dim, "_MOST_NAMES", 2)
    office.on(CEILING, FLOOR, TABLE)
    assert await chat("darker") == ("All or one?", True)
    await chat("darker", "tablelamp")
    assert office.calls == [(TABLE, 25)]


async def test_nothing_on(chat, office):
    """Brighter can only mean to turn one on, and too bright is the sun."""
    assert await chat("darker") == ("All off.", False)
    assert (await chat("too bright"))[0] not in ("All off.", "Done.")
    assert await chat("brighter") == ("Turn on Ceiling lamp?", True)
    assert not office.calls
    assert (await chat("brighter", "yes"))[0] == "On."
    assert office.calls == [(CEILING, 100)]


async def test_by_name(chat, office):
    """That one and no other, also right after something else."""
    office.on(CEILING, FLOOR)
    await chat("turn on tablelamp office")
    office.calls.clear()
    assert await chat("floorlamp darker") == ("Done.", False)
    assert await chat("the floorlamp is too bright") == ("Done.", False)
    assert await chat("set the floorlamp to 70%") == ("Done.", False)
    assert office.calls == [(FLOOR, 25), (FLOOR, 5), (FLOOR, 70)]


async def test_other_device(chat, office):
    """What cannot be dimmed is not touched, another one is suggested."""
    office.on(PLUG)
    assert (await chat("neon sign darker")) == ("Not Neon sign.", False)
    office.on(FLOOR)
    assert await chat("neon sign darker") == ("Not Neon sign. Floorlamp?", True)
    await chat("neon sign 20%", "yes")
    assert office.calls == [(FLOOR, 20)]
    await chat("neon sign 30%", "rather the tablelamp")
    assert office.calls[-1:] != [(PLUG, 30)]


async def test_the_lights(chat, office):
    """All that are on, without a question. If none is on, all."""
    office.on(CEILING, FLOOR, PLUG)
    assert await chat("make the lights darker") == ("Done.", False)
    assert sorted(office.calls) == [(CEILING, 25), (FLOOR, 25)]
    office.calls.clear()
    await chat("lights 40%")
    assert sorted(office.calls) == [(CEILING, 40), (FLOOR, 40)]
    office.calls.clear()
    office.on(HALL)
    await chat("lights in the hall darker")
    assert office.calls == [(HALL, 25)]


async def test_all_off_percent(chat, office):
    """Everything that can be dimmed."""
    await chat("lights 40 percent")
    assert sorted(office.calls) == [(CEILING, 40), (FLOOR, 40), (TABLE, 40)]


async def test_other_room(home, setup_butler, office, device):  # noqa: F811
    """None here, several elsewhere: ask for the room."""
    await setup_butler(responses={**TEXTS, "ask_room": ["Which room?"]})
    kitchen = device("Kitchen")
    office.on(CEILING, HALL)
    result = await say(home, "ceiling lamp darker", kitchen)
    assert spoken(result) == "Which room?"
    await say(home, "hall", kitchen, conversation_id=result.conversation_id)
    assert office.calls == [(HALL, 25)]


@pytest.mark.parametrize(
    ("text", "addressed"),
    [
        ("Mach das Licht dunkler", True),
        ("Licht heller", True),
        ("Licht 50 Prozent", True),
        ("Dunkler", False),
        ("Mach's dunkler.", False),
        ("Dunkler. Mach es dunkler.", False),
        ("Heller, heller, heller!", False),
        ("Mach mal ein bisschen heller", False),
        ("Hier ist es zu hell", False),
        ("Das Licht ist zu hell", False),
        ("Lautstärke 50 Prozent", None),
        ("Rollladen 50 Prozent", None),
        ("Wie hell ist es", None),
        ("Musik lauter", None),
        ("50 Prozent", None),
        ("Licht an", None),
        ("Heller Wahnsinn", None),
        ("Wann wird es dunkler", None),
    ],
)
def test_german(home, office, device, text, addressed):  # noqa: F811
    """What is about lights, and what is not."""
    office.on(FLOOR)
    plan = dim.understand(home, text, PACKS["de"], device("Office"))
    assert (plan and plan.addressed) == addressed


async def test_not_exposed_and_examine(home, setup_butler, office, device):  # noqa: F811
    """Only what Assist may switch, and the test page says what happens."""
    entry = await setup_butler(responses=TEXTS)
    office.on(CEILING, FLOOR)
    place = device("Office")
    found = await async_examine(home, entry, "darker", place)
    assert (found.key, found.values["name"]) == (
        "dim_says",
        "Ceiling lamp, Floorlamp or all?",
    )
    async_expose_entity(home, "conversation", CEILING, False)
    found = await async_examine(home, entry, "darker", place)
    assert (found.key, found.values["name"]) == ("dim", "Floorlamp Office")
    assert not office.calls


@pytest.mark.parametrize("language", sorted(PACKS))
def test_questions(language):
    """Without a question mark nobody would listen."""
    pack = PACKS[language]
    styles = [*pack["styles"].values()]
    styles += [c["responses"] for c in pack["characters"].values()]
    for style in styles:
        for key in ("ask_which", "ask_which_many", "ask_turn_on", "ask_other"):
            assert all(text.endswith("?") for text in style[key])


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["Deckenlicht Büro Tom", "Licht Büro Tom"], "Deckenlicht"),
        (["Licht Büro Tom Decke", "Deckenlicht im Büro von Tom"], "Deckenlicht"),
        (["WLED-Stehlampe Büro Tom", "Wled Stehlampe"], "WLED-Stehlampe"),
        (["Hexagon_Light"], "Hexagon Light"),
        (["Arbeitsplatte", "Arbeitsplatte (Kueche)"], "Arbeitsplatte"),
        (["Licht Büro Tom"], "Licht"),
        (["Büro Tom"], "Büro Tom"),
    ],
)
def test_short_names(names, expected):
    """What people would call it."""
    rooms = ["Büro Tom", "Büro von Tom"]
    assert dim.short_name(names, rooms, PACKS["de"]) == expected


@pytest.mark.parametrize(
    ("answer", "count"),
    [
        ("Egal.", 1),
        ("Ist mir egal.", 1),
        ("Völlig egal", 1),
        ("Irgendeine", 1),
        ("Such dir eine aus.", 1),
        ("Keine Ahnung", 1),
        ("Alle.", 2),
        ("Beide bitte", 2),
        ("Ja", 2),
        ("Die Floorlamp", 1),
        ("Nein.", 0),
        ("Nee, lass", 0),
        ("Keine", 0),
        ("Abbrechen", 0),
    ],
)
async def test_german_answers(home, setup_butler, office, device, answer, count):  # noqa: F811
    """The whole way in German: other words mean no there."""
    await setup_butler(responses=TEXTS)
    office.on(CEILING, FLOOR)
    place = device("Office")
    first = await say(home, "Dunkle.", place, language="de")
    assert first.continue_conversation
    result = await say(
        home, answer, place, language="de", conversation_id=first.conversation_id
    )
    assert len(office.calls) == count
    assert not result.continue_conversation


async def test_only_one_can_change(home, setup_butler, office, device):  # noqa: F811
    """So there is nothing to ask."""
    await setup_butler(responses=TEXTS)
    office.on(CEILING, FLOOR)
    await home.services.async_call(
        "light", "turn_on", {"entity_id": FLOOR, "brightness_pct": 100}, blocking=True
    )
    office.calls.clear()
    result = await say(home, "brighter", device("Office"))
    assert spoken(result) == "Done."
    assert office.calls == [(CEILING, 75)]


@pytest.mark.parametrize(
    ("text", "passed_on"),
    [
        ("30.", False),
        ("Dreißig", False),
        ("fünf", False),
        ("Hundert", False),
        ("einundzwanzig", False),
        ("30 Grad", True),
        ("Licht an", True),
    ],
)
async def test_no_temperature(home, setup_butler, ai, monkeypatch, text, passed_on):
    """To Home Assistant a number alone is a temperature, so it never gets one."""
    asked = []

    async def handle(hass, user_input, chat_log):
        asked.append(user_input.text)

    monkeypatch.setattr(
        "homeassistant.components.conversation.async_handle_intents", handle
    )
    ai.answers = [{"kind": "unclear"}] * 3
    await setup_butler(interpreter=AI)
    await say(home, text, language="de")
    assert (text in asked) is passed_on


async def test_said_again_after_silence(home, setup_butler, office, device, ai):  # noqa: F811
    """Nobody answered, and the same command comes once more: no AI."""
    await setup_butler(responses=TEXTS, interpreter=AI)
    office.on(CEILING, FLOOR)
    place = device("Office")
    first = await say(home, "darker", place)
    again = {"conversation_id": first.conversation_id}
    second = await say(home, "darker", place, **again)
    assert spoken(second) == "Ceiling lamp, Floorlamp or all?"
    await say(home, "all of them to 30%", place, **again)
    assert sorted(office.calls) == [(CEILING, 30), (FLOOR, 30)]
    assert not ai.asked


async def test_question_stays_open(home, setup_butler, office, device, ai):  # noqa: F811
    """After "pardon?" the answer still belongs to the question."""
    await setup_butler(
        responses={**TEXTS, "not_understood": ["Pardon?"]}, unrecognized="reply"
    )
    office.on(CEILING, FLOOR)
    place = device("Office")
    first = await say(home, "darker", place)
    again = {"conversation_id": first.conversation_id}
    asked = spoken(await say(home, "giraffe", place, **again))
    assert asked == "Pardon? Ceiling lamp, Floorlamp or all?"
    await say(home, "whatever", place, **again)
    assert len(office.calls) == 1


async def test_ai_keeps_its_question(home, setup_butler, device, ai):  # noqa: F811
    """ "30" after "pardon?" goes to the AI, with what it asked."""
    await setup_butler(
        interpreter=AI, unrecognized="reply", responses={"not_understood": ["Pardon?"]}
    )
    unclear = {"kind": "unclear"}
    ai.answers = [{"kind": "question", "question": "How much?"}, unclear, unclear]
    place = device("Kitchen")
    first = await say(home, "do the thing over there", place)
    again = {"conversation_id": first.conversation_id}
    await say(home, "blue giraffe", place, **again)
    await say(home, "30", place, **again)
    assert len(ai.asked) == 3
    assert "How much?" in ai.asked[2]
