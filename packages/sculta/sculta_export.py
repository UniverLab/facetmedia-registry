"""Export a Sculta-Pipe script to every exchange format, one eval per file.

``export_all`` feeds the pipe script to ``sculta eval --strict --scene`` once
per artifact, using the flags the engine documents: ``--out`` for the STEP
B-rep, GLB, STL and OBJ meshes, ``--draw`` for the SVG blueprint. The STEP
is required — a missing or failed one raises ``ScultaExportError`` — while
every other format is optional but reported: an engine failure or a missing
file only drops that asset, so a caller always knows exactly which assets
shipped.
"""

from __future__ import annotations

from pathlib import Path

from sculta_pipe import TIMEOUT_S, ScultaError, run_pipe

#: Extension -> engine flag that writes it: --out for meshes, --draw for SVG.
FORMAT_FLAGS: dict[str, tuple[str, ...]] = {
    "step": ("--out",),
    "glb": ("--out",),
    "stl": ("--out",),
    "obj": ("--out",),
    "svg": ("--draw",),
}
#: The one artifact a run cannot ship without.
REQUIRED_FORMAT = "step"


class ScultaExportError(RuntimeError):
    """The engine failed, or the required STEP never landed on disk."""


def _eval_format(
    binary: Path,
    flag: tuple[str, ...],
    target: Path,
    pipe: bytes,
    facet_home: Path,
    timeout_s: float,
) -> None:
    """One documented eval writing one artifact file."""
    try:
        run_pipe(
            binary, ["eval", "--strict", "--scene", *flag, str(target)], pipe, facet_home, timeout_s
        )
    except ScultaError as exc:
        raise ScultaExportError(f"{target.name}: {exc}") from exc


def export_all(
    binary: Path,
    pipe: bytes,
    outdir: Path,
    name: str,
    facet_home: Path,
    timeout_s: float = TIMEOUT_S,
) -> dict[str, Path | None]:
    """Export ``name`` to STEP, GLB, STL, OBJ and SVG, reporting each path.

    Returns one entry per format: the artifact path when the engine wrote
    it, ``None`` when an optional format did not. Raises
    ``ScultaExportError`` when the engine fails or the STEP is missing.
    """
    outdir.mkdir(parents=True, exist_ok=True)
    shipped: dict[str, Path | None] = {}
    for extension, flag in FORMAT_FLAGS.items():
        target = outdir / f"{name}.{extension}"
        try:
            _eval_format(binary, flag, target, pipe, facet_home, timeout_s)
        except ScultaExportError:
            if extension == REQUIRED_FORMAT:
                raise
            shipped[extension] = None
            continue
        shipped[extension] = target if target.is_file() else None
    if shipped[REQUIRED_FORMAT] is None:
        raise ScultaExportError(f"{name}.step: engine wrote no STEP B-rep")
    return shipped
