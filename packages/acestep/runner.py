"""The acestep package runner: instrumental background beds with ACE-Step 1.5.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull). ``run`` fills the package's ``ace15`` ComfyUI flow and
submits it to the ComfyUI server facet starts for the verb, downloads the
rendered WAV, limits its peak to -1 dBFS and retries with the next seed when
ffmpeg hears an interior silence; ``verify`` measures each WAV's duration and
peak against the piece's ``duration`` and reports interior silence; ``preview``
writes the audio preview file; ``doctor`` checks the machine and the pinned
ComfyUI checkout at ``quick`` depth, and the server at ``full`` depth.

ComfyUI itself is an ``[engine.server]``: facet clones the pinned revision,
builds its venv and starts ``main.py`` for the duration of the verb, passing
the free port and the base URL through ``{{port}}`` and ``FACET_SERVER_URL``.
The four ACE-Step checkpoints are facet-owned model files, linked into the
checkout's ``models/`` before the run.

Heavy imports go through ``importlib`` inside the functions, so a broken
environment still lets the doctor report *which* import fails.
"""

from __future__ import annotations

import importlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tiers
from facet_runner_sdk import Request, Runner

runner = Runner()

#: This package's directory, so the flow loads from ``flows/`` beside this file.
PACKAGE_DIR = Path(__file__).parent
#: The one capability this package serves.
CAPABILITY = "acestep.bed"
#: The ComfyUI flow this package runs, copied from the lab's ACE-Step graph.
FLOW_NAME = "ace15"
#: The fixed structure every piece renders, whatever the caption.
FIXED_LYRICS = "[Intro]\n\n[Verse]\n\n[Chorus]\n\n[Bridge]\n\n[Chorus]\n\n[Outro]"
#: A bed whose peak sits at or above this is limited down to it (manifest threshold).
PEAK_CEILING_DBFS = -1.0
#: A bed whose peak sits at or below this is silence, not music (manifest threshold).
PEAK_DBFS_MIN = -40.0
#: The duration a WAV may miss ``duration`` by (manifest threshold).
DURATION_TOLERANCE_S = 1.0
#: The fallback seed the runner sends when a piece leaves it unset.
DEFAULT_SEED = 0
#: How long one ComfyUI job may run before the runner gives up on it.
WAIT_S = 900.0
#: Interior-silence attempts: the first seed, then three retries.
MAX_ATTEMPTS = 4
#: Interior silence is a stretch at or below this level...
INTERIOR_SILENCE_DB = -45
#: ...lasting at least this long; a stretch ending at the file end is trailing.
INTERIOR_SILENCE_MIN_S = 2.0
#: A silence ending this close to the file end counts as trailing, not interior.
TRAIL_TOLERANCE_S = 0.5
#: The metres a piece may write; the flow carries the string itself through.
TIME_SIGNATURES = ("2/4", "3/4", "4/4", "6/8")
#: The caption words that ask for sung music; the lab discards it forever.
VOICE_WORDS = re.compile(
    r"\b(voice|vocal|vocalist|sing|singer|singing|sung|choir|lyrics|rap|chant|speech)\b",
    re.IGNORECASE,
)
#: The fix every failing doctor check names.
PULL_FIX = "facet pull acestep"
#: Seconds one render request gets.
FFMPEG_ERR_TAIL_CHARS = 400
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
#: Manifest model id -> the directory of the checkout ComfyUI loads that kind from.
MODEL_DIRS = {
    "acestep-turbo-unet": "models/diffusion_models",
    "acestep-qwen-06b-clip": "models/text_encoders",
    "acestep-qwen-17b-clip": "models/text_encoders",
    "acestep-vae": "models/vae",
}
#: What verify measures with, named for the record.
VERIFIER = "audiopreview"


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity and the flow defaults."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    """The manifest's tool identity, so records name the real tool."""
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _audio() -> Any:
    """The registry's audio helpers, imported only when a verb needs them."""
    return importlib.import_module("facet_lib.audiopreview")


def _comfy() -> Any:
    """The registry's shared ComfyUI client, imported only when needed."""
    return importlib.import_module("facet_lib.comfyclient")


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


def _has_ffmpeg() -> bool:
    """True when ffmpeg is on PATH; the silence retry needs it, the render does not."""
    return shutil.which("ffmpeg") is not None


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
        bed_samples = _limit_peak(audio, bed_samples)
        audio.write_wav(tmp_bed, bed_samples, bed_rate)
        early = _early_silence(tmp_bed, target)
        if early is not None:
            raise RuntimeError(
                f"bed has silence starting at {early:.2f} s before target fade-out "
                f"({target:.2f} s); run again with a different seed"
            )
        shutil.move(str(tmp_bed), str(out_path))
    return bed_samples, bed_rate


def _build_sent(params: dict[str, Any]) -> dict[str, Any]:
    """Extract render parameters from ``req.inputs`` with tier defaults applied."""
    tier = tiers.tier_of(params)
    tier_steps, tier_cfg = tiers.steps_cfg(tier)
    sent: dict[str, Any] = {
        "seed": int(params.get("seed", DEFAULT_SEED)),
        "steps": int(params["steps"]) if "steps" in params else tier_steps,
        "guidance": float(params["guidance"]) if "guidance" in params else float(tier_cfg),
        "tier": tier,
    }
    if params.get("bpm") is not None:
        sent["bpm"] = int(params["bpm"])
    if params.get("key") is not None:
        sent["key"] = str(params["key"])
    if params.get("time-signature") is not None:
        metre = str(params["time-signature"])
        if metre not in TIME_SIGNATURES:
            raise ValueError(
                f"unknown time signature {metre!r}: expected one of {list(TIME_SIGNATURES)}"
            )
        sent["time-signature"] = metre
    return sent


def _entry(caption: str, name: str, duration: float, sent: dict[str, Any]) -> dict[str, Any]:
    """The ace15 flow entry: the caption in tags, the fixed lyrics in the flow."""
    entry: dict[str, Any] = {
        "tags": caption,
        "seed": sent["seed"],
        "seconds": duration,
        "steps": sent["steps"],
        "cfg": sent["guidance"],
        "name": name,
    }
    if "bpm" in sent:
        entry["bpm"] = sent["bpm"]
    if "key" in sent:
        entry["key"] = sent["key"]
    if "time-signature" in sent:
        entry["timesig"] = sent["time-signature"]
    return entry


def _audios(history_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """The output audio files of a completed job; a failed job raises."""
    comfy = _comfy()
    status = history_entry.get("status")
    status = status if isinstance(status, dict) else {}
    if status.get("status_str") != "success":
        raise RuntimeError(f"generation failed: {comfy.error_detail(status)}")
    outputs = history_entry.get("outputs")
    found = [
        audio
        for output in (outputs if isinstance(outputs, dict) else {}).values()
        for audio in output.get("audio", [])
        if isinstance(audio, dict)
    ]
    if not found:
        raise RuntimeError("generation finished without an audio file")
    return found


def _check_clips(graph: dict[str, Any], allowed: list[str]) -> None:
    """Both DualCLIPLoader files are facet models (the shared ``_name`` rule misses them)."""
    names = sorted(set(allowed))
    for body in graph.values():
        if not isinstance(body, dict) or body.get("class_type") != "DualCLIPLoader":
            continue
        inputs = body.get("inputs")
        inputs = inputs if isinstance(inputs, dict) else {}
        for key in ("clip_name1", "clip_name2"):
            value = inputs.get(key)
            if not isinstance(value, str) or value not in names:
                raise ValueError(f"{key}: {value!r} is not a facet model; allowed: {names}")


def _download_asset(caption: str, duration: float, sent: dict[str, Any]) -> bytes:
    """Fill the ace15 flow, run it on the ComfyUI server and return one WAV's bytes."""
    comfy = _comfy()
    manifest = _manifest()
    flow = comfy.flow(PACKAGE_DIR / "flows", FLOW_NAME)
    filled = comfy.values(flow, _entry(caption, str(sent.get("name", "bed")), duration, sent))
    comfy.check_models(flow["graph"], filled, comfy.model_files(manifest))
    graph = comfy.fill(flow["graph"], filled)
    _check_clips(graph, comfy.model_files(manifest))
    history_entry = comfy.history(comfy.submit(graph), timeout_s=WAIT_S)
    audios = _audios(history_entry)
    first = audios[0]
    fields: dict[str, str] = {
        key: str(first[key]) for key in ("filename", "subfolder", "type") if key in first
    }
    return bytes(comfy.get_bytes(f"/view?{urllib.parse.urlencode(fields)}"))


def _interior_silence_s(path: Path, duration: float) -> float:
    """Seconds of interior silence in ``path``; trailing silence does not count."""
    done = _run_ffmpeg(
        [
            "-i",
            str(path),
            "-af",
            f"silencedetect=n={INTERIOR_SILENCE_DB}dB:d={INTERIOR_SILENCE_MIN_S}",
            "-f",
            "null",
            "-",
        ]
    )
    total = 0.0
    open_start: float | None = None
    for match in _SILENCE_TOKEN_RE.finditer(done.stderr or ""):
        kind, raw_val = match.groups()
        value = float(raw_val)
        if kind == "start":
            if open_start is not None:
                total += _interior_stretch(open_start, None, duration)
            open_start = value
        elif open_start is not None:
            total += _interior_stretch(open_start, value, duration)
            open_start = None
    if open_start is not None:
        total += _interior_stretch(open_start, None, duration)
    return total


def _interior_stretch(start: float, end: float | None, duration: float) -> float:
    """The interior seconds of one silence stretch; a stretch ending at the file end is trailing."""
    stop = duration if end is None else end
    if stop >= duration - TRAIL_TOLERANCE_S:
        return 0.0
    return max(0.0, stop - start)


def _limit_peak(audio: Any, samples: Any) -> Any:
    """Scale ``samples`` down so the peak lands on -1 dBFS; quieter audio is untouched."""
    peak = float(audio.peak_dbfs(samples))
    if peak <= PEAK_CEILING_DBFS:
        return samples
    return samples * (10.0 ** ((PEAK_CEILING_DBFS - peak) / 20.0))


def _render_track(
    audio: Any,
    caption: str,
    name: str,
    duration: float,
    sent: dict[str, Any],
    out_path: Path,
) -> tuple[Any, int, list[int], float]:
    """Render attempts with seeds ``s..s+3`` and keep the first without interior silence.

    Without ffmpeg there is no silence measurement, so the single first-seed
    attempt is kept. Returns the kept samples, rate, tried seeds and interior seconds.
    """
    check = _has_ffmpeg()
    attempts = MAX_ATTEMPTS if check else 1
    seeds: list[int] = []
    interior = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        kept: Path | None = None
        for index in range(attempts):
            seed = int(sent["seed"]) + index
            seeds.append(seed)
            attempt = Path(tmp) / f"{name}.attempt{index}.wav"
            attempt.write_bytes(_download_asset(caption, duration, {**sent, "seed": seed}))
            samples, rate = audio.read_wav(attempt)
            audio.write_wav(attempt, _limit_peak(audio, samples), rate)
            if check:
                interior = _interior_silence_s(attempt, duration)
                if interior > 0.0 and index < attempts - 1:
                    continue
            kept = attempt
            break
        assert kept is not None
        shutil.move(str(kept), str(out_path))
    samples, rate = audio.read_wav(out_path)
    return samples, rate, seeds, interior


def _properties(audio: Any, samples: Any, rate: int) -> dict[str, Any]:
    """The measured level record of one bed."""
    return {
        "duration_s": round(audio.duration_s(samples, rate), 3),
        "sample_rate_hz": int(rate),
        "lufs": round(audio.integrated_lufs(samples, rate), 2),
        "peak_dbfs": round(audio.peak_dbfs(samples), 2),
    }


def _link_models(req: Request) -> None:
    """Link the four facet-owned checkpoints into the pinned ComfyUI checkout.

    The real runner SDK always carries ``model_path``; bare unit-test doubles
    do not, and for those there is nothing to link because ``_download_asset``
    is stubbed anyway.
    """
    if not hasattr(req, "model_path"):
        return
    comfy = _comfy()
    manifest = _manifest()
    comfy.link_models(req, comfy.checkout(manifest, PULL_FIX), MODEL_DIRS)


def _asset(
    path: Path,
    properties: dict[str, Any],
    sent: dict[str, Any],
    seeds: list[int],
    target: float | None = None,
) -> dict[str, Any]:
    """One bed's record: the written WAV, its level and its params."""
    params: dict[str, Any] = {
        "caption": sent["caption"],
        "name": sent["name"],
        "duration": sent["duration"],
        "seed": seeds[-1],
        "seeds_tried": list(seeds),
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
        "name": sent["name"],
        "kind": "audio",
        "mime": "audio/wav",
        "properties": properties,
        "params": params,
        "seed": seeds[-1],
        "inputs": [],
        "license": {"spdx": "MIT", "subject": "ACE-Step 1.5"},
    }


def _warn_all_silent(seeds: list[int]) -> None:
    """Warn that every attempt had interior silence: the kept audio fails verification.

    The run still returns the last attempt's asset, so the record is kept and
    the existing ``verify`` verb reports it ``failed`` with ``interior_silence_s``;
    the core then exits 3. Raising here would instead fail the run verb itself,
    which the core reports as ``runner_failed`` with no record at all.
    """
    print(f"every attempt had interior silence (seeds {seeds})", file=sys.stderr, flush=True)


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
    sent["caption"] = caption
    sent["name"] = name
    sent["duration"] = duration
    audio = _audio()
    _link_models(req)
    path = req.out_dir / f"{name}.wav"
    silent = False
    if target is None:
        samples, rate, seeds, interior = _render_track(audio, caption, name, duration, sent, path)
        if interior > 0.0:
            _warn_all_silent(seeds)
            silent = True
    else:
        render_path = req.out_dir / f"{name}.render.wav"
        try:
            render_path.write_bytes(_download_asset(caption, duration, sent))
            samples, rate = _extend_bed(audio, render_path, path, target)
        finally:
            render_path.unlink(missing_ok=True)
        seeds = [int(sent["seed"])]
    properties = _properties(audio, samples, rate)
    if not silent:
        print(
            f"{path.name} ok ({properties['duration_s']:.1f} s; "
            f"peak {properties['peak_dbfs']:.1f} dBFS)",
            flush=True,
        )
    return {
        "tool": _tool(),
        "assets": [_asset(path, properties, sent, seeds, target)],
    }


def _verify_one(
    audio: Any, path: Path, expected: float, target: float | None = None
) -> dict[str, Any]:
    """One WAV passes on duration and peak, with no interior silence."""
    thresholds = {
        "duration_tolerance_s": DURATION_TOLERANCE_S,
        "peak_dbfs_min": PEAK_DBFS_MIN,
    }
    try:
        samples, rate = audio.read_wav(path)
        measured = audio.duration_s(samples, rate)
        peak = audio.peak_dbfs(samples)
        interior = _interior_silence_s(path, expected) if _has_ffmpeg() else 0.0
        early = _early_silence(path, target) if target is not None else None
    except (OSError, ValueError, RuntimeError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": VERIFIER,
        }
    passed = (
        abs(measured - expected) <= DURATION_TOLERANCE_S
        and peak > PEAK_DBFS_MIN
        and early is None
        and interior <= 0.0
    )
    metrics: dict[str, Any] = {"duration_s": round(measured, 3), "peak_dbfs": round(peak, 2)}
    if _has_ffmpeg():
        metrics["interior_silence_s"] = round(interior, 3)
    if early is not None:
        metrics["reason"] = (
            f"silence starting at {early:.2f} s before target fade-out ({expected:.2f} s)"
        )
    elif interior > 0.0:
        metrics["reason"] = f"interior silence of {interior:.2f} s"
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
    return {"assets": [_verify_one(audio, path, expected, target) for path in req.assets]}


def _preview_data(audio: Any, path: Path) -> dict[str, Any]:
    """The audio schema's fields, with the peak measured from the WAV."""
    samples, rate = audio.read_wav(path)
    duration = audio.duration_s(samples, rate)
    lufs = audio.integrated_lufs(samples, rate)
    peak = audio.peak_dbfs(samples)
    summary = f"{path.stem} · {duration:.1f} s · peak {peak:.1f} dBFS"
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
            "target_lufs": None,
            "momentary": {
                "step_s": 0.1,
                "window_s": 0.4,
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


def _free_vram_mib(comfy: Any) -> int | None:
    """The most free VRAM of any GPU in MiB, or ``None`` when unreadable."""
    done = comfy.nvidia_smi("--query-gpu=memory.free", "--format=csv,noheader")
    if done is None or done.returncode != 0:
        return None
    sizes: list[int] = []
    for row in done.stdout.splitlines():
        match = re.search(r"(\d+)", row)
        if match is not None:
            sizes.append(int(match.group(1)))
    return max(sizes) if sizes else None


def _doctor_tier(comfy: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """The XL tier's 12 GB VRAM requirement; 2b always passes."""
    try:
        tier = tiers.tier_of(inputs)
    except ValueError as exc:
        return comfy.check("tier", False, str(exc), "set tier to 2b or xl")
    if tier != "xl":
        return comfy.check("tier", True, "tier 2b needs no extra VRAM")
    free = _free_vram_mib(comfy)
    need = tiers.XL_MIN_VRAM_GB
    if free is not None and tiers.vram_ok(free, tier):
        return comfy.check("tier", True, f"tier xl: {free} MiB free of {need} GB needed")
    detail = (
        f"XL needs >={need} GB VRAM"
        + (f", only {free} MiB free" if free is not None else ", free VRAM unreadable")
        + "; use tier 2b fallback"
    )
    return comfy.check("tier", False, detail, PULL_FIX)


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    comfy = _comfy()
    manifest = _manifest()
    checks = [
        comfy.doctor_gpu(),
        comfy.doctor_gpu_free(),
        comfy.doctor_models(req, manifest, PULL_FIX),
        comfy.doctor_licenses(manifest),
        comfy.doctor_checkout(manifest, PULL_FIX),
        _doctor_tier(comfy, dict(req.inputs)),
    ]
    if req.depth == "full":
        checks.append(comfy.doctor_server())
    return {"checks": checks}


runner.main()
