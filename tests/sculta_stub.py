#!/usr/bin/env python3
"""A stub Sculta 0.4.7 binary for the sculta suite: no download, no engine.

Answers the flags the runner uses: ``--version``, ``lint --json <pipe>``
and ``eval --strict --scene`` with one of ``--out`` / ``--draw`` /
``--render --view quad``. Artifacts are canned but honest: the STEP is real
AP214 text with one solid, six faces and a 60x40x5 mm point cloud, so the
package's own STEP scan measures it. Markers in the pipe steer failures:

- ``__LINT_ERROR__``: lint reports an error instead of one watertight part.
- ``__SKIP_STEP__``: eval writes every format except the STEP.
- ``__SKIP_SVG__``: eval skips the optional SVG (reported, not fatal).
- ``__FAIL_SVG__``: eval for the optional SVG exits non-zero (reported, not fatal).
- ``# stub-volume: <float>``: lint reports this volume instead of 11834.07.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

VERSION = "sculta 0.4.7"
VOLUME = 11834.07
BBOX = [60.0, 40.0, 5.0]
PNG_1PX = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="60mm" '
    'height="40mm" viewBox="0 0 60 40"><rect x="0" y="0" width="60" '
    'height="40" fill="none" stroke="black"/></svg>\n'
)
STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('sculta 0.4.7'),'2;1');
FILE_NAME('bracket.step','2026-12-21T00:00:00',('facet'),('facet'),'','sculta 0.4.7','');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
#1=MANIFOLD_SOLID_BREP('bracket',#2);
#2=CLOSED_SHELL('',(#3,#4,#5,#6,#7,#8));
#3=ADVANCED_FACE('',(#9),#100,.T.);
#4=ADVANCED_FACE('',(#9),#100,.T.);
#5=ADVANCED_FACE('',(#9),#100,.T.);
#6=ADVANCED_FACE('',(#9),#100,.T.);
#7=ADVANCED_FACE('',(#9),#100,.T.);
#8=ADVANCED_FACE('',(#9),#100,.T.);
#9=FACE_BOUND('',#10,.T.);
#10=EDGE_LOOP('',(#11));
#11=ORIENTED_EDGE('',*,*,#12,.T.);
#12=EDGE_CURVE('',#13,#14,#15,.T.);
#13=VERTEX_POINT('',#20);
#14=VERTEX_POINT('',#21);
#20=CARTESIAN_POINT('',(0.,0.,0.));
#21=CARTESIAN_POINT('',(60.,0.,0.));
#22=CARTESIAN_POINT('',(60.,40.,0.));
#23=CARTESIAN_POINT('',(0.,40.,0.));
#24=CARTESIAN_POINT('',(0.,0.,5.));
#25=CARTESIAN_POINT('',(60.,0.,5.));
#26=CARTESIAN_POINT('',(60.,40.,5.));
#27=CARTESIAN_POINT('',(0.,40.,5.));
ENDSEC;
END-ISO-10303-21;
"""
STL = """solid bracket
facet normal 0 0 -1
 outer loop
  vertex 0 0 0
  vertex 60 0 0
  vertex 60 40 0
 endloop
endfacet
endsolid bracket
"""
OBJ = """o bracket
v 0 0 0
v 60 0 0
v 60 40 0
v 0 40 0
f 1 2 3
f 1 3 4
"""


def _pipe_text(argv: list[str]) -> str:
    """The pipe under test: lint's file argument, or eval's stdin."""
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
    writers = {
        ".step": STEP,
        ".stl": STL,
        ".obj": OBJ,
        ".svg": SVG,
    }
    suffix = path.suffix.lower()
    if suffix == ".glb":
        path.write_bytes(b"glTF" + b"\x00" * 60)
    elif suffix == ".png":
        path.write_bytes(PNG_1PX)
    else:
        path.write_text(writers[suffix], encoding="utf-8")


def _eval(argv: list[str]) -> int:
    """One eval: write the flagged artifact unless the pipe skips it."""
    pipe = _pipe_text(argv)
    try:
        target = _flag_target(argv)
    except ValueError as exc:
        sys.stderr.write(str(exc))
        return 2
    if target.suffix.lower() == ".step" and "__SKIP_STEP__" in pipe:
        return 0
    if target.suffix.lower() == ".svg" and "__SKIP_SVG__" in pipe:
        return 0
    if target.suffix.lower() == ".svg" and "__FAIL_SVG__" in pipe:
        sys.stderr.write("stub sculta: svg draw failed\n")
        return 1
    _artifact(target)
    return 0


def _flag_target(argv: list[str]) -> Path:
    """The file after ``--out``, ``--draw`` or ``--render``."""
    for flag in ("--out", "--draw", "--render"):
        if flag in argv:
            return Path(argv[argv.index(flag) + 1])
    raise ValueError("stub sculta eval needs --out, --draw or --render")


def main(argv: list[str]) -> int:
    if argv == ["--version"]:
        sys.stdout.write(VERSION + "\n")
        return 0
    if argv[:2] == ["lint", "--json"]:
        return _lint(argv)
    if argv[:3] == ["eval", "--strict", "--scene"]:
        return _eval(argv)
    sys.stderr.write(f"stub sculta: unknown argv {argv}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
