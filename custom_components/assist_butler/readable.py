"""What may be read or switched, and what is worth asking for.

Nothing here leaves the home: whatever is not available yet is searched locally.
Switching can only be allowed by voice if that was turned on in the options.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
import re
from typing import TYPE_CHECKING, Any

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import (
    async_expose_entity,
    async_should_expose,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .chatter import normalize
from .const import CONF_SUGGEST, SUGGEST_OFF, SUGGEST_READING
from .labels import never, readable

if TYPE_CHECKING:
    from . import ButlerConfigEntry

# More than two cannot be told apart by ear
MAX_SUGGESTIONS = 2
# Out of so many the two with the shortest names may be offered, if all of them have
# several words of the question
_MANY = 6
# What says nothing about the home
SKIPPED = {
    "assist_satellite",
    "automation",
    "button",
    "conversation",
    "event",
    "image",
    "input_button",
    "scene",
    "script",
    "stt",
    "tts",
    "wake_word",
}
_SUGGESTED = {"sensor", "binary_sensor"}
# Whether somebody is in, or a door is open, is not for everyone to unlock
_SENSITIVE = {
    "door",
    "garage_door",
    "lock",
    "motion",
    "occupancy",
    "opening",
    "presence",
    "safety",
    "tamper",
}
SENSITIVE_COVERS = {"door", "garage", "gate"}
# What may be offered for switching. Never locks, alarms, valves or scripts.
# With more, it is probably a conversation about the device
_FEW_WORDS = 4

_SWITCHABLE = {
    "climate",
    "cover",
    "fan",
    "humidifier",
    "light",
    "media_player",
    "switch",
}
# A gate opener is often a mere switch, so its name has to tell. Rather one lamp
# too many than a gate. In German "Motor" and "Ventilator" are not.
_SECURES = re.compile(
    r"""\btor|(?<!mo|la|ra|ca|ak)tor(e|en|s)?\b|t(ü|ue)r|schlo(ss|ß)|schlöss|alarm|siren|scharf
    |door|gate|\block|(?<!c)lock\b|\bdeur|deur\b|poort|\bslot
    |\bporte\b|portail|serrure|puerta|port[oó]n\b|cerradura|\bporta\b|cancello|serratura
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Commands for a single device. Questions are none of them.
_ACTIONS = {
    "HassClimateSetFanMode",
    "HassClimateSetTemperature",
    "HassFanSetSpeed",
    "HassLightSet",
    "HassSetPosition",
    "HassSetVolume",
    "HassTurnOff",
    "HassTurnOn",
}
# Quantities an AI may name. Those of binary sensors are too vague for that.
MEASURES = [
    "aqi",
    "battery",
    "carbon_dioxide",
    "carbon_monoxide",
    "distance",
    "duration",
    "energy",
    "gas",
    "humidity",
    "illuminance",
    "moisture",
    "monetary",
    "pm10",
    "pm25",
    "power",
    "precipitation",
    "pressure",
    "speed",
    "temperature",
    "volatile_organic_compounds",
    "volume",
    "water",
    "weight",
    "wind_speed",
]
_WORD = re.compile(r"[^\W\d_]{4,}")
# Three letters are enough for "Tor"
WORD = re.compile(r"[^\W\d_]{3,}")


@dataclass(slots=True, frozen=True)
class Suggestion:
    """Something that exists but may not be read or switched yet."""

    entity_id: str
    name: str


def suggest_mode(options: Mapping[str, Any]) -> str:
    """What may be suggested. Until 0.4.2 this was only on or off."""
    mode = options.get(CONF_SUGGEST, SUGGEST_READING)
    if isinstance(mode, bool):
        return SUGGEST_READING if mode else SUGGEST_OFF
    return mode


def area_of(hass: HomeAssistant, entity: er.RegistryEntry | None) -> str | None:
    """Id of the area of an entity, or else of its device."""
    if entity is None or entity.area_id or entity.device_id is None:
        return entity.area_id if entity else None
    device = dr.async_get(hass).async_get(entity.device_id)
    return device.area_id if device else None


def areas_in(hass: HomeAssistant, text: str) -> set[str]:
    """Ids of the areas mentioned in a text. The longest names win."""
    text = text.lower()
    names = sorted(
        (
            (name.lower(), area.id)
            for area in ar.async_get(hass).async_list_areas()
            for name in (area.name, *area.aliases)
        ),
        key=lambda item: -len(item[0]),
    )
    found = set()
    for name, area_id in names:
        text, count = re.subn(rf"\b{re.escape(name)}\b", " ", text)
        if count:
            found.add(area_id)
    return found


def names_of_areas(hass: HomeAssistant) -> list[str]:
    """All names of areas in lower case, the longest first."""
    return sorted(
        {
            name.lower()
            for area in ar.async_get(hass).async_list_areas()
            for name in (area.name, *area.aliases)
        },
        key=lambda name: (-len(name), name),
    )


def content(hass: HomeAssistant, sentence: str, texts: Mapping[str, Any]) -> list[str]:
    """The words that say what a sentence is about. Not the rooms."""
    rest = sentence.lower()
    for name in names_of_areas(hass):
        rest = re.sub(rf"\b{re.escape(name)}\b", " ", rest)
    fillers = {*texts["fillers"]}
    return [w for w in dict.fromkeys(WORD.findall(rest)) if w not in fillers]


def may_read(hass: HomeAssistant, state: State, allowed: Collection[str]) -> bool:
    """Whether a value can be used for an answer."""
    return state.entity_id in allowed or (
        state.domain not in SKIPPED
        and async_should_expose(hass, "conversation", state.entity_id)
    )


def may_suggest(
    state: State, entity: er.RegistryEntry | None, declined: Collection[str]
) -> bool:
    """Whether reading a value may be offered."""
    return not (
        state.domain not in _SUGGESTED
        or state.entity_id in declined
        or state.attributes.get("device_class") in _SENSITIVE
        or (entity and (entity.hidden_by or entity.entity_category))
    )


def _measures(state: State, measure: str) -> bool:
    """Whether a value is of this kind. A thermostat has a temperature, too."""
    return state.attributes.get("device_class") == measure or (
        measure == "temperature" and state.domain in ("climate", "weather")
    )


def suggest(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    question: str,
    measure: str | None,
    *,
    unless_known: bool,
) -> list[Suggestion]:
    """Values that would answer a question if they could be read.

    With unless_known only if there is nothing of that kind to read yet.
    """
    if unless_known and not measure:
        return []
    registry = er.async_get(hass)
    areas = areas_in(hass, question)
    allowed = set(readable(hass, entry))
    declined = never(hass, entry)
    words = {word.lower() for word in _WORD.findall(question)}
    found: list[tuple[int, str, Suggestion]] = []
    for state in hass.states.async_all():
        entity = registry.async_get(state.entity_id)
        if areas and area_of(hass, entity) not in areas:
            continue
        if measure and not _measures(state, measure):
            continue
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            continue
        if state.entity_id in allowed or async_should_expose(
            hass, "conversation", state.entity_id
        ):
            if unless_known:
                return []
            continue
        if not may_suggest(state, entity, declined):
            continue
        name = spoken_name(state)
        score = sum(word in name.lower() for word in words)
        # A quantity and a place say enough, otherwise the name has to
        if score >= (0 if measure and areas else 1 if measure else 2):
            found.append((-score, name, Suggestion(state.entity_id, name)))
    found.sort(key=lambda item: (item[0], len(item[1].split()), item[1]))
    # Only what fits best, the others are a guess
    found = [item for item in found if item[0] == found[0][0]]
    clear = found and found[0][0] <= -2 and len(found) <= _MANY
    if not areas and len(found) > MAX_SUGGESTIONS and not clear:
        # Just as likely as many others: nobody wants to hear guesses
        return []
    return [item[2] for item in found[:MAX_SUGGESTIONS]]


def spoken_name(state: State) -> str:
    """Its name without what is there twice: "Level tank tank percent"."""
    name = " ".join(state.name.replace("_", " ").split())
    return re.sub(r"\b(\w+)(?: \1\b)+", r"\1", name, flags=re.IGNORECASE)


def by_id(hass: HomeAssistant, entry: ButlerConfigEntry, text: str) -> list[Suggestion]:
    """What somebody names by its id, as shown in the settings of Home Assistant."""
    declined, registry = never(hass, entry), er.async_get(hass)
    return [
        Suggestion(state.entity_id, spoken_name(state))
        for entity_id in dict.fromkeys(re.findall(r"\b[a-z_]+\.\w+", text.lower()))
        if (state := hass.states.get(entity_id))
        and may_suggest(state, registry.async_get(entity_id), declined)
    ]


def expose(hass: HomeAssistant, entity_id: str) -> None:
    """Allow switching, the same way as under Voice assistants > Expose."""
    async_expose_entity(hass, "conversation", entity_id, True)


def secures(hass: HomeAssistant, state: State, entity: er.RegistryEntry | None) -> bool:
    """Whether this seems to have to do with a gate, a lock or an alarm."""
    names = [state.entity_id, state.name]
    if entity:
        names += [entity.original_name or "", *map(str, entity.aliases)]
    if entity and entity.device_id:
        if device := dr.async_get(hass).async_get(entity.device_id):
            names += [device.name or "", device.name_by_user or ""]
        for other in er.async_entries_for_device(er.async_get(hass), entity.device_id):
            kind = other.device_class or other.original_device_class
            if other.domain in ("lock", "alarm_control_panel") or (
                other.domain == "cover" and kind in SENSITIVE_COVERS
            ):
                return True
    return any(_SECURES.search(re.sub(r"[\W\d_]+", " ", name)) for name in names)


def may_offer(
    hass: HomeAssistant, entry: ButlerConfigEntry, suggestion: Suggestion
) -> bool:
    """Whether switching this may be offered."""
    state = hass.states.get(suggestion.entity_id)
    entity = er.async_get(hass).async_get(suggestion.entity_id)
    return (
        state is not None
        and state.domain in _SWITCHABLE
        and state.state != STATE_UNAVAILABLE
        and state.attributes.get("device_class") not in SENSITIVE_COVERS
        and not (entity and (entity.hidden_by or entity.entity_category))
        and state.entity_id not in never(hass, entry)
        and not secures(hass, state, entity)
        and not async_should_expose(hass, "conversation", state.entity_id)
    )


async def async_named_device(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    user_input: conversation.ConversationInput,
) -> Suggestion | None:
    """The device a command names, if it only needs to be exposed.

    Home Assistant itself also looks at the names of what is not exposed, but
    only to explain what went wrong. That way it works in every language.
    """
    agent = conversation.get_agent_manager(hass).default_agent
    recognize = getattr(agent, "async_recognize_intents", None)
    if recognize is None:
        return None
    # With a space, as it remembers that the exposed names led nowhere and would
    # skip this step
    results = await recognize(replace(user_input, text=f"{user_input.text} "))
    names = {
        str(name.value).lower()
        for result in results
        if result.intent.name in _ACTIONS
        and not result.unmatched_entities
        and (name := result.entities.get("name"))
        and not name.is_wildcard
    }
    if not names:
        return None
    registry = er.async_get(hass)
    found = []
    for state in hass.states.async_all(_SWITCHABLE):
        entity = registry.async_get(state.entity_id)
        aliases = [a for a in entity.aliases if isinstance(a, str)] if entity else []
        if names.isdisjoint(name.lower() for name in (state.name, *aliases)):
            continue
        suggestion = Suggestion(state.entity_id, state.name)
        if may_offer(hass, entry, suggestion):
            found.append(suggestion)
    return found[0] if len(found) == 1 else None


def mentioned(
    hass: HomeAssistant, text: str, excluded: Collection[str] = ()
) -> str | None:
    """The name of an exposed device in a sentence of a few words.

    The longest one counts: "desk lamp" is not about the "desk".
    """
    words = normalize(text)
    if not 0 < len(words.split()) <= _FEW_WORDS:
        return None
    registry = er.async_get(hass)
    found: set[str] = set()
    for state in hass.states.async_all(_SWITCHABLE):
        if state.entity_id in excluded or not async_should_expose(
            hass, "conversation", state.entity_id
        ):
            continue
        entity = registry.async_get(state.entity_id)
        if secures(hass, state, entity):
            continue
        aliases = [a for a in entity.aliases if isinstance(a, str)] if entity else []
        found |= {
            name
            for name in (state.name, *aliases)
            if normalize(name) and f" {normalize(name)} " in f" {words} "
        }
    return max(sorted(found), key=len) if found else None


def not_exposed(
    hass: HomeAssistant,
    command: str,
    domains: Mapping[str, list[str]],
    declined: Iterable[str] = (),
) -> Suggestion | None:
    """The only device a command could have meant, if it is not exposed.

    What must not be offered only counts if there is nothing else: the car in the
    garage has a heating, too.
    """
    text = command.lower()
    wanted = {d for d, words in domains.items() if any(word in text for word in words)}
    areas = areas_in(hass, command)
    registry = er.async_get(hass)
    found = [
        Suggestion(state.entity_id, state.name)
        for state in hass.states.async_all(wanted)
        if wanted
        and areas
        and area_of(hass, entity := registry.async_get(state.entity_id)) in areas
        and entity
        and not entity.hidden_by
        and state.attributes.get("device_class") not in SENSITIVE_COVERS
        and not async_should_expose(hass, "conversation", state.entity_id)
    ]
    declined = set(declined)
    found = [s for s in found if s.entity_id not in declined] or found
    return found[0] if len(found) == 1 else None


def fits_all(
    hass: HomeAssistant,
    answer: str,
    suggestions: list[Suggestion],
    texts: Mapping[str, Any],
) -> bool:
    """Whether an answer names all of them alike: "The fireplace"."""
    words = content(hass, answer, texts)
    return (
        len(suggestions) > 1
        and bool(words)
        and all(word in s.name.lower() for s in suggestions for word in words)
    )


def chosen(
    answer: str, suggestions: list[Suggestion], pack: Mapping[str, Any]
) -> list[Suggestion]:
    """Which of the suggestions was picked: by number or by name."""
    words = set(re.findall(r"\w+", answer.lower()))
    if words & set(pack["both"]):
        return suggestions
    for index, key in enumerate(("first", "second")):
        if words & set(pack[key]) and index < len(suggestions):
            return [suggestions[index]]
    named = [
        suggestion
        for suggestion in suggestions
        if any(
            word in suggestion.name.lower()
            and sum(word in other.name.lower() for other in suggestions) == 1
            for word in words
            if len(word) > 3
        )
    ]
    return named if len(named) == 1 else []
