"""The acestep package runner: instrumental background beds with ACE-Step 1.5.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull). ``run`` refuses a caption that asks for voice, POSTs
``/release_task`` with an instrumental request, polls ``/query_result`` until
the server reports the job done, downloads the WAV from ``/v1/audio`` and
normalises it to -16 LUFS; ``verify`` measures each WAV's duration against
the piece's ``duration`` and its peak against silence; ``preview`` writes the
audio preview file; ``doctor`` checks the machine (an NVIDIA GPU, its VRAM
readable, no other model holding the GPU) plus the package (imports, the
pinned checkout, its checkpoints) at ``quick`` depth, and the server at
``full`` depth.

ACE-Step itself is an ``[engine.server]``: facet clones the pinned revision,
builds its venv and starts ``uvicorn acestep.api_server:app`` for the
duration of the verb, passing the free port and the base URL through
``{{port}}`` and ``FACET_SERVER_URL``. The checkpoints are backend-owned: the
server fetches them into the checkout's ``checkpoints/`` on first start.

Heavy imports go through ``importlib`` inside the functions, so a broken
environment still lets the doctor report *which* import fails.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tiers
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The one capability this package serves.
CAPABILITY = "acestep.bed"
#: The loudness the bed is normalised to under narration.
TARGET_LUFS = -16.0
#: What verify measures with, named for the record.
VERIFIER = "audiopreview"
#: A bed whose peak sits at or below this is silence, not music (manifest threshold).
PEAK_DBFS_MIN = -40.0
#: The duration a WAV may miss ``duration`` by (manifest threshold).
DURATION_TOLERANCE_S = 1.0
#: The fallback seed, steps and guidance the runner sends when a piece leaves them unset.
DEFAULT_SEED = 0
DEFAULT_STEPS = 8
DEFAULT_GUIDANCE = 7.0
#: Beats per bar the pinned server accepts, keyed by the metre a piece writes.
TIME_SIGNATURE_BEATS = {"2/4": "2", "3/4": "3", "4/4": "4", "6/8": "6"}
#: The caption words that ask for sung music; the lab discards it forever.
VOICE_WORDS = re.compile(
    r"\b(voice|vocal|vocalist|sing|singer|singing|sung|choir|lyrics|rap|chant|speech)\b",
    re.IGNORECASE,
)
#: The fix every failing doctor check names.
PULL_FIX = "facet pull acestep"
#: The server facet starts for the verb; the fallback is a port nothing owns.
DEFAULT_SERVER_URL = "http://127.0.0.1:8189"
HEALTH_TIMEOUT_S = 2.0
HEALTHY_STATUS = (200, 300)
#: Seconds one release/poll request gets, and how long a job may run.
REQUEST_TIMEOUT_S = 120.0
RESULT_TIMEOUT_S = 900.0
RESULT_POLL_S = 2.0
#: The status integers ``/query_result`` reports: 1 done, 2 failed.
STATUS_DONE = 1
STATUS_FAILED = 2
ERROR_TAIL_CHARS = 2000
FFMPEG_ERR_TAIL_CHARS = 400
NVIDIA_SMI_TIMEOUT_S = 4.0
MOMENTARY_STEP_S = 0.1
MOMENTARY_WINDOW_S = 0.4
#: Target-duration extension bounds and ffmpeg filter constants.
RENDER_DURATION_S = 30.0
TARGET_MIN_S = 30.0
TARGET_MAX_S = 300.0
SILENCE_THRESHOLD_DB = -50
SILENCE_MIN_S = 0.5
BODY_TRIM_MARGIN_S = 0.2
MIN_BODY_S = 3.0
CROSSFADE_S = 1.0
LIMITER_LIMIT = 0.88
FADE_OUT_S = 1.2
_SILENCE_TOKEN_RE = re.compile(r"silence_(start|end):\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")
#: Manifest model id -> the directory under the checkout's ``checkpoints/``.
CHECKPOINT_DIRS = {
    "acestep-v15-turbo": "acestep-v15-turbo",
    "acestep-vae": "vae",
}
#: Imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("numpy", "numpy"),
    ("pyloudnorm", "pyloudnorm"),
    ("soundfile", "soundfile"),
)


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity and the server pin."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    """The manifest's tool identity, so records name the real tool."""
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _audio() -> Any:
    """The registry's audio helpers, imported only when a verb needs them."""
    return importlib.import_module("facet_lib.audiopreview")


def _server_dir() -> Path:
    """The checkout ``facet pull`` made, under ``<home>/servers/<name>/<version>``.

    ``FACET_MODELS`` is ``<home>/models/direct``, so two parents reach the
    facet home; the checkout's own directory is named after the short rev.
    """
    home = Path(os.environ.get("FACET_MODELS", "")).parent.parent
    manifest = _manifest()
    rev = str(manifest["engine"]["server"]["rev"])
    return home / "servers" / str(manifest["name"]) / str(manifest["version"]) / rev[:12]


def _server_url() -> str:
    return os.environ.get("FACET_SERVER_URL", DEFAULT_SERVER_URL).rstrip("/")


def _require_instrumental(caption: str) -> None:
    """Refuse a caption that asks for voice: this lab's music is instrumental only."""
    match = VOICE_WORDS.search(caption)
    if match is None:
        return
    raise ValueError(
        f"caption asks for {match.group(0)!r}: music here is always instrumental, never sung; "
        "describe acoustic instruments and ask for "
        "'No drums, no percussion, no bass beat, no synthesizers'"
    )


def _post(path: str, payload: dict[str, Any], timeout: float = REQUEST_TIMEOUT_S) -> Any:
    """One JSON POST to the server, its decoded answer."""
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        _server_url() + path,
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:ERROR_TAIL_CHARS]
        raise RuntimeError(f"ACE-Step answered {error.code} on {path}: {detail}") from None


def _data(answer: Any) -> Any:
    """The payload inside ACE-Step's ``{data, code, error, ...}`` envelope."""
    return answer.get("data") if isinstance(answer, dict) else None


def _submit(
    caption: str,
    duration: float,
    sent: dict[str, Any],
    tier: str | None = None,
) -> str:
    """Queue one instrumental track; the server answers the task id that owns it."""
    resolved = tiers.tier_of(sent) if tier is None else tiers.tier_of({"tier": tier})
    body: dict[str, Any] = {
        "prompt": caption,
        "lyrics": "[Instrumental]",
        "audio_duration": duration,
        "audio_format": "wav",
        "model": tiers.model_for(resolved),
        "task_type": "text2music",
        "thinking": False,
        "seed": sent["seed"],
        "use_random_seed": False,
        "inference_steps": sent["steps"],
        "guidance_scale": sent["guidance"],
    }
    for flag in tiers.offload_args(resolved):
        body[flag] = True
    if "bpm" in sent:
        body["bpm"] = sent["bpm"]
    if "key" in sent:
        body["key_scale"] = sent["key"]
    if "time-signature" in sent:
        body["time_signature"] = TIME_SIGNATURE_BEATS[sent["time-signature"]]
    data = _data(_post("/release_task", body))
    task_id = data.get("task_id") if isinstance(data, dict) else None
    if not isinstance(task_id, str) or not task_id:
        raise RuntimeError("ACE-Step answered no task id")
    return task_id


def _first_file(item: dict[str, Any]) -> str:
    """The first audio URL of a finished job's result, or a failure naming it."""
    raw = item.get("result")
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        parsed = None
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        file = parsed[0].get("file")
        if isinstance(file, str) and file:
            return file
    raise RuntimeError(f"ACE-Step finished without an audio file: {str(raw)[:ERROR_TAIL_CHARS]}")


def _poll(task_id: str) -> str:
    """Poll ``/query_result`` every two seconds until status 1 (2 means failed)."""
    deadline = time.monotonic() + RESULT_TIMEOUT_S
    status: Any = "queued"
    while time.monotonic() < deadline:
        data = _data(_post("/query_result", {"task_id_list": [task_id]}))
        item = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else None
        if item is not None:
            status = item.get("status")
            if status == STATUS_DONE:
                return _first_file(item)
            if status == STATUS_FAILED:
                raise RuntimeError(f"{task_id}: ACE-Step failed: {item.get('result', '')}")
        time.sleep(RESULT_POLL_S)
    raise RuntimeError(f"{task_id}: ACE-Step did not finish within {RESULT_TIMEOUT_S:.0f} s")


def _download(url: str) -> bytes:
    """One GET of the served audio; the answer bytes are the WAV."""
    with urllib.request.urlopen(_server_url() + url, timeout=REQUEST_TIMEOUT_S) as response:
        return response.read()


def _properties(audio: Any, samples: Any, rate: int) -> dict[str, Any]:
    """The measured level record of one bed."""
    return {
        "duration_s": round(audio.duration_s(samples, rate), 3),
        "sample_rate_hz": int(rate),
        "lufs": round(audio.integrated_lufs(samples, rate), 2),
        "peak_dbfs": round(audio.peak_dbfs(samples), 2),
    }


def _parse_target(params: dict[str, Any], duration: float) -> float | None:
    """Validate optional ``target-duration`` (30 < t <= 300) and require ``duration == 30``."""
    raw = params.get("target-duration")
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(
            "target-duration must be a number greater than 30 and at most 300 "
            f"(30 < target-duration <= 300), got {raw!r}"
        )
    target = float(raw)
    if not math.isfinite(target) or target <= TARGET_MIN_S or target > TARGET_MAX_S:
        raise ValueError(
            "target-duration must be greater than 30 and at most 300 "
            f"(30 < target-duration <= 300), got {raw!r}"
        )
    if duration != RENDER_DURATION_S:
        raise ValueError(
            f"duration must be {RENDER_DURATION_S:.0f} when target-duration is set, got {duration}"
        )
    return target


def _require_ffmpeg() -> str:
    """Return the ffmpeg binary path or raise the package-manager error."""
    binary = shutil.which("ffmpeg")
    if binary is None:
        raise RuntimeError("ffmpeg is not on PATH; install it with your package manager")
    return binary


def _run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ffmpeg non-interactively; raise RuntimeError with stderr tail on failure."""
    done = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        tail = (done.stderr or "")[-FFMPEG_ERR_TAIL_CHARS:]
        raise RuntimeError(
            f"ffmpeg exited {done.returncode}: {tail}"
            if tail
            else f"ffmpeg exited {done.returncode}"
        )
    return done


def _silences(path: Path) -> list[tuple[float, float | None]]:
    """Detect silences (>= 0.5 s below -50 dB) in ``path`` with ffmpeg silencedetect."""
    done = _run_ffmpeg(
        [
            "-i",
            str(path),
            "-af",
            f"silencedetect=n={SILENCE_THRESHOLD_DB}dB:d={SILENCE_MIN_S}",
            "-f",
            "null",
            "-",
        ]
    )
    intervals: list[tuple[float, float | None]] = []
    open_start: float | None = None
    for match in _SILENCE_TOKEN_RE.finditer(done.stderr or ""):
        kind, raw_val = match.groups()
        value = float(raw_val)
        if kind == "start":
            if open_start is not None:
                intervals.append((open_start, None))
            open_start = value
        elif open_start is not None:
            intervals.append((open_start, value))
            open_start = None
    if open_start is not None:
        intervals.append((open_start, None))
    return intervals


def _body_window(silences: list[tuple[float, float | None]], dur: float) -> tuple[float, float]:
    """Return ``(start, end)`` of the usable musical body in a render."""
    if not silences:
        return 0.0, dur
    lead_start, lead_end = silences[0]
    if lead_start <= 0.0:
        if lead_end is None or lead_end >= dur:
            raise ValueError(f"render has too little music: silent from {lead_start:.2f} s to end")
        start = lead_end
        rest = silences[1:]
    else:
        start = 0.0
        rest = silences
    next_s = next((s for s, _ in rest if s >= start), None)
    end = next_s - BODY_TRIM_MARGIN_S if next_s is not None else dur
    body_len = end - start
    if body_len < MIN_BODY_S:
        first_s = next_s if next_s is not None else lead_start
        detail = (
            f"first silence starts at {lead_start:.2f} s, next at {next_s:.2f} s"
            if next_s is not None and next_s != lead_start
            else f"first silence starts at {first_s:.2f} s"
        )
        raise ValueError(
            f"render has too little music ({body_len:.2f} s < {MIN_BODY_S:.0f} s); {detail}"
        )
    return start, end


def _copy_count(body_s: float, target_s: float) -> int:
    """Number of body copies needed to reach ``target_s`` with 1 s crossfades."""
    return max(1, math.ceil((target_s + 0.5 - body_s) / (body_s - CROSSFADE_S)) + 1)


def _build_bed(render: Path, start: float, end: float, target: float, tmp: Path) -> Path:
    """Trim the body from ``render`` and chain copies with crossfade, limiter and fade-out."""
    body_path = tmp / "body.wav"
    _run_ffmpeg(
        [
            "-y",
            "-i",
            str(render),
            "-af",
            f"atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS",
            "-c:a",
            "pcm_s16le",
            str(body_path),
        ]
    )
    copies = _copy_count(end - start, target)
    bed_path = tmp / "bed.wav"
    inputs: list[str] = []
    for _ in range(copies):
        inputs.extend(["-i", str(body_path)])
    fade_start = max(0.0, target - FADE_OUT_S)
    tail_filter = (
        f"atrim=duration={target:.6f},asetpts=PTS-STARTPTS,"
        f"alimiter=limit={LIMITER_LIMIT}:level=false,"
        f"afade=t=out:st={fade_start:.6f}:d={FADE_OUT_S:.1f}[out]"
    )
    if copies == 1:
        filter_complex = f"[0:a]{tail_filter}"
    else:
        steps: list[str] = []
        prev = "[0:a]"
        for idx in range(1, copies):
            label = f"[m{idx}]"
            steps.append(f"{prev}[{idx}:a]acrossfade=d={CROSSFADE_S:.1f}:c1=tri:c2=tri{label}")
            prev = label
        steps.append(f"{prev}{tail_filter}")
        filter_complex = ";".join(steps)
    _run_ffmpeg(
        [
            "-y",
            *inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-c:a",
            "pcm_s16le",
            str(bed_path),
        ]
    )
    return bed_path


def _early_silence(path: Path, target: float) -> float | None:
    """First silence start strictly before the final fade-out window, or ``None``."""
    cutoff = target - FADE_OUT_S
    for start, _ in _silences(path):
        if start < cutoff:
            return start
    return None


def _extend_bed(audio: Any, render_path: Path, out_path: Path, target: float) -> tuple[Any, int]:
    """Build, normalise and silence-check a bed > 30 s inside a temporary directory."""
    samples, rate = audio.read_wav(render_path)
    render_dur = audio.duration_s(samples, rate)
    start, end = _body_window(_silences(render_path), render_dur)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_bed = _build_bed(render_path, start, end, target, Path(tmp))
        bed_samples, bed_rate = audio.read_wav(tmp_bed)
        bed_samples = audio.normalize(bed_samples, bed_rate, TARGET_LUFS)
        audio.write_wav(tmp_bed, bed_samples, bed_rate)
        early = _early_silence(tmp_bed, target)
        if early is not None:
            raise RuntimeError(
                f"bed has silence starting at {early:.2f} s before target fade-out "
                f"({target:.2f} s); run again with a different seed"
            )
        shutil.move(str(tmp_bed), str(out_path))
    return bed_samples, bed_rate


def _asset(
    path: Path,
    caption: str,
    name: str,
    duration: float,
    properties: dict[str, Any],
    sent: dict[str, Any],
    target: float | None = None,
) -> dict[str, Any]:
    """One bed's record: the written WAV, its level and its params."""
    params: dict[str, Any] = {
        "caption": caption,
        "name": name,
        "duration": duration,
        "seed": sent["seed"],
        "steps": sent["steps"],
        "guidance": sent["guidance"],
        "tier": sent["tier"],
    }
    if target is not None:
        params["target-duration"] = target
    for key in ("bpm", "key", "time-signature"):
        if key in sent:
            params[key] = sent[key]
    return {
        "file": path.name,
        "name": name,
        "kind": "audio",
        "mime": "audio/wav",
        "properties": properties,
        "params": params,
        "seed": sent["seed"],
        "inputs": [],
        "license": {"spdx": "MIT", "subject": "ACE-Step 1.5"},
    }


def _build_sent(params: dict[str, Any]) -> dict[str, Any]:
    """Extract server parameters from ``req.inputs`` with defaults applied."""
    sent: dict[str, Any] = {
        "seed": int(params.get("seed", DEFAULT_SEED)),
        "steps": int(params.get("steps", DEFAULT_STEPS)),
        "guidance": float(params.get("guidance", DEFAULT_GUIDANCE)),
        "tier": tiers.tier_of(params),
    }
    if params.get("bpm") is not None:
        sent["bpm"] = int(params["bpm"])
    if params.get("key") is not None:
        sent["key"] = str(params["key"])
    if params.get("time-signature") is not None:
        sent["time-signature"] = str(params["time-signature"])
    return sent


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    params = dict(req.inputs)
    caption = str(params["caption"])
    name = str(params["name"])
    duration = float(params["duration"])
    target = _parse_target(params, duration)
    _require_instrumental(caption)
    if target is not None:
        _require_ffmpeg()
    sent = _build_sent(params)
    audio = _audio()
    path = req.out_dir / f"{name}.wav"
    if target is None:
        path.write_bytes(_download_asset(caption, duration, sent))
        samples, rate = audio.read_wav(path)
        samples = audio.normalize(samples, rate, TARGET_LUFS)
        audio.write_wav(path, samples, rate)
    else:
        render_path = req.out_dir / f"{name}.render.wav"
        try:
            render_path.write_bytes(_download_asset(caption, duration, sent))
            samples, rate = _extend_bed(audio, render_path, path, target)
        finally:
            render_path.unlink(missing_ok=True)
    properties = _properties(audio, samples, rate)
    print(
        f"{path.name} ok ({properties['duration_s']:.1f} s; "
        f"{properties['lufs']:.1f} LUFS, peak {properties['peak_dbfs']:.1f} dBFS)",
        flush=True,
    )
    return {
        "tool": _tool(),
        "assets": [_asset(path, caption, name, duration, properties, sent, target)],
    }


def _download_asset(caption: str, duration: float, sent: dict[str, Any]) -> bytes:
    """Queue, wait and fetch one track's bytes."""
    return _download(_poll(_submit(caption, duration, sent, tiers.tier_of(sent))))


def _verify_one(
    audio: Any, path: Path, expected: float, check_silence: bool = False
) -> dict[str, Any]:
    """One WAV passes when its duration matches, it is louder than silence, and no early silence."""
    thresholds = {
        "duration_tolerance_s": DURATION_TOLERANCE_S,
        "peak_dbfs_min": PEAK_DBFS_MIN,
    }
    try:
        samples, rate = audio.read_wav(path)
        measured = audio.duration_s(samples, rate)
        peak = audio.peak_dbfs(samples)
        early = _early_silence(path, expected) if check_silence else None
    except (OSError, ValueError, RuntimeError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": VERIFIER,
        }
    passed = (
        abs(measured - expected) <= DURATION_TOLERANCE_S and peak > PEAK_DBFS_MIN and early is None
    )
    metrics: dict[str, Any] = {"duration_s": round(measured, 3), "peak_dbfs": round(peak, 2)}
    if early is not None:
        metrics["reason"] = (
            f"silence starting at {early:.2f} s before target fade-out ({expected:.2f} s)"
        )
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": VERIFIER,
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    duration = float(params["duration"])
    target = _parse_target(params, duration)
    if target is not None:
        _require_ffmpeg()
    audio = _audio()
    expected = target if target is not None else duration
    return {
        "assets": [
            _verify_one(audio, path, expected, check_silence=target is not None)
            for path in req.assets
        ]
    }


def _preview_data(audio: Any, path: Path) -> dict[str, Any]:
    """The audio schema's fields, normalised to the bed's target loudness."""
    samples, rate = audio.read_wav(path)
    duration = audio.duration_s(samples, rate)
    lufs = audio.integrated_lufs(samples, rate)
    peak = audio.peak_dbfs(samples)
    summary = f"{path.stem} · {duration:.1f} s · {lufs:.1f} LUFS · peak {peak:.1f} dBFS"
    return {
        "preview": 1,
        "kind": "audio",
        "summary": summary[:160],
        "duration_s": round(duration, 3),
        "sample_rate_hz": int(rate),
        "channels": audio.channels(samples),
        "waveform": audio.waveform(samples),
        "loudness": {
            "integrated_lufs": round(lufs, 2),
            "peak_dbfs": round(peak, 2),
            "target_lufs": TARGET_LUFS,
            "momentary": {
                "step_s": MOMENTARY_STEP_S,
                "window_s": MOMENTARY_WINDOW_S,
                "lufs": audio.momentary(samples, int(rate)),
            },
        },
        "silences": audio.silences(samples, int(rate)),
        "clipped_samples": audio.clipped_samples(samples),
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    audio = _audio()
    entries: list[dict[str, Any]] = []
    for path in req.assets:
        preview_name = f"{path.name}.preview.json"
        data = _preview_data(audio, path)
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _nvidia_smi(*args: str) -> subprocess.CompletedProcess[str] | None:
    """One nvidia-smi query, or ``None`` when the command cannot run."""
    try:
        return subprocess.run(
            ["nvidia-smi", *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=NVIDIA_SMI_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _healthy(url: str) -> bool:
    """True when ``url`` answers 2xx within the short health timeout."""
    try:
        with urllib.request.urlopen(url, timeout=HEALTH_TIMEOUT_S) as response:
            status: int = response.status
            return HEALTHY_STATUS[0] <= status < HEALTHY_STATUS[1]
    except (OSError, ValueError):
        return False


def _doctor_gpu() -> dict[str, Any]:
    """nvidia-smi sees an NVIDIA GPU."""
    done = _nvidia_smi("-L")
    if done is None:
        return _check("gpu", False, "nvidia-smi cannot run", "install the NVIDIA driver")
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    ok = done.returncode == 0 and bool(lines)
    detail = lines[0] if ok else f"nvidia-smi exited {done.returncode} with no GPU"
    return _check("gpu", ok, detail, "install the NVIDIA driver")


def _doctor_vram() -> dict[str, Any]:
    """The GPU's VRAM is readable; the detail names total and free per GPU."""
    done = _nvidia_smi("--query-gpu=memory.total,memory.free", "--format=csv,noheader")
    if done is None or done.returncode != 0:
        return _check("vram", False, "nvidia-smi cannot read VRAM", "install the NVIDIA driver")
    rows = [row.strip() for row in done.stdout.splitlines() if row.strip()]
    if not rows:
        return _check("vram", False, "nvidia-smi reports no VRAM", "check nvidia-smi")
    return _check("vram", True, "; ".join(rows))


def _doctor_gpu_free() -> dict[str, Any]:
    """No other process holds GPU memory: one model at a time."""
    if _healthy(_server_url() + "/health"):
        return _check("gpu_free", True, "the server facet started owns the GPU")
    done = _nvidia_smi("--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader")
    if done is None:
        return _check("gpu_free", False, "nvidia-smi cannot list compute apps", "check nvidia-smi")
    users = [line for line in done.stdout.splitlines() if line.strip()]
    ok = done.returncode == 0 and not users
    detail = "no other process holds GPU memory" if ok else "; ".join(users[:3])
    return _check("gpu_free", ok, detail, "stop the other GPU job: one model at a time")


def _doctor_imports() -> dict[str, Any]:
    """The imports the runner leans on, each with its version."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', _version(distribution))}")
        except Exception as exc:  # catch-all: one broken import must not hide the rest
            broken.append(f"{module_name}: {exc}")
    detail = "; ".join(broken) if broken else ", ".join(found)
    return _check("imports", not broken, detail, PULL_FIX)


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_checkout() -> dict[str, Any]:
    """The pinned checkout exists with its ``acestep/api_server.py``."""
    checkout = _server_dir()
    ok = (checkout / "acestep" / "api_server.py").is_file()
    detail = f"ACE-Step checkout at {checkout}" if ok else f"{checkout}: no acestep/api_server.py"
    return _check("checkout", ok, detail, PULL_FIX)


def _doctor_models() -> dict[str, Any]:
    """Checkpoints are pending until ACE-Step fetches them on the first run."""
    root = _server_dir() / "checkpoints"
    present: list[str] = []
    pending: list[str] = []
    for model_id, folder in CHECKPOINT_DIRS.items():
        if (root / folder).is_dir():
            present.append(model_id)
        else:
            pending.append(model_id)
    if not pending:
        return _check("models", True, f"checkpoints for {', '.join(present)}")
    parts: list[str] = []
    if present:
        parts.append(f"checkpoints for {', '.join(present)}")
    parts.append(f"pending: {', '.join(pending)}")
    parts.append(
        "ACE-Step downloads the pending checkpoints into the checkout"
        " on the first run, about 11 GB; the first run needs network"
    )
    return _check("models", True, "; ".join(parts))


def _doctor_server() -> dict[str, Any]:
    """Full depth: the server facet started for the doctor answers /health."""
    url = _server_url() + "/health"
    ok = _healthy(url)
    detail = f"{url} answers" if ok else f"{url} does not answer"
    return _check("server", ok, detail, "run a piece so facet starts ACE-Step; check its log")


def _free_vram_mib() -> int | None:
    """The most free VRAM of any GPU in MiB, or ``None`` when unreadable."""
    done = _nvidia_smi("--query-gpu=memory.free", "--format=csv,noheader")
    if done is None or done.returncode != 0:
        return None
    sizes: list[int] = []
    for row in done.stdout.splitlines():
        match = re.search(r"(\d+)", row)
        if match is not None:
            sizes.append(int(match.group(1)))
    return max(sizes) if sizes else None


def _doctor_tier(inputs: dict[str, Any]) -> dict[str, Any]:
    """The XL tier's 12 GB VRAM requirement, with offload; 2b always passes."""
    try:
        tier = tiers.tier_of(inputs)
    except ValueError as exc:
        return _check("tier", False, str(exc), "set tier to 2b or xl")
    if tier != "xl":
        return _check("tier", True, "tier 2b needs no extra VRAM")
    free = _free_vram_mib()
    need = tiers.XL_MIN_VRAM_GB
    if free is not None and tiers.vram_ok(free, tier):
        return _check("tier", True, f"tier xl with offload: {free} MiB free of {need} GB needed")
    detail = (
        f"XL needs >={need} GB VRAM with offload"
        + (f", only {free} MiB free" if free is not None else ", free VRAM unreadable")
        + "; use tier 2b fallback"
    )
    return _check("tier", False, detail, PULL_FIX)


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [
        _doctor_gpu(),
        _doctor_vram(),
        _doctor_gpu_free(),
        _doctor_tier(dict(req.inputs)),
        _doctor_imports(),
        _doctor_checkout(),
        _doctor_models(),
    ]
    if req.depth == "full":
        checks.append(_doctor_server())
    return {"checks": checks}


runner.main()
