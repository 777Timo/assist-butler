"""Which values may be read, and which ones are worth asking for.

Nothing here leaves the home: values that are not available yet are searched
locally. Only reading can be allowed by voice, never switching.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from .const import CONF_DECLINED, CONF_HOME_ENTITIES, DATA_LABEL, LABEL_NAME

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
    """A value that exists but may not be read yet."""

    entity_id: str
    name: str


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


def not_exposed(
    hass: HomeAssistant, command: str, domains: Mapping[str, list[str]]
) -> str | None:
    """Name of the only device a command could have meant, if not exposed."""
    text = command.lower()
    wanted = {d for d, words in domains.items() if any(word in text for word in words)}
    areas = areas_in(hass, command)
    registry = er.async_get(hass)
    names = [
        state.name
        for state in hass.states.async_all(wanted)
        if wanted
        and areas
        and area_of(hass, entity := registry.async_get(state.entity_id)) in areas
        and entity
        and not entity.hidden_by
        and state.attributes.get("device_class") not in _SENSITIVE_COVERS
        and not async_should_expose(hass, "conversation", state.entity_id)
    ]
    return names[0] if len(names) == 1 else None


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
