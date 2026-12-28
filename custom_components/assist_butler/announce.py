"""Announcements with a number: automations only say which one."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from datetime import time
import logging
import random
from time import monotonic
from typing import TYPE_CHECKING, Any

from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.util import dt as dt_util
import probatio

from .const import (
    CONF_ANNOUNCEMENTS,
    CONF_QUIET_HOURS,
    DOMAIN,
)
from .responses import Responder, used_placeholders
from .used import Used

if TYPE_CHECKING:
    from . import ButlerConfigEntry

_LOGGER = logging.getLogger(__name__)

SERVICE_ANNOUNCE = "announce"
SATELLITE = "assist_satellite"

# What is stored for each
ID = "id"
NAME = "name"
TEXTS = "texts"
SATELLITES = "satellites"
CHIME = "chime"
REMARK = "remark"
IMPORTANT = "important"
# Only a sequence has these: the numbers of others, and whether one is enough
ITEMS = "items"
ANY = "any"

# How long an announcement is worth waiting for a conversation to end
_PATIENCE = 60
# Between an answer and the next question a satellite is idle for a moment
_SETTLE = 1.5
# The same thing again that soon is a mistake of an automation
_AGAIN = 30

SPOKEN = "spoken"
QUIET = "quiet_hours"
REPEATED = "repeated"
BUSY = "busy"
UNAVAILABLE = "unavailable"
FAILED = "failed"

SCHEMA = probatio.Schema(
    {
        probatio.Required("preset"): probatio.All(
            probatio.Coerce(int), probatio.Range(min=1)
        ),
        probatio.Optional("values", default=dict): dict,
        probatio.Optional("entity_id"): cv.entities_domain(SATELLITE),
    }
)


def find(options: Mapping[str, Any], number: int) -> dict[str, Any] | None:
    """The announcement or sequence with this number."""
    return next(
        (a for a in options.get(CONF_ANNOUNCEMENTS, []) if a[ID] == number), None
    )


def is_quiet(hours: Mapping[str, str] | None, now: time) -> bool:
    """Whether it is that time, which may go past midnight."""
    if not hours:
        return False
    start, end = time.fromisoformat(hours["from"]), time.fromisoformat(hours["to"])
    if start <= end:
        return start <= now < end
    return now >= start or now < end


def _as_text(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value).strip()


class Announcer:
    """Puts announcements together, and says them one after the other."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ButlerConfigEntry,
        responder: Responder,
        used: Used,
    ) -> None:
        """Set up the announcer."""
        self._hass, self._entry = hass, entry
        self._responder, self._used = responder, used
        self._locks: dict[str, asyncio.Lock] = {}
        self._said: dict[tuple[Any, ...], float] = {}

    def text(self, preset: Mapping[str, Any], values: Mapping[str, Any]) -> str:
        """What to say. Raises an error if something is missing."""
        # An empty value would leave a hole in the sentence
        known = {str(k): t for k, v in values.items() if (t := _as_text(v))}
        if ITEMS in preset:
            found = [
                item for i in preset[ITEMS] if (item := find(self._entry.options, i))
            ]
            if preset.get(ANY) and found:
                found = [random.choice(found)]
        else:
            found = [preset]
        parts = [self._one(item, known) for item in found if item.get(TEXTS)]
        if not parts:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="empty_announcement",
                translation_placeholders={"name": preset[NAME]},
            )
        if preset.get(REMARK) and (
            remark := self._responder.choose("remark", self._hass.config.language)
        ):
            parts.append(remark)
        return " ".join(parts)

    def _one(self, preset: Mapping[str, Any], values: Mapping[str, str]) -> str:
        texts = preset[TEXTS]
        usable = [text for text in texts if used_placeholders(text) <= values.keys()]
        if not usable:
            missing = sorted(used_placeholders(texts[0]) - values.keys())
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="missing_value",
                translation_placeholders={
                    "name": preset[NAME],
                    "missing": ", ".join(missing),
                },
            )
        return self._used.pick(f"announce_{preset[ID]}", usable).format(**values)

    def satellites(self, preset: Mapping[str, Any]) -> list[str]:
        """Where to say it: everywhere, unless it says where."""
        return list(preset.get(SATELLITES) or ()) or sorted(
            self._hass.states.async_entity_ids(SATELLITE)
        )

    async def async_try(self, preset: Mapping[str, Any], context: Context) -> str:
        """Say it right now, with the names of the placeholders as values."""
        items = [find(self._entry.options, i) for i in preset.get(ITEMS, ())]
        names = {
            name
            for item in (preset, *items)
            for text in (item or {}).get(TEXTS, ())
            for name in used_placeholders(text)
        }
        text = self.text(preset, {name: name for name in names})
        self._in_background(
            self._async_all(
                self.satellites(preset), text, preset.get(CHIME, True), context
            )
        )
        return text

    async def async_announce(self, call: ServiceCall) -> dict[str, Any]:
        """What the action does."""
        number, values = call.data["preset"], call.data["values"]
        preset = find(self._entry.options, number)
        if preset is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_announcement",
                translation_placeholders={"number": str(number)},
            )
        satellites = list(
            dict.fromkeys(call.data.get("entity_id") or self.satellites(preset))
        )
        text = self.text(preset, values)
        hours = self._entry.options.get(CONF_QUIET_HOURS)
        if not preset.get(IMPORTANT) and is_quiet(hours, dt_util.now().time()):
            return {"text": text, "satellites": dict.fromkeys(satellites, QUIET)}
        now, result, todo = monotonic(), {}, {}
        self._said = {k: at for k, at in self._said.items() if now - at < _AGAIN}
        said = repr(sorted((str(k), _as_text(v)) for k, v in values.items()))
        for satellite in satellites:
            key = (number, said, satellite)
            if key in self._said:
                result[satellite] = REPEATED
            else:
                self._said[key] = now
                todo[satellite] = key

        async def _say() -> None:
            told = await self._async_all(
                todo, text, preset.get(CHIME, True), call.context
            )
            for satellite, status in told.items():
                if status != SPOKEN:
                    # Nobody heard it, so the next one is not a repetition
                    self._said.pop(todo[satellite], None)
            result.update(told)

        # A sentence that announces something waits for us, and we would wait for
        # the end of that conversation
        if not call.return_response and any(self._is_busy(s) for s in todo):
            self._in_background(_say())
        else:
            await _say()
        return {"text": text, "satellites": result}

    @callback
    def _in_background(self, job: Any) -> None:
        self._entry.async_create_background_task(self._hass, job, f"{DOMAIN}_announce")

    def _is_busy(self, satellite: str) -> bool:
        state = self._hass.states.get(satellite)
        lock = self._locks.get(satellite)
        return bool(
            (lock and lock.locked())
            or (state and state.state in ("listening", "processing", "responding"))
        )

    async def _async_all(
        self, satellites: Iterable[str], text: str, chime: bool, context: Context
    ) -> dict[str, str]:
        satellites = list(satellites)
        told = await asyncio.gather(
            *(self._async_say(s, text, chime, context) for s in satellites)
        )
        return dict(zip(satellites, told, strict=True))

    async def _async_say(
        self, satellite: str, text: str, chime: bool, context: Context
    ) -> str:
        """Say it there as soon as nobody is talking."""
        lock = self._locks.setdefault(satellite, asyncio.Lock())
        try:
            async with asyncio.timeout(_PATIENCE):
                await lock.acquire()
        except TimeoutError:
            return self._missed(satellite, BUSY)
        try:
            try:
                async with asyncio.timeout(_PATIENCE):
                    ready = await self._async_wait(satellite)
            except TimeoutError:
                return self._missed(satellite, BUSY)
            if not ready:
                return self._missed(satellite, UNAVAILABLE)
            try:
                await self._hass.services.async_call(
                    SATELLITE,
                    "announce",
                    {"entity_id": satellite, "message": text, "preannounce": chime},
                    blocking=True,
                    context=context,
                )
            except (HomeAssistantError, TimeoutError) as err:
                _LOGGER.warning("Announcement on %s failed: %s", satellite, err)
                return FAILED
            return SPOKEN
        finally:
            lock.release()

    def _missed(self, satellite: str, status: str) -> str:
        _LOGGER.warning("Nothing announced on %s: %s", satellite, status)
        return status

    async def _async_wait(self, satellite: str) -> bool:
        """Wait for the end of a conversation. False if it cannot speak."""
        changed = asyncio.Event()

        @callback
        def _changed(event: Event[EventStateChangedData]) -> None:
            changed.set()

        stop = async_track_state_change_event(self._hass, satellite, _changed)
        try:
            waited = False
            while True:
                state = self._hass.states.get(satellite)
                if state is None or state.state == "unavailable":
                    return False
                changed.clear()
                if state.state not in ("listening", "processing", "responding"):
                    if not waited:
                        return True
                    try:
                        async with asyncio.timeout(_SETTLE):
                            await changed.wait()
                    except TimeoutError:
                        return True
                else:
                    waited = True
                    await changed.wait()
        finally:
            stop()


async def _async_announce(call: ServiceCall) -> ServiceResponse:
    entries: list[ButlerConfigEntry] = call.hass.config_entries.async_loaded_entries(
        DOMAIN
    )
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    result = await entries[0].runtime_data.announcer.async_announce(call)
    return result if call.return_response else None


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the action."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_ANNOUNCE,
        _async_announce,
        schema=SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )


@callback
def async_describe(hass: HomeAssistant, options: Mapping[str, Any]) -> None:
    """Offer the announcements by name in the editor. Names come from the translations."""
    async_set_service_schema(
        hass,
        DOMAIN,
        SERVICE_ANNOUNCE,
        {
            "fields": {
                "preset": {
                    "required": True,
                    "example": 3,
                    "selector": {
                        "select": {
                            "options": [
                                {"value": str(a[ID]), "label": f"{a[ID]}: {a[NAME]}"}
                                for a in options.get(CONF_ANNOUNCEMENTS, [])
                            ],
                            # For templates
                            "custom_value": True,
                            "mode": "dropdown",
                        }
                    },
                },
                "values": {
                    "example": '{"window": "Kitchen"}',
                    "selector": {"object": {}},
                },
                "entity_id": {
                    "selector": {
                        "entity": {
                            "filter": [{"domain": [SATELLITE]}],
                            "multiple": True,
                        }
                    }
                },
            }
        },
    )
