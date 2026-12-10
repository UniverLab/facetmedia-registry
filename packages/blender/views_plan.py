"""The validated plan for ``blender.views``: names, sizes and named cameras.

Split from ``views`` when that module neared the file-size floor: the piece's
``Plan``, its ``plan`` validation and every helper the validation owns live
here, so ``views`` keeps only the run, verify, preview and script verbs.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

#: Asset and view names, shared with the other capabilities.
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: A ``#rrggbb`` colour, as the manifest declares it.
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
#: The model inputs this capability opens: an OBJ or a GLB.
MODEL_SUFFIXES = (".obj", ".glb")
#: The four view types the piece may ask for.
VIEW_TYPES = ("aerial", "pedestrian", "axo", "camera")
#: The render size facet owns, exactly as for ``scene``.
WIDTH = 1920
HEIGHT = 1080
PIXEL_MIN = 64
PIXEL_MAX = 4096
#: The lens the framing views share with an explicit camera's default.
LENS = 28.0
LENS_MIN = 8.0
LENS_MAX = 200.0
#: True isometric elevation, ``atan(1/sqrt(2))`` in degrees.
AXO_ELEVATION = 35.264
#: The compass and height the framing views assume when the piece is silent.
AERIAL_AZIMUTH = 35.0
AERIAL_ELEVATION = 35.0
AXO_AZIMUTH = 45.0
EYE_HEIGHT = 1.6
#: A pedestrian stands back twice the largest horizontal extent.
PEDESTRIAN_FACTOR = 2.0
#: Every framing view leaves a 10 percent margin around the model.
MARGIN = 1.1
#: A ``[x, y, z]`` triple everywhere a position or target is asked for.
TRIPLET_SIZE = 3
#: Aerial heights below a rooftop or above a near-nadir view frame nothing.
ELEVATION_MIN = 5.0
ELEVATION_MAX = 85.0


@dataclass(frozen=True)
class Plan:
    """One run's named cameras: the model, its dressing and every view."""

    name: str
    model: str
    terrain: str | None
    extra: list[str]
    mode: str
    materials: list[dict[str, Any]]
    lights: list[dict[str, Any]]
    width: int
    height: int
    views: list[dict[str, Any]]


def plan(params: dict[str, Any]) -> Plan:
    """The piece's named cameras, validated and defaulted; files unchecked."""
    name = str(params.get("name") or "")
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"name {name!r}: must match {NAME_RE.pattern}")
    mode = str(params.get("mode") or "clay")
    if mode not in ("clay", "colour"):
        raise ValueError(f"mode {mode!r}: must be clay or colour")
    terrain = params.get("terrain")
    return Plan(
        name=name,
        model=str(params.get("model") or ""),
        terrain=str(terrain) if terrain else None,
        extra=[str(entry.get("model") or "") for entry in _entries(params, "extra")],
        mode=mode,
        materials=_materials(params.get("materials") or []),
        lights=_lights(params.get("lights") or []),
        width=_pixels(params.get("width", WIDTH), "width"),
        height=_pixels(params.get("height", HEIGHT), "height"),
        views=_views(params.get("views")),
    )


def _entries(params: dict[str, Any], field: str) -> list[dict[str, Any]]:
    """The object list of one array input; anything else is refused."""
    raw = params.get(field)
    if raw is None:
        return []
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError(f"{field}: must be a list of objects")
    return [dict(item) for item in raw]


def _pixels(value: Any, field: str) -> int:
    """One render size inside the scene's own limits."""
    try:
        size = int(str(value) if isinstance(value, bool) else value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"{field} {value!r}: must be an integer") from None
    if isinstance(value, bool) or not PIXEL_MIN <= size <= PIXEL_MAX:
        raise ValueError(f"{field} {value!r}: must be {PIXEL_MIN}..{PIXEL_MAX}")
    return size


def _materials(raw: Any) -> list[dict[str, Any]]:
    """The colour entries, each with its layer, colour and finish."""
    entries = raw if isinstance(raw, list) else None
    if entries is None or any(not isinstance(item, dict) for item in entries):
        raise ValueError("materials: must be a list of objects")
    dressed = []
    for index, item in enumerate(entries):
        layer = str(item.get("layer") or "")
        if not layer:
            raise ValueError(f"materials[{index}]: a layer is required")
        kind = str(item.get("kind") or "matte")
        if kind not in ("matte", "glass", "metal"):
            raise ValueError(f"materials[{index}]: kind {kind!r} must be matte, glass or metal")
        dressed.append({"layer": layer, "colour": _colour(item.get("colour"), index), "kind": kind})
    return dressed


def _colour(value: Any, index: int) -> str:
    """One ``#rrggbb`` layer colour."""
    text = str(value or "")
    if not COLOUR_RE.fullmatch(text):
        raise ValueError(f"materials[{index}]: colour {value!r} must be #rrggbb")
    return text


def _lights(raw: Any) -> list[dict[str, Any]]:
    """The point lamps, each with a position, watts and colour."""
    entries = raw if isinstance(raw, list) else None
    if entries is None or any(not isinstance(item, dict) for item in entries):
        raise ValueError("lights: must be a list of objects")
    lamps = []
    for index, item in enumerate(entries):
        try:
            watts = float(item.get("watts"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValueError(
                f"lights[{index}]: watts {item.get('watts')!r} must be a number"
            ) from None
        if not math.isfinite(watts):
            raise ValueError(f"lights[{index}]: watts must be finite")
        colour = str(item.get("colour") or "#ffffff")
        if not COLOUR_RE.fullmatch(colour):
            raise ValueError(f"lights[{index}]: colour {colour!r} must be #rrggbb")
        lamps.append(
            {
                "position": _triplet(item.get("position"), f"lights[{index}].position"),
                "watts": watts,
                "colour": colour,
            }
        )
    return lamps


def _triplet(value: Any, field: str) -> list[float]:
    """Three finite metres ``[x, y, z]``."""
    if not isinstance(value, (list, tuple)) or len(value) != TRIPLET_SIZE:
        raise ValueError(f"{field}: must be three numbers [x, y, z]")
    try:
        point = [float(part) for part in value]  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"{field}: must be three numbers [x, y, z]") from None
    if any(isinstance(part, bool) for part in value):
        raise ValueError(f"{field}: must be three finite numbers [x, y, z]")
    if any(not math.isfinite(number) for number in point):
        raise ValueError(f"{field}: must be three finite numbers [x, y, z]")
    return point


def _views(raw: Any) -> list[dict[str, Any]]:
    """At least one named view with a unique name and its type's fields."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("views: at least one view is required")
    if any(not isinstance(item, dict) for item in raw):
        raise ValueError("views: every view must be an object")
    seen: set[str] = set()
    views = []
    for index, item in enumerate(raw):
        view = _view(dict(item), index)
        if view["name"] in seen:
            raise ValueError(f"views[{index}]: view {view['name']!r} is repeated")
        seen.add(view["name"])
        views.append(view)
    return views


def _view(item: dict[str, Any], index: int) -> dict[str, Any]:
    """One view with every default applied: angles, eye height and lens."""
    name = str(item.get("name") or "")
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"views[{index}]: name {name!r} must match {NAME_RE.pattern}")
    kind = str(item.get("type") or "")
    if kind not in VIEW_TYPES:
        raise ValueError(f"views[{index}]: type {kind!r} must be one of {', '.join(VIEW_TYPES)}")
    view: dict[str, Any] = {
        "name": name,
        "type": kind,
        "azimuth": _angle(
            item.get("azimuth"), AXO_AZIMUTH if kind == "axo" else AERIAL_AZIMUTH, index, "azimuth"
        ),
        "elevation": _angle(item.get("elevation"), AERIAL_ELEVATION, index, "elevation"),
        "eye_height": _height(item.get("eye-height", item.get("eye_height"))),
        "position": None,
        "target": None,
        "lens": _lens(item.get("lens"), index),
    }
    if not ELEVATION_MIN <= view["elevation"] <= ELEVATION_MAX:
        raise ValueError(f"views[{index}]: elevation must be {ELEVATION_MIN}..{ELEVATION_MAX}")
    if kind == "camera":
        if item.get("position") is None or item.get("target") is None:
            raise ValueError(f"views[{index}]: a camera view needs a position and a target")
        view["position"] = _triplet(item.get("position"), f"views[{index}].position")
        view["target"] = _triplet(item.get("target"), f"views[{index}].target")
    return view


def _angle(value: Any, default: float, index: int, field: str) -> float:
    """One compass angle in degrees, defaulted when the piece is silent."""
    if value is None:
        return default
    try:
        angle = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"views[{index}]: {field} {value!r} must be a number") from None
    if isinstance(value, bool) or not math.isfinite(angle):
        raise ValueError(f"views[{index}]: {field} must be a finite number")
    return angle


def _height(value: Any) -> float:
    """The pedestrian eye height in metres, 1.6 when omitted."""
    if value is None:
        return EYE_HEIGHT
    try:
        height = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"eye-height {value!r}: must be a number") from None
    if isinstance(value, bool) or not math.isfinite(height) or height <= 0:
        raise ValueError(f"eye-height {value!r}: must be a positive number")
    return height


def _lens(value: Any, index: int) -> float:
    """The camera lens in millimetres, 28 when omitted."""
    if value is None:
        return LENS
    try:
        lens = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"views[{index}]: lens {value!r} must be a number") from None
    if isinstance(value, bool) or not LENS_MIN <= lens <= LENS_MAX:
        raise ValueError(f"views[{index}]: lens must be {LENS_MIN:g}..{LENS_MAX:g}")
    return lens
