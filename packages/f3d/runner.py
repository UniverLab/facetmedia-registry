"""The f3d package runner: headless 3D render previews without external 3D apps.

One verb set on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` invokes the pinned F3D 4.0.1 binary headlessly
with ``--output=- --no-config --no-cache``, streaming standalone supported
formats via stdin (``-``) and staging non-streaming (LAS/LAZ) or multi-file
(GLTF/OBJ) inputs into a scratch directory; ``verify`` checks the PNG magic
header, Pillow ``load()``, exact ``(width, height)``, and ``ImageStat`` stddev
plus non-background ratio against per-format thresholds; ``preview`` writes
``image.schema.json`` previews; ``doctor`` checks Pillow and ``f3d --version``
at ``quick`` depth, plus ``--list-readers`` and an STL stdin/stdout render at
``full`` depth.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import f3d_bin
import f3d_verify
from facet_runner_sdk import Request, Runner

runner = Runner()

CAP_RENDER = "f3d.render"
ENGINE_VERSION = "4.0.1"
TOOL = {"name": "F3D", "version": ENGINE_VERSION}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
MIN_DIM = 64
MAX_DIM = 4096
UP_VALUES = ("+Y", "+Z", "-Y", "-Z", "+X", "-X")
DEFAULT_UP = "+Y"
BACKGROUNDS = ("solid", "transparent")
DEFAULT_BACKGROUND = "solid"
SUMMARY_MAX = 160
DOCTOR_DIM = 128

_DOCTOR_STL = """solid doctor
  facet normal 0 0 -1
    outer loop
      vertex 1 0 -1
      vertex -1 -1 -1
      vertex -1 1 -1
    endloop
  endfacet
  facet normal 0.8165 0.4082 0.4082
    outer loop
      vertex 0 0 1
      vertex 1 0 -1
      vertex -1 1 -1
    endloop
  endfacet
  facet normal 0.8165 -0.4082 0.4082
    outer loop
      vertex 0 0 1
      vertex -1 -1 -1
      vertex 1 0 -1
    endloop
  endfacet
  facet normal -0.8944 0 0.4472
    outer loop
      vertex 0 0 1
      vertex -1 1 -1
      vertex -1 -1 -1
    endloop
  endfacet
endsolid doctor
"""


def _manifest_version() -> str:
    """Manifest version string for diagnostics."""
    data = tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))
    return str(data.get("version", "0.1.0"))


def _required_str(inputs: Mapping[str, Any], key: str) -> str:
    """Read a required non-empty string input."""
    value = inputs.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key}: required")
    return value


def _checked_name(inputs: Mapping[str, Any]) -> str:
    """Validate asset base ``name`` against the manifest pattern."""
    value = _required_str(inputs, "name")
    if not NAME_RE.fullmatch(value):
        raise ValueError(f"name: {value!r} must match {NAME_RE.pattern}")
    return value


def _checked_dim(inputs: Mapping[str, Any], key: str, default: int) -> int:
    """Validate integer image dimension within ``64..4096``."""
    raw = inputs.get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"{key}: must be an integer, got {raw!r}")
    if raw < MIN_DIM or raw > MAX_DIM:
        raise ValueError(f"{key}: must be between {MIN_DIM} and {MAX_DIM}, got {raw}")
    return raw


def _checked_enum(
    inputs: Mapping[str, Any], key: str, values: tuple[str, ...], default: str
) -> str:
    """Validate an enum string input."""
    raw = inputs.get(key, default)
    if not isinstance(raw, str) or raw not in values:
        raise ValueError(f"{key}: must be one of {', '.join(values)}, got {raw!r}")
    return raw


def _resolve_source(req: Request, inputs: Mapping[str, Any]) -> Path:
    """Resolve ``source`` relative to ``req.piece_dir`` and validate its format."""
    raw = _required_str(inputs, "source")
    candidate = Path(raw)
    resolved = candidate if candidate.is_absolute() else req.piece_dir / candidate
    if not resolved.is_file():
        raise ValueError(f"source: {raw} is not a file beside the piece")
    f3d_bin.format_spec(resolved)
    return resolved


def _render_options(inputs: Mapping[str, Any]) -> f3d_bin.RenderOptions:
    """Parse and validate render options from piece inputs."""
    return f3d_bin.RenderOptions(
        width=_checked_dim(inputs, "width", DEFAULT_WIDTH),
        height=_checked_dim(inputs, "height", DEFAULT_HEIGHT),
        up=_checked_enum(inputs, "up", UP_VALUES, DEFAULT_UP),
        background=_checked_enum(inputs, "background", BACKGROUNDS, DEFAULT_BACKGROUND),
    )


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Render the piece's 3D or point-cloud source into a verified PNG asset."""
    if req.capability != CAP_RENDER:
        raise ValueError(f"unknown capability: {req.capability}")
    inputs = dict(req.inputs)
    source = _resolve_source(req, inputs)
    name = _checked_name(inputs)
    options = _render_options(inputs)
    spec = f3d_bin.format_spec(source)
    binary = f3d_bin.resolve_binary(req)

    req.out_dir.mkdir(parents=True, exist_ok=True)
    png_bytes = f3d_bin.run_f3d(binary, source, req.out_dir, options)
    target = req.out_dir / f"{name}.png"
    target.write_bytes(png_bytes)

    width, height = f3d_verify.image_size(target)
    record = {
        "file": target.name,
        "name": name,
        "kind": "image",
        "mime": "image/png",
        "properties": {
            "width": width,
            "height": height,
            "format": spec.family,
            "up": options.up,
            "background": options.background,
        },
        "params": inputs,
        "seed": None,
        "inputs": [str(source)],
    }
    return {"tool": dict(TOOL), "assets": [record]}


def _verify_family(inputs: Mapping[str, Any]) -> str:
    """Resolve format family from ``inputs['source']`` without requiring the file on disk."""
    raw_source = inputs.get("source")
    if isinstance(raw_source, str) and raw_source.strip():
        suffix = Path(raw_source).suffix.lower()
        spec = f3d_bin.FORMAT_SPECS.get(suffix)
        if spec is not None:
            return spec.family
    return "stl"


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify rendered PNG outputs against magic header, dimensions, and thresholds."""
    inputs = dict(req.inputs)
    options = _render_options(inputs)
    family = _verify_family(inputs)
    assets: list[dict[str, Any]] = []
    for raw in req.assets:
        path = Path(raw)
        if path.suffix.lower() != ".png":
            assets.append(
                {
                    "file": path.name,
                    "passed": False,
                    "metrics": {"error": f"unknown extension {path.suffix!r}"},
                    "thresholds": {},
                    "verifier": "f3d-pillow",
                }
            )
            continue
        assets.append(
            f3d_verify.verify_render(
                path,
                expected_width=options.width,
                expected_height=options.height,
                family=family,
                background=options.background,
            )
        )
    return {"assets": assets}


def _preview_name(stem: str) -> str:
    """Normalize a stem into ``^[a-z0-9][a-z0-9-]*$`` for image previews."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", stem.lower()).strip("-")
    return cleaned or "render"


def _preview_image(req: Request, path: Path) -> dict[str, Any]:
    """Write ``image.schema.json`` preview metadata for ``f3d.render``."""
    inputs = dict(req.inputs)
    width, height = f3d_verify.image_size(path)
    name = _preview_name(str(inputs.get("name") or path.stem))
    source_label = Path(str(inputs.get("source") or path.name)).name
    up = str(inputs.get("up") or DEFAULT_UP)
    background = str(inputs.get("background") or DEFAULT_BACKGROUND)
    data = {
        "preview": 1,
        "kind": "image",
        "summary": f"{name} · {width}×{height}"[:SUMMARY_MAX],
        "name": name,
        "prompt": f"f3d.render: {source_label} ({up}, {background})",
        "seed": 0,
        "width": width,
        "height": height,
    }
    preview_name = f"{path.name}.preview.json"
    (req.out_dir / preview_name).write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"file": path.name, "preview": preview_name, "images": []}


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write ``<asset>.preview.json`` for every rendered PNG asset."""
    if req.capability != CAP_RENDER:
        raise ValueError(f"unknown capability: {req.capability}")
    req.out_dir.mkdir(parents=True, exist_ok=True)
    return {"assets": [_preview_image(req, Path(path)) for path in req.assets]}


def _doctor_check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """Construct one doctor check entry."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _check_imports() -> dict[str, Any]:
    """Verify Pillow image, difference, and stats modules import cleanly."""
    try:
        pil = importlib.import_module("PIL.Image")
        importlib.import_module("PIL.ImageChops")
        importlib.import_module("PIL.ImageStat")
    except ImportError as exc:
        return _doctor_check("imports", False, str(exc), f3d_bin.FIX_HINT)
    pil_ver = getattr(pil, "__version__", "installed")
    return _doctor_check("imports", True, f"pillow {pil_ver}")


def _check_binary(req: Request) -> tuple[dict[str, Any], Path | None]:
    """Resolve F3D and verify ``f3d --version`` succeeds."""
    try:
        binary = f3d_bin.resolve_binary(req)
        done = f3d_bin.probe_f3d(binary, ["--version"], Path.cwd())
    except RuntimeError as exc:
        return _doctor_check("f3d", False, str(exc), f3d_bin.FIX_HINT), None
    if done.returncode != 0:
        tail = f3d_bin.tail_lines(f"{done.stdout}\n{done.stderr}")
        return (
            _doctor_check(
                "f3d",
                False,
                f"f3d --version exited {done.returncode}: {tail}",
                f3d_bin.FIX_HINT,
            ),
            None,
        )
    text = (done.stdout or done.stderr).strip()
    line = text.splitlines()[0] if text else "f3d"
    return _doctor_check("f3d", True, f"{line} at {binary}"), binary


def _check_readers(binary: Path) -> dict[str, Any]:
    """Verify ``f3d --list-readers`` succeeds and reports available readers."""
    try:
        done = f3d_bin.probe_f3d(binary, ["--no-config", "--list-readers"], Path.cwd())
    except RuntimeError as exc:
        return _doctor_check("readers", False, str(exc), f3d_bin.FIX_HINT)
    if done.returncode != 0:
        tail = f3d_bin.tail_lines(f"{done.stdout}\n{done.stderr}")
        return _doctor_check(
            "readers",
            False,
            f"f3d --list-readers exited {done.returncode}: {tail}",
            f3d_bin.FIX_HINT,
        )
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    if not lines:
        return _doctor_check(
            "readers", False, "f3d --list-readers returned no readers", f3d_bin.FIX_HINT
        )
    return _doctor_check("readers", True, f"{len(lines)} reader lines reported")


def _check_full_render(binary: Path) -> dict[str, Any]:
    """Render an STL cube via stdin/stdout and verify the PNG output."""
    try:
        with tempfile.TemporaryDirectory(prefix="f3d-doctor-") as folder:
            tmp = Path(folder)
            stl = tmp / "doctor.stl"
            stl.write_text(_DOCTOR_STL, encoding="utf-8")
            out_dir = tmp / "out"
            out_dir.mkdir()
            options = f3d_bin.RenderOptions(
                width=DOCTOR_DIM,
                height=DOCTOR_DIM,
                up=DEFAULT_UP,
                background=DEFAULT_BACKGROUND,
            )
            png_bytes = f3d_bin.run_f3d(binary, stl, out_dir, options)
            png_path = out_dir / "doctor.png"
            png_path.write_bytes(png_bytes)
            report = f3d_verify.verify_render(
                png_path,
                expected_width=DOCTOR_DIM,
                expected_height=DOCTOR_DIM,
                family="stl",
                background=DEFAULT_BACKGROUND,
            )
    except (OSError, RuntimeError) as exc:
        return _doctor_check("render", False, str(exc), f3d_bin.FIX_HINT)
    if not report.get("passed"):
        return _doctor_check(
            "render",
            False,
            f"doctor STL render failed verify: {report['metrics']}",
            f3d_bin.FIX_HINT,
        )
    ratio = report["metrics"]["non_bg_ratio"]
    return _doctor_check(
        "render",
        True,
        f"STL stdin/stdout rendered and verified (non_bg_ratio={ratio}, {_manifest_version()})",
    )


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Check Pillow and ``f3d --version``; probe readers and render STL at ``full`` depth."""
    imports_check = _check_imports()
    binary_check, binary = _check_binary(req)
    checks = [imports_check, binary_check]
    if req.depth == "full" and imports_check["ok"] and binary is not None:
        checks.append(_check_readers(binary))
        checks.append(_check_full_render(binary))
    return {"checks": checks}


runner.main()
