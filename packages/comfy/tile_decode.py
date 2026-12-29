"""Tiled VAE decode for large images and clips on an AMD card under WSL2.

A 2048x2048 z-image decode asks the VAE for ~19 GB at once and the
watchdog cuts it at 300 s. With VAEDecodeTiled (tile 1024, overlap 128,
temporal 64/8) it completes with identical pixels. Whole-image decode is
cheaper at small sizes, so tiling applies only above 1280x1280 pixels.

A wan22-i2v clip decodes in tiles above 832x480 or 49 frames, with tile
256, overlap 64, temporal overlap 8 and a temporal window that covers
all the frames (64 up to 64 frames, else 128). Clips above 1280x704 or
121 frames are refused on that machine: they were never measured.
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

#: 832x480: a clip at or below it, of 49 frames or fewer, decodes whole.
CLIP_PIXEL_LIMIT = 399360
#: 1280x704: the largest clip size that was tested.
CLIP_MAX_PIXELS = 901120
CLIP_FRAMES_LIMIT = 49
CLIP_MAX_FRAMES = 121
CLIP_TILE_SIZE = 256
CLIP_OVERLAP = 64
CLIP_TEMPORAL_OVERLAP = 8
CLIP_TEMPORAL_SHORT = 64
CLIP_TEMPORAL_LONG = 128
CLIP_TEMPORAL_SHORT_FRAMES = 64


def amd_wsl2() -> bool:
    """Whether this machine is an AMD card under WSL2, by the marker."""
    return os.environ.get(MARKER_ENV) == "1"


def applies(width: int, height: int, amd: bool) -> bool:
    """Whether the decode of this size tiles on this machine."""
    return amd and width * height > PIXEL_LIMIT


def clip_temporal_size(frames: int) -> int:
    """The temporal window that covers every frame of a clip."""
    return CLIP_TEMPORAL_SHORT if frames <= CLIP_TEMPORAL_SHORT_FRAMES else CLIP_TEMPORAL_LONG


def clip_applies(width: int, height: int, frames: int, amd: bool) -> bool:
    """Whether a built clip decodes in tiles on this machine."""
    return amd and (width * height > CLIP_PIXEL_LIMIT or frames > CLIP_FRAMES_LIMIT)


def clip_over_limit(width: int, height: int, frames: int) -> bool:
    """Whether a clip is above the largest size tested on an AMD card under WSL2."""
    return width * height > CLIP_MAX_PIXELS or frames > CLIP_MAX_FRAMES


def clip_limit_msg(width: int, height: int, frames: int) -> str:
    """The refusal for a clip above the tested maximum."""
    return (
        "on an AMD card under WSL2 clips are limited to 1280x704 and 121 frames "
        f"(tested maximum); asked {width}x{height} and {frames} frames"
    )


def tiled_graph(
    graph: dict[str, Any],
    tile_size: int = TILE_SIZE,
    overlap: int = TILE_OVERLAP,
    temporal_size: int = TILE_TEMPORAL_SIZE,
    temporal_overlap: int = TILE_TEMPORAL_OVERLAP,
) -> dict[str, Any]:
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
                    "tile_size": tile_size,
                    "overlap": overlap,
                    "temporal_size": temporal_size,
                    "temporal_overlap": temporal_overlap,
                }
            )
            body["class_type"] = "VAEDecodeTiled"
            body["inputs"] = kept
    return rewritten


def record(applied: bool, temporal_size: int | None = None) -> dict[str, Any]:
    """The facet.json fields naming whether the decode ran in tiles.

    A ``temporal_size`` means a clip was tiled, with the clip's tile values;
    without it the four values are the still's.
    """
    if not applied:
        return {"decoded_in_tiles": False}
    if temporal_size is None:
        values = {
            "tile_size": TILE_SIZE,
            "overlap": TILE_OVERLAP,
            "temporal_size": TILE_TEMPORAL_SIZE,
            "temporal_overlap": TILE_TEMPORAL_OVERLAP,
        }
    else:
        values = {
            "tile_size": CLIP_TILE_SIZE,
            "overlap": CLIP_OVERLAP,
            "temporal_size": temporal_size,
            "temporal_overlap": CLIP_TEMPORAL_OVERLAP,
        }
    return {"decoded_in_tiles": True, "tile_decode": values}
