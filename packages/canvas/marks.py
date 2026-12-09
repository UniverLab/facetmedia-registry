"""The ``canvas.marks`` conversion: one review round as the person's marks.

Stdlib only and pure: it reads a ``<name>.review.json`` the ``review``
capability (or the gallery ``serve`` verb) wrote and returns the round's
marks in the round's ``unit``. Every coordinate is converted from canvas
pixels with ``(pixel - origin) / scale`` and rounded to 3 decimals.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: Element types that read as ``shape``; the rest map one to one.
SHAPE_TYPES = frozenset({"rectangle", "ellipse", "diamond"})
#: Elements sized by their points instead of ``width`` and ``height``.
POINT_SIZED = frozenset({"arrow", "line", "freedraw"})
#: The agent's id prefix: such marks are the agent's, the rest a person's.
AGENT_PREFIX = "ag-"
#: Points and origins are [x, y] pairs.
PAIR_AXES = 2


def convert_pixel(pixel: float, scale: float, origin: list[float]) -> float:
    """One canvas pixel as unit coordinates, rounded to 3 decimals."""
    ox = float(origin[0]) if len(origin) > 0 else 0.0
    return round((float(pixel) - ox) / scale, 3)


def convert_point(
    x: float, y: float, scale: float, origin: list[float], y_up: bool = False
) -> list[float]:
    """One canvas point as unit coordinates, rounded to 3 decimals."""
    ox = float(origin[0]) if len(origin) > 0 else 0.0
    oy = float(origin[1]) if len(origin) > 1 else 0.0
    dy = (oy - float(y)) if y_up else (float(y) - oy)
    return [round((float(x) - ox) / scale, 3), round(dy / scale, 3)]


def kind_of(element: dict[str, Any]) -> str | None:
    """The mark kind of one Excalidraw element, or ``None`` to skip it."""
    element_type = str(element.get("type") or "")
    if element_type == "arrow":
        return "arrow"
    if element_type == "line":
        return "line"
    if element_type == "text":
        return "text"
    if element_type == "freedraw":
        return "stroke"
    if element_type in SHAPE_TYPES:
        return "shape"
    return None


def author_of(element: dict[str, Any]) -> str:
    """Who drew the mark: the agent's ids start with ``ag-``."""
    ident = element.get("id")
    if isinstance(ident, str) and ident.startswith(AGENT_PREFIX):
        return "agent"
    return "person"


def bbox_of(
    element: dict[str, Any], scale: float, origin: list[float], y_up: bool = False
) -> list[list[float]]:
    """The mark's box in the unit, from its size or its offset points."""
    if str(element.get("type") or "") in POINT_SIZED and isinstance(element.get("points"), list):
        box = _points_box(element, scale, origin, y_up=y_up)
        if box is not None:
            return box
    x0 = convert_point(
        float(element.get("x") or 0), float(element.get("y") or 0), scale, origin, y_up=y_up
    )
    x1 = convert_point(
        float(element.get("x") or 0) + float(element.get("width") or 0),
        float(element.get("y") or 0) + float(element.get("height") or 0),
        scale,
        origin,
        y_up=y_up,
    )
    return [[min(x0[0], x1[0]), min(x0[1], x1[1])], [max(x0[0], x1[0]), max(x0[1], x1[1])]]


def _points_box(
    element: dict[str, Any], scale: float, origin: list[float], y_up: bool = False
) -> list[list[float]] | None:
    """The box around an element's points, offset by its ``x`` and ``y``."""
    raw = element.get("points")
    if not isinstance(raw, list):
        return None
    moved = _moved_points(element, scale, origin, y_up=y_up)
    if not moved:
        return None
    xs = [point[0] for point in moved]
    ys = [point[1] for point in moved]
    return [[min(xs), min(ys)], [max(xs), max(ys)]]


def _moved_points(
    element: dict[str, Any], scale: float, origin: list[float], y_up: bool = False
) -> list[list[float]]:
    """The element's points offset by its ``x`` and ``y``, in the unit."""
    raw = element.get("points")
    if not isinstance(raw, list):
        return []
    base_x = float(element.get("x") or 0)
    base_y = float(element.get("y") or 0)
    moved: list[list[float]] = []
    for point in raw:
        if not isinstance(point, list) or len(point) < PAIR_AXES:
            continue
        moved.append(
            convert_point(
                base_x + float(point[0]), base_y + float(point[1]), scale, origin, y_up=y_up
            )
        )
    return moved


def mark_of(
    element: dict[str, Any], scale: float, origin: list[float], y_up: bool = False
) -> dict[str, Any] | None:
    """One Excalidraw element as a mark, or ``None`` when it is none."""
    kind = kind_of(element)
    if kind is None:
        return None
    points: list[list[float]] = []
    if kind in ("arrow", "line", "stroke"):
        points = _moved_points(element, scale, origin, y_up=y_up)
    text = element.get("text")
    return {
        "id": element.get("id"),
        "kind": kind,
        "author": author_of(element),
        "text": str(text) if isinstance(text, str) else "",
        "bbox": bbox_of(element, scale, origin, y_up=y_up),
        "points": points,
    }


def round_marks(
    review: dict[str, Any], wanted: int | None = None, y_up: bool | None = None
) -> dict[str, Any]:
    """The wanted round (the last by default) as ``unit`` plus ``marks``."""
    rounds = review.get("rounds")
    if not isinstance(rounds, list) or not rounds:
        raise ValueError("the review holds no rounds")
    picked = _pick_round(rounds, wanted)
    number = int(picked.get("round") or 0)
    scale = _scale_of(picked, number)
    origin = _origin_of(picked, number)
    unit = str(picked.get("unit") or "px")
    effective_y_up = bool(picked.get("y_up", False)) if y_up is None else bool(y_up)
    elements = picked.get("elements")
    if not isinstance(elements, list):
        raise ValueError(f"round {number} holds no elements")
    marks: list[dict[str, Any]] = []
    for element in elements:
        if not isinstance(element, dict):
            continue
        mark = mark_of(element, scale, origin, y_up=effective_y_up)
        if mark is not None:
            marks.append(mark)
    return {"round": number, "unit": unit, "marks": marks, "y_up": effective_y_up}


def _pick_round(rounds: list[Any], wanted: int | None) -> dict[str, Any]:
    """The round ``wanted`` names (1-based), or the last one by default."""
    entries = [entry for entry in rounds if isinstance(entry, dict)]
    if wanted is None:
        return entries[-1]
    for entry in entries:
        if int(entry.get("round") or 0) == wanted:
            return entry
    raise ValueError(f"the review holds no round {wanted}")


def _scale_of(entry: dict[str, Any], number: int) -> float:
    """The round's scale, defaulted to 1 and refused when not positive."""
    raw = entry.get("scale", 1)
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw <= 0:
        raise ValueError(f"round {number} has scale {raw!r}: pixels per unit, above zero")
    return float(raw)


def _origin_of(entry: dict[str, Any], number: int) -> list[float]:
    """The round's origin as two floats, refused when it is not."""
    origin = entry.get("origin")
    if (
        not isinstance(origin, list)
        or len(origin) != PAIR_AXES
        or not all(isinstance(value, int | float) for value in origin)
    ):
        raise ValueError(f"round {number} holds no [x, y] origin")
    return [float(origin[0]), float(origin[1])]


def marks_file(
    review_path: Path,
    wanted: int | None,
    name: str,
    out_dir: Path,
    y_up: bool | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Write ``<name>.marks.json`` for one round; returns its path and body."""
    review = json.loads(review_path.read_text(encoding="utf-8"))
    if not isinstance(review, dict):
        raise ValueError(f"{review_path.name} is not a review object")
    body = round_marks(review, wanted, y_up=y_up)
    text = json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    target = out_dir / f"{name}.marks.json"
    tmp = out_dir / f".{name}.marks.json.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(target)
    return target, body
