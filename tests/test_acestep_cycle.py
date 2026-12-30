"""The acestep pull/start/run/stop cycle, with no facetmedia import and no GPU.

The test stands in for the core where it can: it clones the manifest's repo
through a scratch git remote (``git url.<base>.insteadOf``), builds the
checkout at ``<home>/servers/acestep/<version>/<rev[:12]>`` with its
``main.py``, substitutes the free port into the manifest's own launch argv
and starts that argv, then runs the package's runner as a subprocess against
a stub ``facet_runner_sdk``, a stub ``facet_lib.audiopreview`` and the real
``lib.comfyclient`` bridged onto ``facet_lib`` on ``PYTHONPATH``. The stub
ComfyUI answers ``/system_stats``, ``/prompt``, ``/history`` and ``/view``
with a canned 30 s WAV and records the posted graph, so the test can prove
the fixed lyrics, the caption in tags, the four model files and the
downloaded file.

The refusal test needs no server: the caption is rejected before any request.
The doctor test sees a canned ``nvidia-smi``, the linked checkpoints and the
four facet-owned model files at their exact byte counts.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "acestep"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
SERVER = MANIFEST["engine"]["server"]
PREVIEW_SCHEMA: dict[str, Any] = json.loads(
    (ROOT / "schemas" / "preview" / "audio.schema.json").read_text(encoding="utf-8")
)

CAPTION = (
    "Lively Baroque chamber orchestra, bright strings and harpsichord, "
    "acoustic instruments only. No drums, no percussion, no bass beat, "
    "no synthesizers."
)
NAME = "cama-clasica"
DURATION = 30.0
RATE_HZ = 16000
DURATION_TOLERANCE_S = 1.0
PEAK_DBFS_MIN = -40.0
#: The fixed six-part structure every piece renders, whatever the caption.
FIXED_LYRICS = "[Intro]\n\n[Verse]\n\n[Chorus]\n\n[Bridge]\n\n[Chorus]\n\n[Outro]"
#: The four facet-owned checkpoints, id -> exact byte count.
MODEL_BYTES = {
    "acestep-turbo-unet": 4787825604,
    "acestep-qwen-06b-clip": 1191588248,
    "acestep-qwen-17b-clip": 3708523360,
    "acestep-vae": 337431732,
}
STEP_COUNT_2B = 8
CFG_2B = 1
STEP_COUNT_XL = 12
CFG_XL = 7
#: The fixed encode knobs every piece renders with.
ENCODE_CFG = 2
ENCODE_TEMPERATURE = 0.85
#: The waveform bins the audio preview schema fixes.
WAVEFORM_BINS = 1200
#: The caption that asks for the sung music the lab discarded forever.
VOICE_CAPTION = "A warm female singer ballad with piano and soft strings."
#: The bed defaults the runner sends when a piece leaves them unset.
DEFAULT_SEED = 0
#: The full set of inputs the second cycle test sends.
FULL_SEED = 7
FULL_BPM = 120
FULL_KEY = "C major"
FULL_TIME_SIGNATURE = "4/4"
FULL_STEPS = 16
FULL_GUIDANCE = 3.5
PULL_FIX = "facet pull acestep"
START_TIMEOUT_S = 15.0
OK = 200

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

#: The checkout's main.py: the stub ComfyUI the runner drives.
STUB_MAIN = """
import json
import math
import os
import sys
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

LOG = Path(os.environ["STUB_LOG"])
WAV = Path(os.environ["STUB_WAV"])
SECONDS = int(os.environ.get("STUB_SECONDS", "30"))
RATE = int(os.environ.get("STUB_RATE", "16000"))
PROMPT_ID = "stub-prompt"


def _write_wav():
    if WAV.exists():
        return
    one = bytearray()
    for index in range(RATE):
        value = int(0.4 * math.sin(2 * math.pi * 220 * index / RATE) * 32767)
        one += value.to_bytes(2, "little", signed=True)
    with wave.open(str(WAV), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(bytes(one) * SECONDS)


def _append(body):
    with open(LOG, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(body) + "\\n")


HISTORY = {
    PROMPT_ID: {
        "status": {"status_str": "success", "completed": True},
        "outputs": {
            "save": {
                "audio": [
                    {"filename": "stub.wav", "subfolder": "", "type": "output"}
                ]
            }
        },
    }
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return None

    def send_body(self, body, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        target = urlparse(self.path)
        if target.path == "/system_stats":
            self.send_body(b'{"devices": []}', "application/json")
            return
        if target.path.startswith("/history/"):
            self.send_body(json.dumps(HISTORY).encode(), "application/json")
            return
        if target.path == "/view":
            self.send_body(WAV.read_bytes(), "audio/wav")
            return
        self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        _append(json.loads(self.rfile.read(length).decode()))
        if self.path == "/prompt":
            answer = {"prompt_id": PROMPT_ID}
            self.send_body(json.dumps(answer).encode(), "application/json")
            return
        self.send_error(404)


def main():
    LOG.touch()
    _write_wav()
    argv = sys.argv[1:]
    port = 8188
    for flag, value in zip(argv, argv[1:]):
        if flag == "--port":
            port = int(value)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
"""

#: The shared ComfyUI client, bridged from the registry onto ``facet_lib``.
STUB_COMFYCLIENT = """
import os
import sys

sys.path.insert(0, os.environ["FACET_REGISTRY_ROOT"])
from lib.comfyclient import *
"""

#: A stub facet_lib.audiopreview: the measurement the runner leans on, stdlib
#: plus numpy, so the cycle needs neither soundfile nor pyloudnorm installed.
STUB_AUDIO = """
import math
import wave

import numpy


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

#: The two imports the doctor proves that the test environment lacks.
STUB_DIST = '"""Stub distribution the package environment provides."""\n\n__version__ = "0.0.0"\n'

#: A canned nvidia-smi: one GPU, one VRAM row, no compute apps.
FAKE_GPU_LINE = "GPU 00000000:01:00.0 NVIDIA GeForce RTX 3050"
FAKE_GPU_MEMORY = "8192 MiB, 7854 MiB"
FAKE_GPU_FREE = "7854 MiB"
FAKE_NVIDIA_SMI = """#!/bin/sh
case "$*" in
  *"-L"*) printf '%s\\n' "$FAKE_GPU_LINE" ;;
  *"memory.total"*) printf '%s\\n' "$FAKE_GPU_MEMORY" ;;
  *"memory.free"*) printf '%s\\n' "$FAKE_GPU_FREE" ;;
  *"query-compute-apps"*) printf '' ;;
esac
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env)


def _checkout_path(home: Path) -> Path:
    return home / "servers" / "acestep" / MANIFEST["version"] / SERVER["rev"][:12]


def _clone(tmp_path: Path) -> Path:
    """The checkout at the path the runner derives, fetched through a scratch remote."""
    home = tmp_path / "home"
    remote = tmp_path / "remote"
    remote.mkdir()
    (remote / "main.py").write_text(STUB_MAIN, encoding="utf-8")
    (remote / "requirements.txt").write_text("", encoding="utf-8")
    _git(remote, "init", "--quiet")
    _git(remote, "add", ".")
    _git(
        remote,
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "--quiet",
        "-m",
        "stub",
    )
    checkout = _checkout_path(home)
    checkout.mkdir(parents=True)
    env = {
        **os.environ,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.file://{remote}.insteadOf",
        "GIT_CONFIG_VALUE_0": SERVER["repo"],
    }
    _git(checkout, "init", "--quiet", env=env)
    _git(checkout, "remote", "add", "origin", SERVER["repo"], env=env)
    _git(checkout, "fetch", "--quiet", "--depth", "1", "origin", "HEAD", env=env)
    _git(checkout, "checkout", "--quiet", "--detach", "FETCH_HEAD", env=env)
    return checkout


def _model_files(tmp_path: Path) -> dict[str, str]:
    """The four facet-owned checkpoints as sparse files at their exact byte counts."""
    models = tmp_path / "models"
    models.mkdir(exist_ok=True)
    paths: dict[str, str] = {}
    rows = {
        "acestep-turbo-unet": "acestep_v1.5_turbo.safetensors",
        "acestep-qwen-06b-clip": "qwen_0.6b_ace15.safetensors",
        "acestep-qwen-17b-clip": "qwen_1.7b_ace15.safetensors",
        "acestep-vae": "ace_1.5_vae.safetensors",
    }
    for model_id, size in MODEL_BYTES.items():
        path = models / rows[model_id]
        with open(path, "wb") as stream:
            stream.truncate(size)
        paths[model_id] = str(path)
    return paths


def _stub_dir(tmp_path: Path) -> Path:
    """The PYTHONPATH stub: SDK, facet_lib and the two dist stubs."""
    folder = tmp_path / "stub"
    folder.mkdir()
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "pyloudnorm.py").write_text(STUB_DIST, encoding="utf-8")
    (folder / "soundfile.py").write_text(STUB_DIST, encoding="utf-8")
    facet_lib = folder / "facet_lib"
    facet_lib.mkdir()
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "audiopreview.py").write_text(STUB_AUDIO, encoding="utf-8")
    (facet_lib / "comfyclient.py").write_text(STUB_COMFYCLIENT, encoding="utf-8")
    return folder


def _launch(checkout: Path, port: int, log: Path, wav: Path) -> subprocess.Popen[str]:
    """Start the manifest's own launch argv with the free port substituted."""
    venv_bin = checkout / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    python = venv_bin / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    argv = [token.replace("{{port}}", str(port)) for token in SERVER["launch"]]
    env = {
        **os.environ,
        "PATH": str(venv_bin) + os.pathsep + os.environ["PATH"],
        "STUB_LOG": str(log),
        "STUB_WAV": str(wav),
        "STUB_SECONDS": str(int(DURATION)),
    }
    return subprocess.Popen(
        argv,
        cwd=checkout,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _wait_healthy(url: str, timeout_s: float = START_TIMEOUT_S) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/system_stats", timeout=1) as response:
                if response.status == OK:
                    return True
        except OSError:
            time.sleep(0.05)
    return False


def _request(
    verb: str,
    out: Path,
    piece: Path,
    inputs: dict[str, object],
    assets: tuple[Path, ...] = (),
    models: dict[str, str] | None = None,
) -> dict[str, object]:
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "acestep.bed",
        "inputs": dict(inputs),
        "out_dir": str(out),
        "piece_dir": str(piece),
        "models": dict(models) if models is not None else {},
        "assets": [str(path) for path in assets],
    }


def _call(
    stub_dir: Path,
    verb: str,
    request: dict[str, object],
    tmp_path: Path,
    env: dict[str, str],
) -> tuple[dict[str, Any], str]:
    input_path = tmp_path / f"{verb}-request.json"
    result_path = tmp_path / f"{verb}-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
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
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(result_path.read_text(encoding="utf-8")), done.stdout


def _environment(stub_dir: Path, home: Path, url: str) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "FACET_REGISTRY_ROOT": str(ROOT),
        "FACET_MODELS": str(home / "models" / "direct"),
        "FACET_SERVER_URL": url,
    }


def _read_lines(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _missing_required(data: object, schema: dict[str, Any], prefix: str = "") -> list[str]:
    """Every key a schema's ``required`` lists, missing from ``data``."""
    if not isinstance(data, dict):
        return [prefix or "<root>"]
    missing = [f"{prefix}{key}" for key in schema.get("required", []) if key not in data]
    for key, child in schema.get("properties", {}).items():
        if key in data and isinstance(child, dict) and "properties" in child:
            missing += _missing_required(data[key], child, f"{prefix}{key}.")
    return missing


def _run_cycle(
    tmp_path: Path, inputs: dict[str, object] | None = None
) -> tuple[dict[str, Any], str, Path, Path, Path]:
    """One run against the stub server: result, stdout, post log, output dir, checkout."""
    stub_dir = _stub_dir(tmp_path)
    checkout = _clone(tmp_path)
    home = tmp_path / "home"
    log = tmp_path / "posts.jsonl"
    wav = tmp_path / "stub.wav"
    out = tmp_path / "out"
    out.mkdir()
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    process = _launch(checkout, port, log, wav)
    try:
        assert _wait_healthy(url), "the stub ComfyUI never became healthy"
        if inputs is None:
            inputs = {"caption": CAPTION, "name": NAME, "duration": DURATION}
        request = _request("run", out, tmp_path, inputs, models=_model_files(tmp_path))
        result, printed = _call(
            stub_dir, "run", request, tmp_path, _environment(stub_dir, home, url)
        )
    finally:
        process.terminate()
        process.wait(timeout=10)
    return result, printed, log, out, checkout


def test_the_cycle_composes_limits_and_records(tmp_path: Path) -> None:
    result, printed, log, out, checkout = _run_cycle(tmp_path)
    asset = result["assets"][0]
    assert asset["file"] == f"{NAME}.wav"
    assert (asset["kind"], asset["mime"]) == ("audio", "audio/wav")
    assert asset["params"] == {
        "caption": CAPTION,
        "name": NAME,
        "duration": DURATION,
        "seed": DEFAULT_SEED,
        "seeds_tried": [DEFAULT_SEED],
        "steps": STEP_COUNT_2B,
        "guidance": CFG_2B,
        "tier": "2b",
    }
    assert asset["license"] == {"spdx": "MIT", "subject": "ACE-Step 1.5"}
    assert asset["seed"] == DEFAULT_SEED
    properties = asset["properties"]
    assert properties["sample_rate_hz"] == RATE_HZ
    assert abs(properties["duration_s"] - DURATION) <= DURATION_TOLERANCE_S
    assert properties["peak_dbfs"] <= -1.0
    assert properties["peak_dbfs"] > PEAK_DBFS_MIN
    assert (out / f"{NAME}.wav").is_file()
    assert f"{NAME}.wav ok" in printed
    assert result["tool"]["name"] == "ACE-Step 1.5"

    posts = _read_lines(log)
    assert len(posts) == 1
    graph = posts[0]["prompt"]
    assert graph["unet"] == {
        "class_type": "UNETLoader",
        "inputs": {"unet_name": "acestep_v1.5_turbo.safetensors", "weight_dtype": "default"},
    }
    clip = graph["clip"]
    assert clip["class_type"] == "DualCLIPLoader"
    assert clip["inputs"]["clip_name1"] == "qwen_0.6b_ace15.safetensors"
    assert clip["inputs"]["clip_name2"] == "qwen_1.7b_ace15.safetensors"
    assert clip["inputs"]["type"] == "ace"
    encode = graph["encode"]["inputs"]
    assert encode["tags"] == CAPTION
    assert encode["lyrics"] == FIXED_LYRICS
    assert encode["language"] == "en"
    assert encode["generate_audio_codes"] is True
    assert encode["cfg_scale"] == ENCODE_CFG
    assert encode["temperature"] == ENCODE_TEMPERATURE
    sampler = graph["sampler"]["inputs"]
    assert sampler["seed"] == DEFAULT_SEED
    assert sampler["steps"] == STEP_COUNT_2B
    assert sampler["cfg"] == CFG_2B
    assert sampler["sampler_name"] == "euler"
    assert sampler["scheduler"] == "simple"
    assert graph["latent"]["inputs"]["seconds"] == DURATION
    assert graph["save"]["inputs"]["filename_prefix"] == NAME
    linked = checkout / "models" / "diffusion_models" / "acestep_v1.5_turbo.safetensors"
    assert linked.is_symlink()


def test_the_cycle_sends_every_set_input(tmp_path: Path) -> None:
    result, _printed, log, _out, _checkout = _run_cycle(
        tmp_path,
        {
            "caption": CAPTION,
            "name": NAME,
            "duration": DURATION,
            "seed": FULL_SEED,
            "bpm": FULL_BPM,
            "key": FULL_KEY,
            "time-signature": FULL_TIME_SIGNATURE,
            "steps": FULL_STEPS,
            "guidance": FULL_GUIDANCE,
        },
    )
    asset = result["assets"][0]
    assert asset["seed"] == FULL_SEED
    assert asset["params"] == {
        "caption": CAPTION,
        "name": NAME,
        "duration": DURATION,
        "seed": FULL_SEED,
        "seeds_tried": [FULL_SEED],
        "steps": FULL_STEPS,
        "guidance": FULL_GUIDANCE,
        "bpm": FULL_BPM,
        "key": FULL_KEY,
        "time-signature": FULL_TIME_SIGNATURE,
        "tier": "2b",
    }
    posts = _read_lines(log)
    assert len(posts) == 1
    graph = posts[0]["prompt"]
    sampler = graph["sampler"]["inputs"]
    assert sampler["seed"] == FULL_SEED
    assert sampler["steps"] == FULL_STEPS
    assert sampler["cfg"] == FULL_GUIDANCE
    encode = graph["encode"]["inputs"]
    assert encode["bpm"] == FULL_BPM
    assert encode["key"] == FULL_KEY
    assert encode["timesignature"] == FULL_TIME_SIGNATURE


def test_verify_and_preview_read_the_written_bed(tmp_path: Path) -> None:
    result, _printed, _log, out, _checkout = _run_cycle(tmp_path)
    stub_dir = tmp_path / "stub"
    home = tmp_path / "home"
    env = _environment(stub_dir, home, "http://127.0.0.1:1")
    inputs = {"caption": CAPTION, "name": NAME, "duration": DURATION}
    clip = out / f"{NAME}.wav"

    verdict, _ = _call(
        stub_dir,
        "verify",
        _request("verify", out, tmp_path, inputs, (clip,)),
        tmp_path,
        env,
    )
    passed = verdict["assets"][0]
    assert passed["passed"] is True
    assert passed["thresholds"] == {
        "duration_tolerance_s": DURATION_TOLERANCE_S,
        "peak_dbfs_min": PEAK_DBFS_MIN,
    }
    assert passed["metrics"]["interior_silence_s"] == 0.0
    assert passed["verifier"] == "audiopreview"

    wrong, _ = _call(
        stub_dir,
        "verify",
        _request("verify", out, tmp_path, {**inputs, "duration": 5.0}, (clip,)),
        tmp_path,
        env,
    )
    assert wrong["assets"][0]["passed"] is False

    _call(
        stub_dir,
        "preview",
        _request("preview", out, tmp_path, inputs, (clip,)),
        tmp_path,
        env,
    )
    data = json.loads((out / f"{NAME}.wav.preview.json").read_text(encoding="utf-8"))
    assert _missing_required(data, PREVIEW_SCHEMA) == []
    assert set(data) == set(PREVIEW_SCHEMA["required"])
    assert data["kind"] == "audio"
    assert data["loudness"]["target_lufs"] is None
    assert len(data["waveform"]["max"]) == WAVEFORM_BINS
    assert result["assets"][0]["properties"]["sample_rate_hz"] == RATE_HZ


def test_a_voice_caption_is_refused_before_the_server(tmp_path: Path) -> None:
    """The sung-music verdict: exit 1 naming the word, and no /prompt."""
    stub_dir = _stub_dir(tmp_path)
    checkout = _clone(tmp_path)
    home = tmp_path / "home"
    log = tmp_path / "posts.jsonl"
    out = tmp_path / "out"
    out.mkdir()
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    process = _launch(checkout, port, log, tmp_path / "stub.wav")
    try:
        assert _wait_healthy(url), "the stub ComfyUI never became healthy"
        request = _request(
            "run",
            out,
            tmp_path,
            {"caption": VOICE_CAPTION, "name": NAME, "duration": DURATION},
        )
        input_path = tmp_path / "refused-request.json"
        result_path = tmp_path / "refused-result.json"
        input_path.write_text(json.dumps(request), encoding="utf-8")
        done = subprocess.run(
            [
                sys.executable,
                str(PACKAGE / "runner.py"),
                "run",
                "--input",
                str(input_path),
                "--result",
                str(result_path),
            ],
            env=_environment(stub_dir, home, url),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        output = done.stdout + done.stderr
        assert done.returncode != 0
        assert "singer" in output
        assert "always instrumental" in output
        assert not result_path.exists()
        assert _read_lines(log) == []
        assert not (out / f"{NAME}.wav").exists()
    finally:
        process.terminate()
        process.wait(timeout=10)


def _doctor(
    tmp_path: Path,
    stub_dir: Path,
    home: Path,
    inputs: dict[str, object] | None = None,
    depth: str = "quick",
    url: str = "http://127.0.0.1:1",
) -> dict[str, Any]:
    """The doctor verb on a canned nvidia-smi, the checkout and the linked models."""
    machine = tmp_path / "fake-path"
    machine.mkdir(exist_ok=True)
    (machine / "nvidia-smi").write_text(FAKE_NVIDIA_SMI, encoding="utf-8")
    os.chmod(machine / "nvidia-smi", 0o755)
    out = tmp_path / "doctor-out"
    out.mkdir(exist_ok=True)
    request = {
        "protocol": 1,
        "verb": "doctor",
        "capability": "acestep.bed",
        "depth": depth,
        "inputs": dict(inputs) if inputs is not None else {},
        "out_dir": str(out),
        "piece_dir": str(tmp_path),
        "models": _model_files(tmp_path),
        "assets": [],
    }
    input_path = tmp_path / "doctor-request.json"
    result_path = tmp_path / "doctor-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "FACET_REGISTRY_ROOT": str(ROOT),
        "FACET_MODELS": str(home / "models" / "direct"),
        "FAKE_GPU_LINE": FAKE_GPU_LINE,
        "FAKE_GPU_MEMORY": FAKE_GPU_MEMORY,
        "FACET_SERVER_URL": url,
        "PATH": str(machine) + os.pathsep + os.environ["PATH"],
    }
    done = subprocess.run(
        [
            sys.executable,
            str(PACKAGE / "runner.py"),
            "doctor",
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
    return json.loads(result_path.read_text(encoding="utf-8"))


def test_the_doctor_reports_the_machine_and_the_four_models(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    checkout = _clone(tmp_path)
    assert checkout.is_dir()
    home = tmp_path / "home"
    result = _doctor(tmp_path, stub_dir, home)
    checks = {check["name"]: check for check in result["checks"]}
    assert set(checks) == {"gpu", "gpu_free", "models", "licenses", "checkout", "tier"}
    assert checks["tier"]["ok"] is True
    assert checks["gpu"]["ok"] is True
    assert checks["gpu"]["detail"] == FAKE_GPU_LINE
    assert checks["gpu_free"]["ok"] is True
    assert checks["licenses"]["ok"] is True
    assert checks["checkout"]["ok"] is True
    assert checks["models"]["ok"] is True
    assert "4 model(s) present" in checks["models"]["detail"]


def test_the_doctor_fails_a_model_with_the_wrong_bytes(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    _clone(tmp_path)
    home = tmp_path / "home"
    models = _model_files(tmp_path)
    first = next(iter(models))
    Path(models[first]).write_bytes(b"too short")
    out = tmp_path / "doctor-out"
    out.mkdir(exist_ok=True)
    request = {
        "protocol": 1,
        "verb": "doctor",
        "capability": "acestep.bed",
        "depth": "quick",
        "inputs": {},
        "out_dir": str(out),
        "piece_dir": str(tmp_path),
        "models": models,
        "assets": [],
    }
    input_path = tmp_path / "broken-request.json"
    result_path = tmp_path / "broken-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    machine = tmp_path / "fake-path"
    machine.mkdir(exist_ok=True)
    (machine / "nvidia-smi").write_text(FAKE_NVIDIA_SMI, encoding="utf-8")
    os.chmod(machine / "nvidia-smi", 0o755)
    env = {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "FACET_REGISTRY_ROOT": str(ROOT),
        "FACET_MODELS": str(home / "models" / "direct"),
        "PATH": str(machine) + os.pathsep + os.environ["PATH"],
    }
    done = subprocess.run(
        [
            sys.executable,
            str(PACKAGE / "runner.py"),
            "doctor",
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
    checks = {
        check["name"]: check
        for check in json.loads(result_path.read_text(encoding="utf-8"))["checks"]
    }
    assert checks["models"]["ok"] is False
    assert first in checks["models"]["detail"]
    assert checks["models"]["fix"] == PULL_FIX


def test_the_full_doctor_probes_the_server(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    checkout = _clone(tmp_path)
    home = tmp_path / "home"
    log = tmp_path / "posts.jsonl"
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    process = _launch(checkout, port, log, tmp_path / "stub.wav")
    try:
        assert _wait_healthy(url), "the stub ComfyUI never became healthy"
        result = _doctor(tmp_path, stub_dir, home, depth="full", url=url)
    finally:
        process.terminate()
        process.wait(timeout=10)
    checks = {check["name"]: check for check in result["checks"]}
    assert checks["server"]["ok"] is True


def test_the_xl_tier_renders_through_the_same_contract(tmp_path: Path) -> None:
    """The xl tier posts 12 steps and cfg 7 and verifies the same way."""
    result, _printed, log, out, _checkout = _run_cycle(
        tmp_path,
        {"caption": CAPTION, "name": NAME, "duration": DURATION, "tier": "xl"},
    )
    asset = result["assets"][0]
    assert asset["params"]["tier"] == "xl"
    assert asset["params"]["steps"] == STEP_COUNT_XL
    assert asset["params"]["guidance"] == CFG_XL
    assert asset["license"] == {"spdx": "MIT", "subject": "ACE-Step 1.5"}
    properties = asset["properties"]
    assert abs(properties["duration_s"] - DURATION) <= DURATION_TOLERANCE_S
    assert properties["peak_dbfs"] > PEAK_DBFS_MIN

    posts = _read_lines(log)
    assert len(posts) == 1
    sampler = posts[0]["prompt"]["sampler"]["inputs"]
    assert sampler["steps"] == STEP_COUNT_XL
    assert sampler["cfg"] == CFG_XL

    stub_dir = tmp_path / "stub"
    home = tmp_path / "home"
    env = _environment(stub_dir, home, "http://127.0.0.1:1")
    inputs = {"caption": CAPTION, "name": NAME, "duration": DURATION, "tier": "xl"}
    verdict, _ = _call(
        stub_dir,
        "verify",
        _request("verify", out, tmp_path, inputs, (out / f"{NAME}.wav",)),
        tmp_path,
        env,
    )
    assert verdict["assets"][0]["passed"] is True


def test_the_doctor_refuses_xl_below_12gb_naming_the_2b_fallback(tmp_path: Path) -> None:
    """The canned 8 GB machine fails the xl tier check with the 2b fallback."""
    stub_dir = _stub_dir(tmp_path)
    checkout = _clone(tmp_path)
    assert checkout.is_dir()
    home = tmp_path / "home"
    result = _doctor(tmp_path, stub_dir, home, {"tier": "xl"})
    tier = {check["name"]: check for check in result["checks"]}["tier"]
    assert tier["ok"] is False
    assert "XL needs >=12 GB VRAM" in tier["detail"]
    assert "2b" in tier["detail"]
    assert tier["fix"] == PULL_FIX
