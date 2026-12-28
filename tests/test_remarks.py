"""What follows a confirmation, and that all texts get their turn."""

from collections import Counter

import pytest

from custom_components.assist_butler.responses import Responder, load_languages
from custom_components.assist_butler.used import Used, store

from .pages import open_page
from .test_fallback import spoken
from .test_learning import say

PACKS = load_languages()
TEXTS = {
    "light_on": ["On."],
    "remark_light_on": ["Shiny."],
    "ask_more": ["Else?"],
    "failed": ["Failed."],
    "volume_up": ["Louder."],
}
ALL = {"remarks_share": 100, "ask_more_share": 100}
REMARKS, QUESTIONS = (
    "number.assist_butler_remarks",
    "number.assist_butler_questions_afterwards",
)


def test_sources_are_not_mixed():
    """Own confirmations without own remarks go without."""
    options = {**ALL, "style": "butler", "responses": {"light_on": ["On."]}}
    responder = Responder(PACKS, options)
    more, asks = responder.follow("light_on", "en", "On.")
    assert more in PACKS["en"]["styles"]["butler"]["ask_more"]
    assert asks
    more, _ = responder.follow("light_off", "en", "Off.")
    butler = PACKS["en"]["styles"]["butler"]
    assert any(
        more.startswith(r) for r in butler["remark_light_off"] + butler["remark"]
    )


def test_when_not():
    """One remark is enough, and none if something went wrong."""
    responder = Responder(PACKS, {**ALL, "responses": TEXTS})
    assert responder.follow("light_on", "en", "On.") == ("Shiny. Else?", True)
    assert responder.follow("light_on", "en", "On. At last!") == ("Else?", True)
    assert responder.follow("failed", "en", "Failed.") == ("", False)
    assert responder.follow("light_already_on", "en", "It is.") == ("", False)
    assert not responder.follow("music_play", "en", "Song.")[1]
    responder.use({"remarks_share": 0, "responses": TEXTS})
    assert responder.follow("light_on", "en", "On.") == ("", False)


def test_share(monkeypatch):
    """Half of the time means half of the time."""
    responder = Responder(PACKS, {"remarks_share": 50, "responses": TEXTS})
    for value, said in ((0.49, "Shiny."), (0.5, "")):
        monkeypatch.setattr("random.random", lambda value=value: value)
        assert responder.follow("light_on", "en", "On.")[0] == said


def test_everybody_gets_a_turn():
    """No text comes again before the others were used. New ones join in."""
    used = Used()
    said = [used.pick("x", ["a", "b", "c", "d"]) for _ in range(40)]
    assert set(Counter(said).values()) == {10}
    said = [used.pick("x", ["a", "b", "c", "d", "new"]) for _ in range(10)]
    assert set(Counter(said).values()) == {2}
    assert used.pick("y", ["only"]) == "only"


async def test_survives_a_restart(hass):
    """Otherwise the first text would come first after every restart."""
    used = Used(hass)
    await used.async_load()
    first = used.pick("x", ["a", "b"])
    await used.async_save()
    again = Used(hass)
    await again.async_load()
    assert again.pick("x", ["a", "b"]) != first
    await store(hass).async_remove()


async def test_spoken(home, setup_butler, light_on):
    """Remark and question are said, and the answer is listened for."""
    await setup_butler(**ALL, responses=TEXTS)
    result = await say(home, "turn on Lamp")
    assert spoken(result) == "On. Shiny. Else?"
    assert result.continue_conversation
    result = await say(home, "no", conversation_id=result.conversation_id)
    assert not spoken(result)
    assert not result.continue_conversation


async def test_sliders(home, setup_butler, light_on):
    """They work at once, and are on the page, too."""
    entry = await setup_butler(responses=TEXTS)
    assert spoken(await say(home, "turn on Lamp")) == "On."
    assert float(home.states.get(QUESTIONS).state) == 0
    for number in (REMARKS, QUESTIONS):
        await home.services.async_call(
            "number", "set_value", {"entity_id": number, "value": 100}, blocking=True
        )
    assert spoken(await say(home, "turn on Lamp")) == "On. Shiny. Else?"
    step = await open_page(home, entry, "general")
    shown = {
        str(k): (k.description or {}).get("suggested_value")
        for k in step["data_schema"].schema
    }
    assert (shown["remarks_share"], shown["ask_more_share"]) == (100, 100)


@pytest.mark.parametrize("language", sorted(PACKS))
def test_questions_are_questions(language):
    """Without a question mark nobody would listen."""
    for style in PACKS[language]["styles"].values():
        assert all(text.endswith("?") for text in style["ask_more"] + style["ask_room"])
