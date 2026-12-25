#!/usr/bin/env python3
"""A stub Bob 1.3 engine for the bob runner tests: no download, no engine.

It answers ``--version`` with ``bob 1.3`` and the repository line, and
``eval --json --frames N [--fps F] [--size WxH] [--render OUT] SCRIPT`` with
the JSON shapes the real binary prints. The files it writes are real: a
PNG (zlib IDAT), a GIF with one Graphic Control Extension per frame, and a
Y4M with ``FRAME`` markers and 4:2:0 planes. Markers in the script steer
failures: ``__BOGUS__`` (engine error), ``__NOPART__`` (no part), ``__LEAK__``
(a part that is not watertight). Settings, written into ``SETTINGS`` by the
test that copies this file: ``version`` (the version line), ``mode=garbage``
(no JSON) and ``log`` (a file recording each call's arguments, working
directory, environment and executable).
"""

import json
import os
import struct
import sys
import zlib
from pathlib import Path

DEFAULT_W = 8
DEFAULT_H = 4
#: Steering set by the test that copies this file; the engine sees only PATH and HOME.
SETTINGS = {}


def _setting(name, default=""):
    return SETTINGS.get(name, default)


def _chunk(kind, payload):
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def _png(width, height):
    raw = b"".join(b"\x00" + b"\x40\x80\xc0" * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )


def _gif(frames, width, height):
    header = b"GIF89a" + struct.pack("<HHBBB", width, height, 0, 0, 0)
    body = b""
    for _ in range(frames):
        body += b"\x21\xf9\x04\x00\x00\x00\x00\x00"  # Graphic Control Extension
        body += b"\x2c" + struct.pack("<HHHHB", 0, 0, width, height, 0)
        body += b"\x02\x02\x44\x01\x00"  # LZW minimum code size and one sub-block
    return header + body + b"\x3b"


def _y4m(frames, width, height, fps):
    chroma = 2 * ((width + 1) // 2) * ((height + 1) // 2)
    head = f"YUV4MPEG2 W{width} H{height} F{fps}:1 Ip A1:1 C420\n".encode()
    frame = b"FRAME\n" + bytes(width * height + chroma)
    return head + frame * frames


def _size(text):
    if not text:
        return DEFAULT_W, DEFAULT_H
    width, height = text.split("x")
    return int(width), int(height)


def _parse(argv):
    """The eval flags the runner sends, with the script as the last argument."""
    opts = {"frames": 1, "fps": 24, "size": "", "render": ""}
    index = 2
    while index < len(argv) - 1:
        key = argv[index][2:]
        opts[key] = argv[index + 1]
        index += 2
    opts["script"] = argv[-1]
    return opts


def _log(argv):
    path = _setting("log")
    if not path:
        return
    entry = {"argv": argv, "exe": sys.argv[0], "cwd": os.getcwd(), "env": sorted(os.environ)}
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _part(watertight):
    part = {
        "faces": 753,
        "watertight": watertight,
        "genus": 5,
        "volume": 2.541,
        "bbox_min": [-2, -1, -0.2],
        "bbox_max": [2, 1, 0.2],
        "material": "steel",
    }
    if not watertight:
        part.update({"components": 2, "boundary_edges": 4, "open_at": [[0, 0, 0]]})
    return part


def _write(opts, text):
    render = opts["render"]
    if not render:
        return []
    width, height = _size(opts["size"])
    path = Path(render)
    if path.suffix == ".png":
        path.write_bytes(_png(width, height))
    elif path.suffix == ".gif":
        path.write_bytes(_gif(int(opts["frames"]), width, height))
    elif path.suffix == ".y4m":
        path.write_bytes(_y4m(int(opts["frames"]), width, height, int(opts["fps"])))
    else:
        return []
    return [path.name]


def _fail(message, code=1):
    sys.stdout.write(json.dumps({"ok": False, "error": message}) + "\n")
    return code


def _eval(argv):
    opts = _parse(argv)
    _log(argv)
    text = Path(opts["script"]).read_text(encoding="utf-8")
    if _setting("mode") == "garbage":
        sys.stderr.write("boom")
        return 2
    if "__BOGUS__" in text:
        return _fail("line 1 col 14: unknown function 'bogus' (see `bob spec`)")
    if "__NOPART__" in text:
        return _fail("nothing to render: the script makes no part, add a solid")
    watertight = "__LEAK__" not in text
    written = _write(opts, text)
    parts = {"plate": _part(watertight)}
    report = {
        "ok": True,
        "elapsed_ms": 417,
        "parts": parts,
        "lights": 1,
        "written": written,
        "render": f"render {opts['size'] or '8x4'} spp=8",
    }
    sys.stdout.write(json.dumps(report) + "\n")
    return 0


def main():
    argv = sys.argv[1:]
    if argv == ["--version"]:
        _log(argv)
        sys.stdout.write(_setting("version", "bob 1.3") + "\nhttps://github.com/Bndrwe/bob\n")
        return 0
    if argv[:2] == ["eval", "--json"]:
        return _eval(argv)
    sys.stderr.write(f"unknown command: {' '.join(argv)}\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
