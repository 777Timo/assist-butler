"""Doubts, tips of the user, and what is remembered of them."""

from datetime import timedelta

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, State
from homeassistant.util import dt as dt_util
import pytest

from custom_components.assist_butler import advice
from custom_components.assist_butler.background import _async_targets
from custom_components.assist_butler.learning import Memory
from custom_components.assist_butler.questions import Fact, tidy_numbers
from custom_components.assist_butler.responses import load_languages

from .pages import open_page
from .test_fallback import AGENT, spoken
from .test_learning import device, handled_by, say  # noqa: F401
from .test_local import AI, HOME, LOCAL, OPTIONS, ais  # noqa: F401

PACKS = load_languages()
WANTED = {**OPTIONS, "ask_advice": True}
QUESTION = "Is the dryer running?"
ASKS = PACKS["en"]["advice"]["ask"]
FITS, NOT, NO_HELP = {"fits": "yes"}, {"fits": "no"}, {"helps": "no"}
UNKNOWN = {"kind": "home", "question": QUESTION, "when": "now"}


@pytest.fixture
def plug(home):
    """What tells whether the dryer is running, but nobody would know."""
    home.states.async_set(
        "sensor.p",
        "412",
        {"friendly_name": "Plug basement", "unit_of_measurement": "W"},
    )
    home.states.async_set("switch.d", "off", {"friendly_name": "Dryer child lock"})
    for entity_id in ("sensor.p", "switch.d"):
        async_expose_entity(home, "conversation", entity_id, True)


async def answer(home, before, text):
    """Say something in the same conversation."""
    return await conversation.async_converse(
        home, text, before.conversation_id, Context(), language="en", agent_id=AGENT
    )


async def _asked(home, ais):  # noqa: F811
    """No answer, so the user is asked where to look."""
    ais.answers[LOCAL] = [HOME, "0", "UNKNOWN"]
    ais.answers[AI] = [UNKNOWN]
    result = await say(home, QUESTION)
    assert any(spoken(result).endswith(ask) for ask in ASKS)
    assert result.continue_conversation
    return result


async def test_tip(home, setup_butler, ais, plug):  # noqa: F811
    """Asked for, followed, confirmed, and used the next time."""
    entry = await setup_butler(**WANTED)
    memory = entry.runtime_data.memory
    result = await _asked(home, ais)
    ais.answers[LOCAL] = ["0", "Yes, it needs 412 watts."]
    result = await answer(home, result, "Look at the plug in the basement")
    assert spoken(result) == "Yes, it needs 412 watts. Is that right?"
    assert result.continue_conversation
    request = ais.asked[LOCAL][-1]
    assert "Plug basement: 412 W" in request
    assert "Look at the plug in the basement" in request
    assert not memory.advice
    result = await answer(home, result, "yes")
    assert spoken(result) in PACKS["en"]["advice"]["noted"]
    assert not result.continue_conversation
    assert [item.label for item in memory.advice] == [
        "Is the dryer running? → Look at the plug in the basement"
    ]

    # Neither a doubt nor an AI outside this time
    ais.answers[LOCAL] = [HOME, "0", "Yes, the dryer needs 412 watts."]
    result = await say(home, "Is the dryer still running?")
    assert spoken(result) == "Yes, the dryer needs 412 watts."
    assert "Plug basement" in ais.asked[LOCAL][-1]
    assert not ais.answers[LOCAL]
    assert len(ais.asked[AI]) == 1


async def test_wrong_tip(home, setup_butler, ais, plug):  # noqa: F811
    """What did not help is not remembered, and there is an end to it."""
    entry = await setup_butler(**WANTED)
    result = await _asked(home, ais)
    ais.answers[LOCAL] = ["0", "It needs 412 watts."]
    result = await answer(home, result, "The plug in the basement")
    result = await answer(home, result, "no")
    assert spoken(result) in ASKS
    ais.answers[LOCAL] = ["0", "UNKNOWN"]
    result = await answer(home, result, "The child lock")
    assert spoken(result) == PACKS["en"]["advice"]["no_use"]
    assert not result.continue_conversation
    assert not entry.runtime_data.memory.advice


async def test_give_up(home, setup_butler, ais, plug):  # noqa: F811
    """Twice is enough."""
    await setup_butler(**WANTED)
    result = await _asked(home, ais)
    for expected in (ASKS, [PACKS["en"]["advice"]["give_up"]]):
        ais.answers[LOCAL] = ["0", "It needs 412 watts."]
        result = await answer(home, result, "The plug in the basement")
        result = await answer(home, result, "no")
        assert spoken(result) in expected
    assert not result.continue_conversation


@pytest.mark.parametrize("said", ["no", "No idea", "I don't know"])
async def test_no_tip(home, setup_butler, ais, plug, said):  # noqa: F811
    """Then that is it."""
    await setup_butler(**WANTED)
    result = await answer(home, await _asked(home, ais), said)
    assert not result.continue_conversation
    assert spoken(result) in ("", *PACKS["en"]["talk"]["fine"])


async def test_command_instead(home, setup_butler, ais, plug, light_on):  # noqa: F811
    """A command is no tip."""
    await setup_butler(**WANTED)
    result = await _asked(home, ais)
    await answer(home, result, "Turn on the lights in the kitchen")
    assert len(light_on) == 1


async def test_doubt(home, setup_butler, ais, plug):  # noqa: F811
    """An answer about something else is not simply claimed."""
    entry = await setup_butler(**WANTED)
    ais.answers[LOCAL] = [HOME, "0", "The child lock is off.", NOT, NO_HELP]
    result = await say(home, QUESTION)
    assert spoken(result) == (
        "I am not sure whether this answers your question: The child lock is off. "
        "Is that what you wanted to know?"
    )
    assert handled_by(result) == "home_ai"
    # No, and right away what to do instead
    ais.answers[LOCAL] = ["0", "It needs 412 watts."]
    result = await answer(home, result, "No, look at the plug in the basement")
    assert spoken(result) == "It needs 412 watts. Is that right?"
    await answer(home, result, "yes")
    tips = entry.runtime_data.memory.tips("en")
    assert tips == [(QUESTION, "look at the plug in the basement")]


async def test_right_after_all(home, setup_butler, ais, plug):  # noqa: F811
    """There is nothing to learn from a mere yes."""
    entry = await setup_butler(**WANTED)
    ais.answers[LOCAL] = [HOME, "0", "The child lock is off.", NOT, NO_HELP]
    result = await answer(home, await say(home, QUESTION), "yes")
    assert spoken(result) in PACKS["en"]["talk"]["fine"]
    assert not entry.runtime_data.memory.advice


@pytest.mark.parametrize("judged", [[FITS], [NOT, {"helps": "yes"}], [{}]])
async def test_no_doubt(home, setup_butler, ais, plug, judged):  # noqa: F811
    """One doubt is not enough."""
    await setup_butler(**WANTED)
    ais.answers[LOCAL] = [HOME, "0", "The dryer is off.", *judged]
    result = await say(home, QUESTION)
    assert spoken(result) == "The dryer is off."
    assert not result.continue_conversation


async def test_unasked(home, setup_butler, ais, plug, device):  # noqa: F811
    """A tip right after an answer, without being asked for one."""
    await setup_butler(**WANTED)
    ais.answers[LOCAL] = [HOME, "0", "The dryer is off.", FITS]
    await say(home, QUESTION, device)
    ais.answers[LOCAL] = ["0", "It needs 412 watts."]
    result = await say(home, "Look at the plug in the basement", device)
    assert spoken(result) == "It needs 412 watts. Is that right?"


async def test_switched_off(home, setup_butler, ais, plug):  # noqa: F811
    """Nobody has to be asked."""
    await setup_butler(**{**WANTED, "ask_advice": False})
    ais.answers[LOCAL] = [HOME, "0", "UNKNOWN"]
    ais.answers[AI] = [UNKNOWN]
    result = await say(home, QUESTION)
    assert spoken(result) == "I do not know that."
    assert not result.continue_conversation


def test_what_is_a_tip(hass):
    """It has to name something here, or be about time. Not only another day."""
    facts = [Fact("Steckdose Keller", "412 W")]
    for said, expected in (
        ("Schau auf die Steckdose im Keller", True),
        ("Nein, nimm die Steckdose", True),
        ("Vergleiche die Zeitstempel", True),
        ("Schau für gestern", False),
        ("Schau nach der Steckdose gestern", False),
        ("Nimm die Milch mit", False),
        ("Schaust du auf die Steckdose?", False),
        ("Die Steckdose ist kaputt", False),
    ):
        assert advice.is_tip(hass, said, facts, PACKS["de"]) is expected, said


def test_which_question(home):
    """The same thing in the same room, however it is asked."""
    tips = [
        ("Is the dryer running?", "plug"),
        ("Is the washer done in the kitchen?", "other plug"),
    ]
    for question, expected in (
        ("Is the dryer still running?", "plug"),
        ("Why is the dryer running?", ""),
        ("Is the dryer running in the kitchen?", ""),
        ("Is the washer done?", ""),
        ("Is the oven running?", ""),
        ("How is it?", ""),
    ):
        assert advice.recall(home, question, tips, PACKS["en"]) == expected, question


async def test_kept_and_forgotten(hass, hass_storage):
    """Over a restart, until somebody takes it off the list."""
    memory = Memory(hass)
    for number in range(120):
        memory.advise(f"Question {number}", "Tip", "en")
    await memory.async_save()
    again = Memory(hass)
    await again.async_load()
    assert len(again.advice) == 100
    assert again.tips("de") == []
    again.forget([item.key for item in again.advice])
    assert not again.advice


async def test_shown_in_the_settings(home, setup_butler, ais):  # noqa: F811
    """With what is learned, and there it can be taken off."""
    entry = await setup_butler(**WANTED)
    home.states.async_set(AI, "unknown")
    memory = entry.runtime_data.memory
    memory.advise(QUESTION, "The plug", "en")
    flow = await open_page(home, entry, "learned")
    options = flow["data_schema"].schema["sentences"].config["options"]
    assert options[0]["label"] == f"{QUESTION} → The plug"
    await home.config_entries.options.async_configure(
        flow["flow_id"], {"learn": True, "sentences": []}
    )
    assert not memory.advice


async def test_targets(hass, monkeypatch, freezer):
    """What a thermostat was set to, and when."""
    midnight = dt_util.start_of_local_day()
    freezer.move_to(midnight + timedelta(hours=20))

    def row(hours, value):
        return State(
            "climate.x",
            "heat",
            {"temperature": value},
            last_updated=midnight + timedelta(hours=hours),
        )

    class Recorder:
        async def async_add_executor_job(self, job):
            return {"climate.x": rows}

    monkeypatch.setattr(
        "homeassistant.components.recorder.get_instance", lambda hass: Recorder()
    )
    rows = [row(-30, 17), row(-10, 21), row(-9, 21), row(6, 20.5), row(7, None)]
    now, texts = dt_util.now(), PACKS["en"]["questions"]
    lines = await _async_targets(hass, rows[-1], now, texts, (0, 1))
    assert [tidy_numbers(line, texts) for line in lines] == [
        "today set to: from 00:00 21 °C, from 06:00 20.5 °C",
        "yesterday set to: from 00:00 17 °C, from 14:00 21 °C",
    ]
