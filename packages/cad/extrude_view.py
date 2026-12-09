"""Shaded isometric preview for ``cad.extrude`` meshes."""

from __future__ import annotations

import importlib
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

VIEW_WIDTH_IN = 12.0
VIEW_HEIGHT_IN = 9.0
VIEW_DPI = 100
VIEW_ELEV = 30.0
VIEW_AZIM = -60.0
LAYER_COLORS = (
    (0.84, 0.84, 0.84),
    (0.70, 0.70, 0.70),
    (0.77, 0.77, 0.77),
    (0.62, 0.62, 0.62),
    (0.90, 0.90, 0.90),
    (0.54, 0.54, 0.54),
)


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    """Dot product of two 3D vectors."""
    return sum(x * y for x, y in zip(a, b, strict=True))


def _view_dir() -> tuple[float, float, float]:
    """Unit view direction vector from the isometric camera angles."""
    elev = math.radians(VIEW_ELEV)
    azim = math.radians(VIEW_AZIM)
    return (
        math.cos(elev) * math.cos(azim),
        math.cos(elev) * math.sin(azim),
        math.sin(elev),
    )


def _shade(
    normal: tuple[float, float, float], base: tuple[float, float, float]
) -> tuple[float, float, float]:
    """Lambert shade of one outward face normal against the isometric light."""
    light = (1.2, -1.0, 0.8)
    norm = math.sqrt(sum(value * value for value in light))
    light = tuple(value / norm for value in light)
    length = math.sqrt(sum(value * value for value in normal)) or 1.0
    facing = max(0.0, _dot(normal, light) / length)
    intensity = 0.38 + 0.62 * facing
    return tuple(round(channel * intensity, 4) for channel in base)  # type: ignore[return-value]


def _cross(tri: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    """Face normal for one triangle."""
    ab = tuple(tri[1][i] - tri[0][i] for i in range(3))
    ac = tuple(tri[2][i] - tri[0][i] for i in range(3))
    return (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )


def _layer_polygons(
    builder: Any, base: tuple[float, float, float]
) -> tuple[list[Any], list[tuple[float, float, float]]]:
    """Shaded front-facing triangles for one layer mesh."""
    view_dir = _view_dir()
    polygons: list[Any] = []
    colours: list[tuple[float, float, float]] = []
    for a, b, c in builder.faces:
        tri = [builder.vertices[a], builder.vertices[b], builder.vertices[c]]
        normal = _cross(tri)
        if _dot(normal, view_dir) <= 0.0:
            continue
        polygons.append(tri)
        colours.append(_shade(normal, base))
    return polygons, colours


def _poly3d_collection() -> Any:
    """Late Matplotlib import so the module stays import-light."""
    importlib.import_module("matplotlib")
    return importlib.import_module("mpl_toolkits.mplot3d.art3d").Poly3DCollection


def _set_view_axes(ax: Any, layers: Mapping[str, tuple[str, Any]], name: str) -> None:
    """Fit the 3D axes to the mesh bounds and the isometric view."""
    bounds = [
        bound
        for bound in (builder.bounds() for _display, builder in layers.values())
        if bound is not None
    ]
    if bounds:
        mins = [min(bound[i] for bound in bounds) for i in range(3)]
        maxs = [max(bound[i + 3] for bound in bounds) for i in range(3)]
        mid = [(mins[i] + maxs[i]) / 2 for i in range(3)]
        span = max(maxs[i] - mins[i] for i in range(3)) or 1.0
        ax.set_xlim(mid[0] - span / 2, mid[0] + span / 2)
        ax.set_ylim(mid[1] - span / 2, mid[1] + span / 2)
        ax.set_zlim(mins[2], maxs[2] + 0.15 * span)
        ax.set_box_aspect((1, 1, max((maxs[2] - mins[2]) / span, 0.05)))
    ax.view_init(elev=VIEW_ELEV, azim=VIEW_AZIM)
    ax.set_axis_off()
    ax.set_title(name)


def render_view(layers: Mapping[str, tuple[str, Any]], path: Path, name: str) -> None:
    """Shaded isometric PNG, 1200 px wide, drawn with Matplotlib 3D polygons."""
    matplotlib = importlib.import_module("matplotlib")
    matplotlib.use("Agg", force=True)
    pyplot = importlib.import_module("matplotlib.pyplot")
    poly3d = _poly3d_collection()
    figure = pyplot.figure(figsize=(VIEW_WIDTH_IN, VIEW_HEIGHT_IN), dpi=VIEW_DPI)
    ax = figure.add_subplot(projection="3d")
    all_polygons: list[Any] = []
    all_colours: list[tuple[float, float, float]] = []
    for index, (_display, builder) in enumerate(layers.values()):
        polygons, colours = _layer_polygons(builder, LAYER_COLORS[index % len(LAYER_COLORS)])
        all_polygons.extend(polygons)
        all_colours.extend(colours)
    if all_polygons:
        ax.add_collection3d(
            poly3d(
                all_polygons,
                facecolors=all_colours,
                edgecolors="none",
                linewidths=0.0,
                antialiaseds=False,
                zsort="average",
            )
        )
    _set_view_axes(ax, layers, name)
    figure.savefig(path, dpi=VIEW_DPI, facecolor="white")
    pyplot.close(figure)
