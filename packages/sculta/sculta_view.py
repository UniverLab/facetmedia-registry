"""Fast technical previews for a Sculta part: the 4-view quad plus blueprint.

``preview_4view`` renders the engine's quad view (front, top and side with an
isometric, in milliseconds — no GPU) and the dimensioned SVG blueprint, then
shapes them into the ``cad`` preview document the CAD viewer draws: the same
``{preview, kind, summary, solid, views}`` shape the sheets preview uses, so
no new viewer is needed. The ``views/`` untouched rule holds: this module
only writes files beside the asset.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sculta_export import ScultaExportError
from sculta_pipe import TIMEOUT_S, ScultaError, run_pipe

#: The quad render flag the engine documents: four views in one PNG.
QUAD_VIEW = "quad"


def _render(
    binary: Path,
    argv: list[str],
    pipe: bytes,
    facet_home: Path,
    target: Path,
    timeout_s: float,
) -> Path | None:
    """One documented render; a missing file is reported, never raised."""
    try:
        run_pipe(binary, ["eval", "--strict", "--scene", *argv], pipe, facet_home, timeout_s)
    except ScultaError as exc:
        raise ScultaExportError(f"{target.name}: {exc}") from exc
    return target if target.is_file() else None


def _summary(name: str, measured: dict[str, Any]) -> str:
    """``bracket · valid · 20 806 mm³ · 11 faces``."""
    volume = f"{float(measured['volume_mm3']):,.0f}".replace(",", " ")
    state = "valid" if measured.get("solids", 0) > 0 else "empty"
    return f"{name} · {state} · {volume} mm³ · {int(measured['faces'])} faces"


def preview_4view(
    binary: Path,
    pipe: bytes,
    name: str,
    measured: dict[str, Any],
    outdir: Path,
    facet_home: Path,
    timeout_s: float = TIMEOUT_S,
) -> tuple[dict[str, Any], list[str]]:
    """The part's preview data plus the view files beside the asset."""
    quad = outdir / f"{name}.quad.png"
    blueprint = outdir / f"{name}.blueprint.svg"
    _render(binary, ["--render", str(quad), "--view", QUAD_VIEW], pipe, facet_home, quad, timeout_s)
    _render(binary, ["--draw", str(blueprint)], pipe, facet_home, blueprint, timeout_s)
    views = [
        {"file": path.name, "label": label}
        for path, label in ((quad, "quad 4-view"), (blueprint, "dimensioned blueprint"))
        if path.is_file()
    ]
    if not views:
        raise ScultaExportError(f"{name}: engine rendered no preview views")
    solid = {
        "valid": bool(measured.get("solids", 0) > 0),
        "volume_mm3": float(measured["volume_mm3"]),
        "bbox_mm": [float(side) for side in measured["bbox_mm"]],
        "faces": int(measured["faces"]),
        "solids": int(measured["solids"]),
        "holes": [],
    }
    data = {
        "preview": 1,
        "kind": "cad",
        "summary": _summary(name, measured),
        "solid": solid,
        "views": views,
    }
    return data, [str(view["file"]) for view in views]
