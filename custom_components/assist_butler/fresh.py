"""New remarks and fillers, written by an AI at night, so that it does not get boring.

Only for what was really used, and only a few at a time. What people wrote
themselves is never changed. Kept in Home Assistant's own storage.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
import logging
import random
import re
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .chatter import normalize
from .const import CONF_FRESH, CONF_FRESH_AI, DOMAIN, REMARKS
from .styles import TEXTS, address, base_of, character, current_style
from .used import Used
from .writer import at_home, without_names

_LOGGER = logging.getLogger(__name__)

KINDS = tuple(dict.fromkeys([*REMARKS.values(), "remark"]))
# What bridges the silence while an AI is working
FILLERS = ("thinking_home", "thinking_agent")
# When nobody is waiting for an AI
_HOUR = 3
# So many occasions at a time, and so many remarks for each
_OCCASIONS = 3
_EACH = 4
# So many of them are kept for each occasion
MOST = 12
_MOST_REMOVED = 300
_WORDS = 12
_LONGEST = 90
_ALIKE = 0.75
_TIMEOUT = 90
_SAVE_DELAY = 60
# Letters and what is needed between them. Everything is read aloud
_PLAIN = re.compile(r"[^\W\d_]([^\W\d_]|[ ,.;:!'’„“\"–-])*")
_ENDS = (".", "!")


class FreshError(Exception):
    """No remarks could be written."""


@dataclass(slots=True, frozen=True)
class Remark:
    """One that was written by an AI."""

    kind: str
    text: str


def store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Where it is kept."""
    return Store(hass, 1, f"{DOMAIN}.fresh", private=True)


class Fresh:
    """What was written, by style and occasion."""

    def __init__(
        self,
        hass: HomeAssistant,
        packs: Mapping[str, Mapping[str, Any]],
        options: Mapping[str, Any],
        used: Used,
    ) -> None:
        """Start with nothing."""
        self._hass = hass
        self._packs = packs
        self._options = options
        self._used = used
        self._store = store(hass)
        self._styles: dict[str, dict[str, list[str]]] = {}
        # Nobody wants to hear these again
        self._removed: list[str] = []
        # How often each occasion had a remark since the last time
        self._said: dict[str, int] = {}
        self.last: datetime | None = None
        self._writing = asyncio.Lock()

    async def async_load(self) -> None:
        """Read what was written before."""
        data = await self._store.async_load() or {}
        self._styles = data.get("styles", {})
        self._removed = data.get("removed", [])
        self._said = data.get("said", {})
        self.last = dt_util.parse_datetime(data.get("last") or "")

    async def async_save(self) -> None:
        """Write now."""
        await self._store.async_save(self._data())

    def _data(self) -> dict[str, Any]:
        return {
            "styles": self._styles,
            "removed": self._removed,
            "said": self._said,
            "last": self.last.isoformat() if self.last else None,
        }

    @callback
    def async_start(self) -> CALLBACK_TYPE | None:
        """Write every night, if that is wanted. Not all homes at the same minute."""
        if not self._options.get(CONF_FRESH):
            return None

        async def _tonight(_: datetime) -> None:
            if not any(self._due(self._own(self._pack))):
                return
            try:
                await self.async_write()
            except FreshError as err:
                _LOGGER.warning("No new remarks tonight: %s", err)

        return async_track_time_change(
            self._hass,
            _tonight,
            hour=_HOUR,
            minute=random.randrange(60),
            second=random.randrange(60),
        )

    @callback
    def note(self, kind: str) -> None:
        """A remark was made."""
        if self._options.get(CONF_FRESH):
            self._said[kind] = self._said.get(kind, 0) + 1
            self._store.async_delay_save(self._data, _SAVE_DELAY)

    def texts(self, style: str, kind: str) -> list[str]:
        """What was written for a style."""
        return self._styles.get(style, {}).get(kind, [])

    @property
    def style(self) -> str:
        """The one that gets new remarks."""
        return current_style(self._options, self._packs.values())

    def remarks(self) -> list[Remark]:
        """All of them for the chosen style."""
        return [
            Remark(kind, text)
            for kind in (*KINDS, *FILLERS)
            for text in self.texts(self.style, kind)
        ]

    def remove(self, remarks: Iterable[Remark]) -> None:
        """Do not say these any more, and do not write them again."""
        for remark in remarks:
            texts = self.texts(self.style, remark.kind)
            if remark.text in texts:
                texts.remove(remark.text)
                self._removed.append(remark.text)
        del self._removed[:-_MOST_REMOVED]

    @property
    def _pack(self) -> Mapping[str, Any]:
        """The language spoken at home."""
        from .responses import pick_language

        return self._packs[pick_language(self._packs, self._hass.config.language)]

    def _own(self, pack: Mapping[str, Any]) -> dict[str, list[str]]:
        """What a style comes with. Without remarks, it does not make any."""
        packs = self._packs.values()
        found = character(self.style, self._options, packs)
        if found is None:
            texts = pack["styles"].get(base_of(self._options, packs), {})
        else:
            texts = found.get(TEXTS, {})
        return {kind: texts[kind] for kind in (*KINDS, *FILLERS) if texts.get(kind)}

    async def async_write(self, ai: str | None = None) -> int:
        """Have some written. Returns how many. Raises FreshError."""
        async with self._writing:
            chosen = ai or self._options.get(CONF_FRESH_AI)
            return await self._async_write(chosen, now=ai is not None)

    async def _async_write(self, ai: str | None, *, now: bool) -> int:
        if not ai or self._hass.states.get(ai) is None:
            raise FreshError("the AI is missing")
        pack = self._pack
        own = self._own(pack)
        jobs = [kinds for kinds in self._due(own, everything=now) if kinds]
        if not jobs:
            raise FreshError("there is nothing to write")
        # One at a time would be no better, and one of them may fail
        answers = await asyncio.gather(
            *(
                self._async_ask(ai, self._request(ai, pack, own, kinds), kinds)
                for kinds in jobs
            ),
            return_exceptions=True,
        )
        data: dict[str, Any] = {}
        for answer in answers:
            if isinstance(answer, Mapping):
                data |= answer
            elif not isinstance(answer, FreshError):
                raise answer
        if not data and isinstance(answers[0], FreshError):
            raise answers[0]
        kinds = [kind for job in jobs for kind in job]
        style = self._styles.setdefault(self.style, {})
        known = [
            *(text for texts in own.values() for text in texts),
            *(remark.text for remark in self.remarks()),
            *self._removed,
        ]
        count = 0
        for kind in kinds:
            raw = data.get(kind)
            new: list[str] = []
            for item in raw if isinstance(raw, list) else [raw]:
                if (text := self._usable(item, known)) and len(new) < _EACH:
                    new.append(text)
                    known.append(text)
            count += len(new)
            style[kind] = self._make_room(kind, style.get(kind, []), len(new)) + new
        if not count:
            raise FreshError("nothing of it can be used")
        self._said = {}
        self.last = dt_util.utcnow()
        await self.async_save()
        _LOGGER.info("Wrote %s new remarks", count)
        return count

    def _due(
        self, own: Mapping[str, list[str]], *, everything: bool = False
    ) -> tuple[list[str], list[str]]:
        """Occasions for remarks and for fillers. Only what was heard, usually."""
        everything = everything or not self._options.get(CONF_FRESH)
        remarks = any(own.get(kind) for kind in KINDS) and (
            everything or any(kind in self._said for kind in KINDS)
        )
        fillers = [
            kind
            for kind in FILLERS
            if own.get(kind) and (everything or kind in self._said)
        ]
        return self._worn(own) if remarks else [], fillers

    def _worn(self, own: Mapping[str, list[str]]) -> list[str]:
        """The occasions that need new ones most: often said, few to choose from."""

        def worn(kind: str) -> float:
            choice = len(own.get(kind, [])) + len(self.texts(self.style, kind))
            return (self._said.get(kind, 0) + 0.1) / (choice + 1)

        return sorted(KINDS, key=worn, reverse=True)[:_OCCASIONS]

    def _make_room(self, kind: str, texts: list[str], new: int) -> list[str]:
        """Forget those that were heard most often."""
        texts = list(texts)
        while len(texts) + new > MOST:
            texts.remove(max(texts, key=lambda text: self._used.count(kind, text)))
        return texts

    def _request(
        self,
        ai: str,
        pack: Mapping[str, Any],
        own: Mapping[str, list[str]],
        kinds: list[str],
    ) -> str:
        """What the AI gets to know: how it sounds. Nothing about the home."""
        words, private = pack["fresh"], at_home(self._hass, ai)

        def allowed(text: str) -> bool:
            return private or without_names(self._hass, text) == text

        packs = self._packs.values()
        rule = address(self._options, pack, packs)
        if not allowed(rule):
            rule = pack["address"][base_of(self._options, packs)]
        fillers = kinds[0] in FILLERS
        alike = FILLERS if fillers else KINDS
        known = [text for kind in alike for text in own.get(kind, [])]
        known += [text for kind in kinds for text in self.texts(self.style, kind)]
        return "\n".join(
            [
                words["fillers_task" if fillers else "task"],
                rule,
                "",
                words["known"],
                *(f"- {text}" for text in dict.fromkeys(filter(allowed, known))),
                "",
                words["each"].format(count=_EACH),
                *(f"- {kind}: {pack['occasions'][kind]}" for kind in kinds),
                "",
                words["heed"],
                *(
                    f"- {item}"
                    for item in words["fillers_rules" if fillers else "rules"]
                ),
            ]
        )

    async def _async_ask(
        self, ai: str, request: str, kinds: list[str]
    ) -> Mapping[str, Any]:
        try:
            async with asyncio.timeout(_TIMEOUT):
                result = await self._hass.services.async_call(
                    "ai_task",
                    "generate_data",
                    {
                        "task_name": "Assist Butler remarks",
                        "entity_id": ai,
                        "instructions": request,
                        "structure": {
                            kind: {
                                "required": True,
                                "selector": {"text": {"multiple": True}},
                            }
                            for kind in kinds
                        },
                    },
                    blocking=True,
                    return_response=True,
                )
        except TimeoutError as err:
            raise FreshError("the AI took too long") from err
        except HomeAssistantError as err:
            raise FreshError(str(err)) from err
        data = (result or {}).get("data")
        if not isinstance(data, Mapping):
            raise FreshError("the AI answered something else")
        return data

    def _usable(self, item: Any, known: list[str]) -> str | None:
        """A short, new sentence without anything that could be wrong or private."""
        if not isinstance(item, str):
            return None
        text = " ".join(item.split()).strip("\"„“”' ")
        if not text or len(text) > _LONGEST or not _PLAIN.fullmatch(text):
            return None
        if not text.endswith(_ENDS):
            text += "."
        plain = normalize(text)
        if (
            len(plain.split()) > _WORDS
            or without_names(self._hass, text) != text
            or any(
                SequenceMatcher(None, plain, normalize(other)).ratio() >= _ALIKE
                for other in known
            )
        ):
            return None
        return text
