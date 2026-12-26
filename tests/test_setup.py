"""Dialogs, taking over assistants and giving them back."""

from homeassistant.components import assist_pipeline
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
import pytest

from custom_components.assist_butler.const import DOMAIN
from custom_components.assist_butler.diagnostics import (
    async_get_config_entry_diagnostics,
)

AGENT = "conversation.assist_butler"


@pytest.fixture
async def pipeline(home):
    """Return a voice assistant that prefers local intents."""
    assert await async_setup_component(home, "assist_pipeline", {})
    await home.async_block_till_done()
    item = assist_pipeline.async_get_pipeline(home)
    await assist_pipeline.async_update_pipeline(home, item, prefer_local_intents=True)
    return item.id


def settings(hass, pipeline_id):
    """Return what we change in an assistant."""
    item = assist_pipeline.async_get_pipeline(hass, pipeline_id)
    return item.conversation_engine, item.prefer_local_intents


async def test_take_over_and_give_back(home, pipeline):
    """Set up through the dialog, then remove the integration."""
    before = settings(home, pipeline)
    result = await home.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await home.config_entries.flow.async_configure(
        result["flow_id"], {"style": "butler", "assistants": [pipeline]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await home.async_block_till_done()
    assert settings(home, pipeline) == (AGENT, False)

    entry = result["result"]
    # A reload must not mistake our own settings for the original ones
    await home.config_entries.async_reload(entry.entry_id)
    await home.config_entries.async_remove(entry.entry_id)
    await home.async_block_till_done()
    assert settings(home, pipeline) == before


async def test_deselect_gives_back(home, pipeline, setup_butler):
    """Clearing the checkbox restores the assistant."""
    before = settings(home, pipeline)
    entry = await setup_butler(assistants=[pipeline])
    assert settings(home, pipeline) == (AGENT, False)
    flow = await home.config_entries.options.async_init(entry.entry_id)
    flow = await home.config_entries.options.async_configure(
        flow["flow_id"], {"next_step_id": "general"}
    )
    flow = await home.config_entries.options.async_configure(
        flow["flow_id"],
        {
            "style": "casual",
            "unrecognized": "silent",
            "filter": "normal",
            "extra_fillers": [],
            "max_words": 30,
            "assistants": [],
        },
    )
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await home.async_block_till_done()
    assert settings(home, pipeline) == before


async def test_users_later_choice_wins(home, pipeline, setup_butler):
    """If the user picked another agent since, leave it alone."""
    entry = await setup_butler(assistants=[pipeline])
    await assist_pipeline.async_update_pipeline(
        home,
        assist_pipeline.async_get_pipeline(home, pipeline),
        conversation_engine="conversation.other",
    )
    await home.config_entries.async_reload(entry.entry_id)
    assert settings(home, pipeline)[0] == "conversation.other"
    await home.config_entries.async_remove(entry.entry_id)
    assert settings(home, pipeline)[0] == "conversation.other"


async def test_edit_and_share_responses(home, setup_butler):
    """Edit one group, refuse mistakes, import YAML, keep other options."""
    entry = await setup_butler(style="butler", responses={"volume": ["Louder"]})
    options = home.config_entries.options

    flow = await options.async_init(entry.entry_id)
    for step in ("responses", "lights"):
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": step})
    flow = await options.async_configure(flow["flow_id"], {"light_on": ["{oops}"]})
    assert flow["errors"] == {"light_on": "unknown_placeholder"}
    flow = await options.async_configure(flow["flow_id"], {"light_on": ["Hi", " "]})
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        "style": "butler",
        "responses": {"volume": ["Louder"], "light_on": ["Hi"]},
    }

    flow = await options.async_init(entry.entry_id)
    flow = await options.async_configure(flow["flow_id"], {"next_step_id": "share"})
    flow = await options.async_configure(flow["flow_id"], {"responses": {"x": ["y"]}})
    assert flow["errors"] == {"base": "unknown_occasion"}
    flow = await options.async_configure(
        flow["flow_id"], {"responses": {"light_off": "Bye"}}
    )
    assert entry.options["responses"] == {"light_off": ["Bye"]}


async def test_diagnostics_are_private(home, setup_butler):
    """No own texts in diagnostics."""
    entry = await setup_butler(
        responses={"light_on": ["secret"]}, extra_fillers=["secret"]
    )
    result = await async_get_config_entry_diagnostics(home, entry)
    assert "secret" not in str(result)
    assert result["own_responses"] == {"light_on": 1}
