"""Asking a yes or no question."""

from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import pytest

from custom_components.assist_butler.asking import judge
from custom_components.assist_butler.const import DOMAIN
from custom_components.assist_butler.responses import load_languages

SATELLITE = "assist_satellite.living_room"
PACKS = load_languages()
FILM = "Da läuft Indiana Jones. Soll ich den Filmmodus starten?"


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Jup.", "yes"),
        ("Jupp!", "yes"),
        ("Elan? Jo!", "yes"),
        ("Ja, bitte.", "yes"),
        ("Bitte.", "yes"),
        ("Mach das mal.", "yes"),
        ("Starte den Filmmodus.", "yes"),
        ("Nein, danke.", "no"),
        ("Nee.", "no"),
        ("Heute nicht.", "no"),
        ("Bitte nicht.", "no"),
        ("Mach das nicht.", "no"),
        ("Lass mal.", "no"),
        ("Ja, nein.", "unclear"),
        ("Januar.", "unclear"),
        ("Mach die Tür zu.", "unclear"),
        ("Ja, der Hut gehört ins Museum.", "unclear"),
        ("Ja aber wir müssen doch erst noch den ganzen Weg zurück", "unclear"),
        ("", "none"),
        ("...", "none"),
    ],
)
def test_german_answers(text, answer):
    """What people say, and what the television says."""
    assert judge(text, FILM, PACKS["de"]) == answer


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Yup.", "yes"),
        ("Go ahead.", "unclear"),
        ("Please do.", "yes"),
        ("Please don't.", "no"),
        ("Nah.", "no"),
        ("The hat belongs in a museum.", "unclear"),
    ],
)
def test_english_answers(text, answer):
    """The same in English."""
    assert judge(text, "Shall I start movie mode?", PACKS["en"]) == answer


@pytest.fixture
def satellite(home):
    """Return a satellite that hears given sentences, one for each question."""
    home.asked = []

    def _hears(*sentences):
        left = list(sentences)

        async def _ask(call):
            home.asked.append(dict(call.data))
            heard = left.pop(0)
            if isinstance(heard, Exception):
                raise heard
            return {"id": None, "sentence": heard, "slots": {}}

        home.services.async_register(
            "assist_satellite",
            "ask_question",
            _ask,
            supports_response=SupportsResponse.OPTIONAL,
        )

    return _hears


def nobody():
    """Return the error raised when nobody answers."""
    return HomeAssistantError(
        translation_domain="assist_satellite", translation_key="no_answer"
    )


async def ask(hass, **data):
    """Call the action."""
    return await hass.services.async_call(
        DOMAIN,
        "ask_yes_no",
        {"entity_id": SATELLITE, "question": "Shall I start movie mode?", **data},
        blocking=True,
        return_response=True,
    )


async def test_clear_answer(home, setup_butler, satellite):
    """A clear answer needs one question."""
    await setup_butler()
    satellite("Yup!")
    assert await ask(home) == {"answer": "yes", "sentence": "Yup!"}
    assert home.asked == [
        {
            "entity_id": SATELLITE,
            "question": "Shall I start movie mode?",
            "preannounce": True,
        }
    ]


async def test_asks_once_more(home, setup_butler, satellite):
    """An unclear answer leads to one more question, not to two."""
    await setup_butler(style="neutral")
    satellite("The hat belongs in a museum", "no")
    assert (await ask(home))["answer"] == "no"
    assert home.asked[1]["question"] == "I did not understand that. Yes or no?"
    assert home.asked[1]["preannounce"] is False

    satellite("Museum", "Museum again")
    assert await ask(home) == {"answer": "unclear", "sentence": "Museum again"}


async def test_nobody_answers(home, setup_butler, satellite):
    """Silence is not asked about again."""
    await setup_butler()
    satellite(nobody())
    assert await ask(home) == {"answer": "none", "sentence": ""}
    satellite("Museum", nobody())
    assert await ask(home) == {"answer": "unclear", "sentence": "Museum"}


async def test_no_second_question(home, setup_butler, satellite):
    """A minus as the text turns the second question off."""
    await setup_butler(responses={"ask_again": ["-"]})
    satellite("Museum")
    assert (await ask(home))["answer"] == "unclear"
    assert len(home.asked) == 1


async def test_errors(home, setup_butler, satellite):
    """Other errors are not hidden, and an unloaded butler says so."""
    entry = await setup_butler()
    satellite(HomeAssistantError("busy"))
    with pytest.raises(HomeAssistantError, match="busy"):
        await ask(home)
    await home.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await ask(home)
