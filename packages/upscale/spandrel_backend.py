"""Spandrel backend: SPAN, RealPLKSR and HAT super-resolution through torch on CPU.

Torch and spandrel are imported inside functions, so this module loads on machines
without them. ``available`` reports whether the backend can run and, when it cannot,
the reason ``doctor`` shows. The seedvr2 path in ``runner.py`` never imports this module's
torch code, so it keeps working with no Python ML stack.

Architecture names are what spandrel itself reports: RealPLKSR checkpoints load
under spandrel's ``PLKSR`` architecture (tagged ``Real``), so ``realplksr-x4`` maps
to ``PLKSR`` and additionally requires the ``Real`` tag to reject plain PLKSR
weights passed under the wrong model id.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
from pathlib import Path
from typing import Any

from PIL import Image

BACKEND_NAME = "spandrel"
BACKEND_MODELS: dict[str, str] = {"span-x4": "SPAN", "realplksr-x4": "PLKSR", "hat-x4": "HAT"}
MODEL_TAGS: dict[str, tuple[str, ...]] = {"realplksr-x4": ("Real",)}
NATIVE_SCALE = 4
TILE = 256
REQUIRED_MODULES = ("torch", "spandrel")


def _missing_module() -> str:
    for module in REQUIRED_MODULES:
        if importlib.util.find_spec(module) is None:
            return module
    return ""


def _version(dist: str) -> str:
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def available() -> tuple[bool, str]:
    """Return ``(True, "torch X")`` if torch and spandrel exist, else ``(False, reason)``."""
    missing = _missing_module()
    if missing:
        return False, f"{missing} not installed"
    return True, f"torch {_version('torch')}"


def _import(module: str) -> Any:
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise RuntimeError(f"{module} not importable: {exc}") from exc


def load(path: Path, model: str) -> Any:
    """Load ``model``'s checkpoint with spandrel on CPU, rejecting other architectures.

    The descriptor is returned in eval mode, matching spandrel's documented
    inference usage. Every load failure becomes a ``RuntimeError`` with the
    reason, so a Spandrel model is never silently replaced by another model.
    """
    try:
        arch = BACKEND_MODELS[model]
    except KeyError as exc:
        raise RuntimeError(f"{model}: no Spandrel architecture mapped") from exc
    torch = _import("torch")
    spandrel = _import("spandrel")
    try:
        loader = spandrel.ModelLoader(device=torch.device("cpu"))
        descriptor = loader.load_from_file(str(path))
    except Exception as exc:
        raise RuntimeError(f"{path.name}: spandrel cannot load checkpoint: {exc}") from exc
    found = str(descriptor.architecture.name)
    if found != arch:
        raise RuntimeError(
            f"{path.name}: expected {model} ({arch}) weights, spandrel found {found}"
        )
    for tag in MODEL_TAGS.get(model, ()):
        if tag not in descriptor.tags:
            raise RuntimeError(
                f"{path.name}: expected {model} weights with tag {tag!r}, "
                f"spandrel found tags {list(descriptor.tags)}"
            )
    if int(descriptor.scale) != NATIVE_SCALE:
        raise RuntimeError(
            f"{path.name}: expected a {NATIVE_SCALE}x model, got {descriptor.scale}x"
        )
    return descriptor.eval()


def upscale(model_path: Path, model: str, src: Path, dst: Path) -> None:
    """Upscale ``src`` with ``model`` by native 4x in ``TILE``-pixel tiles; write PNG ``dst``."""
    torch = _import("torch")
    descriptor = load(model_path, model)
    with Image.open(src) as img:
        rgb = img.convert("RGB")
    width, height = rgb.size
    with torch.no_grad():
        raw_bytes = bytearray(rgb.tobytes())
        pixels = torch.frombuffer(raw_bytes, dtype=torch.uint8)
        image = pixels.reshape(1, height, width, 3).permute(0, 3, 1, 2).float() / 255.0
        out = torch.zeros(1, 3, height * NATIVE_SCALE, width * NATIVE_SCALE)
        for top in range(0, height, TILE):
            for left in range(0, width, TILE):
                tile = image[:, :, top : top + TILE, left : left + TILE]
                sr = descriptor(tile)
                out[
                    :,
                    :,
                    top * NATIVE_SCALE : (top + tile.shape[2]) * NATIVE_SCALE,
                    left * NATIVE_SCALE : (left + tile.shape[3]) * NATIVE_SCALE,
                ] = sr
        raw = out.clamp(0.0, 1.0).mul(255).to(torch.uint8).permute(0, 2, 3, 1).reshape(-1).tolist()
    Image.frombytes("RGB", (width * NATIVE_SCALE, height * NATIVE_SCALE), bytes(raw)).save(
        dst, format="PNG"
    )
