"""Set up and options dialogs."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
import logging
from typing import Any, override

from homeassistant.components.conversation import HOME_ASSISTANT_AGENT
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
import probatio

from .assistants import list_assistants
from .const import (
    CONF_AGENT_NAMES,
    CONF_ASSISTANTS,
    CONF_DECLINED,
    CONF_EXTRA_COMMANDS,
    CONF_EXTRA_FILLERS,
    CONF_FALLBACK_AGENT,
    CONF_FILTER,
    CONF_HINTS,
    CONF_HOME_AI,
    CONF_HOME_ENTITIES,
    CONF_INTERPRETER,
    CONF_LEARN,
    CONF_MAX_WORDS,
    CONF_PHRASES,
    CONF_QUIET_LEVELS,
    CONF_QUIET_PLAYERS,
    CONF_QUIETER,
    CONF_RESPONSES,
    CONF_STYLE,
    CONF_SUGGEST,
    CONF_THINK_ALOUD,
    CONF_UNRECOGNIZED,
    DEFAULT_MAX_WORDS,
    DEFAULT_STYLE,
    DOMAIN,
    FILTER_MODES,
    FILTER_NORMAL,
    OCCASIONS,
    PLACEHOLDERS,
    STYLES,
    SUGGEST_MODES,
    SUGGEST_READING,
    UNRECOGNIZED_MODES,
    UNRECOGNIZED_SILENT,
)
from .exchange import (
    MAX_SIZE,
    ai_task_data,
    from_text,
    merge,
    request_for_any_ai,
    to_text,
    usable,
)
from .interpreter import CommandError, clean_commands
from .learning import Learned
from .phrases import (
    ACTIONS,
    COMMANDS,
    REPLIES,
    SENTENCES,
    ActionsError,
    async_check_actions,
    compile_sentence,
)
from .readable import readable, split, suggest_mode
from .responses import ResponseError, clean_responses, pick_language

_LOGGER = logging.getLogger(__name__)
# Local models may have to be loaded first
AI_TIMEOUT = 120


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


def _read_fields(
    occasions: Iterable[str], user_input: dict[str, Any]
) -> tuple[dict[str, list[str]], dict[str, str], str]:
    """Return the valid texts, the errors by field, and the last wrong text."""
    texts: dict[str, list[str]] = {}
    errors: dict[str, str] = {}
    wrong = ""
    for occasion in occasions:
        try:
            texts |= clean_responses({occasion: user_input.get(occasion)})
        except ResponseError as err:
            errors[occasion] = err.key
            wrong = err.text
    return texts, errors, wrong


def _read_upload(hass: HomeAssistant, file_id: str) -> str:
    """Read an uploaded file (blocking)."""
    with process_uploaded_file(hass, file_id) as path:
        if path.stat().st_size > MAX_SIZE:
            raise ResponseError("too_long", path.name)
        try:
            return path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as err:
            raise ResponseError("invalid_format", path.name) from err


_TEXTS = selector.TextSelector(selector.TextSelectorConfig(multiple=True))
_MODE = _choice(["add", "replace"], "mode")
_NEW = "new"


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

    _draft: dict[str, list[str]]
    _shown: dict[str, Learned]
    _dropped = 0
    # Which of the own sentences is being edited, None for a new one
    _phrase: int | None = None

    @override
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the menu."""
        options = ["general", "phrases", "quieter", "responses", "import", "export"]
        if self.hass.states.async_entity_ids("ai_task"):
            options[1:1] = ["interpreter", "learned", "readable"]
            options.insert(7, "write")
        return self.async_show_menu(step_id="init", menu_options=options)

    @property
    def _own(self) -> dict[str, list[str]]:
        return self.config_entry.options.get(CONF_RESPONSES, {})

    @property
    def _packs(self) -> dict[str, dict[str, Any]]:
        return self.config_entry.runtime_data.packs

    @property
    def _language(self) -> str:
        return self.hass.config.language

    def _save(self, changes: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, **changes})

    def _save_responses(self, new: dict[str, list[str]], mode: str) -> ConfigFlowResult:
        return self._save(
            {CONF_RESPONSES: merge(self._own, new) if mode == "add" else new}
        )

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
                probatio.Optional(CONF_AGENT_NAMES, default=[]): _TEXTS,
                probatio.Required(
                    CONF_UNRECOGNIZED, default=UNRECOGNIZED_SILENT
                ): _choice(UNRECOGNIZED_MODES, CONF_UNRECOGNIZED),
                probatio.Required(
                    CONF_THINK_ALOUD, default=False
                ): selector.BooleanSelector(),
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

    async def async_step_interpreter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick an AI that rewrites loosely worded sentences."""
        errors: dict[str, str] = {}
        pack_language = pick_language(self._packs, self._language)
        placeholders = {
            "text": "",
            "commands": "\n".join(
                self._packs[pack_language]["interpreter"]["commands"]
                if self._language.lower().startswith(pack_language)
                else ["-"]
            ),
        }
        if user_input is not None:
            try:
                commands = clean_commands(user_input.get(CONF_EXTRA_COMMANDS, []))
                return self._save(
                    {
                        CONF_INTERPRETER: user_input.get(CONF_INTERPRETER),
                        CONF_EXTRA_COMMANDS: commands,
                        CONF_HINTS: user_input.get(CONF_HINTS, "").strip(),
                        CONF_HOME_AI: user_input.get(CONF_HOME_AI),
                    }
                )
            except CommandError as err:
                errors[CONF_EXTRA_COMMANDS] = "invalid_command"
                placeholders["text"] = str(err)
        return self.async_show_form(
            step_id="interpreter",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional(CONF_INTERPRETER): selector.EntitySelector(
                            selector.EntitySelectorConfig(domain="ai_task")
                        ),
                        probatio.Optional(CONF_EXTRA_COMMANDS): _TEXTS,
                        probatio.Optional(CONF_HINTS): selector.TextSelector(
                            selector.TextSelectorConfig(multiline=True)
                        ),
                        probatio.Optional(CONF_HOME_AI): selector.EntitySelector(
                            selector.EntitySelectorConfig(domain="ai_task")
                        ),
                    }
                ),
                user_input if user_input is not None else self.config_entry.options,
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_learned(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what was learned, and forget what is taken off the list."""
        memory = self.config_entry.runtime_data.memory
        known = {str(index): item for index, item in enumerate(memory.known)}
        if user_input is not None:
            kept = user_input.get("sentences", [])
            memory.forget(self._shown[i].key for i in self._shown if i not in kept)
            return self._save({CONF_LEARN: user_input[CONF_LEARN]})
        # Something may be learned while the form is open
        self._shown = known
        schema: dict[Any, Any] = {
            probatio.Required(
                CONF_LEARN, default=self.config_entry.options.get(CONF_LEARN, False)
            ): selector.BooleanSelector()
        }
        if known:
            schema[probatio.Optional("sentences")] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(value=index, label=item.label)
                        for index, item in known.items()
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            )
        return self.async_show_form(
            step_id="learned",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(schema), {"sentences": list(known)}
            ),
        )

    async def async_step_quieter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick what is turned down while somebody talks to a satellite."""
        if user_input is not None:
            players = user_input.get(CONF_QUIET_PLAYERS, [])
            levels = self.config_entry.options.get(CONF_QUIET_LEVELS, {})
            return self._save(
                {
                    CONF_QUIETER: user_input[CONF_QUIETER],
                    CONF_QUIET_PLAYERS: players,
                    CONF_QUIET_LEVELS: {
                        p: v for p, v in levels.items() if p in players
                    },
                }
            )
        return self.async_show_form(
            step_id="quieter",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Required(
                            CONF_QUIETER, default=True
                        ): selector.BooleanSelector(),
                        probatio.Optional(CONF_QUIET_PLAYERS): selector.EntitySelector(
                            selector.EntitySelectorConfig(
                                domain="media_player", multiple=True
                            )
                        ),
                    }
                ),
                self.config_entry.options,
            ),
        )

    @property
    def _phrases(self) -> list[dict[str, Any]]:
        return self.config_entry.options.get(CONF_PHRASES, [])

    async def async_step_phrases(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick one of the own sentences, or a new one."""
        if user_input is not None:
            picked = user_input["phrase"]
            self._phrase = None if picked == _NEW else int(picked)
            return await self.async_step_phrase()
        if not self._phrases:
            return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrases",
            data_schema=probatio.Schema(
                {
                    probatio.Required("phrase", default=_NEW): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(
                                    value=_NEW, label="New sentence"
                                ),
                                *(
                                    selector.SelectOptionDict(
                                        value=str(index), label=phrase[SENTENCES][0]
                                    )
                                    for index, phrase in enumerate(self._phrases)
                                ),
                            ],
                            translation_key="phrase",
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            last_step=False,
        )

    async def async_step_phrase(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit what can be said, and what happens then."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        phrases = [*self._phrases]
        if user_input is not None:
            if user_input.pop("delete", False) and self._phrase is not None:
                del phrases[self._phrase]
                return self._save({CONF_PHRASES: phrases})
            new = {
                key: [text.strip() for text in user_input.get(key, []) if text.strip()]
                for key in (SENTENCES, COMMANDS, REPLIES)
            }
            new[ACTIONS] = user_input.get(ACTIONS) or []
            try:
                for sentence in new[SENTENCES]:
                    compile_sentence(sentence)
                await async_check_actions(self.hass, new[ACTIONS])
            except CommandError as err:
                errors[SENTENCES] = "invalid_command"
                placeholders["text"] = str(err)
            except ActionsError as err:
                errors[ACTIONS] = "invalid_actions"
                placeholders["text"] = str(err)
            if not errors and not new[SENTENCES]:
                errors[SENTENCES] = "no_sentence"
            if not errors and not (new[COMMANDS] or new[ACTIONS] or new[REPLIES]):
                errors["base"] = "does_nothing"
            if not errors:
                if self._phrase is None:
                    phrases.append(new)
                else:
                    phrases[self._phrase] = new
                return self._save({CONF_PHRASES: phrases})
        schema: dict[Any, Any] = {
            probatio.Required(SENTENCES): _TEXTS,
            probatio.Optional(COMMANDS): _TEXTS,
            probatio.Optional(ACTIONS): selector.ActionSelector(),
            probatio.Optional(REPLIES): _TEXTS,
        }
        if self._phrase is not None:
            schema[probatio.Optional("delete", default=False)] = (
                selector.BooleanSelector()
            )
        current = {} if self._phrase is None else phrases[self._phrase]
        return self.async_show_form(
            step_id="phrase",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(schema),
                user_input if user_input is not None else current,
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_readable(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit what may be read, however it got onto the list."""
        entry = self.config_entry
        if user_input is not None:
            selected = user_input.get(CONF_HOME_ENTITIES, [])
            return self._save(
                {
                    CONF_HOME_ENTITIES: split(self.hass, entry, selected),
                    # Whoever adds a value by hand has changed their mind
                    CONF_DECLINED: [
                        entity_id
                        for entity_id in user_input.get(CONF_DECLINED, [])
                        if entity_id not in selected
                    ],
                    CONF_SUGGEST: user_input[CONF_SUGGEST],
                }
            )
        entities = selector.EntitySelector(selector.EntitySelectorConfig(multiple=True))
        return self.async_show_form(
            step_id="readable",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional(CONF_HOME_ENTITIES): entities,
                        probatio.Required(
                            CONF_SUGGEST, default=SUGGEST_READING
                        ): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=SUGGEST_MODES, translation_key=CONF_SUGGEST
                            )
                        ),
                        probatio.Optional(CONF_DECLINED): entities,
                    }
                ),
                {
                    **entry.options,
                    CONF_HOME_ENTITIES: readable(self.hass, entry),
                    CONF_SUGGEST: suggest_mode(entry.options),
                },
            ),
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
        own = self._own
        if user_input is not None:
            changed, errors, placeholders["text"] = _read_fields(
                OCCASIONS[group], user_input
            )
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

    async def async_step_export(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show texts to copy. Nothing in here is saved."""
        if user_input is not None:
            return await self.async_step_init()
        multiline = selector.TextSelector(selector.TextSelectorConfig(multiline=True))
        return self.async_show_form(
            step_id="export",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional("own"): multiline,
                        probatio.Optional("request"): multiline,
                    }
                ),
                {
                    "own": to_text(self._own),
                    "request": request_for_any_ai(self._packs, self._language),
                },
            ),
            last_step=False,
        )

    async def async_step_import(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read responses from a text or a file."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        if user_input is not None:
            try:
                text = user_input.get("content") or ""
                if file_id := user_input.get("file"):
                    text = await self.hass.async_add_executor_job(
                        _read_upload, self.hass, file_id
                    )
                return self._save_responses(from_text(text), user_input["mode"])
            except ResponseError as err:
                errors["base"] = err.key
                placeholders["text"] = err.text
            # The uploaded file is gone once it was read
            user_input.pop("file", None)
        return self.async_show_form(
            step_id="import",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional("content"): selector.TextSelector(
                            selector.TextSelectorConfig(multiline=True)
                        ),
                        probatio.Optional("file"): selector.FileSelector(
                            selector.FileSelectorConfig(accept=".yaml,.yml,.txt")
                        ),
                        probatio.Required("mode", default="add"): _MODE,
                    }
                ),
                user_input,
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_write(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Have an AI write responses."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = ai_task_data(self._packs, self._language, user_input["wish"])
            try:
                async with asyncio.timeout(AI_TIMEOUT):
                    result = await self.hass.services.async_call(
                        "ai_task",
                        "generate_data",
                        {**data, "entity_id": user_input["ai_task"]},
                        blocking=True,
                        return_response=True,
                    )
                self._draft, self._dropped = usable((result or {}).get("data"))
            except TimeoutError:
                errors["base"] = "ai_timeout"
            except (HomeAssistantError, probatio.Invalid) as err:
                _LOGGER.warning("Could not have responses written: %s", err)
                errors["base"] = "ai_failed"
            else:
                if self._draft:
                    return await self.async_step_review()
                errors["base"] = "ai_failed"
        return self.async_show_form(
            step_id="write",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Required("wish"): selector.TextSelector(
                            selector.TextSelectorConfig(multiline=True)
                        ),
                        probatio.Required("ai_task"): selector.EntitySelector(
                            selector.EntitySelectorConfig(domain="ai_task")
                        ),
                    }
                ),
                user_input,
            ),
            errors=errors,
            last_step=False,
        )

    async def async_step_review(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user check and change the draft before it is saved."""
        errors: dict[str, str] = {}
        placeholders = {"text": "", "dropped": str(self._dropped)}
        if user_input is not None:
            texts, errors, placeholders["text"] = _read_fields(PLACEHOLDERS, user_input)
            if not errors:
                return self._save_responses(texts, user_input["mode"])
        return self.async_show_form(
            step_id="review",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        **{probatio.Optional(o): _TEXTS for o in PLACEHOLDERS},
                        probatio.Required("mode", default="replace"): _MODE,
                    }
                ),
                user_input if user_input is not None else self._draft,
            ),
            errors=errors,
            description_placeholders=placeholders,
        )
