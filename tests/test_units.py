"""Language packs, responses and the chatter filter."""

import itertools

import pytest

from custom_components.assist_butler.chatter import is_chatter, without_wake_word
from custom_components.assist_butler.const import DEFAULT_STYLE, PLACEHOLDERS, STYLES
from custom_components.assist_butler.responses import (
    Responder,
    ResponseError,
    clean_responses,
    load_languages,
    pick_language,
)

PACKS = load_languages()


@pytest.mark.parametrize("language", sorted(PACKS))
def test_language_pack_is_complete(language):
    """Every style has valid texts for every occasion."""
    assert set(PACKS[language]["styles"]) == set(STYLES)
    assert set(PACKS[language]["styles"][DEFAULT_STYLE]) == set(PLACEHOLDERS)
    for style in PACKS[language]["styles"].values():
        missing = set(PLACEHOLDERS) - set(style)
        # Matter-of-fact means without remarks
        assert all(occasion.startswith("remark") for occasion in missing)
        assert clean_responses(style) == style


def test_pick_language():
    """Regional variants work, unknown languages fall back to English."""
    assert pick_language(PACKS, "de-CH") == "de"
    assert pick_language(PACKS, "xx") == "en"
    assert pick_language(PACKS, None) == "en"


def test_no_direct_repeat():
    """The same text never comes twice in a row."""
    responder = Responder(PACKS, {"responses": {"light_on": ["a", "b", "c"]}})
    texts = [responder.choose("light_on", "en") for _ in range(50)]
    assert all(a != b for a, b in itertools.pairwise(texts))


def test_silent_missing_and_unfillable():
    """A minus is silence; texts with unknown values are not used."""
    responder = Responder(
        PACKS, {"responses": {"light_on": ["-"], "cover_open": ["{area} opens"]}}
    )
    assert responder.choose("light_on", "en") == ""
    assert responder.choose("cover_open", "en") is None
    assert responder.choose("cover_open", "en", {"area": "Attic"}) == "Attic opens"


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ({"light_on": ["{area.__class__}"]}, "invalid_braces"),
        ({"light_on": ["{"]}, "invalid_braces"),
        ({"light_on": ["{0}"]}, "invalid_braces"),
        ({"light_on": ["{temperature}"]}, "unknown_placeholder"),
        ({"nope": ["x"]}, "unknown_occasion"),
        ({"light_on": [1]}, "invalid_format"),
        (["x"], "invalid_format"),
    ],
)
def test_bad_responses(raw, key):
    """Broken responses are refused when saving, not when speaking."""
    with pytest.raises(ResponseError) as err:
        clean_responses(raw)
    assert err.value.key == key


@pytest.mark.parametrize(
    ("language", "text", "mode", "expected"),
    [
        ("de", "Ja, genau.", "normal", True),
        ("de", "Oh. Ach so.", "normal", True),
        ("de", "", "normal", True),
        ("de", "Das ist gut so. Das ist gut so. Das ist gut so.", "normal", True),
        ("de", "Wer war Mozart?", "normal", False),
        ("de", "Rollladen", "normal", False),
        ("de", "Mach die Funzel aus", "strict", False),
        ("de", "Ja genau das ist doch Quatsch", "normal", False),
        ("de", "Ja genau das ist doch Quatsch", "strict", True),
        ("de", "Ja genau", "off", False),
        ("en", "Yeah, right.", "normal", True),
        ("en", "Who was Mozart?", "normal", False),
        ("en", "word " * 31, "normal", True),
    ],
)
def test_chatter(language, text, mode, expected):
    """Scraps are recognized, questions and commands are not."""
    fillers = PACKS[language]["fillers"]
    assert is_chatter(text, mode=mode, fillers=fillers, max_words=30) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Alexa, stopp.", "stopp."),
        (" Alexa stoppt den Rollladen.", "stoppt den Rollladen."),
        ("Okay Nabu, Licht an", "Licht an"),
        ("Alexa", "Alexa"),
        ("Alexas Lampe an", "Alexas Lampe an"),
        ("Sprich wie Jarvis", "Sprich wie Jarvis"),
    ],
)
def test_wake_word(text, expected):
    """Said again in the middle of a conversation."""
    pack = load_languages()["de"]
    assert without_wake_word(text, pack) == expected
