"""The unlimited-svg package runner: semantic image-to-SVG vectorization on CPU.

Written on the runner SDK (``facet_runner_sdk``, copied into every
environment). Four verbs: ``run`` vectorizes the piece's ``image`` (PNG,
JPEG or WebP) into ``<name>.svg`` with Unlimited-SVG via ``transformers``
(MoE with 0.5B active parameters in BF16) and records the measured raster
size and MIT license, ``verify`` parses each SVG with ElementTree and
checks its ``svg`` root, byte size and editable elements (``<path>`` plus
``<text>``, while also reporting ``<g>`` group counts), ``preview``
writes the image kind's fields for each asset, and ``doctor`` checks the
``transformers``, ``torch`` and Pillow imports plus a tiny synthetic
diagram vectorization.

Heavy imports go through ``importlib`` inside the functions, so the pure
XML side (verify) still answers when ``transformers`` or ``torch`` is
broken.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from facet_runner_sdk import Request, Runner

runner = Runner()

#: The runner labels deterministic records with seed 0.
SEED = 0
#: Accepted source raster formats.
SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
#: Synthetic diagram size used by doctor full depth.
DOCTOR_SIZE = 64
#: Hugging Face identifier for Unlimited-SVG (MIT license).
MODEL_ID = "baidu/Unlimited-SVG"
#: Multimodal prompt expected by Unlimited-SVG.
PROMPT = "<image> SVG:"
#: License recorded for Unlimited-SVG outputs.
LICENSE = "MIT"
#: Generation budget for long structured SVGs.
MAX_NEW_TOKENS = 4096
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SVG_BLOCK = re.compile(r"<svg\b[\s\S]*</svg>", re.IGNORECASE)
PULL_FIX = "facet pull unlimited-svg"


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the tool identity."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _image(params: dict[str, Any], req: Request) -> Path:
    """The piece's source raster, resolved against the piece directory."""
    raw = params.get("image")
    if not raw:
        raise ValueError("the piece has no image")
    path = Path(str(raw))
    if not path.is_absolute():
        path = req.piece_dir / path
    if not path.is_file():
        raise ValueError(f"{path}: no such image")
    if path.suffix.lower() not in SUFFIXES:
        raise ValueError(
            f"{path}: unlimited-svg vectorizes png, jpg, jpeg or webp, not {path.suffix!r}"
        )
    return path


def _name(params: dict[str, Any]) -> str:
    """The asset base name; the runner writes ``<name>.svg``."""
    raw = params.get("name")
    if not raw:
        raise ValueError("the piece has no name")
    name = str(raw)
    if _NAME.fullmatch(name) is None:
        raise ValueError(f"name {name!r} must match ^[a-z0-9][a-z0-9-]*$")
    return name


def _raster_size(path: Path) -> tuple[int, int]:
    """The source raster's pixel size, read with Pillow."""
    pil_image = importlib.import_module("PIL.Image")
    with pil_image.open(path) as image:
        return int(image.width), int(image.height)


def _generated_text(outputs: Any) -> str:
    """Extract the generated text string from a transformers pipeline output."""
    if isinstance(outputs, str):
        return outputs
    if isinstance(outputs, list) and outputs:
        first = outputs[0]
        if isinstance(first, dict) and "generated_text" in first:
            generated = first["generated_text"]
            if isinstance(generated, list) and generated:
                last = generated[-1]
                if isinstance(last, dict):
                    return str(last.get("content", ""))
            return str(generated)
        if isinstance(first, str):
            return first
    raise ValueError(f"unexpected pipeline output shape: {type(outputs).__name__}")


def _extract_svg(raw: str) -> str:
    """Return the embedded ``<svg>...</svg>`` block when present, else stripped text."""
    text = raw.strip()
    match = _SVG_BLOCK.search(text)
    if match is not None:
        return match.group(0)
    return text


def _trace(source: Path, out: Path) -> None:
    """Vectorize the raster into an editable SVG using transformers pipeline."""
    transformers = importlib.import_module("transformers")
    torch = importlib.import_module("torch")
    pil_image = importlib.import_module("PIL.Image")
    pipe = transformers.pipeline(
        "image-text-to-text",
        model=MODEL_ID,
        torch_dtype=getattr(torch, "bfloat16", None),
        device_map="cpu",
    )
    with pil_image.open(source) as image:
        rgb = image.convert("RGB")
        outputs = pipe(rgb, text=PROMPT, max_new_tokens=MAX_NEW_TOKENS)
    svg = _extract_svg(_generated_text(outputs))
    out.write_text(svg, encoding="utf-8")


def _asset(
    path: Path, name: str, params: dict[str, Any], width: int, height: int
) -> dict[str, Any]:
    """One output record: the SVG beside raster size, model id and MIT license."""
    return {
        "file": path.name,
        "name": name,
        "kind": "image",
        "mime": "image/svg+xml",
        "properties": {
            "width": width,
            "height": height,
            "license": LICENSE,
            "model": MODEL_ID,
        },
        "params": {
            "image": str(params.get("image", "")),
            "name": name,
            "license": LICENSE,
        },
        "seed": SEED,
        "inputs": [str(params.get("image", ""))],
    }


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    source = _image(params, req)
    name = _name(params)
    width, height = _raster_size(source)
    out = req.out_dir / f"{name}.svg"
    _trace(source, out)
    return {"tool": _tool(), "assets": [_asset(out, name, params, width, height)]}


def _local(tag: str) -> str:
    """The tag without its XML namespace, so ``<svg`` matches namespaced roots."""
    return tag.rsplit("}", 1)[-1]


def _parse_svg(path: Path) -> tuple[str, dict[str, int], int]:
    """The SVG's root name, editable element counts and byte size; raises when unreadable."""
    size = path.stat().st_size
    root = ET.parse(path).getroot()
    counts = {"group_count": 0, "path_count": 0, "text_count": 0}
    for element in root.iter():
        local = _local(element.tag)
        if local == "g":
            counts["group_count"] += 1
        elif local == "path":
            counts["path_count"] += 1
        elif local == "text":
            counts["text_count"] += 1
    return _local(root.tag), counts, size


def _verify_asset(path: Path) -> dict[str, Any]:
    """The file parses as XML with an ``svg`` root, bytes and editable elements."""
    thresholds: dict[str, Any] = {"min_bytes": 1, "min_editable_elements": 1}
    try:
        root, counts, size = _parse_svg(path)
    except (OSError, ValueError, ET.ParseError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc), "license": LICENSE},
            "thresholds": thresholds,
            "verifier": "unlimited-svg",
        }
    editable = counts["path_count"] + counts["text_count"]
    passed = root == "svg" and size > 0 and editable >= 1
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {
            "root": root,
            "bytes": size,
            "group_count": counts["group_count"],
            "path_count": counts["path_count"],
            "text_count": counts["text_count"],
            "editable_elements": editable,
            "license": LICENSE,
        },
        "thresholds": thresholds,
        "verifier": "unlimited-svg",
    }


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    return {"assets": [_verify_asset(path) for path in req.assets]}


def _preview_data(path: Path, width: int, height: int, prompt: str) -> dict[str, Any]:
    """The image schema's fields; the size is measured from the source raster."""
    name = path.stem
    return {
        "preview": 1,
        "kind": "image",
        "summary": f"{name} · {width}×{height}"[:160],
        "name": name,
        "prompt": prompt,
        "seed": SEED,
        "width": width,
        "height": height,
    }


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    params = dict(req.inputs)
    raw = params.get("image")
    stem = Path(str(raw)).stem if raw else ""
    prompt = f"vectorize of {stem}" if stem else "vectorize"
    width, height = _raster_size(_image(params, req))
    entries = []
    for path in req.assets:
        data = _preview_data(path, width, height, prompt)
        preview_name = f"{path.name}.preview.json"
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _doctor_imports() -> dict[str, Any]:
    """transformers, torch and Pillow import, with versions."""
    found: list[str] = []
    broken: list[str] = []
    for module_name in ("transformers", "torch", "PIL.Image"):
        try:
            module = importlib.import_module(module_name)
            found.append(f"{module_name} {getattr(module, '__version__', 'unknown')}")
        except Exception as exc:  # one broken import must not hide the others
            broken.append(f"{module_name}: {exc}")
    if broken:
        return _check("imports", False, "; ".join(broken), PULL_FIX)
    return _check("imports", True, ", ".join(found))


def _diagram_fixture(path: Path) -> None:
    """A small synthetic diagram PNG: grid lines, two boxes and a connecting arrow."""
    pil_image = importlib.import_module("PIL.Image")
    pil_draw = importlib.import_module("PIL.ImageDraw")
    image = pil_image.new("RGB", (DOCTOR_SIZE, DOCTOR_SIZE), (255, 255, 255))
    draw = pil_draw.Draw(image)
    for step in range(0, DOCTOR_SIZE, 16):
        draw.line((step, 0, step, DOCTOR_SIZE), fill=(230, 234, 240))
        draw.line((0, step, DOCTOR_SIZE, step), fill=(230, 234, 240))
    draw.rectangle((4, 20, 24, 44), fill=(37, 99, 235), outline=(15, 23, 42))
    draw.rectangle((40, 20, 60, 44), fill=(16, 185, 129), outline=(15, 23, 42))
    draw.line((24, 32, 40, 32), fill=(15, 23, 42), width=2)
    draw.polygon([(40, 32), (35, 28), (35, 36)], fill=(15, 23, 42))
    image.save(path)


def _doctor_trace() -> dict[str, Any]:
    """A tiny synthetic diagram PNG vectorizes to an SVG with editable elements."""
    try:
        with tempfile.TemporaryDirectory(prefix="unlimited-svg-doctor-") as folder:
            source = Path(folder) / "doctor.png"
            out = Path(folder) / "doctor.svg"
            _diagram_fixture(source)
            _trace(source, out)
            root, counts, _size = _parse_svg(out)
    except Exception as exc:
        return _check("trace", False, str(exc), PULL_FIX)
    editable = counts["path_count"] + counts["text_count"]
    if root != "svg" or editable < 1:
        return _check(
            "trace",
            False,
            "the synthetic vectorize output holds no editable <path> or <text>",
            PULL_FIX,
        )
    return _check(
        "trace",
        True,
        f"64x64 diagram: {counts['path_count']} paths, {counts['text_count']} texts",
    )


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_imports()]
    if req.depth == "full":
        checks.append(_doctor_trace())
    return {"checks": checks}


runner.main()
