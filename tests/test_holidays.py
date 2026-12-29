"""What day New Year's Eve is."""

from datetime import date, datetime

import pytest

from custom_components.assist_butler.questions import _wrong_day, holidays
from custom_components.assist_butler.responses import load_languages

TEXTS = {key: pack["questions"] for key, pack in load_languages().items()}
NOW = datetime(2026, 12, 29, 16, 33)


@pytest.mark.parametrize(
    ("language", "question", "past", "expected"),
    [
        ("de", "Wie wird das Wetter an Silvester?", False, [date(2026, 12, 31)]),
        ("de", "Wie warm wird es an Neujahr?", False, [date(2027, 1, 1)]),
        ("de", "Wie kalt war es an Heiligabend?", True, [date(2026, 12, 24)]),
        ("de", "Wie kalt war es an Silvester?", True, [date(2025, 12, 31)]),
        ("de", "Ist die Weihnachtsbeleuchtung an?", False, []),
        ("en", "How cold was it on Christmas Eve?", True, [date(2026, 12, 24)]),
        ("en", "Weather on New Year’s Eve?", False, [date(2026, 12, 31)]),
    ],
)
def test_when(language, question, past, expected):
    """The next one, or the last one."""
    found = holidays(question, NOW, TEXTS[language], past=past)
    assert [*found.values()] == expected


@pytest.mark.parametrize(
    ("answer", "meant", "wrong"),
    [
        ("Am Silvester (Sonntag, 30.12.2026) wird es nass.", [date(2026, 12, 31)], 1),
        ("Am Sonntag, 30.12.2026 wird es nass.", [], 1),
        ("Am Donnerstag, dem 31.12.2026 wird es nass.", [date(2026, 12, 31)], 0),
        ("Am 31.12. wird es nass.", [date(2026, 12, 31)], 0),
        ("Es wird nass, bis 7,7 Grad.", [date(2026, 12, 31)], 0),
        ("Am 45.13.2026.", [], 1),
    ],
)
def test_wrong_day(answer, meant, wrong):
    """An answer about another day is no answer."""
    assert _wrong_day(answer, meant, TEXTS["de"]) == bool(wrong)
