"""Follow-ups: "too bright" right after "desk lamp on" is about the desk lamp.

Needs no AI. Without something to refer to, a sentence goes its usual way.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import logging
import re
from time import monotonic
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.light import brightness_supported
from homeassistant.core import Context, HomeAssistant, State, callback
from homeassistant.helpers import intent

from .chatter import normalize, once
from .occasions import Occasion

_LOGGER = logging.getLogger(__name__)

# How long somebody may refer to what was switched
WITHIN = 600
# Commands this close together belong to one sentence: "kitchen and hall on"
_TOGETHER = 5
# In percent
_STEP = 25
_DARKEST = 5
_DOMAINS = ("light", "switch", "fan", "input_boolean")
_CONVERSATION = "conversation"
_NAME = re.compile(r"\w[\w .-]*")


@dataclass(slots=True)
class Switched:
    """What was switched last by voice, in one place."""

    when: float
    entities: list[str]
    on: bool
    # Only the brightness was changed
    dimmed: bool = False
    # Nothing else was done since, so "it" can only be this
    latest: bool = True


@dataclass(slots=True, frozen=True)
class Step:
    """What to do about it."""

    entities: list[str]
    # "on", "off", "brighter", "darker" or "set"
    action: str
    percent: int = 0


class Recent:
    """Remembers for each voice device what was switched. Only in memory."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start with nothing."""
        self._hass = hass
        self._items: dict[str, Switched] = {}

    @callback
    def _get(self, key: str) -> Switched | None:
        now = monotonic()
        self._items = {k: v for k, v in self._items.items() if now - v.when < WITHIN}
        return self._items.get(key)

    @callback
    def note(
        self, key: str, response: intent.IntentResponse, before: Mapping[str, State]
    ) -> None:
        """Remember what Home Assistant did."""
        if (
            response.response_type is not intent.IntentResponseType.ACTION_DONE
            or response.intent is None
        ):
            return
        name = response.intent.intent_type
        entities = [
            target.id
            for target in response.success_results
            if target.type is intent.IntentResponseTargetType.ENTITY
            and target.id
            and target.id.split(".", 1)[0] in _DOMAINS
        ]
        if not entities or name not in (
            intent.INTENT_TURN_ON,
            intent.INTENT_TURN_OFF,
            "HassLightSet",
        ):
            self.other(key)
            return
        on = name != intent.INTENT_TURN_OFF
        state = "on" if on else "off"
        # Whatever was on before is not what somebody has just turned on
        changed = [
            e for e in entities if (old := before.get(e)) is None or old.state != state
        ]
        self._remember(key, changed or entities, on, dimmed=name == "HassLightSet")

    @callback
    def _remember(self, key: str, entities: list[str], on: bool, dimmed: bool) -> None:
        last, now = self._get(key), monotonic()
        if last and last.on == on and last.latest and now - last.when < _TOGETHER:
            entities = list(dict.fromkeys([*last.entities, *entities]))
        self._items[key] = Switched(now, entities, on, dimmed)

    @callback
    def other(self, key: str) -> None:
        """Something else was done: "turn it off again" is about that now."""
        if last := self._get(key):
            last.latest = False

    def names(self, key: str) -> list[str]:
        """What an AI may be told: the names of what was turned on or off."""
        if (last := self._get(key)) is None:
            return []
        names = [s.name for e in last.entities if (s := self._hass.states.get(e))]
        return [name for name in names if _NAME.fullmatch(name)]

    def is_on(self, key: str) -> bool:
        """Whether it was turned on."""
        last = self._get(key)
        return last is not None and last.on

    def understand(
        self, key: str, text: str, pack: Mapping[str, Any], excluded: Iterable[str] = ()
    ) -> Step | None:
        """What a sentence means for what was switched last."""
        if (last := self._get(key)) is None:
            return None
        words = pack["follow"]
        said = once(
            " ".join(w for w in normalize(text).split() if w not in words["fillers"])
        )
        wish = next((k for k, v in words["wishes"].items() if said in v), None)
        if wish is None:
            return None
        if wish in ("undo", "off", "on"):
            if not last.latest or (wish == "undo" and last.dimmed):
                return None
            action = ("off" if last.on else "on") if wish == "undo" else wish
            if (action == "on") is last.on:
                return None
        elif wish == "too_bright":
            action = "darker" if last.dimmed else "off"
        elif wish == "too_dark":
            action = "brighter" if last.on else "on"
        elif not last.on:
            # Turned off, and somebody turned some of them on again by hand
            return None
        else:
            action = wish
        excluded = set(excluded)
        # Somebody may have used the switch on the wall in the meantime
        wanted = "off" if action == "on" else "on"
        entities = [
            e
            for e in last.entities
            if (state := self._hass.states.get(e))
            and state.state == wanted
            and e not in excluded
            and async_should_expose(self._hass, _CONVERSATION, e)
            and (wish in ("undo", "off", "on") or state.domain == "light")
            and (action in ("on", "off") or _dimmable(state))
        ]
        return Step(entities, action) if entities else None

    async def async_do(self, key: str, step: Step, context: Context) -> Occasion | None:
        """Do it and return what to say. None if it did not work."""
        hass = self._hass
        lights = all(e.startswith("light.") for e in step.entities)
        state = hass.states.get(step.entities[0])
        values = {"name": state.name} if state and len(step.entities) == 1 else {}
        try:
            if step.action in ("on", "off"):
                await hass.services.async_call(
                    "homeassistant",
                    f"turn_{step.action}",
                    {"entity_id": step.entities},
                    blocking=True,
                    context=context,
                )
                self._items[key] = Switched(
                    monotonic(), step.entities, step.action == "on"
                )
                kind = "light" if lights else "device"
                return Occasion(f"{kind}_{step.action}", values)
            changed = False
            for entity_id in step.entities:
                state = hass.states.get(entity_id)
                before = _percent(state)
                if step.action == "set":
                    after = step.percent
                else:
                    after = before + (_STEP if step.action == "brighter" else -_STEP)
                    after = max(min(after, 100), min(_DARKEST, before))
                if after == before and state and state.state == "on":
                    continue
                changed = True
                await hass.services.async_call(
                    "light",
                    "turn_on",
                    {"entity_id": entity_id, "brightness_pct": after},
                    blocking=True,
                    context=context,
                )
        except Exception:
            # Whatever a device does, the person deserves an answer
            _LOGGER.exception("Could not change what was switched before")
            return None
        self._items[key] = Switched(monotonic(), step.entities, True, dimmed=True)
        return Occasion("light_brightness" if changed else "already_set", values)


def at_limit(state: State | None, action: str) -> bool:
    """Whether a light cannot get any brighter, or any darker."""
    percent = _percent(state)
    return percent >= 100 if action == "brighter" else percent <= _DARKEST


def _dimmable(state: State) -> bool:
    return brightness_supported(state.attributes.get("supported_color_modes"))


def _percent(state: State | None) -> int:
    brightness = state.attributes.get("brightness") if state else None
    return round(brightness / 255 * 100) if brightness else 100
