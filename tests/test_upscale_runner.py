"""The upscale runner tested against a stub SDK and a fake ncnn binary zip."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "packages" / "upscale" / "runner.py"
MODEL_ID = "realesrgan-ncnn-vulkan-20220424-ubuntu"
SRC_W = 8
SRC_H = 6
SCALE_2X = 2
SCALE_4X = 4
MIN_FULL_CHECKS = 4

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

FAKE_BIN = """#!/usr/bin/env python3
import os
import sys
from pathlib import Path
from PIL import Image

if os.environ.get("UPSCALE_TEST_FAIL") == "1":
    sys.stderr.write("vkCreateInstance failed: no Vulkan device\\n")
    raise SystemExit(1)

args = sys.argv[1:]
opts = {args[i]: args[i + 1] for i in range(0, len(args), 2)}
log_path = os.environ.get("UPSCALE_TEST_ARGV_LOG")
if log_path:
    Path(log_path).write_text(" ".join(args), encoding="utf-8")

fmt_map = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP"}
scale = int(opts["-s"])
fmt = opts["-f"]
with Image.open(opts["-i"]) as src:
    out = src.resize((src.width * scale, src.height * scale), Image.Resampling.NEAREST)
    if fmt == "jpg" and out.mode != "RGB":
        out = out.convert("RGB")
    out.save(opts["-o"], format=fmt_map[fmt])
"""


# Shape-only torch stand-in: the backend's tensor shape arithmetic runs for real,
# the numbers do not. Real numerics are covered only by a real torch install.
TORCH_STUB = """
import contextlib

__version__ = "2.13.0-stub"
uint8 = "uint8"


def device(name):
    return name


def no_grad():
    return contextlib.nullcontext()


class FakeTensor:
    def __init__(self, shape):
        self.shape = tuple(shape)

    def _numel(self):
        total = 1
        for dim in self.shape:
            total *= dim
        return total

    def reshape(self, *shape):
        if shape == (-1,):
            return FakeTensor((self._numel(),))
        return FakeTensor(shape)

    def permute(self, *dims):
        return FakeTensor(tuple(self.shape[d] for d in dims))

    def float(self):
        return self

    def clamp(self, low, high):
        return self

    def mul(self, value):
        return self

    def to(self, dtype):
        return self

    def __truediv__(self, value):
        return self

    def __getitem__(self, key):
        return FakeTensor(tuple(len(range(*k.indices(d))) for k, d in zip(key, self.shape)))

    def __setitem__(self, key, value):
        return None

    def tolist(self):
        return [(index % 251) + 1 for index in range(self._numel())]


def frombuffer(buffer, dtype):
    return FakeTensor((len(buffer),))


def zeros(*shape):
    return FakeTensor(shape)
"""

SPANDREL_STUB = """
from pathlib import Path


class _Arch:
    def __init__(self, name):
        self.name = name


class _Descriptor:
    scale = 4

    def __init__(self, label):
        # Labels mirror spandrel: "ARCH" or "ARCH+tag1,tag2". Real RealPLKSR
        # checkpoints report architecture PLKSR with a Real tag.
        base, _, tag_str = label.partition("+")
        self.architecture = _Arch(base)
        self.tags = tag_str.split(",") if tag_str else []

    def eval(self):
        return self

    def __call__(self, tile):
        n, c, h, w = tile.shape
        return type(tile)((n, c, h * 4, w * 4))


class ModelLoader:
    def __init__(self, device):
        self.device = device

    def load_from_file(self, path):
        return _Descriptor(Path(path).read_text(encoding="utf-8").strip())
"""

# Runs the runner with torch and spandrel importable as None, i.e. absent.
BLOCK_ML_WRAPPER = """
import runpy
import sys
from pathlib import Path

sys.modules["torch"] = None
sys.modules["spandrel"] = None
script = sys.argv[1]
sys.path.insert(0, str(Path(script).parent))
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
"""

SPANDREL_MODELS = ("span-x4", "realplksr-x4", "hat-x4")
# Arch ids and tags as real spandrel reports them: a genuine RealPLKSR
# checkpoint loads under the PLKSR architecture with a Real tag.
SPANDREL_ARCH = {"span-x4": "SPAN", "realplksr-x4": "PLKSR", "hat-x4": "HAT"}
SPANDREL_TAGS = {"realplksr-x4": ("Real",)}


def _setup_ml_stubs(tmp_path: Path) -> Path:
    ml_dir = tmp_path / "ml"
    ml_dir.mkdir(exist_ok=True)
    (ml_dir / "torch.py").write_text(TORCH_STUB, encoding="utf-8")
    (ml_dir / "spandrel.py").write_text(SPANDREL_STUB, encoding="utf-8")
    return ml_dir


def _write_weights(tmp_path: Path, model: str, arch: str | None = None) -> Path:
    path = tmp_path / "weights" / f"{model}.pth"
    path.parent.mkdir(exist_ok=True)
    if arch is not None:
        label = arch
    else:
        label = SPANDREL_ARCH[model]
        required = SPANDREL_TAGS.get(model, ())
        if required:
            label = f"{label}+{','.join(required)}"
    path.write_text(label, encoding="utf-8")
    return path


def _setup_env(tmp_path: Path, *, nested: bool = True) -> tuple[Path, Path, Path]:
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir(exist_ok=True)
    (stub_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")

    zip_path = tmp_path / "models" / f"{MODEL_ID}.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    prefix = f"{MODEL_ID}/" if nested else ""
    with zipfile.ZipFile(zip_path, "w") as bundle:
        bundle.writestr(f"{prefix}realesrgan-ncnn-vulkan", FAKE_BIN)
        bundle.writestr(f"{prefix}models/realesrgan-x4plus.bin", b"stub")

    piece_dir = tmp_path / "piece"
    piece_dir.mkdir(exist_ok=True)
    img = Image.new("RGB", (SRC_W, SRC_H), (20, 90, 180))
    img.putpixel((0, 0), (240, 220, 40))
    img.save(piece_dir / "sample.png", format="PNG")
    return stub_dir, zip_path, piece_dir


def _invoke_runner(
    stub_dir: Path,
    verb: str,
    request: dict[str, Any],
    tmp_path: Path,
    tag: str,
    extra_env: dict[str, str] | None = None,
    *,
    block_ml: bool = False,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    req_path = tmp_path / f"{tag}-{verb}-req.json"
    res_path = tmp_path / f"{tag}-{verb}-res.json"
    req_path.write_text(json.dumps(request), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(stub_dir), **(extra_env or {})}
    prefix = ["-c", BLOCK_ML_WRAPPER] if block_ml else []
    done = subprocess.run(
        [
            sys.executable,
            *prefix,
            str(RUNNER),
            verb,
            "--input",
            str(req_path),
            "--result",
            str(res_path),
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    payload = json.loads(res_path.read_text(encoding="utf-8")) if res_path.is_file() else {}
    return done, payload


def _base_req(
    verb: str,
    out_dir: Path,
    piece_dir: Path,
    zip_path: Path,
    inputs: dict[str, Any],
    *,
    assets: list[Path] | None = None,
    depth: str = "quick",
) -> dict[str, Any]:
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "upscale.enhance",
        "depth": depth,
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(piece_dir),
        "models": {MODEL_ID: str(zip_path)},
        "assets": [str(p) for p in (assets or [])],
    }


def test_run_4x_verify_and_preview(tmp_path: Path) -> None:
    stub_dir, zip_path, piece_dir = _setup_env(tmp_path, nested=True)
    out_dir = tmp_path / "out"
    inputs = {
        "image": "sample.png",
        "name": "sample-4x",
        "scale": "4",
        "model": "realesrgan-x4plus",
        "format": "png",
    }
    done, res = _invoke_runner(
        stub_dir, "run", _base_req("run", out_dir, piece_dir, zip_path, inputs), tmp_path, "r4"
    )
    assert done.returncode == 0, done.stderr
    asset = res["assets"][0]
    assert asset["file"] == "sample-4x.png"
    assert asset["seed"] == 0
    assert asset["properties"]["width"] == SRC_W * SCALE_4X
    assert asset["properties"]["height"] == SRC_H * SCALE_4X
    assert asset["properties"]["bytes"] > 0
    assert asset["params"]["backend"] == "ncnn"

    out_file = out_dir / "sample-4x.png"
    done_v, res_v = _invoke_runner(
        stub_dir,
        "verify",
        _base_req("verify", out_dir, piece_dir, zip_path, inputs, assets=[out_file]),
        tmp_path,
        "v4",
    )
    assert done_v.returncode == 0, done_v.stderr
    assert res_v["assets"][0]["passed"] is True

    done_p, res_p = _invoke_runner(
        stub_dir,
        "preview",
        _base_req("preview", out_dir, piece_dir, zip_path, inputs, assets=[out_file]),
        tmp_path,
        "p4",
    )
    assert done_p.returncode == 0, done_p.stderr
    preview_file = out_dir / res_p["assets"][0]["preview"]
    preview_data = json.loads(preview_file.read_text(encoding="utf-8"))
    assert preview_data["kind"] == "image"
    assert preview_data["seed"] == 0
    assert preview_data["prompt"] == "upscale 4x (realesrgan-x4plus) of sample"
    assert preview_data["width"] == SRC_W * SCALE_4X
    assert preview_data["height"] == SRC_H * SCALE_4X


def test_run_2x_x4plus_uses_4x_then_lanczos_downscale(tmp_path: Path) -> None:
    stub_dir, zip_path, piece_dir = _setup_env(tmp_path, nested=False)
    out_dir = tmp_path / "out"
    argv_log = tmp_path / "argv.txt"
    inputs = {
        "image": "sample.png",
        "name": "sample-2x-jpg",
        "scale": "2",
        "model": "realesrgan-x4plus",
        "format": "jpg",
    }
    done, res = _invoke_runner(
        stub_dir,
        "run",
        _base_req("run", out_dir, piece_dir, zip_path, inputs),
        tmp_path,
        "r2l",
        extra_env={"UPSCALE_TEST_ARGV_LOG": str(argv_log)},
    )
    assert done.returncode == 0, done.stderr
    assert "-s 4" in argv_log.read_text(encoding="utf-8")
    assert res["assets"][0]["file"] == "sample-2x-jpg.jpg"
    assert res["assets"][0]["properties"]["width"] == SRC_W * SCALE_2X
    assert res["assets"][0]["properties"]["height"] == SRC_H * SCALE_2X

    out_file = out_dir / "sample-2x-jpg.jpg"
    _, res_v = _invoke_runner(
        stub_dir,
        "verify",
        _base_req("verify", out_dir, piece_dir, zip_path, inputs, assets=[out_file]),
        tmp_path,
        "v2l",
    )
    assert res_v["assets"][0]["passed"] is True


def test_run_2x_animevideov3_uses_native_2x(tmp_path: Path) -> None:
    stub_dir, zip_path, piece_dir = _setup_env(tmp_path, nested=True)
    out_dir = tmp_path / "out"
    argv_log = tmp_path / "argv.txt"
    inputs = {
        "image": "sample.png",
        "name": "sample-2x-native",
        "scale": "2",
        "model": "realesr-animevideov3",
        "format": "webp",
    }
    done, res = _invoke_runner(
        stub_dir,
        "run",
        _base_req("run", out_dir, piece_dir, zip_path, inputs),
        tmp_path,
        "r2n",
        extra_env={"UPSCALE_TEST_ARGV_LOG": str(argv_log)},
    )
    assert done.returncode == 0, done.stderr
    assert "-s 2" in argv_log.read_text(encoding="utf-8")
    assert res["assets"][0]["properties"]["width"] == SRC_W * SCALE_2X
    assert res["assets"][0]["properties"]["height"] == SRC_H * SCALE_2X


def test_doctor_quick_and_full_reports_vulkan_status(tmp_path: Path) -> None:
    stub_dir, zip_path, piece_dir = _setup_env(tmp_path, nested=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    done_ok, res_ok = _invoke_runner(
        stub_dir,
        "doctor",
        _base_req("doctor", out_dir, piece_dir, zip_path, {}, depth="full"),
        tmp_path,
        "doc_ok",
    )
    assert done_ok.returncode == 0, done_ok.stderr
    checks_ok = {item["name"]: item for item in res_ok["checks"]}
    assert len(checks_ok) >= MIN_FULL_CHECKS
    assert checks_ok["binary"]["ok"] is True
    assert checks_ok["imports"]["ok"] is True
    assert checks_ok["vulkan"]["ok"] is True

    _, res_fail = _invoke_runner(
        stub_dir,
        "doctor",
        _base_req("doctor", out_dir, piece_dir, zip_path, {}, depth="full"),
        tmp_path,
        "doc_fail",
        extra_env={"UPSCALE_TEST_FAIL": "1"},
    )
    checks_fail = {item["name"]: item for item in res_fail["checks"]}
    assert checks_fail["vulkan"]["ok"] is False
    assert "Vulkan" in checks_fail["vulkan"]["detail"]


def _spandrel_request(
    tmp_path: Path, model: str, scale: str, *, arch: str | None = None
) -> tuple[Path, Path, dict[str, Any], dict[str, str]]:
    stub_dir, zip_path, piece_dir = _setup_env(tmp_path, nested=True)
    weights = _write_weights(tmp_path, model, arch)
    out_dir = tmp_path / "out"
    inputs = {
        "image": "sample.png",
        "name": f"sample-{model}-{scale}x",
        "scale": scale,
        "model": model,
        "format": "png",
    }
    request = _base_req("run", out_dir, piece_dir, zip_path, inputs)
    request["models"] = {MODEL_ID: str(zip_path), model: str(weights)}
    return (
        stub_dir,
        out_dir,
        request,
        {"PYTHONPATH": f"{stub_dir}{os.pathsep}{_setup_ml_stubs(tmp_path)}"},
    )


@pytest.mark.parametrize("model", SPANDREL_MODELS)
def test_spandrel_4x_dims_backend_and_verify(tmp_path: Path, model: str) -> None:
    stub_dir, out_dir, request, env = _spandrel_request(tmp_path, model, "4")
    done, res = _invoke_runner(stub_dir, "run", request, tmp_path, f"sp4-{model}", env)
    assert done.returncode == 0, done.stderr
    asset = res["assets"][0]
    assert asset["params"]["backend"] == "spandrel"
    assert asset["params"]["model"] == model
    assert asset["properties"]["width"] == SRC_W * SCALE_4X
    assert asset["properties"]["height"] == SRC_H * SCALE_4X

    out_file = out_dir / asset["file"]
    verify_req = dict(request, verb="verify", assets=[str(out_file)])
    done_v, res_v = _invoke_runner(stub_dir, "verify", verify_req, tmp_path, f"spv4-{model}", env)
    assert done_v.returncode == 0, done_v.stderr
    assert res_v["assets"][0]["passed"] is True
    assert res_v["assets"][0]["metrics"]["non_blank"] is True
    assert res_v["assets"][0]["metrics"]["format"] == "PNG"
    assert asset["mime"] == "image/png"


def test_spandrel_2x_downscales_to_exact_dimensions(tmp_path: Path) -> None:
    stub_dir, _out_dir, request, env = _spandrel_request(tmp_path, "span-x4", "2")
    done, res = _invoke_runner(stub_dir, "run", request, tmp_path, "sp2", env)
    assert done.returncode == 0, done.stderr
    assert res["assets"][0]["params"]["backend"] == "spandrel"
    assert res["assets"][0]["properties"]["width"] == SRC_W * SCALE_2X
    assert res["assets"][0]["properties"]["height"] == SRC_H * SCALE_2X


def test_spandrel_wrong_architecture_fails_with_reason(tmp_path: Path) -> None:
    stub_dir, _out_dir, request, env = _spandrel_request(tmp_path, "span-x4", "4", arch="HAT")
    done, _res = _invoke_runner(stub_dir, "run", request, tmp_path, "spbad", env)
    assert done.returncode != 0
    assert "expected span-x4 (SPAN) weights, spandrel found HAT" in done.stderr


def test_spandrel_realplksr_rejects_plain_plksr_without_real_tag(tmp_path: Path) -> None:
    stub_dir, _out_dir, request, env = _spandrel_request(tmp_path, "realplksr-x4", "4")
    weights = Path(request["models"]["realplksr-x4"])
    weights.write_text("PLKSR", encoding="utf-8")
    done, _res = _invoke_runner(stub_dir, "run", request, tmp_path, "noreal", env)
    assert done.returncode != 0
    assert "expected realplksr-x4 weights with tag 'Real'" in done.stderr


def test_spandrel_model_without_weights_fails_with_reason(tmp_path: Path) -> None:
    stub_dir, _out_dir, request, env = _spandrel_request(tmp_path, "hat-x4", "4")
    del request["models"]["hat-x4"]
    done, _res = _invoke_runner(stub_dir, "run", request, tmp_path, "spnow", env)
    assert done.returncode != 0
    assert "hat-x4: weights not in request" in done.stderr


def test_without_torch_spandrel_model_fails_but_ncnn_model_still_runs(tmp_path: Path) -> None:
    stub_dir, _out_dir, request, env = _spandrel_request(tmp_path, "span-x4", "4")
    done_sp, _ = _invoke_runner(stub_dir, "run", request, tmp_path, "nosp", env, block_ml=True)
    assert done_sp.returncode != 0
    assert "torch" in done_sp.stderr

    ncnn_req = _base_req(
        "run",
        tmp_path / "out",
        tmp_path / "piece",
        tmp_path / "models" / f"{MODEL_ID}.zip",
        {
            "image": "sample.png",
            "name": "fallback-4x",
            "scale": "4",
            "model": "realesrgan-x4plus",
            "format": "png",
        },
    )
    done_nc, res_nc = _invoke_runner(stub_dir, "run", ncnn_req, tmp_path, "nonc", block_ml=True)
    assert done_nc.returncode == 0, done_nc.stderr
    assert res_nc["assets"][0]["params"]["backend"] == "ncnn"


def test_doctor_path_reports_active_backend_and_reason(tmp_path: Path) -> None:
    stub_dir, zip_path, piece_dir = _setup_env(tmp_path, nested=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    ml_env = {"PYTHONPATH": f"{stub_dir}{os.pathsep}{_setup_ml_stubs(tmp_path)}"}
    request = _base_req("doctor", out_dir, piece_dir, zip_path, {})

    _, res_on = _invoke_runner(stub_dir, "doctor", request, tmp_path, "path-on", ml_env)
    path_on = {item["name"]: item for item in res_on["checks"]}["path"]
    assert path_on["ok"] is True
    assert path_on["detail"].startswith("spandrel (torch ")

    _, res_off = _invoke_runner(stub_dir, "doctor", request, tmp_path, "path-off", block_ml=True)
    path_off = {item["name"]: item for item in res_off["checks"]}["path"]
    assert path_off["ok"] is True
    assert path_off["detail"] == "ncnn (spandrel unavailable: torch not installed)"
