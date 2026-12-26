"""Set up and options dialogs."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.conversation import HOME_ASSISTANT_AGENT
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
import probatio

from .assistants import list_assistants
from .const import (
    CONF_ASSISTANTS,
    CONF_EXTRA_FILLERS,
    CONF_FALLBACK_AGENT,
    CONF_FILTER,
    CONF_MAX_WORDS,
    CONF_RESPONSES,
    CONF_STYLE,
    CONF_UNRECOGNIZED,
    DEFAULT_MAX_WORDS,
    DEFAULT_STYLE,
    DOMAIN,
    FILTER_MODES,
    FILTER_NORMAL,
    OCCASIONS,
    STYLES,
    UNRECOGNIZED_MODES,
    UNRECOGNIZED_SILENT,
)
from .responses import ResponseError, clean_responses


def _choice(options: list[str], key: str) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            translation_key=key,
            mode=selector.SelectSelectorMode.LIST,
        )
    )


def _assistants(hass: HomeAssistant) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=pipeline_id, label=name)
                for pipeline_id, name in list_assistants(hass).items()
            ],
            multiple=True,
            mode=selector.SelectSelectorMode.LIST,
        )
    )


def _agents(hass: HomeAssistant) -> selector.EntitySelector:
    """Any agent except ourselves and Home Assistant, which is asked anyway."""
    own = [
        entity.entity_id
        for entity in er.async_get(hass).entities.values()
        if entity.platform == DOMAIN
    ]
    return selector.EntitySelector(
        selector.EntitySelectorConfig(
            domain="conversation",
            exclude_entities=[*own, HOME_ASSISTANT_AGENT],
        )
    )


_TEXTS = selector.TextSelector(selector.TextSelectorConfig(multiple=True))


class ButlerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Three questions, none of which needs an answer to get going."""

    VERSION = 1

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the style and the assistants."""
        if user_input is not None:
            return self.async_create_entry(
                title="Assist Butler", data={}, options=user_input
            )
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_STYLE, default=DEFAULT_STYLE): _choice(
                        STYLES, CONF_STYLE
                    ),
                    probatio.Optional(CONF_FALLBACK_AGENT): _agents(self.hass),
                    probatio.Optional(CONF_ASSISTANTS, default=[]): _assistants(
                        self.hass
                    ),
                }
            ),
        )

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> ButlerOptionsFlow:
        """Return the options flow."""
        return ButlerOptionsFlow()


class ButlerOptionsFlow(OptionsFlowWithReload):
    """Everything that can be changed later."""

    @override
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the menu."""
        return self.async_show_menu(
            step_id="init", menu_options=["general", "responses", "share"]
        )

    def _save(self, changes: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, **changes})

    async def async_step_general(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Style, silence and assistants."""
        if user_input is not None:
            user_input[CONF_MAX_WORDS] = int(user_input[CONF_MAX_WORDS])
            # A cleared field is missing from the input
            return self._save({CONF_FALLBACK_AGENT: None, **user_input})
        schema = probatio.Schema(
            {
                probatio.Required(CONF_STYLE, default=DEFAULT_STYLE): _choice(
                    STYLES, CONF_STYLE
                ),
                probatio.Optional(CONF_FALLBACK_AGENT): _agents(self.hass),
                probatio.Required(
                    CONF_UNRECOGNIZED, default=UNRECOGNIZED_SILENT
                ): _choice(UNRECOGNIZED_MODES, CONF_UNRECOGNIZED),
                probatio.Required(CONF_FILTER, default=FILTER_NORMAL): _choice(
                    FILTER_MODES, CONF_FILTER
                ),
                probatio.Optional(CONF_EXTRA_FILLERS, default=[]): _TEXTS,
                probatio.Required(
                    CONF_MAX_WORDS, default=DEFAULT_MAX_WORDS
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5, max=100, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                probatio.Optional(CONF_ASSISTANTS, default=[]): _assistants(self.hass),
            }
        )
        known = list_assistants(self.hass)
        current = dict(self.config_entry.options)
        # An assistant that was deleted would make the form impossible to submit
        current[CONF_ASSISTANTS] = [
            a for a in current.get(CONF_ASSISTANTS, []) if a in known
        ]
        return self.async_show_form(
            step_id="general",
            data_schema=self.add_suggested_values_to_schema(schema, current),
        )

    async def async_step_responses(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a group of occasions."""
        return self.async_show_menu(step_id="responses", menu_options=list(OCCASIONS))

    async def _async_step_group(
        self, group: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Edit the responses of one group."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        own = self.config_entry.options.get(CONF_RESPONSES, {})
        if user_input is not None:
            changed: dict[str, list[str]] = {}
            for occasion in OCCASIONS[group]:
                try:
                    changed |= clean_responses({occasion: user_input.get(occasion)})
                except ResponseError as err:
                    errors[occasion] = err.key
                    placeholders["text"] = err.text
            if not errors:
                others = {k: v for k, v in own.items() if k not in OCCASIONS[group]}
                return self._save({CONF_RESPONSES: {**others, **changed}})
        return self.async_show_form(
            step_id=group,
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {probatio.Optional(o): _TEXTS for o in OCCASIONS[group]}
                ),
                user_input if user_input is not None else own,
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_lights(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Responses about lights."""
        return await self._async_step_group("lights", user_input)

    async def async_step_covers(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Responses about covers."""
        return await self._async_step_group("covers", user_input)

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Responses about other devices."""
        return await self._async_step_group("devices", user_input)

    async def async_step_media(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Responses about media."""
        return await self._async_step_group("media", user_input)

    async def async_step_other(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Responses about timers, lists and problems."""
        return await self._async_step_group("other", user_input)

    async def async_step_share(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """All own responses as YAML, to copy out or paste in."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        current = self.config_entry.options.get(CONF_RESPONSES, {})
        if user_input is not None:
            current = user_input.get(CONF_RESPONSES) or {}
            try:
                return self._save({CONF_RESPONSES: clean_responses(current)})
            except ResponseError as err:
                errors["base"] = err.key
                placeholders["text"] = err.text
        return self.async_show_form(
            step_id="share",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {probatio.Optional(CONF_RESPONSES): selector.ObjectSelector()}
                ),
                {CONF_RESPONSES: current},
            ),
            errors=errors,
            description_placeholders=placeholders,
        )
