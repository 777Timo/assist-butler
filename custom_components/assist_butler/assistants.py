"""Put the butler into voice assistants, and take it out again."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components import assist_pipeline
from homeassistant.core import HomeAssistant, callback

_LOGGER = logging.getLogger(__name__)


@callback
def list_assistants(hass: HomeAssistant) -> dict[str, str]:
    """Return the voice assistants as id -> name."""
    return {p.id: p.name for p in assist_pipeline.async_get_pipelines(hass)}


async def async_reconcile(
    hass: HomeAssistant,
    entity_id: str | None,
    wanted: list[str],
    originals: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Make the wanted assistants use us and give back the others.

    Returns the new originals. An assistant we already took over is left alone,
    even if the user has since picked another agent for it.
    """
    pipelines = {p.id: p for p in assist_pipeline.async_get_pipelines(hass)}
    result = dict(originals)

    for pipeline_id, original in originals.items():
        if pipeline_id in wanted:
            continue
        pipeline = pipelines.get(pipeline_id)
        if pipeline and pipeline.conversation_engine == original["taken_by"]:
            await assist_pipeline.async_update_pipeline(
                hass,
                pipeline,
                conversation_engine=original["conversation_engine"],
                prefer_local_intents=original["prefer_local_intents"],
            )
            _LOGGER.debug("Gave back assistant %s", pipeline.name)
        result.pop(pipeline_id)

    for pipeline_id in wanted:
        pipeline = pipelines.get(pipeline_id)
        if entity_id is None or pipeline is None or pipeline_id in result:
            continue
        if pipeline.conversation_engine == entity_id:
            continue
        result[pipeline_id] = {
            "conversation_engine": pipeline.conversation_engine,
            "prefer_local_intents": pipeline.prefer_local_intents,
            "taken_by": entity_id,
        }
        # With local intents preferred, Home Assistant would answer before us
        await assist_pipeline.async_update_pipeline(
            hass, pipeline, conversation_engine=entity_id, prefer_local_intents=False
        )
        _LOGGER.debug("Took over assistant %s", pipeline.name)
    return result
