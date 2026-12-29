"""What the butler says without an AI."""

from datetime import timedelta

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import State
from homeassistant.util import dt as dt_util
import pytest

from custom_components.assist_butler import certain, news
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_learning import handled_by
from .test_local import AI, HOME, LOCAL, ais  # noqa: F401
from .test_writer import NO_NAME, TOM, tom, write  # noqa: F401

PACKS = load_languages()


@pytest.fixture
def day(home, tom, monkeypatch, freezer):  # noqa: F811
    """Tom was away from 9:09 until 12:03, and now it is 14:50."""
    midnight = dt_util.start_of_local_day()

    def at(hours, minutes):
        return midnight + timedelta(hours=hours, minutes=minutes)

    rows = {
        TOM: [
            (at(-30, 0), "home"),
            (at(9, 9), "not_home"),
            (at(10, 0), "work"),
            (at(10, 5), "unavailable"),
            (at(10, 6), "not_home"),
            (at(12, 3), "home"),
            # The phone was gone for a moment
            (at(13, 0), "not_home"),
            (at(13, 2), "home"),
        ]
    }

    async def found(hass, state, start):
        return [
            State(state.entity_id, value, last_changed=when)
            for when, value in rows.get(state.entity_id, [])
        ]

    monkeypatch.setattr(news, "async_rows", found)
    monkeypatch.setattr(certain, "async_rows", found)
    freezer.move_to(at(14, 50))
    # Set before, so with the time of the computer
    tom_now = home.states.get(TOM)
    home.states.async_set(TOM, tom_now.state, tom_now.attributes, force_update=True)
    home.states.async_set("binary_sensor.leak", "off", {"device_class": "moisture"})
    async_expose_entity(home, "conversation", "binary_sensor.leak", True)
    return rows, at


async def test_while_away(home, setup_butler, ais, day):  # noqa: F811
    """What happened then, not what happened today."""
    rows, at = day
    entry = await setup_butler(**NO_NAME)
    question = "Did anything happen while I was away?"
    away = "You were away from today 09:09 until 12:03."
    ais.answers[LOCAL] = [{"about": "news"}]
    result = await write(home, question)
    nothing = PACKS["en"]["news"]["nothing_then"]
    assert spoken(result) == f"{away} {nothing}"
    assert handled_by(result) == "news"
    rows["binary_sensor.leak"] = [
        (at(8, 0), "on"),
        (at(8, 5), "off"),
        (at(11, 0), "on"),
        (at(11, 5), "off"),
    ]
    ais.answers[LOCAL] = [{"about": "news"}]
    text = spoken(await write(home, question))
    assert text.startswith(away)
    assert "11:00" in text and "08:00" not in text
    # Where somebody is may not be read
    async_expose_entity(home, "conversation", TOM, False)
    user_input_answer = await entry_certain(entry, home, question)
    assert user_input_answer is None


async def entry_certain(entry, home, question):
    """Ask only the part without an AI."""
    from homeassistant.components.conversation import ConversationInput
    from homeassistant.core import Context

    from custom_components.assist_butler import writer as w

    agent = home.data["entity_components"]["conversation"].get_entity(
        "conversation.assist_butler"
    )
    typed = ConversationInput(
        text=question,
        context=Context(user_id="tom1"),
        conversation_id=None,
        device_id=None,
        satellite_id=None,
        language="en",
        agent_id="conversation.assist_butler",
    )
    with w.typing(w.find(home, typed, [])):
        return await agent._async_certain(question, [], typed)


@pytest.mark.parametrize(
    ("question", "before", "expected"),
    [
        (
            "Was I at home at that time?",
            "It was at 13:32 until 13:34.",
            "Yes. At 13:32",
        ),
        ("Was I at home then?", "At 10:10.", "No. At 10:10 you were away."),
        ("Was I away at 10:10?", "", "Yes. At 10:10 you were away."),
        ("Was I at home at 12:03?", "", "Yes. At 12:03 you were at home."),
        ("Was I at home at 13:01?", "", "Yes. At 13:01 you were at home."),
        (
            "Was I at home then?",
            "At 10:10 and at 12:33.",
            "At 10:10 you were away. At 12:33 you were at home.",
        ),
        ("Was I at home then?", "yesterday 20:00", "Yes. At 20:00 you were at home."),
        ("Was I at home at 11?", "", "No. At 11:00 you were away."),
        ("Was I at home at 1 pm?", "", "Yes. At 13:00 you were at home."),
        ("Check whether I was at home at 11:00", "", "No. At 11:00"),
        ("Was I at home then?", "On Friday at 10:10.", None),
        ("Was I at home then?", "It is warm.", None),
        ("Was I at home at 23:30?", "", None),
        ("Was I at home today?", "At 10:10.", None),
        ("Was the door open then?", "At 10:10.", None),
    ],
)
async def test_was_home(home, day, question, before, expected):
    """Times are compared here, not by a small model."""
    pack = PACKS["en"]
    said = await certain.async_was_home(
        home, TOM, question, [before], pack["certain"], pack["questions"]
    )
    assert said == expected or (expected and said.startswith(expected))


async def test_home_or_away(home, setup_butler, ais, day, monkeypatch):  # noqa: F811
    """The answer has the time, the rest is known."""

    async def answer(*_, **__):
        return "It was turned on at 10:10."

    monkeypatch.setattr(
        "custom_components.assist_butler.conversation.async_answer", answer
    )
    await setup_butler(**NO_NAME)
    question = "Was the light turned on when I was at home or when I was not?"
    ais.answers[LOCAL] = [{**HOME, "when": "past"}]
    result = await write(home, question)
    assert spoken(result) == "It was turned on at 10:10. At 10:10 you were away."
    ais.answers[LOCAL] = [{**HOME, "when": "past"}]
    result = await write(home, "Was the light turned on today?")
    assert spoken(result) == "It was turned on at 10:10."


async def test_still_away(home, day):
    """Typed on the way."""
    rows, at = day
    rows[TOM] = rows[TOM][:2]
    home.states.async_set(TOM, "not_home", {"friendly_name": "Tom Hill"})
    times = await certain.async_times(home, TOM)
    begin, end = certain.last_absence(times)
    assert (begin, end) == (at(9, 9), None)
    pack = PACKS["en"]
    said = certain.absence(begin, end, pack["certain"], pack["questions"])
    assert said == "You have been away since today 09:09."


async def test_updates(home, setup_butler, ais):  # noqa: F811
    """Also when spoken, and without an AI."""
    texts = PACKS["en"]["certain"]
    question = "Are there any updates?"
    assert certain.updates(home, question, [], texts) is None
    home.states.async_set("update.core", "off", {"title": "Core"})
    assert certain.updates(home, question, [], texts) == "There are no updates."
    home.states.async_set("update.core", "on", {"title": "Core", "latest_version": "2"})
    assert certain.updates(home, question, [], texts) == "There is an update: Core 2."
    assert "no updates" in certain.updates(home, question, ["update.core"], texts)
    for number in range(6):
        home.states.async_set(f"update.x{number}", "on", {"title": f"X{number}"})
    assert certain.updates(home, question, [], texts).endswith("X3 and 2 more.")
    assert certain.updates(home, "Install the update", [], texts) is None
    await setup_butler(**NO_NAME)
    result = await write(home, question, user=None)
    assert "7 updates" in spoken(result)
    assert not ais.asked[LOCAL] and not ais.asked[AI]


@pytest.mark.parametrize(
    ("key", "yes", "no"),
    [
        (
            "while_away",
            [
                "Gab es Vorkommnisse während ich nicht zu Hause war ?",
                "War was los, als ich weg war?",
                "War alles in Ordnung in meiner Abwesenheit?",
            ],
            ["Wie lange war ich weg?", "Seit wann bin ich zu Hause ?"],
        ),
        (
            "was_i",
            [
                "War ich zu dem Zeitpunkt bereits zu hause ?",
                "War ich da schon weg?",
                "Kontrolliere deine Angabe, ob ich um 11:00 zu Hause war",
            ],
            ["Wann war ich zu Hause?", "War ich gut?"],
        ),
        (
            "then",
            ["War ich zu dem Zeitpunkt zu hause ?", "War ich da schon zu Hause?"],
            ["War ich heute zu Hause?", "War ich da?"],
        ),
        (
            "home_or_away",
            [
                "ob die Heizung verstellt worden ist, als ich zu Hause war oder als "
                "ich nicht zu hause war."
            ],
            ["War das Licht an, als ich weg war?"],
        ),
        (
            "updates",
            ["Stehen Updates aus ?", "Gibt es Aktualisierungen?"],
            ["Installiere das Update", "Mach ein Update"],
        ),
    ],
)
def test_german(key, yes, no):
    """The sentences that were typed."""
    texts = PACKS["de"]["certain"]
    assert all(certain._matches(texts, key, sentence) for sentence in yes)
    assert not any(certain._matches(texts, key, sentence) for sentence in no)


@pytest.mark.parametrize(
    ("sentence", "before", "expected"),
    [
        ("Und um 11:00", "War ich um 13:35 zu Hause ?", "war ich um 11:00 zu hause ?"),
        ("Und um 11 Uhr?", "War ich um 9 Uhr weg?", "war ich 11:00 weg?"),
        ("Und um 11:00", "War ich da zu Hause?", "war ich da zu hause 11:00?"),
        ("Und um 11:00", "Wie warm war es um 13:35?", None),
        ("Und gestern", "War ich um 13:35 zu Hause?", None),
    ],
)
def test_another_time(sentence, before, expected):
    """And at eleven?"""
    texts = PACKS["de"]["certain"]
    assert certain.another_time(sentence, before, texts) == expected


async def test_and_at_eleven(home, setup_butler, ais, day):  # noqa: F811
    """What follows is worked out, too, and an objection changes nothing about it."""
    from .test_asked import COMPLAINT

    await setup_butler(**NO_NAME)
    first = await write(home, "Was I at home at 13:35?")
    assert spoken(first) == "Yes. At 13:35 you were at home."
    same = {"conversation_id": first.conversation_id}
    no = "No. At 11:00 you were away."
    assert spoken(await write(home, "And at 11:00?", **same)) == no
    assert not ais.asked[LOCAL]
    for _ in range(2):
        ais.answers[LOCAL] = [COMPLAINT]
        result = await write(home, "That is wrong, please check it", **same)
        assert spoken(result).endswith(f"stays like that: {no}")
    assert not ais.asked[AI]
