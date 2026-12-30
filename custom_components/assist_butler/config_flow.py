"""Set up and options dialogs."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import replace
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
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util
import probatio

from . import announce
from .assistants import list_assistants
from .blocks import (
    CHOICES,
    CLIMATE,
    COVER,
    DEVICE,
    DEVICE_DOMAINS,
    KEEP,
    KINDS,
    LIGHT,
    MUSIC,
    POSITION,
    SCENE,
    SCENE_DOMAINS,
    describe,
    gates,
)
from .checkup import check
from .const import (
    CONF_AGENT_NAMES,
    CONF_ANNOUNCEMENTS,
    CONF_ASK_ADVICE,
    CONF_ASK_MORE,
    CONF_ASSISTANTS,
    CONF_CLIMATE_DEVICES,
    CONF_DAYLIGHT,
    CONF_DECLINED,
    CONF_EXTRA_COMMANDS,
    CONF_EXTRA_FILLERS,
    CONF_FALLBACK_AGENT,
    CONF_FILTER,
    CONF_FRESH,
    CONF_FRESH_AI,
    CONF_HIGH_VOICES,
    CONF_HINTS,
    CONF_HOME_AI,
    CONF_HOME_AI_FIRST,
    CONF_HOME_ENTITIES,
    CONF_INTERPRETER,
    CONF_KEEP_MISSED,
    CONF_LAST_NUMBER,
    CONF_LEARN,
    CONF_LOW_VOICES,
    CONF_MAX_WORDS,
    CONF_MUSIC_PLAYERS,
    CONF_NAME_SHARE,
    CONF_NEVER_LABELS,
    CONF_OWN_STYLES,
    CONF_PERSON_STYLES,
    CONF_PHRASES,
    CONF_QUIET_HOURS,
    CONF_QUIET_LEVELS,
    CONF_QUIET_PLAYERS,
    CONF_QUIETER,
    CONF_READ_LABELS,
    CONF_RECOGNIZE,
    CONF_REMARKS,
    CONF_REPORT_LABELS,
    CONF_RESPONSES,
    CONF_SPEECH_ENGINE,
    CONF_STATIONS,
    CONF_STYLE,
    CONF_SUGGEST,
    CONF_THINK_ALOUD,
    CONF_UNRECOGNIZED,
    CONF_USUAL_STYLE,
    CONF_VOICES,
    DEFAULT_ASK_ADVICE,
    DEFAULT_ASK_MORE,
    DEFAULT_MAX_WORDS,
    DEFAULT_NAME_SHARE,
    DEFAULT_REMARKS,
    DEFAULT_STYLE,
    DOMAIN,
    FILTER_MODES,
    FILTER_NORMAL,
    OCCASIONS,
    PLACEHOLDERS,
    SILENT_MARK,
    STYLES,
    SUGGEST_MODES,
    SUGGEST_READING,
    UNRECOGNIZED_MODES,
    UNRECOGNIZED_SILENT,
    VOICE_PLAY,
    VOICE_QUIET,
)
from .examine import (
    Finding,
    as_input,
    async_ask_home_assistant,
    async_examine,
    clashes,
    variants,
)
from .exchange import (
    MAX_SIZE,
    ai_task_data,
    from_text,
    merge,
    request_for_any_ai,
    style_from_text,
    style_to_text,
    to_text,
    usable,
)
from .exposure import EXCLUDED, doubtful, withdraw
from .fresh import FreshError
from .interpreter import CommandError, clean_commands
from .labels import (
    NEVER,
    READ,
    REPORT,
    inherited,
    label_ids,
    listed,
    never,
    replace_all,
)
from .learning import Learned
from .missed import SIMILAR, Missed, similarity
from .music import StationError, read_stations
from .phrases import (
    ACTIONS,
    AREAS,
    ASK,
    BLOCKS,
    COMMANDS,
    ELSEWHERE,
    QUIET,
    REPLIES,
    SENTENCES,
    ActionsError,
    area_names,
    async_check_actions,
    async_prepare,
    compile_sentence,
    in_order,
    speaks,
)
from .readable import suggest_mode
from .responses import (
    ResponseError,
    clean_responses,
    load_languages,
    pick_language,
    used_placeholders,
)
from .starting import (
    AI,
    MIXED,
    NO_AI,
    async_examples,
    available,
    current,
    preferred_assistant,
)
from .styles import (
    ABOUT,
    BASE,
    SOUND,
    TEXTS,
    base_of,
    character,
    current_style,
    labels,
    own_styles,
    spoken_name,
    usable_name,
)
from .voices import all_quiet
from .writer import people

_LOGGER = logging.getLogger(__name__)
# Local models may have to be loaded first
AI_TIMEOUT = 120
# Sentences heard once, the latest ones. More would be hard to look through
MAX_PENDING = 20


def _choice(options: list[str], key: str) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            translation_key=key,
            mode=selector.SelectSelectorMode.LIST,
        )
    )


def _styles(
    options: Mapping[str, Any], pack: Mapping[str, Any]
) -> selector.SelectSelector:
    """All styles. The basic ones have a translation, the others describe themselves."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=style, label=label)
                for style, label in labels(options, pack).items()
            ],
            translation_key=CONF_STYLE,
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


def _ais(
    ais: Mapping[str, AI], texts: Mapping[str, str], mixed: bool = False
) -> selector.SelectSelector:
    """One choice instead of one for each thing an AI can do."""
    options = [selector.SelectOptionDict(value=NO_AI, label=texts["none"])]
    for key, ai in ais.items():
        place = {True: "local", False: "internet", None: "unknown"}[ai.local]
        options.append(
            selector.SelectOptionDict(
                value=key, label=texts[place].format(name=ai.name)
            )
        )
    if mixed:
        options.append(selector.SelectOptionDict(value=MIXED, label=texts["mixed"]))
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options, mode=selector.SelectSelectorMode.LIST
        )
    )


def _advanced(fields: dict[Any, Any], collapsed: bool = True) -> dict[Any, Any]:
    """Out of the way of those who do not need it."""
    return {
        probatio.Required(_ADVANCED): section(
            probatio.Schema(fields), {"collapsed": collapsed}
        )
    }


def _flat(user_input: dict[str, Any]) -> dict[str, Any]:
    """The input without the section."""
    return {
        **{key: value for key, value in user_input.items() if key != _ADVANCED},
        **user_input.get(_ADVANCED, {}),
    }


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
# The style that was chosen for all
_EVERYONE = "everyone"
_PERCENT = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=0,
        max=100,
        step=5,
        unit_of_measurement="%",
        mode=selector.NumberSelectorMode.SLIDER,
    )
)
_NEW = "new"
_IMPORT = "import"
_EXPORT = "export"
_DROP = "drop"
_AI = "ai"
_ADVANCED = "advanced"
_SATELLITE = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="assist_satellite")
)


def _clean(texts: Iterable[str] | None) -> list[str]:
    """Without empty lines."""
    return [text.strip() for text in texts or [] if text.strip()]


def _device_of(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """The device of a satellite, which tells the area."""
    entity = er.async_get(hass).async_get(entity_id) if entity_id else None
    return entity.device_id if entity else None


# Longer lists do not fit on the page of the checkup
_SHOWN = 15


class ButlerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Three questions, all of them answered already."""

    VERSION = 1

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the assistants, the style and an AI."""
        packs = await self.hass.async_add_executor_job(load_languages)
        pack = packs[pick_language(packs, self.hass.config.language)]
        texts = pack["dialog"]
        ais = available(self.hass)
        assistant, agent = preferred_assistant(self.hass)
        if user_input is not None:
            options = dict(user_input)
            if ai := ais.get(options.pop(_AI, NO_AI)):
                options[CONF_FALLBACK_AGENT], options[CONF_INTERPRETER] = ai.pick(agent)
                # Values of the home only stay there with a local one
                if ai.local:
                    options[CONF_HOME_AI] = options[CONF_INTERPRETER]
            examples = await async_examples(self.hass, texts["examples"])
            return self.async_create_entry(
                title="Assist Butler",
                data={},
                options=options,
                description="default" if examples else "nothing_exposed",
                description_placeholders={
                    "examples": "\n".join(f"- {text}" for text in examples)
                },
            )
        used = next((key for key, ai in ais.items() if agent in ai.agents), NO_AI)
        schema: dict[Any, Any] = {
            probatio.Optional(
                CONF_ASSISTANTS, default=[assistant] if assistant else []
            ): _assistants(self.hass),
            probatio.Required(CONF_STYLE, default=DEFAULT_STYLE): _styles({}, pack),
        }
        if ais:
            schema[probatio.Required(_AI, default=used)] = _ais(ais, texts["ai"])
        return self.async_show_form(step_id="user", data_schema=probatio.Schema(schema))

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> ButlerOptionsFlow:
        """Return the options flow."""
        return ButlerOptionsFlow()


class ButlerOptionsFlow(OptionsFlowWithReload):
    """Everything that can be changed later."""

    _draft: dict[str, list[str]]
    # The own style that is being edited, None for a new one
    _style: str | None
    # What was read from a file, to be checked
    _imported: dict[str, Any] | None = None
    _shown: dict[str, Learned]
    _pending: dict[str, Learned]
    # Sentences nobody understood, and the one that was picked
    _heard: dict[str, Missed]
    _missed: Missed
    _dropped = 0
    # Which of the own sentences is being edited, None for a new one
    _phrase: int | None = None
    # The own sentence that is being edited, and the block in it
    _entry_draft: dict[str, Any]
    _block: int | None = None
    _variants: list[str]
    # The announcement or sequence that is being edited
    _announcement: dict[str, Any]
    # What to say in the overview once
    _note = ""

    @override
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the menu. Four things, the rest is one level below."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "phrases",
                "announcements",
                "my_devices",
                "manner",
                "improve",
            ],
        )

    @property
    def _can_generate(self) -> bool:
        """Whether there is an AI for tasks."""
        return bool(self.hass.states.async_entity_ids("ai_task"))

    async def async_step_back(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """From a menu to the first one."""
        return await self.async_step_init()

    async def async_step_my_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What the butler may read, offer and use."""
        return self.async_show_menu(
            step_id="my_devices",
            menu_options=[
                "music",
                "voices",
                "climate",
                "readable",
                "exposure",
                "labels",
                "back",
            ],
        )

    async def async_step_manner(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """How the butler talks, and who helps it."""
        options = self.config_entry.options
        # An AI that is gone can still be cleared
        ai = available(self.hass) or any(
            options.get(key)
            for key in (CONF_FALLBACK_AGENT, CONF_INTERPRETER, CONF_HOME_AI)
        )
        return self.async_show_menu(
            step_id="manner",
            menu_options=[
                "general",
                "styles",
                *(["fresh"] if self._can_generate or options.get(CONF_FRESH) else []),
                *(["people"] if people(self.hass) else []),
                *(["interpreter"] if ai else []),
                "responses",
                "quieter",
                "back",
            ],
        )

    async def async_step_improve(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Find out why something does not work."""
        return self.async_show_menu(
            step_id="improve",
            menu_options=[
                "missed",
                "test",
                "checkup",
                *(["learned"] if self._can_generate else []),
                "speakers",
                "back",
            ],
        )

    async def async_step_checkup(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what has no area or shares its name. Changes nothing."""
        if user_input is not None:
            return await self.async_step_improve()
        texts, found = self._texts["checkup"], check(self.hass, self.config_entry)

        def _section(kind: str, items: list[str]) -> str:
            if not items:
                return texts[f"{kind}_fine"]
            lines = [f"- {item}" for item in items[:_SHOWN]]
            if (more := len(items) - _SHOWN) > 0:
                lines.append(f"- … (+{more})")
            title = texts[kind].format(count=len(items))
            return "\n".join((title, "", *lines))

        doubles = [
            f"{name} ({area or texts['no_area']}): {', '.join(entities)}"
            for name, area, entities in found.doubles
        ]
        result = [
            _section("satellites", found.satellites),
            _section("devices", found.devices)
            if found.exposed
            else texts["nothing_exposed"],
            _section("doubles", doubles),
        ]
        return self.async_show_form(
            step_id="checkup",
            data_schema=probatio.Schema({}),
            description_placeholders={"result": "\n\n".join(result)},
            last_step=False,
        )

    async def async_step_missed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what nobody understood. Pick one to say what it was about."""
        missed = self.config_entry.runtime_data.missed
        texts = self._texts["missed"]
        if user_input is not None:
            if not user_input[CONF_KEEP_MISSED]:
                missed.clear()
            elif picked := self._heard.get(user_input.get("sentence", "")):
                self._missed = picked
                return await self.async_step_meant()
            return self._save({CONF_KEEP_MISSED: user_input[CONF_KEEP_MISSED]})
        keep = self.config_entry.options.get(CONF_KEEP_MISSED, True)
        # Meanwhile it may have become an own sentence
        phrases = self.config_entry.runtime_data.phrases
        self._heard = {
            item.key: item
            for item in missed.latest
            if not any(phrase.matches(item.text) for phrase in phrases)
        }
        schema: dict[Any, Any] = {}
        if self._heard:
            options = []
            for key, item in self._heard.items():
                where = [item.area] if item.area else []
                where.append(item.time.strftime(texts["when"]))
                if item.count > 1:
                    where.append(f"{item.count}×")
                options.append(
                    selector.SelectOptionDict(
                        value=key, label=f"„{item.text}“ ({', '.join(where)})"
                    )
                )
            schema[probatio.Optional("sentence")] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=options, mode=selector.SelectSelectorMode.LIST
                )
            )
        schema[probatio.Required(CONF_KEEP_MISSED, default=keep)] = (
            selector.BooleanSelector()
        )
        if self._heard:
            status = texts["some"]
        else:
            status = texts["nothing"] if keep else texts["off"]
        return self.async_show_form(
            step_id="missed",
            data_schema=probatio.Schema(schema),
            description_placeholders={"status": status},
            last_step=False,
        )

    async def async_step_meant(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What a missed sentence was about."""
        item, texts = self._missed, self._texts["missed"]
        errors: dict[str, str] = {}
        if user_input is not None:
            picked = user_input["meaning"]
            command = user_input.get("command", "").strip()
            found = (
                await async_ask_home_assistant(self.hass, as_input(self.hass, command))
                if command
                else None
            )
            if command and not (found and found.understood):
                errors["command"] = "unknown_command"
            else:
                return await self._async_give_meaning(item, picked, command)
        ranked = sorted(
            (
                (similarity(item.text, phrase[SENTENCES]), index)
                for index, phrase in enumerate(self._phrases)
            ),
            reverse=True,
        )
        likely = ranked[0][1] if ranked and ranked[0][0] >= SIMILAR else None
        options = [
            *(
                selector.SelectOptionDict(
                    value=str(index),
                    label=texts["same"].format(name=self._phrases[index][SENTENCES][0]),
                )
                for _, index in ranked
            ),
            selector.SelectOptionDict(value=_NEW, label=texts["new"]),
            selector.SelectOptionDict(value=_DROP, label=texts["drop"]),
        ]
        schema = probatio.Schema(
            {
                probatio.Required(
                    "meaning", default=_NEW if likely is None else str(likely)
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=options, mode=selector.SelectSelectorMode.LIST
                    )
                ),
                probatio.Optional("command"): selector.TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="meant",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            description_placeholders={"sentence": item.text},
            last_step=False,
        )

    async def _async_give_meaning(
        self, item: Missed, picked: str, command: str
    ) -> ConfigFlowResult:
        """Add the sentence to an own one, or make it one."""
        missed = self.config_entry.runtime_data.missed
        empty = {key: [] for key in (SENTENCES, COMMANDS, BLOCKS, ACTIONS, REPLIES)}
        if command:
            missed.forget([item.key])
            phrase = {**empty, SENTENCES: [item.text], COMMANDS: [command]}
            return self._save({CONF_PHRASES: [*self._phrases, phrase]})
        if picked == _DROP:
            missed.forget([item.key])
            return await self.async_step_missed()
        if picked == _NEW:
            # It leaves the list once it is saved and matches
            self._phrase = None
            self._entry_draft = {**empty, SENTENCES: [item.text]}
            return await self.async_step_phrase()
        missed.forget([item.key])
        phrases = deepcopy([dict(phrase) for phrase in self._phrases])
        phrases[int(picked)][SENTENCES].append(item.text)
        return self._save({CONF_PHRASES: phrases})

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
            changes = _flat(user_input)
            for key in (CONF_MAX_WORDS, CONF_REMARKS, CONF_ASK_MORE):
                changes[key] = int(changes[key])
            return self._save(changes)
        schema = probatio.Schema(
            {
                probatio.Required(CONF_STYLE, default=DEFAULT_STYLE): _styles(
                    self.config_entry.options, self._pack
                ),
                probatio.Required(CONF_REMARKS, default=DEFAULT_REMARKS): _PERCENT,
                probatio.Required(CONF_ASK_MORE, default=DEFAULT_ASK_MORE): _PERCENT,
                probatio.Required(
                    CONF_UNRECOGNIZED, default=UNRECOGNIZED_SILENT
                ): _choice(UNRECOGNIZED_MODES, CONF_UNRECOGNIZED),
                probatio.Required(
                    CONF_DAYLIGHT, default=True
                ): selector.BooleanSelector(),
                probatio.Optional(CONF_ASSISTANTS, default=[]): _assistants(self.hass),
                **_advanced(
                    {
                        probatio.Required(CONF_FILTER, default=FILTER_NORMAL): _choice(
                            FILTER_MODES, CONF_FILTER
                        ),
                        probatio.Optional(CONF_EXTRA_FILLERS, default=[]): _TEXTS,
                        probatio.Required(
                            CONF_MAX_WORDS, default=DEFAULT_MAX_WORDS
                        ): selector.NumberSelector(
                            selector.NumberSelectorConfig(
                                min=5,
                                max=100,
                                step=1,
                                mode=selector.NumberSelectorMode.BOX,
                            )
                        ),
                    }
                ),
            }
        )
        known = list_assistants(self.hass)
        shown = dict(self.config_entry.options)
        shown[CONF_STYLE] = current_style(shown, self._packs.values())
        # An assistant that was deleted would make the form impossible to submit
        shown[CONF_ASSISTANTS] = [
            a for a in shown.get(CONF_ASSISTANTS, []) if a in known
        ]
        return self.async_show_form(
            step_id="general",
            data_schema=self.add_suggested_values_to_schema(
                schema, {**shown, _ADVANCED: shown}
            ),
        )

    async def async_step_people(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Another style for somebody who types, and how often to say their name."""
        options = self.config_entry.options
        known = people(self.hass)
        own = options.get(CONF_PERSON_STYLES, {})
        names = [state.name for state in known.values()]
        # Shown as they are: a name has no translation
        fields = {
            state.name if names.count(state.name) == 1 else person: person
            for person, state in known.items()
        }
        if user_input is not None:
            chosen = {
                person: user_input[field]
                for field, person in fields.items()
                if user_input.get(field, _EVERYONE) != _EVERYONE
            }
            return self._save(
                {
                    CONF_PERSON_STYLES: chosen,
                    CONF_NAME_SHARE: int(user_input[CONF_NAME_SHARE]),
                }
            )
        offered = {_EVERYONE: _EVERYONE, **labels(options, self._pack)}
        styles = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=style, label=label)
                    for style, label in offered.items()
                ],
                translation_key=CONF_STYLE,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        schema: dict[Any, Any] = {
            probatio.Required(field, default=_EVERYONE): styles for field in fields
        }
        schema[probatio.Required(CONF_NAME_SHARE, default=DEFAULT_NAME_SHARE)] = (
            _PERCENT
        )
        # A style that is gone would make the form impossible to submit
        shown = {f: own[p] for f, p in fields.items() if own.get(p) in offered}
        shown[CONF_NAME_SHARE] = options.get(CONF_NAME_SHARE, DEFAULT_NAME_SHARE)
        return self.async_show_form(
            step_id="people",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(schema), shown
            ),
        )

    async def async_step_interpreter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick an AI for what Home Assistant does not understand."""
        errors: dict[str, str] = {}
        pack_language = pick_language(self._packs, self._language)
        placeholders = {
            "text": "",
            "commands": " · ".join(
                f"`{command}`"
                for command in (
                    self._packs[pack_language]["interpreter"]["commands"]
                    if self._language.lower().startswith(pack_language)
                    else ["-"]
                )
            ),
        }
        ais = available(self.hass)
        shown = dict(self.config_entry.options)
        before = current(
            ais, shown.get(CONF_FALLBACK_AGENT), shown.get(CONF_INTERPRETER)
        )
        shown[_AI] = before
        if user_input is not None:
            shown = _flat(user_input)
            agent, task = shown.get(CONF_FALLBACK_AGENT), shown.get(CONF_INTERPRETER)
            # Another choice at the top counts for both, otherwise the fields do
            if (picked := shown.get(_AI, before)) not in (before, MIXED):
                ai = ais.get(picked)
                agent, task = ai.pick() if ai else (None, None)
            try:
                return self._save(
                    {
                        CONF_FALLBACK_AGENT: agent,
                        CONF_INTERPRETER: task,
                        CONF_HOME_AI: shown.get(CONF_HOME_AI),
                        CONF_HOME_AI_FIRST: shown.get(CONF_HOME_AI_FIRST, True),
                        CONF_THINK_ALOUD: shown[CONF_THINK_ALOUD],
                        CONF_ASK_ADVICE: shown.get(CONF_ASK_ADVICE, True),
                        CONF_AGENT_NAMES: shown.get(CONF_AGENT_NAMES, []),
                        CONF_EXTRA_COMMANDS: clean_commands(
                            shown.get(CONF_EXTRA_COMMANDS, [])
                        ),
                        CONF_HINTS: shown.get(CONF_HINTS, "").strip(),
                    }
                )
            except CommandError as err:
                errors["base"] = "invalid_command"
                placeholders["text"] = str(err)
        ai_task = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="ai_task")
        )
        return self.async_show_form(
            step_id="interpreter",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Required(_AI, default=before): _ais(
                            ais, self._texts["ai"], before == MIXED
                        ),
                        probatio.Optional(CONF_HOME_AI): ai_task,
                        probatio.Required(
                            CONF_ASK_ADVICE, default=DEFAULT_ASK_ADVICE
                        ): selector.BooleanSelector(),
                        probatio.Required(
                            CONF_THINK_ALOUD, default=False
                        ): selector.BooleanSelector(),
                        **_advanced(
                            {
                                probatio.Required(
                                    CONF_HOME_AI_FIRST, default=True
                                ): selector.BooleanSelector(),
                                probatio.Optional(CONF_HINTS): selector.TextSelector(
                                    selector.TextSelectorConfig(multiline=True)
                                ),
                                probatio.Optional(CONF_EXTRA_COMMANDS): _TEXTS,
                                probatio.Optional(CONF_AGENT_NAMES): _TEXTS,
                                probatio.Optional(CONF_INTERPRETER): ai_task,
                                probatio.Optional(CONF_FALLBACK_AGENT): _agents(
                                    self.hass
                                ),
                            },
                            collapsed=not errors,
                        ),
                    }
                ),
                {**shown, _ADVANCED: shown},
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_learned(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what was learned and what is about to be. Both can be changed."""
        memory = self.config_entry.runtime_data.memory
        if user_input is not None:
            kept = user_input.get("sentences", [])
            memory.forget(item.key for i, item in self._shown.items() if i not in kept)
            memory.confirm(self._pending[i] for i in user_input.get("pending", []))
            return self._save({CONF_LEARN: user_input[CONF_LEARN]})
        # Something may be learned while the form is open
        self._shown = {
            str(i): replace(item)
            for i, item in enumerate([*memory.known, *memory.words, *memory.advice])
        }
        self._pending = {
            str(i): replace(item) for i, item in enumerate(memory.pending[:MAX_PENDING])
        }
        learn = self.config_entry.options.get(CONF_LEARN, False)
        schema: dict[Any, Any] = {
            probatio.Required(CONF_LEARN, default=learn): selector.BooleanSelector()
        }
        for field, items in (("sentences", self._shown), ("pending", self._pending)):
            if items:
                schema[probatio.Optional(field)] = selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=index, label=item.label)
                            for index, item in items.items()
                        ],
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
        texts = self._texts["learned"]
        if self._shown:
            status = texts["some"].format(count=len(self._shown))
        else:
            status = texts["nothing"] if learn or self._pending else texts["off"]
        return self.async_show_form(
            step_id="learned",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(schema), {"sentences": list(self._shown)}
            ),
            description_placeholders={"status": status},
        )

    async def async_step_fresh(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """New remarks at night: whether, by whom, and what came of it."""
        fresh = self.config_entry.runtime_data.fresh
        options, texts = self.config_entry.options, self._texts["fresh"]
        errors, status = {}, None
        shown = {
            CONF_FRESH: options.get(CONF_FRESH, False),
            CONF_FRESH_AI: options.get(CONF_FRESH_AI)
            or options.get(CONF_INTERPRETER)
            or options.get(CONF_HOME_AI),
        }
        if user_input is not None:
            shown = {key: user_input.get(key) for key in shown}
            kept = user_input.get("kept", [])
            fresh.remove(item for i, item in self._remarks.items() if i not in kept)
            if not shown[CONF_FRESH_AI] and (shown[CONF_FRESH] or user_input["now"]):
                errors[CONF_FRESH_AI] = "no_ai"
            elif not user_input["now"]:
                await fresh.async_save()
                return self._save(shown)
            else:
                try:
                    count = await fresh.async_write(shown[CONF_FRESH_AI])
                    status = texts["written"].format(count=count)
                except FreshError as err:
                    status = texts["failed"].format(text=err)
        self._remarks = {str(i): item for i, item in enumerate(fresh.remarks())}
        if status is None and self._remarks and fresh.last:
            status = texts["some"].format(
                count=len(self._remarks),
                style=spoken_name(fresh.style, self._pack),
                when=dt_util.as_local(fresh.last).strftime(texts["date"]),
            )
        schema: dict[Any, Any] = {
            probatio.Required(CONF_FRESH, default=False): selector.BooleanSelector(),
            probatio.Optional(CONF_FRESH_AI): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="ai_task")
            ),
            probatio.Required("now", default=False): selector.BooleanSelector(),
        }
        if self._remarks:
            schema[probatio.Optional("kept")] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(
                            value=index,
                            label=f"{texts['kinds'][item.kind]}: {item.text}",
                        )
                        for index, item in self._remarks.items()
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            )
        return self.async_show_form(
            step_id="fresh",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(schema),
                {
                    **{key: value for key, value in shown.items() if value is not None},
                    "now": False,
                    "kept": list(self._remarks),
                },
            ),
            errors=errors,
            description_placeholders={"status": status or texts["none"]},
        )

    async def async_step_speakers(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Who lives here, and who understands the words."""
        errors = {}
        if user_input is not None:
            low = user_input.get(CONF_LOW_VOICES, [])
            high = user_input.get(CONF_HIGH_VOICES, [])
            for person in user_input.pop("forget", []):
                await self.config_entry.runtime_data.speakers.async_forget(person)
            if not set(low) & set(high):
                return self._save(
                    {**user_input, CONF_LOW_VOICES: low, CONF_HIGH_VOICES: high}
                )
            errors["base"] = "both_voices"
        ours = [
            entry.entity_id
            for entry in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.config_entry.entry_id
            )
        ]
        people = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="person", multiple=True)
        )
        return self.async_show_form(
            step_id="speakers",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Required(
                            CONF_RECOGNIZE, default=False
                        ): selector.BooleanSelector(),
                        probatio.Required(CONF_SPEECH_ENGINE): selector.EntitySelector(
                            selector.EntitySelectorConfig(
                                domain="stt", exclude_entities=ours
                            )
                        ),
                        probatio.Optional(CONF_LOW_VOICES): people,
                        probatio.Optional(CONF_HIGH_VOICES): people,
                        probatio.Optional("forget"): people,
                    }
                ),
                user_input or self.config_entry.options,
            ),
            errors=errors,
            description_placeholders={"name": self.config_entry.title},
        )

    async def async_step_quieter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick what is turned down while somebody talks to a satellite."""
        if user_input is not None:
            players = user_input.get(CONF_QUIET_PLAYERS, [])
            needed = all_quiet(
                {**self.config_entry.options, CONF_QUIET_PLAYERS: players}
            )
            levels = self.config_entry.options.get(CONF_QUIET_LEVELS, {})
            return self._save(
                {
                    CONF_QUIETER: user_input[CONF_QUIETER],
                    CONF_QUIET_PLAYERS: players,
                    CONF_QUIET_LEVELS: {p: v for p, v in levels.items() if p in needed},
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

    async def async_step_voices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show which speakers belong to which voice device, and pick one."""
        if user_input is not None:
            self._voice = user_input["satellite"]
            return await self.async_step_voice()
        chosen = self.config_entry.options.get(CONF_VOICES, {})
        texts = self._texts["voices"]
        lines = [
            texts["line"].format(
                name=self._name(satellite),
                play=self._name(choice.get(VOICE_PLAY)) or texts["area"],
                quiet=", ".join(self._name(p) for p in choice.get(VOICE_QUIET, []))
                or texts["area"],
            )
            for satellite, choice in chosen.items()
        ]
        return self.async_show_form(
            step_id="voices",
            data_schema=probatio.Schema(
                {
                    probatio.Required("satellite"): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="assist_satellite")
                    )
                }
            ),
            description_placeholders={"list": "\n".join(lines) or texts["none"]},
        )

    def _name(self, entity_id: str | None) -> str:
        """What an entity is called."""
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.name if state else entity_id or ""

    async def async_step_voice(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What one voice device plays on, and what is turned down for it."""
        voices = self.config_entry.options.get(CONF_VOICES, {})
        if user_input is not None:
            choice = {
                k: v for k in (VOICE_PLAY, VOICE_QUIET) if (v := user_input.get(k))
            }
            others = {k: v for k, v in voices.items() if k != self._voice}
            return self._save(
                {CONF_VOICES: {**others, **({self._voice: choice} if choice else {})}}
            )
        return self.async_show_form(
            step_id="voice",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional(VOICE_PLAY): selector.EntitySelector(
                            selector.EntitySelectorConfig(domain="media_player")
                        ),
                        probatio.Optional(VOICE_QUIET): selector.EntitySelector(
                            selector.EntitySelectorConfig(
                                domain="media_player", multiple=True
                            )
                        ),
                    }
                ),
                voices.get(self._voice, {}),
            ),
            description_placeholders={"name": self._name(self._voice)},
        )

    async def async_step_climate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick heating and air conditioning."""
        if user_input is not None:
            return self._save(
                {CONF_CLIMATE_DEVICES: user_input.get(CONF_CLIMATE_DEVICES, [])}
            )
        return self.async_show_form(
            step_id="climate",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional(CONF_CLIMATE_DEVICES): (
                            selector.EntitySelector(
                                selector.EntitySelectorConfig(
                                    domain="climate", multiple=True, reorder=True
                                )
                            )
                        )
                    }
                ),
                self.config_entry.options,
            ),
        )

    async def async_step_music(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the speakers for music, and write down radio stations."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        if user_input is not None:
            stations = [
                line.strip()
                for line in user_input.get(CONF_STATIONS, [])
                if line.strip()
            ]
            try:
                read_stations(stations)
            except StationError as err:
                errors[CONF_STATIONS] = "invalid_station"
                placeholders["text"] = str(err)
            else:
                return self._save(
                    {
                        CONF_MUSIC_PLAYERS: user_input.get(CONF_MUSIC_PLAYERS, []),
                        CONF_STATIONS: stations,
                    }
                )
        return self.async_show_form(
            step_id="music",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional(CONF_MUSIC_PLAYERS): selector.EntitySelector(
                            selector.EntitySelectorConfig(
                                domain="media_player", multiple=True, reorder=True
                            )
                        ),
                        probatio.Optional(CONF_STATIONS): _TEXTS,
                    }
                ),
                user_input
                if user_input is not None
                else dict(self.config_entry.options),
            ),
            errors=errors,
            description_placeholders=placeholders,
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
            return await self._async_open_phrase()
        if not self._phrases:
            return await self._async_open_phrase()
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

    async def _async_open_phrase(self) -> ConfigFlowResult:
        """Start with the sentences of a new entry, or with the overview."""
        empty = {key: [] for key in (SENTENCES, COMMANDS, BLOCKS, ACTIONS, REPLIES)}
        if self._phrase is None:
            self._entry_draft = empty
            return await self.async_step_phrase_sentences()
        # A copy: nothing changes before it is saved
        self._entry_draft = {**empty, **deepcopy(dict(self._phrases[self._phrase]))}
        return await self.async_step_phrase()

    @property
    def _pack(self) -> dict[str, Any]:
        return self.config_entry.runtime_data.pack(self._language)

    @property
    def _texts(self) -> dict[str, Any]:
        """Texts that are put together here instead of in the translations."""
        return self.config_entry.runtime_data.pack(self._language)["dialog"]

    async def _async_overview(self) -> str:
        """Everything about the entry, and whether it can work."""
        draft, texts = self._entry_draft, self._texts
        lines = [f"**{texts['sentences']}**", *(f"- {s}" for s in draft[SENTENCES])]
        others = [p for i, p in enumerate(self._phrases) if i != self._phrase]
        lines += [
            "- ⚠️ " + texts["clash"].format(text=text, name=name)
            for text, name in clashes(draft[SENTENCES], others, draft.get(AREAS, []))
        ]
        lines += ["", f"**{texts['steps']}**"]
        steps = []
        for command in draft[COMMANDS]:
            found = await async_ask_home_assistant(
                self.hass, as_input(self.hass, command)
            ) or Finding("unknown", {})
            steps.append(f"{texts['command']} „{command}“ – {found.text(texts)}")
        steps += [describe(self.hass, block, texts) for block in draft[BLOCKS]]
        if draft[ACTIONS]:
            steps.append(texts["actions"].format(count=len(draft[ACTIONS])))
        lines += [f"{number}. {step}" for number, step in enumerate(steps, 1)]
        if not steps:
            lines.append(texts["nothing"])
        replies = draft[REPLIES]
        said = texts["silent"] if replies == [SILENT_MARK] else " / ".join(replies)
        if speaks(draft[ACTIONS]):
            said = texts["by_actions"]
        lines += ["", f"**{texts['replies']}:** {said or texts['usual']}"]
        if areas := draft.get(AREAS):
            where = area_names(self.hass, areas, self._pack["talk"]["or"])
            otherwise = texts["elsewhere"][draft[ELSEWHERE]]
            lines += ["", f"**{texts['rooms']}:** {where} ({otherwise})"]
        if self._note:
            lines += ["", f"**{self._note}**"]
            self._note = ""
        return "\n".join(lines)

    async def async_step_phrase(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the entry and what can be added or changed."""
        options = [
            *(f"block_{kind}" for kind in KINDS),
            "phrase_commands",
            "phrase_actions",
            "phrase_replies",
            "phrase_rooms",
            "phrase_sentences",
        ]
        if self._entry_draft[BLOCKS]:
            options.append("block_change")
        options += ["phrase_try", "phrase_save"]
        if self._phrase is not None:
            options.append("phrase_delete")
        return self.async_show_menu(
            step_id="phrase",
            menu_options=options,
            description_placeholders={"overview": await self._async_overview()},
        )

    async def async_step_phrase_sentences(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What can be said."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        if user_input is not None:
            sentences = _clean(user_input.get(SENTENCES))
            try:
                for sentence in sentences:
                    compile_sentence(sentence)
            except CommandError as err:
                errors[SENTENCES] = "invalid_command"
                placeholders["text"] = str(err)
            if not errors and not sentences:
                errors[SENTENCES] = "no_sentence"
            if not errors:
                known = self._entry_draft[SENTENCES]
                self._entry_draft[SENTENCES] = sentences
                pairs = self.config_entry.runtime_data.pack(self._language)[
                    "word_pairs"
                ]
                fresh = [s for s in sentences if s not in known]
                self._variants = variants(fresh, pairs)
                if self._variants:
                    return await self.async_step_phrase_variants()
                return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrase_sentences",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema({probatio.Optional(SENTENCES): _TEXTS}),
                user_input if user_input is not None else self._entry_draft,
            ),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    async def async_step_phrase_variants(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer other usual forms of the sentences."""
        if user_input is not None:
            self._entry_draft[SENTENCES] += user_input.get("variants", [])
            return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrase_variants",
            data_schema=probatio.Schema(
                {
                    probatio.Optional(
                        "variants", default=self._variants
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=self._variants,
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            last_step=False,
        )

    async def async_step_phrase_commands(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sentences Home Assistant understands. The overview checks them."""
        if user_input is not None:
            self._entry_draft[COMMANDS] = _clean(user_input.get(COMMANDS))
            return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrase_commands",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema({probatio.Optional(COMMANDS): _TEXTS}),
                self._entry_draft,
            ),
            last_step=False,
        )

    async def async_step_phrase_actions(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Anything an automation can do."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        if user_input is not None:
            actions = user_input.get(ACTIONS) or []
            try:
                await async_check_actions(self.hass, actions)
            except ActionsError as err:
                errors[ACTIONS] = "invalid_actions"
                placeholders["text"] = str(err)
            else:
                self._entry_draft[ACTIONS] = in_order(actions)
                return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrase_actions",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {probatio.Optional(ACTIONS): selector.ActionSelector()}
                ),
                user_input if user_input is not None else self._entry_draft,
            ),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    async def async_step_phrase_replies(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What is said afterwards."""
        if user_input is not None:
            self._entry_draft[REPLIES] = _clean(user_input.get(REPLIES))
            return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrase_replies",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema({probatio.Optional(REPLIES): _TEXTS}),
                self._entry_draft,
            ),
            last_step=False,
        )

    async def async_step_phrase_rooms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Where it makes sense to say this, and what happens elsewhere."""
        if user_input is not None:
            for key in (AREAS, ELSEWHERE):
                self._entry_draft.pop(key, None)
            if user_input.get(AREAS):
                self._entry_draft |= user_input
            return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrase_rooms",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional(AREAS): selector.AreaSelector(
                            selector.AreaSelectorConfig(multiple=True)
                        ),
                        probatio.Required(
                            ELSEWHERE, default=ASK
                        ): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[ASK, QUIET],
                                translation_key="elsewhere",
                                mode=selector.SelectSelectorMode.LIST,
                            )
                        ),
                    }
                ),
                self._entry_draft,
            ),
            last_step=False,
        )

    def _block_schema(self, kind: str) -> dict[Any, Any]:
        """The fields of a building block."""
        excluded = sorted(never(self.hass, self.config_entry))

        def pick(domains: list[str]) -> selector.EntitySelector:
            return selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain=domains, multiple=True, exclude_entities=excluded
                )
            )

        def number(low: float, high: float, step: float, unit: str) -> Any:
            return selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=low,
                    max=high,
                    step=step,
                    unit_of_measurement=unit,
                    mode=selector.NumberSelectorMode.BOX,
                )
            )

        schema: dict[Any, Any] = {}
        if kind in (LIGHT, COVER):
            schema[probatio.Optional("target")] = selector.TargetSelector(
                selector.TargetSelectorConfig(
                    entity=selector.EntityFilterSelectorConfig(domain=kind)
                )
            )
        elif kind == MUSIC:
            schema[probatio.Optional("media")] = selector.MediaSelector()
            schema[probatio.Optional("here", default=True)] = selector.BooleanSelector()
        else:
            domains = {
                CLIMATE: [CLIMATE],
                DEVICE: DEVICE_DOMAINS,
                SCENE: SCENE_DOMAINS,
            }
            schema[probatio.Optional("entities")] = pick(domains[kind])
        if kind in CHOICES:
            schema[probatio.Required("do", default=CHOICES[kind][0])] = _choice(
                CHOICES[kind], f"do_{kind}"
            )
        if kind == LIGHT:
            schema[probatio.Optional("brightness")] = number(1, 100, 1, "%")
        elif kind == COVER:
            schema[probatio.Optional("position")] = number(0, 100, 1, "%")
        elif kind == CLIMATE:
            unit = self.hass.config.units.temperature_unit
            schema[probatio.Optional("temperature")] = number(5, 95, 0.5, unit)
        return schema

    async def _async_step_block(
        self, kind: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Add or change a building block. Nothing picked means: never mind."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        blocks = self._entry_draft[BLOCKS]
        index = self._block
        if user_input is not None:
            remove = user_input.pop("remove", False)
            block = {
                "type": kind,
                **{
                    # The number field turns 30 into 30.0
                    k: int(v) if isinstance(v, float) and v.is_integer() else v
                    for k, v in user_input.items()
                    if v not in (None, [], {})
                },
            }
            picked = any(block.get(key) for key in ("target", "entities", "media"))
            if wrong := gates(self.hass, block):
                errors["base"] = "gate"
                placeholders["text"] = ", ".join(wrong)
            elif block.get("do") == POSITION and "position" not in block:
                errors["position"] = "no_number"
            elif block.get("do") == KEEP and "temperature" not in block:
                errors["temperature"] = "no_number"
            if remove or not picked or not errors:
                if index is None:
                    blocks += [block] if picked else []
                elif remove or not picked:
                    del blocks[index]
                else:
                    blocks[index] = block
                self._block = None
                return await self.async_step_phrase()
        schema = self._block_schema(kind)
        if index is not None:
            schema[probatio.Optional("remove", default=False)] = (
                selector.BooleanSelector()
            )
        current = {} if index is None else blocks[index]
        return self.async_show_form(
            step_id=f"block_{kind}",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(schema),
                user_input if user_input is not None else current,
            ),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    async def async_step_block_light(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Lights."""
        return await self._async_step_block(LIGHT, user_input)

    async def async_step_block_cover(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Covers."""
        return await self._async_step_block(COVER, user_input)

    async def async_step_block_climate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Heating and cooling."""
        return await self._async_step_block(CLIMATE, user_input)

    async def async_step_block_music(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Music from the media library."""
        return await self._async_step_block(MUSIC, user_input)

    async def async_step_block_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Other devices."""
        return await self._async_step_block(DEVICE, user_input)

    async def async_step_block_scene(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Scenes and scripts."""
        return await self._async_step_block(SCENE, user_input)

    async def async_step_block_change(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a building block to change or remove."""
        blocks = self._entry_draft[BLOCKS]
        if user_input is not None:
            self._block = int(user_input["block"])
            return await self._async_step_block(blocks[self._block]["type"], None)
        return self.async_show_form(
            step_id="block_change",
            data_schema=probatio.Schema(
                {
                    probatio.Required("block", default="0"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(
                                    value=str(index),
                                    label=describe(self.hass, block, self._texts),
                                )
                                for index, block in enumerate(blocks)
                            ],
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            last_step=False,
        )

    @property
    def _does_something(self) -> bool:
        return any(
            self._entry_draft[key] for key in (COMMANDS, BLOCKS, ACTIONS, REPLIES)
        )

    async def async_step_phrase_try(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Really do it once, as if it had been said to a satellite."""
        texts = self._texts
        if not self._does_something:
            self._note = texts["does_nothing"]
            return await self.async_step_phrase()
        if user_input is not None:
            satellite_id = user_input.get("satellite")
            prepared = await async_prepare(
                self.hass, self.config_entry, [self._entry_draft]
            )
            try_out = self.config_entry.runtime_data.try_out
            if prepared and try_out:
                said = await try_out(
                    prepared[0], _device_of(self.hass, satellite_id), satellite_id
                )
                said = texts["said"].format(text=said) if said else texts["quiet"]
                self._note = f"{texts['tried']}: {said}"
            return await self.async_step_phrase()
        return self.async_show_form(
            step_id="phrase_try",
            data_schema=probatio.Schema({probatio.Optional("satellite"): _SATELLITE}),
            last_step=False,
        )

    async def async_step_phrase_save(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the entry."""
        if not self._does_something:
            self._note = self._texts["does_nothing"]
            return await self.async_step_phrase()
        phrases = [*self._phrases]
        if self._phrase is None:
            phrases.append(self._entry_draft)
        else:
            phrases[self._phrase] = self._entry_draft
        return self._save({CONF_PHRASES: phrases})

    async def async_step_phrase_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Delete the entry, after asking."""
        assert self._phrase is not None
        if user_input is None:
            return self.async_show_form(
                step_id="phrase_delete",
                data_schema=probatio.Schema({}),
                description_placeholders={
                    "name": self._phrases[self._phrase][SENTENCES][0]
                },
            )
        phrases = [*self._phrases]
        del phrases[self._phrase]
        return self._save({CONF_PHRASES: phrases})

    @property
    def _announcements(self) -> list[dict[str, Any]]:
        return self.config_entry.options.get(CONF_ANNOUNCEMENTS, [])

    async def async_step_announcements(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Announcements for automations, and when to be quiet."""
        return self.async_show_menu(
            step_id="announcements",
            menu_options=[
                "announcement_new",
                *(["sequence_new", "announcement_pick"] if self._announcements else []),
                "quiet_hours",
                "back",
            ],
        )

    def _new_announcement(self, **more: Any) -> None:
        numbers = [a[announce.ID] for a in self._announcements]
        last = self.config_entry.options.get(CONF_LAST_NUMBER, 0)
        self._announcement = {announce.ID: max([last, *numbers]) + 1, **more}

    async def async_step_announcement_new(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A new one."""
        self._new_announcement()
        return await self.async_step_announcement_edit()

    async def async_step_sequence_new(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Several, one after the other."""
        self._new_announcement(**{announce.ITEMS: []})
        return await self.async_step_sequence_edit()

    async def async_step_announcement_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick one to change."""
        if user_input is not None:
            found = announce.find(
                self.config_entry.options, int(user_input["announcement"])
            )
            assert found
            self._announcement = deepcopy(found)
            return await self.async_step_announcement()
        return self.async_show_form(
            step_id="announcement_pick",
            data_schema=probatio.Schema(
                {
                    probatio.Required("announcement"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=self._announcement_options(self._announcements),
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            last_step=False,
        )

    @staticmethod
    def _announcement_options(
        announcements: Iterable[dict[str, Any]],
    ) -> list[selector.SelectOptionDict]:
        return [
            selector.SelectOptionDict(
                value=str(a[announce.ID]),
                label=f"{a[announce.ID]}: {'▶ ' if announce.ITEMS in a else ''}"
                f"{a[announce.NAME]}",
            )
            for a in announcements
        ]

    def _announcement_form(
        self, step_id: str, fields: dict[Any, Any], errors: dict[str, str], wrong: str
    ) -> ConfigFlowResult:
        """What an announcement and a sequence have in common."""
        schema = probatio.Schema(
            {
                probatio.Required(announce.NAME): selector.TextSelector(),
                **fields,
                probatio.Optional(announce.SATELLITES): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="assist_satellite", multiple=True
                    )
                ),
                probatio.Required(
                    announce.CHIME, default=True
                ): selector.BooleanSelector(),
                probatio.Required(
                    announce.REMARK, default=False
                ): selector.BooleanSelector(),
                probatio.Required(
                    announce.IMPORTANT, default=False
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, self._announcement),
            errors=errors,
            description_placeholders={"text": wrong},
            last_step=False,
        )

    async def async_step_announcement_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What to say, and where."""
        errors, wrong = {}, ""
        if user_input is not None:
            number = self._announcement[announce.ID]
            texts = list(dict.fromkeys(_clean(user_input.get(announce.TEXTS))))
            self._announcement = {
                announce.ID: number,
                announce.SATELLITES: [],
                **user_input,
                announce.TEXTS: texts,
                announce.NAME: user_input[announce.NAME].strip() or str(number),
            }
            if not texts:
                errors[announce.TEXTS] = "no_text"
            for text in texts:
                try:
                    used_placeholders(text)
                except ResponseError as err:
                    errors[announce.TEXTS], wrong = err.key, err.text
            if not errors:
                return await self.async_step_announcement()
        return self._announcement_form(
            "announcement_edit",
            {probatio.Optional(announce.TEXTS): _TEXTS},
            errors,
            wrong,
        )

    async def async_step_sequence_edit(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Which ones, in which order."""
        errors = {}
        if user_input is not None:
            number = self._announcement[announce.ID]
            items = [int(item) for item in user_input.get(announce.ITEMS, [])]
            self._announcement = {
                announce.ID: number,
                announce.SATELLITES: [],
                **user_input,
                announce.ITEMS: items,
                announce.NAME: user_input[announce.NAME].strip() or str(number),
            }
            if items:
                return await self.async_step_announcement()
            errors[announce.ITEMS] = "no_items"
        # Sequences do not contain others, so nothing can go round in circles
        single = [a for a in self._announcements if announce.ITEMS not in a]
        fields = {
            probatio.Optional(announce.ITEMS): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=self._announcement_options(single),
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            probatio.Required(announce.ANY, default=False): selector.BooleanSelector(),
        }
        draft = self._announcement
        self._announcement = {
            **draft,
            announce.ITEMS: [str(item) for item in draft[announce.ITEMS]],
        }
        try:
            return self._announcement_form("sequence_edit", fields, errors, "")
        finally:
            self._announcement = draft

    async def async_step_announcement(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show it, and how to use it."""
        draft, texts = self._announcement, self._texts["announce"]
        number = draft[announce.ID]
        lines = [f"**{number}: {draft[announce.NAME]}**", ""]
        placeholders: set[str] = set()
        shown = [draft]
        if announce.ITEMS in draft:
            shown = [
                a
                for item in draft[announce.ITEMS]
                if (a := announce.find(self.config_entry.options, item))
            ]
            lines += [texts["any" if draft.get(announce.ANY) else "in_order"], ""]
        for item in shown:
            lines.append("- " + " / ".join(f"„{t}“" for t in item[announce.TEXTS]))
            for text in item[announce.TEXTS]:
                placeholders |= used_placeholders(text)
        places = [
            state.name if (state := self.hass.states.get(e)) else e
            for e in draft.get(announce.SATELLITES, [])
        ]
        lines += ["", texts["where"].format(where=", ".join(places) or texts["all"])]
        call = [
            f"action: {DOMAIN}.{announce.SERVICE_ANNOUNCE}",
            "data:",
            f"  preset: {number}",
        ]
        if placeholders:
            call.append("  values:")
            call += [f'    {name}: "…"' for name in sorted(placeholders)]
        lines += ["", texts["usage"], "", "```yaml", *call, "```"]
        if self._note:
            lines += ["", f"**{self._note}**"]
            self._note = ""
        saved = announce.find(self.config_entry.options, number)
        return self.async_show_menu(
            step_id="announcement",
            menu_options=[
                "announcement_try",
                "sequence_edit" if announce.ITEMS in draft else "announcement_edit",
                "announcement_save",
                *(["announcement_delete"] if saved else []),
            ],
            description_placeholders={"overview": "\n".join(lines)},
        )

    async def async_step_announcement_try(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Really say it."""
        announcer = self.config_entry.runtime_data.announcer
        try:
            text = await announcer.async_try(
                self._announcement, Context(user_id=self.context.get("user_id"))
            )
        except HomeAssistantError as err:
            self._note = f"⚠️ {err}"
        else:
            self._note = self._texts["announce"]["tried"].format(text=text)
        return await self.async_step_announcement()

    async def async_step_announcement_save(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Keep it."""
        number = self._announcement[announce.ID]
        others = [a for a in self._announcements if a[announce.ID] != number]
        last = self.config_entry.options.get(CONF_LAST_NUMBER, 0)
        return self._save(
            {
                CONF_ANNOUNCEMENTS: sorted(
                    [*others, self._announcement], key=lambda a: a[announce.ID]
                ),
                CONF_LAST_NUMBER: max(last, number),
            }
        )

    async def async_step_announcement_delete(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Delete it, after asking. Sequences go on without it."""
        number = self._announcement[announce.ID]
        if user_input is None:
            return self.async_show_form(
                step_id="announcement_delete",
                data_schema=probatio.Schema({}),
                description_placeholders={
                    "name": f"{number}: {self._announcement[announce.NAME]}"
                },
            )
        last = self.config_entry.options.get(CONF_LAST_NUMBER, 0)
        return self._save(
            {
                CONF_ANNOUNCEMENTS: [
                    {**a, announce.ITEMS: [i for i in a[announce.ITEMS] if i != number]}
                    if announce.ITEMS in a
                    else a
                    for a in self._announcements
                    if a[announce.ID] != number
                ],
                CONF_LAST_NUMBER: max(last, number),
            }
        )

    async def async_step_quiet_hours(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """When only the important ones are said."""
        if user_input is not None:
            hours = {"from": user_input["quiet_from"], "to": user_input["quiet_to"]}
            return self._save(
                {CONF_QUIET_HOURS: hours if user_input["quiet_on"] else None}
            )
        hours = self.config_entry.options.get(CONF_QUIET_HOURS)
        shown = hours or {"from": "22:00:00", "to": "07:00:00"}
        return self.async_show_form(
            step_id="quiet_hours",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        "quiet_on", default=bool(hours)
                    ): selector.BooleanSelector(),
                    probatio.Required(
                        "quiet_from", default=shown["from"]
                    ): selector.TimeSelector(),
                    probatio.Required(
                        "quiet_to", default=shown["to"]
                    ): selector.TimeSelector(),
                }
            ),
        )

    async def async_step_test(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Find out who would take a sentence. Nothing is switched."""
        result = ""
        if user_input is not None:
            sentence = user_input.get("sentence", "").strip()
            if not sentence:
                return await self.async_step_init()
            satellite_id = user_input.get("satellite")
            found = await async_examine(
                self.hass,
                self.config_entry,
                sentence,
                _device_of(self.hass, satellite_id),
                satellite_id,
            )
            result = f"**„{sentence}“**\n\n{found.text(self._texts)}"
        return self.async_show_form(
            step_id="test",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional("sentence"): selector.TextSelector(),
                        probatio.Optional("satellite"): _SATELLITE,
                    }
                ),
                user_input,
            ),
            description_placeholders={"result": result},
            last_step=False,
        )

    async def async_step_labels(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the labels for reading, for what happened, and to exclude."""
        entry = self.config_entry
        if user_input is not None:
            return self._save(
                {
                    key: user_input.get(key, [])
                    for key in (
                        CONF_READ_LABELS,
                        CONF_REPORT_LABELS,
                        CONF_NEVER_LABELS,
                    )
                }
            )
        labels = selector.LabelSelector(selector.LabelSelectorConfig(multiple=True))
        return self.async_show_form(
            step_id="labels",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional(CONF_READ_LABELS): labels,
                        probatio.Optional(CONF_REPORT_LABELS): labels,
                        probatio.Optional(CONF_NEVER_LABELS): labels,
                    }
                ),
                {
                    CONF_READ_LABELS: label_ids(entry, READ),
                    CONF_REPORT_LABELS: label_ids(entry, REPORT),
                    CONF_NEVER_LABELS: label_ids(entry, NEVER),
                },
            ),
        )

    async def async_step_exposure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what is exposed to Assist but had better not be."""
        if user_input is not None:
            for entity_id in user_input.get("withdraw", []):
                withdraw(self.hass, entity_id)
            return await self.async_step_init()
        texts = self._texts["exposure"]
        found = doubtful(self.hass, self.config_entry)
        options = []
        for entity_id, reason in found.items():
            state = self.hass.states.get(entity_id)
            name = state.name if state else entity_id
            options.append(
                selector.SelectOptionDict(
                    value=entity_id, label=f"{name} ({entity_id}): {texts[reason]}"
                )
            )
        schema: dict[Any, Any] = {}
        if options:
            excluded = [e for e, reason in found.items() if reason == EXCLUDED]
            schema[probatio.Optional("withdraw", default=excluded)] = (
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
            )
        return self.async_show_form(
            step_id="exposure",
            data_schema=probatio.Schema(schema),
            description_placeholders={
                "result": texts["found"].format(count=len(found))
                if found
                else texts["fine"]
            },
            last_step=False,
        )

    def _by_label(self, kind: str) -> str:
        """What a labelled device or area adds. It cannot be edited one by one."""
        found = sorted(inherited(self.hass, self.config_entry, kind))
        more = f" … (+{len(found) - 10})" if len(found) > 10 else ""
        return ", ".join(found[:10]) + more or self._texts["none"]

    async def async_step_readable(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit what may be read, however it got onto the list."""
        entry = self.config_entry
        if user_input is not None:
            selected = user_input.get(CONF_HOME_ENTITIES, [])
            # Whoever adds a value by hand has changed their mind
            declined = [
                entity_id
                for entity_id in user_input.get(CONF_DECLINED, [])
                if entity_id not in selected
            ]
            # First the labels: they may add one of their own to the options
            lists = {
                CONF_HOME_ENTITIES: replace_all(self.hass, entry, READ, selected),
                CONF_DECLINED: replace_all(self.hass, entry, NEVER, declined),
            }
            return self._save(
                {
                    **lists,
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
                    CONF_HOME_ENTITIES: listed(self.hass, entry, READ),
                    CONF_DECLINED: listed(self.hass, entry, NEVER),
                    CONF_SUGGEST: suggest_mode(entry.options),
                },
            ),
            description_placeholders={
                "reading": self._by_label(READ),
                "never": self._by_label(NEVER),
            },
        )

    async def async_step_styles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick an own style, or begin, import or export one."""
        own = own_styles(self.config_entry.options)
        if user_input is not None:
            picked = user_input["own_style"]
            self._imported = None
            if picked == _IMPORT:
                return await self.async_step_import_style()
            if picked == _EXPORT:
                return await self.async_step_export_style()
            self._style = picked if picked in own else None
            return await self.async_step_own_style()
        return self.async_show_form(
            step_id="styles",
            data_schema=probatio.Schema(
                {
                    probatio.Required("own_style", default=_NEW): _choice(
                        [_NEW, _IMPORT, _EXPORT, *own], "own_style"
                    )
                }
            ),
            last_step=False,
        )

    async def async_step_import_style(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read a style from a text or a file. It can be checked before it is saved."""
        errors: dict[str, str] = {}
        placeholders = {"text": ""}
        if user_input is not None:
            try:
                text = user_input.get("content") or ""
                if file_id := user_input.pop("file", None):
                    text = await self.hass.async_add_executor_job(
                        _read_upload, self.hass, file_id
                    )
                about, texts = style_from_text(text)
            except ResponseError as err:
                errors["base"] = err.key
                placeholders["text"] = err.text
            else:
                name = about.get("name")
                known = name in own_styles(self.config_entry.options)
                self._style = name if known else None
                self._imported = {
                    "name": name,
                    ABOUT: about.get("about"),
                    BASE: about.get("base", DEFAULT_STYLE),
                    SOUND: about.get("sound"),
                    "texts": to_text(texts),
                    "use": True,
                }
                return await self.async_step_own_style()
        return self.async_show_form(
            step_id="import_style",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional("file"): selector.FileSelector(
                            selector.FileSelectorConfig(accept=".yaml,.yml,.txt")
                        ),
                        probatio.Optional("content"): selector.TextSelector(
                            selector.TextSelectorConfig(multiline=True)
                        ),
                    }
                ),
                user_input,
            ),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    async def async_step_export_style(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick any style, also one that comes with the butler."""
        options = self.config_entry.options
        if user_input is None:
            return self.async_show_form(
                step_id="export_style",
                data_schema=probatio.Schema(
                    {
                        probatio.Required(
                            CONF_STYLE,
                            default=current_style(options, self._packs.values()),
                        ): _styles(options, self._pack)
                    }
                ),
                last_step=False,
            )
        style = user_input[CONF_STYLE]
        if (own := character(style, options, [self._pack])) is not None:
            text = style_to_text(
                style,
                own[BASE],
                own.get(SOUND, ""),
                own.get(TEXTS, {}),
                own.get(ABOUT, ""),
            )
        else:
            pack = self._pack
            # Its own name is taken
            name = f"{spoken_name(style, pack).capitalize()} 2"
            text = style_to_text(name, style, "", pack["styles"][style])
        return self.async_show_form(
            step_id="style_text",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(
                    {
                        probatio.Optional("content"): selector.TextSelector(
                            selector.TextSelectorConfig(multiline=True)
                        )
                    }
                ),
                {"content": text},
            ),
            last_step=False,
        )

    async def async_step_style_text(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Nothing in here is saved."""
        return await self.async_step_init()

    async def async_step_own_style(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Everything about an own style on one page."""
        options = self.config_entry.options
        own, before = own_styles(options), self._style
        errors: dict[str, str] = {}
        placeholders = {"text": "", "written": ""}
        if user_input is None:
            known = own.get(before or "", {})
            shown = {
                "name": before,
                ABOUT: known.get(ABOUT),
                BASE: known.get(BASE, DEFAULT_STYLE),
                SOUND: known.get(SOUND),
                "texts": to_text(known.get(TEXTS, {})),
                "use": before is None
                or before == current_style(options, self._packs.values()),
                **(self._imported or {}),
            }
        else:
            shown = user_input
            others = {k: v for k, v in own.items() if k != before}
            if user_input.get("remove"):
                changes: dict[str, Any] = {CONF_OWN_STYLES: others}
                if current_style(options, self._packs.values()) == before:
                    changes[CONF_STYLE] = base_of(options, self._packs.values())
                return self._save(changes)
            name = " ".join(user_input["name"].split())
            text = (user_input.get("texts") or "").strip()
            writer = user_input.pop("ai_task", None)
            try:
                if not usable_name(name, options, self._packs, before):
                    errors["name"] = "invalid_name"
                elif writer:
                    draft, errors = await self._async_write(
                        writer, user_input.get(SOUND) or name
                    )
                    if draft:
                        shown = {**user_input, "texts": to_text(draft)}
                        placeholders["written"] = self._texts["style_written"]
                else:
                    style = {
                        ABOUT: " ".join(user_input.get(ABOUT, "").split()),
                        BASE: user_input[BASE],
                        SOUND: user_input.get(SOUND, ""),
                        TEXTS: from_text(text) if text else {},
                    }
                    changes = {CONF_OWN_STYLES: {**others, name: style}}
                    if user_input["use"]:
                        changes[CONF_STYLE] = name
                        if (
                            now := current_style(options, self._packs.values())
                        ) in STYLES:
                            changes[CONF_USUAL_STYLE] = now
                    elif current_style(options, self._packs.values()) == before:
                        changes[CONF_STYLE] = user_input[BASE]
                    return self._save(changes)
            except ResponseError as err:
                errors["texts"] = err.key
                placeholders["text"] = err.text
        multiline = selector.TextSelector(selector.TextSelectorConfig(multiline=True))
        fields: dict[Any, Any] = {
            probatio.Required("name"): selector.TextSelector(),
            probatio.Optional(ABOUT): selector.TextSelector(),
            probatio.Optional(SOUND): multiline,
            probatio.Required(BASE, default=DEFAULT_STYLE): _choice(STYLES, CONF_STYLE),
        }
        if self._can_generate:
            fields[probatio.Optional("ai_task")] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain="ai_task")
            )
        fields[probatio.Optional("texts")] = multiline
        fields[probatio.Required("use", default=True)] = selector.BooleanSelector()
        if before:
            fields[probatio.Required("remove", default=False)] = (
                selector.BooleanSelector()
            )
        return self.async_show_form(
            step_id="own_style",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(fields),
                {k: v for k, v in shown.items() if v is not None},
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def _async_write(
        self, ai_task: str, wish: str
    ) -> tuple[dict[str, list[str]], dict[str, str]]:
        """Have an AI write responses. Returns them, or what went wrong."""
        data = ai_task_data(self._packs, self._language, wish)
        try:
            async with asyncio.timeout(AI_TIMEOUT):
                result = await self.hass.services.async_call(
                    "ai_task",
                    "generate_data",
                    {**data, "entity_id": ai_task},
                    blocking=True,
                    return_response=True,
                )
        except TimeoutError:
            return {}, {"base": "ai_timeout"}
        except (HomeAssistantError, probatio.Invalid) as err:
            _LOGGER.warning("Could not have responses written: %s", err)
            return {}, {"base": "ai_failed"}
        draft, self._dropped = usable((result or {}).get("data"))
        return draft, {} if draft else {"base": "ai_failed"}

    async def async_step_responses(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a group of occasions."""
        return self.async_show_menu(
            step_id="responses",
            menu_options=[
                *OCCASIONS,
                *(["write"] if self._can_generate else []),
                "import",
                "export",
                "back",
            ],
        )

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

    async def async_step_remarks(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """What may follow a confirmation."""
        return await self._async_step_group("remarks", user_input)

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
            self._draft, errors = await self._async_write(
                user_input["ai_task"], user_input["wish"]
            )
            if self._draft:
                return await self.async_step_review()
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
