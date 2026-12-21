"""The earshot package runner: deterministic offline SFX and foley.

Written on the runner SDK (``facet_runner_sdk``, copied into every
environment). Four verbs: ``run`` renders one cue from an English
description with a seeded pure-Python synth and normalises it to
``target-lufs``, ``verify`` judges each WAV's loudness against that
target, ``preview`` writes the audio preview file, ``doctor`` checks the
machine (lightweight imports plus a throwaway render) at ``quick`` and
``full`` depth.

Seed policy: ``run`` builds one ``numpy.random.default_rng`` from a
``SeedSequence`` of ``[seed, sha256(description)]`` and draws every
random value (partial phases, the noise bed) from that single stream in
a fixed order. The same seed with the same inputs renders a
byte-identical WAV (48 kHz mono PCM-16); a different seed or a different
description renders different bytes.

Offline policy: the synth never touches the network. With
``EARSHOT_OFFLINE=1`` the runner additionally replaces the socket
constructors with a raising shim before rendering, so any network call
fails fast instead of hanging.

Zero VRAM by construction: the only third-party imports are numpy (the
synth), soundfile and pyloudnorm (both behind ``facet_lib.audiopreview``,
never imported directly), so no GPU framework can even load.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import math
import os
import socket
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from facet_runner_sdk import Request, Runner

runner = Runner()

#: The one capability this package serves.
CAPABILITY = "earshot.sfx"
#: The pinned upstream source this package covers; the runner itself is pure Python.
SOURCE_REPO = "https://github.com/Leonxlnx/earshot.git"
SOURCE_REV = "613c86743cc912c1dbbbf7a8c54ac472184b5b05"
#: The loudness a cue is normalised to under voice; hits pass a louder one.
TARGET_LUFS = -23.0
#: What verify measures with, named for the record.
VERIFIER = "audiopreview"
#: The loudness a WAV may miss ``target-lufs`` by (manifest threshold).
LUFS_TOL = 1.0
#: The sample rate every cue renders and ships at.
RATE_HZ = 48000
#: Generation defaults.
SECONDS_MAX = 30.0
SEED = 0
#: The fix every failing package check names.
PULL_FIX = "facet pull earshot"
#: The imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("numpy", "numpy"),
    ("soundfile", "soundfile"),
    ("pyloudnorm", "pyloudnorm"),
)
#: Keyword families the description picker reads; the first match wins.
FAMILIES = (
    ("chime", ("bell", "chime", "tone", "ring", "alert", "ding")),
    ("ambience", ("rain", "wind", "water", "sea", "fire", "crowd", "room", "storm")),
    ("sweep", ("whoosh", "sweep", "riser", "pass", "fly")),
    ("impact", ("knock", "door", "thud", "hit", "slam", "crash", "boom", "step")),
    ("click", ("click", "switch", "key", "type", "snap", "latch")),
)
#: The family a description falls back to when no keyword matches.
DEFAULT_FAMILY = "texture"


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    """The manifest's tool identity, so records name the real tool."""
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _audio() -> Any:
    """The registry's audio helpers, imported only when a verb needs them."""
    return importlib.import_module("facet_lib.audiopreview")


def _params(inputs: dict[str, Any]) -> dict[str, Any]:
    """The cue's fields with the manifest defaults resolved."""
    return {
        "description": str(inputs["description"]),
        "seconds": float(inputs["seconds"]),
        "name": str(inputs["name"]),
        "target-lufs": float(inputs.get("target-lufs", TARGET_LUFS)),
        "seed": int(inputs.get("seed", SEED)),
    }


def _check_offline() -> bool:
    """Offline mode: with EARSHOT_OFFLINE=1 every socket attempt raises.

    Returns whether offline mode is on. The synth makes no network calls
    either way; the flag turns that property into an enforced guarantee
    before any rendering starts.
    """
    if os.environ.get("EARSHOT_OFFLINE", "").strip() != "1":
        return False

    def _blocked(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("EARSHOT_OFFLINE=1: network calls are disabled")

    socket.socket = _blocked
    socket.create_connection = _blocked
    return True


def _digest(description: str) -> bytes:
    """The description's sha256; seeds the synth and tunes its recipe."""
    return hashlib.sha256(description.strip().lower().encode("utf-8")).digest()


def _family(description: str) -> str:
    """The catalog family the description's keywords pick, else texture."""
    lowered = description.strip().lower()
    for family, keywords in FAMILIES:
        if any(keyword in lowered for keyword in keywords):
            return family
    return DEFAULT_FAMILY


def _tune(digest: bytes) -> tuple[float, float, float]:
    """Base frequency, filter openness and decay spread from the digest."""
    first = int.from_bytes(digest[:2], "big")
    second = int.from_bytes(digest[2:4], "big")
    third = int.from_bytes(digest[4:6], "big")
    base = 80.0 + (first % 580)
    openness = 0.02 + (second % 480) / 1000.0
    spread = 0.25 + (third % 750) / 1000.0
    return base, openness, spread


def _synth_voice(count: int, rate: int, digest: bytes, family: str, rng: Any) -> Any:
    """The tonal layer: three decaying partials with seeded phases."""
    numpy = importlib.import_module("numpy")
    base, _, spread = _tune(digest)
    if family == "impact":
        base = 55.0 + (base % 65)
    partials = (1.0, 2.02, 2.94)
    gains = (1.0, 0.4 + spread * 0.4, 0.2 + spread * 0.3)
    index = numpy.arange(count) / rate
    taus = {"chime": 0.9, "ambience": 4.0, "sweep": 2.0, "impact": 0.35, "click": 0.05}
    tau = max(taus.get(family, 1.2) * spread * 2.0, 0.03)
    voice = numpy.zeros(count)
    for ratio, gain in zip(partials, gains, strict=True):
        phase = float(rng.uniform(0.0, 6.283185307179586))
        tone = numpy.sin(2.0 * numpy.pi * base * ratio * index + phase)
        voice = voice + gain * tone * numpy.exp(-index / tau)
    return voice / 1.7


def _synth_noise(count: int, digest: bytes, family: str, rng: Any) -> Any:
    """The noise layer: white noise through a one-pole low-pass."""
    numpy = importlib.import_module("numpy")
    _, openness, spread = _tune(digest)
    if family == "ambience":
        openness = min(openness + 0.25, 0.5)
    white = rng.standard_normal(count)
    alpha = float(numpy.clip(openness, 0.005, 0.6))
    if family == "sweep":
        sweep = numpy.linspace(0.02, alpha * 2.0, count)
        sweep = numpy.clip(sweep, 0.005, 0.6)
        out = numpy.zeros(count)
        last = 0.0
        for pos, (sample, coef) in enumerate(zip(white, sweep, strict=True)):
            last += float(coef) * (float(sample) - last)
            out[pos] = last
        return out / (numpy.max(numpy.abs(out)) + 1e-9) * 0.8
    out = numpy.zeros(count)
    last = 0.0
    for pos, sample in enumerate(white):
        last += alpha * (float(sample) - last)
        out[pos] = last
    scale = float(numpy.max(numpy.abs(out))) + 1e-9
    return out / scale * (0.5 + spread * 0.4)


def _envelope(count: int, rate: int, family: str) -> Any:
    """The family's amplitude shape over the cue, never fully silent."""
    numpy = importlib.import_module("numpy")
    index = numpy.arange(count) / rate
    total = count / rate if rate else 0.0
    if family == "chime":
        return 0.02 + 0.98 * numpy.exp(-index / max(total * 0.45, 0.05))
    if family == "ambience":
        attack = numpy.clip(index / max(total * 0.3, 0.05), 0.0, 1.0)
        release = numpy.clip((total - index) / max(total * 0.2, 0.05), 0.3, 1.0)
        return attack * release
    if family == "sweep":
        swell = numpy.sin(numpy.pi * numpy.clip(index / max(total, 1e-9), 0.0, 1.0))
        return 0.05 + 0.95 * swell**1.5
    if family == "impact":
        return 0.03 + 0.97 * numpy.exp(-index / max(total * 0.12, 0.03))
    if family == "click":
        env = numpy.full(count, 0.05)
        step = int(0.4 * rate)
        for start in range(0, count, max(step, 1)):
            tail = min(start + int(0.06 * rate), count)
            span = numpy.arange(start, tail) - start
            env[start:tail] = numpy.maximum(
                env[start:tail], numpy.exp(-span / max(0.012 * rate, 1.0))
            )
        return env
    tremolo = 0.7 + 0.3 * numpy.sin(2.0 * numpy.pi * 3.0 * index)
    return 0.15 + 0.85 * tremolo


def _synth(description: str, seconds: float, seed: int) -> Any:
    """The cue as float64 mono: one seeded stream, fixed draw order.

    Voice phases come first, then the noise bed, so the same seed with
    the same inputs renders the same bytes, and any input change
    (including the description, folded into the seed sequence) changes them.
    """
    numpy = importlib.import_module("numpy")
    digest = _digest(description)
    sequence = numpy.random.SeedSequence([seed, int.from_bytes(digest[:8], "big")])
    rng = numpy.random.default_rng(sequence)
    rate = RATE_HZ
    count = max(int(round(seconds * rate)), 1)
    family = _family(description)
    voice = _synth_voice(count, rate, digest, family, rng)
    noise = _synth_noise(count, digest, family, rng)
    weights = {
        "chime": (0.8, 0.2),
        "ambience": (0.15, 0.85),
        "sweep": (0.3, 0.7),
        "impact": (0.6, 0.4),
        "click": (0.5, 0.5),
    }
    tone_gain, noise_gain = weights.get(family, (0.5, 0.5))
    mixed = (tone_gain * voice + noise_gain * noise) * _envelope(count, rate, family)
    peak = float(numpy.max(numpy.abs(mixed)))
    if peak > 0:
        mixed = mixed / peak * 0.89
    return numpy.tanh(mixed).astype(numpy.float64)


def _measure(audio: Any, samples: Any, rate: int) -> tuple[float, float]:
    """Integrated loudness and sample peak of the rendered cue."""
    return float(audio.integrated_lufs(samples, rate)), float(audio.peak_dbfs(samples))


def _is_measurable(audio: Any, value: float) -> bool:
    """Whether ``value`` is finite and above ``audiopreview``'s silence sentinel."""
    if not math.isfinite(value):
        return False
    floor = getattr(audio, "MOMENTARY_FLOOR_LUFS", None)
    return floor is None or value > float(floor) - 10.0


def _finite_lufs(audio: Any, value: float) -> float | None:
    """The loudness for the receipt: JSON null when it is not measurable."""
    return round(value, 2) if _is_measurable(audio, value) else None


def _is_peak_limited(lufs: float, peak: float, target: float, cap: float) -> bool:
    """Whether the normaliser held a below-target cue at the peak ceiling.

    Informational only: a peak-limited cue below target fails with
    ``metrics.reason``.
    """
    return lufs < target - LUFS_TOL and peak >= cap - 0.1


def _effect(audio: Any, params: dict[str, Any], out_dir: Path) -> tuple[dict[str, Any], list[str]]:
    """One cue: synth it, normalise it, write the WAV and measure it."""
    target = float(params["target-lufs"])
    name = str(params["name"])
    samples = _synth(params["description"], params["seconds"], params["seed"])
    lufs_before = float(audio.integrated_lufs(samples, RATE_HZ))
    leveled = audio.normalize(samples, RATE_HZ, target)
    audio.write_wav(out_dir / f"{name}.wav", leveled, RATE_HZ)
    lufs_after, peak = _measure(audio, leveled, RATE_HZ)
    peak_limited = _is_peak_limited(lufs_after, peak, target, audio.PEAK_CAP_DBFS)
    if not _is_measurable(audio, lufs_after):
        warnings = ["cue loudness could not be measured (silence)"]
    elif peak_limited:
        warnings = [f"cue normalised to {lufs_after:.2f} LUFS, target {target:.2f} (peak-limited)"]
    else:
        warnings = []
    properties = {
        "duration_s": round(audio.duration_s(leveled, RATE_HZ), 3),
        "sample_rate_hz": RATE_HZ,
        "lufs": _finite_lufs(audio, lufs_after),
        "peak_dbfs": round(peak, 2),
        "peak_limited": peak_limited,
        "post": "normalised",
        "lufs_before": _finite_lufs(audio, lufs_before),
        "lufs_after": _finite_lufs(audio, lufs_after),
        "family": _family(params["description"]),
    }
    print(f"{name}.wav ok ({lufs_after:.1f} LUFS, peak {peak:.1f} dBFS)", flush=True)
    return {
        "file": f"{name}.wav",
        "name": name,
        "kind": "audio",
        "mime": "audio/wav",
        "properties": properties,
        "params": params,
        "seed": params["seed"],
        "inputs": [],
    }, warnings


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    if req.capability != CAPABILITY:
        raise ValueError(f"unknown capability: {req.capability}")
    _check_offline()
    params = _params(dict(req.inputs))
    seconds = params["seconds"]
    if not 0.0 < seconds <= SECONDS_MAX:
        raise ValueError(f"seconds must be in (0, {SECONDS_MAX:.0f}], got {seconds}")
    if not str(params["description"]).strip():
        raise ValueError("description must not be blank")
    if not str(params["name"]).strip():
        raise ValueError("name must not be blank")
    audio = _audio()
    asset, warnings = _effect(audio, params, req.out_dir)
    result: dict[str, Any] = {"tool": _tool(), "assets": [asset]}
    if warnings:
        result["warnings"] = warnings
    return result


def _clip_for(clips: dict[str, dict[str, Any]], path: Path) -> dict[str, Any]:
    """The cue that produced this asset; the stem is its ``name``."""
    clip = clips.get(path.stem)
    if clip is None:
        raise ValueError(f"{path.name}: no cue named {path.stem!r} in the piece")
    return clip


def _verify_one(audio: Any, path: Path, params: dict[str, Any]) -> dict[str, Any]:
    """One WAV passes within ``lufs_tol`` of target; below-target peak-limited fails."""
    cap = audio.PEAK_CAP_DBFS
    thresholds = {"lufs_tol": LUFS_TOL, "peak_cap_dbfs": cap}
    target = float(params["target-lufs"])
    try:
        samples, rate = audio.read_wav(path)
        lufs = audio.integrated_lufs(samples, rate)
        peak = audio.peak_dbfs(samples)
    except (OSError, ValueError, RuntimeError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": VERIFIER,
        }
    peak_limited = _is_peak_limited(lufs, peak, target, cap)
    passed = abs(lufs - target) <= LUFS_TOL
    metrics: dict[str, Any] = {
        "lufs": round(lufs, 2),
        "target_lufs": target,
        "peak_dbfs": round(peak, 2),
        "duration_s": round(audio.duration_s(samples, rate), 3),
        "peak_limited": peak_limited,
    }
    if not passed:
        reason = f"{lufs:.2f} LUFS vs target {target} LUFS ±{LUFS_TOL}"
        if peak_limited:
            reason += " (peak-limited at cap)"
        metrics["reason"] = reason
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": VERIFIER,
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    _check_offline()
    params = _params(dict(req.inputs))
    clips = {params["name"]: params}
    audio = _audio()
    entries = []
    for path in req.assets:
        params = _clip_for(clips, path)
        entries.append(_verify_one(audio, path, params))
    return {"assets": entries}


def _preview_data(audio: Any, path: Path, target_lufs: float) -> dict[str, Any]:
    """The audio schema's fields for one cue."""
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
            "target_lufs": target_lufs,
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
    _check_offline()
    params = _params(dict(req.inputs))
    clips = {params["name"]: params}
    audio = _audio()
    entries: list[dict[str, Any]] = []
    for path in req.assets:
        clip = _clip_for(clips, path)
        preview_name = f"{path.name}.preview.json"
        data = _preview_data(audio, path, float(clip["target-lufs"]))
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_imports(depth: str) -> dict[str, Any]:
    """The imports the runner leans on, each with its version."""
    if depth != "full":
        return _doctor_imports_quick()
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', _version(distribution))}")
        except Exception as exc:  # catch-all: one broken import must not hide the rest
            broken.append(f"{module_name}: {exc}")
    try:
        importlib.import_module("facet_lib.audiopreview")
        found.append("facet_lib.audiopreview ok")
    except Exception as exc:  # catch-all: one broken import must not hide the rest
        broken.append(f"facet_lib.audiopreview: {exc}")
    detail = "; ".join(broken) if broken else ", ".join(found)
    return _check("imports", not broken, detail, PULL_FIX)


def _doctor_imports_quick() -> dict[str, Any]:
    """Presence of each import, without loading any of them."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            spec = importlib.util.find_spec(module_name)
            if spec is None:
                raise ModuleNotFoundError(f"No module named {module_name!r}")
            found.append(f"{module_name} {_version(distribution)}")
        except Exception as exc:  # catch-all: one broken import must not hide the rest
            broken.append(f"{module_name}: {exc}")
    try:
        spec = importlib.util.find_spec("facet_lib.audiopreview")
        if spec is None:
            raise ModuleNotFoundError("No module named 'facet_lib.audiopreview'")
        found.append("facet_lib.audiopreview present")
    except Exception as exc:  # catch-all: one broken import must not hide the rest
        broken.append(f"facet_lib.audiopreview: {exc}")
    detail = "; ".join(broken) if broken else ", ".join(found)
    return _check("imports", not broken, detail, PULL_FIX)


def _doctor_offline() -> dict[str, Any]:
    """Whether offline mode is enforced, and that the synth needs no network."""
    if os.environ.get("EARSHOT_OFFLINE", "").strip() == "1":
        return _check("offline", True, "EARSHOT_OFFLINE=1: sockets blocked, no network calls")
    return _check(
        "offline", True, "online: the synth makes no network calls (set EARSHOT_OFFLINE=1)"
    )


def _doctor_render(depth: str) -> dict[str, Any]:
    """A throwaway render; full depth renders twice and demands equal bytes."""
    try:
        audio = _audio()
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "doctor-a.wav"
            samples = _synth("a wooden door knocking twice", 1.0, 0)
            audio.write_wav(first, samples, RATE_HZ)
            if depth == "full":
                second = Path(tmp) / "doctor-b.wav"
                rerun = _synth("a wooden door knocking twice", 1.0, 0)
                audio.write_wav(second, rerun, RATE_HZ)
                if first.read_bytes() != second.read_bytes():
                    return _check("render", False, "same inputs rendered different bytes", PULL_FIX)
        return _check("render", True, "throwaway 1 s render ok (full: twice, byte-equal)")
    except Exception as exc:  # catch-all: the doctor reports, never raises
        return _check("render", False, f"throwaway render failed: {exc}", PULL_FIX)


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    _check_offline()
    checks = [
        _doctor_offline(),
        _doctor_imports(req.depth),
        _doctor_render(req.depth),
    ]
    return {"checks": checks}


runner.main()
