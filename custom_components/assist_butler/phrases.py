"""Own sentences and what happens when somebody says them."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
import logging
import random
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script, async_validate_actions_config
import probatio

from . import blocks
from .chatter import normalize
from .const import DOMAIN
from .interpreter import CommandError, compile_command

if TYPE_CHECKING:
    from . import ButlerConfigEntry

_LOGGER = logging.getLogger(__name__)

SENTENCES = "sentences"
COMMANDS = "commands"
BLOCKS = "blocks"
ACTIONS = "actions"
REPLIES = "replies"
AREAS = "areas"
ELSEWHERE = "elsewhere"
# What to do if it is said in another room
ASK = "ask"
QUIET = "quiet"

# Nobody wants to wait for the end of "blinds down, ten minutes later lights off"
REPLY_AFTER = 3
# Unless they are what the reply comes from
ANSWER_AFTER = 12
_SAYS = "set_conversation_response"
# Nobody says this. A sentence that allows it would take everything
_NONSENSE = "qxz vwqx zqxv"

_PUNCTUATION = re.compile(r"[^\w'()\[\]|{}\s]+")


class ActionsError(ValueError):
    """Actions Home Assistant cannot run."""


def compile_sentence(sentence: str) -> re.Pattern[str]:
    """Allow (a|b), [optional] and {any} words. Raises CommandError."""
    try:
        pattern = compile_command(_PUNCTUATION.sub(" ", sentence), named=True)
    except CommandError as err:
        raise CommandError(sentence) from err
    if pattern.fullmatch(_NONSENSE):
        raise CommandError(sentence)
    return pattern


def speaks(actions: Any) -> bool:
    """Whether the reply is one of the actions, however deep: if this, say that."""
    if isinstance(actions, Mapping):
        return _SAYS in actions or any(speaks(value) for value in actions.values())
    return isinstance(actions, list) and any(speaks(value) for value in actions)


def in_order(actions: Any) -> Any:
    """Give every variable a step of its own.

    One may need another, but Home Assistant sorts settings by name when it saves
    them. So after a restart they would be set in another order.
    """
    if isinstance(actions, Mapping):
        return {key: in_order(value) for key, value in actions.items()}
    if not isinstance(actions, list):
        return actions
    result: list[Any] = []
    for action in actions:
        if (
            isinstance(action, Mapping)
            and isinstance(variables := action.get("variables"), Mapping)
            and len(variables) > 1
        ):
            result += [
                {**action, "variables": {name: value}}
                for name, value in variables.items()
            ]
        else:
            result.append(in_order(action))
    return result


async def async_check_actions(
    hass: HomeAssistant, actions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Return actions ready to run. Raises ActionsError."""
    try:
        return await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(actions))
    except (probatio.Invalid, HomeAssistantError) as err:
        raise ActionsError(str(err)) from err


class Phrase:
    """Some sentences that all do the same."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ButlerConfigEntry,
        config: Mapping[str, Any],
        script: Script | None,
    ) -> None:
        """Prepare for being said."""
        self._hass = hass
        self._entry = entry
        self._blocks: list[blocks.Block] = config.get(BLOCKS, [])
        self.name: str = config[SENTENCES][0]
        self.commands: tuple[str, ...] = tuple(config.get(COMMANDS, []))
        self._replies: list[str] = config.get(REPLIES, [])
        # Where it makes sense, by the ids of the areas. Everywhere if empty
        self.areas: tuple[str, ...] = tuple(config.get(AREAS, []))
        self.elsewhere: str = config.get(ELSEWHERE, ASK)
        self._patterns = [compile_sentence(s) for s in config[SENTENCES]]
        self._script = script
        speaking = speaks(config.get(ACTIONS, []))
        self._patience = ANSWER_AFTER if speaking else REPLY_AFTER

    def matches(self, text: str) -> bool:
        """Whether this was said."""
        return self.slots(text) is not None

    def slots(self, text: str) -> dict[str, str] | None:
        """The words that stand for {something}. None if this was not said."""
        text = normalize(text)
        for pattern in self._patterns:
            if found := pattern.fullmatch(text):
                return {k: v.strip() for k, v in found.groupdict().items() if v}
        return None

    def belongs(self, area_id: str | None) -> bool:
        """Whether it is for somebody in this area."""
        return not self.areas or area_id in self.areas

    def reply(self) -> str | None:
        """One of the own replies, if there are any."""
        return random.choice(self._replies) if self._replies else None

    async def async_run(
        self, variables: dict[str, Any], context: Context
    ) -> tuple[bool, str | None]:
        """Run blocks and actions.

        Returns whether they worked, as far as we know, and what they want to say.
        """
        if self._script is None and not self._blocks:
            return True, None
        task = self._hass.async_create_task(
            self._async_do(variables, context), f"{DOMAIN} {self.name}"
        )
        done, _ = await asyncio.wait([task], timeout=self._patience)
        if not done:
            task.add_done_callback(self._log_failure)
            return True, None
        return self._log_failure(task)

    async def _async_do(
        self, variables: dict[str, Any], context: Context
    ) -> tuple[bool, str | None]:
        worked = await blocks.async_run(
            self._hass, self._entry, self._blocks, variables.get("device_id"), context
        )
        said = None
        if self._script is not None:
            result = await self._script.async_run(variables, context)
            if result and isinstance(result.conversation_response, str):
                said = result.conversation_response.strip() or None
        return worked, said

    def _log_failure(
        self, task: asyncio.Task[tuple[bool, str | None]]
    ) -> tuple[bool, str | None]:
        if task.cancelled():
            return False, None
        if err := task.exception():
            _LOGGER.error("The actions for '%s' failed: %s", self.name, err)
            return False, None
        return task.result()

    async def async_stop(self) -> None:
        """Stop whatever is still running."""
        if self._script is not None:
            await self._script.async_stop()


def find_phrase(
    phrases: Iterable[Phrase], text: str, area_id: str | None = None
) -> Phrase | None:
    """The one that was said, preferably one that is made for this area."""
    found = [phrase for phrase in phrases if phrase.matches(text)]
    return min(
        found,
        # "What is on {channel}" only if nothing says exactly the same
        key=lambda p: (not p.belongs(area_id), not p.areas, bool(p.slots(text))),
        default=None,
    )


def area_names(hass: HomeAssistant, areas: Iterable[str], joint: str) -> str:
    """The names of some areas: "garage or workshop"."""
    known = ar.async_get(hass)
    names = [
        area.name if (area := known.async_get_area(area_id)) else area_id
        for area_id in areas
    ]
    *first, last = names
    return f"{', '.join(first)} {joint} {last}" if first else last


async def async_prepare(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    configs: Iterable[Mapping[str, Any]],
) -> list[Phrase]:
    """Prepare all phrases. One that is broken by now does not stop the others."""
    phrases = []
    for config in configs:
        name = config[SENTENCES][0]
        try:
            script = None
            if actions := config.get(ACTIONS):
                script = Script(
                    hass,
                    await async_check_actions(hass, actions),
                    name,
                    DOMAIN,
                    script_mode="restart",
                    logger=_LOGGER,
                )
            phrases.append(Phrase(hass, entry, config, script))
        except (ActionsError, CommandError) as err:
            _LOGGER.error("'%s' cannot be used: %s", name, err)
    return phrases
