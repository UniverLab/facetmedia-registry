"""Mesh primitives shared by ``cad.extrude`` and its verifier."""

from __future__ import annotations

import math
from collections.abc import Sequence
from functools import cache

AREA_EPS = 1e-12
TRIANGLE_INDICES = 3


class MeshBuilder:
    """Welded triangle faces for one OBJ layer."""

    def __init__(self) -> None:
        self.vertices: list[tuple[float, float, float]] = []
        self.faces: list[tuple[int, int, int]] = []
        self._indices: dict[tuple[float, float, float], int] = {}

    def vertex(self, x: float, y: float, z: float) -> int:
        """Return the 0-based index of a welded vertex."""
        key = (round(x, 9), round(y, 9), round(z, 9))
        found = self._indices.get(key)
        if found is not None:
            return found
        index = len(self.vertices)
        self.vertices.append(key)
        self._indices[key] = index
        return index

    def face(self, a: int, b: int, c: int) -> None:
        """Append a triangle when its indices are distinct."""
        if len({a, b, c}) == TRIANGLE_INDICES:
            self.faces.append((a, b, c))

    def bounds(self) -> tuple[float, float, float, float, float, float] | None:
        """``(xmin, ymin, zmin, xmax, ymax, zmax)`` or ``None`` when empty."""
        if not self.vertices:
            return None
        xs = [vertex[0] for vertex in self.vertices]
        ys = [vertex[1] for vertex in self.vertices]
        zs = [vertex[2] for vertex in self.vertices]
        return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def triangle_area(
    a: tuple[float, float, float], b: tuple[float, float, float], c: tuple[float, float, float]
) -> float:
    """Triangle area in square metres."""
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    return 0.5 * math.sqrt(sum(value * value for value in cross))


def xy_turn(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    """Signed XY turn used to orient a cap face."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def strip_triangles(poly: Sequence[tuple[float, float]]) -> list[tuple[int, int, int]]:
    """Triangulate a convex strip polygon, keeping every boundary vertex."""
    count = len(poly)
    if count < TRIANGLE_INDICES:
        return []

    def cost(i: int, k: int, j: int) -> float:
        """Triangle cost with a penalty that avoids zero-area ears."""
        area = abs(xy_turn(poly[i], poly[k], poly[j]))
        return area if area > AREA_EPS else area + 1.0

    @cache
    def solve(i: int, j: int) -> tuple[float, tuple[tuple[int, int, int], ...]]:
        """Best triangulation of the convex sub-polygon ``i..j``."""
        if j - i < TRIANGLE_INDICES - 1:
            return 0.0, ()
        if j - i == TRIANGLE_INDICES - 1:
            return cost(i, i + 1, j), ((i, i + 1, j),)
        best_cost = math.inf
        best_tris: tuple[tuple[int, int, int], ...] = ()
        for k in range(i + 1, j):
            left_cost, left = solve(i, k)
            right_cost, right = solve(k, j)
            total = left_cost + right_cost + cost(i, k, j)
            if total < best_cost:
                best_cost = total
                best_tris = left + right + ((i, k, j),)
        return best_cost, best_tris

    return list(solve(0, count - 1)[1])
