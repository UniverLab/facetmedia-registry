"""The d2 package runner: architecture diagrams to verified SVG and PNG.

One verb set on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` stages the ``.d2`` source and its siblings and
renders SVG or PNG with the pinned D2 0.12.0 binary, always forcing the
bundled open ELK layout engine (``--layout elk``); ``verify`` parses SVGs
with ``ElementTree`` (requiring an ``<svg>`` root, layout primitives, and at
least one text label, which proves the layout engine placed content) and
opens PNGs with Pillow; ``preview`` writes ``image.schema.json`` previews;
``doctor`` checks imports and ``d2 --version`` quickly, and compiles a
two-node diagram at ``full`` depth.
"""

from __future__ import annotations

import importlib
import json
import re
import shutil
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))

import d2_bin
from facet_runner_sdk import Request, Runner

runner = Runner()

CAP_DIAGRAM = "d2.diagram"
ENGINE_VERSION = "0.12.0"
LAYOUT = "elk"
TOOL = {"name": "D2", "version": ENGINE_VERSION}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DEFAULT_FORMAT = "svg"
FORMATS = ("svg", "png")
SUMMARY_MAX = 160
DEFAULT_SVG_WIDTH = 800
DEFAULT_SVG_HEIGHT = 600
VIEWBOX_PARTS = 4
MIME = {
    "svg": "image/svg+xml",
    "png": "image/png",
}
_SVG_PRIMITIVES = frozenset(
    {
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "path",
        "text",
        "image",
        "use",
    }
)


def _pil_image() -> Any:
    """Lazily import PIL.Image so doctor reports broken environments cleanly."""
    return importlib.import_module("PIL.Image")


def _manifest_version() -> str:
    """Manifest version string for metadata when needed."""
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


def _checked_format(inputs: Mapping[str, Any]) -> str:
    """Validate diagram ``format`` enum."""
    raw = inputs.get("format", DEFAULT_FORMAT)
    if raw not in FORMATS:
        raise ValueError(f"format: must be 'svg' or 'png', got {raw!r}")
    return str(raw)


def _resolve_source(req: Request, inputs: Mapping[str, Any]) -> Path:
    """Resolve ``source`` relative to ``req.piece_dir`` and ensure it exists."""
    raw = _required_str(inputs, "source")
    candidate = Path(raw)
    resolved = candidate if candidate.is_absolute() else req.piece_dir / candidate
    if not resolved.is_file():
        raise ValueError(f"source: {raw} is not a file beside the piece")
    if resolved.suffix.lower() != ".d2":
        raise ValueError(f"source: {raw} must be a .d2 file")
    return resolved


def _image_size(path: Path) -> tuple[int, int]:
    """Open and fully decode a PNG with Pillow, returning ``(width, height)``."""
    image_mod = _pil_image()
    with image_mod.open(path) as img:
        img.load()
        width, height = img.size
    return int(width), int(height)


def _local(tag: str) -> str:
    """XML tag without namespace."""
    return tag.rsplit("}", 1)[-1]


def _leading_float(raw: Any) -> float | None:
    """Extract leading numeric prefix from an SVG dimension attribute."""
    if not isinstance(raw, str):
        return None
    match = re.match(r"^[0-9]+(?:\.[0-9]+)?", raw.strip())
    return float(match.group(0)) if match else None


def _svg_dimensions(path: Path) -> tuple[int, int]:
    """Read positive integer ``(width, height)`` from an SVG root or viewBox."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return DEFAULT_SVG_WIDTH, DEFAULT_SVG_HEIGHT
    width = _leading_float(root.get("width"))
    height = _leading_float(root.get("height"))
    if width and height and width > 0 and height > 0:
        return max(1, round(width)), max(1, round(height))
    viewbox = (root.get("viewBox") or "").replace(",", " ").split()
    if len(viewbox) == VIEWBOX_PARTS:
        vb_w = _leading_float(viewbox[2])
        vb_h = _leading_float(viewbox[3])
        if vb_w and vb_h and vb_w > 0 and vb_h > 0:
            return max(1, round(vb_w)), max(1, round(vb_h))
    return DEFAULT_SVG_WIDTH, DEFAULT_SVG_HEIGHT


def _diagram_args(staged_main: Path, staged_out: Path) -> list[str]:
    """Build ``d2`` arguments: ELK layout forced, format from the extension."""
    return ["--layout", LAYOUT, staged_main.name, staged_out.name]


def _run_diagram(req: Request, binary: Path) -> dict[str, Any]:
    """Stage the .d2 source, render it with ELK, and record the asset."""
    inputs = dict(req.inputs)
    main = _resolve_source(req, inputs)
    name = _checked_name(inputs)
    fmt = _checked_format(inputs)
    out_name = f"{name}.{fmt}"
    req.out_dir.mkdir(parents=True, exist_ok=True)
    target = req.out_dir / out_name
    with d2_bin.stage_sources(main, req.out_dir) as (stage, staged_main):
        staged_out = stage / out_name
        staged_out.unlink(missing_ok=True)
        done = d2_bin.run_d2(binary, _diagram_args(staged_main, staged_out), stage)
        if done.returncode != 0:
            tail = d2_bin.tail_lines(f"{done.stdout}{done.stderr}")
            raise RuntimeError(f"d2 render failed (exited {done.returncode}):\n{tail}")
        if not staged_out.is_file():
            raise RuntimeError(f"d2 render wrote no {out_name} in the stage")
        shutil.copy2(staged_out, target)
    if fmt == "png":
        width, height = _image_size(target)
        properties: dict[str, Any] = {"width": width, "height": height}
    else:
        width, height = _svg_dimensions(target)
        properties = {"bytes": target.stat().st_size, "width": width, "height": height}
    record = {
        "file": target.name,
        "name": name,
        "kind": "image",
        "mime": MIME[fmt],
        "properties": properties,
        "params": inputs,
        "seed": None,
        "inputs": [str(main)],
    }
    return {"tool": dict(TOOL), "assets": [record]}


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Render the piece's ``.d2`` source into an SVG or PNG asset."""
    if req.capability != CAP_DIAGRAM:
        raise ValueError(f"unknown capability: {req.capability}")
    binary = d2_bin.resolve_binary(req)
    return _run_diagram(req, binary)


def _svg_text_labels(root: ET.Element) -> int:
    """Count ``<text>`` elements carrying non-blank labels."""
    labels = 0
    for elem in root.iter():
        if _local(elem.tag) != "text":
            continue
        if (elem.text or "").strip():
            labels += 1
    return labels


def _verify_svg(path: Path) -> dict[str, Any]:
    """Verify an SVG parses, has an ``<svg>`` root, primitives, and labels."""
    thresholds = {"primitives_min": 1, "labels_min": 1}
    try:
        root = ET.parse(path).getroot()
        primitives = sum(1 for elem in root.iter() if _local(elem.tag) in _SVG_PRIMITIVES)
        labels = _svg_text_labels(root)
    except (OSError, ValueError, ET.ParseError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "d2-elk",
        }
    size = path.stat().st_size
    passed = _local(root.tag) == "svg" and size > 0 and primitives > 0 and labels > 0
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {"primitives": primitives, "labels": labels, "bytes": size},
        "thresholds": thresholds,
        "verifier": "d2-elk",
    }


def _verify_png(path: Path) -> dict[str, Any]:
    """Verify a PNG decodes with Pillow and has positive dimensions."""
    try:
        width, height = _image_size(path)
    except Exception as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": {"width_min": 1, "height_min": 1},
            "verifier": "pillow",
        }
    return {
        "file": path.name,
        "passed": width > 0 and height > 0,
        "metrics": {"width": width, "height": height},
        "thresholds": {"width_min": 1, "height_min": 1},
        "verifier": "pillow",
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Verify every produced diagram without touching ``.d2`` sources."""
    assets = []
    for raw in req.assets:
        path = Path(raw)
        suffix = path.suffix.lower()
        if suffix == ".svg":
            assets.append(_verify_svg(path))
        elif suffix == ".png":
            assets.append(_verify_png(path))
        else:
            assets.append(
                {
                    "file": path.name,
                    "passed": False,
                    "metrics": {"error": f"unknown extension {path.suffix!r}"},
                    "thresholds": {},
                    "verifier": "d2",
                }
            )
    return {"assets": assets}


def _preview_name(stem: str) -> str:
    """Normalize a stem into ``^[a-z0-9][a-z0-9-]*$`` for image previews."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", stem.lower()).strip("-")
    return cleaned or "diagram"


def _preview_image(req: Request, path: Path) -> dict[str, Any]:
    """Write ``image.schema.json`` preview metadata for ``d2.diagram``."""
    inputs = dict(req.inputs)
    fmt = path.suffix.lower().lstrip(".") or _checked_format(inputs)
    width, height = _image_size(path) if fmt == "png" else _svg_dimensions(path)
    name = _preview_name(str(inputs.get("name") or path.stem))
    source_label = Path(str(inputs.get("source") or path.name)).name
    data = {
        "preview": 1,
        "kind": "image",
        "summary": f"{name} · {width}×{height}"[:SUMMARY_MAX],
        "name": name,
        "prompt": f"d2.diagram: {source_label} ({fmt})",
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
    """Write ``<asset>.preview.json`` for every diagram asset."""
    if req.capability != CAP_DIAGRAM:
        raise ValueError(f"unknown capability: {req.capability}")
    req.out_dir.mkdir(parents=True, exist_ok=True)
    return {"assets": [_preview_image(req, Path(path)) for path in req.assets]}


def _doctor_check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """Construct one doctor check entry."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _check_imports() -> dict[str, Any]:
    """Verify ``PIL.Image`` imports cleanly."""
    try:
        pil = _pil_image()
    except ImportError as exc:
        return _doctor_check("imports", False, str(exc), d2_bin.FIX_HINT)
    pil_ver = getattr(pil, "__version__", "installed")
    return _doctor_check("imports", True, f"pillow {pil_ver}")


def _check_binary(req: Request) -> tuple[dict[str, Any], Path | None]:
    """Resolve D2 and verify ``d2 --version`` succeeds."""
    try:
        binary = d2_bin.resolve_binary(req)
        done = d2_bin.run_d2(
            binary,
            ["--version"],
            Path.cwd(),
            timeout_s=d2_bin.PROBE_TIMEOUT_S,
        )
    except RuntimeError as exc:
        return _doctor_check("d2", False, str(exc), d2_bin.FIX_HINT), None
    if done.returncode != 0:
        tail = d2_bin.tail_lines(f"{done.stdout}{done.stderr}")
        return (
            _doctor_check(
                "d2",
                False,
                f"d2 --version exited {done.returncode}: {tail}",
                d2_bin.FIX_HINT,
            ),
            None,
        )
    line = (
        (done.stdout or done.stderr).strip().splitlines()[0]
        if (done.stdout or done.stderr).strip()
        else "d2"
    )
    return _doctor_check("d2", True, f"{line} at {binary}"), binary


def _check_full_compile(binary: Path) -> dict[str, Any]:
    """Compile a minimal two-node D2 diagram and verify its SVG labels."""
    try:
        with tempfile.TemporaryDirectory(prefix="d2-doctor-") as folder:
            tmp = Path(folder)
            src = tmp / "doctor.d2"
            src.write_text("doctor-a -> doctor-b: hello\n", encoding="utf-8")
            out = tmp / "out"
            out.mkdir()
            with d2_bin.stage_sources(src, out) as (stage, staged_main):
                staged_out = stage / "doctor.svg"
                done = d2_bin.run_d2(binary, _diagram_args(staged_main, staged_out), stage)
                if done.returncode != 0:
                    tail = d2_bin.tail_lines(f"{done.stdout}{done.stderr}")
                    raise RuntimeError(f"d2 render exited {done.returncode}:\n{tail}")
                report = _verify_svg(staged_out)
    except (OSError, RuntimeError) as exc:
        return _doctor_check("compile", False, str(exc), d2_bin.FIX_HINT)
    if not report.get("passed"):
        return _doctor_check(
            "compile", False, f"doctor SVG failed verify: {report['metrics']}", d2_bin.FIX_HINT
        )
    labels = report["metrics"].get("labels", 0)
    return _doctor_check(
        "compile",
        True,
        f"2-node diagram compiled and verified ({labels} labels, {_manifest_version()})",
    )


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Check Python imports and D2 binary; compile 2 nodes at ``full`` depth."""
    imports_check = _check_imports()
    binary_check, binary = _check_binary(req)
    checks = [imports_check, binary_check]
    if req.depth == "full" and imports_check["ok"] and binary is not None:
        checks.append(_check_full_compile(binary))
    return {"checks": checks}


runner.main()
