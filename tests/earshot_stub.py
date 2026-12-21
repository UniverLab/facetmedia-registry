"""Shared subprocess harness for the earshot suite: no network, no GPU.

Stands in for the package environment: a stub ``facet_runner_sdk``, a
stub ``facet_lib.audiopreview`` (the same wave+numpy measurement the
moss cycle uses, so the suite needs neither soundfile nor pyloudnorm),
and an optional ``sitecustomize`` that turns every socket creation into
a loud failure. Both ``test_earshot_cycle`` and ``test_earshot_verify``
build on this module.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "earshot"

DESCRIPTION = "Rain falling on a window with distant thunder, steady and soft"
NAME = "rain-window"
SECONDS = 2.0
TARGET_LUFS = -23.0
LUFS_TOL = 1.0
RATE_HZ = 48000
DURATION_TOL_S = 0.01
FLOAT_TOL = 0.05
DEFAULT_SEED = 0
OVERRIDE_SEED = 7
MAX_SECONDS = 30
PULL_FIX = "facet pull earshot"
TOOL_NAME = "earshot"
#: The waveform bins the audio preview schema fixes.
WAVEFORM_BINS = 1200

#: The pull-time SDK surface the runner touches; the real one is copied in.
STUB_SDK = """
import json
import sys
from pathlib import Path


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]
        self._models = {str(k): Path(str(v)) for k, v in (data.get("models") or {}).items()}

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))

    def model_path(self, model_id):
        return self._models[model_id]


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

#: A stub facet_lib.audiopreview: the measurement the runner leans on,
#: stdlib plus numpy, so the suite needs neither soundfile nor pyloudnorm.
STUB_AUDIO = """
import math
import wave

import numpy

PEAK_CAP_DBFS = -1.0


def read_wav(path):
    with wave.open(str(path), "rb") as reader:
        rate = reader.getframerate()
        count = reader.getnchannels()
        raw = reader.readframes(reader.getnframes())
    data = numpy.frombuffer(raw, dtype="<i2").astype(numpy.float64) / 32768.0
    if count > 1:
        data = data.reshape(-1, count)
    return data, rate


def write_wav(path, samples, rate):
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    pcm = (numpy.clip(mono, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(int(rate))
        writer.writeframes(pcm.tobytes())


def duration_s(samples, rate):
    return len(samples) / rate if rate else 0.0


def _db(level):
    return 20.0 * math.log10(level) if level > 0 else -160.0


def integrated_lufs(samples, rate):
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    return _db(float(numpy.sqrt(numpy.mean(numpy.square(mono))))) if len(mono) else -160.0


def peak_dbfs(samples):
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    return _db(float(numpy.max(numpy.abs(mono)))) if len(mono) else -160.0


def normalize(samples, rate, target_lufs):
    gain_db = target_lufs - integrated_lufs(samples, rate)
    headroom_db = -1.0 - peak_dbfs(samples)
    applied = min(gain_db, headroom_db)
    return samples * (10.0 ** (applied / 20.0))


def channels(samples):
    return 1 if samples.ndim == 1 else int(samples.shape[1])


def waveform(samples):
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    if len(mono) == 0:
        return {"bins": 1200, "min": [0.0] * 1200, "max": [0.0] * 1200}
    edges = numpy.linspace(0, len(mono), 1201).astype(int)
    mins = []
    maxs = []
    for index in range(1200):
        start = edges[index]
        chunk = mono[start:max(edges[index + 1], start + 1)]
        mins.append(round(float(numpy.min(chunk)), 6))
        maxs.append(round(float(numpy.max(chunk)), 6))
    return {"bins": 1200, "min": mins, "max": maxs}


def momentary(samples, rate):
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    window = int(0.4 * rate)
    step = max(int(0.1 * rate), 1)
    curve = []
    for start in range(0, len(mono), step):
        value = integrated_lufs(mono[start:start + window], rate)
        curve.append(round(value, 2) if value > -70.0 else None)
    return curve


def silences(samples, rate):
    return []


def clipped_samples(samples):
    mono = samples if samples.ndim == 1 else samples.mean(axis=1)
    return int(numpy.count_nonzero(numpy.abs(mono) >= 10 ** (-0.1 / 20.0)))
"""

#: A sitecustomize that turns every socket creation into a loud failure,
#: proving the offline run makes no network calls.
STUB_NO_NETWORK = """
import socket


def _blocked(*args, **kwargs):
    raise RuntimeError("network is blocked in this test")


socket.socket = _blocked
socket.create_connection = _blocked
"""

#: A stub distribution the package environment provides: presence and a
#: version, without the real third-party package installed.
STUB_DIST = '"""Stub distribution the package environment provides."""\n\n__version__ = "0.0.0"\n'


def stub_dir(tmp_path: Path, offline: bool = False) -> Path:
    """The PYTHONPATH stub: SDK, facet_lib.audiopreview, optional socket block."""
    folder = tmp_path / "stub"
    folder.mkdir(exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "soundfile.py").write_text(STUB_DIST, encoding="utf-8")
    (folder / "pyloudnorm.py").write_text(STUB_DIST, encoding="utf-8")
    if offline:
        (folder / "sitecustomize.py").write_text(STUB_NO_NETWORK, encoding="utf-8")
    facet_lib = folder / "facet_lib"
    facet_lib.mkdir(exist_ok=True)
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "audiopreview.py").write_text(STUB_AUDIO, encoding="utf-8")
    return folder


def environment(stub: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """The subprocess environment: stub first on the path, plus extras."""
    env = {**os.environ, "PYTHONPATH": str(stub)}
    if extra:
        env.update(extra)
    return env


def request(
    verb: str,
    out: Path,
    piece: Path,
    inputs: dict[str, object],
    assets: tuple[Path, ...] = (),
    depth: str = "quick",
) -> dict[str, object]:
    """One runner request document for the stub SDK."""
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "earshot.sfx",
        "depth": depth,
        "inputs": dict(inputs),
        "out_dir": str(out),
        "piece_dir": str(piece),
        "models": {},
        "assets": [str(path) for path in assets],
    }


def inputs(**overrides: object) -> dict[str, object]:
    """The rain-window piece with optional field overrides."""
    merged: dict[str, object] = {"description": DESCRIPTION, "seconds": SECONDS, "name": NAME}
    merged.update(overrides)
    return merged


def call(
    stub: Path,
    verb: str,
    payload: dict[str, object],
    tmp_path: Path,
    env: dict[str, str],
    tag: str,
) -> tuple[dict[str, Any], str]:
    """One verb against the stubs; asserts exit zero and returns result and stdout."""
    input_path = tmp_path / f"{tag}-{verb}-request.json"
    result_path = tmp_path / f"{tag}-{verb}-result.json"
    input_path.write_text(json.dumps(payload), encoding="utf-8")
    done = subprocess.run(
        [
            sys.executable,
            str(PACKAGE / "runner.py"),
            verb,
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(result_path.read_text(encoding="utf-8")), done.stdout


def missing_required(data: object, schema: dict[str, Any], prefix: str = "") -> list[str]:
    """Every key a schema's ``required`` lists, missing from ``data``."""
    if not isinstance(data, dict):
        return [prefix or "<root>"]
    missing = [f"{prefix}{key}" for key in schema.get("required", []) if key not in data]
    for key, child in schema.get("properties", {}).items():
        if key in data and isinstance(child, dict) and "properties" in child:
            missing += missing_required(data[key], child, f"{prefix}{key}.")
    return missing
