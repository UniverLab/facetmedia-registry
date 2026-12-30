"""The upscale enhance runner against a stubbed ComfyUI server.

A fake ``facet_lib.comfyclient`` (the real registry client with its server
calls stubbed) drives ``seedvr2_backend`` end to end: run, verify, preview,
the 3072 cap record, reflection padding, the AMD rejection, and fail-closed
doctor checks. The fake server answers every upload with a generated PNG at
the submitted padded size, so the runner's resize, pad, submit and crop
logic runs for real. The Spandrel CPU path keeps its torch/spandrel stubs.

All stubbing is file-scoped fixtures: nothing stays in ``sys.modules`` of
this process (the runner runs in a subprocess), and the fake client only
ever lives on that subprocess's ``PYTHONPATH``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "packages" / "upscale" / "runner.py"
PACKAGE = ROOT / "packages" / "upscale"
LIB = ROOT / "lib"
SRC_W = 8
SRC_H = 6
SCALE_2X = 2
SCALE_4X = 4
SERVER_REV12 = "2f8943324e1e"
FAKE_PROMPT_ID = "prompt-1"
MIN_QUICK_CHECKS = 6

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

FAKE_COMFYCLIENT = """
\"\"\"The real registry client with only the server round trip stubbed.\"\"\"

import io
import json
import os
from pathlib import Path

from comfyclient import (
    check,
    checkout,
    check_models,
    doctor_checkout,
    doctor_gpu,
    doctor_gpu_free,
    doctor_licenses,
    doctor_models,
    doctor_server,
    fill,
    flow,
    images,
    link_models,
    manifest,
    model_files,
    tool,
    values,
)
from PIL import Image


def _state_dir():
    return Path(os.environ["UPSCALE_TEST_STATE"])


def upload(path):
    dest = _state_dir() / "uploaded.png"
    dest.write_bytes(Path(path).read_bytes())
    return "uploaded.png"


def submit(graph):
    (_state_dir() / "graph.json").write_text(json.dumps(graph))
    (_state_dir() / "submitted.txt").write_text("yes")
    return "prompt-1"


def history(prompt_id, timeout_s=900.0):
    assert prompt_id == "prompt-1"
    return {
        "status": {"status_str": "success"},
        "outputs": {
            "save": {
                "images": [
                    {
                        "filename": "seedvr2_00001_.png",
                        "subfolder": "",
                        "type": "output",
                    }
                ]
            }
        },
    }


def get_bytes(path, timeout=60.0):
    graph = json.loads((_state_dir() / "graph.json").read_text())
    width = int(graph["sized"]["inputs"]["width"])
    height = int(graph["sized"]["inputs"]["height"])
    img = Image.new("RGB", (width, height), (30, 100, 170))
    img.putpixel((0, 0), (230, 210, 40))
    img.putpixel((width - 1, height - 1), (10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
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
        # checkpoints load under the PLKSR architecture with a Real tag.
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
# Arch ids and tags as real spandrel reports: a genuine RealPLKSR
# checkpoint loads under the PLKSR architecture with a Real tag.
SPANDREL_ARCH = {"span-x4": "SPAN", "realplksr-x4": "PLKSR", "hat-x4": "HAT"}
SPANDREL_TAGS = {"realplksr-x4": ("Real",)}
SEEDVR2_MODELS = ("upscale-seedvr2-unet", "upscale-seedvr2-vae")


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


def _setup_env(tmp_path: Path) -> tuple[Path, Path]:
    stub_dir = tmp_path / "stub"
    pkg_dir = stub_dir / "facet_lib"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (stub_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "comfyclient.py").write_text(FAKE_COMFYCLIENT, encoding="utf-8")

    piece_dir = tmp_path / "piece"
    piece_dir.mkdir(exist_ok=True)
    img = Image.new("RGB", (SRC_W, SRC_H), (20, 90, 180))
    img.putpixel((0, 0), (240, 220, 40))
    img.save(piece_dir / "sample.png", format="PNG")
    return stub_dir, piece_dir


def _facet_home(tmp_path: Path, tag: str) -> tuple[Path, dict[str, str], dict[str, str]]:
    """A fake facet home with the pinned ComfyUI checkout and small weights."""
    home = tmp_path / f"facet-{tag}"
    checkout = home / "servers" / "upscale" / "0.4.0" / SERVER_REV12
    checkout.mkdir(parents=True, exist_ok=True)
    (checkout / "main.py").write_text("# stub checkout\n", encoding="utf-8")
    weights_dir = tmp_path / f"seedvr2-{tag}"
    weights_dir.mkdir(exist_ok=True)
    models: dict[str, str] = {}
    for model_id in SEEDVR2_MODELS:
        stub = weights_dir / f"{model_id}.safetensors"
        stub.write_bytes(b"stub")
        models[model_id] = str(stub)
    env = {"FACET_MODELS": str(home / "models" / "direct")}
    return checkout, env, models


def _state_dir(tmp_path: Path, tag: str) -> Path:
    state = tmp_path / f"state-{tag}"
    state.mkdir(exist_ok=True)
    return state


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
    pythonpath = os.pathsep.join([str(stub_dir), str(LIB)])
    env = {"PYTHONPATH": pythonpath, **(extra_env or {})}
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
        env={**os.environ, **env},
        check=False,
    )
    payload = json.loads(res_path.read_text(encoding="utf-8")) if res_path.is_file() else {}
    return done, payload


def _seedvr2_req(
    verb: str,
    out_dir: Path,
    piece_dir: Path,
    inputs: dict[str, Any],
    models: dict[str, str],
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
        "models": dict(models),
        "assets": [str(p) for p in (assets or [])],
    }


def _enhance_inputs(**overrides: Any) -> dict[str, Any]:
    inputs: dict[str, Any] = {
        "image": "sample.png",
        "name": "sample-x",
        "scale": "4",
        "model": "seedvr2",
        "format": "png",
    }
    inputs.update(overrides)
    return inputs


def _run_seedvr(
    tmp_path: Path, tag: str, inputs: dict[str, Any], extra_env: dict[str, str] | None = None
) -> tuple[Any, dict[str, Any], Path, Path]:
    stub_dir, piece_dir = _setup_env(tmp_path)
    _checkout, home_env, models = _facet_home(tmp_path, tag)
    out_dir = tmp_path / f"out-{tag}"
    state = _state_dir(tmp_path, tag)
    env = {**home_env, "UPSCALE_TEST_STATE": str(state), **(extra_env or {})}
    done, res = _invoke_runner(
        stub_dir, "run", _seedvr2_req("run", out_dir, piece_dir, inputs, models), tmp_path, tag, env
    )
    return done, res, state, out_dir


def _padded_size(width: int, height: int) -> tuple[int, int]:
    padded_w = width + (-width) % 64
    padded_h = height + (-height) % 64
    return padded_w, padded_h


def test_run_seedvr_2x_exact_size_backend_and_params(tmp_path: Path) -> None:
    done, res, state, out_dir = _run_seedvr(
        tmp_path, "s2", _enhance_inputs(name="sample-2x", scale="2")
    )
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""
    asset = res["assets"][0]
    assert res["tool"] == {"name": "SeedVR2", "version": "0.4.0"}
    assert asset["file"] == "sample-2x.png"
    assert asset["properties"]["width"] == SRC_W * 2
    assert asset["properties"]["height"] == SRC_H * 2
    assert asset["properties"]["bytes"] > 0
    assert asset["params"]["backend"] == "seedvr2"
    assert asset["params"]["scale_requested"] == SCALE_2X
    assert asset["params"]["scale_applied"] == SCALE_2X
    assert asset["params"]["scale_capped"] is False

    out_file = out_dir / "sample-2x.png"
    with Image.open(out_file) as out_img:
        assert out_img.size == (SRC_W * 2, SRC_H * 2)

    with Image.open(state / "uploaded.png") as uploaded:
        assert uploaded.size == _padded_size(SRC_W * 2, SRC_H * 2)

    graph = json.loads((state / "graph.json").read_text(encoding="utf-8"))
    assert graph["sized"]["inputs"]["width"] == _padded_size(SRC_W * 2, SRC_H * 2)[0]
    assert graph["sized"]["inputs"]["height"] == _padded_size(SRC_W * 2, SRC_H * 2)[1]
    classes = {body.get("class_type") for body in graph.values()}
    assert "VAEEncodeTiled" in classes
    assert "VAEDecodeTiled" in classes
    assert "VAEEncode" not in classes
    assert "VAEDecode" not in classes


def test_run_seedvr_4x_verify_and_preview(tmp_path: Path) -> None:
    done, res, _state, out_dir = _run_seedvr(
        tmp_path, "s4", _enhance_inputs(name="sample-4x", scale="4")
    )
    assert done.returncode == 0, done.stderr
    asset = res["assets"][0]
    assert asset["properties"]["width"] == SRC_W * 4
    assert asset["properties"]["height"] == SRC_H * 4

    out_file = out_dir / "sample-4x.png"
    stub_dir = tmp_path / "stub"
    verify_req = _seedvr2_req(
        "verify", out_dir, tmp_path / "piece", _enhance_inputs(scale="4"), {}, assets=[out_file]
    )
    done_v, res_v = _invoke_runner(stub_dir, "verify", verify_req, tmp_path, "s4v")
    assert done_v.returncode == 0, done_v.stderr
    assert res_v["assets"][0]["passed"] is True

    preview_req = _seedvr2_req(
        "preview", out_dir, tmp_path / "piece", _enhance_inputs(scale="4"), {}, assets=[out_file]
    )
    done_p, res_p = _invoke_runner(stub_dir, "preview", preview_req, tmp_path, "s4p")
    assert done_p.returncode == 0, done_p.stderr
    preview_file = out_dir / res_p["assets"][0]["preview"]
    preview_data = json.loads(preview_file.read_text(encoding="utf-8"))
    assert preview_data["kind"] == "image"
    assert preview_data["seed"] == 0
    assert preview_data["prompt"] == "upscale 4x (seedvr2) of sample"
    assert preview_data["width"] == SRC_W * 4
    assert preview_data["height"] == SRC_H * 4


def test_run_seedvr_pad_is_reflection_and_crop_removes_only_pad(tmp_path: Path) -> None:
    stub_dir, piece_dir = _setup_env(tmp_path)
    _checkout, home_env, models = _facet_home(tmp_path, "pad")
    out_dir = tmp_path / "out-pad"
    state = _state_dir(tmp_path, "pad")
    env = {**home_env, "UPSCALE_TEST_STATE": str(state)}
    inputs = _enhance_inputs(name="sample-pad", scale="2", format="jpg")
    done, res = _invoke_runner(
        stub_dir,
        "run",
        _seedvr2_req("run", out_dir, piece_dir, inputs, models),
        tmp_path,
        "pad",
        env,
    )
    assert done.returncode == 0, done.stderr

    target = (SRC_W * 2, SRC_H * 2)
    padded = _padded_size(*target)
    assert padded == (64, 64)
    with Image.open(state / "uploaded.png") as uploaded:
        pixels = uploaded.load()
        assert pixels is not None
        for y in (0, target[1] - 1):
            assert pixels[target[0], y] == pixels[target[0] - 1, y]
            assert pixels[target[0] + 7, y] == pixels[target[0] - 8, y]
        for x in (0, target[0] - 1):
            assert pixels[x, target[1]] == pixels[x, target[1] - 1]
    with Image.open(out_dir / "sample-pad.jpg") as out_img:
        assert out_img.size == target


def test_run_seedvr_capped_sizes_and_stderr_line(tmp_path: Path) -> None:
    cases = [
        {
            "src": (1024, 576),
            "scale": "4",
            "want": (3072, 1728),
            "requested": 4,
            "applied": 3.0,
            "line": "scale reduced by the 3072 limit: requested 4x, applied 3x",
        },
        {
            "src": (1600, 1200),
            "scale": "4",
            "want": (3072, 2304),
            "requested": 4,
            "applied": 1.92,
            "line": "scale reduced by the 3072 limit: requested 4x, applied 1.92x",
        },
        {
            "src": (3072, 1728),
            "scale": "2",
            "want": (3072, 1728),
            "requested": 2,
            "applied": 1.0,
            "line": "scale reduced by the 3072 limit: requested 2x, applied 1x",
        },
    ]
    for index, case in enumerate(cases):
        tag = f"cap{index}"
        src_w, src_h = case["src"]
        stub_dir, piece_dir = _setup_env(tmp_path)
        big = Image.new("RGB", (src_w, src_h), (60, 140, 200))
        big.putpixel((0, 0), (10, 10, 10))
        big.save(piece_dir / "sample.png", format="PNG")
        _checkout, home_env, models = _facet_home(tmp_path, tag)
        out_dir = tmp_path / f"out-{tag}"
        state = _state_dir(tmp_path, tag)
        env = {**home_env, "UPSCALE_TEST_STATE": str(state)}
        inputs = _enhance_inputs(name=f"big-{index}", scale=case["scale"])
        done, res = _invoke_runner(
            stub_dir,
            "run",
            _seedvr2_req("run", out_dir, piece_dir, inputs, models),
            tmp_path,
            tag,
            env,
        )
        assert done.returncode == 0, done.stderr
        assert case["line"] in done.stderr
        asset = res["assets"][0]
        assert (asset["properties"]["width"], asset["properties"]["height"]) == case["want"]
        assert asset["params"]["scale_requested"] == case["requested"]
        assert asset["params"]["scale_applied"] == pytest.approx(case["applied"])
        assert asset["params"]["scale_capped"] is True
        with Image.open(out_dir / asset["file"]) as out_img:
            assert out_img.size == case["want"]

        verify_req = _seedvr2_req(
            "verify",
            out_dir,
            piece_dir,
            _enhance_inputs(scale=case["scale"]),
            {},
            assets=[out_dir / asset["file"]],
        )
        _done_v, res_v = _invoke_runner(stub_dir, "verify", verify_req, tmp_path, f"{tag}v")
        assert res_v["assets"][0]["passed"] is True


def test_run_seedvr_uncapped_large_target_pads_and_crops_exactly(tmp_path: Path) -> None:
    stub_dir, piece_dir = _setup_env(tmp_path)
    odd = Image.new("RGB", (1000, 563), (60, 140, 200))
    odd.putpixel((0, 0), (10, 10, 10))
    odd.save(piece_dir / "sample.png", format="PNG")
    _checkout, home_env, models = _facet_home(tmp_path, "odd")
    out_dir = tmp_path / "out-odd"
    state = _state_dir(tmp_path, "odd")
    env = {**home_env, "UPSCALE_TEST_STATE": str(state)}
    inputs = _enhance_inputs(name="odd-2x", scale="2")
    done, res = _invoke_runner(
        stub_dir,
        "run",
        _seedvr2_req("run", out_dir, piece_dir, inputs, models),
        tmp_path,
        "odd",
        env,
    )
    assert done.returncode == 0, done.stderr
    assert "scale reduced" not in done.stderr
    asset = res["assets"][0]
    assert (asset["properties"]["width"], asset["properties"]["height"]) == (2000, 1126)
    assert asset["params"]["scale_capped"] is False
    with Image.open(state / "uploaded.png") as uploaded:
        assert uploaded.size == (2048, 1152)
    with Image.open(out_dir / "odd-2x.png") as out_img:
        assert out_img.size == (2000, 1126)


def test_run_seedvr_rejects_unknown_model(tmp_path: Path) -> None:
    done, _res, _state, _out = _run_seedvr(
        tmp_path, "bad", _enhance_inputs(name="bad-model", model="realesrgan-x4plus")
    )
    assert done.returncode != 0
    assert "invalid model" in done.stderr


def test_amd_rejects_spandrel_before_server_start(tmp_path: Path) -> None:
    stub_dir, piece_dir = _setup_env(tmp_path)
    weights = _write_weights(tmp_path, "span-x4")
    _checkout, home_env, models = _facet_home(tmp_path, "amdrej")
    out_dir = tmp_path / "out-amdrej"
    state = _state_dir(tmp_path, "amdrej")
    env = {
        **home_env,
        "UPSCALE_TEST_STATE": str(state),
        "HSA_ENABLE_DXG_DETECTION": "1",
    }
    request = _seedvr2_req(
        "run",
        out_dir,
        piece_dir,
        _enhance_inputs(name="amd-no", scale="4", model="span-x4"),
        {**models, "span-x4": str(weights)},
    )
    done, _res = _invoke_runner(stub_dir, "run", request, tmp_path, "amdrej", env)
    assert done.returncode != 0
    assert "on AMD only seedvr2 is available" in done.stderr
    assert not (state / "submitted.txt").is_file()


def test_amd_accepts_seedvr2(tmp_path: Path) -> None:
    done, res, _state, out_dir = _run_seedvr(
        tmp_path,
        "amdok",
        _enhance_inputs(name="amd-yes", scale="2"),
        {"HSA_ENABLE_DXG_DETECTION": "1"},
    )
    assert done.returncode == 0, done.stderr
    assert res["assets"][0]["params"]["backend"] == "seedvr2"
    assert (out_dir / "amd-yes.png").is_file()


def _spandrel_request(
    tmp_path: Path, model: str, scale: str, *, arch: str | None = None
) -> tuple[Path, Path, dict[str, Any], dict[str, str]]:
    stub_dir, piece_dir = _setup_env(tmp_path)
    weights = _write_weights(tmp_path, model, arch)
    out_dir = tmp_path / "out"
    inputs = {
        "image": "sample.png",
        "name": f"sample-{model}-{scale}x",
        "scale": scale,
        "model": model,
        "format": "png",
    }
    request = _seedvr2_req("run", out_dir, piece_dir, inputs, {model: str(weights)})
    ml_env = {"PYTHONPATH": f"{stub_dir}{os.pathsep}{_setup_ml_stubs(tmp_path)}{os.pathsep}{LIB}"}
    return stub_dir, out_dir, request, ml_env


@pytest.mark.parametrize("model", SPANDREL_MODELS)
def test_spandrel_4x_dims_backend_and_verify(tmp_path: Path, model: str) -> None:
    stub_dir, out_dir, request, env = _spandrel_request(tmp_path, model, "4")
    done, res = _invoke_runner(stub_dir, "run", request, tmp_path, f"sp4-{model}", env)
    assert done.returncode == 0, done.stderr
    asset = res["assets"][0]
    assert asset["params"]["backend"] == "spandrel"
    assert asset["params"]["model"] == model
    assert asset["properties"]["width"] == SRC_W * 4
    assert asset["properties"]["height"] == SRC_H * 4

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
    assert res["assets"][0]["properties"]["width"] == SRC_W * 2
    assert res["assets"][0]["properties"]["height"] == SRC_H * 2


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


def test_without_torch_spandrel_model_fails_but_seedvr2_still_runs(tmp_path: Path) -> None:
    stub_dir, _out_dir, request, env = _spandrel_request(tmp_path, "span-x4", "4")
    done_sp, _ = _invoke_runner(stub_dir, "run", request, tmp_path, "nosp", env, block_ml=True)
    assert done_sp.returncode != 0
    assert "torch" in done_sp.stderr

    _checkout, home_env, models = _facet_home(tmp_path, "noml")
    state = _state_dir(tmp_path, "noml")
    out_dir = tmp_path / "out-noml"
    stub_env = {**home_env, "UPSCALE_TEST_STATE": str(state)}
    seedvr2_req = _seedvr2_req(
        "run",
        out_dir,
        tmp_path / "piece",
        _enhance_inputs(name="noml-4x", scale="4"),
        models,
    )
    done_sv, res_sv = _invoke_runner(
        stub_dir, "run", seedvr2_req, tmp_path, "nomlsv", stub_env, block_ml=True
    )
    assert done_sv.returncode == 0, done_sv.stderr
    assert res_sv["assets"][0]["params"]["backend"] == "seedvr2"


def _doctor_setup(tmp_path: Path, tag: str) -> tuple[Path, dict[str, str], dict[str, str]]:
    """Fake GPU, exact-size model stubs and checkout for doctor checks."""
    stub_dir, piece_dir = _setup_env(tmp_path)
    home = tmp_path / f"facet-doc-{tag}"
    checkout = home / "servers" / "upscale" / "0.4.0" / SERVER_REV12
    checkout.mkdir(parents=True, exist_ok=True)
    (checkout / "main.py").write_text("# stub checkout\n", encoding="utf-8")
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    models: dict[str, str] = {}
    for row in manifest["models"]:
        stub = tmp_path / f"doc-{tag}" / row["id"]
        stub.parent.mkdir(exist_ok=True)
        with stub.open("wb") as handle:
            handle.truncate(int(row["bytes"]))
        models[str(row["id"])] = str(stub)
    bin_dir = tmp_path / f"bin-{tag}"
    bin_dir.mkdir(exist_ok=True)
    smi = bin_dir / "nvidia-smi"
    smi.write_text(
        '#!/bin/sh\nif [ "$1" = "-L" ]; then echo "GPU 0: Fake GPU"; fi\nexit 0\n',
        encoding="utf-8",
    )
    smi.chmod(0o755)
    state = _state_dir(tmp_path, f"doc{tag}")
    env = {
        "FACET_MODELS": str(home / "models" / "direct"),
        "UPSCALE_TEST_STATE": str(state),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    return stub_dir, env, models


def test_doctor_quick_reports_seedvr_checks_and_no_vulkan(tmp_path: Path) -> None:
    stub_dir, env, models = _doctor_setup(tmp_path, "ok")
    out_dir = tmp_path / "out-doc"
    out_dir.mkdir()
    request = _seedvr2_req("doctor", out_dir, tmp_path / "piece", {}, models)
    _done, res = _invoke_runner(stub_dir, "doctor", request, tmp_path, "doc", env)
    by_name = {check["name"]: check for check in res["checks"]}
    for name in (
        "gpu",
        "gpu_free",
        "models",
        "licenses",
        "checkout",
        "imports",
        "relayvsr-x2-unet",
        "relayvsr-x2-vae",
        "relayvsr-license",
        "single-step",
    ):
        assert by_name[name]["ok"] is True, (name, by_name.get(name))
    assert len(res["checks"]) >= MIN_QUICK_CHECKS
    for name in by_name:
        assert "vulkan" not in name.lower()
        assert "ncnn" not in name.lower()
    assert "zip" not in by_name
    assert "binary" not in by_name
    assert "path" not in by_name


def test_doctor_full_adds_server_check(tmp_path: Path) -> None:
    stub_dir, env, models = _doctor_setup(tmp_path, "full")
    out_dir = tmp_path / "out-docfull"
    out_dir.mkdir()
    request = _seedvr2_req("doctor", out_dir, tmp_path / "piece", {}, models, depth="full")
    _done, res = _invoke_runner(stub_dir, "doctor", request, tmp_path, "docfull", env)
    by_name = {check["name"]: check for check in res["checks"]}
    assert "server" in by_name


def test_doctor_fails_closed_without_models(tmp_path: Path) -> None:
    stub_dir, env, _models = _doctor_setup(tmp_path, "missing")
    out_dir = tmp_path / "out-docmissing"
    out_dir.mkdir()
    request = _seedvr2_req("doctor", out_dir, tmp_path / "piece", {}, {})
    _done, res = _invoke_runner(stub_dir, "doctor", request, tmp_path, "docmissing", env)
    by_name = {check["name"]: check for check in res["checks"]}
    assert by_name["models"]["ok"] is False


def _load_backend() -> Any:
    spec = importlib.util.spec_from_file_location(
        "upscale_seedvr2_under_test", PACKAGE / "seedvr2_backend.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(PACKAGE))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(PACKAGE))
    return module


@pytest.mark.parametrize(
    "src_w,src_h,scale,want_w,want_h,requested,capped",
    [
        (1024, 576, "2", 2048, 1152, 2, False),
        (1024, 576, "4", 3072, 1728, 4, True),
        (1600, 1200, "4", 3072, 2304, 4, True),
        (3072, 1728, "2", 3072, 1728, 2, True),
        (1000, 563, "2", 2000, 1126, 2, False),
    ],
)
def test_target_size_table(
    src_w: int, src_h: int, scale: str, want_w: int, want_h: int, requested: int, capped: bool
) -> None:
    backend = _load_backend()
    target = backend.target_size(src_w, src_h, scale)
    assert (target.width, target.height) == (want_w, want_h)
    assert target.requested == requested
    assert target.capped is capped
    if capped:
        assert target.applied == pytest.approx(3072 / max(src_w, src_h))
    else:
        assert target.applied == float(requested)


def test_pad_reflect_mirrors_edges_and_hits_multiple_of_64() -> None:
    backend = _load_backend()
    img = Image.new("RGB", (1000, 563), (10, 20, 30))
    img.putpixel((999, 562), (200, 10, 10))
    padded, pad_w, pad_h = backend.pad_reflect(img)
    assert padded.size == (1024, 576)
    assert (pad_w, pad_h) == (24, 13)
    assert padded.size[0] % 64 == 0
    assert padded.size[1] % 64 == 0
    assert padded.getpixel((1000, 0)) == img.getpixel((999, 0))
    assert padded.getpixel((0, 563)) == img.getpixel((0, 562))
    assert padded.getpixel((1023, 575)) == img.getpixel((976, 550))
    tiny, tiny_w, tiny_h = backend.pad_reflect(Image.new("RGB", (8, 6), (1, 2, 3)))
    assert tiny.size == (64, 64)
    assert (tiny_w, tiny_h) == (56, 58)
    exact, exact_w, exact_h = backend.pad_reflect(Image.new("RGB", (64, 128), (1, 2, 3)))
    assert exact.size == (64, 128)
    assert (exact_w, exact_h) == (0, 0)
