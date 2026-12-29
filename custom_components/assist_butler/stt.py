"""Passes speech on to the usual speech-to-text, and listens to the voice meanwhile."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import aclosing
import logging
from typing import Any, override

from homeassistant.components import stt
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ButlerConfigEntry
from .const import CONF_SPEECH_ENGINE, DOMAIN
from .speakers import MAX_AUDIO

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set it up once there is something to pass on to.

    It stays when recognizing is turned off: Assistants may use it, and they
    would not hear anything any more.
    """
    if entry.options.get(CONF_SPEECH_ENGINE):
        async_add_entities([ListeningAlong(entry)])


class ListeningAlong(stt.SpeechToTextEntity):
    """What the other one says is never changed."""

    _attr_has_entity_name = False

    def __init__(self, entry: ButlerConfigEntry) -> None:
        """Belong to the butler."""
        self._entry = entry
        self._attr_name = entry.title
        self._attr_unique_id = f"{entry.entry_id}_speech"

    @property
    def _other(self) -> stt.SpeechToTextEntity | None:
        """Whoever understands the words."""
        engine = self._entry.options[CONF_SPEECH_ENGINE]
        found = er.async_get(self.hass).async_get(engine)
        # Never ourselves, that would go round in circles
        if found and found.platform == DOMAIN:
            return None
        return stt.async_get_speech_to_text_entity(self.hass, engine)

    def _of_other(self, what: str) -> list[Any]:
        other = self._other
        return list(getattr(other, what)) if other else []

    @property
    @override
    def supported_languages(self) -> list[str]:
        """Return what the other one supports."""
        return self._of_other("supported_languages")

    @property
    @override
    def supported_formats(self) -> list[stt.AudioFormats]:
        """Return what the other one supports."""
        return self._of_other("supported_formats")

    @property
    @override
    def supported_codecs(self) -> list[stt.AudioCodecs]:
        """Return what the other one supports."""
        return self._of_other("supported_codecs")

    @property
    @override
    def supported_bit_rates(self) -> list[stt.AudioBitRates]:
        """Return what the other one supports."""
        return self._of_other("supported_bit_rates")

    @property
    @override
    def supported_sample_rates(self) -> list[stt.AudioSampleRates]:
        """Return what the other one supports."""
        return self._of_other("supported_sample_rates")

    @property
    @override
    def supported_channels(self) -> list[stt.AudioChannels]:
        """Return what the other one supports."""
        return self._of_other("supported_channels")

    @callback
    @override
    def async_get_audio_processing(
        self, metadata: stt.SpeechMetadata
    ) -> stt.SpeechAudioProcessing:
        """Return what the other one wants."""
        if other := self._other:
            return other.async_get_audio_processing(metadata)
        return super().async_get_audio_processing(metadata)

    @callback
    def _satellite(self) -> str | None:
        """Who is listening right now. None if that is not clear."""
        active = [
            state.entity_id
            for state in self.hass.states.async_all("assist_satellite")
            if state.state == "listening"
        ]
        return active[0] if len(active) == 1 else None

    @override
    async def async_process_audio_stream_with_progress(
        self, metadata: stt.SpeechMetadata, stream: AsyncIterable[bytes]
    ) -> AsyncGenerator[stt.PartialSpeechResult | stt.SpeechResult]:
        """Let the other one work, and look at the voice afterwards."""
        if not (other := self._other):
            _LOGGER.error(
                "The speech-to-text %s is not available",
                self._entry.options[CONF_SPEECH_ENGINE],
            )
            yield stt.SpeechResult(None, stt.SpeechResultState.ERROR)
            return
        speakers = self._entry.runtime_data.speakers
        usable = (
            speakers.ready
            and metadata.codec == stt.AudioCodecs.PCM
            and metadata.sample_rate == stt.AudioSampleRates.SAMPLERATE_16000
            and metadata.bit_rate == stt.AudioBitRates.BITRATE_16
            and metadata.channel == stt.AudioChannels.CHANNEL_MONO
        )
        satellite = self._satellite()
        sound = bytearray()

        async def along() -> AsyncGenerator[bytes]:
            async for chunk in stream:
                if usable and len(sound) < MAX_AUDIO:
                    sound.extend(chunk)
                yield chunk

        understood = False
        async with aclosing(
            other.internal_async_process_audio_stream_with_progress(metadata, along())
        ) as results:
            async for result in results:
                if isinstance(result, stt.SpeechResult):
                    understood = bool(result.text and result.text.strip())
                    # Before it is passed on, as nobody may ask for more
                    if usable and understood:
                        self._entry.async_create_background_task(
                            self.hass,
                            speakers.async_heard(bytes(sound), satellite),
                            f"{DOMAIN} voice",
                        )
                yield result
