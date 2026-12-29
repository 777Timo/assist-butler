"""Turns speech into a voiceprint: a list of numbers that is similar for the same voice.

Runs as a process of its own, with one core and a low priority, so that Home
Assistant never waits for it. Therefore it knows nothing about Home Assistant and
needs only numpy. There is no onnxruntime for the system Home Assistant runs on.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import struct
import sys
import time
from typing import Any

import numpy as np

RATE = 16000
_FRAME = 400
_HOP = 160
# Shorter than this there is nothing to compare
MIN_SECONDS = 0.3


# --- Reading the model file. It is a protobuf, of which we need very little ---


def _varint(data: memoryview, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7


def _fields(data: memoryview) -> dict[int, list[Any]]:
    """All fields of a message: numbers as they are, the rest as bytes."""
    found: dict[int, list[Any]] = {}
    at = 0
    while at < len(data):
        key, at = _varint(data, at)
        kind = key & 7
        value: Any
        if kind == 0:
            value, at = _varint(data, at)
        elif kind == 2:
            size, at = _varint(data, at)
            value, at = data[at : at + size], at + size
        elif kind in (1, 5):
            size = 8 if kind == 1 else 4
            value, at = data[at : at + size], at + size
        else:
            raise ValueError(f"Unexpected field in the model: {kind}")
        found.setdefault(key >> 3, []).append(value)
    return found


def _signed(value: int) -> int:
    return value - (1 << 64) if value >> 63 else value


def _numbers(values: list[Any]) -> list[int]:
    """Whole numbers, whether packed or not."""
    result = []
    for value in values:
        if isinstance(value, int):
            result.append(_signed(value))
            continue
        at = 0
        while at < len(value):
            number, at = _varint(value, at)
            result.append(_signed(number))
    return result


def _tensor(data: memoryview) -> tuple[str, np.ndarray]:
    fields = _fields(data)
    kind = {1: np.float32, 7: np.int64}[fields[2][0]]
    array = np.frombuffer(fields[9][0], kind).reshape(_numbers(fields.get(1, [])))
    return bytes(fields.get(8, [b""])[0]).decode(), array


def _attribute(data: memoryview) -> tuple[str, Any]:
    fields = _fields(data)
    name = bytes(fields[1][0]).decode()
    match fields[20][0]:
        case 1:
            return name, struct.unpack("<f", fields[2][0])[0]
        case 2:
            return name, _signed(fields[3][0])
        case 4:
            return name, _tensor(fields[5][0])[1]
        case 7:
            return name, _numbers(fields.get(8, []))
    return name, None


# --- Calculating ---


def _conv(x: np.ndarray, w: np.ndarray, b: np.ndarray | None, a: dict) -> np.ndarray:
    if a.get("group", 1) != 1:
        raise ValueError("Grouped convolutions are not supported")
    strides, dilations, pads = a["strides"], a["dilations"], a["pads"]
    flat = x.ndim == 3
    if flat:
        x, w = x[:, :, None], w[:, :, None]
        strides, dilations = [1, *strides], [1, *dilations]
        pads = [0, pads[0], 0, pads[1]]
    x = np.pad(x[0], ((0, 0), (pads[0], pads[2]), (pads[1], pads[3])))
    out, channels, high, wide = w.shape
    rows = (x.shape[1] - dilations[0] * (high - 1) - 1) // strides[0] + 1
    columns = (x.shape[2] - dilations[1] * (wide - 1) - 1) // strides[1] + 1
    parts = np.empty((channels, high, wide, rows, columns), np.float32)
    for i in range(high):
        for j in range(wide):
            top, left = i * dilations[0], j * dilations[1]
            parts[:, i, j] = x[
                :,
                top : top + strides[0] * (rows - 1) + 1 : strides[0],
                left : left + strides[1] * (columns - 1) + 1 : strides[1],
            ]
    y = w.reshape(out, -1) @ parts.reshape(channels * high * wide, -1)
    y = y.reshape(1, out, rows, columns)
    if b is not None:
        y += b[None, :, None, None]
    return y[:, :, 0] if flat else y


def _norm(x: np.ndarray, scale, bias, mean, var, epsilon: float) -> np.ndarray:
    shape = (1, -1) + (1,) * (x.ndim - 2)
    x = (x - mean.reshape(shape)) / np.sqrt(var.reshape(shape) + epsilon)
    return x * scale.reshape(shape) + bias.reshape(shape)


def _pool(x: np.ndarray, size: int) -> np.ndarray:
    return np.stack(
        [x[..., at : at + size].mean(-1) for at in range(0, x.shape[-1], size)], -1
    )


def _slice(x: np.ndarray, start, end, axes, steps) -> np.ndarray:
    cut = [slice(None)] * x.ndim
    for axis, first, last, step in zip(axes, start, end, steps, strict=True):
        cut[int(axis)] = slice(int(first), int(last), int(step))
    return x[tuple(cut)]


def _shape(x: np.ndarray, shape: np.ndarray) -> np.ndarray:
    return x.reshape([x.shape[i] if n == 0 else int(n) for i, n in enumerate(shape)])


def _divide(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return x / y if x.dtype.kind == "f" else x // y


def _axes(axes: np.ndarray) -> tuple[int, ...]:
    return tuple(int(axis) for axis in axes)


_STEPS: dict[str, Callable[..., np.ndarray]] = {
    "Add": lambda a, x, y: x + y,
    "AveragePool": lambda a, x: _pool(x, a["kernel_shape"][0]),
    "BatchNormalization": lambda a, *x: _norm(*x, a["epsilon"]),
    "Cast": lambda a, x: x.astype(np.float32),
    "Concat": lambda a, *x: np.concatenate(
        [np.atleast_1d(part) for part in x], axis=a["axis"]
    ),
    "ConstantOfShape": lambda a, x: np.full(_axes(x), a["value"][0]),
    "Conv": lambda a, x, w, b=None: _conv(x, w, b, a),
    "Div": lambda a, x, y: _divide(x, y),
    "Equal": lambda a, x, y: x == y,
    "Expand": lambda a, x, shape: np.broadcast_to(
        x, np.broadcast_shapes(x.shape, _axes(shape))
    ),
    "Flatten": lambda a, x: x.reshape(x.shape[0], -1),
    "Gather": lambda a, x, at: np.take(x, at, axis=a.get("axis", 0)),
    "Gemm": lambda a, x, w, b: x @ (w.T if a.get("transB") else w) + b,
    "Mul": lambda a, x, y: x * y,
    "ReduceMean": lambda a, x: x.mean(
        axis=tuple(a["axes"]), keepdims=bool(a["keepdims"])
    ),
    "ReduceProd": lambda a, x: np.prod(x, keepdims=bool(a["keepdims"])),
    "Relu": lambda a, x: np.maximum(x, 0),
    "Reshape": lambda a, x, shape: _shape(x, shape),
    "Shape": lambda a, x: np.array(x.shape, np.int64),
    "Sigmoid": lambda a, x: 1 / (1 + np.exp(-x)),
    "Slice": lambda a, x, start, end, axes, steps: _slice(x, start, end, axes, steps),
    "Sqrt": lambda a, x: np.sqrt(x),
    "Squeeze": lambda a, x, axes: np.squeeze(x, _axes(axes)),
    "Sub": lambda a, x, y: x - y,
    "Transpose": lambda a, x: x.transpose(a["perm"]),
    "Unsqueeze": lambda a, x, axes: np.expand_dims(x, _axes(axes)),
    "Where": lambda a, x, y, z: np.where(x, y, z),
}


class Model:
    """A neural network, read from an ONNX file."""

    def __init__(self, path: Path) -> None:
        """Read it. Raises if there is a step in it that we do not know."""
        graph = _fields(_fields(memoryview(path.read_bytes()))[7][0])
        self._known = dict(_tensor(raw) for raw in graph.get(5, []))
        self._input = bytes(_fields(graph[11][0])[1][0]).decode()
        self._output = bytes(_fields(graph[12][0])[1][0]).decode()
        self._steps = []
        for raw in graph[1]:
            node = _fields(raw)
            attributes = dict(_attribute(item) for item in node.get(5, []))
            output = bytes(node[2][0]).decode()
            kind = bytes(node[4][0]).decode()
            if kind == "Constant":
                self._known[output] = attributes["value"]
                continue
            names = [bytes(name).decode() for name in node.get(1, [])]
            self._steps.append((_STEPS[kind], attributes, names, output))
        # What is needed for the last time where, so memory is given back
        last = {n: i for i, step in enumerate(self._steps) for n in step[2]}
        self._done: dict[int, list[str]] = {}
        for name, index in last.items():
            if name not in self._known and name != self._output:
                self._done.setdefault(index, []).append(name)

    def __call__(self, features: np.ndarray) -> np.ndarray:
        """The voiceprint, with length 1."""
        values: dict[str, np.ndarray] = {self._input: features[None]}
        for index, (step, attributes, names, output) in enumerate(self._steps):
            args = [
                values[name] if name in values else self._known[name] for name in names
            ]
            result = np.asarray(step(attributes, *args))
            if result.dtype == np.float64:
                result = result.astype(np.float32)
            values[output] = result
            for name in self._done.get(index, []):
                del values[name]
        vector = values[self._output][0]
        return vector / np.linalg.norm(vector)


# --- Listening ---


def _frames(sound: np.ndarray, size: int, hop: int) -> np.ndarray:
    count = 1 + (len(sound) - size) // hop
    return sound[np.arange(size)[None] + hop * np.arange(count)[:, None]]


def _mel(hertz: Any) -> Any:
    return 1127 * np.log(1 + hertz / 700)


def features(sound: np.ndarray, bands: int = 80) -> np.ndarray:
    """How loud each pitch is, every 10 ms. The way the models were trained."""
    frames = _frames(sound.astype(np.float64), _FRAME, _HOP)
    frames = frames - frames.mean(1, keepdims=True)
    frames = np.concatenate(
        [frames[:, :1] * 0.03, frames[:, 1:] - 0.97 * frames[:, :-1]], 1
    )
    turn = 2 * np.pi * np.arange(_FRAME) / (_FRAME - 1)
    power = np.abs(np.fft.rfft(frames * (0.5 - 0.5 * np.cos(turn)) ** 0.85, 512)) ** 2
    low, high = _mel(20), _mel(RATE / 2)
    step = (high - low) / (bands + 1)
    edges = low + step * np.arange(bands + 2)[:, None]
    mel = _mel(np.arange(257) * RATE / 512)
    weights = np.maximum(
        0, np.minimum((mel - edges[:-2]) / step, (edges[2:] - mel) / step)
    )
    weights[:, 256] = 0
    loud = np.log(np.maximum(power @ weights.T, 1.19e-7)).astype(np.float32)
    return loud - loud.mean(0)


def speech(sound: np.ndarray) -> tuple[np.ndarray, float]:
    """From the first to the last word, and how many seconds of it are speech."""
    if len(sound) < 2 * _HOP:
        return sound[:0], 0.0
    loud = np.sqrt((_frames(sound, _HOP, _HOP) ** 2).mean(1))
    limit = max(
        2.5 * np.percentile(loud, 10) if loud.min() < loud.max() / 4 else 0,
        0.12 * np.percentile(loud, 97),
        1e-4,
    )
    where = np.flatnonzero(loud > limit)
    if not len(where):
        return sound[:0], 0.0
    first, last = max(0, where[0] - 5), where[-1] + 6
    return sound[first * _HOP : last * _HOP], len(where) * _HOP / RATE


def pitch(sound: np.ndarray) -> float | None:
    """How high the voice is, in hertz. None if that is not clear."""
    size = 640
    if len(sound) < size:
        return None
    # The voice itself is low, everything above only disturbs
    spectrum = np.fft.rfft(sound)
    hertz = np.fft.rfftfreq(len(sound), 1 / RATE)
    spectrum[(hertz < 60) | (hertz > 900)] = 0
    frames = _frames(np.fft.irfft(spectrum, len(sound)), size, _HOP)
    power = np.sqrt((frames**2).mean(1))
    frames = frames[power > 0.4 * np.percentile(power, 90)]
    window = np.hanning(size)
    own = np.fft.irfft(np.abs(np.fft.rfft(window, 2 * size)) ** 2)[:size]
    same = np.fft.irfft(np.abs(np.fft.rfft(frames * window, 2 * size, axis=1)) ** 2)
    same = same[:, :size] / own[:size] / np.maximum(same[:, :1] / own[0], 1e-12)
    short, long = RATE // 320, RATE // 70
    part = same[:, short:long]
    best = part.max(1)
    # The shortest that is nearly as good, otherwise it is an octave too low
    at = short + np.argmax(part >= 0.9 * best[:, None], axis=1)
    # From the slope to the top of it
    top = [
        lag + int(np.argmax(row[lag : lag + 12]))
        for row, lag in zip(same, at, strict=True)
    ]
    clear = np.array(top)[best > 0.6]
    return float(RATE / np.median(clear)) if len(clear) >= 8 else None


def examine(sound: np.ndarray, models: dict[str, Model]) -> dict[str, Any]:
    """Everything there is to know about something that was said."""
    sound, seconds = speech(sound)
    result: dict[str, Any] = {"seconds": round(seconds, 2), "pitch": None, "models": {}}
    if seconds < MIN_SECONDS or len(sound) < 2 * _FRAME:
        return result
    high = pitch(sound)
    result["pitch"] = high and round(high)
    for name, model in models.items():
        start = time.perf_counter()
        vector = model(features(sound))
        result["models"][name] = {
            "ms": round((time.perf_counter() - start) * 1000),
            "print": [round(float(value), 5) for value in vector],
        }
    return result


def main() -> None:
    """Answer one line for each piece of audio: 4 bytes length, then 16 bit mono."""
    if hasattr(os, "nice"):
        os.nice(10)
    models = {}
    for item in sys.argv[1:]:
        name, _, path = item.partition("=")
        models[name] = Model(Path(path))
    source, target = sys.stdin.buffer, sys.stdout
    print(json.dumps({"ready": list(models)}), file=target, flush=True)
    while len(head := source.read(4)) == 4:
        data = source.read(struct.unpack("<I", head)[0])
        sound = np.frombuffer(data[: len(data) // 2 * 2], "<i2") / np.float32(32768)
        try:
            result = examine(sound, models)
        except (ValueError, IndexError, FloatingPointError) as err:
            result = {"error": f"{type(err).__name__}: {err}"}
        print(json.dumps(result), file=target, flush=True)


if __name__ == "__main__":
    main()
