"""Architectural plan layers and drawing helpers for ``cad.drawing`` scripts.

The layer standard keeps plans consistent across sessions: ``LAYERS`` names
every layer with its ACI colour, lineweight, linetype and a one-line Spanish
description, and ``PLAN_STATES`` says which layers a plan state shows. The
helpers cover the pieces every plan rewrites: a metric R2018 drawing, MTEXT
labels with ``\\P`` breaks, walls as closed rings from an axis and thickness,
and chained dimensions in metres.

Requires: ezdxf, shapely
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence

import ezdxf
from ezdxf.document import Drawing
from ezdxf.entities import Dimension
from ezdxf.layouts import BaseLayout
from ezdxf.math import UVec
from shapely.geometry import LineString, Polygon
from shapely.geometry.base import BaseGeometry

__all__ = [
    "LAYERS",
    "PLAN_STATES",
    "chain_dimensions",
    "ensure_layers",
    "mtext",
    "new_drawing",
    "wall_rings",
]

_MIN_OPEN_POINTS = 2
_MIN_CLOSED_POINTS = 3

LAYERS: dict[str, tuple[int, int, str, str]] = {
    "C-TOPO-CURVAS": (8, 13, "CONTINUOUS", "curvas de nivel y límites del terreno"),
    "C-TOPO-MAESTRAS": (8, 25, "CONTINUOUS", "curvas maestras del terreno"),
    "C-TOPO-COTAS": (8, 13, "CONTINUOUS", "cotas del terreno"),
    "C-LOTE": (1, 35, "DASHDOT", "límite del lote"),
    "C-VIAS": (8, 18, "CONTINUOUS", "vías y circulaciones del terreno"),
    "C-NORTE": (7, 25, "CONTINUOUS", "flecha y etiqueta de norte"),
    "A-EJES": (1, 13, "DASHDOT", "ejes de distribución del plano"),
    "A-MUROS": (7, 50, "CONTINUOUS", "muros en corte"),
    "A-MUROS-BAJOS": (7, 25, "CONTINUOUS", "muros bajos y antepechos"),
    "A-PUERTAS": (7, 18, "CONTINUOUS", "hojas y abatimientos de puertas"),
    "A-VENTANAS": (7, 18, "CONTINUOUS", "vanos y perfiles de ventanas"),
    "A-PISOS": (8, 9, "CONTINUOUS", "pisos y áreas transitables"),
    "A-MOBILIARIO": (8, 13, "CONTINUOUS", "mobiliario y equipamiento"),
    "A-PROYECCION": (8, 13, "DASHED", "líneas de proyección y ocultas"),
    "A-NIVELES": (7, 18, "CONTINUOUS", "niveles y cotas altimétricas"),
    "A-COTAS": (7, 13, "CONTINUOUS", "cotas lineales del plano"),
    "A-TEXTOS": (7, 18, "CONTINUOUS", "textos y rótulos del plano"),
    "S-CIMENTACION": (5, 35, "DASHED", "cimentaciones y zapatas"),
    "S-COLUMNAS": (5, 50, "CONTINUOUS", "columnas y pilotes"),
    "S-VIGAS": (5, 35, "DASHED", "vigas y elementos estructurales"),
    "S-CUBIERTA": (5, 25, "CONTINUOUS", "cubierta y estructura de techo"),
    "I-HIDRAULICA": (4, 25, "CONTINUOUS", "red hidráulica y agua potable"),
    "I-SANITARIA": (3, 25, "DASHED", "red sanitaria y drenajes"),
    "I-ELECTRICA": (2, 18, "CONTINUOUS", "red eléctrica e instalaciones eléctricas"),
    "L-VEGETACION": (3, 13, "CONTINUOUS", "vegetación y áreas verdes"),
    "G-ROTULO": (7, 25, "CONTINUOUS", "rótulo y carátula del plano"),
}

_BASE_LAYERS = [
    "A-EJES",
    "A-MUROS",
    "S-COLUMNAS",
    "A-PUERTAS",
    "A-VENTANAS",
    "A-NIVELES",
    "A-TEXTOS",
    "C-NORTE",
    "G-ROTULO",
]

PLAN_STATES: dict[str, list[str]] = {
    "site": [
        "C-TOPO-CURVAS",
        "C-TOPO-MAESTRAS",
        "C-TOPO-COTAS",
        "C-LOTE",
        "C-VIAS",
        "C-NORTE",
        "A-MUROS",
        "S-CUBIERTA",
        "A-PROYECCION",
        "L-VEGETACION",
        "G-ROTULO",
    ],
    "architectural": [
        "A-EJES",
        "A-MUROS",
        "S-COLUMNAS",
        "A-PUERTAS",
        "A-VENTANAS",
        "A-NIVELES",
        "A-TEXTOS",
        "C-NORTE",
        "G-ROTULO",
        "A-MUROS-BAJOS",
        "A-PISOS",
        "A-MOBILIARIO",
        "A-PROYECCION",
        "A-COTAS",
        "L-VEGETACION",
    ],
    "structural": [
        "A-EJES",
        "S-CIMENTACION",
        "S-COLUMNAS",
        "S-VIGAS",
        "A-COTAS",
        "C-NORTE",
        "G-ROTULO",
    ],
    "roof": [
        "A-EJES",
        "S-CUBIERTA",
        "S-VIGAS",
        "A-PROYECCION",
        "A-COTAS",
        "A-NIVELES",
        "C-NORTE",
        "G-ROTULO",
    ],
    "plumbing": [*_BASE_LAYERS, "I-HIDRAULICA", "I-SANITARIA"],
    "electrical": [*_BASE_LAYERS, "I-ELECTRICA"],
}


def new_drawing() -> Drawing:
    """A metric R2018 ezdxf document with every standard layer defined."""
    doc = ezdxf.new("R2018", setup=True, units=6)
    doc.header["$MEASUREMENT"] = 1
    ensure_layers(doc)
    return doc


def ensure_layers(doc: Drawing) -> list[str]:
    """Add the standard layers ``doc`` lacks and return the names added."""
    existing = {layer.dxf.name.casefold() for layer in doc.layers}
    added: list[str] = []
    for name, (aci, lineweight, linetype, description) in LAYERS.items():
        if name.casefold() in existing:
            continue
        layer = doc.layers.add(name, color=aci, lineweight=lineweight, linetype=linetype)
        layer.description = description
        added.append(name)
    return added


def mtext(
    msp: BaseLayout,
    layer: str,
    lines: str | Sequence[str],
    insert: UVec,
    height: float,
) -> ezdxf.entities.MTEXT:
    """Write one ``MTEXT`` whose lines are joined with the DXF ``\\P`` break."""
    text_lines = [lines] if isinstance(lines, str) else lines
    entity = msp.add_mtext("\\P".join(text_lines), dxfattribs={"layer": layer})
    entity.dxf.char_height = height
    entity.set_location(insert)
    return entity


def wall_rings(
    msp: BaseLayout,
    axis_points: Sequence[tuple[float, float]],
    thickness: float,
    layer: str = "A-MUROS",
    closed: bool = False,
    openings: Sequence[tuple[float, float]] = (),
) -> list[ezdxf.entities.LWPolyline]:
    """Draw the wall around ``axis_points`` as closed rings, openings cut out."""
    if thickness <= 0:
        raise ValueError("thickness must be positive")
    coords = _axis_coords(axis_points, closed)
    wall = LineString(coords).buffer(thickness / 2, cap_style="flat", join_style="mitre")
    for distance, width in openings:
        if width <= 0:
            raise ValueError("opening width must be positive")
        wall = wall.difference(_opening_polygon(coords, distance, width, thickness, closed))
    entities: list[ezdxf.entities.LWPolyline] = []
    for polygon in _polygon_parts(wall):
        _append_polygon(msp, polygon, layer, entities)
    return entities


def chain_dimensions(
    msp: BaseLayout,
    points: Sequence[tuple[float, float]],
    offset: float,
    layer: str = "A-COTAS",
    style: str = "EZ_M_50_H25_CM",
) -> list[Dimension]:
    """Write one aligned linear dimension between each consecutive pair."""
    dimensions: list[Dimension] = []
    for first, second in zip(points, points[1:], strict=False):
        override = msp.add_aligned_dim(
            first,
            second,
            distance=offset,
            dimstyle=style,
            dxfattribs={"layer": layer},
        )
        override.render()
        dimensions.append(override.dimension)
    return dimensions


def _axis_coords(
    axis_points: Sequence[tuple[float, float]], closed: bool
) -> list[tuple[float, float]]:
    coords: list[tuple[float, float]] = []
    for point in axis_points:
        xy = (float(point[0]), float(point[1]))
        if not coords or xy != coords[-1]:
            coords.append(xy)
    if closed:
        if len(coords) < _MIN_CLOSED_POINTS:
            raise ValueError("a closed wall axis needs at least three points")
        if coords[0] != coords[-1]:
            coords.append(coords[0])
    elif len(coords) < _MIN_OPEN_POINTS:
        raise ValueError("a wall axis needs at least two points")
    return coords


def _opening_polygon(
    coords: Sequence[tuple[float, float]],
    distance: float,
    width: float,
    thickness: float,
    closed: bool,
) -> Polygon:
    point, tangent = _point_tangent(coords, distance, closed)
    normal = (-tangent[1], tangent[0])
    half_width = width / 2
    half_thickness = thickness / 2
    corners = [
        (
            point[0] + tangent[0] * half_width + normal[0] * half_thickness,
            point[1] + tangent[1] * half_width + normal[1] * half_thickness,
        ),
        (
            point[0] - tangent[0] * half_width + normal[0] * half_thickness,
            point[1] - tangent[1] * half_width + normal[1] * half_thickness,
        ),
        (
            point[0] - tangent[0] * half_width - normal[0] * half_thickness,
            point[1] - tangent[1] * half_width - normal[1] * half_thickness,
        ),
        (
            point[0] + tangent[0] * half_width - normal[0] * half_thickness,
            point[1] + tangent[1] * half_width - normal[1] * half_thickness,
        ),
    ]
    return Polygon(corners)


def _point_tangent(
    coords: Sequence[tuple[float, float]], distance: float, closed: bool
) -> tuple[tuple[float, float], tuple[float, float]]:
    lengths = [
        math.hypot(second[0] - first[0], second[1] - first[1])
        for first, second in zip(coords, coords[1:], strict=False)
    ]
    total = sum(lengths)
    remaining = distance % total if closed and total else min(max(distance, 0.0), total)
    for index, (first, second) in enumerate(zip(coords, coords[1:], strict=False)):
        length = lengths[index]
        if remaining > length and index < len(lengths) - 1:
            remaining -= length
            continue
        ratio = remaining / length if length else 0.0
        point = (
            first[0] + (second[0] - first[0]) * ratio,
            first[1] + (second[1] - first[1]) * ratio,
        )
        tangent = (
            (second[0] - first[0]) / length if length else 1.0,
            (second[1] - first[1]) / length if length else 0.0,
        )
        return point, tangent
    return coords[-1], (1.0, 0.0)


def _polygon_parts(geometry: BaseGeometry) -> Iterator[Polygon]:
    if isinstance(geometry, Polygon):
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from _polygon_parts(part)


def _append_polygon(
    msp: BaseLayout,
    polygon: Polygon,
    layer: str,
    entities: list[ezdxf.entities.LWPolyline],
) -> None:
    for ring in [polygon.exterior, *polygon.interiors]:
        entities.append(
            msp.add_lwpolyline(list(ring.coords), close=True, dxfattribs={"layer": layer})
        )
