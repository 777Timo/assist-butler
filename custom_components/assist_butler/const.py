"""Constants for Assist Butler."""

from typing import Final

DOMAIN: Final = "assist_butler"

CONF_STYLE: Final = "style"
# Another one for somebody who types, by person entity
CONF_PERSON_STYLES: Final = "person_styles"
# How often they are called by their name, in percent
CONF_NAME_SHARE: Final = "name_share"
DEFAULT_NAME_SHARE: Final = 10
# In percent: how often a remark or a question follows a confirmation
CONF_REMARKS: Final = "remarks_share"
DEFAULT_REMARKS: Final = 50
# New remarks at night, and who writes them
CONF_FRESH: Final = "fresh"
CONF_FRESH_AI: Final = "fresh_ai"
CONF_ASK_MORE: Final = "ask_more_share"
DEFAULT_ASK_MORE: Final = 0
# By name: what it builds on, how it sounds, and its texts
CONF_OWN_STYLES: Final = "own_styles"
# The last one that comes with the butler, for "talk normally"
CONF_USUAL_STYLE: Final = "usual_style"
CONF_ASSISTANTS: Final = "assistants"
CONF_FALLBACK_AGENT: Final = "fallback_agent"
CONF_AGENT_NAMES: Final = "agent_names"
CONF_INTERPRETER: Final = "interpreter"
CONF_EXTRA_COMMANDS: Final = "extra_commands"
CONF_HINTS: Final = "hints"
CONF_HOME_AI: Final = "home_ai"
CONF_HOME_AI_FIRST: Final = "home_ai_first"
CONF_HOME_ENTITIES: Final = "home_entities"
CONF_SUGGEST: Final = "suggest"
CONF_DECLINED: Final = "declined"
CONF_READ_LABELS: Final = "read_labels"
CONF_NEVER_LABELS: Final = "never_labels"
CONF_REPORT_LABELS: Final = "report_labels"
CONF_UNRECOGNIZED: Final = "unrecognized"
# Ask for a tip, and whether a doubtful answer was right
CONF_ASK_ADVICE: Final = "ask_advice"
DEFAULT_ASK_ADVICE: Final = True
CONF_THINK_ALOUD: Final = "think_aloud"
CONF_LEARN: Final = "learn"
CONF_KEEP_MISSED: Final = "keep_missed"
CONF_MUSIC_PLAYERS: Final = "music_players"
CONF_STATIONS: Final = "stations"
CONF_CLIMATE_DEVICES: Final = "climate_devices"
# By voice satellite: what plays music, and what is turned down meanwhile
CONF_VOICES: Final = "voices"
# Who is speaking: the speech-to-text behind it, and who lives here
CONF_RECOGNIZE: Final = "recognize"
CONF_SPEECH_ENGINE: Final = "speech_engine"
CONF_LOW_VOICES: Final = "low_voices"
CONF_HIGH_VOICES: Final = "high_voices"
VOICE_PLAY: Final = "play"
VOICE_QUIET: Final = "quiet"
CONF_PHRASES: Final = "phrases"
CONF_QUIETER: Final = "quieter"
CONF_DAYLIGHT: Final = "offer_daylight"
CONF_ANNOUNCEMENTS: Final = "announcements"
# The last number that was given away. They are never used twice
CONF_LAST_NUMBER: Final = "last_announcement"
CONF_QUIET_HOURS: Final = "quiet_hours"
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
DATA_REPORT_LABEL: Final = "report_label"
LABEL_NAME: Final = "Assist Butler"
LABEL_NEVER_NAME: Final = "Assist Butler: never"
# Only for "Did anything happen?", so that dozens of them do not get in the way
LABEL_REPORT_NAME: Final = "Assist Butler: report"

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
        "light_already_on": ("area", "name"),
        "light_already_off": ("area", "name"),
    },
    "covers": {
        "cover_open": ("area", "name"),
        "cover_close": ("area", "name"),
        "cover_position": ("area", "name", "position"),
        "already_open": ("area", "name"),
        "already_closed": ("area", "name"),
    },
    "devices": {
        "device_on": ("area", "name"),
        "device_off": ("area", "name"),
        "scene_on": ("name",),
        "climate_temperature": ("area", "name", "temperature"),
        "climate_range": ("min", "max"),
        "already_on": ("area", "name"),
        "already_off": ("area", "name"),
        "already_set": ("area", "name"),
    },
    "media": {
        "media_next": (),
        "media_previous": (),
        "media_pause": (),
        "media_resume": (),
        "volume": (),
        "volume_up": (),
        "volume_down": (),
        "volume_max": (),
        "volume_min": (),
        "music_play": ("title",),
        "music_stop": (),
        "music_nothing": (),
        "music_running": (),
        "music_not_found": ("title",),
    },
    # What may follow a confirmation
    "remarks": {
        "remark_light_on": (),
        "remark_light_off": (),
        "remark_light": (),
        "remark_cover_open": (),
        "remark_cover_close": (),
        "remark_device_on": (),
        "remark_device_off": (),
        "remark_climate": (),
        "remark_music": (),
        "remark": (),
        "ask_more": (),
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
        "ask_room": (),
        "ask_which": ("names",),
        "ask_which_many": (),
        "ask_turn_on": ("name",),
        "ask_other": ("name", "other"),
        "ask_meant": ("sentence",),
        "ask_open": ("name",),
        "cannot_dim": ("name",),
        "nothing_on": (),
        "not_understood": (),
        "ask_again": (),
        "forgotten": (),
        "phrase_done": (),
        "style_changed": ("name",),
        "style_list": ("styles",),
        "style_unknown": ("name", "styles"),
        "thinking_home": (),
        "thinking_agent": (),
    },
}
# The remarks for a confirmation. "remark" fits all of them
REMARKS: Final = {
    "light_on": "remark_light_on",
    "light_all_on": "remark_light_on",
    "light_off": "remark_light_off",
    "light_all_off": "remark_light_off",
    "light_brightness": "remark_light",
    "light_color": "remark_light",
    "cover_open": "remark_cover_open",
    "cover_close": "remark_cover_close",
    "cover_position": "remark",
    "device_on": "remark_device_on",
    "device_off": "remark_device_off",
    "scene_on": "remark",
    "climate_temperature": "remark_climate",
    "media_next": "remark",
    "media_previous": "remark",
    "media_pause": "remark",
    "media_resume": "remark",
    "music_play": "remark_music",
    "music_stop": "remark",
    "timer_cancel": "remark",
    "timer_pause": "remark",
    "timer_resume": "remark",
    "list_add": "remark",
}
# Nobody wants to be asked something while the music begins to play
NO_QUESTION: Final = {
    "media_next",
    "media_previous",
    "media_resume",
    "music_play",
}
PLACEHOLDERS: Final = {
    occasion: placeholders
    for group in OCCASIONS.values()
    for occasion, placeholders in group.items()
}
