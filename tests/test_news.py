"""What was unusual today."""

from datetime import timedelta
from types import SimpleNamespace

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_butler import local, news
from custom_components.assist_butler.responses import load_languages

from .test_fallback import spoken
from .test_learning import handled_by, say
from .test_local import AI, LOCAL, OPTIONS, ais  # noqa: F401

PACK = load_languages()["en"]


@pytest.fixture
def rows(monkeypatch):
    """What the recorder knows: entity -> [(hours ago, state)]."""
    known = {}

    async def found(hass, state, start):
        now = dt_util.utcnow()
        return [
            State(state.entity_id, value, last_changed=now - timedelta(hours=ago))
            for ago, value in known.get(state.entity_id, [])
        ]

    monkeypatch.setattr(news, "async_rows", found)
    return known


@pytest.fixture(autouse=True)
def noon(freezer):
    """Late enough for something to have happened today."""
    freezer.move_to(dt_util.start_of_local_day() + timedelta(hours=20))


def add(home, entity_id, state, exposed=True, **attributes):
    """Something in the home."""
    name = entity_id.partition(".")[2].replace("_", " ").capitalize()
    home.states.async_set(entity_id, state, {"friendly_name": name, **attributes})
    async_expose_entity(home, "conversation", entity_id, exposed)


async def told(home, **options):
    """What the butler would say."""
    return await news.async_news(
        home, [], [], PACK["news"], PACK["questions"], **options
    )


async def test_nothing(home, rows):
    """That is an answer, too."""
    add(home, "binary_sensor.leak", "off", device_class="moisture")
    assert await told(home) == PACK["news"]["nothing"]
    assert await told(home, yesterday=True) == PACK["news"]["nothing_yesterday"]


async def test_alarms(home, rows):
    """Still on, over again, and yesterday."""
    add(home, "binary_sensor.leak", "on", device_class="moisture")
    rows["binary_sensor.leak"] = [(30, "off"), (2, "on")]
    assert await told(home) == "Leak: water detected, since today 18:00."
    add(home, "binary_sensor.leak", "off", device_class="moisture")
    rows["binary_sensor.leak"] = [(30, "off"), (5, "on"), (4, "off")]
    assert await told(home) == "Leak: water detected, today 15:00."
    assert await told(home, yesterday=True) == PACK["news"]["nothing_yesterday"]
    rows["binary_sensor.leak"] = [(40, "off"), (30, "on"), (29, "off")]
    assert await told(home) == PACK["news"]["nothing"]
    assert "yesterday 14:00" in await told(home, yesterday=True)


async def test_open_for_hours(home, rows):
    """A restart in between does not make it new, and airing is not worth it."""
    add(home, "binary_sensor.window", "on", device_class="window")
    rows["binary_sensor.window"] = [(9, "on"), (1, "unavailable"), (0.9, "on")]
    assert await told(home) == "Window has been open since today 11:00."
    rows["binary_sensor.window"] = [(9, "off"), (1, "on")]
    assert await told(home) == PACK["news"]["nothing"]


async def test_inner_doors(home, rows):
    """Open all day yesterday, too: that is how it always is."""
    add(home, "binary_sensor.door", "on", device_class="door")
    rows["binary_sensor.door"] = [(40, "on")]
    assert await told(home) == PACK["news"]["nothing"]
    rows["binary_sensor.door"] = [(40, "off"), (30, "on"), (29, "off"), (5, "on")]
    assert await told(home) == "Door has been open since today 15:00."


async def test_several_are_one_thing(home, rows):
    """Nobody wants to hear the time for each window."""
    for name in ("attic", "bath"):
        add(home, f"binary_sensor.{name}", "on", device_class="window")
        rows[f"binary_sensor.{name}"] = [(9, "on")]
    assert await told(home) == "Open for hours: Attic, Bath."


async def test_group(home, rows):
    """Not once more for the group it is in."""
    for name in ("window", "floor"):
        add(home, f"binary_sensor.{name}", "on", device_class="window")
        rows[f"binary_sensor.{name}"] = [(9, "on")]
    home.states.async_set(
        "binary_sensor.floor",
        "on",
        {"device_class": "window", "entity_id": ["binary_sensor.window"]},
    )
    assert await told(home) == "Window has been open since today 11:00."


async def test_gone(home, rows):
    """Only what was there yesterday."""
    add(home, "light.lamp", "unavailable")
    rows["light.lamp"] = [(40, "unavailable"), (1, "unavailable")]
    assert await told(home) == PACK["news"]["nothing"]
    rows["light.lamp"] = [(40, "on"), (5, "unavailable"), (1, "unavailable")]
    assert await told(home) == "Lamp has not been available since today 15:00."


async def test_not_exposed(home, rows):
    """Nothing about what may not be read."""
    add(home, "binary_sensor.leak", "on", exposed=False, device_class="moisture")
    rows["binary_sensor.leak"] = [(2, "on")]
    assert await told(home) == PACK["news"]["nothing"]


async def test_too_much(home, rows):
    """The three that matter most, and how many there are."""
    for number in range(5):
        add(home, f"binary_sensor.b{number}", "on", device_class="battery")
    add(home, "binary_sensor.leak", "on", device_class="moisture")
    rows["binary_sensor.leak"] = [(2, "on")]
    text = await told(home)
    assert text.startswith("Leak: water")
    assert text.endswith("And 3 more things.")


@pytest.mark.parametrize(
    ("today", "expected"),
    [(24.0, "24 degrees, warmer"), (21.5, "nothing"), (15.0, "15 degrees, colder")],
)
async def test_rooms(home, rows, monkeypatch, today, expected):
    """Compared with the whole week."""
    add(
        home,
        "sensor.office",
        str(today),
        device_class="temperature",
        state_class="measurement",
    )
    monkeypatch.setattr(news, "area_of", lambda *_: "office")
    home.config.components.add("recorder")
    midnight = dt_util.start_of_local_day()
    found = [
        {"start": (midnight - timedelta(hours=h)).timestamp(), "mean": 20 + h % 2}
        for h in range(1, 169)
    ] + [{"start": (midnight + timedelta(hours=9)).timestamp(), "mean": today}]

    async def job(function, *args):
        return function(*args)

    monkeypatch.setattr(
        "homeassistant.components.recorder.get_instance",
        lambda hass: SimpleNamespace(async_add_executor_job=job),
    )
    monkeypatch.setattr(
        "homeassistant.components.recorder.statistics.statistics_during_period",
        lambda *_: {"sensor.office": found},
    )
    text = await told(home)
    assert expected in text.replace("anything unusual", "nothing")


async def test_asked(home, setup_butler, ais, rows):  # noqa: F811
    """Sorted in the home, and no AI writes the answer."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [{"kind": "home", "when": "past"}, {"about": "news"}]
    result = await say(home, "Did anything special happen?")
    assert spoken(result) == PACK["news"]["nothing"]
    assert handled_by(result) == "news"
    assert not ais.asked[AI]


@pytest.mark.parametrize(
    "sentence", ["Back.", "Yes.", "Go on.", "Back to the channel."]
)
async def test_not_asked(home, setup_butler, ais, rows, sentence):  # noqa: F811
    """A small model has to choose something, and takes this for news."""
    await setup_butler(**OPTIONS)
    ais.answers[LOCAL] = [{"kind": "chatter", "when": "now"}, {"about": "news"}]
    ais.answers[AI] = [{"kind": "unclear"}]
    assert handled_by(await say(home, sentence)) != "news"


@pytest.mark.parametrize(
    ("language", "sentence", "expected"),
    [
        ("de", "Zurück.", False),
        ("de", "Ja.", False),
        ("de", "Zurück zum Sender.", False),
        ("de", "Alles klar.", False),
        ("de", "Neuigkeiten.", True),
        ("de", "Was ist los", True),
        ("de", "Gab es etwas Besonderes?", True),
        ("de", "Ist bei uns alles gut?", True),
        ("en", "Anything new", True),
        ("en", "Genuine.", False),
    ],
)
def test_asks_for_news(language, sentence, expected):
    words = load_languages()[language]["talk"]["news_words"]
    assert local._asks_for_news(sentence, words) is expected


async def test_reported(home, rows):
    """Not exposed, but picked with the label."""
    add(home, "binary_sensor.smoke", "on", exposed=False, device_class="smoke")
    add(home, "binary_sensor.helper", "on", exposed=False)
    add(home, "binary_sensor.motion", "on", exposed=False, device_class="motion")
    for name in ("smoke", "helper", "motion"):
        rows[f"binary_sensor.{name}"] = [(2, "on")]
    assert await told(home) == PACK["news"]["nothing"]
    said = await told(
        home,
        reported={
            "binary_sensor.smoke",
            "binary_sensor.helper",
            "binary_sensor.motion",
        },
    )
    assert "Smoke:" in said
    assert "Helper: alarm triggered" in said
    assert "Motion" not in said


async def test_missing_detector(home, rows):
    """Lights for Christmas may be missing, a smoke detector may not."""
    add(home, "binary_sensor.smoke", "unavailable", device_class="smoke")
    rows["binary_sensor.smoke"] = [(40, "unavailable")]
    assert await told(home) == PACK["news"]["nothing"]
    said = await told(home, reported={"binary_sensor.smoke"})
    assert said == "Smoke has not been available for a long time."


async def test_device_gone(home, rows):
    """One sentence, however many values it has."""
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(home)
    device = dr.async_get(home).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "nas")}, name="Storage"
    )
    ids = set()
    for name in ("drive_1", "drive_2"):
        entity_id = f"binary_sensor.{name}"
        er.async_get(home).async_get_or_create(
            "binary_sensor",
            "test",
            name,
            suggested_object_id=name,
            device_id=device.id,
        )
        add(home, entity_id, "unavailable", exposed=False, device_class="problem")
        rows[entity_id] = [(30, "off"), (2, "unavailable")]
        ids.add(entity_id)
    said = await told(home, reported=ids)
    assert said == "Storage has not been available since today 18:00."


async def test_label_all_the_way(home, setup_butler, ais, rows):  # noqa: F811
    """From the label in Home Assistant to what is said."""
    er.async_get(home).async_get_or_create(
        "binary_sensor", "test", "smoke", suggested_object_id="smoke"
    )
    add(home, "binary_sensor.smoke", "on", exposed=False, device_class="smoke")
    rows["binary_sensor.smoke"] = [(2, "on")]
    entry = await setup_butler(**OPTIONS)
    for labels, heard in ((set(), False), ({entry.data["report_label"]}, True)):
        er.async_get(home).async_update_entity("binary_sensor.smoke", labels=labels)
        ais.answers[LOCAL] = [{"kind": "home", "when": "past"}, {"about": "news"}]
        result = await say(home, "Did anything special happen?")
        assert handled_by(result) == "news"
        assert ("Smoke:" in spoken(result)) is heard
