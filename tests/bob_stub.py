#!/usr/bin/env python3
"""A stub Bob 0.1.0 binary for the bob suite: no download, no engine.

Answers the flags the runner uses: ``--version``, ``lint --json <pipe>``
and ``render`` with one of ``--still`` / ``--anim``. Artifacts are canned
but honest: the PNG is a real 1 px image, the GIF carries its magic and the
Y4M opens with the ``YUV4MPEG2`` header, so the package's own magic scan
passes them. Markers in the pipe steer failures:

- ``__LINT_ERROR__``: lint reports an error instead of one watertight part.
- ``__SKIP_STILL__``: render writes every format except the still.
- ``__SKIP_ANIM__``: render writes every format except the animation.
- ``# stub-volume: <float>``: lint reports this volume instead of 11834.07.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

VERSION = "bob 0.1.0"
VOLUME = 11834.07
BBOX = [60.0, 40.0, 5.0]
PNG_1PX = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)
GIF_1PX = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
    b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00"
    b"\x02\x02D\x01\x00;"
)
Y4M = b"YUV4MPEG2 W2 H2 F24:1 Ip A1:1 C420\nFRAME\n\x00\x00\x00\x00\x00\x00\n"


def _pipe_text(argv: list[str]) -> str:
    """The pipe under test: lint's file argument, or render's stdin."""
    if "--json" in argv:
        return Path(argv[argv.index("--json") + 1]).read_text(encoding="utf-8")
    return sys.stdin.read()


def _volume(pipe: str) -> float:
    """The stub volume: the pipe's marker, or the bracket's 11834.07."""
    for line in pipe.splitlines():
        if line.startswith("# stub-volume:"):
            return float(line.split(":", 1)[1])
    return VOLUME


def _lint(argv: list[str]) -> int:
    """The deterministic lint report: one part, or the pipe's error."""
    pipe = _pipe_text(argv)
    if "__LINT_ERROR__" in pipe:
        report = {"ok": False, "errors": ["non-manifold edge at cutter"], "parts": []}
    else:
        report = {
            "ok": True,
            "errors": [],
            "parts": [
                {
                    "name": "bracket",
                    "solids": 1,
                    "volume_mm3": _volume(pipe),
                    "faces": 11,
                    "bbox_mm": list(BBOX),
                }
            ],
        }
    sys.stdout.write(json.dumps(report))
    return 0


def _artifact(path: Path) -> None:
    """One canned artifact by extension."""
    suffix = path.suffix.lower()
    if suffix == ".png":
        path.write_bytes(PNG_1PX)
    elif suffix == ".gif":
        path.write_bytes(GIF_1PX)
    elif suffix == ".y4m":
        path.write_bytes(Y4M)
    else:
        path.write_bytes(PNG_1PX)


def _render(argv: list[str]) -> int:
    """One render: write the still or the animation unless skipped."""
    pipe = _pipe_text(argv)
    try:
        target = _render_target(argv)
    except ValueError as exc:
        sys.stderr.write(str(exc))
        return 2
    if target.suffix.lower() == ".png" and "__SKIP_STILL__" in pipe:
        return 0
    if target.suffix.lower() in (".gif", ".y4m") and "__SKIP_ANIM__" in pipe:
        return 0
    _artifact(target)
    return 0


def _render_target(argv: list[str]) -> Path:
    """The file after ``--still`` or ``--anim``."""
    for flag in ("--still", "--anim"):
        if flag in argv:
            return Path(argv[argv.index(flag) + 1])
    raise ValueError("stub bob render needs --still or --anim")


def main(argv: list[str]) -> int:
    if argv == ["--version"]:
        sys.stdout.write(VERSION + "\n")
        return 0
    if argv[:2] == ["lint", "--json"]:
        return _lint(argv)
    if argv[:1] == ["render"]:
        return _render(argv)
    sys.stderr.write(f"stub bob: unknown argv {argv}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
