"""Export, import, and having responses written."""

from contextlib import contextmanager
from unittest.mock import patch

from homeassistant.core import SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.assist_butler.const import PLACEHOLDERS
from custom_components.assist_butler.exchange import (
    from_text,
    merge,
    request_for_any_ai,
    to_text,
    usable,
)
from custom_components.assist_butler.responses import ResponseError, load_languages

PACKS = load_languages()


@pytest.mark.parametrize("language", sorted(PACKS))
def test_round_trip(language):
    """What is exported can be imported, and so can the template."""
    for style in PACKS[language]["styles"].values():
        assert from_text(to_text(style)) == style
    assert set(from_text(request_for_any_ai(PACKS, language))) == set(PLACEHOLDERS)
    assert set(PACKS[language]["occasions"]) == set(PLACEHOLDERS)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("light_on:\n- {name} is on\n- Done: light", ["{name} is on", "Done: light"]),
        ('light_on:\n  - "Aye, \\"captain\\""\n', ['Aye, "captain"']),
        ("light_on: Arr!", ["Arr!"]),
        ('light_on: ["Arr!", "Aye"]', ["Arr!", "Aye"]),
        ("Sure:\n```yaml\n# x\nlight_on:\n  - Arr!\n```\nHave fun!", ["Arr!"]),
        ("light_on:\r\n  - Arr!\r\n", ["Arr!"]),
        ('light_on:\n  - "-"', ["-"]),
        ("light_on:\n  - -", ["-"]),
        ("light_on:\n  - No\n  - 'On'", ["No", "On"]),
    ],
)
def test_tolerant_import(text, expected):
    """People and AIs do not write perfect YAML."""
    assert from_text(text) == {"light_on": expected}


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("", "nothing_found"),
        ("Here you go!", "invalid_format"),
        ("light_on:\n  - fine\nand more", "invalid_format"),
        ('light_on:\n  - "open', "invalid_format"),
        ("light_on:\n  - [[1]]", "invalid_format"),
        ("other_thing:\n  - x", "unknown_occasion"),
        ("light_on:\n  - '{oops}'", "unknown_placeholder"),
        ("x" * 100_001, "too_long"),
    ],
)
def test_bad_import(text, key):
    """Nothing is lost silently."""
    with pytest.raises(ResponseError) as err:
        from_text(text)
    assert err.value.key == key


def test_merge_and_usable():
    """Texts are added once; unusable ones are counted."""
    assert merge({"volume": ["a"]}, {"volume": ["b", "a"], "light_on": ["c"]}) == {
        "light_on": ["c"],
        "volume": ["a", "b"],
    }
    raw = {
        "light_on": ["ok", "{oops}", 5, "x" * 201],
        "light_off": "one",
        "foo": ["x"],
    }
    assert usable(raw) == ({"light_on": ["ok"], "light_off": ["one"]}, 3)
    assert usable("nonsense") == ({}, 0)


async def step(hass, entry, name):
    """Open a page of the options."""
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    return await hass.config_entries.options.async_configure(
        flow["flow_id"], {"next_step_id": name}
    )


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("add", {"light_on": ["Old", "New"], "volume": ["Loud"]}),
        ("replace", {"light_on": ["New"]}),
    ],
)
async def test_import_text(home, setup_butler, mode, expected):
    """A mistake can be corrected; other options stay."""
    entry = await setup_butler(
        style="butler", responses={"light_on": ["Old"], "volume": ["Loud"]}
    )
    configure = home.config_entries.options.async_configure
    flow = await step(home, entry, "import")
    flow = await configure(flow["flow_id"], {"content": "nope", "mode": mode})
    assert flow["errors"] == {"base": "invalid_format"}
    flow = await configure(
        flow["flow_id"], {"content": "light_on:\n- New", "mode": mode}
    )
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"style": "butler", "responses": expected}


@pytest.mark.parametrize(
    ("content", "error"),
    [(b"\xef\xbb\xbflight_on:\n- New", None), (b"\xff\xfe\x00", "invalid_format")],
)
async def test_import_file(home, setup_butler, tmp_path, content, error):
    """Files work too, with or without a byte order mark."""
    path = tmp_path / "responses.yaml"
    path.write_bytes(content)

    @contextmanager
    def uploaded(hass, file_id):
        yield path

    entry = await setup_butler()
    flow = await step(home, entry, "import")
    with patch(
        "custom_components.assist_butler.config_flow.process_uploaded_file", uploaded
    ):
        flow = await home.config_entries.options.async_configure(
            flow["flow_id"],
            {"file": "7f1c7e0a-6a0e-4a37-9d6b-0a4c1f4a2b11", "mode": "add"},
        )
    if error:
        assert flow["errors"] == {"base": error}
    else:
        assert entry.options["responses"] == {"light_on": ["New"]}


async def test_export_saves_nothing(home, setup_butler):
    """The export page leads back to the menu."""
    entry = await setup_butler(responses={"light_on": ["Hi"]})
    flow = await step(home, entry, "export")
    shown = {
        str(key): key.description["suggested_value"]
        for key in flow["data_schema"].schema
    }
    assert shown["own"] == 'light_on:\n  - "Hi"'
    flow = await home.config_entries.options.async_configure(
        flow["flow_id"], {"own": "changed"}
    )
    assert flow["type"] is FlowResultType.MENU
    assert entry.options == {"responses": {"light_on": ["Hi"]}}


async def test_write(home, setup_butler):
    """The draft is reviewed first, and the AI learns nothing about the home."""
    calls = []
    answers = [HomeAssistantError("down"), {"data": "nonsense"}]
    answers.append({"data": {"light_on": ["Arr!", "{oops}"], "volume": ["Aye"]}})

    async def generate(call):
        calls.append(call.data)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    entry = await setup_butler(responses={"light_off": ["Old"]})
    menu = await home.config_entries.options.async_init(entry.entry_id)
    assert "write" not in menu["menu_options"]

    home.states.async_set("ai_task.test", "unknown")
    home.services.async_register(
        "ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY
    )
    configure = home.config_entries.options.async_configure
    flow = await step(home, entry, "write")
    wish = {"wish": "like a pirate", "ai_task": "ai_task.test"}
    for _ in range(2):
        flow = await configure(flow["flow_id"], wish)
        assert flow["errors"] == {"base": "ai_failed"}
    flow = await configure(flow["flow_id"], wish)
    assert flow["step_id"] == "review"
    assert flow["description_placeholders"]["dropped"] == "1"
    assert entry.options["responses"] == {"light_off": ["Old"]}

    sent = str(calls[-1])
    assert "like a pirate" in sent
    for private in ("Kitchen", "Lamp", "Blind", "light.lamp"):
        assert private not in sent

    flow = await configure(
        flow["flow_id"], {"light_on": ["Arr!"], "volume": [], "mode": "replace"}
    )
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["responses"] == {"light_on": ["Arr!"]}
