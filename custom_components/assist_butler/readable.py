"""What may be read or switched, and what is worth asking for.

Nothing here leaves the home: whatever is not available yet is searched locally.
Switching can only be allowed by voice if that was turned on in the options.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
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
from homeassistant.helpers import label_registry as lr

from .chatter import normalize
from .const import (
    CONF_DECLINED,
    CONF_HOME_ENTITIES,
    CONF_SUGGEST,
    DATA_LABEL,
    LABEL_NAME,
    SUGGEST_OFF,
    SUGGEST_READING,
)

if TYPE_CHECKING:
    from . import ButlerConfigEntry

# More than two cannot be told apart by ear
MAX_SUGGESTIONS = 2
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
_SENSITIVE_COVERS = {"door", "garage", "gate"}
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


def labelled(hass: HomeAssistant, entry: ButlerConfigEntry) -> list[str]:
    """Entities with our label. It can be added and removed anywhere."""
    if (label_id := entry.data.get(DATA_LABEL)) is None:
        return []
    return sorted(
        entity.entity_id
        for entity in er.async_entries_for_label(er.async_get(hass), label_id)
    )


def readable(hass: HomeAssistant, entry: ButlerConfigEntry) -> list[str]:
    """Everything that may be read besides what is exposed to Assist."""
    listed = entry.options.get(CONF_HOME_ENTITIES, [])
    return list(dict.fromkeys([*listed, *labelled(hass, entry)]))


def _label(hass: HomeAssistant, entry: ButlerConfigEntry) -> str:
    """Return the id of our label, and create it when it is needed first."""
    labels = lr.async_get(hass)
    label_id = entry.data.get(DATA_LABEL)
    if label_id and labels.async_get_label(label_id):
        return label_id
    label = labels.async_get_label_by_name(LABEL_NAME) or labels.async_create(
        LABEL_NAME, icon="mdi:ear-hearing"
    )
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, DATA_LABEL: label.label_id}
    )
    return label.label_id


def allow(
    hass: HomeAssistant, entry: ButlerConfigEntry, entity_ids: Iterable[str]
) -> None:
    """Allow reading. By label where possible, so that it shows in the lists."""
    registry = er.async_get(hass)
    listed = []
    for entity_id in entity_ids:
        if entity := registry.async_get(entity_id):
            registry.async_update_entity(
                entity_id, labels={*entity.labels, _label(hass, entry)}
            )
        else:
            listed.append(entity_id)
    if listed:
        _remember(hass, entry, CONF_HOME_ENTITIES, listed)


def decline(
    hass: HomeAssistant, entry: ButlerConfigEntry, entity_ids: Iterable[str]
) -> None:
    """Do not suggest these again."""
    _remember(hass, entry, CONF_DECLINED, entity_ids)


def _remember(
    hass: HomeAssistant, entry: ButlerConfigEntry, key: str, entity_ids: Iterable[str]
) -> None:
    known = entry.options.get(key, [])
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.options, key: list(dict.fromkeys([*known, *entity_ids]))},
    )


def split(
    hass: HomeAssistant, entry: ButlerConfigEntry, selected: Iterable[str]
) -> list[str]:
    """Take the label off whatever was removed. Returns what has no label."""
    selected = list(selected)
    registry = er.async_get(hass)
    marked = labelled(hass, entry)
    for entity_id in marked:
        if entity_id not in selected and (entity := registry.async_get(entity_id)):
            registry.async_update_entity(
                entity_id, labels=entity.labels - {entry.data[DATA_LABEL]}
            )
    return [entity_id for entity_id in selected if entity_id not in marked]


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
    declined = set(entry.options.get(CONF_DECLINED, []))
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
        if (
            state.domain not in _SUGGESTED
            or state.entity_id in declined
            or state.attributes.get("device_class") in _SENSITIVE
            or (entity and (entity.hidden_by or entity.entity_category))
        ):
            continue
        name = " ".join(state.name.replace("_", " ").split())
        score = sum(word in name.lower() for word in words)
        # A quantity and a place say enough, otherwise the name has to
        if score >= (0 if measure and areas else 1 if measure else 2):
            found.append((-score, name, Suggestion(state.entity_id, name)))
    found.sort(key=lambda item: item[:2])
    # Only what fits best, the others are a guess
    found = [item for item in found if item[0] == found[0][0]]
    if not areas and len(found) > MAX_SUGGESTIONS:
        # Just as likely as many others: nobody wants to hear guesses
        return []
    return [item[2] for item in found[:MAX_SUGGESTIONS]]


def expose(hass: HomeAssistant, entity_id: str) -> None:
    """Allow switching, the same way as under Voice assistants > Expose."""
    async_expose_entity(hass, "conversation", entity_id, True)


def _secures(
    hass: HomeAssistant, state: State, entity: er.RegistryEntry | None
) -> bool:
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
                other.domain == "cover" and kind in _SENSITIVE_COVERS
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
        and state.attributes.get("device_class") not in _SENSITIVE_COVERS
        and not (entity and (entity.hidden_by or entity.entity_category))
        and state.entity_id not in entry.options.get(CONF_DECLINED, [])
        and not _secures(hass, state, entity)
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


def mentioned(hass: HomeAssistant, text: str) -> str | None:
    """The name of an exposed device in a sentence of a few words.

    The longest one counts: "desk lamp" is not about the "desk".
    """
    words = normalize(text)
    if not 0 < len(words.split()) <= _FEW_WORDS:
        return None
    registry = er.async_get(hass)
    found: set[str] = set()
    for state in hass.states.async_all(_SWITCHABLE):
        if not async_should_expose(hass, "conversation", state.entity_id):
            continue
        entity = registry.async_get(state.entity_id)
        if _secures(hass, state, entity):
            continue
        aliases = [a for a in entity.aliases if isinstance(a, str)] if entity else []
        found |= {
            name
            for name in (state.name, *aliases)
            if normalize(name) and f" {normalize(name)} " in f" {words} "
        }
    return max(sorted(found), key=len) if found else None


def not_exposed(
    hass: HomeAssistant, command: str, domains: Mapping[str, list[str]]
) -> Suggestion | None:
    """The only device a command could have meant, if it is not exposed."""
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
        and state.attributes.get("device_class") not in _SENSITIVE_COVERS
        and not async_should_expose(hass, "conversation", state.entity_id)
    ]
    return found[0] if len(found) == 1 else None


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
