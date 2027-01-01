"""The voicestudio package runner: the facet voice on a VoiceStudio backend.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the environment at pull):
``run`` narrates the clips through the backend (the piece's voice and engine — ``narradora`` on
``voxcpm2``, or on ``omnivoice`` when the piece selects the approved narrator engine) and verifies
each clip by transcribing it with faster-whisper ``small`` and ``medium`` — a clip over the word
error rate, or with a word both listeners miss, is regenerated with ``seed + 1`` (at most three
tries per clip, the last attempt kept), ``verify`` transcribes existing assets, ``preview`` writes
the audio preview file, ``doctor`` checks the machine (an NVIDIA GPU, its VRAM readable, no model
but the backend's holding GPU memory) plus the package (imports, models) at ``quick`` depth, and,
at ``full`` depth, the backend status, the default profile and each sidecar engine's install state.

The runner never reimplements the licence gate: an ``omnivoice`` piece whose CC-BY-NC terms are
not recorded fails in the core with ``license_not_accepted`` (exit 4), before the runner starts.
Once ready, the run forwards that recorded acceptance to the backend's own Model Catalogue
(``preflight``, two repos for ``omnivoice``) before any narration.

This runner is a client of a facet-managed server: facet pulls VoiceStudio from its pinned
``uv.lock`` and starts it for each run, with its state under ``<FACET_HOME>/data/voicestudio/``.
The base URL is ``FACET_SERVER_URL`` (the managed server), else ``VOICESTUDIO_URL``, else
``http://127.0.0.1:3900`` — the environment that ``facet run`` sets up reaches the runner untouched.

Heavy imports go through ``importlib`` inside the functions: the verification side (``textnorm``) is
stdlib-only, so a broken environment still lets the doctor report *which* import fails instead of
dying on a top-level import.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib
import importlib.metadata
import json
import os
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import clipcache
import lexicon
import preflight
import suspect
from facet_lib import textnorm  # noqa: E402  (path insert must run first)
from facet_runner_sdk import Request, Runner  # noqa: E402

runner = Runner()

#: The word error rate a clip must stay at or under (manifest threshold).
WER_MAX = 0.05
#: Characters per second for Spanish, from the pinned backend's
#: services/speech_rate.py table (manifest thresholds mirror it).
CPS_ES = 15.5
#: A clip's duration must fall inside this multiple of its expected duration.
DUR_MIN = 0.5
DUR_MAX = 2.0
#: A dropout longer than this, inside speech, fails verification.
DROPOUT_MAX_MS = 200.0
#: What verification measures with, named for the record.
VERIFIER = "faster-whisper-small@536b0662"
#: The transcriber the package itself embeds (its manifest model id; the
#: registry pins unique ids, and kokoro already declares the bare name).
WHISPER_MODEL = "faster-whisper-small-verify"
#: The second listener, loaded once per run on the decided device.
WHISPER_MEDIUM_MODEL = "faster-whisper-medium-verify"
#: VRAM kept free above the two listeners' manifest bytes when deciding GPU vs CPU.
LISTENER_MARGIN_B = 1024 * 1024 * 1024
#: The GPU listener settings: half precision on the card, as the lab measured.
CUDA_DEVICE = "cuda"
CUDA_COMPUTE_TYPE = "float16"
#: Subpackages inside ``nvidia`` whose ``lib/*.so.*`` wheels ctranslate2 dlopens.
CUDA_LIB_SUBDIRS = ("cuda_nvrtc", "cublas", "cudnn")
#: The engine a piece gets when it names none. Any other manifest engine
#: (``omnivoice``) reaches the backend by the piece's own ``model`` value.
ENGINE = "voxcpm2"
#: The tool that produced a run: the pinned VoiceStudio clone the lab tested
#: (a git revision, recorded as the tool's version).
TOOL = {"name": "VoiceStudio", "version": "c2ef998"}
#: The base URL when neither facet nor the person named one.
DEFAULT_BASE_URL = "http://127.0.0.1:3900"
#: Endpoint paths of the VoiceStudio backend this runner talks to.
SPEAK_PATH = "/v1/audio/speech"
PROFILES_PATH = "/profiles"
#: Seconds the doctor's health peek gets and an nvidia-smi call may take.
HEALTH_TIMEOUT_S = 2.0
NVIDIA_SMI_TIMEOUT_S = 4.0
#: The lab's synthesis timeout: a fresh clip can take ~20 s, the first one
#: includes loading the engine, so the request budget stays generous.
SPEAK_TIMEOUT_S = 900.0
#: Attempts per clip: the piece's seed, then ``seed + 1`` while over the WER.
MAX_TRIES = 3
#: The default cloned voice profile (registered locally with POST /profiles).
DEFAULT_VOICE = "narradora"
#: The capability that speaks a local clone profile, and the one engine it uses.
CLONE_CAPABILITY = "voicestudio.clone"
CLONE_ENGINE = "cosyvoice"
#: The capability that turns a local reference into a clone profile.
PROFILE_CAPABILITY = "voicestudio.profile"
#: Where the missing-profile refusal sends the person: profile creation is its own verb.
CLONE_PROFILE_SPEC = "facet run voicestudio.profile <piece> with the person's own name"
#: The recreate recipe for a missing default profile, as the person runs it.
PROFILE_RECIPE = 'facet run voicestudio.profile <piece> with name = "narradora"'
#: Imports the doctor proves, with the distribution each comes from.
DOCTOR_IMPORTS = (
    ("faster_whisper", "faster-whisper"),
    ("soundfile", "soundfile"),
    ("numpy", "numpy"),
    ("pyloudnorm", "pyloudnorm"),
)


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the doctor's model byte sizes."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _base_url() -> str:
    """The backend URL: facet's server, else the person's, else the default."""
    facet_url = str(os.environ.get("FACET_SERVER_URL") or "").strip()
    voice_url = str(os.environ.get("VOICESTUDIO_URL") or "").strip()
    return facet_url or voice_url or DEFAULT_BASE_URL


def _fetch_json(base_url: str, path: str, timeout_s: float) -> Any:
    """One GET decoded as JSON; the caller decides what a failure means."""
    request = urllib.request.Request(f"{base_url}{path}", method="GET")
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        return json.loads(response.read().decode("utf-8"))


def _post_speak(base_url: str, name: str, body: dict[str, Any]) -> bytes:
    """One synthesis request; the answer bytes are a WAV clip."""
    request = urllib.request.Request(
        f"{base_url}{SPEAK_PATH}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=SPEAK_TIMEOUT_S) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"{name}: VoiceStudio answered {exc.code}: {detail}") from None
    except OSError as exc:
        raise RuntimeError(f"{name}: no VoiceStudio backend at {base_url}: {exc}") from None


def _whisper(
    req: Request, model: str = WHISPER_MODEL, device: str = "cpu", compute_type: str = "int8"
) -> Any:
    """A faster-whisper model on the decided device, loaded once per run."""
    faster_whisper = importlib.import_module("faster_whisper")
    return faster_whisper.WhisperModel(
        str(req.model_path(model)), device=device, compute_type=compute_type
    )


def _whisper_medium(req: Request) -> Any:
    """faster-whisper medium on CPU int8, loaded once per run like small."""
    return _whisper(req, WHISPER_MEDIUM_MODEL)


def _free_vram_mb() -> int | None:
    """The first GPU's free MiB, or None when nvidia-smi is missing, fails or baffles."""
    done = _nvidia_smi("--query-gpu=memory.free", "--format=csv,noheader,nounits")
    if done is None or done.returncode != 0:
        return None
    rows = [row.strip() for row in done.stdout.splitlines() if row.strip()]
    if not rows:
        return None
    try:
        return int(float(rows[0]))
    except ValueError:
        return None


def _preload_cuda_libs() -> None:
    """Load CUDA runtime wheels from site-packages globally before ctranslate2 dlopen."""
    try:
        nvidia = importlib.import_module("nvidia")
    except ImportError:
        return
    pending = [
        lib
        for base in getattr(nvidia, "__path__", ())
        for sub in CUDA_LIB_SUBDIRS
        for lib in sorted((Path(base) / sub / "lib").glob("*.so.*"))
    ]
    while pending:
        failed: list[Path] = []
        for lib in pending:
            try:
                ctypes.CDLL(str(lib), mode=ctypes.RTLD_GLOBAL)
            except OSError:
                failed.append(lib)
        if len(failed) == len(pending):
            return
        pending = failed


def _vram_shortfall_reason() -> str | None:
    """Why the listeners do not fit in free VRAM, or None when they fit."""
    manifest = {str(entry["id"]): entry for entry in _manifest().get("models", [])}
    need_b = int(manifest[WHISPER_MODEL]["bytes"]) + int(manifest[WHISPER_MEDIUM_MODEL]["bytes"])
    need_mb = (need_b + LISTENER_MARGIN_B + 1024 * 1024 - 1) // (1024 * 1024)
    free_mb = _free_vram_mb()
    if free_mb is None:
        return "the GPU memory is not readable"
    if free_mb < need_mb:
        return f"only {free_mb} MiB free, the listeners need {need_mb} MiB"
    return None


def _load_listeners(req: Request) -> tuple[Any, Any, str]:
    """Both listeners on the once-per-run device; one line when it falls back to CPU."""
    reason = _vram_shortfall_reason()
    if reason is None:
        _preload_cuda_libs()
        small: Any = None
        try:
            small = _whisper(req, WHISPER_MODEL, CUDA_DEVICE, CUDA_COMPUTE_TYPE)
            medium = _whisper(req, WHISPER_MEDIUM_MODEL, CUDA_DEVICE, CUDA_COMPUTE_TYPE)
            return small, medium, CUDA_DEVICE
        except Exception as exc:
            small = None
            reason = f"the CUDA listener failed to load ({exc})"
    print(f"VERIFY listeners on CPU: {reason}", flush=True)
    return _whisper(req), _whisper_medium(req), "cpu"


def _clip(word: dict[str, Any], piece: dict[str, Any]) -> dict[str, Any]:
    """One clip with the piece defaults resolved into its own fields.

    The piece carries exactly one piece-level ``model`` and no entry carries
    one: a mixed-engine piece is unrepresentable by construction (one .toml,
    one engine — two voices go in two files).
    """
    seed: int | None = None
    if piece["model"] == CLONE_ENGINE:
        if word.get("seed") is not None:
            raise ValueError(
                "voicestudio.clone: cosyvoice does not support seed (pinned VoiceStudio ignores "
                "seed on cosyvoice); omit seed and adjust the text or punctuation instead"
            )
    else:
        seed = int(word["seed"])
    return {"name": str(word["name"]), "text": str(word["text"]), "seed": seed, **piece}


def _clips(params: dict[str, Any]) -> list[dict[str, Any]]:
    """Every clip, with voice/model/language read once at piece level."""
    guidance = params.get("guidance-scale")
    guidance_scale = None if guidance is None else float(guidance)
    if guidance_scale is not None and guidance_scale <= 0:
        raise ValueError("guidance-scale must be above 0")
    num_step_raw = params.get("num-step")
    piece = {
        "voice": str(params.get("voice", DEFAULT_VOICE)),
        "model": str(params.get("model", ENGINE)),
        "language": str(params.get("language", "es")),
        "num_step": None if num_step_raw is None else int(num_step_raw),
        "guidance_scale": guidance_scale,
        "cache": bool(params.get("cache", True)),
        "accepted": suspect.accepted_words(params.get("accepted-words", [])),
    }
    entries = lexicon.load(piece["voice"])
    lexicon.check(lexicon.words(params.get("lexicon-words", [])), entries, piece["voice"])
    clips = [_clip(word, piece) for word in params.get("clip", [])]
    for clip in clips:
        clip["text"] = lexicon.apply(clip["text"], entries)
    return clips


def _speak_body(clip: dict[str, Any], seed: int | None) -> dict[str, Any]:
    """The lab ``speak()`` request body, one clip and optional seed."""
    body: dict[str, Any] = {
        "model": clip["model"],
        "input": clip["text"],
        "voice": clip["voice"],
        "language": clip["language"],
        "response_format": "wav",
    }
    if seed is not None:
        body["seed"] = seed
    if clip.get("num_step") is not None:
        body["num_step"] = clip["num_step"]
    if clip.get("guidance_scale") is not None:
        body["guidance_scale"] = clip["guidance_scale"]
    return body


def _params(clip: dict[str, Any], seed: int | None) -> dict[str, Any]:
    """The clip's effective fields, under their manifest names."""
    return {
        "name": clip["name"],
        "text": clip["text"],
        "seed": seed,
        "voice": clip["voice"],
        "model": clip["model"],
        "language": clip["language"],
        "num-step": clip.get("num_step"),
        "guidance-scale": clip.get("guidance_scale"),
        "cache": bool(clip.get("cache", True)),
    }


def _expected_s(clip: dict[str, Any]) -> float:
    """The rough duration the text implies, in seconds (Python codepoints)."""
    return len(clip["text"]) / CPS_ES


def _duration_ok(actual: float, expected: float) -> bool:
    """A clip passes when its duration is within the gross-failure band."""
    return DUR_MIN * expected <= actual <= DUR_MAX * expected


def _wav_shape(path: Path) -> tuple[float, int]:
    """The recorded clip's duration and rate, straight from the WAV header."""
    with wave.open(str(path), "rb") as reader:
        rate = reader.getframerate()
        frames = reader.getnframes()
    return frames / rate if rate else 0.0, rate


def _asset(
    clip: dict[str, Any],
    path: Path,
    seed: int | None,
    hearing: suspect.Hearing,
    tries: int,
    cached: bool,
) -> dict[str, Any]:
    """One clip's record: the written WAV, its engine details and its seed."""
    duration, rate = _wav_shape(path)
    return {
        "file": path.name,
        "name": clip["name"],
        "kind": "audio",
        "mime": "audio/wav",
        "properties": {
            "duration_s": round(duration, 3),
            "expected_duration_s": round(_expected_s(clip), 3),
            "sample_rate_hz": rate,
            "voice": clip["voice"],
            "model": clip["model"],
            "language": clip["language"],
            "transcript": hearing.transcript,
            "wer": round(hearing.score, 4),
            "attempts": tries,
            "cached": cached,
            "suspect_words": hearing.suspects,
            "warnings": hearing.warnings,
        },
        "params": _params(clip, seed),
        "seed": seed,
        "inputs": [],
    }


def _measure_attempt(
    small: Any, medium: Any, path: Path, clip: dict[str, Any]
) -> tuple[suspect.Hearing, float, bool, float, bool]:
    small_heard, medium_heard = suspect.transcribe_pair(small, medium, path, clip["language"])
    score, _reference = suspect.score(clip["text"], clip["language"], small_heard)
    suspects, warnings = suspect.suspect_warnings(
        clip["text"], small_heard, medium_heard, clip["accepted"], clip["language"]
    )
    duration, _rate = _wav_shape(path)
    duration_ok = _duration_ok(duration, _expected_s(clip))
    audio = _audio()
    samples, rate = audio.read_wav(path)
    dropout = float(audio.digital_dropout_ms(samples, rate))
    passed = score <= WER_MAX and duration_ok and dropout <= DROPOUT_MAX_MS and not suspects
    hearing = suspect.Hearing(small_heard, score, suspects, warnings)
    return hearing, duration, duration_ok, dropout, passed


def _narrate(
    small: Any,
    medium: Any,
    base_url: str,
    clip: dict[str, Any],
    out_dir: Path,
    device: str = "cpu",
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """One clip, verified: its asset plus, for a clone suspect, its failure."""
    seed: int | None = clip["seed"]
    max_tries = 1 if seed is None else MAX_TRIES
    path = out_dir / f"{clip['name']}.wav"
    tries = 0
    duration_ok = False
    dropout = 0.0
    cache_enabled = clipcache.enabled(clip)
    while True:
        tries += 1
        digest = clipcache.attempt_key(clip, seed, TOOL["version"])
        cached_hit = cache_enabled and clipcache.lookup(digest, path)
        if not cached_hit:
            data = _post_speak(base_url, clip["name"], _speak_body(clip, seed))
            path.write_bytes(data)
        hearing, duration, duration_ok, dropout, passed = _measure_attempt(
            small, medium, path, clip
        )
        if passed:
            metrics = _verify_metrics(hearing, duration, dropout, clip, device)
            clipcache.verify_store(path, {"verifier": VERIFIER, "passed": True, "metrics": metrics})
            if cached_hit:
                return _asset(clip, path, seed, hearing, tries, cached=True), None
            if cache_enabled:
                clipcache.store(digest, path)
            return _asset(clip, path, seed, hearing, tries, cached=False), None
        fail_kind = suspect.fail_kind(
            hearing.score, duration_ok, dropout, hearing.suspects, WER_MAX, DROPOUT_MAX_MS
        )
        if cached_hit:
            # A cached clip failed verification: drop the stale cache entry.
            with contextlib.suppress(OSError):
                (clipcache.cache_dir() / f"{digest}.wav").unlink()
            if tries < max_tries:
                with contextlib.suppress(OSError):
                    path.unlink()
        if tries >= max_tries or seed is None:
            if seed is None:
                print(
                    f"VERIFY {clip['name']}: {fail_kind}; "
                    f"{CLONE_ENGINE} ignores seed, not retrying",
                    flush=True,
                )
            else:
                print(
                    f"REGENERATE {clip['name']}: still {fail_kind} "
                    f"after {tries} attempts, keeping seed {seed}",
                    flush=True,
                )
            break
        seed += 1
        print(
            f"REGENERATE {clip['name']}: {fail_kind}, retrying with seed {seed}",
            flush=True,
        )
    if seed is None and hearing.suspects:
        kept = suspect.keep_suspect_take(path, clip["name"], out_dir)
        return None, suspect.suspect_failure(clip["name"], clip["text"], hearing.suspects, kept)
    return _asset(clip, path, seed, hearing, tries, cached=False), None


def _profile_module() -> Any:
    """The profile helpers, imported only when a profile verb needs them."""
    return importlib.import_module("profile")


def _engines() -> Any:
    """The sidecar provisioning helpers, imported only when a verb needs them."""
    return importlib.import_module("engines")


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Connect, wait for readiness, then voice and verify every clip."""
    if req.capability == PROFILE_CAPABILITY:
        library = _profile_module()
        assets = library.run_profile(req, _base_url(), lambda: _whisper(req))
        return {"tool": dict(TOOL), "assets": assets}
    params = dict(req.inputs)
    if not params.get("clip"):
        raise ValueError("the piece has no clips")
    clone = req.capability == CLONE_CAPABILITY
    if clone and str(params.get("model", ENGINE)) != CLONE_ENGINE:
        raise ValueError("one engine per piece: voicestudio.clone speaks with cosyvoice only")
    clips = _clips(params)
    base_url = _base_url()
    preflight._wait_ready(base_url)
    preflight.forward_licenses(base_url, clips[0]["model"])
    if clone:
        _check_clone_voice(base_url, clips[0]["voice"])
    else:
        _check_speak_voice(base_url, clips[0]["voice"])
    engine = clips[0]["model"]
    if engine in _engines().SIDECAR_ENGINES:
        _engines()._ensure_engine(base_url, engine)
    small, medium, device = _load_listeners(req)
    assets: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for clip in clips:
        asset, failure = _narrate(small, medium, base_url, clip, req.out_dir, device)
        if asset is not None:
            asset["properties"]["device"] = device
            assets.append(asset)
        failures += [failure] if failure is not None else []
    if failures:
        raise ValueError(suspect.batch_message(failures, assets))
    return {"tool": dict(TOOL), "assets": assets}


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Transcribe each asset and measure it against its clip's text."""
    if req.capability == PROFILE_CAPABILITY:
        library = _profile_module()
        base_url = _base_url()
        return {
            "assets": [library.verify_profile(path, base_url, _profile_rows) for path in req.assets]
        }
    clips = {clip["name"]: clip for clip in _clips(dict(req.inputs))}
    listeners: tuple[Any, Any, str] | None = None
    entries = []
    for path in req.assets:
        clip = clips.get(path.stem)
        if clip is None:
            raise ValueError(f"{path.name}: no clip named {path.stem!r} in the piece")
        metrics = clipcache.verify_cached(path, VERIFIER)
        if metrics is not None:
            entries.append(_verify_entry(path.name, True, metrics, already_verified=True))
            continue
        if listeners is None:
            listeners = _load_listeners(req)
        small, medium, device = listeners
        entry = _verify_clip(small, medium, path, clip, device)
        if entry["passed"]:
            clipcache.verify_store(
                path, {"verifier": VERIFIER, "passed": True, "metrics": entry["metrics"]}
            )
        entries.append(entry)
    return {"assets": entries}


def _thresholds() -> dict[str, float]:
    """The manifest thresholds every verify entry carries."""
    return {
        "wer_max": WER_MAX,
        "cps_es": CPS_ES,
        "duration_min_ratio": DUR_MIN,
        "duration_max_ratio": DUR_MAX,
    }


def _verify_entry(
    file_name: str, passed: bool, metrics: dict[str, Any], *, already_verified: bool = False
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "file": file_name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": _thresholds(),
        "verifier": VERIFIER,
    }
    if already_verified:
        entry["already_verified"] = True
    return entry


def _verify_metrics(
    hearing: suspect.Hearing, duration: float, dropout: float, clip: dict[str, Any], device: str
) -> dict[str, Any]:
    _score_again, reference = suspect.score(clip["text"], clip["language"], hearing.transcript)
    return {
        "wer": round(hearing.score, 4),
        "words": len(reference),
        "transcript": hearing.transcript,
        "duration_s": round(duration, 3),
        "expected_duration_s": round(_expected_s(clip), 3),
        "digital_silence_run_ms": round(dropout, 3),
        "suspect_words": hearing.suspects,
        "warnings": hearing.warnings,
        "device": device,
    }


def _verify_clip(
    small: Any, medium: Any, path: Path, clip: dict[str, Any], device: str = "cpu"
) -> dict[str, Any]:
    """One asset's verdict: word error, duration, dropout and suspect words."""
    hearing, duration, _duration_ok, dropout, passed = _measure_attempt(small, medium, path, clip)
    return _verify_entry(
        path.name, passed, _verify_metrics(hearing, duration, dropout, clip, device)
    )


def _audio() -> Any:
    """The package's audio helpers, imported only when a verb needs them."""
    return importlib.import_module("facet_lib.audiopreview")


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """The audio preview file: waveform, loudness, and the speech check."""
    if req.capability == PROFILE_CAPABILITY:
        library = _profile_module()
        return {"assets": [library.preview_profile(req, path) for path in req.assets]}
    params = dict(req.inputs)
    clips = {clip["name"]: clip for clip in _clips(params)}
    whisper, _medium, _device = _load_listeners(req)
    audio = _audio()
    entries = []
    for path in req.assets:
        clip = clips.get(path.stem)
        if clip is None:
            raise ValueError(f"{path.name}: no clip named {path.stem!r} in the piece")
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(
                _preview_data(whisper, audio, path, clip), ensure_ascii=False, sort_keys=True
            )
            + "\n",
            encoding="utf-8",
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _preview_data(whisper: Any, audio: Any, path: Path, clip: dict[str, Any]) -> dict[str, Any]:
    """Everything the audio viewer serves for one narrated clip."""
    samples, rate = audio.read_wav(path)
    duration = audio.duration_s(samples, rate)
    transcript = suspect.transcribe(whisper, path, clip["language"])
    reference = textnorm.words(clip["text"], clip["language"])
    heard = textnorm.words(transcript, clip["language"])
    score = textnorm.wer(reference, heard)
    return {
        "preview": 1,
        "kind": "audio",
        "summary": (
            f"{duration:.1f} s · {clip['voice']} · {clip['model']} · WER {score * 100:.0f} %"
        ),
        "duration_s": round(duration, 3),
        "sample_rate_hz": int(rate),
        "channels": 1 if samples.ndim == 1 else int(samples.shape[1]),
        "waveform": audio.waveform(samples),
        "loudness": {
            "integrated_lufs": round(audio.integrated_lufs(samples, int(rate)), 2),
            "peak_dbfs": round(audio.peak_dbfs(samples), 2),
            # The backend renders as it likes; the runner never normalises.
            "target_lufs": None,
            "momentary": {
                "step_s": 0.1,
                "window_s": 0.4,
                "lufs": audio.momentary(samples, int(rate)),
            },
        },
        "silences": audio.silences(samples, int(rate)),
        "clipped_samples": audio.clipped_samples(samples),
        "speech": {
            "text": clip["text"],
            "transcript": transcript,
            "wer": round(score, 4),
            "alignment": textnorm.align(reference, heard),
        },
    }


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """The package doctor: machine, imports and models, plus (full) the backend."""
    checks = [
        _doctor_gpu(),
        _doctor_vram(),
        _doctor_gpu_free(_base_url()),
        _doctor_imports(),
        _doctor_models(req),
    ]
    if req.depth == "full":
        base_url = _base_url()
        backend = _doctor_backend(base_url)
        checks.append(backend)
        if backend["ok"]:
            checks.append(_doctor_profile(base_url))
            for engine in _engines().SIDECAR_ENGINES:
                checks.append(_doctor_engine(base_url, engine))
    return {"checks": checks}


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


def _doctor_gpu() -> dict[str, Any]:
    """nvidia-smi sees an NVIDIA GPU: the manifest declares ``gpu = true``."""
    done = _nvidia_smi("-L")
    if done is None or done.returncode != 0:
        return _verdict("gpu", False, "nvidia-smi cannot run", "install the NVIDIA driver")
    lines = [line.rstrip() for line in done.stdout.splitlines() if line.strip()]
    if not lines:
        return _verdict("gpu", False, "nvidia-smi exited 0 but lists no GPU", "check nvidia-smi")
    return _verdict("gpu", True, lines[0])


def _doctor_vram() -> dict[str, Any]:
    """The GPU's VRAM is readable; the detail names total and free per GPU."""
    done = _nvidia_smi("--query-gpu=memory.total,memory.free", "--format=csv,noheader")
    if done is None or done.returncode != 0:
        return _verdict("vram", False, "nvidia-smi cannot read VRAM", "install the NVIDIA driver")
    rows = [row.strip() for row in done.stdout.splitlines() if row.strip()]
    if not rows:
        return _verdict("vram", False, "nvidia-smi reports no VRAM", "check nvidia-smi")
    return _verdict("vram", True, "; ".join(rows))


def _doctor_gpu_free(base_url: str) -> dict[str, Any]:
    """No model but the backend's holds GPU memory: one model at a time."""
    try:
        payload = _fetch_json(base_url, preflight.STATUS_PATH, HEALTH_TIMEOUT_S)
        state = preflight._state(payload)
        if state in ("ready", "loading"):
            return _verdict(
                "gpu_free", True, f"the VoiceStudio backend at {base_url} owns the GPU ({state})"
            )
        if state == "idle":
            return _verdict(
                "gpu_free",
                True,
                f"the VoiceStudio backend at {base_url} answers idle: nothing loaded there "
                "(the VRAM rows above say what is free)",
            )
    except (urllib.error.URLError, OSError, ValueError):
        pass  # the backend is not answering: then nothing facet serves may hold the GPU
    done = _nvidia_smi("--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader")
    if done is None:
        return _verdict(
            "gpu_free", False, "nvidia-smi cannot list compute apps", "check nvidia-smi"
        )
    users = [line for line in done.stdout.splitlines() if line.strip()]
    ok = done.returncode == 0 and not users
    detail = "; ".join(users[:3]) if users else "no other process holds GPU memory"
    return _verdict("gpu_free", ok, detail, "stop the other GPU job: one model at a time")


def _verdict(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; a failure carries the fix that settles it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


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
    detail = "; ".join(broken) if broken else ", ".join(found)
    return _verdict("imports", not broken, detail, "facet pull voicestudio")


def _version(distribution: str) -> str:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _doctor_models(req: Request) -> dict[str, Any]:
    """The embedded transcriber exists with the byte size the manifest claims.

    A backend-owned entry (``backend = true``, e.g. ``omnivoice``) declares no
    bytes and no source: the backend holds those weights, so the doctor skips
    its byte check and reports it as ``backend-owned: <id>``, mirroring the
    core doctor. A ``url`` entry (the CUDA runtime wheels) is an environment
    library, not a model the runner loads: facet verifies its hash at pull
    time and the listener device probe proves it loads, so the doctor skips
    its byte check too.
    """
    entries = _manifest().get("models", [])
    owned = [str(m["id"]) for m in entries if m.get("backend") is True]
    expected = {
        str(m["id"]): int(m["bytes"])
        for m in entries
        if m.get("backend") is not True and "url" not in m
    }
    problems: list[str] = []
    found: list[str] = [f"backend-owned: {model_id}" for model_id in sorted(owned)]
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
    detail = "; ".join(problems) if problems else ", ".join(found)
    return _verdict("models", not problems, detail, "facet pull voicestudio")


def _tree_bytes(path: Path) -> int | None:
    """A file's size, a directory's summed sizes, or ``None`` when absent."""
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(child.stat().st_size for child in path.rglob("*") if child.is_file())
    return None


def _doctor_backend(base_url: str) -> dict[str, Any]:
    """The backend answers /model/status; facet starts it for each run."""
    try:
        payload = _fetch_json(base_url, preflight.STATUS_PATH, preflight.CONNECT_TIMEOUT_S)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return _verdict(
            "backend",
            False,
            f"not answering at {base_url}: {exc} — facet starts it for each run",
            "facet doctor voicestudio",
        )
    state = preflight._state(payload)
    if state == "error":
        return _verdict(
            "backend",
            False,
            f"state error at {base_url}: {json.dumps(payload)[:200]}",
            "facet doctor voicestudio",
        )
    return _verdict("backend", True, f"{state}: {json.dumps(payload)[:120]}")


def _doctor_engine(base_url: str, engine: str) -> dict[str, Any]:
    """One sidecar engine's install status, read only: the doctor never POSTs."""
    try:
        status = _engines().engine_status(base_url, engine)
    except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
        return _verdict(f"engines-{engine}", False, f"GET install status failed: {exc}")
    if bool(status.get("installed")):
        return _verdict(
            f"engines-{engine}", True, f"{engine} installed at {status.get('install_dir')}"
        )
    problem = _engines().compiler_problem(engine)
    if problem:
        return _verdict(f"engines-{engine}", False, problem, _engines().CXX_FIX)
    size = _engines().ENGINE_SIZES_GB[engine]
    return _verdict(
        f"engines-{engine}",
        True,
        f"{engine} not installed yet; the first run that uses it installs it (~{size} GB)",
    )


def _profile_rows(base_url: str) -> list[dict[str, Any]]:
    """The backend's local voice profiles, unwrapped from the response body."""
    payload = _fetch_json(base_url, PROFILES_PATH, preflight.CONNECT_TIMEOUT_S)
    profiles = payload.get("profiles", payload) if isinstance(payload, dict) else payload
    if not isinstance(profiles, list):
        raise ValueError(f"{PROFILES_PATH} answered an unexpected body")
    return [entry for entry in profiles if isinstance(entry, dict)]


def _check_clone_voice(base_url: str, voice: str) -> None:
    """A clone piece speaks only with a profile installed on this machine."""
    try:
        profiles = _profile_rows(base_url)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"GET {PROFILES_PATH} failed: {exc}") from None
    ids = {str(entry.get("id", "")) for entry in profiles}
    if voice not in ids:
        raise ValueError(
            f"clone voice {voice} is not installed in this backend; {CLONE_PROFILE_SPEC}"
        )
    row = next(entry for entry in profiles if str(entry.get("id", "")) == voice)
    if "ref_text" in row and not str(row["ref_text"] or "").strip():
        raise ValueError(
            f"clone voice {voice} has no reference transcript: recreate it with "
            "voicestudio.profile (give ref-text, or let facet transcribe it)"
        )


def _check_speak_voice(base_url: str, voice: str) -> None:
    """A speak piece voices narradora; own clones go through voicestudio.clone."""
    if voice == DEFAULT_VOICE:
        return
    try:
        profiles = _profile_rows(base_url)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"GET {PROFILES_PATH} failed: {exc}") from None
    known = {str(entry.get("id", "")) for entry in profiles} | {
        str(entry.get("name", "")) for entry in profiles
    }
    if voice in known:
        raise ValueError(
            f"speak voice {voice} is a clone profile; own profiles speak "
            f"through voicestudio.clone on cosyvoice; two voices go in two pieces"
        )
    raise ValueError(f"speak voice {voice} unknown; {CLONE_PROFILE_SPEC}")


def _doctor_profile(base_url: str) -> dict[str, Any]:
    """The default cloned voice exists, or the doctor names the recipe."""
    try:
        profiles = _profile_rows(base_url)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return _verdict("profile", False, f"GET {PROFILES_PATH} failed: {exc}")
    names = {str(entry.get("name", "")) for entry in profiles}
    if DEFAULT_VOICE in names:
        return _verdict("profile", True, f"{DEFAULT_VOICE} registered")
    return _verdict(
        "profile",
        False,
        f"no {DEFAULT_VOICE} in {PROFILES_PATH} — create it with: {PROFILE_RECIPE}",
        PROFILE_RECIPE,
    )


runner.main()
