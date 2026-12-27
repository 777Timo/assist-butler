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

# Nobody wants to wait for the end of "blinds down, ten minutes later lights off"
REPLY_AFTER = 3

_PUNCTUATION = re.compile(r"[^\w'()\[\]|{}\s]+")


class ActionsError(ValueError):
    """Actions Home Assistant cannot run."""


def compile_sentence(sentence: str) -> re.Pattern[str]:
    """Allow (a|b) and [optional] words. Raises CommandError."""
    if "{" in sentence or "}" in sentence:
        raise CommandError(sentence)
    try:
        return compile_command(_PUNCTUATION.sub(" ", sentence))
    except CommandError as err:
        raise CommandError(sentence) from err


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
        self._patterns = [compile_sentence(s) for s in config[SENTENCES]]
        self._script = script

    def matches(self, text: str) -> bool:
        """Whether this was said."""
        text = normalize(text)
        return any(pattern.fullmatch(text) for pattern in self._patterns)

    def reply(self) -> str | None:
        """One of the own replies, if there are any."""
        return random.choice(self._replies) if self._replies else None

    async def async_run(self, variables: dict[str, Any], context: Context) -> bool:
        """Run blocks and actions. Returns whether they worked, as far as we know."""
        if self._script is None and not self._blocks:
            return True
        task = self._hass.async_create_task(
            self._async_do(variables, context), f"{DOMAIN} {self.name}"
        )
        done, _ = await asyncio.wait([task], timeout=REPLY_AFTER)
        if not done:
            task.add_done_callback(self._log_failure)
            return True
        return self._log_failure(task)

    async def _async_do(self, variables: dict[str, Any], context: Context) -> bool:
        worked = await blocks.async_run(
            self._hass, self._entry, self._blocks, variables.get("device_id"), context
        )
        if self._script is not None:
            await self._script.async_run(variables, context)
        return worked

    def _log_failure(self, task: asyncio.Task[bool]) -> bool:
        if task.cancelled():
            return False
        if err := task.exception():
            _LOGGER.error("The actions for '%s' failed: %s", self.name, err)
            return False
        return task.result()

    async def async_stop(self) -> None:
        """Stop whatever is still running."""
        if self._script is not None:
            await self._script.async_stop()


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
