"""Tiled VAE decode for large images on an AMD card under WSL2.

A 2048x2048 z-image decode asks the VAE for ~19 GB at once and the
watchdog cuts it at 300 s. With VAEDecodeTiled (tile 1024, overlap 128,
temporal 64/8) it completes with identical pixels. Whole-image decode is
cheaper at small sizes, so tiling applies only above 1280x1280 pixels.
"""

from __future__ import annotations

import copy
import os
from typing import Any

#: Facet sets this in the runner's environment only when it found an AMD
#: card through WSL2; that variable is what this reads.
MARKER_ENV = "HSA_ENABLE_DXG_DETECTION"
#: 1280x1280; at or below it the built flow is byte-identical to today's.
PIXEL_LIMIT = 1638400
TILE_SIZE = 1024
TILE_OVERLAP = 128
TILE_TEMPORAL_SIZE = 64
TILE_TEMPORAL_OVERLAP = 8


def amd_wsl2() -> bool:
    """Whether this machine is an AMD card under WSL2, by the marker."""
    return os.environ.get(MARKER_ENV) == "1"


def applies(width: int, height: int, amd: bool) -> bool:
    """Whether the decode of this size tiles on this machine."""
    return amd and width * height > PIXEL_LIMIT


def tiled_graph(graph: dict[str, Any]) -> dict[str, Any]:
    """The graph with every VAEDecode node rewritten as VAEDecodeTiled.

    Same ``samples`` and ``vae`` links, plus the four tile values. The
    input graph is never mutated.
    """
    rewritten = copy.deepcopy(graph)
    for body in rewritten.values():
        if isinstance(body, dict) and body.get("class_type") == "VAEDecode":
            inputs = body.get("inputs")
            kept = dict(inputs) if isinstance(inputs, dict) else {}
            kept.update(
                {
                    "tile_size": TILE_SIZE,
                    "overlap": TILE_OVERLAP,
                    "temporal_size": TILE_TEMPORAL_SIZE,
                    "temporal_overlap": TILE_TEMPORAL_OVERLAP,
                }
            )
            body["class_type"] = "VAEDecodeTiled"
            body["inputs"] = kept
    return rewritten


def record(applied: bool) -> dict[str, Any]:
    """The facet.json fields naming whether the decode ran in tiles."""
    if not applied:
        return {"decoded_in_tiles": False}
    return {
        "decoded_in_tiles": True,
        "tile_decode": {
            "tile_size": TILE_SIZE,
            "overlap": TILE_OVERLAP,
            "temporal_size": TILE_TEMPORAL_SIZE,
            "temporal_overlap": TILE_TEMPORAL_OVERLAP,
        },
    }
