"""The voicecorpus package runner: single-speaker clips by voice similarity.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` embeds the reference and every long-enough
transcript segment with SpeechBrain's ECAPA-TDNN, keeps segments above the
similarity threshold, joins and splits them into clips, renders 24 kHz mono
16-bit WAVs with fades and peak normalisation, and writes ``<name>.corpus.json``;
``verify`` re-reads every clip and checks duration, format, peak and mean
similarity against the reference; ``preview`` writes the generic preview file;
``doctor`` checks imports and the model at ``quick`` depth and embeds a tiny
synthetic signal at ``full`` depth.

Heavy imports go through ``importlib`` inside the functions, so a broken
environment still lets the doctor report which import fails instead of dying on
a top-level import.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import sys
import tempfile
import time
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import corpus
from facet_lib import audiopreview
from facet_runner_sdk import Request, Runner

runner = Runner()

MODEL_ID = "ecapa-voxceleb"
TOOL = {"name": "speechbrain", "version": "1.0.3"}
VERIFIER = "speechbrain-ecapa-voxceleb@0f99f2d0"
#: Verify checks clips against this peak ceiling.
PEAK_CEILING_DBFS = -1.0
#: Doctor full-depth probe: one second of 220 Hz sine.
DOCTOR_RATE_HZ = 16000
DOCTOR_SECONDS = 1.0
DOCTOR_IMPORTS = (
    ("speechbrain", "speechbrain"),
    ("torch", "torch"),
    ("torchaudio", "torchaudio"),
    ("soundfile", "soundfile"),
    ("numpy", "numpy"),
    ("pyloudnorm", "pyloudnorm"),
)


def _manifest() -> dict[str, Any]:
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _load_classifier(req: Request) -> Any:
    """Load the ECAPA speaker encoder offline from the pulled model snapshot."""
    speechbrain_inference = importlib.import_module("speechbrain.inference.speaker")
    encoder_classifier = speechbrain_inference.EncoderClassifier
    source = req.model_path(MODEL_ID)
    # SpeechBrain writes symlinks into savedir; keep it disposable.
    tmp = tempfile.TemporaryDirectory(prefix="voicecorpus-sb-")
    classifier = encoder_classifier.from_hparams(
        source=str(source),
        savedir=tmp.name,
        run_opts={"device": "cpu"},
    )
    classifier._voicecorpus_tmp = tmp  # keep it alive for the process lifetime
    return classifier


def _embed(classifier: Any, samples: Any, rate: int) -> Any:
    """Return a 1-D speaker embedding for an audio clip."""
    torch = importlib.import_module("torch")
    signal = corpus.resample(samples, rate, corpus.EMBED_RATE_HZ)
    tensor = torch.tensor(signal, dtype=torch.float32).unsqueeze(0)
    with torch.no_grad():
        embedding = classifier.encode_batch(tensor)
    arr = embedding.detach().cpu().numpy().reshape(-1)
    return arr


def _reference_embedding(classifier: Any, ref_path: Path) -> Any:
    samples, rate = audiopreview.read_wav(ref_path)
    duration = corpus.to_mono(samples).size / float(rate) if rate else 0.0
    corpus.validate_reference_duration(duration)
    return _embed(classifier, samples, rate)


def _segment_embeddings(
    classifier: Any,
    audio: Any,
    rate: int,
    segments: Sequence[corpus.Segment],
    ref_emb: Any,
    threshold: float,
) -> tuple[list[float], int, int]:
    similarities: list[float] = []
    kept = 0
    dropped = 0
    for segment in segments:
        if segment.duration_s < corpus.MIN_EMBED_S:
            similarities.append(-1.0)
            dropped += 1
            continue
        chunk = corpus.slice_audio(audio, rate, segment.start_s, segment.end_s)
        emb = _embed(classifier, chunk, rate)
        sim = corpus.cosine_similarity(ref_emb, emb)
        similarities.append(sim)
        if sim >= threshold:
            kept += 1
        else:
            dropped += 1
    return similarities, kept, dropped


def _write_wav(path: Path, samples: Any, rate: int) -> None:
    soundfile = importlib.import_module("soundfile")
    pcm = corpus.to_pcm16(samples)
    soundfile.write(str(path), pcm, rate, subtype="PCM_16")


def _render_runs(
    audio: Any, rate: int, runs: Sequence[corpus.Run], out_dir: Path, name: str
) -> list[dict[str, Any]]:
    clips: list[dict[str, Any]] = []
    for index, run in enumerate(runs, start=1):
        chunk = corpus.slice_audio(audio, rate, run.start_s, run.end_s)
        rendered = corpus.render_clip(chunk, rate)
        file_name = f"{name}-{index:03d}.wav"
        _write_wav(out_dir / file_name, rendered, corpus.OUT_RATE_HZ)
        clips.append(
            {
                "file": file_name,
                "start": round(run.start_s, 3),
                "end": round(run.end_s, 3),
                "seconds": round(rendered.size / float(corpus.OUT_RATE_HZ), 3),
                "similarity": round(run.similarity, 4),
                "text": run.text,
            }
        )
    return clips


def _params(params: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "audio": str(params["audio"]),
        "transcript": str(params["transcript"]),
        "reference": str(params["reference"]),
        "name": str(params["name"]),
        "threshold": float(params.get("threshold", 0.55)),
        "min-seconds": float(params.get("min-seconds", 7)),
        "max-seconds": float(params.get("max-seconds", 30)),
    }


def _run_error(message: str) -> ValueError:
    return ValueError(message)


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    name = str(params["name"])
    threshold = float(params.get("threshold", 0.55))
    min_seconds = float(params.get("min-seconds", 7))
    max_seconds = float(params.get("max-seconds", 30))
    corpus.validate_bounds(min_seconds, max_seconds)

    audio_path = Path(str(params["audio"]))
    transcript_path = Path(str(params["transcript"]))
    ref_path = Path(str(params["reference"]))

    segments = corpus.load_segments(transcript_path)
    classifier = _load_classifier(req)
    ref_emb = _reference_embedding(classifier, ref_path)
    audio, rate = audiopreview.read_wav(audio_path)
    mono = corpus.to_mono(audio)

    similarities, kept, dropped = _segment_embeddings(
        classifier, mono, rate, segments, ref_emb, threshold
    )

    runs = corpus.select_and_group(segments, similarities, threshold, min_seconds, max_seconds)
    if not runs:
        raise _run_error(
            "no clip met the similarity and duration rules; lower threshold or check the reference"
        )

    clips = _render_runs(mono, rate, runs, req.out_dir, name)
    corpus_json = corpus.build_corpus_json(
        clips, threshold, min_seconds, max_seconds, kept, dropped
    )
    corpus_json["model_id"] = MODEL_ID
    corpus_path = req.out_dir / f"{name}.corpus.json"
    corpus_path.write_text(
        json.dumps(corpus_json, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    for warning in corpus_json.get("warnings", []):
        print(f"WARNING: {warning}", file=sys.stderr)

    properties = {
        "model_id": MODEL_ID,
        "clips": len(clips),
        "total_seconds": corpus_json["total_seconds"],
        "threshold": threshold,
        "min_seconds": min_seconds,
        "max_seconds": max_seconds,
        "segments_kept": kept,
        "segments_dropped": dropped,
        "warnings": list(corpus_json.get("warnings", [])),
    }
    assets = [
        {
            "file": clip["file"],
            "name": Path(clip["file"]).stem,
            "kind": "audio",
            "mime": "audio/wav",
            "properties": {
                "seconds": clip["seconds"],
                "start_s": clip["start"],
                "end_s": clip["end"],
                "similarity": clip["similarity"],
                "sample_rate_hz": corpus.OUT_RATE_HZ,
                "channels": 1,
            },
            "params": _params(params),
            "seed": None,
            "inputs": [str(audio_path), str(transcript_path), str(ref_path)],
        }
        for clip in clips
    ]
    assets.append(
        {
            "file": corpus_path.name,
            "name": name,
            "kind": "text",
            "mime": "application/json",
            "properties": properties,
            "params": _params(params),
            "seed": None,
            "inputs": [str(audio_path), str(transcript_path), str(ref_path)],
        }
    )
    return {"tool": dict(TOOL), "assets": assets}


def _clip_verdict(
    path: Path,
    ref_emb: Any,
    classifier: Any,
    threshold: float,
    min_seconds: float,
    max_seconds: float,
) -> dict[str, Any]:
    try:
        samples, rate = audiopreview.read_wav(path)
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": {},
            "verifier": VERIFIER,
        }
    mono = corpus.to_mono(samples)
    duration = mono.size / float(rate) if rate else 0.0
    channels = audiopreview.channels(samples)
    peak = corpus.wav_peak_dbfs(mono)
    emb = _embed(classifier, mono, rate)
    similarity = corpus.cosine_similarity(ref_emb, emb)
    problems: list[str] = []
    if duration < min_seconds - 1e-6 or duration > max_seconds + 1e-6:
        problems.append(f"duration {duration:.3f} s is outside {min_seconds:g}..{max_seconds:g} s")
    if int(rate) != corpus.OUT_RATE_HZ:
        problems.append(f"sample rate is {rate}, not {corpus.OUT_RATE_HZ}")
    if int(channels) != 1:
        problems.append(f"channels is {channels}, not 1")
    if peak > PEAK_CEILING_DBFS:
        problems.append(f"peak {peak:.2f} dBFS is above {PEAK_CEILING_DBFS}")
    if similarity < threshold:
        problems.append(f"similarity {similarity:.4f} is below threshold {threshold:g}")
    metrics = {
        "duration_s": round(duration, 3),
        "sample_rate_hz": int(rate),
        "channels": int(channels),
        "peak_dbfs": round(peak, 2),
        "similarity": round(similarity, 4),
    }
    return {
        "file": path.name,
        "passed": not problems,
        "metrics": metrics if not problems else {**metrics, "error": "; ".join(problems)},
        "thresholds": {
            "min_seconds": min_seconds,
            "max_seconds": max_seconds,
            "sample_rate_hz": corpus.OUT_RATE_HZ,
            "channels": 1,
            "peak_ceiling_dbfs": PEAK_CEILING_DBFS,
            "threshold": threshold,
        },
        "verifier": VERIFIER,
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    threshold = float(params.get("threshold", 0.55))
    min_seconds = float(params.get("min-seconds", 7))
    max_seconds = float(params.get("max-seconds", 30))
    ref_path = Path(str(params["reference"]))
    classifier = _load_classifier(req)
    ref_emb = _reference_embedding(classifier, ref_path)

    entries: list[dict[str, Any]] = []
    for path in req.assets:
        if path.suffix.lower() == ".wav":
            entries.append(
                _clip_verdict(path, ref_emb, classifier, threshold, min_seconds, max_seconds)
            )
        elif path.suffix.lower() == ".json":
            entries.append(_verify_corpus_json(path))
        else:
            entries.append(
                {
                    "file": path.name,
                    "passed": True,
                    "metrics": {"skipped": "unsupported asset type"},
                    "thresholds": {},
                    "verifier": VERIFIER,
                }
            )
    return {"assets": entries}


def _verify_corpus_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": {},
            "verifier": VERIFIER,
        }
    clips = data.get("clips")
    ok = isinstance(clips, list)
    return {
        "file": path.name,
        "passed": ok,
        "metrics": {"clips": len(clips) if isinstance(clips, list) else 0},
        "thresholds": {},
        "verifier": VERIFIER,
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for path in req.assets:
        preview_name = f"{path.name}.preview.json"
        data = _preview_corpus(path) if path.suffix.lower() == ".json" else _preview_audio(path)
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _preview_corpus(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    total = float(data.get("total_seconds") or 0.0)
    clips = data.get("clips") if isinstance(data.get("clips"), list) else []
    warnings = data.get("warnings") if isinstance(data.get("warnings"), list) else []
    summary = f"{len(clips)} clip(s) · {total:.1f} s total"
    if warnings:
        summary += " · warnings"
    rows = []
    for clip in clips:
        if isinstance(clip, dict):
            rows.append(
                f"{clip.get('file', '?')}\t{clip.get('start', '?')}-{clip.get('end', '?')}s"
                f"\t{clip.get('seconds', '?')}s\tsim={clip.get('similarity', '?')}"
            )
    table = "\n".join(rows) if rows else "(no clips)"
    fields: dict[str, Any] = {
        "clips": len(clips),
        "total_seconds": round(total, 3),
        "threshold": data.get("threshold"),
        "segments_kept": data.get("segments_kept"),
        "segments_dropped": data.get("segments_dropped"),
        "warnings": len(warnings),
        "table": table,
    }
    return {"preview": 1, "kind": "text", "summary": summary[:160], "fields": fields}


def _preview_audio(path: Path) -> dict[str, Any]:
    samples, rate = audiopreview.read_wav(path)
    duration = corpus.to_mono(samples).size / float(rate) if rate else 0.0
    summary = f"{path.name} · {duration:.1f} s · {rate} Hz mono"
    return {
        "preview": 1,
        "kind": "text",
        "summary": summary[:160],
        "fields": {
            "duration_s": round(duration, 3),
            "sample_rate_hz": int(rate),
            "channels": int(audiopreview.channels(samples)),
        },
    }


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_imports(), _doctor_model(req)]
    if req.depth == "full":
        checks.append(_doctor_embed(req))
    return {"checks": checks}


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else "facet pull voicecorpus"}


def _doctor_imports() -> dict[str, Any]:
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            module = importlib.import_module(module_name)
            version = getattr(module, "__version__", _version(distribution))
            found.append(f"{module_name} {version}")
        except Exception as exc:  # noqa: BLE001
            broken.append(f"{module_name}: {exc}")
    if broken:
        return _check("imports", False, "; ".join(broken))
    return _check("imports", True, ", ".join(found))


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_model(req: Request) -> dict[str, Any]:
    try:
        path = req.model_path(MODEL_ID)
    except KeyError:
        return _check("model", False, f"{MODEL_ID}: not in this request")
    if not path.exists():
        return _check("model", False, f"{path}: missing")
    expected = None
    for model in _manifest().get("models", []):
        if str(model.get("id")) == MODEL_ID:
            expected = int(model.get("bytes", 0))
            break
    size = _tree_bytes(path)
    if expected and size != expected:
        return _check("model", False, f"{MODEL_ID}: {size} bytes, manifest says {expected}")
    return _check("model", True, f"{MODEL_ID} {size} B")


def _tree_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(child.stat().st_size for child in path.rglob("*") if child.is_file())


def _doctor_embed(req: Request) -> dict[str, Any]:
    started = time.monotonic()
    try:
        classifier = _load_classifier(req)
        numpy = importlib.import_module("numpy")
        sample_count = int(DOCTOR_RATE_HZ * DOCTOR_SECONDS)
        t = numpy.linspace(0.0, DOCTOR_SECONDS, sample_count, endpoint=False)
        signal = (0.1 * numpy.sin(2 * numpy.pi * 220.0 * t)).astype(numpy.float64)
        emb = _embed(classifier, signal, DOCTOR_RATE_HZ)
        if emb.size == 0:
            raise RuntimeError("empty embedding")
    except Exception as exc:  # noqa: BLE001
        elapsed = time.monotonic() - started
        return _check("embed", False, f"embedding failed after {elapsed:.1f} s: {exc}")
    elapsed = time.monotonic() - started
    return _check("embed", True, f"1.0 s synthetic sine embedded in {elapsed:.1f} s")


runner.main()
