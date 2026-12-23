"""Inspect and lint a Sculta result before it ships: lint first, STEP second.

``inspect_lint`` runs the engine's deterministic lint on the pipe script
(``sculta lint --json``) and then measures the exported STEP AP214 file with
a pure-Python text scan — no kernel, no GPU: solid and face entity counts,
the vertex bounding box and the AP214 marker. It fails shut: lint errors,
zero solids or a non-positive volume raise ``ScultaCheckError`` instead of
returning a verdict the exporter could mistake for healthy.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sculta_pipe import ScultaError, run_pipe

#: STEP AP214 files declare the automotive design schema in the header.
AP214_MARKER = "AUTOMOTIVE_DESIGN"
#: Every STEP file opens with this magic line.
STEP_MAGIC = "ISO-10303-21;"


class ScultaCheckError(RuntimeError):
    """The part failed inspection: lint errors, no solids or no volume."""


def sniff_step(step: Path) -> dict[str, Any]:
    """The STEP file's own facts: AP214 marker, solid and face counts."""
    try:
        text = step.read_text(encoding="utf-8", errors="strict")
    except (OSError, ValueError) as exc:
        return {"is_step": False, "is_ap214": False, "solids": 0, "faces": 0, "error": str(exc)}
    solids = text.count("MANIFOLD_SOLID_BREP(") or text.count("CLOSED_SHELL(")
    return {
        "is_step": text.startswith(STEP_MAGIC),
        "is_ap214": AP214_MARKER in text,
        "solids": solids,
        "faces": text.count("ADVANCED_FACE("),
    }


def _lint_payload(raw: str, source: str) -> dict[str, Any]:
    """The lint JSON as a mapping; unparseable output is a check error."""
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise ScultaCheckError(f"{source}: lint output is not JSON: {exc}") from exc
    if not isinstance(payload, Mapping):
        raise ScultaCheckError(f"{source}: lint output is not an object")
    return dict(payload)


def _lint_totals(payload: Mapping[str, Any], source: str) -> tuple[float, int]:
    """The summed volume and solid count across the lint's parts."""
    errors = payload.get("errors") or []
    if errors:
        joined = "; ".join(str(item) for item in errors)
        raise ScultaCheckError(f"{source}: lint failed: {joined}")
    parts = payload.get("parts") or []
    if not isinstance(parts, list) or not parts:
        raise ScultaCheckError(f"{source}: lint reported no parts")
    volume = 0.0
    solids = 0
    for part in parts:
        if not isinstance(part, Mapping):
            raise ScultaCheckError(f"{source}: lint part is not an object")
        try:
            volume += float(part.get("volume_mm3", part.get("vol", 0.0)))
            solids += int(part.get("solids", 1))
        except (TypeError, ValueError) as exc:
            raise ScultaCheckError(f"{source}: lint part has no numeric volume: {exc}") from exc
    if volume <= 0:
        raise ScultaCheckError(f"{source}: lint reported non-positive volume {volume:g}")
    return volume, solids


#: The coordinate triple inside ``CARTESIAN_POINT('',(x, y, z))``.
POINT_RE = re.compile(r"CARTESIAN_POINT\([^()]*\(\s*([^()]+?)\s*\)")
#: Coordinates per Cartesian point triple: X, Y and Z.
DIMS = 3


def _point_values(text: str) -> list[float]:
    """Every coordinate of every CARTESIAN_POINT in the STEP text."""
    values: list[float] = []
    for group in POINT_RE.findall(text):
        triple: list[float] = []
        for token in group.split(","):
            try:
                triple.append(float(token))
            except ValueError:
                break
        if len(triple) == DIMS:
            values.extend(triple)
    return values


def step_bbox_mm(step: Path) -> list[float]:
    """The vertex bounding box ``[dx, dy, dz]`` in mm, from STEP points."""
    try:
        text = step.read_text(encoding="utf-8", errors="strict")
    except (OSError, ValueError) as exc:
        raise ScultaCheckError(f"{step.name}: cannot read STEP: {exc}") from exc
    values = _point_values(text)
    if len(values) < DIMS or len(values) % DIMS:
        raise ScultaCheckError(f"{step.name}: STEP has no usable CARTESIAN_POINT triples")
    axes = [values[axis::DIMS] for axis in range(DIMS)]
    return [round(max(axis) - min(axis), 6) for axis in axes]


def run_lint(
    binary: Path,
    pipe_path: Path,
    facet_home: Path,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """The engine's lint report for the pipe script, parsed."""
    return _lint_payload(_run_lint_stdout(binary, pipe_path, facet_home, timeout_s), pipe_path.name)


def lint_volume(
    binary: Path,
    pipe_path: Path,
    facet_home: Path,
    timeout_s: float = 120.0,
) -> float:
    """Pre-export lint gate: fail shut on lint errors, empty parts, no volume.

    Runs before any artifact is written, so a broken pipe never exports.
    """
    payload = _lint_payload(
        _run_lint_stdout(binary, pipe_path, facet_home, timeout_s), pipe_path.name
    )
    volume_mm3, _lint_solids = _lint_totals(payload, pipe_path.name)
    return volume_mm3


def measure_step(step: Path) -> dict[str, Any]:
    """The exported STEP's own facts: solids, faces, bounding box.

    Fails shut — raises ``ScultaCheckError`` — when the STEP holds no
    solids, so an empty export is never shipped.
    """
    facts = sniff_step(step)
    if facts.get("error") is not None:
        raise ScultaCheckError(f"{step.name}: cannot read STEP: {facts['error']}")
    solids = int(facts["solids"])
    if solids < 1:
        raise ScultaCheckError(f"{step.name}: STEP holds no solids, refusing to ship it")
    return {
        "solids": solids,
        "faces": int(facts["faces"]),
        "bbox_mm": step_bbox_mm(step),
    }


def inspect_lint(
    binary: Path,
    pipe_path: Path,
    step: Path,
    facet_home: Path,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Lint the pipe, then measure its STEP: solids, volume, bbox, faces.

    Fails shut — raises ``ScultaCheckError`` — when lint reports errors, the
    STEP holds no solids, or the volume is not positive.
    """
    volume_mm3 = lint_volume(binary, pipe_path, facet_home, timeout_s)
    return {"volume_mm3": volume_mm3, **measure_step(step)}


def _run_lint_stdout(binary: Path, pipe_path: Path, facet_home: Path, timeout_s: float) -> str:
    """The raw lint JSON; engine failures surface as check errors."""
    try:
        done = run_pipe(binary, ["lint", "--json", str(pipe_path)], b"", facet_home, timeout_s)
    except ScultaError as exc:
        raise ScultaCheckError(str(exc)) from exc
    return done.stdout
