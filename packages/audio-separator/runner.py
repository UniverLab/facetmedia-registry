"""The audio-separator package runner: 2, 4, and 6 stem separation on CPU.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull):

- ``run`` decodes the input with the bundled ``imageio-ffmpeg`` binary,
  verifies the pinned model files (byte size and SHA-256) without downloading,
  blocks ``download_file_if_not_exists``, separates into 2, 4, or 6 stems via
  :func:`models.separate_stems`, and emits ``<name>-<stem>.<ext>`` assets with
  ``license = "MIT"``.
- ``verify`` checks exact stem count, non-empty duration within ``0.25`` s of
  the source, peak at or below ``0.0`` dBFS, and finite integrated loudness.
- ``preview`` writes ``<asset>.preview.json`` matching
  ``schemas/preview/audio.schema.json``.
- ``doctor`` validates pinned model specs, SHA-256 hashes, and imports at
  ``quick`` depth, and runs a 1 s synthetic stereo mix roundtrip at ``full``
  depth.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import math
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import models
from facet_lib import audiopreview
from facet_runner_sdk import Request, Runner

runner = Runner()

TOOL = {"name": "audio-separator", "version": "0.1.0"}
VERIFIER = "audio-separator@0.49.1"
DURATION_TOL_S = 0.25
PEAK_CEILING_DBFS = 0.0
SILENCE_LUFS = -70.0
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
FFMPEG_FLAGS = ("-nostdin", "-hide_banner", "-y")
STDERR_TAIL_CHARS = 2000
PULL_FIX = "facet pull audio-separator"
DOCTOR_RATE_HZ = 44100
DOCTOR_SECONDS = 1.0
DOCTOR_STEMS = 2
DOCTOR_IMPORTS = (
    ("audio_separator", "audio-separator"),
    ("torch", "torch"),
    ("numpy", "numpy"),
    ("soundfile", "soundfile"),
    ("pyloudnorm", "pyloudnorm"),
    ("imageio_ffmpeg", "imageio-ffmpeg"),
)
MIME_TYPES = {
    "wav": "audio/wav",
    "flac": "audio/flac",
}


def _exe() -> str:
    """Return the bundled static FFmpeg binary path."""
    imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
    return str(imageio_ffmpeg.get_ffmpeg_exe())


def _ffmpeg(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run one ffmpeg call in its own process group; non-zero exit raises."""
    done = subprocess.run(
        [_exe(), *FFMPEG_FLAGS, *args],
        capture_output=True,
        text=True,
        start_new_session=True,
        check=False,
    )
    if done.returncode != 0:
        tail = (done.stderr or "")[-STDERR_TAIL_CHARS:].strip()
        raise RuntimeError(f"ffmpeg exited {done.returncode}: {tail}")
    return done


def _decode(source: Path, out: Path) -> None:
    """Decode any FFmpeg-readable input to PCM 16-bit WAV preserving channels."""
    _ffmpeg(["-i", str(source), "-acodec", "pcm_s16le", str(out)])


def _measure_audio(path: Path, tmp: Path) -> dict[str, Any]:
    """Measure audio properties, decoding non-WAV containers via bundled ffmpeg."""
    target = path
    if path.suffix.lower() != ".wav":
        tmp.mkdir(parents=True, exist_ok=True)
        target = tmp / f"{path.stem}.measure.wav"
        _decode(path, target)
    samples, rate = audiopreview.read_wav(target)
    return {
        "duration_s": round(audiopreview.duration_s(samples, rate), 3),
        "sample_rate_hz": int(rate),
        "channels": int(audiopreview.channels(samples)),
        "lufs": round(audiopreview.integrated_lufs(samples, rate), 2),
        "peak_dbfs": round(audiopreview.peak_dbfs(samples), 2),
    }


def _stem_from_path(path: Path, prefix: str) -> str:
    """Extract the stem slug from ``<prefix>-<stem>.<ext>``."""
    stem = path.stem
    head = f"{prefix}-"
    if stem.startswith(head):
        return stem[len(head) :]
    return stem


def _asset_descriptor(
    path: Path,
    name: str,
    spec: models.ModelSpec,
    params: Mapping[str, Any],
    properties: Mapping[str, Any],
) -> dict[str, Any]:
    """Build one emitted stem ``audio`` asset record with ``license = MIT``."""
    fmt = str(params.get("output-format", "wav")).lower()
    stem_label = _stem_from_path(path, name)
    return {
        "file": path.name,
        "name": f"{name}-{stem_label}",
        "kind": "audio",
        "mime": MIME_TYPES.get(fmt, "audio/wav"),
        "properties": {
            **dict(properties),
            "stem": stem_label,
            "stems": spec.stems,
            "model": spec.key,
            "license": spec.license,
            "model_ids": [file_spec.model_id for file_spec in spec.files],
        },
        "params": {
            "audio": str(params["audio"]),
            "name": name,
            "stems": str(spec.stems),
            "model": spec.key,
            "output-format": fmt,
            "license": spec.license,
        },
        "seed": None,
        "inputs": [str(params["audio"])],
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Separate ``audio`` into 2, 4, or 6 verified stems and emit audio assets."""
    params = dict(req.inputs)
    source = Path(str(params["audio"]))
    name = str(params["name"])
    stems = params.get("stems", "2")
    model = str(params["model"]) if params.get("model") is not None else None
    output_format = str(params.get("output-format", "wav")).lower()
    spec = models.resolve_model(stems, model)
    out_dir = Path(str(req.out_dir))
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        decoded = tmp / "source.decoded.wav"
        _decode(source, decoded)
        emitted = models.separate_stems(
            decoded,
            out_dir,
            name,
            req.model_path,
            stems=spec.stems,
            model=spec.key,
            options=models.SeparationOptions(output_format=output_format),
        )
        assets = [
            _asset_descriptor(
                path,
                name,
                spec,
                params,
                _measure_audio(path, tmp / f"measure-{index}"),
            )
            for index, path in enumerate(emitted)
        ]
    return {"tool": dict(TOOL), "assets": assets}


def _entry(file: str, passed: bool, metrics: Mapping[str, Any]) -> dict[str, Any]:
    """Build one verify verdict entry."""
    return {
        "file": file,
        "passed": passed,
        "metrics": dict(metrics),
        "thresholds": {
            "duration_tol_s": DURATION_TOL_S,
            "peak_ceiling_dbfs": PEAK_CEILING_DBFS,
        },
        "verifier": VERIFIER,
    }


def _measure_asset_safe(path: Path, tmp: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Measure one output asset, catching decode/read errors cleanly."""
    try:
        return _measure_audio(path, tmp), None
    except (OSError, RuntimeError, ValueError) as exc:
        return None, f"{path.name}: cannot parse: {exc}"


def _stem_problems(
    props: Mapping[str, Any],
    source: Mapping[str, Any],
    found_count: int,
    expected_count: int,
    all_silent: bool,
) -> list[str]:
    """Collect verification failures for one separated stem."""
    problems: list[str] = []
    if found_count != expected_count:
        problems.append(f"expected {expected_count} stems, got {found_count}")
    if not props["duration_s"]:
        problems.append("the stem audio is empty")
    error = round(abs(float(props["duration_s"]) - float(source["duration_s"])), 3)
    if error > DURATION_TOL_S:
        problems.append(f"duration drifted {error} s from the source")
    if float(props["peak_dbfs"]) > PEAK_CEILING_DBFS:
        problems.append(f"peak {props['peak_dbfs']} dBFS is above {PEAK_CEILING_DBFS}")
    lufs = float(props["lufs"])
    if not math.isfinite(lufs):
        problems.append("integrated loudness is not finite")
    if all_silent:
        problems.append("all separated stems are silent while source has signal")
    return problems


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify stem count, duration tolerance, peak ceiling, and finite LUFS."""
    params = dict(req.inputs)
    spec = models.resolve_model(
        params.get("stems", "2"),
        str(params["model"]) if params.get("model") is not None else None,
    )
    found_count = len(req.assets)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        source = _measure_audio(Path(str(params["audio"])), tmp / "source")
        if found_count == 0:
            return {
                "assets": [
                    _entry(
                        "<missing>",
                        False,
                        {
                            "error": f"expected {spec.stems} stems, got 0",
                            "stems_expected": spec.stems,
                            "stems_found": 0,
                            "license": spec.license,
                        },
                    )
                ]
            }
        measured = [
            (path, *_measure_asset_safe(path, tmp / f"asset-{index}"))
            for index, path in enumerate(req.assets)
        ]
        source_lufs = float(source["lufs"])
        source_has_signal = math.isfinite(source_lufs) and source_lufs > SILENCE_LUFS
        parsed_props = [
            props for _path, props, err in measured if props is not None and err is None
        ]
        all_silent = (
            source_has_signal
            and len(parsed_props) == found_count
            and all(float(props["lufs"]) <= SILENCE_LUFS for props in parsed_props)
        )
        entries: list[dict[str, Any]] = []
        for path, props, err in measured:
            if err is not None or props is None:
                entries.append(
                    _entry(
                        path.name,
                        False,
                        {
                            "error": err or f"{path.name}: unreadable",
                            "stems_expected": spec.stems,
                            "stems_found": found_count,
                            "license": spec.license,
                        },
                    )
                )
                continue
            problems = _stem_problems(props, source, found_count, spec.stems, all_silent)
            error_s = round(abs(float(props["duration_s"]) - float(source["duration_s"])), 3)
            metrics: dict[str, Any] = {
                **props,
                "duration_error_s": error_s,
                "stems_expected": spec.stems,
                "stems_found": found_count,
                "model": spec.key,
                "license": spec.license,
            }
            if problems:
                entries.append(_entry(path.name, False, {**metrics, "error": "; ".join(problems)}))
            else:
                entries.append(_entry(path.name, True, metrics))
    return {"assets": entries}


def _audio_summary(name: object, duration: float, lufs: float, peak: float) -> str:
    return f"separate · {duration:.1f} s · {lufs:.1f} LUFS · peak {peak:.1f} dBFS · {name}"[:160]


def _preview_data(params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """Build an ``audio.schema.json`` preview payload for one stem asset."""
    tmp.mkdir(parents=True, exist_ok=True)
    decoded = tmp / "preview.measure.wav"
    _decode(path, decoded)
    samples, rate = audiopreview.read_wav(decoded)
    lufs = audiopreview.integrated_lufs(samples, rate)
    peak = audiopreview.peak_dbfs(samples)
    duration = audiopreview.duration_s(samples, rate)
    name = params.get("name", path.stem)
    return {
        "preview": 1,
        "kind": "audio",
        "summary": _audio_summary(f"{name}/{path.stem}", duration, lufs, peak),
        "duration_s": round(duration, 3),
        "sample_rate_hz": int(rate),
        "channels": int(audiopreview.channels(samples)),
        "waveform": audiopreview.waveform(samples),
        "loudness": {
            "integrated_lufs": round(lufs, 2),
            "peak_dbfs": round(peak, 2),
            "target_lufs": None,
            "momentary": {
                "step_s": 0.1,
                "window_s": 0.4,
                "lufs": audiopreview.momentary(samples, rate),
            },
        },
        "silences": audiopreview.silences(samples, rate),
        "clipped_samples": int(audiopreview.clipped_samples(samples)),
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` matching ``audio.schema.json`` for each stem."""
    params = dict(req.inputs)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        entries: list[dict[str, Any]] = []
        for index, path in enumerate(req.assets):
            preview_name = f"{path.name}.preview.json"
            data = _preview_data(params, path, tmp / f"asset-{index}")
            (Path(str(req.out_dir)) / preview_name).write_text(
                json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
            )
            entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """Build one doctor check record."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else PULL_FIX}


def _doctor_specs() -> dict[str, Any]:
    """Verify every model spec carries valid SHA-256 digests, sizes, and MIT license."""
    problems: list[str] = []
    for spec in models.MODELS.values():
        if len(spec.stem_names) != spec.stems:
            problems.append(f"{spec.key}: stem_names count mismatch")
        if spec.license != models.LICENSE_SPDX:
            problems.append(f"{spec.key}: license {spec.license!r} != {models.LICENSE_SPDX!r}")
        for file_spec in spec.files:
            if file_spec.bytes <= 0:
                problems.append(f"{file_spec.model_id}: non-positive bytes")
            if not SHA256_RE.fullmatch(file_spec.sha256):
                problems.append(f"{file_spec.model_id}: invalid sha256 pin")
            if file_spec.license != models.LICENSE_SPDX:
                problems.append(
                    f"{file_spec.model_id}: license {file_spec.license!r} "
                    f"!= {models.LICENSE_SPDX!r}"
                )
    if problems:
        return _check("specs", False, "; ".join(problems))
    total = len(models.all_model_ids())
    return _check("specs", True, f"{len(models.MODELS)} models ({total} pinned MIT files)")


def _doctor_models(req: Request) -> dict[str, Any]:
    """Verify byte sizes and SHA-256 digests for all pinned model files."""
    problems: list[str] = []
    for spec in models.MODELS.values():
        try:
            models.verify_model_files(spec, req.model_path, check_hash=True)
        except models.ModelVerificationError as exc:
            problems.append(f"{spec.key}: {exc}")
    if problems:
        return _check("models", False, "; ".join(problems))
    total = len(models.all_model_ids())
    return _check("models", True, f"all {total} pinned model files match byte size and SHA-256")


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_imports() -> dict[str, Any]:
    """Verify every required runtime import and report its version."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', _version(distribution))}")
        except Exception as exc:  # catch-all: report all broken imports together
            broken.append(f"{module_name}: {exc}")
    if broken:
        return _check("imports", False, "; ".join(broken))
    return _check("imports", True, ", ".join(found))


def _write_synthetic_mix(path: Path) -> None:
    """Write a deterministic 1 s stereo mix for full-depth doctor checks."""
    numpy = importlib.import_module("numpy")
    count = int(DOCTOR_SECONDS * DOCTOR_RATE_HZ)
    t = numpy.arange(count, dtype=numpy.float64) / DOCTOR_RATE_HZ
    left = 0.25 * numpy.sin(2.0 * numpy.pi * 220.0 * t) + 0.15 * numpy.sin(
        2.0 * numpy.pi * 440.0 * t
    )
    right = 0.25 * numpy.sin(2.0 * numpy.pi * 330.0 * t) + 0.15 * numpy.sin(
        2.0 * numpy.pi * 440.0 * t
    )
    stereo = numpy.stack([left, right], axis=1)
    audiopreview.write_wav(path, stereo, DOCTOR_RATE_HZ)


def _doctor_roundtrip(req: Request) -> dict[str, Any]:
    """Full depth: separate a 1 s synthetic stereo mix into 2 stems."""
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            mix = tmp / "mix.wav"
            _write_synthetic_mix(mix)
            out_dir = tmp / "out"
            emitted = models.separate_stems(
                mix,
                out_dir,
                "probe",
                req.model_path,
                stems=DOCTOR_STEMS,
                model="bs-roformer",
                options=models.SeparationOptions(output_format="wav"),
            )
            if len(emitted) != DOCTOR_STEMS:
                raise ValueError(f"expected {DOCTOR_STEMS} stems, got {len(emitted)}")
            for idx, stem_path in enumerate(emitted):
                props = _measure_audio(stem_path, tmp / f"measure-{idx}")
                if not props["duration_s"]:
                    raise ValueError(f"{stem_path.name}: empty output")
    except Exception as exc:  # catch-all: doctor reports the failure cleanly
        elapsed_s = round(time.monotonic() - started, 1)
        return _check("roundtrip", False, f"1 s mix roundtrip failed after {elapsed_s} s: {exc}")
    elapsed = time.monotonic() - started
    return _check("roundtrip", True, f"1 s mix separated into 2 stems in {elapsed:.1f} s")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Quick: specs, hashes, imports. Full: also separate a 1 s synthetic mix."""
    checks = [_doctor_specs(), _doctor_models(req), _doctor_imports()]
    if req.depth == "full":
        checks.append(_doctor_roundtrip(req))
    return {"checks": checks}


runner.main()
