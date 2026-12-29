"""Setting up with as few questions as possible, and finding every page."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from homeassistant.components import assist_pipeline
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_butler import starting
from custom_components.assist_butler.const import DOMAIN
from custom_components.assist_butler.starting import MIXED, NO_AI, available, current

from .test_switching import add

ROOT = Path(__file__).parent.parent
TEXTS = json.loads(
    (ROOT / "custom_components/assist_butler/strings.json").read_text(encoding="utf-8")
)


@pytest.fixture
def ais(home, monkeypatch):
    """One AI on the internet and one at home, each with an agent and for tasks."""
    kinds = {"cloudy": False, "homely": True}
    monkeypatch.setattr(starting, "_is_local", lambda _hass, name: kinds.get(name))
    keys = {}
    for name in kinds:
        owner = MockConfigEntry(domain=name, title=name.title())
        owner.add_to_hass(home)
        keys[name] = owner.entry_id
        for domain in ("conversation", "ai_task"):
            entity = er.async_get(home).async_get_or_create(
                domain, name, name, suggested_object_id=name, config_entry=owner
            )
            home.states.async_set(entity.entity_id, "unknown")
    return keys


@pytest.fixture
async def assistant(home, ais):
    """The default assistant already uses the AI on the internet."""
    assert await async_setup_component(home, "assist_pipeline", {})
    await home.async_block_till_done()
    item = assist_pipeline.async_get_pipeline(home)
    await assist_pipeline.async_update_pipeline(
        home, item, conversation_engine="conversation.cloudy"
    )
    return item.id


async def start(home):
    """Open the setup."""
    return await home.config_entries.flow.async_init(DOMAIN, context={"source": "user"})


async def test_only_confirm(home, ais, assistant):
    """What is there already is kept, and the examples are about real devices."""
    step = await start(home)
    answers = step["data_schema"]({})
    assert answers == {
        "assistants": [assistant],
        "style": "casual",
        "ai": ais["cloudy"],
    }
    done = await home.config_entries.flow.async_configure(step["flow_id"], answers)
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["description"] == "default"
    assert "- Turn on Lamp" in done["description_placeholders"]["examples"]
    # Values of the home do not go to the internet unasked
    assert done["result"].options == {
        "assistants": [assistant],
        "style": "casual",
        "fallback_agent": "conversation.cloudy",
        "interpreter": "ai_task.cloudy",
    }


@pytest.mark.parametrize(
    ("picked", "expected"),
    [
        (
            "homely",
            {
                "fallback_agent": "conversation.homely",
                "interpreter": "ai_task.homely",
                "home_ai": "ai_task.homely",
            },
        ),
        (NO_AI, {}),
    ],
)
async def test_other_choice(home, ais, picked, expected):
    """One answer stands for everything the AI can do."""
    step = await start(home)
    # Nobody uses an AI yet, so none is suggested
    assert step["data_schema"]({})["ai"] == NO_AI
    done = await home.config_entries.flow.async_configure(
        step["flow_id"], {"style": "butler", "ai": ais.get(picked, picked)}
    )
    options = dict(done["result"].options)
    options.pop("assistants")
    assert options == {"style": "butler", **expected}


async def test_without_ai(home):
    """No question about something that is not there."""
    step = await start(home)
    assert "ai" not in step["data_schema"]({})


async def test_which_ai(home, ais):
    """The settings are recognized, also those made one by one."""
    found = available(home)
    assert set(found) == set(ais.values())
    cloud, task = "conversation.cloudy", "ai_task.cloudy"
    assert current(found, cloud, task) == ais["cloudy"]
    assert current(found, None, None) == NO_AI
    assert current(found, cloud, None) == MIXED
    assert current(found, cloud, "ai_task.homely") == MIXED
    assert current(found, "conversation.gone", None) == MIXED


async def test_no_address_as_name(home, ais, monkeypatch):
    """An address only shows up if there are two of the same kind."""
    monkeypatch.setattr(
        starting,
        "async_get_loaded_integration",
        lambda _hass, _name: SimpleNamespace(name="Llama"),
    )

    def server(number):
        owner = MockConfigEntry(domain="llama", title=f"http://server{number}:11434")
        owner.add_to_hass(home)
        entity = er.async_get(home).async_get_or_create(
            "ai_task", "llama", str(number), config_entry=owner
        )
        home.states.async_set(entity.entity_id, "unknown")

    server(1)
    assert {ai.name for ai in available(home).values()} == {"Cloudy", "Homely", "Llama"}
    server(2)
    assert {ai.name for ai in available(home).values()} == {
        "Cloudy",
        "Homely",
        "Llama, http://server1:11434",
        "Llama, http://server2:11434",
    }


async def test_ai_page(home, ais, setup_butler):
    """Saving changes nothing by itself; another choice replaces both."""
    mixed = {"fallback_agent": "conversation.cloudy", "interpreter": "ai_task.homely"}
    entry = await setup_butler(**mixed, home_ai="ai_task.homely", hints="Upstairs")
    flows = home.config_entries.options

    async def save(ai=None):
        step = await flows.async_init(entry.entry_id)
        for page in ("manner", "interpreter"):
            step = await flows.async_configure(step["flow_id"], {"next_step_id": page})
        shown = {"advanced": {}}
        for key, field in step["data_schema"].schema.items():
            if key == "advanced":
                shown[key] = {
                    inner.schema: inner.description["suggested_value"]
                    for inner in field.schema.schema
                    if (inner.description or {}).get("suggested_value")
                }
            elif (key.description or {}).get("suggested_value") is not None:
                shown[key.schema] = key.description["suggested_value"]
        shown.setdefault("think_aloud", False)
        if ai:
            shown["ai"] = ai
        await flows.async_configure(step["flow_id"], shown)
        await home.async_block_till_done()
        return entry.options

    options = await save()
    assert {key: options[key] for key in mixed} == mixed
    options = await save(ais["cloudy"])
    assert options["fallback_agent"] == "conversation.cloudy"
    assert options["interpreter"] == "ai_task.cloudy"
    assert (options["home_ai"], options["hints"]) == ("ai_task.homely", "Upstairs")
    options = await save(NO_AI)
    assert options["fallback_agent"] is options["interpreter"] is None


async def test_every_page_is_in_a_menu(home, ais, setup_butler):
    """Follow all menus. Whatever has a text can be reached, and has one."""
    home.states.async_set("person.tom", "home", {"user_id": "tom1"})
    entry = await setup_butler()
    flows = home.config_entries.options
    steps, seen, todo = TEXTS["options"]["step"], set(), [()]
    while todo:
        path = todo.pop()
        step = await flows.async_init(entry.entry_id)
        for page in path:
            assert page in step["menu_options"]
            step = await flows.async_configure(step["flow_id"], {"next_step_id": page})
        flows.async_abort(step["flow_id"])
        if step["type"] is not FlowResultType.MENU:
            seen.add(step["step_id"])
            continue
        assert set(step["menu_options"]) <= set(steps[step["step_id"]]["menu_options"])
        if step["step_id"] in seen:
            continue
        seen.add(step["step_id"])
        todo += [(*path, page) for page in step["menu_options"] if page != "back"]
    # The rest only shows up while something is being edited
    rest = set(steps) - seen
    assert {
        name
        for name in rest
        if not name.startswith(("phrase", "block_", "announcement", "sequence"))
    } == {
        "review",
        "meant",
        "voice",
        "own_style",
        "import_style",
        "export_style",
        "style_text",
    }


async def test_nothing_exposed(hass):
    """Say so instead of giving examples that cannot work."""
    assert await starting.async_examples(hass, {"light": "Turn on {name}"}) == []


async def test_harmless_examples(home):
    """An example is something people try at once."""
    templates = {"cover": "Open {name}"}
    for name in ("gate", "window", "door"):
        add(home, f"cover.my_{name}", f"My {name}", exposed=True, device_class=name)
    found = await starting.async_examples(home, templates)
    assert not any("My" in text for text in found)
    add(home, "cover.a", "Bay shutter", exposed=True, device_class="shutter")
    assert "Open Bay shutter" in await starting.async_examples(home, templates)


async def test_reload_while_starting(home, setup_butler, monkeypatch):
    """Saved twice in a row: what is still starting must not be in the way."""
    from custom_components.assist_butler.speakers import Speakers

    tasks = []

    def slow(self):
        tasks.append(home.async_create_background_task(asyncio.sleep(60), "slow"))
        return tasks[-1]

    monkeypatch.setattr(Speakers, "async_start", slow)
    entry = await setup_butler()
    for _ in range(3):
        assert await home.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    await asyncio.sleep(0)
    assert all(task.cancelled() for task in tasks[:-1])
    assert await home.config_entries.async_unload(entry.entry_id)
