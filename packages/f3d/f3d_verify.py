"""Per-format PNG verification for headless F3D renders.

Checks the PNG magic header, decodes pixels with Pillow ``load()``, verifies
expected ``(width, height)`` dimensions, and measures ``ImageStat`` stddev
and non-background pixel ratio against format-family thresholds.
"""

from __future__ import annotations

import importlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
BG_TOLERANCE = 4


@dataclass(frozen=True)
class FormatThreshold:
    """Minimum non-background coverage ratio and channel stddev for one family."""

    non_bg_min: float
    stddev_min: float


DEFAULT_THRESHOLD = FormatThreshold(non_bg_min=0.002, stddev_min=1.0)

FORMAT_THRESHOLDS: dict[str, FormatThreshold] = {
    "gltf": FormatThreshold(non_bg_min=0.002, stddev_min=1.0),
    "step": FormatThreshold(non_bg_min=0.002, stddev_min=1.0),
    "stl": FormatThreshold(non_bg_min=0.002, stddev_min=1.0),
    "obj": FormatThreshold(non_bg_min=0.002, stddev_min=1.0),
    "fcstd": FormatThreshold(non_bg_min=0.002, stddev_min=1.0),
    "ifc": FormatThreshold(non_bg_min=0.002, stddev_min=1.0),
    "pointcloud": FormatThreshold(non_bg_min=0.0002, stddev_min=0.2),
}


def _pil_modules() -> tuple[Any, Any, Any]:
    """Lazily import ``PIL.Image``, ``PIL.ImageChops``, and ``PIL.ImageStat``."""
    return (
        importlib.import_module("PIL.Image"),
        importlib.import_module("PIL.ImageChops"),
        importlib.import_module("PIL.ImageStat"),
    )


def image_size(path: Path) -> tuple[int, int]:
    """Decode ``path`` with Pillow and return ``(width, height)``."""
    image_mod, _chops, _stat = _pil_modules()
    with image_mod.open(path) as img:
        img.load()
        width, height = img.size
    return int(width), int(height)


def _has_png_magic(path: Path) -> bool:
    """Whether ``path`` starts with the 8-byte PNG signature."""
    try:
        with path.open("rb") as handle:
            return handle.read(len(PNG_MAGIC)) == PNG_MAGIC
    except OSError:
        return False


def _corner_background(rgb: Any) -> tuple[int, int, int]:
    """Pick the background RGB triple from the four corners of ``rgb``."""
    width, height = rgb.size
    coords = (
        (0, 0),
        (max(0, width - 1), 0),
        (0, max(0, height - 1)),
        (max(0, width - 1), max(0, height - 1)),
    )
    samples = [tuple(int(c) for c in rgb.getpixel(pt)[:3]) for pt in coords]
    most_common = Counter(samples).most_common(1)[0][0]
    return (most_common[0], most_common[1], most_common[2])


def _measure_solid(img: Any, image_mod: Any, chops_mod: Any, stat_mod: Any) -> tuple[float, float]:
    """Measure ``(non_bg_ratio, max_channel_stddev)`` for a solid-background image."""
    rgb = img.convert("RGB")
    width, height = rgb.size
    total = width * height
    bg_color = _corner_background(rgb)
    bg_img = image_mod.new("RGB", (width, height), bg_color)
    r_ch, g_ch, b_ch = chops_mod.difference(rgb, bg_img).split()
    max_diff = chops_mod.lighter(r_ch, chops_mod.lighter(g_ch, b_ch))
    hist = max_diff.histogram()
    bg_count = sum(hist[: BG_TOLERANCE + 1])
    non_bg_ratio = (total - bg_count) / total if total else 0.0
    stddev = max(float(val) for val in stat_mod.Stat(rgb).stddev)
    return non_bg_ratio, stddev


def _measure_transparent(img: Any, stat_mod: Any) -> tuple[float, float]:
    """Measure ``(non_bg_ratio, max_channel_stddev)`` for a transparent-alpha image."""
    if "A" not in img.getbands():
        raise ValueError("transparent render has no alpha channel")
    width, height = img.size
    total = width * height
    alpha_hist = img.getchannel("A").histogram()
    non_bg_ratio = (total - alpha_hist[0]) / total if total else 0.0
    rgb = img.convert("RGB")
    stddev = max(float(val) for val in stat_mod.Stat(rgb).stddev)
    return non_bg_ratio, stddev


def _failure(
    path: Path,
    error: str,
    threshold: FormatThreshold,
    expected_size: tuple[int | None, int | None],
) -> dict[str, Any]:
    """Build a failed verification payload."""
    thresholds: dict[str, Any] = {
        "non_bg_min": threshold.non_bg_min,
        "stddev_min": threshold.stddev_min,
    }
    if expected_size[0] is not None and expected_size[1] is not None:
        thresholds["width"] = expected_size[0]
        thresholds["height"] = expected_size[1]
    return {
        "file": path.name,
        "passed": False,
        "metrics": {"error": error},
        "thresholds": thresholds,
        "verifier": "f3d-pillow",
    }


def verify_render(
    path: Path,
    *,
    expected_width: int | None,
    expected_height: int | None,
    family: str,
    background: str = "solid",
) -> dict[str, Any]:
    """Verify one rendered PNG against magic header, dimensions, and content thresholds."""
    threshold = FORMAT_THRESHOLDS.get(family, DEFAULT_THRESHOLD)
    expected_size = (expected_width, expected_height)
    if not _has_png_magic(path):
        return _failure(path, "missing or invalid PNG magic bytes", threshold, expected_size)
    try:
        image_mod, chops_mod, stat_mod = _pil_modules()
        with image_mod.open(path) as img:
            img.load()
            if img.format != "PNG":
                return _failure(path, f"unexpected format {img.format!r}", threshold, expected_size)
            width, height = int(img.size[0]), int(img.size[1])
            if width <= 0 or height <= 0:
                return _failure(
                    path, f"invalid dimensions {width}x{height}", threshold, expected_size
                )
            if background == "transparent":
                non_bg_ratio, stddev = _measure_transparent(img, stat_mod)
            else:
                non_bg_ratio, stddev = _measure_solid(img, image_mod, chops_mod, stat_mod)
    except Exception as exc:
        return _failure(path, str(exc), threshold, expected_size)

    size_ok = (expected_width is None or width == expected_width) and (
        expected_height is None or height == expected_height
    )
    passed = size_ok and non_bg_ratio >= threshold.non_bg_min and stddev >= threshold.stddev_min
    thresholds: dict[str, Any] = {
        "non_bg_min": threshold.non_bg_min,
        "stddev_min": threshold.stddev_min,
    }
    if expected_width is not None and expected_height is not None:
        thresholds["width"] = expected_width
        thresholds["height"] = expected_height
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {
            "width": width,
            "height": height,
            "non_bg_ratio": round(non_bg_ratio, 6),
            "stddev": round(stddev, 4),
            "family": family,
            "background": background,
        },
        "thresholds": thresholds,
        "verifier": "f3d-pillow",
    }
