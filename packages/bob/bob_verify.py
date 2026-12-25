"""Frame counters for the animation containers verify checks.

A GIF is counted by walking its block structure: one Graphic Control
Extension (``0x21 0xF9``) per frame. A Y4M is counted from its header and the
file size: each frame is ``W*H + 2*ceil(W/2)*ceil(H/2) + 6`` bytes (the
``FRAME\\n`` marker included), after the header line.
"""

from __future__ import annotations

GIF_MAGICS = (b"GIF87a", b"GIF89a")
GCE_LABEL = 0xF9
EXTENSION = 0x21
IMAGE = 0x2C
TRAILER = 0x3B
FRAME_MARKER = 6
#: Bytes of the GIF signature and logical screen descriptor.
GIF_HEADER_BYTES = 13
GIF_PACKED_AT = 10
IMAGE_DESCRIPTOR_BYTES = 10


def _color_table_bytes(packed: int) -> int:
    """Bytes of a global or local colour table named by a packed flag byte."""
    return 3 * 2 ** ((packed & 7) + 1) if packed & 0x80 else 0


def _skip_sub_blocks(data: bytes, pos: int) -> int:
    """Step over length-prefixed data sub-blocks and their zero terminator."""
    while True:
        if pos >= len(data):
            raise ValueError("bob: GIF ends inside a data block")
        length = data[pos]
        pos += 1
        if length == 0:
            return pos
        pos += length


def gif_frames(data: bytes) -> int:
    """The number of frames: one Graphic Control Extension per frame."""
    if data[:6] not in GIF_MAGICS or len(data) < GIF_HEADER_BYTES:
        raise ValueError("bob: not a GIF: the GIF89a or GIF87a signature is missing")
    pos = GIF_HEADER_BYTES + _color_table_bytes(data[GIF_PACKED_AT])
    frames = 0
    while pos < len(data):
        block = data[pos]
        pos += 1
        if block == TRAILER:
            return frames
        if block == EXTENSION:
            if pos >= len(data):
                raise ValueError("bob: GIF ends inside an extension")
            frames += data[pos] == GCE_LABEL
            pos = _skip_sub_blocks(data, pos + 1)
        elif block == IMAGE:
            if pos + IMAGE_DESCRIPTOR_BYTES > len(data):
                raise ValueError("bob: GIF ends inside an image descriptor")
            pos += 9 + _color_table_bytes(data[pos + 8]) + 1
            pos = _skip_sub_blocks(data, pos)
        else:
            raise ValueError(f"bob: GIF has an unknown block 0x{block:02x} at byte {pos - 1}")
    raise ValueError("bob: GIF has no trailer: the file is cut short")


def _header_dimensions(header: bytes) -> tuple[int, int]:
    """Width and height from a YUV4MPEG2 header line."""
    width = height = 0
    for token in header.split()[1:]:
        if token[:1] == b"W":
            width = int(token[1:])
        elif token[:1] == b"H":
            height = int(token[1:])
    if width <= 0 or height <= 0:
        raise ValueError("bob: Y4M header carries no positive W and H")
    return width, height


def y4m_frames(data: bytes) -> int:
    """The number of frames after the header line, from the 4:2:0 frame size."""
    if not data.startswith(b"YUV4MPEG2"):
        raise ValueError("bob: not a Y4M: the YUV4MPEG2 header is missing")
    end = data.find(b"\n")
    if end < 0:
        raise ValueError("bob: Y4M header line is not terminated")
    width, height = _header_dimensions(data[:end])
    frame_bytes = width * height + 2 * ((width + 1) // 2) * ((height + 1) // 2) + FRAME_MARKER
    body = len(data) - end - 1
    if body % frame_bytes:
        raise ValueError(f"bob: Y4M body of {body} bytes is not whole {frame_bytes}-byte frames")
    return body // frame_bytes
