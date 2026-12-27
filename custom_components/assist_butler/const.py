"""Constants for Assist Butler."""

from typing import Final

DOMAIN: Final = "assist_butler"

CONF_STYLE: Final = "style"
CONF_ASSISTANTS: Final = "assistants"
CONF_FALLBACK_AGENT: Final = "fallback_agent"
CONF_AGENT_NAMES: Final = "agent_names"
CONF_INTERPRETER: Final = "interpreter"
CONF_EXTRA_COMMANDS: Final = "extra_commands"
CONF_HINTS: Final = "hints"
CONF_HOME_AI: Final = "home_ai"
CONF_HOME_ENTITIES: Final = "home_entities"
CONF_SUGGEST: Final = "suggest"
CONF_DECLINED: Final = "declined"
CONF_READ_LABELS: Final = "read_labels"
CONF_NEVER_LABELS: Final = "never_labels"
CONF_UNRECOGNIZED: Final = "unrecognized"
CONF_THINK_ALOUD: Final = "think_aloud"
CONF_LEARN: Final = "learn"
CONF_KEEP_MISSED: Final = "keep_missed"
CONF_PHRASES: Final = "phrases"
CONF_QUIETER: Final = "quieter"
CONF_QUIET_PLAYERS: Final = "quiet_players"
CONF_QUIET_LEVELS: Final = "quiet_levels"
CONF_FILTER: Final = "filter"
CONF_EXTRA_FILLERS: Final = "extra_fillers"
CONF_MAX_WORDS: Final = "max_words"
CONF_RESPONSES: Final = "responses"
# Original settings of the assistants we changed, so they can be put back
DATA_ORIGINALS: Final = "originals"
# Our own labels, unless the user picked others: may be read, and hands off
DATA_LABEL: Final = "label"
DATA_NEVER_LABEL: Final = "never_label"
LABEL_NAME: Final = "Assist Butler"
LABEL_NEVER_NAME: Final = "Assist Butler: never"

SUGGEST_OFF: Final = "off"
SUGGEST_READING: Final = "reading"
SUGGEST_SWITCHING: Final = "switching"
SUGGEST_MODES: Final = [SUGGEST_OFF, SUGGEST_READING, SUGGEST_SWITCHING]

STYLES: Final = ["neutral", "casual", "butler"]
DEFAULT_STYLE: Final = "casual"

UNRECOGNIZED_SILENT: Final = "silent"
UNRECOGNIZED_REPLY: Final = "reply"
UNRECOGNIZED_MODES: Final = [UNRECOGNIZED_SILENT, UNRECOGNIZED_REPLY]

FILTER_OFF: Final = "off"
FILTER_NORMAL: Final = "normal"
FILTER_STRICT: Final = "strict"
FILTER_MODES: Final = [FILTER_OFF, FILTER_NORMAL, FILTER_STRICT]

DEFAULT_MAX_WORDS: Final = 30
# Percent
DEFAULT_QUIET_LEVEL: Final = 5
# As many as one sentence may turn into, e.g. one for each room
MAX_COMMANDS: Final = 20
FALLBACK_LANGUAGE: Final = "en"

# A response consisting only of this means: do it, but say nothing
SILENT_MARK: Final = "-"

# Occasions by group: occasion -> placeholders that can be used in its responses.
# Groups are the pages of the response editor.
OCCASIONS: Final[dict[str, dict[str, tuple[str, ...]]]] = {
    "lights": {
        "light_on": ("area", "name"),
        "light_off": ("area", "name"),
        "light_all_on": (),
        "light_all_off": (),
        "light_brightness": ("area", "name", "brightness"),
        "light_color": ("area", "name"),
    },
    "covers": {
        "cover_open": ("area", "name"),
        "cover_close": ("area", "name"),
        "cover_position": ("area", "name", "position"),
    },
    "devices": {
        "device_on": ("area", "name"),
        "device_off": ("area", "name"),
        "scene_on": ("name",),
        "climate_temperature": ("area", "name", "temperature"),
    },
    "media": {
        "media_next": (),
        "media_previous": (),
        "media_pause": (),
        "media_resume": (),
        "volume": (),
    },
    "other": {
        "timer_cancel": (),
        "timer_pause": (),
        "timer_resume": (),
        "list_add": ("item",),
        "partly_failed": (),
        "failed": (),
        "not_available": (),
        "not_exposed": ("name",),
        "not_possible": (),
        "no_answer": (),
        "offer_agent": (),
        "offer_reading": ("name",),
        "offer_reading_choice": ("name", "other"),
        "offer_switching": ("name",),
        "ask_what": ("name",),
        "not_understood": (),
        "ask_again": (),
        "forgotten": (),
        "phrase_done": (),
        "thinking_home": (),
        "thinking_agent": (),
    },
}
PLACEHOLDERS: Final = {
    occasion: placeholders
    for group in OCCASIONS.values()
    for occasion, placeholders in group.items()
}
