"""The audio-separator API and runner verbs tested with stubbed Separator (no DL)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "audio-separator"
RUNNER = PACKAGE / "runner.py"
AUDIO_SCHEMA = json.loads((ROOT / "schemas" / "preview" / "audio.schema.json").read_text())
RATE = 44100
DURATION_S = 1.0
DURATION_TOL_S = 0.25
WAVEFORM_BINS = 1200
SUMMARY_MAX = 160
STEMS_2 = 2
STEMS_4 = 4
STEMS_6 = 6

STUB_SDK = """
import json
import sys
from pathlib import Path


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]
        self._models = {str(k): Path(str(v)) for k, v in (data.get("models") or {}).items()}

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))

    def model_path(self, model_id):
        return self._models[model_id]


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function
        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[i]: rest[i + 1] for i in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

STUB_SEPARATOR_MOD = """
import os
import shutil
import subprocess
from pathlib import Path

__version__ = "0.49.1-stub"


def _ffmpeg_exe():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


class Separator:
    def __init__(self, model_file_dir=".", output_dir=".", output_format="WAV"):
        self.model_file_dir = Path(model_file_dir)
        self.output_dir = Path(output_dir)
        self.output_format = str(output_format).lower()
        self.loaded_model = None

    def download_file_if_not_exists(self, *args, **kwargs):
        raise AssertionError("real download_file_if_not_exists must never run")

    def load_model(self, model_filename):
        self.loaded_model = model_filename
        target = self.model_file_dir / model_filename
        if os.environ.get("STUB_SEP_TRY_DOWNLOAD") == "1":
            self.download_file_if_not_exists("https://example.invalid/unpinned.ckpt", str(target))
        if not target.is_file():
            raise FileNotFoundError(f"staged model missing: {target}")

    def separate(self, audio_path, output_names=None):
        names = list((output_names or {}).values())
        if os.environ.get("STUB_SEP_BAD_COUNT") == "1":
            names = names[:1]
        outputs = []
        for idx, base in enumerate(names):
            out = self.output_dir / f"{base}.{self.output_format}"
            if self.output_format == "flac":
                subprocess.run(
                    [_ffmpeg_exe(), "-nostdin", "-hide_banner", "-y", "-i", audio_path, str(out)],
                    check=True,
                    capture_output=True,
                )
            else:
                shutil.copy2(audio_path, out)
            outputs.append(out.name if idx % 2 == 0 else str(out))
        return outputs
"""

SUBPROCESS_BOOTSTRAP = """
import dataclasses
import hashlib
import json
import runpy
import sys
from pathlib import Path

pkg = Path(sys.argv[1])
verb = sys.argv[2]
req_path = sys.argv[3]
res_path = sys.argv[4]
sys.path.insert(0, str(pkg))
import models

if __import__("os").environ.get("STUB_PATCH_SPECS") == "1":
    data = json.loads(Path(req_path).read_text())
    model_map = data.get("models") or {}
    patched = {}
    for key, spec in models.MODELS.items():
        new_files = []
        for fs in spec.files:
            p = Path(model_map[fs.model_id])
            if __import__("os").environ.get("STUB_SKIP_TAMPER_ID") == fs.model_id:
                new_files.append(fs)
            elif p.is_file():
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
                new_files.append(dataclasses.replace(fs, bytes=p.stat().st_size, sha256=digest))
            else:
                new_files.append(fs)
        patched[key] = dataclasses.replace(spec, files=tuple(new_files))
    models.MODELS.clear()
    models.MODELS.update(patched)

sys.argv = [str(pkg / "runner.py"), verb, "--input", req_path, "--result", res_path]
runpy.run_path(str(pkg / "runner.py"), run_name="__main__")
"""


def _load_models() -> Any:
    spec = importlib.util.spec_from_file_location("audio_sep_models_test", PACKAGE / "models.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_mix(path: Path, seconds: float = DURATION_S, amplitude: float = 0.4) -> None:
    count = int(RATE * seconds)
    frames = bytearray()
    for i in range(count):
        t = i / RATE
        left = amplitude * math.sin(2.0 * math.pi * 220.0 * t)
        right = amplitude * math.sin(2.0 * math.pi * 330.0 * t)
        frames.extend(struct.pack("<hh", round(left * 32767), round(right * 32767)))
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(bytes(frames))


def _write_fake_models(root: Path, models_mod: Any) -> tuple[dict[str, str], dict[str, Any]]:
    """Create tiny deterministic fixture files matching patched ModelSpecs."""
    root.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    patched: dict[str, Any] = {}
    for key, spec in models_mod.MODELS.items():
        new_files = []
        for fs in spec.files:
            file_path = root / fs.model_id / fs.filename
            file_path.parent.mkdir(parents=True, exist_ok=True)
            payload = f"fixture:{fs.model_id}:{fs.filename}\n".encode()
            file_path.write_bytes(payload)
            paths[fs.model_id] = str(file_path)
            digest = hashlib.sha256(payload).hexdigest()
            new_files.append(
                models_mod.ModelFileSpec(
                    model_id=fs.model_id,
                    filename=fs.filename,
                    bytes=len(payload),
                    sha256=digest,
                    license=fs.license,
                )
            )
        patched[key] = models_mod.ModelSpec(
            key=spec.key,
            stems=spec.stems,
            stem_names=spec.stem_names,
            primary_filename=spec.primary_filename,
            files=tuple(new_files),
            license=spec.license,
        )
    return paths, patched


def _make_stub_env(tmp_path: Path) -> Path:
    stub = tmp_path / "stub"
    stub.mkdir(exist_ok=True)
    (stub / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    facet_lib = stub / "facet_lib"
    facet_lib.mkdir(exist_ok=True)
    (facet_lib / "__init__.py").write_text("", encoding="utf-8")
    (facet_lib / "audiopreview.py").write_text(
        (ROOT / "lib" / "audiopreview.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    sep_pkg = stub / "audio_separator"
    sep_pkg.mkdir(exist_ok=True)
    (sep_pkg / "__init__.py").write_text('__version__ = "0.49.1-stub"\n', encoding="utf-8")
    (sep_pkg / "separator.py").write_text(STUB_SEPARATOR_MOD, encoding="utf-8")
    (stub / "torch.py").write_text('__version__ = "2.13.0-stub"\n', encoding="utf-8")
    (stub / "soundfile.py").write_text(
        """
import struct, wave
import numpy as np
__version__ = "0.13.1-stub"
def read(path, dtype="float64"):
    try:
        with wave.open(str(path), "rb") as w:
            ch, rate, frames = w.getnchannels(), w.getframerate(), w.readframes(w.getnframes())
    except wave.Error as exc:
        raise RuntimeError(str(exc)) from exc
    vals = struct.unpack(f"<{len(frames) // 2}h", frames) if frames else ()
    arr = np.asarray(vals, dtype=np.float64) / 32768.0
    return (arr.reshape(-1, ch) if ch > 1 else arr), rate
def write(path, data, rate, subtype="PCM_16"):
    arr = np.clip(np.asarray(data, dtype=np.float64), -1.0, 1.0)
    ch = 1 if arr.ndim == 1 else int(arr.shape[1])
    pcm = np.rint(arr.reshape(-1) * 32767.0).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(int(rate)); w.writeframes(pcm)
""",
        encoding="utf-8",
    )
    (stub / "pyloudnorm.py").write_text(
        """
import math
import numpy as np
__version__ = "0.2.0-stub"
class Meter:
    def __init__(self, rate): self.rate = rate
    def integrated_loudness(self, data):
        rms = float(np.sqrt(np.mean(np.square(data)))) if len(data) else 0.0
        return float("-inf") if rms <= 1e-6 else 20.0 * math.log10(rms) - 0.691
""",
        encoding="utf-8",
    )
    return stub


def _run_verb(
    tmp_path: Path,
    stub: Path,
    request: dict[str, Any],
    tag: str,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    req_path = tmp_path / f"{tag}-req.json"
    res_path = tmp_path / f"{tag}-res.json"
    req_path.write_text(json.dumps(request), encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": str(stub),
        "STUB_PATCH_SPECS": "1",
    }
    if extra_env:
        env.update(extra_env)
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            SUBPROCESS_BOOTSTRAP,
            str(PACKAGE),
            str(request["verb"]),
            str(req_path),
            str(res_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(res_path.read_text(encoding="utf-8"))


def _base_req(
    out: Path, model_map: dict[str, str], audio: Path, name: str, **inputs: Any
) -> dict[str, Any]:
    return {
        "protocol": 1,
        "verb": "run",
        "capability": "audio-separator.separate",
        "depth": "quick",
        "inputs": {"audio": str(audio), "name": name, **inputs},
        "out_dir": str(out),
        "piece_dir": str(out),
        "models": model_map,
        "assets": [],
    }


def test_api_verify_rejects_missing_tampered_and_unpinned_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models_mod = _load_models()
    model_map, patched = _write_fake_models(tmp_path / "models", models_mod)
    monkeypatch.setattr(models_mod, "MODELS", patched)
    spec = patched["bs-roformer"]

    verified = models_mod.verify_model_files(spec, lambda mid: Path(model_map[mid]))
    assert set(verified) == {fs.filename for fs in spec.files}

    # Unpinned model rejected
    with pytest.raises(models_mod.ModelVerificationError, match="unpinned"):
        models_mod.resolve_model(2, "mystery-model")
    # Stem count mismatch rejected
    with pytest.raises(ValueError, match="cannot satisfy"):
        models_mod.resolve_model(4, "bs-roformer")

    # Tampered SHA-256 (same byte size) rejected
    ckpt = Path(model_map["bs-ckpt"])
    original = ckpt.read_bytes()
    tampered = bytes([original[0] ^ 0xFF]) + original[1:]
    assert len(tampered) == len(original)
    ckpt.write_bytes(tampered)
    with pytest.raises(models_mod.ModelVerificationError, match="sha256 mismatch"):
        models_mod.verify_model_files(spec, lambda mid: Path(model_map[mid]))

    # Wrong size rejected
    ckpt.write_bytes(original + b"x")
    with pytest.raises(models_mod.ModelVerificationError, match="size mismatch"):
        models_mod.verify_model_files(spec, lambda mid: Path(model_map[mid]))

    # Missing file rejected
    ckpt.unlink()
    with pytest.raises(models_mod.ModelVerificationError, match="missing"):
        models_mod.verify_model_files(spec, lambda mid: Path(model_map[mid]))


def test_api_blocks_silent_downloads_and_bad_stem_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models_mod = _load_models()
    model_map, patched = _write_fake_models(tmp_path / "models", models_mod)
    monkeypatch.setattr(models_mod, "MODELS", patched)
    mix = tmp_path / "mix.wav"
    _write_mix(mix)

    class DownloadingSeparator:
        def __init__(self, model_file_dir: str, output_dir: str, output_format: str) -> None:
            self.model_file_dir = Path(model_file_dir)

        def download_file_if_not_exists(self, url: str, dest: str) -> None:
            raise AssertionError("original download method should be blocked")

        def load_model(self, model_filename: str) -> None:
            self.download_file_if_not_exists("https://example.invalid/x.ckpt", model_filename)

        def separate(self, audio_path: str, output_names: dict[str, str]) -> list[str]:
            return []

    with pytest.raises(models_mod.ModelVerificationError, match="silent download blocked"):
        models_mod.separate_stems(
            mix,
            tmp_path / "out-dl",
            "demo",
            lambda mid: Path(model_map[mid]),
            stems=2,
            model="bs-roformer",
            options=models_mod.SeparationOptions(separator_cls=DownloadingSeparator),
        )

    class BadCountSeparator:
        def __init__(self, model_file_dir: str, output_dir: str, output_format: str) -> None:
            self.output_dir = Path(output_dir)

        def load_model(self, model_filename: str) -> None:
            return None

        def separate(self, audio_path: str, output_names: dict[str, str]) -> list[str]:
            only = self.output_dir / "only.wav"
            only.write_bytes(mix.read_bytes())
            return [only.name]

    with pytest.raises(models_mod.ModelVerificationError, match="expected 2"):
        models_mod.separate_stems(
            mix,
            tmp_path / "out-bad",
            "demo",
            lambda mid: Path(model_map[mid]),
            stems=2,
            model="bs-roformer",
            options=models_mod.SeparationOptions(separator_cls=BadCountSeparator),
        )


@pytest.mark.parametrize(
    ("stems", "model", "expected_names"),
    [
        ("2", "bs-roformer", ["vocals", "instrumental"]),
        ("2", "mel-band-roformer", ["vocals", "instrumental"]),
        ("4", "htdemucs", ["drums", "bass", "other", "vocals"]),
        ("6", "htdemucs-6s", ["drums", "bass", "other", "vocals", "guitar", "piano"]),
    ],
)
def test_runner_run_and_verify_for_all_models(
    tmp_path: Path, stems: str, model: str, expected_names: list[str]
) -> None:
    models_mod = _load_models()
    model_map, _patched = _write_fake_models(tmp_path / "models", models_mod)
    stub = _make_stub_env(tmp_path)
    mix = tmp_path / "mix.wav"
    _write_mix(mix)
    out = tmp_path / "out"
    out.mkdir()
    req = _base_req(out, model_map, mix, "song", stems=stems, model=model)
    result = _run_verb(tmp_path, stub, req, f"run-{model}")
    assets = result["assets"]
    assert len(assets) == len(expected_names)
    assert [a["file"] for a in assets] == [f"song-{s}.wav" for s in expected_names]
    for asset in assets:
        assert asset["kind"] == "audio"
        assert asset["mime"] == "audio/wav"
        assert asset["properties"]["license"] == "MIT"
        assert asset["params"]["license"] == "MIT"
        assert (out / asset["file"]).is_file()

    verify_res = _run_verb(
        tmp_path,
        stub,
        {**req, "verb": "verify", "assets": [str(out / a["file"]) for a in assets]},
        f"verify-{model}",
    )
    verdicts = verify_res["assets"]
    assert len(verdicts) == len(expected_names)
    assert all(v["passed"] is True and v["metrics"]["license"] == "MIT" for v in verdicts)


def test_runner_flac_output_and_preview_schema(tmp_path: Path) -> None:
    models_mod = _load_models()
    model_map, _patched = _write_fake_models(tmp_path / "models", models_mod)
    stub = _make_stub_env(tmp_path)
    mix = tmp_path / "mix.wav"
    _write_mix(mix)
    out = tmp_path / "out"
    out.mkdir()
    req = _base_req(out, model_map, mix, "track", stems="2", **{"output-format": "flac"})
    run_res = _run_verb(tmp_path, stub, req, "run-flac")
    files = [str(out / a["file"]) for a in run_res["assets"]]
    assert [Path(f).name for f in files] == ["track-vocals.flac", "track-instrumental.flac"]
    assert all(
        a["mime"] == "audio/flac" and a["properties"]["license"] == "MIT" for a in run_res["assets"]
    )

    prev_res = _run_verb(
        tmp_path, stub, {**req, "verb": "preview", "assets": files}, "preview-flac"
    )
    for entry in prev_res["assets"]:
        preview = json.loads((out / entry["preview"]).read_text(encoding="utf-8"))
        for key in AUDIO_SCHEMA["required"]:
            assert key in preview
        assert preview["kind"] == "audio"
        assert len(preview["summary"]) <= SUMMARY_MAX
        assert preview["waveform"]["bins"] == WAVEFORM_BINS


def test_verify_rejects_bad_count_drift_and_all_silent_stems(tmp_path: Path) -> None:
    models_mod = _load_models()
    model_map, _patched = _write_fake_models(tmp_path / "models", models_mod)
    stub = _make_stub_env(tmp_path)
    mix = tmp_path / "mix.wav"
    _write_mix(mix, seconds=1.0, amplitude=0.4)
    out = tmp_path / "out"
    out.mkdir()
    req = _base_req(out, model_map, mix, "song", stems="2", model="bs-roformer")

    # Wrong count (1 instead of 2)
    one = out / "song-vocals.wav"
    _write_mix(one, seconds=1.0, amplitude=0.3)
    bad_count = _run_verb(
        tmp_path, stub, {**req, "verb": "verify", "assets": [str(one)]}, "v-count"
    )
    assert bad_count["assets"][0]["passed"] is False
    assert "expected 2 stems" in bad_count["assets"][0]["metrics"]["error"]

    # Zero stems
    no_stems = _run_verb(tmp_path, stub, {**req, "verb": "verify", "assets": []}, "v-zero")
    assert no_stems["assets"][0]["passed"] is False

    # Duration drift
    two = out / "song-instrumental.wav"
    _write_mix(two, seconds=0.4, amplitude=0.3)
    bad_dur = _run_verb(
        tmp_path, stub, {**req, "verb": "verify", "assets": [str(one), str(two)]}, "v-dur"
    )
    assert bad_dur["assets"][0]["passed"] is True
    assert bad_dur["assets"][1]["passed"] is False
    assert "duration drifted" in bad_dur["assets"][1]["metrics"]["error"]

    # One silent stem allowed on non-silent mix when another stem has signal
    _write_mix(two, seconds=1.0, amplitude=0.0)
    one_quiet = _run_verb(
        tmp_path, stub, {**req, "verb": "verify", "assets": [str(one), str(two)]}, "v-one-quiet"
    )
    assert all(v["passed"] is True for v in one_quiet["assets"])

    # All stems silent rejected on non-silent source
    _write_mix(one, seconds=1.0, amplitude=0.0)
    all_silent = _run_verb(
        tmp_path, stub, {**req, "verb": "verify", "assets": [str(one), str(two)]}, "v-all-silent"
    )
    assert all(v["passed"] is False for v in all_silent["assets"])
    assert "silent" in all_silent["assets"][0]["metrics"]["error"]


def test_doctor_quick_hashes_and_full_roundtrip(tmp_path: Path) -> None:
    models_mod = _load_models()
    model_map, _patched = _write_fake_models(tmp_path / "models", models_mod)
    stub = _make_stub_env(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    req = _base_req(out, model_map, tmp_path / "mix.wav", "probe")

    quick = _run_verb(tmp_path, stub, {**req, "verb": "doctor", "depth": "quick"}, "doc-quick")
    checks = {c["name"]: c for c in quick["checks"]}
    assert checks["specs"]["ok"] is True
    assert checks["models"]["ok"] is True
    assert checks["imports"]["ok"] is True

    # Tampered model fails quick doctor hash verification
    ckpt = Path(model_map["bs-ckpt"])
    ckpt.write_bytes(b"corrupted")
    bad_doc = _run_verb(
        tmp_path,
        stub,
        {**req, "verb": "doctor", "depth": "quick"},
        "doc-tampered",
        {"STUB_SKIP_TAMPER_ID": "bs-ckpt"},
    )
    bad_checks = {c["name"]: c for c in bad_doc["checks"]}
    assert bad_checks["models"]["ok"] is False
    assert "bs-ckpt" in bad_checks["models"]["detail"]

    # Full depth roundtrip on valid models
    model_map2, _patched2 = _write_fake_models(tmp_path / "models-full", models_mod)
    full = _run_verb(
        tmp_path,
        stub,
        {
            **_base_req(out, model_map2, tmp_path / "mix.wav", "probe"),
            "verb": "doctor",
            "depth": "full",
        },
        "doc-full",
    )
    full_checks = {c["name"]: c for c in full["checks"]}
    assert full_checks["roundtrip"]["ok"] is True


def _run_verb_raw(
    tmp_path: Path,
    stub: Path,
    request: dict[str, Any],
    tag: str,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    req_path = tmp_path / f"{tag}-req.json"
    res_path = tmp_path / f"{tag}-res.json"
    req_path.write_text(json.dumps(request), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(stub), "STUB_PATCH_SPECS": "1"}
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [
            sys.executable,
            "-c",
            SUBPROCESS_BOOTSTRAP,
            str(PACKAGE),
            str(request["verb"]),
            str(req_path),
            str(res_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("first_name", ["song_(No Vocals)_bs.wav", "song_backing.wav"])
def test_api_two_pass_stem_matching_and_no_vocals_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first_name: str
) -> None:
    models_mod = _load_models()
    model_map, patched = _write_fake_models(tmp_path / "models", models_mod)
    monkeypatch.setattr(models_mod, "MODELS", patched)
    mix = tmp_path / "mix.wav"
    _write_mix(mix)

    class UnorderedSeparator:
        def __init__(self, model_file_dir: str, output_dir: str, output_format: str) -> None:
            self.output_dir = Path(output_dir)

        def load_model(self, model_filename: str) -> None:
            return None

        def separate(self, audio_path: str, output_names: dict[str, str]) -> list[str]:
            inst = self.output_dir / first_name
            vox = self.output_dir / "song_(Vocals)_bs.wav"
            inst.write_bytes(b"INST")
            vox.write_bytes(b"VOX")
            return [inst.name, vox.name]

    emitted = models_mod.separate_stems(
        mix,
        tmp_path / f"out-{first_name}",
        "song",
        lambda mid: Path(model_map[mid]),
        stems=2,
        model="bs-roformer",
        options=models_mod.SeparationOptions(separator_cls=UnorderedSeparator),
    )
    assert [p.name for p in emitted] == ["song-vocals.wav", "song-instrumental.wav"]
    assert emitted[0].read_bytes() == b"VOX"
    assert emitted[1].read_bytes() == b"INST"


def test_api_block_downloads_restores_descriptors_and_inheritance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models_mod = _load_models()
    model_map, patched = _write_fake_models(tmp_path / "models", models_mod)
    monkeypatch.setattr(models_mod, "MODELS", patched)
    mix = tmp_path / "mix.wav"
    _write_mix(mix)

    class BaseSep:
        def download_file_if_not_exists(self, url: str, dest: str) -> str:
            return "base"

    class SubSep(BaseSep):
        def __init__(self, model_file_dir: str, output_dir: str, output_format: str) -> None:
            self.output_dir = Path(output_dir)

        def load_model(self, model_filename: str) -> None:
            self.download_file_if_not_exists("https://example.invalid/x.ckpt", model_filename)

        def separate(self, audio_path: str, output_names: dict[str, str]) -> list[str]:
            return []

    class StaticSep:
        def __init__(self, model_file_dir: str, output_dir: str, output_format: str) -> None:
            self.output_dir = Path(output_dir)

        @staticmethod
        def download_file_if_not_exists(url: str, dest: str) -> str:
            return "static"

        def load_model(self, model_filename: str) -> None:
            StaticSep.download_file_if_not_exists("https://example.invalid/x.ckpt", model_filename)

        def separate(self, audio_path: str, output_names: dict[str, str]) -> list[str]:
            return []

    for cls in (SubSep, StaticSep):
        with pytest.raises(models_mod.ModelVerificationError, match="silent download blocked"):
            models_mod.separate_stems(
                mix,
                tmp_path / f"out-{cls.__name__}",
                "demo",
                lambda mid: Path(model_map[mid]),
                stems=2,
                model="bs-roformer",
                options=models_mod.SeparationOptions(separator_cls=cls),
            )

    assert "download_file_if_not_exists" not in SubSep.__dict__
    assert isinstance(StaticSep.__dict__["download_file_if_not_exists"], staticmethod)


def test_runner_fails_on_download_or_bad_count_and_verify_catches_invalid_stems(
    tmp_path: Path,
) -> None:
    models_mod = _load_models()
    model_map, _patched = _write_fake_models(tmp_path / "models", models_mod)
    stub = _make_stub_env(tmp_path)
    mix = tmp_path / "mix.wav"
    _write_mix(mix)
    out = tmp_path / "out"
    out.mkdir()
    req = _base_req(out, model_map, mix, "song", stems="2", model="bs-roformer")

    dl_fail = _run_verb_raw(tmp_path, stub, req, "run-dl", {"STUB_SEP_TRY_DOWNLOAD": "1"})
    assert dl_fail.returncode != 0
    assert "silent download blocked" in dl_fail.stderr

    count_fail = _run_verb_raw(tmp_path, stub, req, "run-cnt", {"STUB_SEP_BAD_COUNT": "1"})
    assert count_fail.returncode != 0
    assert "expected 2" in count_fail.stderr

    empty_stem = out / "song-vocals.wav"
    _write_mix(empty_stem, seconds=0.0, amplitude=0.0)
    corrupt_stem = out / "song-instrumental.wav"
    corrupt_stem.write_bytes(b"not a wav file")
    invalid = _run_verb(
        tmp_path,
        stub,
        {**req, "verb": "verify", "assets": [str(empty_stem), str(corrupt_stem)]},
        "v-invalid",
    )
    assert invalid["assets"][0]["passed"] is False
    assert "empty" in invalid["assets"][0]["metrics"]["error"]
    assert invalid["assets"][1]["passed"] is False
    assert "cannot parse" in invalid["assets"][1]["metrics"]["error"]
