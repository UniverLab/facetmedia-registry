"""Units, sizes and geometry from the engine's JSON, in millimetres.

The engine reports ``parts`` (a mapping from part name to its numbers) in the
script's own units. A script that says ``units("mm")``, ``"cm"``, ``"m"`` or
``"in"`` sets the factor to millimetres; a script that says nothing is in
metres. Any other unit refuses the run before the engine starts.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from bob_engine import BobError

#: The one-line ``units("...")`` call the runner reads from the script.
UNITS_RE = re.compile(r'^\s*units\(\s*"([a-z]+)"\s*\)', re.MULTILINE)
#: Millimetres per script unit; no call means metres.
FACTORS: dict[str, float] = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}
DEFAULT_UNIT = "m"
#: The largest image a render may ask for: width and height, and pixels in all.
MAX_SIDE = 8192
MAX_HEIGHT = 4096
MAX_PIXELS = MAX_SIDE * MAX_HEIGHT
SIZE_RE = re.compile(r"^([0-9]{2,4})x([0-9]{2,4})$")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
#: The bytes a PNG reads for its signature and IHDR size.
PNG_HEADER_BYTES = 24


def script_factor(text: str) -> float:
    """The millimetre factor of the script's ``units(...)`` call."""
    match = UNITS_RE.search(text)
    unit = match.group(1) if match else DEFAULT_UNIT
    if unit not in FACTORS:
        raise ValueError(
            f'bob: units("{unit}") is not supported by this package (use mm, cm, m or in)'
        )
    return FACTORS[unit]


def parse_size(text: str) -> tuple[int, int]:
    """``WxH`` as integers, refused when it is above the largest render."""
    match = SIZE_RE.fullmatch(text)
    if match is None:
        raise ValueError(f"bob: size {text} is not WIDTHxHEIGHT (for example 640x360)")
    width, height = int(match.group(1)), int(match.group(2))
    if width > MAX_SIDE or height > MAX_HEIGHT or width * height > MAX_PIXELS:
        raise ValueError(f"bob: size {text} is above the 8192x4096 pixels in all")
    return width, height


def png_size(data: bytes) -> tuple[int, int] | None:
    """Width and height from the PNG IHDR chunk, or None when not a PNG."""
    if data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR" or len(data) < PNG_HEADER_BYTES:
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _parts(payload: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """The engine's parts as (name, numbers) pairs; none is a named refusal."""
    parts = payload.get("parts") or {}
    if not isinstance(parts, Mapping) or not parts:
        raise BobError("bob: nothing to render: the script makes no part")
    return [(str(name), part) for name, part in parts.items()]


def require_watertight(payload: Mapping[str, Any]) -> None:
    """Every part must be watertight; the first leaking part is named."""
    for name, part in _parts(payload):
        if part.get("watertight") is True:
            continue
        detail = {
            key: part[key]
            for key in ("components", "boundary_edges", "non_manifold_edges", "open_at")
            if key in part
        }
        extra = f" ({json.dumps(detail, sort_keys=True)})" if detail else ""
        raise BobError(f"bob: part {name} is not watertight{extra}")


def measure(payload: Mapping[str, Any], factor: float) -> dict[str, Any]:
    """Volume, bounding box, faces and parts in millimetres, plus validity."""
    parts = _parts(payload)
    lows = [min(float(part["bbox_min"][axis]) for _, part in parts) for axis in range(3)]
    highs = [max(float(part["bbox_max"][axis]) for _, part in parts) for axis in range(3)]
    volume = sum(float(part["volume"]) for _, part in parts)
    return {
        "volume_mm3": volume * factor**3,
        "bbox_mm": [(high - low) * factor for low, high in zip(lows, highs, strict=True)],
        "faces": sum(int(part["faces"]) for _, part in parts),
        "solids": len(parts),
        "valid": all(part.get("watertight") is True for _, part in parts),
    }
