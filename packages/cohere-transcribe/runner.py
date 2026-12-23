"""The cohere-transcribe package runner: offline transcription on CPU.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` transcribes the audio with the Cohere
Transcribe 2 Nano snapshot through sherpa-onnx on CPU — ``nano`` is the
only model today, reserved for the full 2B model later — and writes the
transcript, the subtitles and the timed JSON sidecar; ``verify`` judges
the transcript by its presence, its timed words and, when the piece
carries the reference text, by the word error rate against it; ``preview``
writes the generic preview file; ``doctor`` checks the tool at ``quick``
and ``full`` depth.

Heavy imports go through ``importlib`` inside the functions: the pure side
(``textnorm``, ``formats``) is stdlib-only, so a broken environment still
lets the doctor report *which* import fails instead of dying on a top-level
import.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import re
import struct
import sys
import tempfile
import time
import tomllib
import wave
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import formats
from facet_lib import textnorm
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The manifest's model ids, one per ``model`` input value.
MODEL_IDS = {
    "nano": "cohere-nano-transcribe",
}
VERIFIER = "cohere-nano@7c4a1d9"
#: The tool is pinned by the manifest and the lock.
TOOL = {"name": "sherpa-onnx", "version": "2.0.4"}
#: The manifest's only verify threshold, repeated here so a run never drifts.
WER_MAX = 0.10
THRESHOLDS = {
    "wer_max": WER_MAX,
}
#: ``language`` values that let the backend detect the language itself.
AUTO_LANGUAGES = frozenset({"", "auto"})
#: Imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("sherpa_onnx", "sherpa-onnx"),
    ("av", "av"),
)
#: The sample rate every decode is resampled to, and the doctor clip's rate.
DOCTOR_RATE_HZ = 16000
#: The doctor's throwaway clip: one second of digital silence.
DOCTOR_SECONDS_S = 1.0
#: A pause longer than this between two words starts a new segment.
SEGMENT_GAP_S = 0.6
#: A cue longer than this many words is cut: subtitles stay readable.
SEGMENT_MAX_WORDS = 30
#: Bracketed non-speech markers the clean mode drops.
MARKER_RE = re.compile(r"\[[^\[\]]*\]")


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the doctor's model byte sizes."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _model_name(params: Mapping[str, Any]) -> str:
    """The piece's ``model`` input, defaulted to ``nano``."""
    return str(params.get("model") or "nano")


def _model_id(params: Mapping[str, Any]) -> str:
    """The manifest model id the piece's ``model`` input names; nano by default."""
    return MODEL_IDS[_model_name(params)]


def _mode(params: Mapping[str, Any]) -> str:
    """The piece's ``mode`` input, defaulted to ``clean``."""
    return str(params.get("mode") or "clean")


def _model(req: Request, model_id: str, language: str) -> Any:
    """The Nano recognizer on CPU, built from the pulled snapshot's files."""
    module = importlib.import_module("sherpa_onnx")
    root = req.model_path(model_id)
    return module.OfflineRecognizer.from_whisper(
        encoder=str(root / "encoder.onnx"),
        decoder=str(root / "decoder.onnx"),
        tokens=str(root / "tokens.txt"),
        language="" if language in AUTO_LANGUAGES else language,
        task="transcribe",
        provider="cpu",
    )


def _transcribe(recognizer: Any, path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The audio's segments and info: one stream, whole clip, timed words."""
    samples = _read_audio(path)
    stream = recognizer.create_stream()
    stream.accept_waveform(DOCTOR_RATE_HZ, samples)
    recognizer.decode_stream(stream)
    result = recognizer.get_result(stream)
    duration = len(samples) / DOCTOR_RATE_HZ if samples else 0.0
    words = _words(result, duration)
    info = {
        "language": str(getattr(result, "language", "") or ""),
        "duration_s": duration,
    }
    return _to_segments(words), info


def _read_audio(path: Path) -> list[float]:
    """The clip resampled to 16 kHz mono floats through the bundled FFmpeg."""
    av = importlib.import_module("av")
    samples: list[float] = []
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=DOCTOR_RATE_HZ)
        for frame in container.decode(stream):
            for part in resampler.resample(frame):
                data = part.to_ndarray()
                rows = data.tolist() if hasattr(data, "tolist") else [list(row) for row in data]
                samples.extend(float(value) for value in rows[0])
    return samples


def _words(result: Any, duration: float) -> list[dict[str, Any]]:
    """Timed words from the backend's tokens, or evenly divided as fallback."""
    text = str(getattr(result, "text", "") or "")
    tokens = list(getattr(result, "tokens", None) or [])
    stamps = list(getattr(result, "timestamps", None) or [])
    if tokens and len(tokens) == len(stamps):
        return _grouped(tokens, stamps, duration)
    return _even_words(text.split(), duration)


def _grouped(tokens: Sequence[Any], stamps: Sequence[Any], duration: float) -> list[dict[str, Any]]:
    """BPE pieces (``▁`` starts a word) grouped into words with timestamps."""
    pending: dict[str, Any] | None = None
    words: list[dict[str, Any]] = []
    for token, stamp in zip(tokens, stamps, strict=True):
        piece = str(token)
        starts = piece.startswith("▁")
        piece = piece[1:] if starts else piece
        if starts or pending is None:
            if pending is not None:
                pending["end_s"] = float(stamp)
                words.append(pending)
            pending = {"start_s": float(stamp), "text": piece}
        else:
            pending["text"] += piece
    if pending is not None:
        pending["end_s"] = float(duration)
        words.append(pending)
    return [
        {"start_s": word["start_s"], "end_s": word["end_s"], "word": word["text"].strip()}
        for word in words
        if str(word["text"]).strip()
    ]


def _even_words(tokens: Sequence[str], duration: float) -> list[dict[str, Any]]:
    """Fallback alignment: the text's words spread evenly over the duration."""
    clean = [str(token).strip() for token in tokens]
    clean = [token for token in clean if token]
    if not clean:
        return []
    span = duration / len(clean)
    return [
        {"start_s": round(index * span, 3), "end_s": round((index + 1) * span, 3), "word": token}
        for index, token in enumerate(clean)
    ]


def _to_segments(words: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Words split into segments on long pauses, cut when a cue grows long."""
    segments: list[dict[str, Any]] = []
    current: list[Mapping[str, Any]] = []
    for word in words:
        if current and (
            float(word["start_s"]) - float(current[-1]["end_s"]) > SEGMENT_GAP_S
            or len(current) >= SEGMENT_MAX_WORDS
        ):
            segments.append(_join(current))
            current = []
        current.append(word)
    if current:
        segments.append(_join(current))
    return segments


def _join(words: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One segment spanning its words, texted by them."""
    return {
        "start_s": float(words[0]["start_s"]),
        "end_s": float(words[-1]["end_s"]),
        "text": " ".join(str(word["word"]) for word in words),
        "words": list(words),
    }


def _clean(text: str, mode: str) -> str:
    """The segment text under the piece's mode: markers dropped when clean."""
    if mode == "verbatim":
        return text
    return " ".join(MARKER_RE.sub("", text).split())


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    audio = Path(str(params["audio"]))
    name = str(params["name"])
    language = _language(params)
    mode = _mode(params)
    model = _model_name(params)
    model_id = _model_id(params)
    segments, info = _transcribe(_model(req, model_id, language), audio)
    for segment in segments:
        segment["text"] = _clean(str(segment["text"]), mode)
    transcript = "\n".join(str(segment["text"]).strip() for segment in segments).strip()
    detected = str(info.get("language") or "")
    sidecar = formats.to_json(
        _sidecar_language(detected, language),
        float(info.get("duration_s") or 0.0),
        segments,
        model,
    )
    _write(req.out_dir, name, transcript, formats.to_srt(segments), sidecar)
    return {"tool": dict(TOOL), "assets": _assets(params, segments, sidecar, audio, model)}


def _sidecar_language(detected: str, requested: str) -> str:
    """The language the sidecar records: the backend's, else the piece's."""
    if detected:
        return detected
    if requested in AUTO_LANGUAGES:
        return "auto"
    return requested


def _write(out_dir: Path, name: str, transcript: str, srt: str, sidecar: dict[str, Any]) -> None:
    """The three assets: one segment per line, the cues, and the timed sidecar."""
    text = f"{transcript}\n" if transcript else ""
    (out_dir / f"{name}.txt").write_text(text, encoding="utf-8")
    (out_dir / f"{name}.srt").write_text(srt, encoding="utf-8")
    body = json.dumps(sidecar, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (out_dir / f"{name}.json").write_text(body, encoding="utf-8")


def _assets(
    params: Mapping[str, Any],
    segments: Sequence[Mapping[str, Any]],
    sidecar: Mapping[str, Any],
    audio: Path,
    model: str,
) -> list[dict[str, Any]]:
    """The transcript, the subtitles and the sidecar, each with its record data."""
    name = str(params["name"])
    properties = {
        "language": sidecar["language"],
        "duration_s": sidecar["duration_s"],
        "segments": len(segments),
        "words": _word_count(segments),
        "model": model,
    }
    shared = {
        "name": name,
        "properties": properties,
        "params": _params(params, model),
        "seed": None,
        "inputs": [str(audio)],
    }
    return [
        {**shared, "file": f"{name}.txt", "kind": "text", "mime": "text/plain"},
        {**shared, "file": f"{name}.srt", "kind": "text", "mime": "application/x-subrip"},
        {**shared, "file": f"{name}.json", "kind": "text", "mime": "application/json"},
    ]


def _params(params: Mapping[str, Any], model: str) -> dict[str, Any]:
    """The piece's fields under their manifest names, reference text included."""
    resolved = {
        "audio": str(params["audio"]),
        "language": str(params.get("language", "auto")),
        "model": model,
        "name": str(params["name"]),
        "mode": _mode(params),
    }
    expect = _expect_text(params)
    if expect is not None:
        resolved["expect-text"] = expect
    return resolved


def _expect_text(params: Mapping[str, Any]) -> str | None:
    """What was said, when the piece knows it; ``None`` when it does not."""
    value = params.get("expect-text")
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _language(params: Mapping[str, Any]) -> str:
    """The piece's language, defaulted the way the manifest does."""
    return str(params.get("language") or "auto")


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    expect = _expect_text(params)
    requested = _language(params)
    return {"assets": [_verify_asset(path, expect, requested) for path in req.assets]}


def _verify_asset(path: Path, expect: str | None, requested: str) -> dict[str, Any]:
    """The transcript carries the verification; the derived files must parse."""
    if path.suffix.lower() == ".txt":
        return _verify_transcript(path, expect, requested)
    return _verify_derived(path)


def _verify_transcript(path: Path, expect: str | None, requested: str) -> dict[str, Any]:
    """Judge the transcript: not empty, timed words present, WER under max."""
    try:
        transcript = path.read_text(encoding="utf-8").strip()
        sidecar = _sidecar(path)
    except (OSError, ValueError) as exc:
        return _verdict(path.name, False, {"error": str(exc)})
    segments = _segments(sidecar)
    metrics = _metrics(transcript, sidecar, expect, requested, segments)
    return {
        "file": path.name,
        "passed": _passed(transcript, segments, metrics),
        "metrics": metrics,
        "thresholds": dict(THRESHOLDS),
        "verifier": VERIFIER,
    }


def _verdict(file: str, passed: bool, metrics: dict[str, Any]) -> dict[str, Any]:
    """One verdict, for a transcript whose sidecar could not be read."""
    return {
        "file": file,
        "passed": passed,
        "metrics": metrics,
        "thresholds": dict(THRESHOLDS),
        "verifier": VERIFIER,
    }


def _verify_derived(path: Path) -> dict[str, Any]:
    """The subtitles and the sidecar pass when they parse to at least one unit."""
    try:
        units = _units(path)
    except (OSError, ValueError) as exc:
        metrics: dict[str, Any] = {"error": str(exc)}
        return _derived_verdict(path.name, False, metrics)
    return _derived_verdict(path.name, bool(units), {"units": len(units)})


def _derived_verdict(file: str, passed: bool, metrics: dict[str, Any]) -> dict[str, Any]:
    """One verdict for a derived asset: nothing to measure beyond its shape."""
    return {
        "file": file,
        "passed": passed,
        "metrics": metrics,
        "thresholds": {},
        "verifier": VERIFIER,
    }


def _units(path: Path) -> list[Any]:
    """The cues of an SRT file, or the segments of the JSON sidecar."""
    if path.suffix.lower() == ".json":
        segments = _sidecar_data(path).get("segments")
        return segments if isinstance(segments, list) else []
    blocks = path.read_text(encoding="utf-8").split("\n\n")
    return [block for block in blocks if "-->" in block]


def _sidecar(path: Path) -> dict[str, Any]:
    """The sidecar beside a transcript: ``<name>.json`` next to ``<name>.txt``."""
    return _sidecar_data(path.with_name(f"{path.stem}.json"))


def _sidecar_data(path: Path) -> dict[str, Any]:
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path.name}: the sidecar is not a JSON object")
    return loaded


def _segments(sidecar: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The sidecar's segments, ignoring anything that is not a JSON object."""
    raw = sidecar.get("segments")
    if not isinstance(raw, list):
        return []
    return [segment for segment in raw if isinstance(segment, dict)]


def _words_timed(segments: Sequence[Mapping[str, Any]]) -> bool:
    """Every segment carries at least one word with its timestamps."""
    if not segments:
        return False
    for segment in segments:
        words = segment.get("words") or []
        if not words:
            return False
        for word in words:
            if not isinstance(word, dict) or "start_s" not in word or "end_s" not in word:
                return False
    return True


def _metrics(
    transcript: str,
    sidecar: Mapping[str, Any],
    expect: str | None,
    requested: str,
    segments: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """What verify reports: the words, their pace, and the WER when known."""
    language = str(sidecar.get("language") or "")
    duration = float(sidecar.get("duration_s") or 0.0)
    words = _word_count(segments)
    minutes = duration / 60.0 if duration else 0.0
    wer = None
    if expect is not None:
        normalise = _normalisation_language(requested, language)
        wer = _wer(transcript, expect, normalise)
    return {
        "language": language,
        "words": words,
        "words_per_minute": round(words / minutes) if minutes else 0,
        "wer": wer,
        "model": str(sidecar.get("model") or "nano"),
    }


def _normalisation_language(requested: str, detected: str) -> str:
    """The language whose rules normalise the reference: the piece's when named.

    ``auto`` means the piece names none, so the detected one is the only
    evidence. A named language wins even when the model heard another: the
    reference text is known to be in the caller's language.
    """
    return detected if requested in AUTO_LANGUAGES else requested


def _word_count(segments: Sequence[Mapping[str, Any]]) -> int:
    """Timed words across every segment."""
    return sum(len(segment.get("words") or []) for segment in segments)


def _wer(transcript: str, expect: str, language: str) -> float:
    """Word error rate against the reference, normalised as kokoro does."""
    reference = textnorm.words(expect, language)
    heard = textnorm.words(transcript, language)
    return round(textnorm.wer(reference, heard), 4)


def _passed(
    transcript: str, segments: Sequence[Mapping[str, Any]], metrics: Mapping[str, Any]
) -> bool:
    """The manifest's three conditions, in order; the first failure decides."""
    if not transcript:
        return False
    if not _words_timed(segments):
        return False
    wer = metrics["wer"]
    return wer is None or float(wer) <= WER_MAX


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    expect = _expect_text(params)
    requested = _language(params)
    entries = []
    for path in req.assets:
        if path.suffix.lower() != ".txt":
            raise ValueError(f"{path.name}: preview the transcript (.txt), not this file")
        preview_name = f"{path.name}.preview.json"
        data = _preview_data(path, expect, requested)
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _preview_data(path: Path, expect: str | None, requested: str) -> dict[str, Any]:
    """The generic preview: the properties and metrics, never the timed segments."""
    transcript = path.read_text(encoding="utf-8").strip()
    sidecar = _sidecar(path)
    segments = _segments(sidecar)
    metrics = _metrics(transcript, sidecar, expect, requested, segments)
    fields = {
        "language": metrics["language"],
        "duration_s": round(float(sidecar.get("duration_s") or 0.0), 3),
        "segments": len(segments),
        "words": metrics["words"],
        "words_per_minute": metrics["words_per_minute"],
        "wer": metrics["wer"],
        "model": metrics["model"],
    }
    return {"preview": 1, "kind": "text", "summary": _summary(fields), "fields": fields}


def _summary(fields: Mapping[str, Any]) -> str:
    """One line for an agent: duration, language and words, WER when measured."""
    parts = [
        f"{float(fields['duration_s']):.1f} s",
        str(fields["language"]),
        f"{fields['words']} words",
    ]
    if fields["wer"] is not None:
        parts.append(f"WER {float(fields['wer']) * 100:.0f} %")
    return " · ".join(parts)


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_imports(), _doctor_models(req)]
    if req.depth == "full":
        checks.append(_doctor_transcribe(req))
    return {"checks": checks}


def _doctor_verdict(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """One doctor check; every failure names the pull that fixes the env."""
    return {
        "name": name,
        "ok": ok,
        "detail": detail,
        "fix": "" if ok else "facet pull cohere-transcribe",
    }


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
    if broken:
        return _doctor_verdict("imports", False, "; ".join(broken))
    return _doctor_verdict("imports", True, ", ".join(found))


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_models(req: Request) -> dict[str, Any]:
    """The model directory exists with the byte size the manifest claims."""
    expected = {str(model["id"]): int(model["bytes"]) for model in _manifest().get("models", [])}
    problems: list[str] = []
    found: list[str] = []
    for model_id, want in sorted(expected.items()):
        try:
            path = req.model_path(model_id)
        except KeyError:
            problems.append(f"{model_id}: not in this request")
            continue
        actual = _tree_bytes(path)
        if actual is None:
            problems.append(f"{model_id}: missing at {path}")
        elif actual != want:
            problems.append(f"{model_id}: {actual} bytes, manifest says {want}")
        else:
            found.append(f"{model_id} {actual} B")
    if problems:
        return _doctor_verdict("models", False, "; ".join(problems))
    return _doctor_verdict("models", True, ", ".join(found))


def _tree_bytes(path: Path) -> int | None:
    """A file's size, a directory's summed sizes, or ``None`` when absent."""
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(child.stat().st_size for child in path.rglob("*") if child.is_file())
    return None


def _doctor_transcribe(req: Request) -> dict[str, Any]:
    """Full depth: the model loads on CPU and hears a second of silence."""
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "doctor.wav"
            _write_silence(path)
            segments, _info = _transcribe(_model(req, _model_id(req.inputs), "auto"), path)
    except Exception as exc:  # catch-all: the check reports, the verb survives
        elapsed = time.monotonic() - started
        return _doctor_verdict(
            "transcribe", False, f"transcription failed after {elapsed:.1f} s: {exc}"
        )
    elapsed = time.monotonic() - started
    detail = (
        f"{DOCTOR_SECONDS_S:.0f} s of silence at {DOCTOR_RATE_HZ} Hz: "
        f"{len(segments)} segment(s) in {elapsed:.1f} s"
    )
    return _doctor_verdict("transcribe", True, detail)


def _write_silence(path: Path) -> None:
    """A one-second 16 kHz mono WAV of digital silence, stdlib only."""
    count = int(DOCTOR_SECONDS_S * DOCTOR_RATE_HZ)
    frames = struct.pack(f"<{count}h", *([0] * count))
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(DOCTOR_RATE_HZ)
        stream.writeframes(frames)


runner.main()
