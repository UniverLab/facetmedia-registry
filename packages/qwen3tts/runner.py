"""The qwen3tts package runner: Spanish-first narration checked by transcription.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` synthesises the clips with Qwen3-TTS
(CustomVoice for stock speakers, Base for zero-shot cloning) and
normalises their loudness, ``verify`` transcribes each clip with
faster-whisper ``small`` on CPU and measures the word error rate,
``preview`` writes the audio preview file, ``doctor`` checks the tool at
``quick`` and ``full`` depth.

Heavy imports go through ``importlib`` inside the functions: the pure-text
side (``textnorm``) is stdlib-only, so a broken environment still lets the
doctor report *which* import fails instead of dying on a top-level import.

Cloning needs a consent trail: a clip that names ``ref-audio`` is refused
unless ``consent`` is true and ``ref-text`` carries the sample's transcript.
Every cloned clip writes ``<name>.receipt.json`` naming the source sample.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import clipcache
from facet_lib import textnorm
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The word error rate a clip must stay at or under (manifest threshold).
WER_MAX = 0.05
#: A clip whose peak sits at or below this is silence, not narration.
SILENT_PEAK_DBFS = -40.0
#: A dropout longer than this, inside speech, fails verification.
DROPOUT_MAX_MS = 200.0
#: What verify measured with, named for the record.
VERIFIER = "faster-whisper-small@536b0662"
#: The engine SDK and its pinned version, for the run record.
TOOL = {"name": "qwen-tts", "version": "0.1.1"}
#: Qwen3-TTS renders at this rate; the runner writes what the engine returns.
SAMPLE_RATE_HZ = 24000
#: What the engine calls each narration language.
ENGINE_LANGUAGE = {"es": "Spanish", "en": "English"}
#: What faster-whisper understands for each narration language.
WHISPER_LANGUAGE = {"es": "es", "en": "en"}
#: The checkpoint ids the request carries, per model size and use.
SIZE_MODELS = {
    "0.6B": ("qwen3tts-0.6b-customvoice", "qwen3tts-0.6b-base"),
    "1.7B": ("qwen3tts-1.7b-customvoice", "qwen3tts-1.7b-base"),
}
WHISPER_MODEL = "faster-whisper-small-qwen3tts"
#: Imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("qwen_tts", "qwen-tts"),
    ("faster_whisper", "faster-whisper"),
    ("pyloudnorm", "pyloudnorm"),
    ("soundfile", "soundfile"),
)


def _audio() -> Any:
    """The package's audio helpers, imported only when a verb needs them."""
    return importlib.import_module("facet_lib.audiopreview")


def _tool() -> dict[str, str]:
    return dict(TOOL)


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the doctor's model byte sizes."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _clips(params: dict[str, Any]) -> list[dict[str, Any]]:
    """Every clip with the piece defaults resolved into its own fields."""
    language = str(params.get("language", "es"))
    voice = str(params.get("voice", "Serena"))
    size = str(params.get("model-size", "0.6B"))
    speed = float(params.get("speed", 1.0))
    target_lufs = float(params.get("target-lufs", -16.0))
    cache = bool(params.get("cache", True))
    ref_audio = params.get("ref-audio")
    clips: list[dict[str, Any]] = []
    for raw in params.get("clip", []):
        clip = {
            "name": str(raw["name"]),
            "text": str(raw["text"]),
            "voice": str(raw.get("voice") or voice),
            "speed": float(raw.get("speed") or speed),
            "language": language,
            "model-size": size,
            "target_lufs": target_lufs,
            "cache": cache,
            "ref_audio": None if ref_audio is None else str(ref_audio),
            "ref_text": str(params.get("ref-text", "")),
            "consent": bool(params.get("consent", False)),
            "instruct": str(params.get("instruct", "")),
            "emotion": str(params.get("emotion", "neutral")),
        }
        clips.append(clip)
    return clips


def _clip_params(params: dict[str, Any]) -> dict[str, Any]:
    """The params the clips come from: a piece's clip array, or the run record's
    flat single clip.
    """
    if params.get("clip") or "name" not in params or "text" not in params:
        return params
    return {**params, "clip": [{"name": params["name"], "text": params["text"]}]}


def _params(clip: dict[str, Any]) -> dict[str, Any]:
    """The clip's effective piece fields, under their manifest names.

    ``target-lufs`` is hyphenated in the manifest: the core's field names
    never carry an underscore (``manifest._NAME_RE``), so the piece field
    cannot be spelled ``target_lufs``.
    """
    return {
        "name": clip["name"],
        "text": clip["text"],
        "voice": clip["voice"],
        "speed": clip["speed"],
        "language": clip["language"],
        "model-size": clip["model-size"],
        "target-lufs": clip["target_lufs"],
        "cache": bool(clip.get("cache", True)),
    }


def _cache_key(clip: dict[str, Any]) -> str:
    payload = {
        "tool": "qwen-tts",
        "tool_version": TOOL["version"],
        "models": list(SIZE_MODELS[clip["model-size"]]),
        "voice": clip["voice"],
        "language": clip["language"],
        "text": clip["text"],
        "speed": float(clip["speed"]),
        "target_lufs": float(clip["target_lufs"]),
        "ref_audio": clip["ref_audio"],
        "ref_text": clip["ref_text"],
        "instruct": clip["instruct"],
        "emotion": clip["emotion"],
    }
    return clipcache.key(payload)


def _require_clone_consent(clip: dict[str, Any]) -> None:
    """Refuse a cloning clip without explicit consent and a transcript."""
    if not clip["ref_audio"]:
        return
    if not clip["consent"]:
        raise ValueError(
            f"clip {clip['name']!r} names ref-audio but consent is not true: "
            "cloning needs the voice owner's explicit consent"
        )
    if not clip["ref_text"]:
        raise ValueError(
            f"clip {clip['name']!r} names ref-audio but carries no ref-text: "
            "cloning needs the sample's transcript"
        )


def _engine_language(language: str) -> str:
    try:
        return ENGINE_LANGUAGE[language]
    except KeyError:
        known = ", ".join(sorted(ENGINE_LANGUAGE))
        raise ValueError(f"unknown language {language!r} (known: {known})") from None


def _whisper_language(language: str) -> str:
    return WHISPER_LANGUAGE.get(language, "en")


def _instruct(clip: dict[str, Any]) -> str:
    """The delivery direction: explicit instruct wins over emotion and pace."""
    if clip["instruct"]:
        return clip["instruct"]
    parts = []
    if clip["emotion"] != "neutral":
        parts.append(f"Speak in a {clip['emotion']} tone.")
    speed = float(clip["speed"])
    if speed != 1.0:
        percent = round(abs(speed - 1.0) * 100)
        direction = "faster" if speed > 1.0 else "slower"
        parts.append(f"Speak {percent}% {direction}.")
    return " ".join(parts)


def _qwen(req: Request, model_id: str) -> Any:
    """Qwen3TTSModel loaded once per run; the path is the manifest model."""
    qwen_tts = importlib.import_module("qwen_tts")
    return qwen_tts.Qwen3TTSModel.from_pretrained(str(req.model_path(model_id)))


def _whisper(req: Request) -> Any:
    """faster-whisper small on CPU int8, loaded once per verify/preview."""
    faster_whisper = importlib.import_module("faster_whisper")
    return faster_whisper.WhisperModel(
        str(req.model_path(WHISPER_MODEL)), device="cpu", compute_type="int8"
    )


def _transcribe(model: Any, path: Path, language: str) -> str:
    """The clip's transcript: beam 5 with VAD, one space-joined string."""
    segments, _info = model.transcribe(
        str(path),
        language=_whisper_language(language),
        beam_size=5,
        vad_filter=True,
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    clips = _clips(dict(req.inputs))
    for clip in clips:
        _engine_language(clip["language"])
        _require_clone_consent(clip)
    engines: dict[str, Any] = {}
    assets = []
    for clip in clips:
        asset, engines = _speak(req, engines, clip, req.out_dir)
        assets.append(asset)
    return {"tool": _tool(), "assets": assets}


def _asset_from_wav(path: Path, clip: dict[str, Any], cached: bool) -> dict[str, Any]:
    audio = _audio()
    samples, rate = audio.read_wav(path)
    return {
        "file": path.name,
        "name": clip["name"],
        "kind": "audio",
        "mime": "audio/wav",
        "properties": {
            "duration_s": round(audio.duration_s(samples, int(rate)), 3),
            "sample_rate_hz": int(rate),
            "lufs": round(audio.integrated_lufs(samples, int(rate)), 2),
            "peak_dbfs": round(audio.peak_dbfs(samples), 2),
            "voice": clip["voice"],
            "language": clip["language"],
            "cached": cached,
        },
        "params": _params(clip),
        "seed": None,
        "inputs": [],
    }


def _speak(
    req: Request, engines: dict[str, Any], clip: dict[str, Any], out_dir: Path
) -> tuple[dict[str, Any], dict[str, Any]]:
    """One clip: reuse a verified cached clip, or synthesise and normalise it."""
    audio = _audio()
    path = out_dir / f"{clip['name']}.wav"
    if clipcache.enabled(clip) and clipcache.lookup(_cache_key(clip), path):
        if clip["ref_audio"]:
            _write_receipt(clip, out_dir)
        return _asset_from_wav(path, clip, cached=True), engines
    engine = _engine_for(req, engines, clip)
    samples, rate = _generate(engine, clip, req.piece_dir)
    samples = audio.normalize(samples, int(rate), clip["target_lufs"])
    audio.write_wav(path, samples, int(rate))
    if clip["ref_audio"]:
        _write_receipt(clip, out_dir)
    return _asset_from_wav(path, clip, cached=False), engines


def _engine_for(req: Request, engines: dict[str, Any], clip: dict[str, Any]) -> Any:
    """The loaded checkpoint for this clip's size and use, cached per run."""
    stock_id, base_id = SIZE_MODELS[clip["model-size"]]
    model_id = base_id if clip["ref_audio"] else stock_id
    if model_id not in engines:
        engines[model_id] = _qwen(req, model_id)
    return engines[model_id]


def _generate(engine: Any, clip: dict[str, Any], piece_dir: Path) -> tuple[Any, int]:
    """Stock speaker or zero-shot clone; returns engine samples and rate."""
    numpy = importlib.import_module("numpy")
    language = _engine_language(clip["language"])
    if clip["ref_audio"]:
        ref_path = _resolve_ref(clip["ref_audio"], piece_dir)
        wavs, rate = engine.generate_voice_clone(
            text=clip["text"],
            language=language,
            ref_audio=str(ref_path),
            ref_text=clip["ref_text"],
        )
    else:
        wavs, rate = engine.generate_custom_voice(
            text=clip["text"],
            language=language,
            speaker=clip["voice"],
            instruct=_instruct(clip),
        )
    return numpy.asarray(wavs[0], dtype=numpy.float64), int(rate)


def _resolve_ref(ref_audio: str, piece_dir: Path) -> Path:
    """The cloning sample: an absolute path as is, else under the piece."""
    path = Path(ref_audio)
    return path if path.is_absolute() else piece_dir / path


def _write_receipt(clip: dict[str, Any], out_dir: Path) -> None:
    """The consent trail beside the clip: who was cloned from what source."""
    receipt = {
        "profile": clip["voice"],
        "ref_text": clip["ref_text"],
        "source": clip["ref_audio"],
        "consent": True,
    }
    (out_dir / f"{clip['name']}.receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    params = _clip_params(dict(req.inputs))
    clips = {clip["name"]: clip for clip in _clips(params)}
    model = _whisper(req)
    audio = _audio()
    entries = []
    for path in req.assets:
        clip = _clip_for(clips, path)
        entries.append(_verify_clip(model, audio, path, clip))
    return {"assets": entries}


def _clip_for(clips: dict[str, dict[str, Any]], path: Path) -> dict[str, Any]:
    """The clip that produced this asset; the stem is the clip's name."""
    clip = clips.get(path.stem)
    if clip is None:
        raise ValueError(f"{path.name}: no clip named {path.stem!r} in the piece")
    return clip


def _verify_clip(model: Any, audio: Any, path: Path, clip: dict[str, Any]) -> dict[str, Any]:
    """Transcribe one clip, score it against its text, judge it."""
    samples, rate = audio.read_wav(path)
    transcript = _transcribe(model, path, clip["language"])
    reference = textnorm.words(clip["text"], clip["language"])
    heard = textnorm.words(transcript, clip["language"])
    score = textnorm.wer(reference, heard)
    duration = audio.duration_s(samples, rate)
    peak = audio.peak_dbfs(samples)
    lufs = audio.integrated_lufs(samples, rate)
    dropout = float(audio.digital_dropout_ms(samples, rate))
    minutes = duration / 60.0 if duration else 0.0
    passed = score <= WER_MAX and peak > SILENT_PEAK_DBFS and dropout <= DROPOUT_MAX_MS
    if passed and clipcache.enabled(clip):
        clipcache.store(_cache_key(clip), path)
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {
            "wer": round(score, 4),
            "words": len(reference),
            "words_per_minute": round(len(reference) / minutes) if minutes else 0,
            "lufs": round(lufs, 2),
            "peak_dbfs": round(peak, 2),
            "digital_silence_run_ms": round(dropout, 3),
            "transcript": transcript,
        },
        "thresholds": {"wer_max": WER_MAX},
        "verifier": VERIFIER,
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    clips = {clip["name"]: clip for clip in _clips(_clip_params(params))}
    model = _whisper(req)
    entries = []
    for path in req.assets:
        clip = _clip_for(clips, path)
        preview_name = f"{path.name}.preview.json"
        data = _preview_data(model, path, clip)
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _preview_data(model: Any, path: Path, clip: dict[str, Any]) -> dict[str, Any]:
    """The audio preview file: signal, loudness, and the speech judgement."""
    audio = _audio()
    samples, rate = audio.read_wav(path)
    language = clip["language"]
    text = clip["text"]
    voice = clip["voice"]
    transcript = _transcribe(model, path, language)
    reference = textnorm.words(text, language)
    heard = textnorm.words(transcript, language)
    score = textnorm.wer(reference, heard)
    lufs = audio.integrated_lufs(samples, rate)
    duration = audio.duration_s(samples, rate)
    return {
        "preview": 1,
        "kind": "audio",
        "summary": f"{duration:.1f} s · {lufs:.1f} LUFS · WER {score * 100:.0f} % · {voice}",
        "duration_s": round(duration, 3),
        "sample_rate_hz": int(rate),
        "channels": 1 if samples.ndim == 1 else int(samples.shape[1]),
        "waveform": audio.waveform(samples),
        "loudness": {
            "integrated_lufs": round(lufs, 2),
            "peak_dbfs": round(audio.peak_dbfs(samples), 2),
            "target_lufs": float(clip["target_lufs"]),
            "momentary": {
                "step_s": 0.1,
                "window_s": 0.4,
                "lufs": audio.momentary(samples, int(rate)),
            },
        },
        "silences": audio.silences(samples, int(rate)),
        "clipped_samples": audio.clipped_samples(samples),
        "speech": {
            "text": text,
            "transcript": transcript,
            "wer": round(score, 4),
            "alignment": textnorm.align(reference, heard),
        },
    }


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_imports(), _doctor_models(req)]
    if req.depth == "full":
        checks.extend(_doctor_full(req))
    return {"checks": checks}


def _verdict(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """One doctor check; every failure names the pull that fixes the env."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else "facet pull qwen3tts"}


def _doctor_imports() -> dict[str, Any]:
    """The four imports the runner leans on, each with its version."""
    found: list[str] = []
    broken: list[str] = []
    for module_name, distribution in DOCTOR_IMPORTS:
        try:
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', _version(distribution))}")
        except Exception as exc:  # catch-all: one broken import must not hide the rest
            broken.append(f"{module_name}: {exc}")
    if broken:
        return _verdict("imports", False, "; ".join(broken))
    return _verdict("imports", True, ", ".join(found))


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_models(req: Request) -> dict[str, Any]:
    """Every model file exists with the byte size the manifest claims."""
    expected = {str(m["id"]): int(m["bytes"]) for m in _manifest().get("models", [])}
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
        return _verdict("models", False, "; ".join(problems))
    return _verdict("models", True, ", ".join(found))


def _tree_bytes(path: Path) -> int | None:
    """A file's size, a directory's summed sizes, or ``None`` when absent."""
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(child.stat().st_size for child in path.rglob("*") if child.is_file())
    return None


def _doctor_full(req: Request) -> list[dict[str, Any]]:
    """Full depth: synthesise one word, then let whisper hear it, both timed."""
    started = time.monotonic()
    try:
        engine = _qwen(req, SIZE_MODELS["0.6B"][0])
        wavs, rate = engine.generate_custom_voice(
            text="hola", language="Spanish", speaker="Serena", instruct=""
        )
        numpy = importlib.import_module("numpy")
        samples = numpy.asarray(wavs[0], dtype=numpy.float64)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "doctor.wav"
            _audio().write_wav(path, samples, int(rate))
            size = path.stat().st_size
            elapsed = time.monotonic() - started
            synth = _verdict(
                "synth", size > 0 and rate == SAMPLE_RATE_HZ, _synth_detail(size, rate, elapsed)
            )
            if not synth["ok"]:
                return [synth, _verdict("transcribe", False, "no clip from the synth check")]
            heard, heard_elapsed = _timed_transcribe(req, path)
    except Exception as exc:  # catch-all: the check reports, the verb survives
        elapsed = time.monotonic() - started
        synth = _verdict("synth", False, f"synthesis failed after {elapsed:.1f} s: {exc}")
        return [synth, _verdict("transcribe", False, "no clip from the synth check")]
    transcribe = _verdict(
        "transcribe",
        bool(heard),
        f"whisper small heard {heard!r} in {heard_elapsed:.1f} s"
        if heard
        else f"whisper small returned no text in {heard_elapsed:.1f} s",
    )
    return [synth, transcribe]


def _synth_detail(size: int, rate: int, elapsed: float) -> str:
    detail = f"'hola' → {size} B WAV at {rate} Hz in {elapsed:.1f} s"
    if size > 0 and rate == SAMPLE_RATE_HZ:
        return detail
    return f"{detail} (expected a non-empty {SAMPLE_RATE_HZ} Hz WAV)"


def _timed_transcribe(req: Request, path: Path) -> tuple[str, float]:
    """Transcribe the doctor's own clip; returns the text and the seconds."""
    started = time.monotonic()
    heard = _transcribe(_whisper(req), path, "es")
    return heard, time.monotonic() - started


runner.main()
