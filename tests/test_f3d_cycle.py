"""The f3d pull/run/verify/preview/doctor cycle with stubbed F3D and SDK.

Exercises ``packages/f3d/f3d_bin.py``, ``packages/f3d/f3d_verify.py``, and
``packages/f3d/runner.py`` against a stub ``facet_runner_sdk`` and an
executable stub ``f3d`` binary (directly and packed inside a ``.tar.xz`` model
archive). Covers all 7 format families (glTF/GLB, STEP, STL, OBJ, FreeCAD
.FCStd, IFC, LAS/LAZ point clouds), stdin streaming vs staged directory
execution, ``HOME``/``XDG_*`` scratch isolation, ``F3D_BIN``/``F3D_HOME``
resolution, and fail-shut verification paths for corrupt/blank/mismatched PNGs.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "f3d"
RUNNER = PACKAGE / "runner.py"
IMAGE_SCHEMA: dict[str, Any] = json.loads(
    (ROOT / "schemas" / "preview" / "image.schema.json").read_text("utf-8")
)
IMAGE_PREVIEW_FIELDS = set(IMAGE_SCHEMA["required"])
MODEL_ID = "f3d-4.0.1-linux-x86_64"
ARCHIVE_MEMBER = "F3D-4.0.1-Linux-x86_64/bin/f3d"
SUMMARY_MAX = 160
SPARSE_CLOUD_NON_BG_MAX = 0.002
RENDER_WIDTH = 640
RENDER_HEIGHT = 480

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
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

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
        Path(values["--result"]).write_text(json.dumps(result), encoding="utf-8")
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

STUB_F3D = """#!__PYTHON__
import io
import json
import os
import sys
from pathlib import Path
from PIL import Image, ImageDraw


def _parse_flag(args, prefix):
    for item in args:
        if item.startswith(prefix):
            return item[len(prefix):]
    return ""


def _record(args, stdin_bytes):
    log = os.environ.get("STUB_F3D_LOG")
    if not log:
        return
    root = Path.cwd()
    entry = {
        "argv": args,
        "cwd": os.getcwd(),
        "home": os.environ.get("HOME", ""),
        "xdg_config": os.environ.get("XDG_CONFIG_HOME", ""),
        "xdg_cache": os.environ.get("XDG_CACHE_HOME", ""),
        "xdg_data": os.environ.get("XDG_DATA_HOME", ""),
        "xdg_state": os.environ.get("XDG_STATE_HOME", ""),
        "stdin_len": len(stdin_bytes) if stdin_bytes is not None else None,
        "stdin_text": stdin_bytes.decode("utf-8", errors="replace") if stdin_bytes else "",
        "files": sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()),
    }
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\\n")


def _render(args):
    positional = [item for item in args if not item.startswith("-")]
    if not positional and "-" in args:
        input_arg = "-"
    else:
        input_arg = positional[-1] if positional else "-"
    stdin_bytes = sys.stdin.buffer.read() if input_arg == "-" else None
    _record(args, stdin_bytes)

    if os.environ.get("STUB_RENDER_FAIL") == "1":
        print("error: failed to load scene", file=sys.stderr)
        return 1
    if os.environ.get("STUB_BAD_STDOUT") == "1":
        sys.stdout.buffer.write(b"NOT-A-PNG-HEADER")
        return 0
    if input_arg != "-" and not Path(input_arg).is_file():
        print(f"missing staged file: {input_arg}", file=sys.stderr)
        return 2

    res = _parse_flag(args, "--resolution=") or "1280,720"
    width, height = (int(part) for part in res.split(",", 1))
    transparent = "--no-background" in args
    reader = _parse_flag(args, "--force-reader=")

    if transparent:
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        box = [width // 4, height // 4, 3 * width // 4, 3 * height // 4]
        draw.rectangle(box, fill=(210, 140, 60, 255))
    elif reader == "LAS":
        img = Image.new("RGB", (width, height), (20, 24, 28))
        for idx in range(0, min(width, height) // 2, 2):
            img.putpixel((width // 4 + idx, height // 4 + (idx % 60)), (230, 200, 90))
    else:
        img = Image.new("RGB", (width, height), (28, 32, 36))
        draw = ImageDraw.Draw(img)
        box = [width // 4, height // 4, 3 * width // 4, 3 * height // 4]
        draw.rectangle(box, fill=(180, 120, 70))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    sys.stdout.buffer.write(buf.getvalue())
    return 0


def main():
    args = sys.argv[1:]
    if args == ["--version"]:
        _record(args, None)
        print("F3D 4.0.1 (stub)")
        return 0
    if "--list-readers" in args:
        _record(args, None)
        if os.environ.get("STUB_READERS_FAIL") == "1":
            print("readers error", file=sys.stderr)
            return 1
        print("STL\\nOBJ\\nGLTF\\nGLB\\nSTEP\\nFCStd\\nIFC\\nLAS")
        return 0
    if "--output=-" in args:
        return _render(args)
    print(f"unknown args: {args}", file=sys.stderr)
    return 2


raise SystemExit(main())
"""


@dataclass(frozen=True)
class RunContext:
    """Shared request coordinates for runner subprocess invocations."""

    tmp_path: Path
    capability: str
    piece_dir: Path
    out_dir: Path
    env: dict[str, str]
    models: dict[str, str] | None = None


def _write_stub_binary(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(STUB_F3D.replace("__PYTHON__", sys.executable), encoding="utf-8")
    path.chmod(0o755)
    return path


def _make_tar_xz(archive: Path, stub_script: Path) -> Path:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:xz") as bundle:
        bundle.add(stub_script, arcname=ARCHIVE_MEMBER)
    return archive


def _setup_env(tmp_path: Path, *, with_path_bin: bool = False) -> tuple[Path, dict[str, str]]:
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(sdk_dir)
    for key in ("F3D_BIN", "F3D_HOME", "F3D_RENDERING_BACKEND"):
        env.pop(key, None)
    if with_path_bin:
        bin_dir = tmp_path / "bin"
        _write_stub_binary(bin_dir / "f3d")
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    else:
        empty = tmp_path / "empty-bin"
        empty.mkdir(exist_ok=True)
        env["PATH"] = str(empty)
    return sdk_dir, env


def _invoke(
    ctx: RunContext,
    verb: str,
    inputs: dict[str, Any],
    *,
    assets: list[Path] | None = None,
    depth: str = "quick",
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    req_file = ctx.tmp_path / f"{verb}_req.json"
    res_file = ctx.tmp_path / f"{verb}_res.json"
    req_file.write_text(
        json.dumps(
            {
                "verb": verb,
                "capability": ctx.capability,
                "depth": depth,
                "inputs": inputs,
                "out_dir": str(ctx.out_dir),
                "piece_dir": str(ctx.piece_dir),
                "assets": [str(path) for path in (assets or [])],
                "models": ctx.models or {},
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(RUNNER), verb, "--input", str(req_file), "--result", str(res_file)],
        capture_output=True,
        text=True,
        env=ctx.env,
        check=False,
    )
    payload = json.loads(res_file.read_text(encoding="utf-8")) if res_file.is_file() else None
    return proc, payload


def _assert_image_preview(data: dict[str, Any]) -> None:
    assert set(data) == IMAGE_PREVIEW_FIELDS
    assert data["preview"] == 1
    assert data["kind"] == "image"
    assert isinstance(data["summary"], str) and len(data["summary"]) <= SUMMARY_MAX
    assert re.fullmatch(IMAGE_SCHEMA["properties"]["name"]["pattern"], data["name"]) is not None
    assert isinstance(data["prompt"], str) and len(data["prompt"]) >= 1
    assert isinstance(data["seed"], int) and data["seed"] >= 0
    assert isinstance(data["width"], int) and data["width"] >= 1
    assert isinstance(data["height"], int) and data["height"] >= 1


def _assert_logged_invocation(
    entry: dict[str, Any],
    *,
    filename: str,
    payload: bytes,
    expected_reader: str,
    expected_plugin: str | None,
    expected_family: str,
    background: str,
) -> None:
    real_home = os.path.expanduser("~")
    argv = entry["argv"]
    for flag in (
        "--output=-",
        "--no-config",
        "--no-cache",
        f"--resolution={RENDER_WIDTH},{RENDER_HEIGHT}",
        "--up=+Z",
        "--rendering-backend=egl",
        f"--force-reader={expected_reader}",
    ):
        assert flag in argv
    if expected_plugin is not None:
        assert f"--load-plugins={expected_plugin}" in argv
    else:
        assert not any(flag.startswith("--load-plugins") for flag in argv)
    assert ("--no-background" in argv) == (background == "transparent")
    if expected_family == "pointcloud":
        assert argv[-1] == filename
        assert entry["stdin_len"] is None
    else:
        assert argv[-1] == "-"
        assert entry["stdin_len"] == len(payload)
    assert entry["home"] != real_home
    assert "f3d-home-scratch-" in entry["home"]
    for xdg_key in ("xdg_config", "xdg_cache", "xdg_data", "xdg_state"):
        assert entry[xdg_key].startswith(entry["home"])
        assert ".facet" not in entry[xdg_key]


@pytest.mark.parametrize(
    ("filename", "payload", "expected_reader", "expected_plugin", "expected_family", "background"),
    [
        ("part.glb", b"glTF\x02\x00\x00\x00", "GLB", None, "gltf", "solid"),
        ("part.gltf", b'{"asset":{"version":"2.0"}}', "GLTF", None, "gltf", "solid"),
        ("part.step", b"ISO-10303-21;\nEND-ISO-10303-21;\n", "STEP", "occt", "step", "solid"),
        ("part.stl", b"solid s\nendsolid s\n", "STL", None, "stl", "solid"),
        ("part.obj", b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", "OBJ", None, "obj", "transparent"),
        ("part.fcstd", b"PK\x03\x04fcstd", "FCStd", "occt", "fcstd", "solid"),
        ("building.ifc", b"ISO-10303-21;\nHEADER;\n", "IFC", "webifc", "ifc", "solid"),
        ("cloud.las", b"LASFstub", "LAS", "pdal", "pointcloud", "solid"),
        ("cloud.laz", b"LASFstub-laz", "LAS", "pdal", "pointcloud", "solid"),
    ],
)
def test_seven_format_families_run_verify_preview(
    tmp_path: Path,
    filename: str,
    payload: bytes,
    expected_reader: str,
    expected_plugin: str | None,
    expected_family: str,
    background: str,
) -> None:
    _sdk, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / filename).write_bytes(payload)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    log_file = tmp_path / "f3d.log"
    env["STUB_F3D_LOG"] = str(log_file)
    env["F3D_RENDERING_BACKEND"] = "egl"

    ctx = RunContext(
        tmp_path=tmp_path,
        capability="f3d.render",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    inputs = {
        "source": filename,
        "name": "model-preview",
        "width": RENDER_WIDTH,
        "height": RENDER_HEIGHT,
        "up": "+Z",
        "background": background,
    }
    proc_run, run_res = _invoke(ctx, "run", inputs)
    assert proc_run.returncode == 0, proc_run.stderr
    assert run_res is not None
    assert run_res["tool"] == {"name": "F3D", "version": "4.0.1"}
    asset = run_res["assets"][0]
    assert asset["file"] == "model-preview.png"
    assert asset["kind"] == "image"
    assert asset["mime"] == "image/png"
    assert asset["properties"]["width"] == RENDER_WIDTH
    assert asset["properties"]["height"] == RENDER_HEIGHT
    assert asset["properties"]["format"] == expected_family
    out_png = out_dir / "model-preview.png"
    assert out_png.is_file()

    proc_ver, ver_res = _invoke(ctx, "verify", inputs, assets=[out_png])
    assert proc_ver.returncode == 0, proc_ver.stderr
    assert ver_res is not None
    verdict = ver_res["assets"][0]
    assert verdict["passed"] is True, verdict
    assert verdict["verifier"] == "f3d-pillow"
    if expected_family == "pointcloud":
        assert verdict["metrics"]["non_bg_ratio"] < SPARSE_CLOUD_NON_BG_MAX

    proc_prev, _ = _invoke(ctx, "preview", inputs, assets=[out_png])
    assert proc_prev.returncode == 0, proc_prev.stderr
    preview_data = json.loads((out_dir / f"{out_png.name}.preview.json").read_text("utf-8"))
    _assert_image_preview(preview_data)
    assert preview_data["width"] == RENDER_WIDTH
    assert preview_data["height"] == RENDER_HEIGHT

    entry = json.loads(log_file.read_text(encoding="utf-8").splitlines()[-1])
    _assert_logged_invocation(
        entry,
        filename=filename,
        payload=payload,
        expected_reader=expected_reader,
        expected_plugin=expected_plugin,
        expected_family=expected_family,
        background=background,
    )


def test_multifile_gltf_and_obj_stage_sibling_assets(tmp_path: Path) -> None:
    _sdk, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "scene.bin").write_bytes(b"\x00\x01\x02\x03")
    (piece_dir / "scene.gltf").write_text(
        json.dumps(
            {"asset": {"version": "2.0"}, "buffers": [{"uri": "scene.bin", "byteLength": 4}]}
        ),
        encoding="utf-8",
    )
    (piece_dir / "model.mtl").write_text("newmtl mat0\nKd 0.8 0.2 0.2\n", encoding="utf-8")
    (piece_dir / "model.obj").write_text(
        "mtllib model.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    log_file = tmp_path / "f3d.log"
    env["STUB_F3D_LOG"] = str(log_file)

    ctx = RunContext(
        tmp_path=tmp_path,
        capability="f3d.render",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    for src, name in (("scene.gltf", "staged-gltf"), ("model.obj", "staged-obj")):
        proc, _ = _invoke(ctx, "run", {"source": src, "name": name, "width": 320, "height": 240})
        assert proc.returncode == 0, proc.stderr

    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert entries[0]["argv"][-1] == "scene.gltf"
    assert entries[0]["stdin_len"] is None
    assert "scene.bin" in entries[0]["files"]
    assert entries[1]["argv"][-1] == "model.obj"
    assert entries[1]["stdin_len"] is None
    assert "model.mtl" in entries[1]["files"]


def test_binary_resolution_precedence_and_tar_xz(tmp_path: Path) -> None:
    _sdk, env = _setup_env(tmp_path, with_path_bin=True)
    override = _write_stub_binary(tmp_path / "override" / "f3d")
    arc_bin = _write_stub_binary(tmp_path / "arc_bin" / "f3d")
    archive = _make_tar_xz(tmp_path / "models" / "f3d.tar.xz", arc_bin)
    f3d_home = tmp_path / "custom_home"
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "cube.stl").write_text("solid c\nendsolid c\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    env["F3D_BIN"] = str(override)
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="f3d.render",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
        models={MODEL_ID: str(archive)},
    )
    proc_ok, ok_res = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert ok_res is not None
    assert str(override) in {c["name"]: c for c in ok_res["checks"]}["f3d"]["detail"]

    env["F3D_BIN"] = str(tmp_path / "missing-f3d")
    proc_miss, miss_res = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_miss.returncode == 0
    assert miss_res is not None
    checks = {c["name"]: c for c in miss_res["checks"]}
    assert checks["imports"]["ok"] is True
    assert checks["f3d"]["ok"] is False
    assert checks["f3d"]["fix"] == "facet pull f3d"

    env.pop("F3D_BIN")
    env["F3D_HOME"] = str(f3d_home)
    proc_arc, arc_res = _invoke(ctx, "doctor", {}, depth="full")
    assert proc_arc.returncode == 0, proc_arc.stderr
    assert arc_res is not None
    assert [c["name"] for c in arc_res["checks"]] == ["imports", "f3d", "readers", "render"]
    assert all(c["ok"] for c in arc_res["checks"])
    arc_detail = {c["name"]: c for c in arc_res["checks"]}["f3d"]["detail"]
    assert "_f3d-4.0.1-linux-x86_64" in arc_detail

    marker = f3d_home / "_f3d-4.0.1-linux-x86_64" / ".sha256"
    marker.write_text("stale-sha\n", encoding="utf-8")
    proc_re, _ = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_re.returncode == 0
    assert marker.read_text(encoding="utf-8").strip() != "stale-sha"


def test_doctor_readers_fail_and_missing_binary_fail_shut(tmp_path: Path) -> None:
    _sdk, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "cube.stl").write_text("solid c\nendsolid c\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    env["STUB_READERS_FAIL"] = "1"
    ctx_path = RunContext(
        tmp_path=tmp_path,
        capability="f3d.render",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc_rf, rf_res = _invoke(ctx_path, "doctor", {}, depth="full")
    assert proc_rf.returncode == 0
    assert rf_res is not None
    assert {c["name"]: c for c in rf_res["checks"]}["readers"]["ok"] is False

    bare_dir = tmp_path / "bare"
    bare_dir.mkdir()
    _sdk2, bare_env = _setup_env(bare_dir, with_path_bin=False)
    bare_ctx = RunContext(
        tmp_path=bare_dir,
        capability="f3d.render",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=bare_env,
    )
    proc_no_bin, _ = _invoke(bare_ctx, "run", {"source": "cube.stl", "name": "cube"})
    assert proc_no_bin.returncode != 0
    assert "facet pull f3d" in proc_no_bin.stderr


def test_verify_fail_shut_for_bad_pngs(tmp_path: Path) -> None:
    _sdk, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    corrupt = out_dir / "corrupt.png"
    corrupt.write_bytes(b"not-a-png")

    bad_magic = out_dir / "bad-magic.png"
    Image.new("RGB", (128, 128), color=(30, 30, 30)).save(bad_magic, format="JPEG")

    blank_solid = out_dir / "blank.png"
    Image.new("RGB", (128, 128), color=(30, 40, 50)).save(blank_solid, format="PNG")

    wrong_size = out_dir / "wrong-size.png"
    img_ws = Image.new("RGB", (64, 64), color=(30, 30, 30))
    ImageDraw.Draw(img_ws).rectangle([16, 16, 48, 48], fill=(200, 120, 40))
    img_ws.save(wrong_size, format="PNG")

    tiny_dot = out_dir / "tiny-dot.png"
    img_dot = Image.new("RGB", (128, 128), color=(30, 30, 30))
    img_dot.putpixel((64, 64), (240, 240, 240))
    img_dot.save(tiny_dot, format="PNG")

    unknown_ext = out_dir / "mesh.jpg"
    Image.new("RGB", (128, 128), color=(30, 30, 30)).save(unknown_ext, format="JPEG")

    ctx = RunContext(
        tmp_path=tmp_path,
        capability="f3d.render",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    bad_assets = [corrupt, bad_magic, blank_solid, wrong_size, tiny_dot, unknown_ext]
    proc, res = _invoke(
        ctx,
        "verify",
        {"source": "cube.stl", "name": "cube", "width": 128, "height": 128},
        assets=bad_assets,
    )
    assert proc.returncode == 0, proc.stderr
    assert res is not None
    assert all(item["passed"] is False for item in res["assets"]), res["assets"]

    no_alpha = out_dir / "no-alpha.png"
    img_na = Image.new("RGB", (128, 128), color=(30, 30, 30))
    ImageDraw.Draw(img_na).rectangle([20, 20, 100, 100], fill=(200, 120, 40))
    img_na.save(no_alpha, format="PNG")

    all_clear = out_dir / "all-clear.png"
    Image.new("RGBA", (128, 128), color=(0, 0, 0, 0)).save(all_clear, format="PNG")

    proc_t, res_t = _invoke(
        ctx,
        "verify",
        {
            "source": "box.obj",
            "name": "box",
            "width": 128,
            "height": 128,
            "background": "transparent",
        },
        assets=[no_alpha, all_clear],
    )
    assert proc_t.returncode == 0, proc_t.stderr
    assert res_t is not None
    assert all(item["passed"] is False for item in res_t["assets"]), res_t["assets"]


def test_run_fail_shut_and_invalid_inputs(tmp_path: Path) -> None:
    _sdk, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "cube.stl").write_text("solid c\nendsolid c\n", encoding="utf-8")
    (piece_dir / "notes.txt").write_text("not 3d\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="f3d.render",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )

    env["STUB_RENDER_FAIL"] = "1"
    proc_fail, _ = _invoke(ctx, "run", {"source": "cube.stl", "name": "cube"})
    assert proc_fail.returncode != 0
    assert "f3d render failed" in proc_fail.stderr
    env.pop("STUB_RENDER_FAIL")

    env["STUB_BAD_STDOUT"] = "1"
    proc_bad, _ = _invoke(ctx, "run", {"source": "cube.stl", "name": "cube"})
    assert proc_bad.returncode != 0
    assert "valid PNG bytes" in proc_bad.stderr
    env.pop("STUB_BAD_STDOUT")

    for bad_inputs in (
        {"source": "cube.stl", "name": "Bad Name"},
        {"source": "missing.stl", "name": "cube"},
        {"source": "notes.txt", "name": "cube"},
        {"source": "cube.stl", "name": "cube", "width": 32},
        {"source": "cube.stl", "name": "cube", "height": 9999},
        {"source": "cube.stl", "name": "cube", "up": "+W"},
        {"source": "cube.stl", "name": "cube", "background": "gradient"},
        {"name": "cube"},
    ):
        proc_in, _ = _invoke(ctx, "run", bad_inputs)
        assert proc_in.returncode != 0, bad_inputs

    bad_cap = RunContext(
        tmp_path=tmp_path,
        capability="f3d.unknown",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    assert _invoke(bad_cap, "run", {"source": "cube.stl", "name": "cube"})[0].returncode != 0
    assert _invoke(bad_cap, "preview", {"source": "cube.stl", "name": "cube"})[0].returncode != 0
