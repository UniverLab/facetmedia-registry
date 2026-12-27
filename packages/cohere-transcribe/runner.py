"""The cohere-transcribe package runner: Cohere Transcribe 2 on CPU through transformers.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull). ``run`` serves two capabilities: ``transcribe`` writes
the transcript, the subtitles and the timed JSON sidecar from the clip, and
``align`` times a known text (the script the caller already has) against the
clip. ``verify`` judges the files: transcripts by their timed words and, when
the piece carries reference text, by the word error rate; aligned scripts by
their unaligned words and their order. ``preview`` writes the generic preview
file; ``doctor`` checks the tool at ``quick`` and ``full`` depth.

The model runs in float32 on the CPU only. The heavy work lives in
``engine``; this module holds the verbs, the segment and file writers and the
checks, and imports only the pure side (``formats``, ``textnorm``) at the top.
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

import engine
import formats
from facet_lib import textnorm
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The manifest's model ids, one per ``model`` input value.
MODEL_IDS = {
    "nano": "cohere-transcribe-2-nano",
    "large": "cohere-transcribe-2",
}
VERIFIER = "cohere-transcribe-2-nano@d99838e"
#: The tool is pinned by the manifest and the lock.
TOOL = {"name": "transformers", "version": "5.27.1"}
#: The device every run is on; the package never leaves the CPU.
DEVICE = "cpu"
#: The manifest's only transcribe verify threshold, repeated so a run never drifts.
WER_MAX = 0.10
THRESHOLDS = {
    "wer_max": WER_MAX,
}
#: ``language`` values that let the model detect the language itself.
AUTO_LANGUAGES = frozenset({"", "auto"})
#: The languages the model takes, as the manifest's enums list them.
LANGUAGES = frozenset(
    {"ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"}
)
#: Languages written without spaces between words: their words join with nothing.
NO_SPACE_LANGUAGES = frozenset({"ja", "zh"})
#: Han ideographs and kana: the code-point ranges Chinese and Japanese are written in.
CJK_RANGES = (
    (0x3040, 0x30FF),
    (0x31F0, 0x31FF),
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0xFF66, 0xFF9F),
    (0x20000, 0x2A6DF),
)
#: Imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("transformers", "transformers"),
    ("torch", "torch"),
    ("av", "av"),
)
#: The sample rate the doctor's clip is written at, and its length.
DOCTOR_RATE_HZ = engine.RATE_HZ
DOCTOR_SECONDS_S = 1.0
#: A pause longer than this between two words starts a new segment.
SEGMENT_GAP_S = 0.6
#: A cue longer than this many words is cut: subtitles stay readable.
SEGMENT_MAX_WORDS = 30
#: Markdown marks the align ``clean`` mode drops, with the link target in parentheses.
LINK_RE = re.compile(r"\[([^\[\]]*)\]\([^()]*\)")
MARK_RE = re.compile(r"[#*_`\[\]]")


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
    """The piece's ``mode`` input for transcribe, defaulted to ``clean``."""
    return str(params.get("mode") or "clean")


def _language(params: Mapping[str, Any]) -> str:
    """The piece's language, defaulted the way the manifest does."""
    return str(params.get("language") or "auto")


def _engine_language(language: str) -> str | None:
    """The language the model takes: ``None`` lets it detect the language itself."""
    return None if language in AUTO_LANGUAGES else language


def _joiner(language: str, text: str) -> str:
    """What words join with: nothing for Chinese and Japanese, a space otherwise.

    With ``auto`` the language is unknown, so the decoded text decides: most of
    its letters being Chinese characters or kana means nothing between words.
    """
    if language in NO_SPACE_LANGUAGES or (language in AUTO_LANGUAGES and _unspaced(text)):
        return ""
    return " "


def _unspaced(text: str) -> bool:
    """Whether most letters of ``text`` are Chinese characters or kana (written without spaces)."""
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and 2 * sum(_is_cjk(char) for char in letters) > len(letters)


def _is_cjk(char: str) -> bool:
    """A Han ideograph or a kana, the scripts Chinese and Japanese are written in."""
    return any(low <= ord(char) <= high for low, high in CJK_RANGES)


def _to_segments(words: Sequence[Mapping[str, Any]], joiner: str = " ") -> list[dict[str, Any]]:
    """Words split into segments on long pauses, cut when a cue grows long."""
    segments: list[dict[str, Any]] = []
    current: list[Mapping[str, Any]] = []
    for word in words:
        if current and (
            float(word["start_s"]) - float(current[-1]["end_s"]) > SEGMENT_GAP_S
            or len(current) >= SEGMENT_MAX_WORDS
        ):
            segments.append(_join(current, joiner))
            current = []
        current.append(word)
    if current:
        segments.append(_join(current, joiner))
    return segments


def _join(words: Sequence[Mapping[str, Any]], joiner: str) -> dict[str, Any]:
    """One segment spanning its words, texted by them."""
    return {
        "start_s": float(words[0]["start_s"]),
        "end_s": float(words[-1]["end_s"]),
        "text": joiner.join(str(word["word"]) for word in words),
        "words": list(words),
    }


def _script(text: str, mode: str) -> str:
    """The known text as the aligner reads it: ``literal`` keeps it, ``clean`` drops markdown."""
    if mode == "clean":
        text = LINK_RE.sub(r"\1", text)
        text = MARK_RE.sub("", text)
        text = " ".join(line for line in text.splitlines() if line.strip())
    return " ".join(text.split())


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    if "text" in params:
        return _run_align(req, params)
    return _run_transcribe(req, params)


def _run_transcribe(req: Request, params: dict[str, Any]) -> dict[str, Any]:
    """The clip transcribed with its prompt: the transcript, subtitles and timed sidecar."""
    audio = Path(str(params["audio"]))
    language = _language(params)
    loaded = engine.load(req.model_path(_model_id(params)))
    samples = engine.read_audio(audio)
    timed = engine.transcribe(loaded, samples, _engine_language(language), _mode(params))
    return _emit(req, params, timed, samples, {})


def _run_align(req: Request, params: dict[str, Any]) -> dict[str, Any]:
    """The known text timed against the clip, with the words the aligner could not time."""
    language = str(params["language"])
    if language not in LANGUAGES:
        raise ValueError(f"align needs one of the {len(LANGUAGES)} languages, not {language!r}")
    text = _script(str(params["text"]), str(params.get("mode") or "literal"))
    if not text:
        raise ValueError("align needs a text with at least one word")
    audio = Path(str(params["audio"]))
    loaded = engine.load(req.model_path(_model_id(params)))
    samples = engine.read_audio(audio)
    timed = engine.align(loaded, samples, text, language)
    return _emit(req, params, timed, samples, {"unaligned_words": timed.unaligned_words})


def _emit(
    req: Request,
    params: Mapping[str, Any],
    timed: engine.Timed,
    samples: Any,
    extra: Mapping[str, Any],
) -> dict[str, Any]:
    """Write the three assets from the timed words and return their records."""
    name = str(params["name"])
    language = _language(params)
    model = _model_id(params)
    segments = _to_segments(timed.words, _joiner(language, timed.text))
    reported = None if language in AUTO_LANGUAGES else language
    transcript = "\n".join(str(segment["text"]).strip() for segment in segments).strip()
    sidecar = formats.to_json(
        reported,
        engine.duration_s(samples),
        segments,
        model,
        device=DEVICE,
        language_probability=None,
        **extra,
    )
    _write(req.out_dir, name, transcript, formats.to_srt(segments), sidecar)
    audio = Path(str(params["audio"]))
    return {"tool": dict(TOOL), "assets": _assets(params, segments, sidecar, audio, model)}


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
        "params": _params(params),
        "seed": None,
        "inputs": [str(audio)],
    }
    return [
        {**shared, "file": f"{name}.txt", "kind": "text", "mime": "text/plain"},
        {**shared, "file": f"{name}.srt", "kind": "text", "mime": "application/x-subrip"},
        {**shared, "file": f"{name}.json", "kind": "text", "mime": "application/json"},
    ]


def _params(params: Mapping[str, Any]) -> dict[str, Any]:
    """The piece's fields under their manifest names, reference text included."""
    resolved = {
        "audio": str(params["audio"]),
        "language": str(params.get("language", "auto")),
        "model": _model_name(params),
        "name": str(params["name"]),
    }
    if "text" in params:
        resolved["text"] = str(params["text"])
        resolved["mode"] = str(params.get("mode") or "literal")
        return resolved
    resolved["mode"] = _mode(params)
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
    """Judge the transcript (or the aligned script) by its sidecar."""
    try:
        transcript = path.read_text(encoding="utf-8").strip()
        sidecar = _sidecar(path)
    except (OSError, ValueError) as exc:
        return _verdict(path.name, False, {"error": str(exc)})
    segments = _segments(sidecar)
    if "unaligned_words" in sidecar:
        return _verify_align(path.name, transcript, sidecar, segments)
    metrics = _metrics(transcript, sidecar, expect, requested, segments)
    return {
        "file": path.name,
        "passed": _passed(transcript, segments, metrics),
        "metrics": metrics,
        "thresholds": dict(THRESHOLDS),
        "verifier": VERIFIER,
    }


def _verify_align(
    file: str, transcript: str, sidecar: Mapping[str, Any], segments: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """An aligned script passes when every word is timed, in order, and none is missing."""
    unaligned = sidecar.get("unaligned_words")
    missing = unaligned if isinstance(unaligned, list) else []
    aligned = _word_count(segments)
    total = aligned + len(missing)
    share = round(aligned / total, 4) if total else 0.0
    metrics = {
        "words": aligned,
        "unaligned": len(missing),
        "aligned_share": share,
        "language": str(sidecar.get("language") or ""),
        "model": str(sidecar.get("model") or ""),
    }
    passed = bool(transcript) and aligned > 0 and not missing and _times_ordered(segments)
    return _verdict(file, passed, metrics, thresholds={})


def _verdict(
    file: str, passed: bool, metrics: dict[str, Any], thresholds: dict[str, Any] | None = None
) -> dict[str, Any]:
    """One verdict for a transcript or an aligned script."""
    return {
        "file": file,
        "passed": passed,
        "metrics": metrics,
        "thresholds": dict(THRESHOLDS) if thresholds is None else thresholds,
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


def _times_ordered(segments: Sequence[Mapping[str, Any]]) -> bool:
    """Every word ends no earlier than it starts, and starts no earlier than the one before."""
    previous = float("-inf")
    for segment in segments:
        for word in segment.get("words") or []:
            start, end = float(word["start_s"]), float(word["end_s"])
            if start > end or start < previous:
                return False
            previous = start
    return True


def _metrics(
    transcript: str,
    sidecar: Mapping[str, Any],
    expect: str | None,
    requested: str,
    segments: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """What verify reports: the words, their pace, and the WER when known."""
    duration = float(sidecar.get("duration_s") or 0.0)
    words = _word_count(segments)
    minutes = duration / 60.0 if duration else 0.0
    wer = None
    if expect is not None:
        wer = _wer(transcript, expect, requested)
    return {
        "language": sidecar.get("language"),
        "words": words,
        "words_per_minute": round(words / minutes) if minutes else 0,
        "wer": wer,
        "model": str(sidecar.get("model") or "nano"),
    }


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
    """The manifest's conditions, in order; the first failure decides."""
    if not transcript:
        return False
    if not _words_timed(segments) or not _times_ordered(segments):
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
    """Full depth: the model loads on CPU and transcribes a second of silence."""
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "doctor.wav"
            _write_silence(path)
            loaded = engine.load(req.model_path(_model_id(req.inputs)))
            timed = engine.transcribe(loaded, engine.read_audio(path), None, "clean")
    except Exception as exc:  # catch-all: the check reports, the verb survives
        elapsed = time.monotonic() - started
        return _doctor_verdict(
            "transcribe", False, f"transcription failed after {elapsed:.1f} s: {exc}"
        )
    elapsed = time.monotonic() - started
    detail = (
        f"{DOCTOR_SECONDS_S:.0f} s of silence at {DOCTOR_RATE_HZ} Hz: "
        f"{len(timed.words)} word(s) in {elapsed:.1f} s"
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


if __name__ == "__main__":
    runner.main()
