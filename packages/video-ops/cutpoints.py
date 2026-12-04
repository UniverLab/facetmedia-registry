"""Cut times for the video-ops transcode: the requested and the applied span.

``transcode`` cuts with ``start-s``/``end-s``; with ``snap-words`` it follows a
``whisper.transcribe`` sidecar instead, moving each time to the nearest word
boundary plus ``snap-margin-s`` so a real render never clips a word nor leaves
a sliver of silence behind it. The arithmetic lives in the registry's shared
``facet_lib.snapwords``; this module only resolves the piece's inputs into the
numeric cut the command builder and the verify rule both read.

Stdlib only, so ``tests/test_video_ops_runner.py`` exercises it through the
runner without a package environment of its own.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from facet_lib import snapwords


def _opt_float(params: Mapping[str, Any], key: str) -> float | None:
    value = params.get(key)
    return None if value is None else float(value)


def resolve_cut(params: Mapping[str, Any], piece_dir: Path) -> tuple[float | None, float | None]:
    """The cut times the transcode runs on, snapping to words when ``snap-words`` is set.

    ``start-s``/``end-s`` are the requested times; with a sidecar each moves to
    the nearest word boundary plus ``snap-margin-s``. A relative sidecar path
    resolves against the piece's directory, like every other path input.
    """
    start_s = _opt_float(params, "start-s")
    end_s = _opt_float(params, "end-s")
    raw = params.get("snap-words")
    if raw is None:
        return start_s, end_s
    sidecar = Path(str(raw))
    sidecar = sidecar if sidecar.is_absolute() else (piece_dir / sidecar).resolve()
    words = snapwords.load_words(sidecar)
    margin_s = float(params.get("snap-margin-s", snapwords.DEFAULT_MARGIN_S))
    return snapwords.snap_times(start_s, end_s, words, margin_s)
