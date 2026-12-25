"""The optional image controls of byok-openai: reference images, a mask and a background.

Every control is read and checked in the plan step, so a refusal comes before
any network call, any spend and any key read. A piece that sets none of them
keeps today's request. Reference images and the mask leave the computer and go
to OpenAI; this module never records their paths or their bytes, only digests.
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

#: The most reference images one edit takes, and the largest image_url string the API states.
MAX_REFERENCES = 16
IMAGE_URL_LIMIT = 20_971_520
#: The background values the API takes; transparent needs the PNG the asset is.
BACKGROUNDS = ("auto", "transparent", "opaque")
#: The sniffed kinds, and the MIME each one is sent as.
MIMES = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
#: The PNG header: the colour type byte, and the colour types that carry an alpha channel.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_HEADER_BYTES = 24
PNG_COLOUR_OFFSET = 25
PNG_ALPHA_TYPES = (4, 6)
#: The JPEG markers: the start of a frame (SOF0 to SOF15 except DHT, JPG and DAC), and the
#: standalone markers that carry no length field.
JPEG_SIGNATURE = b"\xff\xd8\xff"
JPEG_MARKER = 0xFF
JPEG_LENGTH_BYTES = 2
JPEG_FIRST_FRAME = 0xC0
JPEG_LAST_FRAME = 0xCF
JPEG_NOT_FRAMES = (0xC4, 0xC8, 0xCC)
JPEG_STANDALONE = (0x01, 0xD8, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7)
JPEG_END = 0xD9
JPEG_FRAME_BYTES = 9
#: The WebP container: RIFF, a size, then WEBP.
WEBP_HEAD_BYTES = 12


class Image(NamedTuple):
    """One image the request sends: its sniffed kind, its bytes and their SHA-256 hex."""

    kind: str
    data: bytes
    digest: str

    @property
    def url(self) -> str:
        """The data URL the API takes for this image."""
        encoded = base64.b64encode(self.data).decode("ascii")
        return f"data:{MIMES[self.kind]};base64,{encoded}"


class Controls(NamedTuple):
    """The validated optional controls of one call; an unset control is None or empty."""

    references: tuple[Image, ...]
    mask: Image | None
    background: str | None


def sniff(data: bytes) -> str | None:
    """The kind of image the bytes are, read from the signature; None for any other file."""
    if data.startswith(PNG_SIGNATURE):
        return "png"
    if data.startswith(JPEG_SIGNATURE):
        return "jpeg"
    if len(data) >= WEBP_HEAD_BYTES and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def png_size(data: bytes) -> tuple[int, int] | None:
    """The width and height of a PNG from its IHDR header, or none when it is not one."""
    if len(data) < PNG_HEADER_BYTES or not data.startswith(PNG_SIGNATURE):
        return None
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    if width < 1 or height < 1:
        return None
    return width, height


def png_has_alpha(data: bytes) -> bool:
    """Whether the PNG's IHDR colour type carries an alpha channel (4 or 6)."""
    return len(data) > PNG_COLOUR_OFFSET and data[PNG_COLOUR_OFFSET] in PNG_ALPHA_TYPES


def _jpeg_frame(data: bytes, position: int) -> tuple[int, int] | None:
    """The width and height of the frame whose marker sits at position, or none when short."""
    if position + JPEG_FRAME_BYTES > len(data):
        return None
    height = int.from_bytes(data[position + 5 : position + 7], "big")
    width = int.from_bytes(data[position + 7 : position + 9], "big")
    return (width, height) if width and height else None


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """The width and height of a JPEG from its start-of-frame marker, or none when unreadable."""
    if not data.startswith(JPEG_SIGNATURE):
        return None
    position = len(JPEG_SIGNATURE) - 1
    while position + 4 <= len(data):
        if data[position] != JPEG_MARKER:
            return None
        marker = data[position + 1]
        if marker == JPEG_MARKER:
            position += 1
            continue
        if marker == JPEG_END:
            return None
        if JPEG_FIRST_FRAME <= marker <= JPEG_LAST_FRAME and marker not in JPEG_NOT_FRAMES:
            return _jpeg_frame(data, position)
        if marker in JPEG_STANDALONE:
            position += 2
            continue
        length = int.from_bytes(data[position + 2 : position + 4], "big")
        if length < JPEG_LENGTH_BYTES:
            return None
        position += 2 + length
    return None


def image_size(kind: str, data: bytes) -> tuple[int, int] | None:
    """The pixel size of a PNG or JPEG; None for WebP, whose size this package does not read."""
    if kind == "png":
        return png_size(data)
    if kind == "jpeg":
        return jpeg_size(data)
    return None


def _url_length(kind: str, size: int) -> int:
    """The length of the image_url string for this many raw bytes, without encoding them."""
    prefix = len(f"data:{MIMES[kind]};base64,")
    return prefix + 4 * ((size + 2) // 3)


def _image(kind: str, data: bytes, label: str) -> Image:
    """The Image of sniffed bytes, refused when its image_url string is over the API's limit."""
    length = _url_length(kind, len(data))
    if length > IMAGE_URL_LIMIT:
        raise ValueError(
            f"{label} is {length} characters as an image_url, over the {IMAGE_URL_LIMIT} "
            "the API takes: use a smaller file"
        )
    return Image(kind, data, hashlib.sha256(data).hexdigest())


def _read(path: Path, label: str) -> bytes:
    """The bytes of a file beside the piece, refused with its fix when it cannot be read."""
    try:
        return path.read_bytes()
    except OSError:
        raise ValueError(f"{label} {path} cannot be read: check that the file exists") from None


def _reference(item: Any, piece_dir: Path, position: int) -> Image:
    """The reference at this position: a PNG, JPEG or WebP file named by its {path}."""
    label = f"reference {position}"
    path = item.get("path") if isinstance(item, dict) else None
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"{label} has no path: give it a {{path}} to a PNG, JPEG or WebP file")
    data = _read(piece_dir / path, label)
    kind = sniff(data)
    if kind is None:
        raise ValueError(f"{label} {path} is not a PNG, JPEG or WebP file: save it as one of those")
    return _image(kind, data, label)


def _reference_items(inputs: Mapping[str, Any]) -> list[Any]:
    """The references the piece names; an empty or absent list means none."""
    raw = inputs.get("references")
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("references is not a list of {path} items")
    if len(raw) > MAX_REFERENCES:
        excess = len(raw) - MAX_REFERENCES
        raise ValueError(
            f"references holds {len(raw)} images; the most is {MAX_REFERENCES}: remove {excess}"
        )
    return raw


def _first_size(references: tuple[Image, ...]) -> tuple[int, int]:
    """The pixel size of the first reference, refused when it is a WebP or unreadable."""
    first = references[0]
    if first.kind == "webp":
        raise ValueError("a mask needs a PNG or JPEG first reference so its size can be read")
    size = image_size(first.kind, first.data)
    if size is None:
        raise ValueError(
            "the first reference's size cannot be read: save it as a standard PNG or JPEG"
        )
    return size


def _mask(value: Any, piece_dir: Path, references: tuple[Image, ...]) -> Image | None:
    """The mask: a PNG with an alpha channel, the size of the first reference; None when unset."""
    if not value:
        return None
    if not references:
        raise ValueError("a mask needs references: add the reference image the mask applies to")
    if not isinstance(value, str):
        raise ValueError("mask is not a path to a PNG file")
    data = _read(piece_dir / value, "the mask")
    measured = png_size(data)
    if sniff(data) != "png" or measured is None:
        raise ValueError("the mask is not a PNG: save it as a PNG with an alpha channel")
    if not png_has_alpha(data):
        raise ValueError(
            "the mask has no alpha channel: save it as an RGBA PNG (colour type 4 or 6)"
        )
    expected = _first_size(references)
    if measured != expected:
        raise ValueError(
            f"the mask is {measured[0]}x{measured[1]} but the first reference is "
            f"{expected[0]}x{expected[1]}: resize the mask to match the first reference"
        )
    return _image("png", data, "the mask")


def _background(value: Any) -> str | None:
    """The background the piece names, refused when the API does not take it; None when unset."""
    if not value:
        return None
    if value not in BACKGROUNDS:
        raise ValueError(f"unknown background {value!r}: one of {', '.join(BACKGROUNDS)}")
    return str(value)


def image_rate(prices: Mapping[str, Any]) -> float:
    """The input image rate per million tokens, refused when the price table does not hold it."""
    rate = prices.get("tokens", {}).get("image_input_per_million")
    if isinstance(rate, bool) or not isinstance(rate, int | float):
        raise ValueError("prices.toml has no image_input_per_million; add it before sending images")
    return float(rate)


def image_quote(prices: Mapping[str, Any]) -> str:
    """The quote-basis sentence for input images: billed on top, never estimated."""
    return (
        f"input images are billed on top at {image_rate(prices)} USD per million image tokens "
        "and are not estimated here: OpenAI documents no token count per input image"
    )


def read_controls(
    inputs: Mapping[str, Any], piece_dir: Path, prices: Mapping[str, Any]
) -> Controls:
    """The validated controls of one piece; every refusal names what to fix."""
    references = tuple(
        _reference(item, piece_dir, position)
        for position, item in enumerate(_reference_items(inputs), start=1)
    )
    if references:
        image_rate(prices)
    return Controls(
        references,
        _mask(inputs.get("mask"), piece_dir, references),
        _background(inputs.get("background")),
    )


def record(controls: Controls) -> dict[str, Any]:
    """The params the asset record gains, for the controls used only: digests, never bytes."""
    fields: dict[str, Any] = {}
    if controls.references:
        fields["references"] = [image.digest for image in controls.references]
    if controls.mask is not None:
        fields["mask"] = controls.mask.digest
    if controls.background is not None:
        fields["background"] = controls.background
    return fields


def token_usage(usage: Mapping[str, Any] | None) -> dict[str, Any]:
    """The image, text and output token counts the response states; absent ones are omitted."""
    if usage is None:
        return {}
    result: dict[str, Any] = {}
    details = usage.get("input_tokens_details")
    if isinstance(details, dict):
        kept = {key: details[key] for key in ("image_tokens", "text_tokens") if key in details}
        if kept:
            result["input_tokens_details"] = kept
    if "output_tokens" in usage:
        result["output_tokens"] = usage["output_tokens"]
    return result
