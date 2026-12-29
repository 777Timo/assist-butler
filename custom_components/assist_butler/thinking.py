"""Say something while an AI is still working on the answer.

The text becomes the beginning of the spoken answer, so nothing is interrupted.
That needs a voice that can start before a text is complete, and a satellite that
plays an answer while it is still being written.
"""

from __future__ import annotations

from collections.abc import Callable
from types import TracebackType
from typing import Any, Self

from homeassistant.components.conversation import ChatLog, ConversationResult
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import intent

# Whatever is faster needs no bridging
DELAY = 0.4
# Assist starts to speak early only once there are more than 60 characters
_ENOUGH = 61


class ThinkingAloud:
    """Bridges the silence, at most once and only if it takes long."""

    def __init__(
        self,
        hass: HomeAssistant,
        chat_log: ChatLog,
        choose_text: Callable[[], str | None] | None,
        finish: Callable[[ConversationResult], None] | None = None,
    ) -> None:
        """Without choose_text nothing is ever said.

        What finish changes has to be changed before the answer is passed on. A
        chat window shows it a second time if it is not the same in the end.
        """
        self._finish = finish
        self._hass = hass
        self._chat_log = chat_log
        self._choose_text = choose_text
        # Only there if somebody is listening, not for typed sentences
        self._listener = getattr(chat_log, "delta_listener", None)
        self._cancel: Callable[[], None] | None = None
        self._spoken = False
        self._answered = False

    def __enter__(self) -> Self:
        """Start waiting."""
        if self._choose_text and self._listener:
            self._chat_log.delta_listener = self._listen
            self._cancel = self._hass.loop.call_later(DELAY, self._speak).cancel
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """The answer is there."""
        if self._cancel:
            self._cancel()
            self._chat_log.delta_listener = self._listener

    @callback
    def _listen(self, chat_log: ChatLog, delta: dict[str, Any]) -> None:
        """Notice when an agent begins to answer by itself."""
        if delta.get("content") and delta.get("role", "assistant") == "assistant":
            self._answered = True
        assert self._listener
        self._listener(chat_log, delta)

    @callback
    def _speak(self) -> None:
        if self._answered or not self._choose_text:
            return
        if text := self._choose_text():
            self._spoken = True
            # The empty line ends the sentence: it is spoken without waiting for more
            self._pass_on(f"{text}\n\n".ljust(_ENOUGH))

    def _pass_on(self, text: str) -> None:
        assert self._listener
        self._listener(self._chat_log, {"role": "assistant", "content": text})

    @callback
    def answer(self, result: ConversationResult) -> None:
        """Have the answer spoken after the text, unless the agent did that."""
        response = result.response
        failed = response.response_type is intent.IntentResponseType.ERROR
        if not self._spoken or (self._answered and not failed):
            return
        if self._finish:
            self._finish(result)
        if speech := response.speech.get("plain", {}).get("speech"):
            self._pass_on(speech)
