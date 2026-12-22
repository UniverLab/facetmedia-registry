"""The senko package runner: ultrafast offline speaker diarization on CPU.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the environment
at pull):

- ``run`` reads the input (WAV directly, other containers decoded with the
  bundled ``imageio-ffmpeg`` binary), diarizes it with :mod:`diarize`, and emits
  ``<name>.json`` (segments with ``start_s``, ``end_s``, ``speaker``, ``overlap``)
  and ``<name>.rttm`` (the same segments as RTTM ``SPEAKER`` lines), both MIT.
- ``verify`` checks each JSON asset: at least two segments, ``SPEAKER_NN`` labels
  in first-seen order, mixed speech as one ``MIXED`` overlap segment, and every
  boundary within ``0.15`` s of a fresh diarization of the source.
- ``preview`` writes ``<asset>.preview.json`` matching ``generic.schema.json``.
- ``doctor`` checks imports at ``quick`` depth and diarizes a 1 s synthetic tone
  at ``full`` depth.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import diarize
from facet_lib import audiopreview
from facet_runner_sdk import Request, Runner

runner = Runner()

TOOL = {"name": "senko", "version": "0.1.0"}
VERIFIER = "senko@0.1.0"
BOUNDARY_TOL_S = 0.15
MIN_SPEAKER_SEGMENTS = 2
FFMPEG_FLAGS = ("-nostdin", "-hide_banner", "-y")
STDERR_TAIL_CHARS = 2000
PULL_FIX = "facet pull senko"
DOCTOR_RATE_HZ = 16000
DOCTOR_SECONDS = 1.0
DOCTOR_IMPORTS = (
    ("numpy", "numpy"),
    ("soundfile", "soundfile"),
    ("pyloudnorm", "pyloudnorm"),
    ("imageio_ffmpeg", "imageio-ffmpeg"),
)
MIME_TYPES = {"json": "application/json", "rttm": "text/plain"}


def _exe() -> str:
    """Return the bundled static FFmpeg binary path."""
    imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
    return str(imageio_ffmpeg.get_ffmpeg_exe())


def _decode(source: Path, out: Path) -> None:
    """Decode any FFmpeg-readable input to PCM 16-bit WAV, keeping channels."""
    done = subprocess.run(
        [_exe(), *FFMPEG_FLAGS, "-i", str(source), "-acodec", "pcm_s16le", str(out)],
        capture_output=True,
        text=True,
        start_new_session=True,
        check=False,
    )
    if done.returncode != 0:
        tail = (done.stderr or "")[-STDERR_TAIL_CHARS:].strip()
        raise RuntimeError(f"ffmpeg exited {done.returncode}: {tail}")


def _read_mono(source: Path, tmp: Path) -> tuple[Any, int]:
    """Return the source as a mono float signal and its sample rate."""
    target = source
    if source.suffix.lower() != ".wav":
        tmp.mkdir(parents=True, exist_ok=True)
        target = tmp / "source.decoded.wav"
        _decode(source, target)
    samples, rate = audiopreview.read_wav(target)
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    return samples, rate


def _diarize_source(source: Path, tmp: Path) -> tuple[list[diarize.Segment], int, float]:
    """Diarize one source; return its segments, sample rate, and duration in seconds."""
    samples, rate = _read_mono(source, tmp)
    duration = round(len(samples) / rate, 3)
    return diarize.diarize(samples, rate), rate, duration


def _rttm(name: str, segments: Sequence[diarize.Segment]) -> str:
    """RTTM ``SPEAKER`` lines for the segments, one per line."""
    lines = [
        f"SPEAKER {name} 1 {seg.start_s:.3f} {seg.end_s - seg.start_s:.3f} "
        f"<NA> <NA> {seg.speaker} <NA> <NA>"
        for seg in segments
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def _json_text(name: str, rate: int, duration: float, segments: Sequence[diarize.Segment]) -> str:
    """The JSON document: source facts and one row per segment."""
    document = {
        "name": name,
        "sample_rate_hz": rate,
        "duration_s": duration,
        "speakers": len({seg.speaker for seg in segments if not seg.overlap}),
        "overlap_segments": sum(1 for seg in segments if seg.overlap),
        "license": "MIT",
        "segments": [seg.as_row() for seg in segments],
    }
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _asset_descriptor(file: str, name: str, ext: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """One emitted ``text`` asset record for the JSON or RTTM output."""
    return {
        "file": file,
        "name": f"{name}-{ext}",
        "kind": "text",
        "mime": MIME_TYPES[ext],
        "properties": {"license": "MIT", "format": ext, "verifier": VERIFIER},
        "params": {
            "audio": str(params["audio"]),
            "name": name,
            "license": "MIT",
        },
        "seed": None,
        "inputs": [str(params["audio"])],
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Diarize ``audio`` and emit ``<name>.json`` and ``<name>.rttm`` text assets."""
    params = dict(req.inputs)
    source = Path(str(params["audio"]))
    name = str(params["name"])
    out_dir = Path(str(req.out_dir))
    with tempfile.TemporaryDirectory() as folder:
        segments, rate, duration = _diarize_source(source, Path(folder))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.json").write_text(_json_text(name, rate, duration, segments), "utf-8")
    (out_dir / f"{name}.rttm").write_text(_rttm(name, segments), "utf-8")
    assets = [
        _asset_descriptor(f"{name}.json", name, "json", params),
        _asset_descriptor(f"{name}.rttm", name, "rttm", params),
    ]
    return {"tool": dict(TOOL), "assets": assets}


def _entry(file: str, passed: bool, metrics: Mapping[str, Any]) -> dict[str, Any]:
    """Build one verify verdict entry."""
    return {
        "file": file,
        "passed": passed,
        "metrics": dict(metrics),
        "thresholds": {"boundary_tol_s": BOUNDARY_TOL_S},
        "verifier": VERIFIER,
    }


def _speaker_problems(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Label rules: SPEAKER_NN in first-seen order, and MIXED only for overlap rows."""
    problems: list[str] = []
    order: list[str] = []
    for row in rows:
        speaker = str(row["speaker"])
        if bool(row["overlap"]) != (speaker == diarize.MIXED_LABEL):
            problems.append(f"overlap flag disagrees with label {speaker!r}")
        if not row["overlap"] and speaker not in order:
            order.append(speaker)
    expected = [f"SPEAKER_{index:02d}" for index in range(len(order))]
    if order != expected:
        problems.append(f"speaker labels {order} are not in first-seen SPEAKER_NN order")
    if len(order) < MIN_SPEAKER_SEGMENTS:
        problems.append(f"expected at least {MIN_SPEAKER_SEGMENTS} speakers, got {len(order)}")
    return problems


def _boundary_problems(
    rows: Sequence[Mapping[str, Any]], reference: Sequence[diarize.Segment]
) -> list[str]:
    """Segment count and every boundary within tolerance of the fresh diarization."""
    if len(rows) != len(reference):
        return [f"expected {len(reference)} segments, got {len(rows)}"]
    problems: list[str] = []
    for row, ref in zip(rows, reference, strict=True):
        for key, expected in (("start_s", ref.start_s), ("end_s", ref.end_s)):
            error = abs(float(row[key]) - expected)
            if error > BOUNDARY_TOL_S:
                problems.append(f"{key} {row[key]} is {error:.3f} s from {expected}")
    return problems


def _verify_json(path: Path, source: Path, tmp: Path) -> dict[str, Any]:
    """Verify one emitted JSON asset against a fresh diarization of its source."""
    document = json.loads(path.read_text(encoding="utf-8"))
    rows = document["segments"]
    reference, _rate, _duration = _diarize_source(source, tmp)
    problems = _speaker_problems(rows) + _boundary_problems(rows, reference)
    metrics = {"segments": len(rows), "reference_segments": len(reference), "license": "MIT"}
    if problems:
        return _entry(path.name, False, {**metrics, "error": "; ".join(problems)})
    return _entry(path.name, True, metrics)


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify speaker labels, segment count, and boundaries for each JSON asset."""
    params = dict(req.inputs)
    source = Path(str(params["audio"]))
    entries: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as folder:
        for index, path in enumerate(req.assets):
            if path.suffix.lower() != ".json":
                continue
            try:
                entries.append(_verify_json(path, source, Path(folder) / f"asset-{index}"))
            except (OSError, ValueError, KeyError, RuntimeError) as exc:
                entries.append(
                    _entry(path.name, False, {"error": f"{path.name}: cannot verify: {exc}"})
                )
    if not entries:
        entries.append(_entry("<missing>", False, {"error": "no JSON segment asset found"}))
    return {"assets": entries}


def _preview_fields(document: Mapping[str, Any]) -> dict[str, Any]:
    """Scalar fields for the generic preview of one diarization document."""
    return {
        "duration_s": document["duration_s"],
        "speakers": document["speakers"],
        "segments": len(document["segments"]),
        "overlap_segments": document["overlap_segments"],
        "license": "MIT",
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` matching ``generic.schema.json`` for each JSON."""
    entries: list[dict[str, Any]] = []
    for path in req.assets:
        if path.suffix.lower() != ".json":
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        data = {
            "preview": 1,
            "kind": "text",
            "summary": f"diarize · {document['speakers']} speakers · {path.stem}"[:160],
            "fields": _preview_fields(document),
        }
        preview_name = f"{path.name}.preview.json"
        (Path(str(req.out_dir)) / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """Build one doctor check record."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else PULL_FIX}


def _doctor_imports() -> dict[str, Any]:
    """Verify every runtime import and report its version."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', distribution)}")
        except Exception as exc:  # catch-all: report all broken imports together
            broken.append(f"{module_name}: {exc}")
    if broken:
        return _check("imports", False, "; ".join(broken))
    return _check("imports", True, ", ".join(found))


def _doctor_roundtrip() -> dict[str, Any]:
    """Full depth: diarize a 1 s synthetic tone and expect exactly one speaker."""
    numpy = importlib.import_module("numpy")
    count = int(DOCTOR_SECONDS * DOCTOR_RATE_HZ)
    t = numpy.arange(count, dtype=numpy.float64) / DOCTOR_RATE_HZ
    segments = diarize.diarize(0.5 * numpy.sin(2.0 * numpy.pi * 440.0 * t), DOCTOR_RATE_HZ)
    labels = [seg.speaker for seg in segments]
    if labels != ["SPEAKER_00"]:
        return _check("roundtrip", False, f"1 s tone gave {labels}, expected one SPEAKER_00")
    return _check("roundtrip", True, "1 s tone diarized to one SPEAKER_00 segment")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Quick: imports. Full: also diarize a 1 s synthetic tone."""
    checks = [_doctor_imports()]
    if req.depth == "full":
        checks.append(_doctor_roundtrip())
    return {"checks": checks}


runner.main()
