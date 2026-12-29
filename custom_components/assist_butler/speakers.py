"""Who is speaking? For now it only looks, and changes nothing the butler does.

Three hints become one probability: how similar the voice is to the ones that
were taught, whether it is low or high, and who usually talks in that room.
Sound is never kept, and somebody who did not teach their voice has no voiceprint.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta
import hashlib
from importlib.util import find_spec
import json
import logging
import math
import os
from pathlib import Path
import struct
import sys
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_HIGH_VOICES, CONF_LOW_VOICES, CONF_RECOGNIZE, DOMAIN
from .dim import speaker_area

_LOGGER = logging.getLogger(__name__)

SIGNAL_SPEAKER = f"{DOMAIN}_speaker"
UNSURE = "unsure"

_SOURCE = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/"
)
# The first one decides, the other one is only there to compare.
# "middle": from which similarity on it is rather the same voice, for 0.8, 1.5
# and 3 seconds. Measured with 30 German voices in an echoing room
MODELS: dict[str, dict[str, Any]] = {
    "wespeaker": {
        "file": "wespeaker_en_voxceleb_resnet34_LM.onnx",
        "sha256": "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b",
        "middle": (0.26, 0.33, 0.39),
    },
    "campplus": {
        "file": "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
        "sha256": "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b",
        "middle": (0.30, 0.38, 0.46),
    },
}
MAIN = next(iter(MODELS))
_LENGTHS = (0.8, 1.5, 3.0)
# Measured was 19. Less, because a real room is not a recording
_SLOPE = 12.0
_MOST_VOICE = 4.0

# Between a low and a high voice, in hertz. Near it, it says nothing
_BETWEEN = 160
_NEAR = 0.12
# 9 to 1 at most. Less if the voice was taught, as it is partly the same hint
_MOST_PITCH = math.log(9)
_MOST_PITCH_TAUGHT = math.log(4)
# 4 to 1 at most, after a while
_MOST_ROOM = math.log(4)

# From which probability on somebody is called by name
SURE = 0.85
# How likely it is somebody who does not live here, if everybody was taught
_STRANGER = math.log(0.2)

TEACH = 20
ENOUGH = 5
TEACH_MINUTES = 20
_TEACH_SECONDS = 0.6
MAX_AUDIO = 10 * 16000 * 2
_WAITING = 2
_TIMEOUT = 20
KEEP_DAYS = 14
_MAX_LOG = 1000
_SAVE_DELAY = 30


def store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Where it is kept."""
    return Store(hass, 1, f"{DOMAIN}.speakers", private=True)


def residents(options: Mapping[str, Any]) -> list[str]:
    """Everybody who lives here, as person entities."""
    return list(
        dict.fromkeys(
            [*options.get(CONF_LOW_VOICES, []), *options.get(CONF_HIGH_VOICES, [])]
        )
    )


def similarity(own: list[list[float]], heard: list[float]) -> float:
    """How similar a voice is to what was taught, 1 is the same."""
    middle = [sum(column) for column in zip(*own, strict=True)]
    length = math.sqrt(sum(value * value for value in middle)) or 1
    return sum(a * b for a, b in zip(middle, heard, strict=True)) / length


def voice_hint(model: str, score: float, seconds: float) -> float:
    """What the similarity says. Short sentences are less similar to anything."""
    middle = MODELS[model]["middle"]
    if seconds <= _LENGTHS[0]:
        expected = middle[0]
    elif seconds >= _LENGTHS[-1]:
        expected = middle[-1]
    else:
        index = 0 if seconds < _LENGTHS[1] else 1
        part = (seconds - _LENGTHS[index]) / (_LENGTHS[index + 1] - _LENGTHS[index])
        expected = middle[index] + part * (middle[index + 1] - middle[index])
    return max(-_MOST_VOICE, min(_MOST_VOICE, _SLOPE * (score - expected)))


def pitch_hint(pitch: float | None, low: bool, taught: bool) -> float:
    """What it says that a voice is low or high."""
    if not pitch or abs(distance := math.log2(pitch / _BETWEEN)) < _NEAR:
        return 0.0
    most = _MOST_PITCH_TAUGHT if taught else _MOST_PITCH
    # Shared between "it fits" and "it does not"
    hint = max(-1.0, min(1.0, distance / 0.35)) * most / 2
    return -hint if low else hint


def room_hint(counts: Mapping[str, int], person: str, people: int) -> float:
    """What it says that somebody usually talks here."""
    share = (counts.get(person, 0) + 3) / (sum(counts.values()) + 3 * people)
    hint = math.log(share * people)
    return max(-_MOST_ROOM / 2, min(_MOST_ROOM / 2, hint))


def chances(hints: Mapping[str, float], taught: set[str]) -> dict[str, float]:
    """One probability for each. "" is somebody else, if everybody was taught."""
    everybody = dict(hints)
    if set(hints) <= taught:
        everybody[""] = _STRANGER
    total = sum(math.exp(value) for value in everybody.values())
    return {who: math.exp(value) / total for who, value in everybody.items()}


class Speakers:
    """Listens along, and says who it was."""

    def __init__(self, hass: HomeAssistant, options: Mapping[str, Any]) -> None:
        """Start with nothing."""
        self._hass = hass
        self._options = options
        self._store = store(hass)
        self._prints: dict[str, dict[str, list[list[float]]]] = {}
        self._rooms: dict[str, dict[str, int]] = {}
        self._log: list[dict[str, Any]] = []
        self._process: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._waiting = 0
        self._teach_until: datetime | None = None
        self.teaching: str | None = None
        self._stopped = False
        self.ready = False
        self.last: dict[str, Any] | None = None

    @property
    def active(self) -> bool:
        """Whether anybody wants this."""
        return bool(self._options.get(CONF_RECOGNIZE) and residents(self._options))

    async def async_load(self) -> None:
        """Read what was taught before. Forgets who does not live here any more."""
        data = await self._store.async_load() or {}
        people = residents(self._options)
        prints = data.get("prints", {})
        self._prints = {k: v for k, v in prints.items() if k in people}
        self._rooms = {
            room: {k: v for k, v in counts.items() if k in people}
            for room, counts in data.get("rooms", {}).items()
        }
        self._log = data.get("log", [])
        self._expire()
        if len(self._prints) != len(prints):
            await self.async_save()

    async def async_save(self) -> None:
        """Write now."""
        await self._store.async_save(self._data())

    @callback
    def _data(self) -> dict[str, Any]:
        return {"prints": self._prints, "rooms": self._rooms, "log": self._log}

    @callback
    def _expire(self) -> None:
        oldest = (dt_util.utcnow() - timedelta(days=KEEP_DAYS)).isoformat()
        self._log = [item for item in self._log if item["when"] > oldest][-_MAX_LOG:]

    @callback
    def _tell(self) -> None:
        async_dispatcher_send(self._hass, SIGNAL_SPEAKER)

    # --- Teaching ---

    def taught(self, person: str) -> int:
        """How many sentences of somebody are known."""
        return len(self._prints.get(person, {}).get(MAIN, []))

    @callback
    def async_teach(self, person: str | None) -> None:
        """The next sentences are all by this person."""
        self.teaching = person
        self._teach_until = dt_util.utcnow() + timedelta(minutes=TEACH_MINUTES)
        self._tell()

    async def async_forget(self, person: str) -> None:
        """Delete a voice."""
        self._prints.pop(person, None)
        if self.teaching == person:
            self.teaching = None
        await self.async_save()
        self._tell()

    @callback
    def _learn(self, person: str, found: dict[str, Any], scores: dict) -> bool:
        """Take it as an example. False if it was not one."""
        if found["seconds"] < _TEACH_SECONDS or set(found["models"]) != set(MODELS):
            return False
        # The television, or somebody else in the room
        if (
            self.taught(person) >= ENOUGH
            and voice_hint(MAIN, scores[MAIN].get(person, 0), found["seconds"]) < -1
        ):
            return False
        own = self._prints.setdefault(person, {model: [] for model in MODELS})
        for model, result in found["models"].items():
            own[model].append(result["print"])
        if self.taught(person) >= TEACH:
            self.teaching = None
        return True

    # --- Listening ---

    @callback
    def async_start(self) -> asyncio.Task[None] | None:
        """Get the models if needed, and start to calculate."""
        if not self.active:
            return None
        return self._hass.async_create_background_task(
            self._async_start(), f"{DOMAIN} speakers"
        )

    async def _async_start(self) -> None:
        folder = Path(self._hass.config.cache_path(DOMAIN))
        try:
            for model in MODELS.values():
                await self._async_download(folder / model["file"], model)
            async with self._lock:
                await self._async_run(folder)
        except (TimeoutError, OSError, ValueError, ImportError) as err:
            if self._stopped:  # The settings were saved again right away
                return
            _LOGGER.warning("Recognizing voices is not possible: %s", err)
        self._tell()

    async def _async_download(self, path: Path, model: Mapping[str, Any]) -> None:
        def right() -> bool:
            if not path.is_file():
                return False
            return hashlib.sha256(path.read_bytes()).hexdigest() == model["sha256"]

        if await self._hass.async_add_executor_job(right):
            return
        async with (
            asyncio.timeout(300),
            async_get_clientsession(self._hass).get(_SOURCE + model["file"]) as reply,
        ):
            if reply.status != 200:
                raise ValueError(f"{model['file']}: HTTP {reply.status}")
            data = await reply.read()
        if hashlib.sha256(data).hexdigest() != model["sha256"]:
            raise ValueError(f"{model['file']} is not the expected file")

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(data)
            part.replace(path)

        await self._hass.async_add_executor_job(write)

    async def _async_run(self, folder: Path) -> None:
        """Start the process. A fault in there cannot harm Home Assistant."""
        numpy = await self._hass.async_add_executor_job(find_spec, "numpy")
        if not numpy or not numpy.origin:
            raise ImportError("numpy is missing")
        self._process = await asyncio.create_subprocess_exec(
            sys.executable,
            # Our folder has files with the names of modules, like select.py
            "-P",
            str(Path(__file__).with_name("voiceprint.py")),
            *(f"{name}={folder / model['file']}" for name, model in MODELS.items()),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={
                **{k: v for k in ("PATH", "LANG") if (v := os.environ.get(k))},
                "PYTHONPATH": str(Path(numpy.origin).parent.parent),
                "PYTHONDONTWRITEBYTECODE": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "OMP_NUM_THREADS": "1",
            },
        )
        answer = await self._async_answer()
        if set(answer.get("ready", [])) != set(MODELS):
            raise ValueError("The models could not be read")
        self.ready = True

    async def _async_answer(self) -> dict[str, Any]:
        assert self._process and self._process.stdout
        async with asyncio.timeout(_TIMEOUT):
            line = await self._process.stdout.readline()
        if not line:
            raise ValueError("The process has ended")
        return json.loads(line)

    async def async_stop(self) -> None:
        """End the process, and keep what is known."""
        self._stopped = True
        self._end()
        if self._process:
            await self._process.wait()
        if self._prints or self._log:
            await self.async_save()

    @callback
    def _end(self) -> None:
        self.ready = False
        if self._process and self._process.returncode is None:
            self._process.kill()

    async def async_heard(self, audio: bytes, satellite: str | None) -> None:
        """Find out who that was. The answer does not wait for it."""
        if not self.ready or self._waiting >= _WAITING:
            return
        self._waiting += 1
        try:
            async with self._lock:
                if not self.ready:
                    return
                assert self._process and self._process.stdin
                self._process.stdin.write(struct.pack("<I", len(audio)) + audio)
                await self._process.stdin.drain()
                found = await self._async_answer()
        except (TimeoutError, OSError, ValueError) as err:
            _LOGGER.warning("Recognizing voices has stopped: %s", err)
            self._end()
            self._tell()
            return
        finally:
            self._waiting -= 1
        if "error" in found:
            _LOGGER.warning("A voice could not be examined: %s", found["error"])
            return
        self._judge(found, satellite)

    @callback
    def _judge(self, found: dict[str, Any], satellite: str | None) -> None:
        """Turn what was found into a name."""
        people = residents(self._options)
        taught = {person for person in people if self.taught(person) >= ENOUGH}
        entry = satellite and er.async_get(self._hass).async_get(satellite)
        room = (speaker_area(self._hass, entry.device_id) if entry else None) or ""
        counts = self._rooms.get(room, {})
        scores: dict[str, dict[str, float]] = {}
        results: dict[str, Any] = {}
        name = UNSURE
        seconds, pitch = found["seconds"], found["pitch"]
        low = self._options.get(CONF_LOW_VOICES, [])
        for model, result in found["models"].items():
            scores[model] = {
                person: similarity(self._prints[person][model], result["print"])
                for person in people
                if self.taught(person)
            }
            # Nobody to compare with, then a low voice alone says little
            voice = {
                person: pitch_hint(pitch, person in low, person in taught)
                + (
                    voice_hint(model, scores[model][person], seconds)
                    if person in taught
                    else 0
                )
                for person in people
            }
            rooms = {p: room_hint(counts, p, len(people)) for p in people}
            before = chances(voice, taught)
            after = chances({p: voice[p] + rooms[p] for p in people}, taught)
            best = max(after, key=after.__getitem__)
            # Leaving somebody out only works if a single one is left
            known = best and (best in taught or len(people) - len(taught) == 1)
            sure = bool(taught and known and after[best] >= SURE)
            results[model] = {
                "ms": result["ms"],
                "similar": {p: round(s, 3) for p, s in scores[model].items()},
                "voice_only": {p: round(c, 3) for p, c in before.items()},
                "chance": {p: round(c, 3) for p, c in after.items()},
                "name": best if sure else UNSURE,
            }
            if model == MAIN:
                name = results[model]["name"]
                # Only what is clear without the room, or it would prove itself
                if room and sure and before[best] >= SURE and not self.teaching:
                    mine = self._rooms.setdefault(room, {})
                    mine[best] = mine.get(best, 0) + 1
        taken = None
        if self.teaching and self._teach_until and dt_util.utcnow() > self._teach_until:
            self.teaching = None
        if self.teaching:
            person = self.teaching
            taken = self._learn(person, found, scores) and person
        self.last = {
            "when": dt_util.utcnow().isoformat(),
            "satellite": satellite,
            "seconds": seconds,
            "pitch": pitch,
            "name": name,
            "taught": taken,
            "models": results,
        }
        self._log.append(self.last)
        self._expire()
        self._store.async_delay_save(self._data, _SAVE_DELAY)
        self._tell()
