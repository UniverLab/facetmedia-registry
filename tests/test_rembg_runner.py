"""The rembg runner against a stub SDK and a stub rembg, no weights download.

The runner is a subprocess of the host ``python``. Its ``PYTHONPATH``
carries a stub ``facet_runner_sdk`` (the pull-time SDK surface) and a stub
``rembg`` module whose ``new_session`` records the model name, providers
and ``U2NET_HOME``, whose ``remove`` records its extra keyword arguments
and returns a deterministic RGBA image — the right half fully transparent
— so the test can prove the alpha PNG and the checkerboard
``-checkerboard`` beside it, each edge mode's session and rembg options, the
image previews, the verify verdicts and the doctor's weights checks, all
without onnxruntime or the real weights.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import PIL.Image
import PIL.ImageDraw
import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "rembg"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
MODELS = {model["id"]: model for model in MANIFEST["models"]}
MODEL = MODELS["u2netp"]
BIREFNET = MODELS["birefnet-general"]
BIREFNET_HR = MODELS["birefnet-hr"]
BEN3 = MODELS["ben3"]
RUNNER = PACKAGE / "runner.py"
WIDTH = 64
HEIGHT = 48
BIREFNET_HR_SIZE = 2048
IMAGENET_MIN = (0.0 - 0.485) / 0.229
IMAGENET_MAX = (1.0 - 0.406) / 0.225
IMAGENET_CHANNEL_MIN = [
    (0.0 - m) / s for m, s in zip((0.485, 0.456, 0.406), (0.229, 0.224, 0.225), strict=True)
]
IMAGENET_CHANNEL_MAX = [
    (1.0 - m) / s for m, s in zip((0.485, 0.456, 0.406), (0.229, 0.224, 0.225), strict=True)
]
OPAQUE = 255
PREVIEW_FIELDS = {
    "preview",
    "kind",
    "summary",
    "name",
    "prompt",
    "seed",
    "width",
    "height",
}
CHECKER_COLORS = {(255, 255, 255), (216, 221, 226)}
LAMINA_WIDTH = 640
LAMINA_HEIGHT = 64
#: The fidelity floor the BEN3 tests assert, mirroring the runner's own share.
SEMI_SHARE_FLOOR = 0.005
#: Frames in the two-frame clip the video test builds and expects back.
CLIP_FRAMES = 2
PAPER = (210, 200, 190)
OBJECT = (20, 120, 60)
PAPER_TOLERANCE = 8

#: The pull-time SDK surface the runner touches; the real one is copied in.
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
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

#: A deterministic rembg: records the session arguments, returns an RGBA
#: image whose right half is fully transparent.
STUB_REMBG = """
import json
import os
from pathlib import Path

from PIL import Image

LOG = os.environ.get("REMBG_STUB_LOG", "")


def _record(**updates):
    if not LOG:
        return
    path = Path(LOG)
    data = json.loads(path.read_text()) if path.exists() else {}
    data.update(updates)
    path.write_text(json.dumps(data))


def new_session(name, providers=None, **kwargs):
    _record(
        name=name,
        providers=providers,
        u2net_home=os.environ.get("U2NET_HOME"),
    )
    return {"name": name, "providers": providers}


def remove(image, session=None, only_mask=False, **kwargs):
    if LOG:
        path = Path(LOG)
        data = json.loads(path.read_text()) if path.exists() else {}
        data.setdefault("removes", []).append(
            {
                "session": session.get("name") if isinstance(session, dict) else None,
                "kwargs": kwargs,
                "only_mask": only_mask,
            }
        )
        path.write_text(json.dumps(data))
    if only_mask:
        mask = Image.new("L", image.size, 255)
        pixels = mask.load()
        width, height = mask.size
        for y in range(height):
            for x in range(width // 2, width):
                pixels[x, y] = 0
        return mask
    rgba = image.convert("RGBA")
    pixels = rgba.load()
    width, height = rgba.size
    for y in range(height):
        for x in range(width // 2, width):
            pixels[x, y] = (0, 0, 0, 0)
    return rgba
"""


#: A deterministic onnxruntime: every mask is a hair-like gradient sized to
#: the input batch's last dimension — zero at the border, ramping to opaque
#: inside — and logs the tensor's shape, dtype and value range.
STUB_ONNXRUNTIME = """
import json
import os
from pathlib import Path

import numpy as np

BORDER = 64
RAMP = 64
LOG = os.environ.get("REMBG_STUB_LOG", "")
MASK_SIZE = os.environ.get("REMBG_STUB_MASK_SIZE", "")


def _mask(size):
    yy, xx = np.mgrid[0:size, 0:size]
    edge = np.minimum(np.minimum(xx, size - 1 - xx), np.minimum(yy, size - 1 - yy))
    graded = np.clip((edge.astype(np.float32) - BORDER) / RAMP, 0, 1)
    return [graded[None, None, :, :].astype(np.float32)]


class _Input:
    name = "input"


class InferenceSession:
    def __init__(self, path, providers=None):
        self.path = path
        self.providers = providers

    def get_inputs(self):
        return [_Input()]

    def run(self, outputs, inputs):
        (tensor,) = inputs.values()
        if LOG:
            path = Path(LOG)
            data = json.loads(path.read_text()) if path.exists() else {}
            data.setdefault("onnx", []).append(
                {
                    "path": self.path,
                    "shape": list(tensor.shape),
                    "dtype": str(tensor.dtype),
                    "min": float(tensor.min()),
                    "max": float(tensor.max()),
                    "channel_min": [float(tensor[0, c].min()) for c in range(tensor.shape[1])],
                    "channel_max": [float(tensor[0, c].max()) for c in range(tensor.shape[1])],
                }
            )
            path.write_text(json.dumps(data))
        return _mask(int(MASK_SIZE) if MASK_SIZE else int(tensor.shape[-1]))
"""


def _stub_modules(tmp_path: Path) -> Path:
    """A directory holding the stub SDK and the stub rembg, for PYTHONPATH."""
    folder = tmp_path / "stub-modules"
    folder.mkdir()
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    (folder / "rembg.py").write_text(STUB_REMBG, encoding="utf-8")
    return folder


def _stub_onnxruntime(stub_dir: Path) -> None:
    """The deterministic onnxruntime stub, only for the tests that cut with BEN3."""
    (stub_dir / "onnxruntime.py").write_text(STUB_ONNXRUNTIME, encoding="utf-8")


def _model_file(
    home: Path,
    content: bytes | None = None,
    model: dict[str, Any] | None = None,
    size: int | None = None,
) -> Path:
    """A placeholder weights file where facet pull puts it.

    ``size`` truncates a sparse file, so an exact 930 MB byte count costs no
    disk space and no download.
    """
    chosen = model if model is not None else MODEL
    path = home / "models" / "direct" / str(chosen["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if size is not None:
        with path.open("wb") as handle:
            handle.truncate(size)
    else:
        path.write_bytes(content if content is not None else b"stub weights")
    return path


def _all_models(home: Path) -> dict[str, Path]:
    """A placeholder file for every model the manifest declares."""
    return {model_id: _model_file(home, model=model) for model_id, model in MODELS.items()}


def _piece(tmp_path: Path) -> Path:
    """The piece dir with a small RGB photo for the cutout."""
    piece = tmp_path / "piece"
    piece.mkdir()
    gradient = PIL.Image.new("RGB", (WIDTH, HEIGHT))
    pixels = gradient.load()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            pixels[x, y] = (x * 3 % 256, y * 5 % 256, (x + y) % 256)
    gradient.save(piece / "entrada.png")
    return piece


def _paper_piece(tmp_path: Path, width: int = LAMINA_WIDTH) -> Path:
    """A plate: flat paper P on the right, an object O in the left half."""
    piece = tmp_path / "paper-piece"
    piece.mkdir()
    plate = PIL.Image.new("RGB", (width, LAMINA_HEIGHT), PAPER)
    pixels = plate.load()
    for y in range(10, 54):
        for x in range(10, 100):
            pixels[x, y] = OBJECT
    plate.save(piece / "plate.png")
    return piece


def _request(
    verb: str,
    out_dir: Path,
    piece_dir: Path,
    models: dict[str, Path],
    assets: tuple[Path, ...] = (),
    inputs: dict[str, object] | None = None,
    capability: str = "rembg.cutout",
) -> dict[str, object]:
    if inputs is None:
        inputs = {"photo": "entrada.png"}
    return {
        "protocol": 1,
        "verb": verb,
        "capability": capability,
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(piece_dir),
        "models": {key: str(value) for key, value in models.items()},
        "assets": [str(path) for path in assets],
    }


def _call(
    stub_dir: Path,
    verb: str,
    request: dict[str, object],
    tmp_path: Path,
    env: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    input_path = tmp_path / f"{verb}-request.json"
    result_path = tmp_path / f"{verb}-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    result_path.unlink(missing_ok=True)
    done = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            verb,
            "--input",
            str(input_path),
            "--result",
            str(result_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
    return done, result


def _environment(stub_dir: Path, tmp_path: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(stub_dir),
        "REMBG_STUB_LOG": str(tmp_path / "session.json"),
    }


def test_run_writes_the_alpha_png_and_the_checkerboard(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    done, result = _call(
        stub_dir, "run", _request("run", out, piece, {"u2netp": weights}), tmp_path, env
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    cutout = out / "entrada.png"
    checkerboard = out / "entrada-checkerboard.png"
    assert cutout.is_file() and checkerboard.is_file()
    with PIL.Image.open(cutout) as image:
        assert image.mode == "RGBA"
        assert image.size == (WIDTH, HEIGHT)
        assert image.getchannel("A").getextrema() == (0, 255)
    with PIL.Image.open(checkerboard) as image:
        assert image.mode == "RGB"
        assert image.size == (WIDTH, HEIGHT)
        # The transparent right half shows only checker colours; the opaque
        # left half carries the source pixel through the alpha mask.
        for x, y in ((WIDTH - 1, 0), (WIDTH - 1, HEIGHT - 1), (WIDTH // 2 + 8, 8)):
            assert image.getpixel((x, y)) in CHECKER_COLORS
        with PIL.Image.open(piece / "entrada.png") as source:
            assert image.getpixel((4, 4)) == source.convert("RGB").getpixel((4, 4))
    session = json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))
    assert session["name"] == "u2netp"
    assert session["providers"] == ["CPUExecutionProvider"]
    assert session["u2net_home"] == str(weights.parent)
    assets = result["assets"]
    assert [asset["file"] for asset in assets] == ["entrada.png", "entrada-checkerboard.png"]
    assert all(asset["kind"] == "image" for asset in assets)
    assert all(asset["name"] == "entrada" for asset in assets)
    assert all(asset["seed"] == 0 for asset in assets)
    assert assets[1]["properties"]["checkerboard"] is True
    assert result["tool"]["name"] == MANIFEST["tool_name"]


def test_preview_writes_the_image_fields_for_both_assets(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    cutout_image = PIL.Image.new("RGBA", (WIDTH, HEIGHT))
    cutout_image.putpixel((1, 1), (20, 120, 60, 255))
    cutout_image.save(out / "entrada.png")
    view = PIL.Image.new("RGB", (WIDTH, HEIGHT))
    view.putpixel((1, 1), (20, 120, 60))
    view.save(out / "entrada-checkerboard.png")
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "preview",
        out,
        piece,
        {"u2netp": weights},
        assets=(out / "entrada.png", out / "entrada-checkerboard.png"),
    )
    done, result = _call(stub_dir, "preview", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert [entry["file"] for entry in result["assets"]] == [
        "entrada.png",
        "entrada-checkerboard.png",
    ]
    for name in ("entrada.png", "entrada-checkerboard.png"):
        data = json.loads((out / f"{name}.preview.json").read_text(encoding="utf-8"))
        assert set(data) == PREVIEW_FIELDS
        assert data["preview"] == 1
        assert data["kind"] == "image"
        assert data["name"] == "entrada"
        assert data["prompt"] == "cutout of entrada"
        assert data["seed"] == 0
        assert (data["width"], data["height"]) == (WIDTH, HEIGHT)


def test_verify_accepts_the_pair_and_rejects_a_bad_file(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    cutout_image = PIL.Image.new("RGBA", (WIDTH, HEIGHT))
    cutout_image.putpixel((1, 1), (20, 120, 60, 255))
    cutout_image.save(out / "entrada.png")
    view = PIL.Image.new("RGB", (WIDTH, HEIGHT))
    view.putpixel((1, 1), (20, 120, 60))
    view.save(out / "entrada-checkerboard.png")
    rgb_as_cutout = tmp_path / "wrong" / "entrada.png"
    rgb_as_cutout.parent.mkdir()
    PIL.Image.new("RGB", (WIDTH, HEIGHT)).save(rgb_as_cutout)
    notes = out / "notes.txt"
    notes.write_text("not an image\n", encoding="utf-8")
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        {"u2netp": weights},
        assets=(out / "entrada.png", out / "entrada-checkerboard.png", rgb_as_cutout, notes),
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    cutout, checkerboard, wrong_mode, bad = result["assets"]
    assert cutout["file"] == "entrada.png" and cutout["passed"] is True
    assert cutout["metrics"]["mode"] == "RGBA"
    assert checkerboard["file"] == "entrada-checkerboard.png" and checkerboard["passed"] is True
    assert checkerboard["metrics"]["mode"] == "RGB"
    assert wrong_mode["file"] == "entrada.png" and wrong_mode["passed"] is False
    assert wrong_mode["metrics"]["mode"] == "RGB"
    assert bad["file"] == "notes.txt" and bad["passed"] is False


def test_doctor_fails_the_weights_without_the_pulled_file(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    done, result = _call(
        stub_dir,
        "doctor",
        _request("doctor", out, piece, {}),
        tmp_path,
        env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    checks = {check["name"]: check for check in result["checks"]}
    assert checks["imports"]["ok"] is False  # rembg is not in this env
    weights = checks["weights"]
    assert weights["ok"] is False
    assert weights["fix"] == "facet pull rembg"


def test_doctor_fails_a_mismatched_weights_file(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home, content=b"not the real weights")
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    done, result = _call(
        stub_dir,
        "doctor",
        _request("doctor", out, piece, {"u2netp": weights}),
        tmp_path,
        env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    checks = {check["name"]: check for check in result["checks"]}
    weights_check = checks["weights"]
    assert weights_check["ok"] is False
    assert "bytes" in weights_check["detail"]
    assert weights_check["fix"] == "facet pull rembg"


def test_doctor_fails_a_same_size_weights_with_the_wrong_hash(tmp_path: Path) -> None:
    """Right byte count but wrong sha256 still fails on the hash itself."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home, content=b"\0" * int(MODEL["bytes"]))
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    done, result = _call(
        stub_dir,
        "doctor",
        _request("doctor", out, piece, {"u2netp": weights}),
        tmp_path,
        env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    checks = {check["name"]: check for check in result["checks"]}
    weights_check = checks["weights"]
    assert weights_check["ok"] is False
    assert "sha256" in weights_check["detail"]
    assert weights_check["fix"] == "facet pull rembg"


def test_run_paper_writes_one_rgb_asset_on_flat_paper(tmp_path: Path) -> None:
    """Papel keeps the object's pixels and replaces everything else with paper."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _paper_piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "run",
        out,
        piece,
        {"u2netp": weights},
        inputs={"plate": "plate.png"},
        capability="rembg.paper",
    )
    done, result = _call(stub_dir, "run", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    path = out / "plate-paper.png"
    assert path.is_file()
    assert not (out / "plate-checkerboard.png").exists()
    with PIL.Image.open(path) as image:
        assert image.mode == "RGB"
        assert image.size == (LAMINA_WIDTH, LAMINA_HEIGHT)
        assert image.getpixel((50, 30)) == OBJECT
        paper = image.getpixel((500, 30))
    assert all(abs(got - want) <= PAPER_TOLERANCE for got, want in zip(paper, PAPER, strict=True))
    session = json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))
    assert session["name"] == "u2netp"
    assets = result["assets"]
    assert [asset["file"] for asset in assets] == ["plate-paper.png"]
    assert assets[0]["name"] == "plate"
    assert assets[0]["kind"] == "image"
    assert assets[0]["seed"] == 0
    assert "checkerboard" not in assets[0]["properties"]


def test_run_paper_on_a_plate_narrower_than_the_border_inset_is_not_black(
    tmp_path: Path,
) -> None:
    """A 128 px plate once sliced an empty border and wrote an all-black image."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _paper_piece(tmp_path, width=128)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "run",
        out,
        piece,
        {"u2netp": weights},
        inputs={"plate": "plate.png"},
        capability="rembg.paper",
    )
    done, _result = _call(stub_dir, "run", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Mean of empty slice" not in done.stderr
    with PIL.Image.open(out / "plate-paper.png") as image:
        paper = image.getpixel((120, 30))
    assert all(abs(got - want) <= PAPER_TOLERANCE for got, want in zip(paper, PAPER, strict=True))


def test_verify_rejects_a_flat_image(tmp_path: Path) -> None:
    """An all-black paper must not verify: a uniform image is never a real plate."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _paper_piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    black = out / "plate-paper.png"
    PIL.Image.new("RGB", (LAMINA_WIDTH, LAMINA_HEIGHT), (0, 0, 0)).save(black)
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        {"u2netp": weights},
        assets=(black,),
        inputs={"plate": "plate.png"},
        capability="rembg.paper",
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["assets"][0]["passed"] is False
    assert result["assets"][0]["metrics"]["flat"] is True


def test_verify_paper_expects_rgb_and_rejects_rgba(tmp_path: Path) -> None:
    """Without the paper branch the RGBA fallback would reject every output."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _paper_piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    good = out / "plate-paper.png"
    paper_image = PIL.Image.new("RGB", (LAMINA_WIDTH, LAMINA_HEIGHT), PAPER)
    paper_image.putpixel((20, 20), OBJECT)
    paper_image.save(good)
    stale = tmp_path / "stale" / "plate-paper.png"
    stale.parent.mkdir()
    PIL.Image.new("RGBA", (LAMINA_WIDTH, LAMINA_HEIGHT), (*PAPER, 255)).save(stale)
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        {"u2netp": weights},
        assets=(good, stale),
        inputs={"plate": "plate.png"},
        capability="rembg.paper",
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    rgb, rgba = result["assets"]
    assert rgb["passed"] is True
    assert rgb["metrics"]["mode"] == "RGB"
    assert rgba["passed"] is False
    assert rgba["metrics"]["mode"] == "RGBA"


def test_preview_paper_writes_the_image_fields(tmp_path: Path) -> None:
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _paper_piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    asset = out / "plate-paper.png"
    PIL.Image.new("RGB", (LAMINA_WIDTH, LAMINA_HEIGHT), PAPER).save(asset)
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "preview",
        out,
        piece,
        {"u2netp": weights},
        assets=(asset,),
        inputs={"plate": "plate.png"},
        capability="rembg.paper",
    )
    done, result = _call(stub_dir, "preview", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert [entry["file"] for entry in result["assets"]] == ["plate-paper.png"]
    data = json.loads((out / "plate-paper.png.preview.json").read_text(encoding="utf-8"))
    assert set(data) == PREVIEW_FIELDS
    assert data["prompt"] == "clean paper of plate"
    assert data["name"] == "plate"
    assert data["seed"] == 0
    assert (data["width"], data["height"]) == (LAMINA_WIDTH, LAMINA_HEIGHT)


def _run_cutout(
    tmp_path: Path, inputs: dict[str, object], models: dict[str, Path]
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    """Run the cutout with the given inputs and pulled model placeholders."""
    stub_dir = _stub_modules(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    request = _request("run", out, piece, models, inputs=inputs)
    return _call(stub_dir, "run", request, tmp_path, env)


def _session_log(tmp_path: Path) -> dict[str, Any]:
    return json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))


def test_rembg_pin_supports_the_decontaminate_option() -> None:
    """The cutout passes decontaminate=True, which rembg grew in 2.0.87.

    Below that floor the flag is silently swallowed and the decontaminate
    mode is a plain run in disguise — which the stubbed runner tests could
    not catch, so the floor is pinned here instead of in the stub.
    """
    locked = tomllib.loads((PACKAGE / "uv.lock").read_text(encoding="utf-8"))
    versions = {
        package["name"]: package["version"]
        for package in locked.get("package", [])
        if isinstance(package, dict)
    }
    release = tuple(int(part) for part in str(versions["rembg"]).split("."))
    assert release >= (2, 0, 87)


def test_run_defaults_to_the_plain_edge_mode(tmp_path: Path) -> None:
    """No edge-mode input keeps today's U2NetP call, with no extra kwargs."""
    home = tmp_path / "home"
    done, result = _run_cutout(tmp_path, {"photo": "entrada.png"}, {"u2netp": _model_file(home)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    log = _session_log(tmp_path)
    assert log["name"] == "u2netp"
    assert log["removes"] == [{"session": "u2netp", "kwargs": {}, "only_mask": False}]
    assert [asset["params"] for asset in result["assets"]] == [
        {"photo": "entrada.png", "edge-mode": "plain"},
        {"photo": "entrada.png", "edge-mode": "plain"},
    ]


@pytest.mark.parametrize(
    ("mode", "session_name", "kwargs"),
    [
        ("plain", "u2netp", {}),
        ("decontaminate", "u2netp", {"decontaminate": True}),
        ("matting", "u2netp", {"alpha_matting": True}),
        ("birefnet", "birefnet-general", {}),
    ],
)
def test_each_edge_mode_maps_to_its_session_and_rembg_options(
    tmp_path: Path, mode: str, session_name: str, kwargs: dict[str, object]
) -> None:
    """Each mode selects rembg's own option, and birefnet its own session."""
    home = tmp_path / "home"
    models = _all_models(home)
    done, result = _run_cutout(tmp_path, {"photo": "entrada.png", "edge-mode": mode}, models)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    log = _session_log(tmp_path)
    assert log["name"] == session_name
    assert log["providers"] == ["CPUExecutionProvider"]
    assert log["u2net_home"] == str(models[session_name].parent)
    assert log["removes"] == [{"session": session_name, "kwargs": kwargs, "only_mask": False}]
    assert all(asset["params"]["edge-mode"] == mode for asset in result["assets"])


def test_an_unknown_edge_mode_fails_before_any_removal(tmp_path: Path) -> None:
    home = tmp_path / "home"
    models = {"u2netp": _model_file(home)}
    done, result = _run_cutout(tmp_path, {"photo": "entrada.png", "edge-mode": "sharpen"}, models)
    assert done.returncode != 0
    assert result is None
    assert "edge-mode 'sharpen'" in done.stderr
    assert not (tmp_path / "session.json").exists()


@pytest.mark.parametrize("mode", ["plain", "decontaminate", "matting", "birefnet"])
def test_verify_keeps_its_checks_in_every_edge_mode(tmp_path: Path, mode: str) -> None:
    """The RGBA/RGB/flat checks do not depend on how the cutout was made."""
    stub_dir = _stub_modules(tmp_path)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    cutout = PIL.Image.new("RGBA", (WIDTH, HEIGHT))
    cutout.putpixel((1, 1), (20, 120, 60, 255))
    cutout.save(out / "entrada.png")
    view = PIL.Image.new("RGB", (WIDTH, HEIGHT))
    view.putpixel((1, 1), (20, 120, 60))
    view.save(out / "entrada-checkerboard.png")
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        {},
        assets=(out / "entrada.png", out / "entrada-checkerboard.png"),
        inputs={"photo": "entrada.png", "edge-mode": mode},
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert [asset["passed"] for asset in result["assets"]] == [True, True]


def test_doctor_does_not_check_birefnet_outside_that_mode(tmp_path: Path) -> None:
    """Plain runs must not demand the 930 MB model they never load."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    done, result = _call(
        stub_dir,
        "doctor",
        _request("doctor", out, piece, {"u2netp": weights}),
        tmp_path,
        env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert "birefnet-weights" not in {check["name"] for check in result["checks"]}


def test_doctor_checks_birefnet_weights_in_that_mode(tmp_path: Path) -> None:
    """In birefnet mode: present, missing and wrong-size each report honestly."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    present = _all_models(home)
    present["birefnet-general"] = _model_file(home, model=BIREFNET, size=int(BIREFNET["bytes"]))
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)

    def checks(models: dict[str, Path]) -> dict[str, Any]:
        request = _request("doctor", out, piece, models, inputs={"edge-mode": "birefnet"})
        done, result = _call(stub_dir, "doctor", request, tmp_path, env)
        assert done.returncode == 0, done.stdout + done.stderr
        assert result is not None
        return {check["name"]: check for check in result["checks"]}

    assert checks(present)["birefnet-weights"]["ok"] is True

    only_u2net = {"u2netp": present["u2netp"]}
    absent = checks(only_u2net)["birefnet-weights"]
    assert absent["ok"] is False
    assert "not in this request" in absent["detail"]

    nowhere = dict(present)
    nowhere["birefnet-general"] = home / "nowhere" / "BiRefNet-general-epoch_244.onnx"
    missing = checks(nowhere)["birefnet-weights"]
    assert missing["ok"] is False
    assert "missing at" in missing["detail"]

    wrong = dict(present)
    wrong["birefnet-general"] = _model_file(home, content=b"x", model=BIREFNET)
    short = checks(wrong)["birefnet-weights"]
    assert short["ok"] is False
    assert f"manifest says {BIREFNET['bytes']}" in short["detail"]


def _ben3_models(home: Path) -> dict[str, Path]:
    """Every manifest model, with ben3 at its declared byte count, sparsely."""
    models = _all_models(home)
    models["ben3"] = _model_file(home, model=BEN3, size=int(BEN3["bytes"]))
    return models


def test_ben3_image_alpha_fidelity(tmp_path: Path) -> None:
    """BEN3 writes graded alpha: RGBA, a semi-transparent share, clear corners."""
    stub_dir = _stub_modules(tmp_path)
    _stub_onnxruntime(stub_dir)
    home = tmp_path / "home"
    models = _ben3_models(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "run", out, piece, models, inputs={"photo": "entrada.png", "edge-mode": "ben3"}
    )
    done, result = _call(stub_dir, "run", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    cutout = out / "entrada.png"
    with PIL.Image.open(cutout) as image:
        assert image.mode == "RGBA"
        assert image.size == (WIDTH, HEIGHT)
        alpha = image.getchannel("A")
    histogram = alpha.histogram()
    share = sum(histogram[1:255]) / (WIDTH * HEIGHT)
    assert share > SEMI_SHARE_FLOOR
    assert alpha.getpixel((0, 0)) == 0
    assert alpha.getpixel((WIDTH - 1, 0)) == 0
    assert alpha.getpixel((0, HEIGHT - 1)) == 0
    assert alpha.getpixel((WIDTH - 1, HEIGHT - 1)) == 0
    assets = result["assets"]
    assert [asset["file"] for asset in assets] == ["entrada.png", "entrada-checkerboard.png"]
    assert all(asset["params"]["edge-mode"] == "ben3" for asset in assets)
    verify_request = _request(
        "verify",
        out,
        piece,
        models,
        assets=(cutout, out / "entrada-checkerboard.png"),
        inputs={"photo": "entrada.png", "edge-mode": "ben3"},
    )
    done, result = _call(stub_dir, "verify", verify_request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    passed = result["assets"][0]
    assert passed["passed"] is True
    assert passed["metrics"]["semi_share"] > SEMI_SHARE_FLOOR


def _clip_piece(tmp_path: Path) -> Path:
    """A piece dir with a two-frame clip, built with the host ffmpeg."""
    piece = tmp_path / "clip-piece"
    piece.mkdir()
    for index in range(CLIP_FRAMES):
        frame = PIL.Image.new("RGB", (WIDTH, HEIGHT), (10 + index * 40, 90, 140))
        frame.save(piece / f"clip-frame-{index:02d}.png")
    clip = piece / "clip.mp4"
    done = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-y",
            "-framerate",
            "30",
            "-i",
            str(piece / "clip-frame-%02d.png"),
            "-c:v",
            "mpeg4",
            "-q:v",
            "2",
            str(clip),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return piece


def test_video_writes_transparent_webm(tmp_path: Path) -> None:
    """Two frames through BEN3 pack into one transparent .webm that verifies."""
    stub_dir = _stub_modules(tmp_path)
    _stub_onnxruntime(stub_dir)
    home = tmp_path / "home"
    models = _ben3_models(home)
    piece = _clip_piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "run",
        out,
        piece,
        models,
        inputs={"video": "clip.mp4"},
        capability="rembg.video",
    )
    done, result = _call(stub_dir, "run", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    webm = out / "clip.webm"
    assert webm.is_file() and webm.stat().st_size > 0
    (asset,) = result["assets"]
    assert asset["file"] == "clip.webm"
    assert asset["kind"] == "video"
    assert asset["mime"] == "video/webm"
    assert asset["name"] == "clip"
    assert asset["properties"]["frames"] == CLIP_FRAMES
    assert asset["params"] == {"video": "clip.mp4"}
    assert result["tool"]["name"] == MANIFEST["tool_name"]
    verify_request = _request(
        "verify",
        out,
        piece,
        models,
        assets=(webm,),
        inputs={"video": "clip.mp4"},
        capability="rembg.video",
    )
    done, result = _call(stub_dir, "verify", verify_request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert result["assets"][0]["passed"] is True
    preview_request = _request(
        "preview",
        out,
        piece,
        models,
        assets=(webm,),
        inputs={"video": "clip.mp4"},
        capability="rembg.video",
    )
    done, result = _call(stub_dir, "preview", preview_request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    data = json.loads((out / "clip.webm.preview.json").read_text(encoding="utf-8"))
    assert data["kind"] == "video"
    assert data["prompt"] == "cutout of clip"
    assert (data["width"], data["height"]) == (WIDTH, HEIGHT)
    doctor_request = _request(
        "doctor",
        out,
        piece,
        models,
        inputs={"video": "clip.mp4"},
        capability="rembg.video",
    )
    done, result = _call(stub_dir, "doctor", doctor_request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    checks = {check["name"]: check for check in result["checks"]}
    assert checks["ffmpeg"]["ok"] is True
    assert "ben3-weights" in checks


def test_verify_rejects_ben3_flat_mask(tmp_path: Path) -> None:
    """A two-tone mask is not fidelity: with no graded hair ben3 fails."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    models = _ben3_models(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    two_tone = PIL.Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    two_tone.putpixel((WIDTH // 2, HEIGHT // 2), (20, 120, 60, 255))
    two_tone.save(out / "entrada.png")
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        models,
        assets=(out / "entrada.png",),
        inputs={"photo": "entrada.png", "edge-mode": "ben3"},
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    (verdict,) = result["assets"]
    assert verdict["passed"] is False
    assert verdict["metrics"]["semi_share"] == 0


def test_doctor_ben3_missing_and_wrong_size(tmp_path: Path) -> None:
    """ben3 weights: missing, wrong-size and wrong-hash each report honestly."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    present = _ben3_models(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)

    def checks(models: dict[str, Path]) -> dict[str, Any]:
        request = _request(
            "doctor", out, piece, models, inputs={"photo": "entrada.png", "edge-mode": "ben3"}
        )
        done, result = _call(stub_dir, "doctor", request, tmp_path, env)
        assert done.returncode == 0, done.stdout + done.stderr
        assert result is not None
        return {check["name"]: check for check in result["checks"]}

    hashed = checks(present)["ben3-weights"]
    assert hashed["ok"] is False
    assert "sha256" in hashed["detail"]

    only_u2net = {key: value for key, value in present.items() if key != "ben3"}
    absent = checks(only_u2net)["ben3-weights"]
    assert absent["ok"] is False
    assert "not in this request" in absent["detail"]

    wrong = dict(present)
    wrong["ben3"] = _model_file(home, content=b"x", model=BEN3)
    short = checks(wrong)["ben3-weights"]
    assert short["ok"] is False
    assert f"manifest says {BEN3['bytes']}" in short["detail"]


def _birefnet_hr_models(home: Path) -> dict[str, Path]:
    """Every manifest model, with birefnet-hr at its declared byte count, sparsely."""
    models = _all_models(home)
    models["birefnet-hr"] = _model_file(home, model=BIREFNET_HR, size=int(BIREFNET_HR["bytes"]))
    return models


def _hr_piece(tmp_path: Path, width: int, height: int | None = None) -> Path:
    """An RGB photo with both black (0) and white (255) pixels."""
    tall = width if height is None else height
    piece = tmp_path / f"hr-piece-{width}x{tall}"
    piece.mkdir()
    image = PIL.Image.new("RGB", (width, tall), (0, 0, 0))
    image.putpixel((width // 2, tall // 2), (255, 255, 255))
    image.save(piece / "entrada.png")
    return piece


def test_birefnet_hr_native_2048_run_and_verify(tmp_path: Path) -> None:
    """BiRefNet-HR runs natively at 2048x2048 with ImageNet norm, graded alpha and MIT."""
    stub_dir = _stub_modules(tmp_path)
    _stub_onnxruntime(stub_dir)
    home = tmp_path / "home"
    models = _birefnet_hr_models(home)
    piece = _hr_piece(tmp_path, BIREFNET_HR_SIZE)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    inputs = {"photo": "entrada.png", "edge-mode": "birefnet-hr"}
    done, result = _call(
        stub_dir, "run", _request("run", out, piece, models, inputs=inputs), tmp_path, env
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    (call,) = _session_log(tmp_path)["onnx"]
    assert call["path"] == str(models["birefnet-hr"])
    assert call["shape"] == [1, 3, BIREFNET_HR_SIZE, BIREFNET_HR_SIZE]
    assert call["dtype"] == "float32"
    assert call["min"] == pytest.approx(IMAGENET_MIN, abs=1e-4)
    assert call["max"] == pytest.approx(IMAGENET_MAX, abs=1e-4)
    assert call["channel_min"] == pytest.approx(IMAGENET_CHANNEL_MIN, abs=1e-4)
    assert call["channel_max"] == pytest.approx(IMAGENET_CHANNEL_MAX, abs=1e-4)
    cutout = out / "entrada.png"
    with PIL.Image.open(cutout) as image:
        assert image.mode == "RGBA"
        assert image.size == (BIREFNET_HR_SIZE, BIREFNET_HR_SIZE)
        alpha = image.getchannel("A")
        histogram = alpha.histogram()
        share = sum(histogram[1:255]) / (BIREFNET_HR_SIZE * BIREFNET_HR_SIZE)
        assert share > SEMI_SHARE_FLOOR
        for corner in (
            (0, 0),
            (BIREFNET_HR_SIZE - 1, 0),
            (0, BIREFNET_HR_SIZE - 1),
            (BIREFNET_HR_SIZE - 1, BIREFNET_HR_SIZE - 1),
        ):
            assert alpha.getpixel(corner) == 0
    expected_license = {
        "spdx": "MIT",
        "model": "birefnet-hr",
        "terms_url": BIREFNET_HR["terms_url"],
    }
    assert result["assets"][0]["params"]["edge-mode"] == "birefnet-hr"
    assert result["assets"][0]["license"] == expected_license
    verify_request = _request(
        "verify",
        out,
        piece,
        models,
        assets=(cutout, out / "entrada-checkerboard.png"),
        inputs=inputs,
    )
    done, result = _call(stub_dir, "verify", verify_request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    verdict, checker_verdict = result["assets"]
    assert verdict["passed"] is True
    assert verdict["metrics"]["native_resolution"] is True
    assert verdict["metrics"]["semi_share"] > SEMI_SHARE_FLOOR
    assert verdict["metrics"]["corners"] == [0, 0, 0, 0]
    assert verdict["thresholds"]["native_resolution"] is True
    assert checker_verdict["passed"] is True


def test_verify_rejects_birefnet_hr_1024_proxy(tmp_path: Path) -> None:
    """A downscaled 1024x1024 graded alpha fails BiRefNet-HR native resolution."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    models = _birefnet_hr_models(home)
    piece = _hr_piece(tmp_path, 1024)
    out = tmp_path / "out"
    out.mkdir()
    proxy = PIL.Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    for offset in range(100, 900):
        proxy.putpixel((offset, 512), (20, 120, 60, 128))
        proxy.putpixel((offset, 513), (20, 120, 60, 128))
        proxy.putpixel((offset, 514), (20, 120, 60, 128))
        proxy.putpixel((offset, 515), (20, 120, 60, 128))
        proxy.putpixel((offset, 516), (20, 120, 60, 128))
        proxy.putpixel((offset, 517), (20, 120, 60, 128))
        proxy.putpixel((offset, 518), (20, 120, 60, 128))
    proxy_path = out / "entrada.png"
    proxy.save(proxy_path)
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        models,
        assets=(proxy_path,),
        inputs={"photo": "entrada.png", "edge-mode": "birefnet-hr"},
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    (verdict,) = result["assets"]
    assert verdict["passed"] is False
    assert verdict["metrics"]["native_resolution"] is False
    assert verdict["metrics"]["semi_share"] > SEMI_SHARE_FLOOR


def test_verify_rejects_birefnet_hr_flat_2048_mask(tmp_path: Path) -> None:
    """A two-tone 2048x2048 mask has no graded edges and fails BiRefNet-HR verify."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    models = _birefnet_hr_models(home)
    piece = _hr_piece(tmp_path, BIREFNET_HR_SIZE)
    out = tmp_path / "out"
    out.mkdir()
    two_tone = PIL.Image.new("RGBA", (BIREFNET_HR_SIZE, BIREFNET_HR_SIZE), (0, 0, 0, 0))
    two_tone.putpixel((BIREFNET_HR_SIZE // 2, BIREFNET_HR_SIZE // 2), (20, 120, 60, 255))
    mask_path = out / "entrada.png"
    two_tone.save(mask_path)
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        models,
        assets=(mask_path,),
        inputs={"photo": "entrada.png", "edge-mode": "birefnet-hr"},
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    (verdict,) = result["assets"]
    assert verdict["passed"] is False
    assert verdict["metrics"]["semi_share"] == 0
    assert verdict["metrics"]["native_resolution"] is True


@pytest.mark.parametrize(("width", "height"), [(1024, 1024), (2049, 2049), (2048, 1024)])
def test_birefnet_hr_refuses_non_native_input_size(tmp_path: Path, width: int, height: int) -> None:
    """Inputs other than 2048x2048 fail before inference rather than resizing."""
    stub_dir = _stub_modules(tmp_path)
    _stub_onnxruntime(stub_dir)
    home = tmp_path / "home"
    models = _birefnet_hr_models(home)
    piece = _hr_piece(tmp_path, width, height)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "run", out, piece, models, inputs={"photo": "entrada.png", "edge-mode": "birefnet-hr"}
    )
    done, result = _call(stub_dir, "run", request, tmp_path, env)
    assert done.returncode != 0
    assert result is None
    assert "2048x2048" in done.stderr
    assert not (tmp_path / "session.json").exists()


def test_birefnet_hr_refuses_wrong_mask_size(tmp_path: Path) -> None:
    """A downscaled 1024x1024 mask output is rejected instead of upscaled silently."""
    stub_dir = _stub_modules(tmp_path)
    _stub_onnxruntime(stub_dir)
    home = tmp_path / "home"
    models = _birefnet_hr_models(home)
    piece = _hr_piece(tmp_path, BIREFNET_HR_SIZE)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    env["REMBG_STUB_MASK_SIZE"] = "1024"
    request = _request(
        "run", out, piece, models, inputs={"photo": "entrada.png", "edge-mode": "birefnet-hr"}
    )
    done, result = _call(stub_dir, "run", request, tmp_path, env)
    assert done.returncode != 0
    assert result is None
    assert "(1024, 1024)" in done.stderr
    assert "(2048, 2048)" in done.stderr


def test_verify_rejects_birefnet_hr_opaque_corner(tmp_path: Path) -> None:
    """A 2048x2048 graded alpha with an opaque corner fails BiRefNet-HR verify."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    models = _birefnet_hr_models(home)
    piece = _hr_piece(tmp_path, BIREFNET_HR_SIZE)
    out = tmp_path / "out"
    out.mkdir()
    image = PIL.Image.new("RGBA", (BIREFNET_HR_SIZE, BIREFNET_HR_SIZE), (0, 0, 0, 0))
    PIL.ImageDraw.Draw(image).rectangle(
        (0, 500, BIREFNET_HR_SIZE - 1, 515), fill=(20, 120, 60, 128)
    )
    image.putpixel((0, 0), (20, 120, 60, OPAQUE))
    mask_path = out / "entrada.png"
    image.save(mask_path)
    env = _environment(stub_dir, tmp_path)
    request = _request(
        "verify",
        out,
        piece,
        models,
        assets=(mask_path,),
        inputs={"photo": "entrada.png", "edge-mode": "birefnet-hr"},
    )
    done, result = _call(stub_dir, "verify", request, tmp_path, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    (verdict,) = result["assets"]
    assert verdict["passed"] is False
    assert verdict["metrics"]["native_resolution"] is True
    assert verdict["metrics"]["semi_share"] > SEMI_SHARE_FLOOR
    assert verdict["metrics"]["corners"][0] == OPAQUE


def test_doctor_skips_birefnet_hr_outside_that_mode(tmp_path: Path) -> None:
    """Default runs do not check the 932 MB BiRefNet-HR weights."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    weights = _model_file(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)
    done, result = _call(
        stub_dir, "doctor", _request("doctor", out, piece, {"u2netp": weights}), tmp_path, env
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert result is not None
    assert "birefnet-hr-weights" not in {check["name"] for check in result["checks"]}


def test_doctor_checks_birefnet_hr_weights_in_that_mode(tmp_path: Path) -> None:
    """In birefnet-hr mode: absent, missing, wrong-size and wrong-hash report honestly."""
    stub_dir = _stub_modules(tmp_path)
    home = tmp_path / "home"
    present = _birefnet_hr_models(home)
    piece = _piece(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    env = _environment(stub_dir, tmp_path)

    def checks(models: dict[str, Path]) -> dict[str, Any]:
        request = _request(
            "doctor",
            out,
            piece,
            models,
            inputs={"photo": "entrada.png", "edge-mode": "birefnet-hr"},
        )
        done, result = _call(stub_dir, "doctor", request, tmp_path, env)
        assert done.returncode == 0, done.stdout + done.stderr
        assert result is not None
        return {check["name"]: check for check in result["checks"]}

    hashed = checks(present)["birefnet-hr-weights"]
    assert hashed["ok"] is False
    assert "sha256" in hashed["detail"]

    only_u2net = {"u2netp": present["u2netp"]}
    absent = checks(only_u2net)["birefnet-hr-weights"]
    assert absent["ok"] is False
    assert "not in this request" in absent["detail"]

    nowhere = dict(present)
    nowhere["birefnet-hr"] = home / "nowhere" / "model.onnx"
    missing = checks(nowhere)["birefnet-hr-weights"]
    assert missing["ok"] is False
    assert "missing at" in missing["detail"]

    wrong = dict(present)
    wrong["birefnet-hr"] = _model_file(home, content=b"x", model=BIREFNET_HR)
    short = checks(wrong)["birefnet-hr-weights"]
    assert short["ok"] is False
    assert f"manifest says {BIREFNET_HR['bytes']}" in short["detail"]
