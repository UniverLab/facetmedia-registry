"""The lavasr package runner: CPU-first vocal restoration and super-resolution.

Four verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` decodes the input preserving source channels via
the bundled imageio-ffmpeg binary, resamples each channel to ``input_sr`` and
then 16 kHz, restores it to 48 kHz on CPU with ``LavaEnhance2`` (with optional
denoise and batch mode), and writes ``<name>.wav`` plus ``<name>.receipt.json``;
``verify`` checks the 48 kHz output properties (sample rate, source channels,
duration tolerance, peak ceiling, finite loudness) and requires a valid receipt
carrying ``denoise`` and license records; ``preview`` writes ``audio`` preview
JSON for WAVs and ``generic`` preview JSON for the receipt; ``doctor`` checks
the source checkout, model files, and imports at ``quick`` depth and restores a
1 s synthetic 8 kHz sine at ``full`` depth.

The pipeline code lives in the facet-managed LavaSR checkout pinned by
``[engine.source]``, exposed to the runner via ``FACET_SOURCE_DIR``. Heavy
imports go through ``importlib`` inside functions so ``doctor`` can report
which import fails instead of crashing at module load time.

PyPI ``vocos==0.1.0`` is used instead of the ``langtech-bsc/vocos`` git fork so
lockfile vulnerability audits work strictly; ``_shim_vocos`` patches
``MelSpectrogramFeatures`` (adding ``f_min``, ``f_max``, ``norm``,
``mel_scale``) and ``safe_log`` (default ``clip_val=1e-5``) before loading the
model.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import inspect
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from facet_lib import audiopreview
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The manifest model id and pinned source revision, recorded in receipts.
MODEL_ID = "lavasr-v2"
CODE_REV = "33ac040892519c1bb4aed7eb32e79af51cc29e2a"
TOOL = {"name": "LavaSR v2", "version": "0.1.0"}
VERIFIER = "lavasr-v2@b98dc8be"
#: LavaSR always outputs 48 kHz and runs its denoiser/BWE frontend at 16 kHz.
RATE_HZ = 48000
INTERNAL_RATE_HZ = 16000
MIN_INPUT_SR = 8000
MAX_INPUT_SR = 48000
TRANSITION_BINS = 1024
#: verify thresholds.
DURATION_TOL_S = 0.15
PEAK_CEILING_DBFS = 0.0
SILENCE_LUFS = -70.0
#: Licenses recorded in every receipt and checked by verify.
REQUIRED_LICENSES = ("Apache-2.0", "MIT")
#: Every ffmpeg call runs in its own process group without stdin or banners.
FFMPEG_FLAGS = ("-nostdin", "-hide_banner", "-y")
STDERR_TAIL_CHARS = 2000
#: Full-depth doctor probe: 1 s 440 Hz sine at 8 kHz mono.
DOCTOR_SINE_HZ = 440.0
DOCTOR_SECONDS = 1.0
DOCTOR_INPUT_SR = 8000
#: Pull hint attached to every failing doctor check.
PULL_FIX = "facet pull lavasr"
#: Imports verified by doctor.
DOCTOR_IMPORTS = (
    ("torch", "torch"),
    ("torchaudio", "torchaudio"),
    ("vocos", "vocos"),
    ("librosa", "librosa"),
    ("soundfile", "soundfile"),
    ("numpy", "numpy"),
    ("pyloudnorm", "pyloudnorm"),
    ("huggingface_hub", "huggingface-hub"),
)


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


def _source_dir() -> Path:
    """Resolve ``FACET_SOURCE_DIR`` and ensure it is on ``sys.path``."""
    raw = os.environ.get("FACET_SOURCE_DIR", "").strip()
    if not raw:
        raise RuntimeError(f"FACET_SOURCE_DIR is unset; run {PULL_FIX}")
    src = Path(raw)
    if not (src / "LavaSR").is_dir():
        raise RuntimeError(f"{src}: LavaSR checkout is missing; run {PULL_FIX}")
    src_str = str(src)
    if src_str not in sys.path:
        sys.path.insert(0, src_str)
    return src


def _model_dir(req: Request) -> Path:
    """Return the pinned LavaSR v2 snapshot directory after layout checks."""
    model_dir = req.model_path(MODEL_ID)
    enhancer_dir = model_dir / "enhancer_v2"
    denoiser_bin = model_dir / "denoiser" / "denoiser.bin"
    if not enhancer_dir.is_dir() or not denoiser_bin.is_file():
        raise RuntimeError(
            f"{model_dir}: expected enhancer_v2/ and denoiser/denoiser.bin; run {PULL_FIX}"
        )
    return model_dir


def _shim_vocos() -> None:
    """Backport langtech-bsc/vocos MelSpectrogramFeatures and safe_log onto PyPI vocos."""
    try:
        fe = importlib.import_module("vocos.feature_extractors")
    except ModuleNotFoundError:
        return
    cls = getattr(fe, "MelSpectrogramFeatures", None)
    if cls is None:
        return
    if getattr(cls, "_facet_vocos_shim", False):
        return
    if "f_min" in inspect.signature(cls.__init__).parameters:
        return
    torch = importlib.import_module("torch")
    torchaudio = importlib.import_module("torchaudio")

    def _safe_log(x: Any, clip_val: float = 1e-5) -> Any:
        return torch.log(torch.clip(x, min=clip_val))

    class _MatchaMelSpectrogramFeatures(cls):  # type: ignore[misc,valid-type]
        _facet_vocos_shim = True

        def __init__(
            self,
            sample_rate: int = 24000,
            n_fft: int = 1024,
            hop_length: int = 256,
            n_mels: int = 100,
            padding: str = "center",
            **kwargs: Any,
        ) -> None:
            torch.nn.Module.__init__(self)
            if padding not in ("center", "same"):
                raise ValueError("Padding must be 'center' or 'same'.")
            self.padding = padding
            self.mel_spec = torchaudio.transforms.MelSpectrogram(
                sample_rate=sample_rate,
                n_fft=n_fft,
                hop_length=hop_length,
                n_mels=n_mels,
                center=padding == "center",
                power=1,
                f_min=kwargs.get("f_min", 0),
                f_max=kwargs.get("f_max", 8000),
                norm=kwargs.get("norm", "slaney"),
                mel_scale=kwargs.get("mel_scale", "slaney"),
            )

    fe.safe_log = _safe_log
    fe.MelSpectrogramFeatures = _MatchaMelSpectrogramFeatures
    try:
        modules = importlib.import_module("vocos.modules")
        modules.safe_log = _safe_log
    except ModuleNotFoundError:
        pass


def _decode(source: Path, out: Path) -> None:
    """Decode any FFmpeg-readable input to PCM 16-bit WAV preserving source channels."""
    _ffmpeg(["-i", str(source), "-acodec", "pcm_s16le", str(out)])


def _measure_wav(path: Path) -> dict[str, Any]:
    """Measure audio properties directly from a WAV file."""
    samples, rate = audiopreview.read_wav(path)
    return {
        "duration_s": round(audiopreview.duration_s(samples, rate), 3),
        "sample_rate_hz": int(rate),
        "channels": int(audiopreview.channels(samples)),
        "lufs": round(audiopreview.integrated_lufs(samples, rate), 2),
        "peak_dbfs": round(audiopreview.peak_dbfs(samples), 2),
    }


def _resolve_input_sr(params: Mapping[str, Any], src_sr: int) -> int:
    """Use explicit ``input-sr`` or clamp the decoded source rate to 8-48 kHz."""
    raw = params.get("input-sr")
    if raw is None:
        return max(MIN_INPUT_SR, min(MAX_INPUT_SR, int(src_sr)))
    value = int(raw)
    if value < MIN_INPUT_SR or value > MAX_INPUT_SR:
        raise ValueError(f"input-sr must be between {MIN_INPUT_SR} and {MAX_INPUT_SR}, got {value}")
    return value


def _load_model(model_dir: Path) -> Any:
    """Instantiate LavaEnhance2 strictly on CPU after shimming vocos."""
    _source_dir()
    _shim_vocos()
    lavasr_model = importlib.import_module("LavaSR.model")
    return lavasr_model.LavaEnhance2(str(model_dir), "cpu")


def _restore_channel(
    model: Any,
    channel_data: Any,
    src_sr: int,
    input_sr: int,
    denoise: bool,
    batch: bool,
) -> Any:
    """Resample one mono channel to ``input_sr`` -> 16 kHz and run LavaEnhance2."""
    torch = importlib.import_module("torch")
    torchaudio = importlib.import_module("torchaudio")
    numpy = importlib.import_module("numpy")
    wav = torch.tensor(channel_data, dtype=torch.float32)
    if src_sr != input_sr:
        wav = torchaudio.functional.resample(wav, src_sr, input_sr)
    if input_sr != INTERNAL_RATE_HZ:
        wav = torchaudio.functional.resample(wav, input_sr, INTERNAL_RATE_HZ)
    if wav.ndim == 1:
        wav = wav.unsqueeze(0)
    enhanced = model.enhance(wav, True, denoise, batch)
    if hasattr(enhanced, "detach"):
        enhanced = enhanced.detach().cpu().numpy()
    return numpy.asarray(enhanced, dtype=numpy.float64).reshape(-1)


def _restore_audio(
    model: Any,
    samples: Any,
    src_sr: int,
    input_sr: int,
    denoise: bool,
    batch: bool,
) -> Any:
    """Restore every source channel independently on CPU and recombine."""
    numpy = importlib.import_module("numpy")
    merge_mod = importlib.import_module("LavaSR.enhancer.linkwitz_merge")
    model.bwe_model.lr_refiner = merge_mod.FastLRMerge(
        device="cpu",
        cutoff=input_sr // 2,
        transition_bins=TRANSITION_BINS,
    )
    arr = numpy.asarray(samples, dtype=numpy.float64)
    channels_in = [arr] if arr.ndim == 1 else [arr[:, idx] for idx in range(arr.shape[1])]
    target_len = round(len(channels_in[0]) * RATE_HZ / src_sr) if src_sr else 0
    restored: list[Any] = []
    for ch in channels_in:
        out_ch = _restore_channel(model, ch, src_sr, input_sr, denoise, batch)
        if target_len > 0 and len(out_ch) > target_len:
            out_ch = out_ch[:target_len]
        restored.append(out_ch)
    if len(restored) == 1:
        combined = restored[0]
    else:
        common = min(len(ch) for ch in restored)
        combined = numpy.stack([ch[:common] for ch in restored], axis=1)
    return numpy.clip(combined, -1.0, 1.0)


def _receipt_payload(
    src_ch: int,
    src_sr: int,
    src_dur: float,
    input_sr: int,
    denoise: bool,
    batch: bool,
) -> dict[str, Any]:
    """Build the pipeline receipt written beside the restored WAV."""
    stages = ["decode"]
    if denoise:
        stages.append("denoise")
    stages.append("enhance_48k")
    return {
        "device": "cpu",
        "src_ch": int(src_ch),
        "src_sr": int(src_sr),
        "src_dur": round(float(src_dur), 3),
        "sr": RATE_HZ,
        "input_sr": int(input_sr),
        "denoise": bool(denoise),
        "batch": bool(batch),
        "stages": stages,
        "licenses": list(REQUIRED_LICENSES),
        "model_id": MODEL_ID,
        "source_rev": CODE_REV,
    }


def _wav_asset(
    name: str,
    file: str,
    properties: Mapping[str, Any],
    params: Mapping[str, Any],
    input_sr: int,
    source: Path,
) -> dict[str, Any]:
    """Return the restored 48 kHz ``audio`` asset descriptor."""
    return {
        "file": file,
        "name": name,
        "kind": "audio",
        "mime": "audio/wav",
        "properties": dict(properties),
        "params": {
            "audio": str(params["audio"]),
            "name": name,
            "input-sr": int(input_sr),
            "denoise": bool(params.get("denoise", True)),
            "batch": bool(params.get("batch", False)),
        },
        "seed": None,
        "inputs": [str(source)],
    }


def _receipt_asset(
    name: str, file: str, receipt: Mapping[str, Any], source: Path
) -> dict[str, Any]:
    """Return the ``text`` receipt asset descriptor."""
    return {
        "file": file,
        "name": f"{name}-receipt",
        "kind": "text",
        "mime": "application/json",
        "properties": {
            "device": str(receipt["device"]),
            "src_ch": int(receipt["src_ch"]),
            "sr": int(receipt["sr"]),
            "denoise": bool(receipt["denoise"]),
            "stages": list(receipt["stages"]),
            "licenses": list(receipt["licenses"]),
        },
        "params": {"name": name},
        "seed": None,
        "inputs": [str(source)],
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Restore the input clip on CPU and emit ``<name>.wav`` and ``<name>.receipt.json``."""
    params = dict(req.inputs)
    source = Path(str(params["audio"]))
    name = str(params["name"])
    denoise = bool(params.get("denoise", True))
    batch = bool(params.get("batch", False))
    model_dir = _model_dir(req)
    out_wav = Path(str(req.out_dir)) / f"{name}.wav"
    out_receipt = Path(str(req.out_dir)) / f"{name}.receipt.json"
    with tempfile.TemporaryDirectory() as folder:
        decoded = Path(folder) / "source.decoded.wav"
        _decode(source, decoded)
        samples, src_sr = audiopreview.read_wav(decoded)
        src_ch = int(audiopreview.channels(samples))
        src_dur = float(audiopreview.duration_s(samples, src_sr))
        input_sr = _resolve_input_sr(params, src_sr)
        model = _load_model(model_dir)
        restored = _restore_audio(model, samples, src_sr, input_sr, denoise, batch)
        audiopreview.write_wav(out_wav, restored, RATE_HZ)
        properties = _measure_wav(out_wav)
    receipt = _receipt_payload(src_ch, src_sr, src_dur, input_sr, denoise, batch)
    out_receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {
        "tool": dict(TOOL),
        "assets": [
            _wav_asset(name, out_wav.name, properties, params, input_sr, source),
            _receipt_asset(name, out_receipt.name, receipt, source),
        ],
    }


def _is_receipt(path: Path) -> bool:
    """Return True when ``path`` is the JSON receipt asset."""
    return path.name.endswith(".receipt.json") or path.suffix.lower() == ".json"


def _find_receipt(req_assets: Sequence[Path], wav_path: Path) -> Path | None:
    """Locate the matching receipt from the request assets or beside the WAV."""
    expected_name = f"{wav_path.stem}.receipt.json"
    for item in req_assets:
        if item.name == expected_name:
            return item
    sibling = wav_path.with_name(expected_name)
    return sibling if sibling.is_file() else None


def _validate_receipt(
    path: Path | None, expected_denoise: bool
) -> tuple[list[str], dict[str, Any]]:
    """Verify the pipeline receipt carries device, sr, denoise stage and licenses."""
    if path is None or not path.is_file():
        return ["receipt file is missing"], {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"receipt is unreadable: {exc}"], {}
    if not isinstance(data, dict):
        return ["receipt is not a JSON object"], {}
    problems: list[str] = []
    if data.get("device") != "cpu":
        problems.append(f"receipt device is {data.get('device')!r}, not 'cpu'")
    if data.get("sr") != RATE_HZ:
        problems.append(f"receipt sr is {data.get('sr')!r}, not {RATE_HZ}")
    _check_receipt_denoise(data, expected_denoise, problems)
    _check_receipt_licenses(data, problems)
    return problems, data


def _check_receipt_denoise(
    data: Mapping[str, Any], expected_denoise: bool, problems: list[str]
) -> None:
    """Ensure receipt ``denoise`` flag and ``stages`` match the request."""
    if not isinstance(data.get("denoise"), bool):
        problems.append("receipt is missing boolean denoise field")
        return
    if data["denoise"] != expected_denoise:
        problems.append(f"receipt denoise is {data['denoise']}, expected {expected_denoise}")
    stages = data.get("stages")
    if not isinstance(stages, list):
        problems.append("receipt is missing stages list")
        return
    if "decode" not in stages or "enhance_48k" not in stages:
        problems.append("receipt stages missing decode or enhance_48k")
    if expected_denoise and "denoise" not in stages:
        problems.append("receipt stages missing denoise stage")
    if not expected_denoise and "denoise" in stages:
        problems.append("receipt stages unexpectedly contains denoise stage")


def _check_receipt_licenses(data: Mapping[str, Any], problems: list[str]) -> None:
    """Ensure receipt lists both Apache-2.0 and MIT licenses."""
    licenses = data.get("licenses")
    if not isinstance(licenses, list):
        problems.append("receipt is missing licenses list")
        return
    missing = [lic for lic in REQUIRED_LICENSES if lic not in licenses]
    if missing:
        problems.append(f"receipt licenses missing: {', '.join(missing)}")


def _entry(file: str, passed: bool, metrics: Mapping[str, Any]) -> dict[str, Any]:
    """One verify entry carrying metrics, thresholds, and verifier id."""
    return {
        "file": file,
        "passed": passed,
        "metrics": dict(metrics),
        "thresholds": {"duration_tol_s": DURATION_TOL_S, "peak_ceiling_dbfs": PEAK_CEILING_DBFS},
        "verifier": VERIFIER,
    }


def _verify_wav(
    path: Path,
    source: Mapping[str, Any],
    receipt_path: Path | None,
    expected_denoise: bool,
) -> dict[str, Any]:
    """Judge one restored WAV against source properties and its receipt."""
    try:
        props = _measure_wav(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return _entry(path.name, False, {"error": f"{path.name}: cannot parse: {exc}"})
    problems: list[str] = []
    if int(props["sample_rate_hz"]) != RATE_HZ:
        problems.append(f"rate is {props['sample_rate_hz']}, not {RATE_HZ}")
    if int(props["channels"]) != int(source["channels"]):
        problems.append(f"channels is {props['channels']}, expected {source['channels']}")
    if not props["duration_s"]:
        problems.append("the restored WAV is empty")
    error = round(abs(float(props["duration_s"]) - float(source["duration_s"])), 3)
    if error > DURATION_TOL_S:
        problems.append(f"duration drifted {error} s from the source")
    if float(props["peak_dbfs"]) > PEAK_CEILING_DBFS:
        problems.append(f"peak {props['peak_dbfs']} dBFS is above {PEAK_CEILING_DBFS}")
    lufs = float(props["lufs"])
    source_lufs = float(source["lufs"])
    source_has_signal = math.isfinite(source_lufs) and source_lufs > SILENCE_LUFS
    if not math.isfinite(lufs) or (source_has_signal and lufs <= SILENCE_LUFS):
        problems.append("integrated loudness is not finite: the output is silent")
    receipt_problems, receipt_data = _validate_receipt(receipt_path, expected_denoise)
    problems.extend(receipt_problems)
    metrics: dict[str, Any] = {
        **props,
        "duration_error_s": error,
        "receipt_present": receipt_path is not None and receipt_path.is_file(),
        "denoise": receipt_data.get("denoise"),
        "licenses": receipt_data.get("licenses"),
    }
    if problems:
        return _entry(path.name, False, {**metrics, "error": "; ".join(problems)})
    return _entry(path.name, True, metrics)


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify restored WAV properties and receipt completeness against the source."""
    params = dict(req.inputs)
    expected_denoise = bool(params.get("denoise", True))
    with tempfile.TemporaryDirectory() as folder:
        decoded = Path(folder) / "source.measure.wav"
        _decode(Path(str(params["audio"])), decoded)
        source = _measure_wav(decoded)
        entries: list[dict[str, Any]] = []
        for path in req.assets:
            if _is_receipt(path):
                problems, data = _validate_receipt(path, expected_denoise)
                metrics: dict[str, Any] = {
                    "denoise": data.get("denoise"),
                    "licenses": data.get("licenses"),
                    "stages": data.get("stages"),
                }
                if problems:
                    entries.append(
                        _entry(path.name, False, {**metrics, "error": "; ".join(problems)})
                    )
                else:
                    entries.append(_entry(path.name, True, metrics))
            else:
                receipt_path = _find_receipt(req.assets, path)
                entries.append(_verify_wav(path, source, receipt_path, expected_denoise))
    return {"assets": entries}


def _audio_summary(name: object, duration: float, lufs: float, peak: float) -> str:
    return f"restore · {duration:.1f} s · {lufs:.1f} LUFS · peak {peak:.1f} dBFS · {name}"[:160]


def _audio_preview(params: Mapping[str, Any], path: Path, tmp: Path) -> dict[str, Any]:
    """Build an ``audio.schema.json`` preview payload for a WAV asset."""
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
        "summary": _audio_summary(name, duration, lufs, peak),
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


def _receipt_preview(path: Path) -> dict[str, Any]:
    """Build a ``generic.schema.json`` preview payload for a receipt JSON asset."""
    data = json.loads(path.read_text(encoding="utf-8"))
    stages = data.get("stages") or []
    licenses = data.get("licenses") or []
    stages_str = ",".join(str(item) for item in stages) if isinstance(stages, list) else ""
    licenses_str = ",".join(str(item) for item in licenses) if isinstance(licenses, list) else ""
    summary = (
        f"receipt · {data.get('sr', '?')} Hz · {data.get('src_ch', '?')} ch · "
        f"denoise={data.get('denoise')} · {licenses_str}"
    )[:160]
    return {
        "preview": 1,
        "kind": "text",
        "summary": summary,
        "fields": {
            "device": str(data.get("device", "")),
            "src_ch": data.get("src_ch"),
            "src_dur": data.get("src_dur"),
            "sr": data.get("sr"),
            "input_sr": data.get("input_sr"),
            "denoise": data.get("denoise"),
            "stages": stages_str,
            "licenses": licenses_str,
            "model_id": str(data.get("model_id", "")),
        },
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json``: audio schema for WAVs, generic schema for receipts."""
    params = dict(req.inputs)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        entries: list[dict[str, Any]] = []
        for index, path in enumerate(req.assets):
            preview_name = f"{path.name}.preview.json"
            data = (
                _receipt_preview(path)
                if _is_receipt(path)
                else _audio_preview(params, path, tmp / f"asset{index}")
            )
            (Path(str(req.out_dir)) / preview_name).write_text(
                json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
            )
            entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """Build one doctor check record."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else PULL_FIX}


def _doctor_source() -> dict[str, Any]:
    """Check that ``FACET_SOURCE_DIR`` points at a LavaSR checkout."""
    try:
        src = _source_dir()
    except RuntimeError as exc:
        return _check("source", False, str(exc))
    return _check("source", True, f"LavaSR checkout at {src} ({CODE_REV[:8]})")


def _doctor_model(req: Request) -> dict[str, Any]:
    """Check that the pinned LavaSR v2 snapshot contains expected files."""
    try:
        model_dir = _model_dir(req)
    except (KeyError, RuntimeError) as exc:
        return _check("model", False, str(exc))
    return _check("model", True, f"{MODEL_ID} present at {model_dir}")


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


def _doctor_roundtrip(req: Request) -> dict[str, Any]:
    """Full depth: restore a 1 s 8 kHz synthetic sine to 48 kHz on CPU."""
    started = time.monotonic()
    try:
        model_dir = _model_dir(req)
        numpy = importlib.import_module("numpy")
        count = int(DOCTOR_SECONDS * DOCTOR_INPUT_SR)
        sine = 0.4 * numpy.sin(
            2 * numpy.pi * DOCTOR_SINE_HZ * numpy.arange(count) / DOCTOR_INPUT_SR
        ).astype(numpy.float64)
        model = _load_model(model_dir)
        restored = _restore_audio(model, sine, DOCTOR_INPUT_SR, DOCTOR_INPUT_SR, True, False)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "probe.wav"
            audiopreview.write_wav(out, restored, RATE_HZ)
            props = _measure_wav(out)
        if not props["duration_s"] or int(props["sample_rate_hz"]) != RATE_HZ:
            raise ValueError(f"unexpected restored probe properties: {props}")
    except Exception as exc:  # catch-all: doctor reports the failure cleanly
        elapsed_s = round(time.monotonic() - started, 1)
        return _check("roundtrip", False, f"8 kHz sine roundtrip failed after {elapsed_s} s: {exc}")
    elapsed = time.monotonic() - started
    return _check(
        "roundtrip",
        True,
        f"1 s 8 kHz sine restored to {props['duration_s']} s at {RATE_HZ} Hz in {elapsed:.1f} s",
    )


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Quick: source, model, imports. Full: also restore a 1 s 8 kHz sine on CPU."""
    checks = [_doctor_source(), _doctor_model(req), _doctor_imports()]
    if req.depth == "full":
        checks.append(_doctor_roundtrip(req))
    return {"checks": checks}


runner.main()
