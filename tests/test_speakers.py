"""Who is speaking? Tried with made-up voices and a tiny model."""

import asyncio
import hashlib
import math
from pathlib import Path

from homeassistant.components import stt
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import numpy as np
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_butler import speakers as module
from custom_components.assist_butler import voiceprint
from custom_components.assist_butler.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.assist_butler.speakers import (
    MODELS,
    UNSURE,
    chances,
    pitch_hint,
    room_hint,
    voice_hint,
)

from .pages import open_page

TOM, NORA = "person.tom", "person.nora"
OPTIONS = {
    "recognize": True,
    "speech_engine": "stt.words",
    "low_voices": [TOM],
    "high_voices": [NORA],
}


# --- A model with two steps, written by hand ---


def _number(value):
    out = b""
    while value > 0x7F:
        out += bytes([value & 0x7F | 0x80])
        value >>= 7
    return out + bytes([value])


def _part(field, value):
    if isinstance(value, int):
        return _number(field << 3) + _number(value % (1 << 64))
    return _number(field << 3 | 2) + _number(len(value)) + value


def tiny_model():
    """The mean of everything heard: 80 numbers."""

    def ints(name, *values):
        items = b"".join(_part(8, value) for value in values)
        return _part(5, _part(1, name) + items + _part(20, 7))

    def flag(name, value):
        return _part(5, _part(1, name) + _part(3, value) + _part(20, 2))

    weights = np.linspace(1, 2, 80, dtype=np.float32)
    tensor = _part(1, 80) + _part(2, 1) + _part(8, b"w") + _part(9, weights.tobytes())
    square = _part(1, b"x") + _part(1, b"x") + _part(2, b"s") + _part(4, b"Mul")
    mean = (
        _part(1, b"s")
        + _part(2, b"m")
        + _part(4, b"ReduceMean")
        + ints(b"axes", -2)
        + flag(b"keepdims", 0)
    )
    scale = _part(1, b"m") + _part(1, b"w") + _part(2, b"y") + _part(4, b"Mul")
    graph = b"".join(_part(1, node) for node in (square, mean, scale))
    graph += _part(5, tensor) + _part(11, _part(1, b"x")) + _part(12, _part(1, b"y"))
    return _part(7, graph)


def voice(hertz, seconds=1.5, seed=0):
    """Something like a voice, between two pauses, as 16 bit mono."""
    at = np.arange(int(seconds * 16000)) / 16000
    tone = sum(np.sin(2 * np.pi * hertz * n * at) / n for n in range(1, 12))
    noise = np.random.default_rng(seed).standard_normal(len(at) + 9600) * 0.002
    noise[4800:-4800] += tone * 0.1
    return (noise * 32767).astype("<i2").tobytes()


def sound(data):
    """The way the process sees it."""
    return np.frombuffer(data, "<i2") / np.float32(32768)


@pytest.mark.parametrize("hertz", [95, 120, 210, 260])
def test_pitch(hertz):
    """Low and high voices are told apart."""
    part, seconds = voiceprint.speech(sound(voice(hertz)))
    assert seconds == pytest.approx(1.5, abs=0.15)
    assert voiceprint.pitch(part) == pytest.approx(hertz, rel=0.05)


def test_nothing_to_hear(tmp_path):
    """Silence and very short sounds are no voice."""
    for data in (b"", b"\0" * 100, b"\0" * 32000, voice(120, 0.1)):
        found = voiceprint.examine(sound(data), {})
        assert found["seconds"] < 0.3
        assert found["models"] == {}


def test_reads_a_model(tmp_path):
    """Reading and calculating, compared with numpy."""
    path = tmp_path / "tiny.onnx"
    path.write_bytes(tiny_model())
    values = np.random.default_rng(1).standard_normal((50, 80)).astype(np.float32)
    expected = (values**2).mean(0) * np.linspace(1, 2, 80)
    result = voiceprint.Model(path)(values)
    assert np.allclose(result, expected / np.linalg.norm(expected), atol=1e-5)


def test_convolution():
    """Compared with the plain sum."""
    rng = np.random.default_rng(2)
    x, w = rng.standard_normal((1, 2, 9, 11)), rng.standard_normal((3, 2, 3, 3))
    how = {"strides": [2, 1], "pads": [1, 1, 1, 1], "dilations": [1, 1]}
    result = voiceprint._conv(x.astype(np.float32), w.astype(np.float32), None, how)
    padded = np.pad(x[0], ((0, 0), (1, 1), (1, 1)))
    assert result.shape == (1, 3, 5, 11)
    assert result[0, 1, 2, 4] == pytest.approx(
        (padded[:, 4:7, 4:7] * w[1]).sum(), rel=1e-4
    )


# --- The hints ---


def test_hints_add_up():
    """The examples this was planned with."""

    def tom(score, pitch, counts):
        hints = {
            TOM: voice_hint("wespeaker", score, 1.5)
            + pitch_hint(pitch, True, True)
            + room_hint(counts, TOM, 2),
            NORA: pitch_hint(pitch, False, False) + room_hint(counts, NORA, 2),
        }
        return chances(hints, {TOM})[TOM]

    office = {TOM: 40, NORA: 2}
    even = voice_hint("wespeaker", 0.33, 1.5)
    assert even == 0
    assert tom(0.33, None, {}) == pytest.approx(0.5)
    assert tom(0.33, 115, {}) > 0.8
    # Rather not similar, but low, and in his office
    assert tom(0.26, 115, office) > tom(0.26, 115, {}) > tom(0.26, None, {})
    # The room never wins against a clearly different voice
    assert tom(0.1, 210, office) < 0.15
    assert chances({TOM: 0.0}, {TOM})[TOM] > 0.8


def test_hints_have_limits():
    """No single one decides alone."""
    assert pitch_hint(160, True, False) == 0
    assert pitch_hint(None, True, False) == 0
    assert pitch_hint(100, True, False) == -pitch_hint(300, True, False)
    assert room_hint({TOM: 10000}, TOM, 2) <= math.log(2)
    assert room_hint({TOM: 10000}, NORA, 2) >= -math.log(2)
    for seconds in (0.5, 0.8, 1.2, 1.5, 2, 3, 9):
        assert voice_hint("campplus", 1, seconds) == 4
        assert voice_hint("campplus", -1, seconds) == -4


# --- In Home Assistant ---


class Words(stt.SpeechToTextEntity):
    """The speech-to-text that understands the words."""

    _attr_name = "Words"
    supported_languages = ["en"]  # noqa: RUF012
    supported_formats = [stt.AudioFormats.WAV]  # noqa: RUF012
    supported_codecs = [stt.AudioCodecs.PCM]  # noqa: RUF012
    supported_bit_rates = [stt.AudioBitRates.BITRATE_16]  # noqa: RUF012
    supported_sample_rates = [stt.AudioSampleRates.SAMPLERATE_16000]  # noqa: RUF012
    supported_channels = [stt.AudioChannels.CHANNEL_MONO]  # noqa: RUF012

    def __init__(self):
        self.text = "turn on the light"
        self.heard = b""

    async def async_process_audio_stream(self, metadata, stream):
        self.heard = b"".join([chunk async for chunk in stream])
        return stt.SpeechResult(self.text, stt.SpeechResultState.SUCCESS)


@pytest.fixture
async def words(home, tmp_path, monkeypatch):
    """Two residents, a satellite in the kitchen, and tiny models."""
    assert await async_setup_component(home, "stt", {})
    entity = Words()
    await home.data["stt"].async_add_entities([entity])
    home.states.async_set(TOM, "home", {"friendly_name": "Tom"})
    home.states.async_set(NORA, "home", {"friendly_name": "Nora"})
    owner = MockConfigEntry(domain="esphome")
    owner.add_to_hass(home)
    device = dr.async_get(home).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("esphome", "echo")}
    )
    kitchen = ar.async_get(home).async_get_area_by_name("Kitchen")
    dr.async_get(home).async_update_device(device.id, area_id=kitchen.id)
    er.async_get(home).async_get_or_create(
        "assist_satellite",
        "esphome",
        "echo",
        suggested_object_id="echo",
        device_id=device.id,
    )
    home.states.async_set("assist_satellite.echo", "listening")
    monkeypatch.setattr(home.config, "config_dir", str(tmp_path))
    folder = Path(home.config.cache_path("assist_butler"))
    folder.mkdir(parents=True)
    models = {}
    for name, model in MODELS.items():
        (folder / model["file"]).write_bytes(tiny_model())
        digest = hashlib.sha256(tiny_model()).hexdigest()
        # The made-up voices are all rather similar
        models[name] = {**model, "sha256": digest, "middle": (0.97, 0.97, 0.97)}
    monkeypatch.setattr(module, "MODELS", models)
    monkeypatch.setattr(module, "_SLOPE", 150)
    return entity


async def ready(entry):
    """Wait for the process."""
    async with asyncio.timeout(20):
        while not entry.runtime_data.speakers.ready:
            await asyncio.sleep(0.02)


async def say(home, entry, data):
    """Say something to the satellite, and wait until it was looked at."""
    entity = home.data["stt"].get_entity("stt.assist_butler")
    speakers = entry.runtime_data.speakers
    before = speakers.last

    async def stream():
        for at in range(0, len(data), 1024):
            yield data[at : at + 1024]

    metadata = stt.SpeechMetadata(
        "en",
        stt.AudioFormats.WAV,
        stt.AudioCodecs.PCM,
        stt.AudioBitRates.BITRATE_16,
        stt.AudioSampleRates.SAMPLERATE_16000,
        stt.AudioChannels.CHANNEL_MONO,
    )
    assert entity.check_metadata(metadata)
    result = await entity.internal_async_process_audio_stream(metadata, stream())
    if speakers.ready and result.text:
        async with asyncio.timeout(20):
            while speakers.last is before:
                await asyncio.sleep(0.01)
    await home.async_block_till_done()
    return result


async def test_teach_and_recognize(home, words, setup_butler, hass_storage):
    """Tom teaches his voice. Nora does not, and is found by ruling him out."""
    entry = await setup_butler(**OPTIONS)
    await ready(entry)
    await home.async_block_till_done()
    sensor, select = (
        "sensor.assist_butler_who_is_speaking",
        "select.assist_butler_teach_a_voice",
    )
    assert home.states.get(select).attributes["options"] == ["nobody", "Tom", "Nora"]

    # Nobody was taught: never a name
    result = await say(home, entry, voice(115))
    assert result.text == "turn on the light"
    assert words.heard == voice(115)
    assert home.states.get(sensor).state == UNSURE

    await home.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "Tom"}, blocking=True
    )
    for number in range(module.TEACH):
        assert home.states.get(select).state == "Tom"
        await say(home, entry, voice(112 + number % 5, seed=number))
    assert home.states.get(select).state == "nobody"
    speakers = entry.runtime_data.speakers
    assert speakers.taught(TOM) == module.TEACH

    await say(home, entry, voice(114, seed=50))
    state = home.states.get(sensor)
    assert state.state == "Tom", state.attributes
    assert state.attributes["taught"] == {"Tom": "20/20", "Nora": "0/20"}
    assert state.attributes["satellite"] == "assist_satellite.echo"
    kitchen = ar.async_get(home).async_get_area_by_name("Kitchen").id
    assert speakers._rooms == {kitchen: {TOM: 1}}

    await say(home, entry, voice(230, seed=51))
    assert home.states.get(sensor).state == "Nora", home.states.get(sensor).attributes
    assert speakers.taught(NORA) == 0

    assert await home.config_entries.async_unload(entry.entry_id)
    kept = hass_storage["assist_butler.speakers"]["data"]
    # Neither words nor a voiceprint of somebody who did not agree
    assert "light" not in str(kept)
    assert "print" not in str(kept["log"])
    assert set(kept["prints"]) == {TOM}
    assert await home.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.speakers.taught(TOM) == module.TEACH
    assert await home.config_entries.async_remove(entry.entry_id)
    assert "assist_butler.speakers" not in hass_storage


async def test_others_do_not_teach(home, words, setup_butler):
    """The television is not learned as Tom."""
    entry = await setup_butler(**OPTIONS)
    await ready(entry)
    speakers = entry.runtime_data.speakers
    speakers.async_teach(TOM)
    for number in range(6):
        await say(home, entry, voice(115, seed=number))
    assert speakers.taught(TOM) == 6
    await say(home, entry, voice(240))
    await say(home, entry, voice(115, 0.4))
    assert speakers.taught(TOM) == 6
    await speakers.async_forget(TOM)
    assert speakers.taught(TOM) == 0
    assert speakers.teaching is None


async def test_words_always_work(home, words, setup_butler):
    """Whatever happens to the voices, the words arrive."""
    entry = await setup_butler(**OPTIONS)
    await ready(entry)
    speakers = entry.runtime_data.speakers
    speakers._process.kill()
    await speakers._process.wait()
    before = speakers.last
    entity = home.data["stt"].get_entity("stt.assist_butler")
    assert entity.supported_languages == ["en"]
    speakers.last = before
    # Fails in the background, once
    await speakers.async_heard(voice(115), None)
    assert not speakers.ready
    assert (await say(home, entry, voice(115))).text == "turn on the light"
    assert home.states.get("sensor.assist_butler_who_is_speaking").state == (
        "unavailable"
    )


async def test_other_one_is_gone(home, words, setup_butler):
    """An error, not a crash. And never in circles."""
    for engine in ("stt.gone", "stt.assist_butler"):
        entry = await setup_butler(**{**OPTIONS, "speech_engine": engine})
        entity = home.data["stt"].get_entity("stt.assist_butler")
        assert entity.supported_languages == []
        results = [
            result
            async for result in entity.async_process_audio_stream_with_progress(
                None, None
            )
        ]
        assert results == [stt.SpeechResult(None, stt.SpeechResultState.ERROR)]
        assert await home.config_entries.async_remove(entry.entry_id)


async def test_off(home, words, setup_butler):
    """Nothing is calculated, but assistants still hear."""
    entry = await setup_butler(**{**OPTIONS, "recognize": False})
    assert (await say(home, entry, voice(115))).text == "turn on the light"
    assert entry.runtime_data.speakers._process is None
    assert home.states.get("sensor.assist_butler_who_is_speaking") is None


async def test_nothing_without_it(home, setup_butler):
    """Whoever does not want this does not notice it."""
    await setup_butler()
    assert not home.states.async_entity_ids("stt")
    assert home.states.get("select.assist_butler_teach_a_voice") is None


async def test_wrong_model(home, words, setup_butler, aioclient_mock, caplog):
    """A file that is not the expected one is not used."""
    folder = Path(home.config.cache_path("assist_butler"))
    for model in module.MODELS.values():
        (folder / model["file"]).write_bytes(b"changed")
        aioclient_mock.get(module._SOURCE + model["file"], content=b"evil")
    entry = await setup_butler(**OPTIONS)
    async with asyncio.timeout(10):
        while "not the expected file" not in caplog.text:
            await asyncio.sleep(0.02)
    assert not entry.runtime_data.speakers.ready
    assert (await say(home, entry, voice(115))).text == "turn on the light"


async def test_settings(home, words, setup_butler):
    """The page, and that diagnostics do not tell who lives here."""
    entry = await setup_butler()
    step = await open_page(home, entry, "speakers")
    flows = home.config_entries.options
    wrong = {**OPTIONS, "high_voices": [TOM]}
    step = await flows.async_configure(step["flow_id"], wrong)
    assert step["errors"] == {"base": "both_voices"}
    step = await flows.async_configure(step["flow_id"], OPTIONS)
    assert step["type"] == "create_entry"
    await home.async_block_till_done()
    assert {k: entry.options[k] for k in OPTIONS} == OPTIONS
    await ready(entry)
    speakers = entry.runtime_data.speakers
    speakers._prints[TOM] = {name: [[1.0]] for name in MODELS}
    step = await open_page(home, entry, "speakers")
    await flows.async_configure(step["flow_id"], {**OPTIONS, "forget": [TOM]})
    await home.async_block_till_done()
    assert entry.runtime_data.speakers.taught(TOM) == 0
    assert "forget" not in entry.options
    result = await async_get_config_entry_diagnostics(home, entry)
    assert "person." not in str(result)
    assert "stt." not in str(result)
