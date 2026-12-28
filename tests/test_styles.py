"""Own styles, and changing the style with a select or by voice."""

from contextlib import contextmanager

import pytest

from custom_components.assist_butler.const import PLACEHOLDERS
from custom_components.assist_butler.examine import async_examine
from custom_components.assist_butler.exchange import style_from_text, style_to_text
from custom_components.assist_butler.responses import (
    CHARACTER_DIR,
    Responder,
    ResponseError,
    load_languages,
)
from custom_components.assist_butler.styles import (
    Change,
    address,
    all_styles,
    labels,
    understand,
    usable_name,
)

from .pages import open_page
from .test_fallback import spoken
from .test_interpreter import AI, command
from .test_learning import device, say  # noqa: F401

PACKS = load_languages()
UNCLEAR = {"kind": "unclear"}
SELECT = "select.assist_butler_style"
PIRATE = {
    "base": "butler",
    "sound": "like a pirate",
    "responses": {
        "light_on": ["Arr, light."],
        "style_changed": ["Arr, {name}!"],
        "music_stop": ["Arr, silence."],
    },
}
OPTIONS = {"own_styles": {"Pirat": PIRATE, "Oma Erna": {"base": "casual"}}}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sprich wie ein Pirat", Change("Pirat")),
        ("Rede ab jetzt bitte wie ein Pirat!", Change("Pirat")),
        ("Sei ein Pirat.", Change("Pirat")),
        # Misheard
        ("Sprich hier ein Pirat.", Change("Pirat")),
        ("Spricht wieder ein Pirat", Change("Pirat")),
        ("Sprich hier lauter", None),
        ("Sprich wie Hall.", Change("HAL")),
        ("Sprich wie hell.", Change("HAL")),
        ("Sprich. Sprich wie Hall.", Change("HAL")),
        ("Stil Hall", Change("HAL")),
        ("Sprich wie Ohma Ärna", Change("Oma Erna")),
        ("Partymodus", None),
        ("Sei bitte hell", None),
        ("Wie hell ist es", None),
        ("Kannst du mal wie ein Pirat reden", Change("Pirat")),
        ("Piratenmodus", Change("Pirat")),
        ("Schalte den Piratenmodus ein", Change("Pirat")),
        ("Wechsle zum Stil Pirat", Change("Pirat")),
        ("Ändere deinen Stil auf Oma Erna", Change("Oma Erna")),
        ("Sprich wie Oma Erna", Change("Oma Erna")),
        ("Sprich wie eine Oma Erna", Change("Oma Erna")),
        ("Sprich wie einer Pirat", Change("Pirat")),
        ("Rede wieder normal", Change("neutral")),
        ("Sprich wie ein Butler", Change("butler")),
        ("Sei locker", Change("casual")),
        ("Stil Cowboy", Change(None, "Cowboy")),
        ("Welche Stile gibt es?", Change(None)),
        ("Sprich wie ein Cowboy", None),
        ("Sei leise", None),
        ("Filmmodus an", None),
        ("Rede mit mir", None),
        ("Spiel Pirat", None),
        ("Mach das Licht an", None),
    ],
)
def test_german(text, expected):
    """The usual ways to say it, and what is about something else."""
    own = {**OPTIONS["own_styles"], "HAL": {"base": "neutral"}}
    options = {"own_styles": own, "style": "Pirat", "usual_style": "neutral"}
    assert understand(text, options, PACKS["de"]) == expected


@pytest.mark.parametrize(
    ("name", "fine"),
    [
        ("Cowboy", True),
        ("Käpt-n 2", True),
        ("pirat", False),
        ("Butler", False),
        ("locker", False),
        ("normal", False),
        ("new", False),
        ("import", False),
        ("a|b", False),
        ("{text}", False),
        ("", False),
        ("x" * 50, False),
    ],
)
def test_names(name, fine):
    """A name has to be unique and must not break a command."""
    assert usable_name(name, OPTIONS, PACKS, None) is fine
    assert usable_name("Pirat", OPTIONS, PACKS, "Pirat")


def test_sources():
    """First the own style, then own responses, then the style it builds on."""
    general = {"light_on": ["General."], "light_off": ["General."]}
    options = {**OPTIONS, "style": "Pirat", "responses": general}
    responder = Responder(PACKS, options)
    assert responder.choose("light_on", "en") == "Arr, light."
    assert responder.choose("light_off", "en") == "General."
    texts = PACKS["en"]["styles"]["butler"]["volume_max"]
    assert responder.choose("volume_max", "en") in texts
    responder.use({**options, "style": "casual"})
    assert responder.choose("light_on", "en") == "General."
    # A style that is gone
    responder.use({"style": "Cowboy"})
    texts = PACKS["en"]["styles"]["casual"]["volume_max"]
    assert responder.choose("volume_max", "en") in texts


def test_address():
    """The AI is asked to play along, and still says "Sie"."""
    rule = address({**OPTIONS, "style": "Pirat"}, PACKS["de"], PACKS.values())
    assert rule.startswith(PACKS["de"]["address"]["butler"])
    assert "like a pirate" in rule
    assert (
        address({"style": "casual"}, PACKS["de"], PACKS.values())
        == PACKS["de"]["address"]["casual"]
    )


async def test_by_voice_and_select(home, setup_butler, light_on):
    """Both change it at once, and the select always shows it."""
    entry = await setup_butler(**OPTIONS, style="neutral")
    assert home.states.get(SELECT).state == "neutral"
    assert home.states.get(SELECT).attributes["options"][-2:] == ["Pirat", "Oma Erna"]
    assert spoken(await say(home, "talk like a pirat")) == "Arr, Pirat!"
    await home.async_block_till_done()
    assert home.states.get(SELECT).state == "Pirat"
    assert spoken(await say(home, "turn on Lamp")) == "Arr, light."
    assert spoken(await say(home, "talk normally again")) == "Style neutral."
    await home.async_block_till_done()
    assert home.states.get(SELECT).state == "neutral"
    await home.services.async_call(
        "select",
        "select_option",
        {"entity_id": SELECT, "option": "Pirat"},
        blocking=True,
    )
    assert entry.options["usual_style"] == "neutral"
    assert spoken(await say(home, "turn on Lamp")) == "Arr, light."
    said = spoken(await say(home, "style cowboy"))
    assert "cowboy" in said and "Oma Erna" in said
    found = await async_examine(home, entry, "talk like a pirat")
    assert (found.key, found.values) == ("style", {"name": "Pirat"})


async def test_ai_may_change_it(home, setup_butler, ai):
    """A loose sentence becomes the command with the names."""
    await setup_butler(**OPTIONS, interpreter=AI)
    ai.answers = [command("Switch to style Pirat")]
    assert spoken(await say(home, "I want you to be a buccaneer")) == "Arr, Pirat!"
    assert "Switch to style (Pirat|Oma Erna)" in ai.asked[0]


async def test_said_again(home, setup_butler, ai):
    """After a question the command works without the AI."""
    await setup_butler(**OPTIONS, interpreter=AI)
    ai.answers = [{"kind": "question", "question": "Who?"}]
    first = await say(home, "talk like someone nice please")
    assert first.continue_conversation
    second = await say(
        home, "talk like a pirate", conversation_id=first.conversation_id
    )
    assert spoken(second) == "Arr, Pirat!"
    assert len(ai.asked) == 1


async def test_no_question_without_listening(home, setup_butler, ai):
    """Whoever is asked can answer, but it ends at some point."""
    await setup_butler(
        interpreter=AI,
        unrecognized="reply",
        responses={"not_understood": ["Pardon?"], "failed": ["That failed."]},
    )
    ai.answers = [{"kind": "question", "question": "Which one?"}, UNCLEAR, UNCLEAR]
    result = await say(home, "do the thing over there")
    for text, listens in (
        ("Pardon? Which one?", True),
        ("That failed.", False),
    ):
        result = await say(
            home, "the big blue thing", conversation_id=result.conversation_id
        )
        assert (spoken(result), result.continue_conversation) == (text, listens)


async def test_settings(home, setup_butler, ai):
    """Create one, have it written, rename it and delete it."""
    home.states.async_set(AI, "unknown")
    entry = await setup_butler(style="butler")
    flows = home.config_entries.options

    async def page(picked=None):
        step = await open_page(home, entry, "styles")
        if step["step_id"] == "styles":
            step = await flows.async_configure(
                step["flow_id"], {"own_style": picked or "new"}
            )
        assert step["step_id"] == "own_style"
        return step["flow_id"]

    def shown(step):
        return {
            str(key): (key.description or {}).get("suggested_value")
            for key in step["data_schema"].schema
        }

    form = {"name": "Pirate", "sound": "like a pirate", "base": "casual", "use": True}
    flow = await page()
    step = await flows.async_configure(flow, {**form, "name": "Butler"})
    assert step["errors"] == {"name": "invalid_name"}
    step = await flows.async_configure(flow, {**form, "texts": "nope: [x]"})
    assert step["errors"] == {"texts": "unknown_occasion"}
    # The texts can be checked before they are saved
    ai.answers = [{"light_on": ["Arr."], "light_off": ["{nope}"]}]
    step = await flows.async_configure(flow, {**form, "ai_task": AI})
    assert step["errors"] == {}
    assert "like a pirate" in ai.asked[0]
    texts = shown(step)["texts"]
    assert "Arr." in texts
    assert step["description_placeholders"]["written"]
    assert "own_styles" not in entry.options
    await flows.async_configure(flow, {**form, "texts": texts})
    await home.async_block_till_done()
    assert entry.options["style"] == "Pirate"
    assert entry.options["usual_style"] == "butler"
    assert entry.options["own_styles"]["Pirate"]["responses"] == {"light_on": ["Arr."]}
    assert home.states.get(SELECT).state == "Pirate"

    # An answer without anything useful
    flow = await page("Pirate")
    ai.answers = [{}]
    step = await flows.async_configure(flow, {**form, "ai_task": AI, "remove": False})
    assert step["errors"] == {"base": "ai_failed"}
    await flows.async_configure(flow, {**form, "name": "Corsair", "remove": False})
    await home.async_block_till_done()
    assert list(entry.options["own_styles"]) == ["Corsair"]
    assert entry.options["style"] == "Corsair"

    # The page for the style shows own ones, too
    step = await open_page(home, entry, "general")
    assert shown(step)["style"] == "Corsair"

    flow = await page("Corsair")
    await flows.async_configure(flow, {**form, "remove": True})
    await home.async_block_till_done()
    assert entry.options["own_styles"] == {}
    assert entry.options["style"] == "casual"


def test_style_as_text():
    """Everything comes back, and responses alone are fine."""
    sound = 'like "Oma", kind:\nand slow'
    about = {"name": "Oma", "base": "butler", "sound": sound}
    texts = {"light_on": ["- {name}: on", "-"]}
    text = style_to_text(**about, texts=texts)
    assert style_from_text(text) == (about, texts)
    assert style_from_text(f"Here it is:\n```yaml\n{text}\n```") == (about, texts)
    assert style_from_text("light_on: [Hi]") == ({}, {"light_on": ["Hi"]})
    assert style_from_text("# x\nname: Oma") == ({"name": "Oma"}, {})
    for wrong in ("base: cowboy", "", "nope: [x]", "x" * 200_000):
        with pytest.raises(ResponseError):
            style_from_text(wrong)


async def test_import_and_export(home, setup_butler, tmp_path, monkeypatch):
    """A file fills in the page, and an exported style can be imported again."""
    entry = await setup_butler(**OPTIONS)
    flows = home.config_entries.options

    async def begin(what):
        step = await open_page(home, entry, "styles")
        return await flows.async_configure(step["flow_id"], {"own_style": what})

    def shown(step):
        return {
            str(key): (key.description or {}).get("suggested_value")
            for key in step["data_schema"].schema
        }

    async def exported(style):
        flow = (await begin("export"))["flow_id"]
        step = await flows.async_configure(flow, {"style": style})
        assert step["step_id"] == "style_text"
        text = shown(step)["content"]
        step = await flows.async_configure(flow, {"content": "changed"})
        assert step["step_id"] == "init"
        return text

    path = tmp_path / "style.yaml"

    @contextmanager
    def uploaded(hass, file_id):
        yield path

    monkeypatch.setattr(
        "custom_components.assist_butler.config_flow.process_uploaded_file", uploaded
    )
    file = {"file": "7f1c7e0a-6a0e-4a37-9d6b-0a4c1f4a2b11"}
    path.write_text(await exported("butler"), encoding="utf-8")
    flow = (await begin("import"))["flow_id"]
    step = await flows.async_configure(flow, {"content": "base: cowboy"})
    assert step["errors"] == {"base": "invalid_format"}
    step = await flows.async_configure(flow, file)
    assert step["step_id"] == "own_style"
    values = {k: v for k, v in shown(step).items() if v}
    assert (values["name"], values["base"]) == ("Butler 2", "butler")
    await flows.async_configure(flow, values)
    await home.async_block_till_done()
    assert entry.options["style"] == "Butler 2"
    texts = entry.options["own_styles"]["Butler 2"]["responses"]
    assert texts == PACKS["en"]["styles"]["butler"]

    # One that is there already is replaced, not added
    text = (await exported("Pirat")).replace("Arr, light.", "Aye, light.")
    assert 'sound: "like a pirate"' in text
    flow = (await begin("import"))["flow_id"]
    step = await flows.async_configure(flow, {"content": text})
    values = {k: v for k, v in shown(step).items() if v}
    await flows.async_configure(flow, {**values, "remove": False})
    await home.async_block_till_done()
    assert set(entry.options["own_styles"]) == {"Pirat", "Oma Erna", "Butler 2"}
    assert entry.options["own_styles"]["Pirat"]["responses"]["light_on"] == [
        "Aye, light."
    ]


SHIPPED = sorted(CHARACTER_DIR.glob("*/*.yaml"))


@pytest.mark.parametrize("path", SHIPPED, ids=lambda path: path.stem)
def test_shipped_styles(path):
    """Those that come with the butler are complete and can be exported."""
    about, texts = style_from_text(path.read_text(encoding="utf-8"))
    assert usable_name(about["name"], {}, PACKS, None)
    assert about["sound"]
    assert set(texts) == set(PLACEHOLDERS)
    assert all(t.endswith("?") for t in texts["ask_more"] + texts["ask_room"])
    # Without values something has to be left to say
    for occasion in ("light_on", "device_on", "failed", "volume_up"):
        assert Responder(PACKS, {"responses": texts}).choose(occasion, "de")


NAMES = ["Eddi", "Harald", "Henry", "Mutti", "Robo", "Sam", "Theo", "Trixi"]


def test_characters():
    """They speak their own language, and an own version comes first."""
    assert list(PACKS["de"]["characters"]) == NAMES
    assert not PACKS["en"]["characters"]
    harald = PACKS["de"]["characters"]["Harald"]
    responder = Responder(PACKS, {"style": "Harald"})
    said = {responder.choose("light_off", "de") for _ in range(9)}
    assert said == set(harald["responses"]["light_off"])
    assert (
        responder.choose("light_off", "en")
        in (PACKS["en"]["styles"]["casual"]["light_off"])
    )
    assert "HAL 9000" in address({"style": "Harald"}, PACKS["de"], PACKS.values())
    own = {"Harald": {"base": "butler", "responses": {"light_off": ["Mine."]}}}
    responder.use({"style": "Harald", "own_styles": own})
    assert responder.choose("light_off", "de") == "Mine."
    assert all_styles({"own_styles": own}, PACKS["de"]).count("Harald") == 1


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("text", ["Sprich wie {}", "Stil {}", "Sprich wie {}."])
def test_characters_by_voice(name, text):
    """Nobody has to add them first."""
    assert understand(text.format(name), {}, PACKS["de"]) == Change(name)


async def test_character_in_german(home, setup_butler):
    """It is in the select and on the pages, and talks at once."""
    home.config.language = "de"
    entry = await setup_butler(style="neutral")
    select = "select.assist_butler_stil"
    assert home.states.get(select).attributes["options"][3:] == NAMES
    await home.services.async_call(
        "select",
        "select_option",
        {"entity_id": select, "option": "Theo"},
        blocking=True,
    )
    assert home.states.get(select).state == "Theo"
    assert (entry.options["style"], entry.options["usual_style"]) == ("Theo", "neutral")
    step = await open_page(home, entry, "general")
    chosen = next(k for k in step["data_schema"].schema if k == "style")
    assert chosen.description["suggested_value"] == "Theo"
    step = await open_page(home, entry, "styles")
    flows = home.config_entries.options
    step = await flows.async_configure(step["flow_id"], {"own_style": "export"})
    step = await flows.async_configure(step["flow_id"], {"style": "Theo"})
    shown = next(iter(step["data_schema"].schema)).description["suggested_value"]
    texts = PACKS["de"]["characters"]["Theo"]["responses"]
    assert style_from_text(shown)[1] == texts


def test_labels():
    """Who is Theo? The list says so."""
    own = {
        "Pirate": {"base": "casual", "about": "rough but friendly"},
        "Old": {"base": "casual"},
    }
    found = labels({"own_styles": own}, PACKS["de"])
    assert found["Harald"] == "Harald: höflich und unheimlich ruhig"
    assert all(found[name].startswith(f"{name}: ") for name in NAMES)
    assert (found["Pirate"], found["Old"]) == ("Pirate: rough but friendly", "Old")
    text = style_to_text("Pirate", "casual", "", {}, "rough but friendly")
    assert style_from_text(text)[0]["about"] == "rough but friendly"
    assert "about" not in style_to_text("Old", "casual", "", {})
