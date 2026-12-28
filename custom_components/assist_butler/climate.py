"""Heating and air conditioning, to any temperature.

Home Assistant only changes the target temperature. This also turns the device
on, says what it cannot do, and never picks a device you did not choose.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import logging
import re
from typing import Any

from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_CLIMATE_DEVICES
from .music import compiled, plain
from .occasions import Occasion
from .readable import area_of

_LOGGER = logging.getLogger(__name__)

SET = "set"
OFF = "off"
_NUMBER = re.compile(r"\d{1,3}(?:[.,]\d)?")
_KEEP = {"heat", "cool", "heat_cool", "auto"}
_GONE = {"unavailable", "unknown"}


@dataclass(slots=True, frozen=True)
class Wish:
    """What somebody wants."""

    action: str
    device: str
    temperature: float | None = None
    # "heat" or "cool" if somebody said so
    mode: str | None = None


class Climate:
    """Understands which device is meant, and sets it."""

    def __init__(self, hass: HomeAssistant, options: Mapping[str, Any]) -> None:
        """Without devices there is nothing to do."""
        self._hass = hass
        self._devices: list[str] = options.get(CONF_CLIMATE_DEVICES, [])

    @property
    def wanted(self) -> bool:
        """Whether there are any devices."""
        return bool(self._devices)

    def _area(self, device: str) -> str | None:
        return area_of(self._hass, er.async_get(self._hass).async_get(device))

    def _find(
        self, said: str, words: Mapping[str, Any], device_id: str | None, action: str
    ) -> str | None:
        """The device: "the air conditioning in the garage"."""
        known = [d for d in self._devices if self._hass.states.get(d)]
        whole = plain(said)
        for device in known:
            state = self._hass.states.get(device)
            if state and plain(state.name) == whole:
                return device
        rest = " ".join(w for w in said.casefold().split() if w not in words["small"])
        # "Garagenklima" is one word
        place = plain(rest)
        for word in sorted(words["devices"], key=len, reverse=True):
            place = place.replace(plain(word), "")
        named = place != plain(rest)
        # "Garage off" is about the light
        if action == OFF and not named:
            return None
        if not place:
            if not named and not said.strip():
                return None
            device = dr.async_get(self._hass).async_get(device_id or "")
            area_id = device.area_id if device else None
        else:
            area_id = next(
                (
                    area.id
                    for area in ar.async_get(self._hass).async_list_areas()
                    for name in (area.name, *area.aliases)
                    if place in (plain(name), f"{plain(name)}n", f"{plain(name)}s")
                ),
                None,
            )
        if area_id is None:
            return None
        return next((d for d in known if self._area(d) == area_id), None)

    def understand(
        self, text: str, pack: Mapping[str, Any], device_id: str | None
    ) -> Wish | None:
        """What a sentence asks for. None if it is about something else."""
        if not self._devices:
            return None
        words = pack["climate"]
        text = " ".join(text.split()).strip(" .?!,")
        for action, sentences in words["sentences"].items():
            for sentence in sentences:
                if (match := compiled(sentence).fullmatch(text)) is None:
                    continue
                said = match["text"]
                device = self._find(said, words, device_id, action)
                if device is None:
                    continue
                if action == OFF:
                    return Wish(OFF, device)
                number = _NUMBER.findall(text[match.end("text") :])
                if not number:
                    continue
                around = f"{text[: match.start('text')]} {text[match.end('text') :]}"
                mode = next(
                    (
                        mode
                        for mode, hints in words["modes"].items()
                        if set(around.casefold().split()) & set(hints)
                    ),
                    None,
                )
                return Wish(SET, device, float(number[-1].replace(",", ".")), mode)
        return None

    async def async_do(
        self, wish: Wish, pack: Mapping[str, Any], context: Context
    ) -> Occasion:
        """Do it and return what to say. Raises HomeAssistantError."""
        state = self._hass.states.get(wish.device)
        if state is None or state.state in _GONE:
            return Occasion("not_available")
        values = {"name": state.name}
        if area_id := self._area(wish.device):
            area = ar.async_get(self._hass).async_get_area(area_id)
            if area:
                values["area"] = area.name
        if wish.temperature is None:
            if state.state == "off":
                return Occasion("already_off", values)
            await self._async_call("turn_off", wish.device, context)
            return Occasion("device_off", values)

        def said(number: float) -> str:
            return f"{number:g}".replace(".", pack["climate"]["decimal"])

        wanted = wish.temperature
        low = state.attributes.get("min_temp")
        high = state.attributes.get("max_temp")
        if (low is not None and wanted < low) or (high is not None and wanted > high):
            return Occasion("climate_range", {"min": said(low), "max": said(high)})
        values["temperature"] = said(wanted)
        mode = _mode(state, wish.mode)
        if mode == state.state and state.attributes.get("temperature") == wanted:
            return Occasion("already_set", values)
        await self._async_call(
            "set_temperature",
            wish.device,
            context,
            temperature=wanted,
            **({"hvac_mode": mode} if mode and mode != state.state else {}),
        )
        return Occasion("climate_temperature", values)

    async def _async_call(
        self, service: str, device: str, context: Context, **data: Any
    ) -> None:
        await self._hass.services.async_call(
            "climate",
            service,
            {"entity_id": device, **data},
            blocking=True,
            context=context,
        )


def _mode(state: State, wanted: str | None) -> str | None:
    """The mode for a temperature: as asked for, as it is, or heating."""
    modes = state.attributes.get("hvac_modes") or []
    if wanted in modes:
        return wanted
    if state.state in _KEEP:
        return state.state
    return next(
        (m for m in ("heat", "auto", "heat_cool", "cool") if m in modes),
        None,
    )


async def async_set(
    climate: Climate, wish: Wish, pack: Mapping[str, Any], context: Context
) -> Occasion | None:
    """Do it. None if the device did not want to."""
    try:
        return await climate.async_do(wish, pack, context)
    except (HomeAssistantError, ValueError) as err:
        _LOGGER.warning("%s did not do it: %s", wish.device, err)
        return None
