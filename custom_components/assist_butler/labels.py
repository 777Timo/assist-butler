"""Which labels decide what the butler may read, and what it leaves alone.

The lists in the options only hold entities that cannot have a label.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from .const import (
    CONF_DECLINED,
    CONF_HOME_ENTITIES,
    CONF_NEVER_LABELS,
    CONF_READ_LABELS,
    CONF_REPORT_LABELS,
    DATA_LABEL,
    DATA_NEVER_LABEL,
    DATA_REPORT_LABEL,
    LABEL_NAME,
    LABEL_NEVER_NAME,
    LABEL_REPORT_NAME,
)

if TYPE_CHECKING:
    from . import ButlerConfigEntry

READ = "read"
NEVER = "never"
REPORT = "report"
# Option with the labels, our own label, its name and icon, option with the rest
_KINDS = {
    READ: (
        CONF_READ_LABELS,
        DATA_LABEL,
        LABEL_NAME,
        "mdi:ear-hearing",
        CONF_HOME_ENTITIES,
    ),
    NEVER: (
        CONF_NEVER_LABELS,
        DATA_NEVER_LABEL,
        LABEL_NEVER_NAME,
        "mdi:ear-hearing-off",
        CONF_DECLINED,
    ),
    REPORT: (
        CONF_REPORT_LABELS,
        DATA_REPORT_LABEL,
        LABEL_REPORT_NAME,
        "mdi:clipboard-alert-outline",
        None,
    ),
}


def label_ids(entry: ButlerConfigEntry, kind: str) -> list[str]:
    """The labels the user picked, or else the one we made."""
    option, own, *_ = _KINDS[kind]
    if (picked := entry.options.get(option)) is not None:
        return picked
    return [entry.data[own]] if own in entry.data else []


def _ensure_label(hass: HomeAssistant, entry: ButlerConfigEntry, kind: str) -> str:
    """Return the label to put on something. Creates ours if there is none."""
    option, own, name, icon, _ = _KINDS[kind]
    labels = lr.async_get(hass)
    for label_id in label_ids(entry, kind):
        if labels.async_get_label(label_id):
            return label_id
    label = labels.async_get_label_by_name(name) or labels.async_create(name, icon=icon)
    options = dict(entry.options)
    if option in options:
        options[option] = [label.label_id]
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, own: label.label_id}, options=options
    )
    return label.label_id


def direct(hass: HomeAssistant, entry: ButlerConfigEntry, kind: str) -> set[str]:
    """Entities that have such a label themselves."""
    registry = er.async_get(hass)
    return {
        entity.entity_id
        for label_id in label_ids(entry, kind)
        for entity in er.async_entries_for_label(registry, label_id)
    }


def inherited(hass: HomeAssistant, entry: ButlerConfigEntry, kind: str) -> set[str]:
    """Entities whose device has such a label. To leave alone, also whose area.

    A whole room is a lot to read, and settings of a device are not worth it.
    """
    wanted = set(label_ids(entry, kind))
    if not wanted:
        return set()
    registry = er.async_get(hass)
    devices = {
        device.id
        for label_id in wanted
        for device in dr.async_entries_for_label(dr.async_get(hass), label_id)
    }
    found = {
        entity.entity_id
        for device_id in devices
        for entity in er.async_entries_for_device(registry, device_id)
        if kind == NEVER
        # Overheating is a diagnostic value, and just what is wanted there
        or not (entity.hidden_by or (entity.entity_category and kind != REPORT))
    }
    if kind == NEVER:
        areas = {
            area.id
            for area in ar.async_get(hass).async_list_areas()
            if wanted & area.labels
        }
        places = {d.id: d.area_id for d in dr.async_get(hass).devices.values()}
        found |= {
            entity.entity_id
            for entity in registry.entities.values()
            if areas and (entity.area_id or places.get(entity.device_id)) in areas
        }
    return found - direct(hass, entry, kind)


def listed(hass: HomeAssistant, entry: ButlerConfigEntry, kind: str) -> list[str]:
    """What can be edited one by one: the list, and what has a label itself."""
    rest = entry.options.get(_KINDS[kind][-1], [])
    return list(dict.fromkeys([*rest, *sorted(direct(hass, entry, kind))]))


def never(hass: HomeAssistant, entry: ButlerConfigEntry) -> set[str]:
    """What the butler neither reads, offers nor switches in own sentences."""
    return {*listed(hass, entry, NEVER), *inherited(hass, entry, NEVER)}


def readable(hass: HomeAssistant, entry: ButlerConfigEntry) -> list[str]:
    """Everything that may be read besides what is exposed to Assist."""
    known = [*listed(hass, entry, READ), *sorted(inherited(hass, entry, READ))]
    excluded = never(hass, entry)
    return [entity_id for entity_id in known if entity_id not in excluded]


def reported(hass: HomeAssistant, entry: ButlerConfigEntry) -> set[str]:
    """What else counts when somebody asks whether anything happened."""
    known = direct(hass, entry, REPORT) | inherited(hass, entry, REPORT)
    return known - never(hass, entry)


def offer_report_label(hass: HomeAssistant, entry: ButlerConfigEntry) -> None:
    """Create the label once. Nobody would guess its name, and nothing else does."""
    if DATA_REPORT_LABEL not in entry.data and CONF_REPORT_LABELS not in entry.options:
        _ensure_label(hass, entry, REPORT)


def put(
    hass: HomeAssistant, entry: ButlerConfigEntry, kind: str, entity_ids: Iterable[str]
) -> list[str]:
    """Put the label on entities. Returns those that cannot have one."""
    registry = er.async_get(hass)
    rest = []
    for entity_id in entity_ids:
        if entity := registry.async_get(entity_id):
            if not entity.labels.intersection(label_ids(entry, kind)):
                label_id = _ensure_label(hass, entry, kind)
                registry.async_update_entity(
                    entity_id, labels={*entity.labels, label_id}
                )
        else:
            rest.append(entity_id)
    return rest


def add(
    hass: HomeAssistant, entry: ButlerConfigEntry, kind: str, entity_ids: Iterable[str]
) -> None:
    """Add entities, by label where possible, so that it shows in the lists."""
    if rest := put(hass, entry, kind, entity_ids):
        key = _KINDS[kind][-1]
        known = entry.options.get(key, [])
        hass.config_entries.async_update_entry(
            entry,
            options={**entry.options, key: list(dict.fromkeys([*known, *rest]))},
        )


def replace_all(
    hass: HomeAssistant, entry: ButlerConfigEntry, kind: str, selected: Iterable[str]
) -> list[str]:
    """Make the labels match a list. Returns what has to stay in the options."""
    selected = list(selected)
    registry = er.async_get(hass)
    ours = set(label_ids(entry, kind))
    for entity_id in direct(hass, entry, kind) - set(selected):
        if entity := registry.async_get(entity_id):
            registry.async_update_entity(entity_id, labels=entity.labels - ours)
    return put(hass, entry, kind, selected)
