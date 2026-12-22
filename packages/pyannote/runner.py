"""The pyannote package runner: high-accuracy speaker diarization on CPU.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the environment
at pull):

- ``run`` diarizes ``audio`` with the gated
  ``pyannote/speaker-diarization-community-1`` pipeline (lazy
  ``Pipeline.from_pretrained`` with the stored ``hf-token`` when set) and
  emits ``<name>.json`` (segments with ``start_s``, ``end_s``, ``speaker``,
  ``overlap``; exclusive mode adds speaker-attributed ``words`` and
  ``utterances``) and ``<name>.rttm`` (the same segments as RTTM ``SPEAKER``
  lines). The JSON license record is MIT code plus the gated model note.
- ``verify`` checks the JSON through :mod:`cross`: segment labels and bounds,
  the license record, and — in exclusive mode — full word attribution
  against the transcript sidecar, plus boundaries within ``0.15`` s of a
  fresh diarization of the source.
- ``preview`` writes ``<asset>.preview.json`` matching ``generic.schema.json``.
- ``doctor`` checks imports and gated-repo access at ``quick`` depth and adds
  a stdlib cross roundtrip at ``full`` depth.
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

import cross
from facet_lib import audiopreview
from facet_runner_sdk import Request, Runner, secret

runner = Runner()

TOOL = {"name": "pyannote", "version": "0.1.0"}
VERIFIER = "pyannote@0.1.0"
REPO = "pyannote/speaker-diarization-community-1"
TERMS_URL = f"https://huggingface.co/{REPO}"
SECRET_NAME = "hf-token"
BOUNDARY_TOL_S = 0.15
MIN_WORD_ATTRIBUTION = 1.0
MIN_SPEAKERS = 1
MAX_SPEAKERS = 20
MODES = ("standard", "exclusive")
FFMPEG_FLAGS = ("-nostdin", "-hide_banner", "-y")
STDERR_TAIL_CHARS = 2000
PULL_FIX = "facet pull pyannote"
AUTH_FIX = f"accept {TERMS_URL} and run facet auth login pyannote"
DOCTOR_IMPORTS = (
    ("pyannote.audio", "pyannote-audio"),
    ("huggingface_hub", "huggingface-hub"),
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
    """Decode any FFmpeg-readable input to PCM 16-bit WAV."""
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


def _wav_source(source: Path, tmp: Path) -> Path:
    """A WAV path the pipeline can read, decoding other containers first."""
    if source.suffix.lower() == ".wav":
        return source
    tmp.mkdir(parents=True, exist_ok=True)
    target = tmp / "source.decoded.wav"
    _decode(source, target)
    return target


def _token() -> str | None:
    """The stored Hugging Face token, or None when it was never stored."""
    try:
        return str(secret(SECRET_NAME))
    except KeyError:
        return None


def _pipeline(token: str | None) -> Any:
    """The gated community pipeline, authenticated when a token is stored."""
    module = importlib.import_module("pyannote.audio")
    if token:
        try:
            return module.Pipeline.from_pretrained(REPO, token=token)
        except TypeError:
            return module.Pipeline.from_pretrained(REPO, use_auth_token=token)
    return module.Pipeline.from_pretrained(REPO)


def _bounds(params: Mapping[str, Any]) -> dict[str, int]:
    """Speaker bounds for the pipeline: both set together, each 1..20."""
    low = params.get("min-speakers")
    high = params.get("max-speakers")
    if low is None and high is None:
        return {}
    if low is None or high is None:
        raise ValueError("min-speakers and max-speakers must be set together")
    if (
        isinstance(low, bool)
        or isinstance(high, bool)
        or not isinstance(low, int)
        or not isinstance(high, int)
    ):
        raise ValueError("min-speakers and max-speakers must be integers")
    if not (MIN_SPEAKERS <= low <= MAX_SPEAKERS and MIN_SPEAKERS <= high <= MAX_SPEAKERS):
        raise ValueError(f"speaker bounds must be {MIN_SPEAKERS}..{MAX_SPEAKERS}")
    if low > high:
        raise ValueError("min-speakers is above max-speakers")
    return {"min_speakers": low, "max_speakers": high}


def _mode(params: Mapping[str, Any]) -> str:
    """The piece's mode, refused unless it is a declared value."""
    mode = str(params.get("mode", "standard"))
    if mode not in MODES:
        raise ValueError(f"mode {mode!r} is not one of {list(MODES)}")
    return mode


def _annotation_to_raw(annotation: Any) -> list[dict[str, Any]]:
    """Pipeline annotation turns as plain rows the cross module normalizes.

    Accepts pyannote 4.0's direct ``(turn, speaker)`` iteration as well as
    ``itertracks(yield_label=True)`` ``(turn, track, speaker)`` rows.
    """
    try:
        iterable = annotation.itertracks(yield_label=True)
    except AttributeError:
        iterable = iter(annotation)
    rows: list[dict[str, Any]] = []
    for row in iterable:
        turn, speaker = row[0], row[-1]
        rows.append(
            {"start_s": float(turn.start), "end_s": float(turn.end), "speaker": str(speaker)}
        )
    return rows


def _annotation_for(output: Any, exclusive: bool) -> Any:
    """The pipeline's exclusive vs regular diarization (pyannote 4.0 community-1).

    ``exclusive_speaker_diarization`` keeps one speaker per instant for STT
    alignment; ``speaker_diarization`` keeps overlaps. A bare annotation from
    an older pipeline is used as-is for either mode.
    """
    name = "exclusive_speaker_diarization" if exclusive else "speaker_diarization"
    selected = getattr(output, name, None)
    return selected if selected is not None else output


def _diarize(
    source: Path, tmp: Path, bounds: Mapping[str, int], exclusive: bool
) -> list[cross.Segment]:
    """Raw pipeline turns normalized to sorted millisecond segments."""
    wav = _wav_source(source, tmp)
    pipeline = _pipeline(_token())
    output = pipeline(str(wav), **dict(bounds))
    rows = _annotation_to_raw(_annotation_for(output, exclusive))
    return cross.normalize_segments(rows, exclusive=exclusive)


def _rttm(name: str, segments: Sequence[cross.Segment]) -> str:
    """RTTM ``SPEAKER`` lines for the segments, one per line."""
    return cross.to_rttm(name, segments)


def _license_record() -> dict[str, Any]:
    """MIT code plus the gated model note every JSON asset carries."""
    return {"code": "MIT", "model": REPO, "model_spdx": "CC-BY-4.0", "gated": True}


def _json_text(
    name: str,
    rate: int,
    duration: float,
    segments: Sequence[cross.Segment],
    words: Sequence[Mapping[str, Any]] | None,
    utterances: Sequence[Mapping[str, Any]] | None,
) -> str:
    """The JSON document: source facts, the license record, and one row per segment."""
    document: dict[str, Any] = {
        "name": name,
        "sample_rate_hz": rate,
        "duration_s": duration,
        "speakers": len({seg.speaker for seg in segments if not seg.overlap}),
        "overlap_segments": sum(1 for seg in segments if seg.overlap),
        "license": _license_record(),
        "segments": [seg.as_row() for seg in segments],
    }
    if words is not None and utterances is not None:
        document["words"] = list(words)
        document["utterances"] = list(utterances)
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _asset_descriptor(file: str, name: str, ext: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """One emitted ``text`` asset record for the JSON or RTTM output."""
    inputs: dict[str, Any] = {
        "audio": str(params["audio"]),
        "name": name,
        "mode": str(params.get("mode", "standard")),
    }
    asset_inputs = [str(params["audio"])]
    if params.get("transcript") is not None:
        inputs["transcript"] = str(params["transcript"])
        asset_inputs.append(str(params["transcript"]))
    for key in ("min-speakers", "max-speakers"):
        if params.get(key) is not None:
            inputs[key] = params[key]
    return {
        "file": file,
        "name": f"{name}-{ext}",
        "kind": "text",
        "mime": MIME_TYPES[ext],
        "properties": {"license": "MIT", "format": ext, "verifier": VERIFIER},
        "params": inputs,
        "seed": None,
        "inputs": asset_inputs,
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Diarize ``audio`` and emit ``<name>.json`` and ``<name>.rttm`` text assets."""
    params = dict(req.inputs)
    source = Path(str(params["audio"]))
    name = str(params["name"])
    mode = _mode(params)
    bounds = _bounds(params)
    transcript = params.get("transcript")
    if transcript is not None and mode != "exclusive":
        raise ValueError("transcript is refused in standard mode; use exclusive mode")
    if mode == "exclusive" and transcript is None:
        raise ValueError("exclusive mode needs a transcript sidecar")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        wav = _wav_source(source, tmp)
        samples, rate = audiopreview.read_wav(wav)
        duration = round(len(samples) / rate, 3)
        segments = _diarize(wav, tmp / "pipeline", bounds, mode == "exclusive")
        words = utterances = None
        if mode == "exclusive":
            assert transcript is not None
            words, utterances = cross.attribute_words(
                segments, cross.load_transcript_words(Path(str(transcript)))
            )
    out_dir = Path(str(req.out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.json").write_text(
        _json_text(name, rate, duration, segments, words, utterances), "utf-8"
    )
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
        "thresholds": {
            "boundary_tol_s": BOUNDARY_TOL_S,
            "min_word_attribution": MIN_WORD_ATTRIBUTION,
        },
        "verifier": VERIFIER,
    }


def _problems(
    document: Mapping[str, Any],
    exclusive: bool,
    has_transcript: bool,
    expected_words: Sequence[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Contract problems through the cross module (license, labels, attribution)."""
    return cross.verify_document(document, exclusive, has_transcript, expected_words=expected_words)


def _boundary_problems(
    rows: Sequence[Mapping[str, Any]], reference: Sequence[cross.Segment]
) -> list[str]:
    """Segment count, speakers, and every boundary within tolerance of the fresh diarization."""
    if len(rows) != len(reference):
        return [f"expected {len(reference)} segments, got {len(rows)}"]
    problems: list[str] = []
    for row, ref in zip(rows, reference, strict=True):
        if row.get("speaker") != ref.speaker:
            problems.append(f"speaker {row.get('speaker')!r} does not match {ref.speaker!r}")
        for key, expected in (("start_s", ref.start_s), ("end_s", ref.end_s)):
            error = abs(float(row[key]) - expected)
            if error > BOUNDARY_TOL_S:
                problems.append(f"{key} {row[key]} is {error:.3f} s from {expected}")
    return problems


def _word_attribution_metric(
    document: Mapping[str, Any], expected_words: Sequence[Mapping[str, Any]] | None
) -> float | None:
    """Share of expected words carrying a non-empty speaker label."""
    words = document.get("words")
    if not isinstance(words, list):
        return None
    attributed = sum(
        1
        for word in words
        if isinstance(word, Mapping) and isinstance(word.get("speaker"), str) and word["speaker"]
    )
    total = len(expected_words) if expected_words is not None else len(words)
    if total == 0:
        return 0.0
    return round(attributed / total, 3)


def _verify_json(path: Path, params: Mapping[str, Any], tmp: Path) -> dict[str, Any]:
    """Verify one emitted JSON asset against its sidecar and a fresh diarization."""
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, Mapping):
        return _entry(path.name, False, {"error": "JSON document is not an object"})
    rows = document.get("segments")
    if not isinstance(rows, list):
        return _entry(path.name, False, {"error": "segments must be a list"})
    mode = _mode(params)
    exclusive = mode == "exclusive"
    has_transcript = params.get("transcript") is not None
    expected_words: list[dict[str, Any]] | None = None
    problems: list[str] = []
    if exclusive and has_transcript:
        expected_words = cross.load_transcript_words(Path(str(params["transcript"])))
    problems += _problems(document, exclusive, has_transcript, expected_words)
    metrics: dict[str, Any] = {
        "segments": len(rows),
        "license": "MIT",
        "mode": mode,
    }
    if exclusive and isinstance(document.get("words"), list):
        metrics["words"] = len(document["words"])
        metrics["word_attribution"] = _word_attribution_metric(document, expected_words)
    if not problems:
        reference = _diarize(Path(str(params["audio"])), tmp, _bounds(params), exclusive)
        problems += _boundary_problems(rows, reference)
    if problems:
        return _entry(path.name, False, {**metrics, "error": "; ".join(problems)})
    return _entry(path.name, True, metrics)


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify labels, bounds, the license record, and exclusive word attribution."""
    params = dict(req.inputs)
    entries: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as folder:
        for index, path in enumerate(req.assets):
            if path.suffix.lower() != ".json":
                continue
            try:
                entries.append(_verify_json(path, params, Path(folder) / f"asset-{index}"))
            except (OSError, ValueError, KeyError, RuntimeError, TypeError) as exc:
                entries.append(
                    _entry(path.name, False, {"error": f"{path.name}: cannot verify: {exc}"})
                )
    if not entries:
        entries.append(_entry("<missing>", False, {"error": "no JSON segment asset found"}))
    return {"assets": entries}


def _preview_fields(document: Mapping[str, Any]) -> dict[str, Any]:
    """Scalar fields for the generic preview of one diarization document."""
    fields: dict[str, Any] = {
        "duration_s": document["duration_s"],
        "speakers": document["speakers"],
        "segments": len(document["segments"]),
        "overlap_segments": document["overlap_segments"],
        "license": "MIT",
    }
    if isinstance(document.get("words"), list):
        fields["words"] = len(document["words"])
    if isinstance(document.get("utterances"), list):
        fields["utterances"] = len(document["utterances"])
    return fields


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


def _check(name: str, ok: bool, detail: str, fix: str | None = None) -> dict[str, Any]:
    """Build one doctor check record."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else (fix or PULL_FIX)}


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


def _doctor_gated_access() -> dict[str, Any]:
    """Whether the gated repo answers: access status before any run."""
    token = _token()
    try:
        hub = importlib.import_module("huggingface_hub")
        api = hub.HfApi(token=token) if token else hub.HfApi()
        info = api.model_info(REPO)
    except Exception as exc:  # catch-all: any failure is a denied gate
        return _check(
            "gated_access",
            False,
            f"{REPO} is not reachable: {exc}; accept {TERMS_URL} and store {SECRET_NAME}",
            fix=AUTH_FIX,
        )
    detail = f"{REPO} answers ({TERMS_URL})"
    if token is None:
        if getattr(info, "gated", False):
            return _check(
                "gated_access",
                False,
                f"{detail}; {SECRET_NAME} is not stored, accept terms and store a token",
                fix=AUTH_FIX,
            )
        detail += f"; {SECRET_NAME} is not stored, gated downloads will fail"
    return _check("gated_access", True, detail)


def _doctor_cross_roundtrip() -> dict[str, Any]:
    """Full depth: cross two segments with four words and expect full attribution."""
    segments = cross.normalize_segments(
        [
            {"start_s": 0.0, "end_s": 1.0, "speaker": "SPEAKER_00"},
            {"start_s": 1.0, "end_s": 2.0, "speaker": "SPEAKER_01"},
        ],
        exclusive=True,
    )
    words = [
        {"start_s": 0.0, "end_s": 0.5, "word": "hola"},
        {"start_s": 0.5, "end_s": 1.0, "word": "mundo"},
        {"start_s": 1.0, "end_s": 1.5, "word": "adiós"},
        {"start_s": 1.5, "end_s": 2.0, "word": "luna"},
    ]
    attributed, utterances = cross.attribute_words(segments, words)
    owners = [word["speaker"] for word in attributed]
    if owners != ["SPEAKER_00", "SPEAKER_00", "SPEAKER_01", "SPEAKER_01"]:
        return _check("cross_roundtrip", False, f"words went to {owners}")
    expected_utterances = len(segments)
    if len(utterances) != expected_utterances:
        detail = f"expected {expected_utterances} utterances, got {len(utterances)}"
        return _check("cross_roundtrip", False, detail)
    return _check("cross_roundtrip", True, "4 words attributed to 2 utterances")


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Quick: imports and gated access. Full: also a stdlib cross roundtrip."""
    checks = [_doctor_imports(), _doctor_gated_access()]
    if req.depth == "full":
        checks.append(_doctor_cross_roundtrip())
    return {"checks": checks}


runner.main()
