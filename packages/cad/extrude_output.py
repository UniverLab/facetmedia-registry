"""Layer metrics, receipt facts, and asset records for ``cad.extrude``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


def layer_stats(
    assigned_parts: Sequence[Any], slabs: Sequence[Any], bounds: tuple[float, ...] | None
) -> dict[str, Any]:
    """JSON facts for one layer: count, area, mesh volume and bounds."""
    area = sum(float(part.area) for part in assigned_parts)
    volume = sum(float(slab.geometry.area) * (slab.z1 - slab.z0) for slab in slabs)
    stats: dict[str, Any] = {
        "polygons": len(assigned_parts),
        "area_m2": round(area, 9),
        "volume_m3": round(volume, 9),
    }
    if bounds is not None:
        xmin, ymin, zmin, xmax, ymax, zmax = bounds
        stats["bounds_m"] = [round(v, 9) for v in bounds]
        stats["bbox_m"] = [round(xmax - xmin, 9), round(ymax - ymin, 9), round(zmax - zmin, 9)]
    return stats


def _document_bbox(layers: Mapping[str, dict[str, Any]]) -> list[float] | None:
    """Overall ``[dx, dy, dz]`` from the per-layer bounds."""
    bounds = [layer["bounds_m"] for layer in layers.values() if "bounds_m" in layer]
    if not bounds:
        return None
    return [
        round(max(b[3] for b in bounds) - min(b[0] for b in bounds), 9),
        round(max(b[4] for b in bounds) - min(b[1] for b in bounds), 9),
        round(max(b[5] for b in bounds) - min(b[2] for b in bounds), 9),
    ]


def facts(
    name: str,
    layers: Mapping[str, dict[str, Any]],
    warnings: Sequence[str],
) -> dict[str, Any]:
    """The ``<name>.json`` receipt: units, totals, per-layer facts, warnings."""
    total_volume = sum(float(layer["volume_m3"]) for layer in layers.values())
    bounds_values = [
        value for layer in layers.values() if "bounds_m" in layer for value in layer["bounds_m"]
    ]
    document_bounds = None
    if bounds_values:
        document_bounds = [
            min(bounds_values[0::6]),
            min(bounds_values[1::6]),
            min(bounds_values[2::6]),
            max(bounds_values[3::6]),
            max(bounds_values[4::6]),
            max(bounds_values[5::6]),
        ]
    return {
        "name": name,
        "units": "m",
        "total_volume_m3": round(total_volume, 9),
        "bbox_m": _document_bbox(layers),
        "bounds_m": document_bounds,
        "layers": [layers[key] for key in sorted(layers)],
        "warnings": list(warnings),
    }


def assets(
    name: str,
    stem: Path,
    receipt: Mapping[str, Any],
    dxf_path: Path,
    params: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Asset records for the four outputs, OBJ first."""
    properties = {
        "units": "m",
        "total_volume_m3": receipt["total_volume_m3"],
        "warnings": receipt["warnings"],
    }
    records = [
        ("model/obj", "cad", stem.with_suffix(".obj").name),
        ("text/plain", "cad", stem.with_suffix(".mtl").name),
        ("application/json", "cad", stem.with_suffix(".json").name),
        ("image/png", "image", f"{stem.name}.view.png"),
    ]
    result: list[dict[str, Any]] = []
    for mime, kind, file_name in records:
        result.append(
            {
                "file": file_name,
                "name": name if not file_name.endswith(".view.png") else f"{name}.view",
                "kind": kind,
                "mime": mime,
                "properties": dict(properties),
                "params": dict(params),
                "seed": None,
                "inputs": [str(dxf_path)],
            }
        )
    return result
