"""The optional controls of the byok-google generate capability.

The runner reads the inputs; this module checks them against each model's
limits, reads the image files, and shapes the request parts, the request
extras and the record. Every refusal is a ValueError that names the model
and what it allows, raised in the plan step: before any network call, spend
or key read. Unset controls change nothing: no control sends exactly the
request the runner sent before.
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

#: The models that take each control, with the values each model allows.
_ASPECTS_FULL = (
    "1:1",
    "1:4",
    "1:8",
    "2:3",
    "3:2",
    "3:4",
    "4:1",
    "4:3",
    "4:5",
    "5:4",
    "8:1",
    "9:16",
    "16:9",
    "21:9",
)
_ASPECTS_LITE = ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
_THINKING_FULL = ("minimal", "medium", "high")
_THINKING_LITE = ("minimal", "high")
ASPECT_RATIOS: dict[str, tuple[str, ...]] = {
    "gemini-nano-banana-3": _ASPECTS_FULL,
    "gemini-nano-banana-2.1": _ASPECTS_FULL,
    "gemini-3.1-flash-image": _ASPECTS_FULL,
    "gemini-3.1-flash-lite-image": _ASPECTS_LITE,
}
THINKING_LEVELS: dict[str, tuple[str, ...]] = {
    "gemini-nano-banana-3": _THINKING_FULL,
    "gemini-nano-banana-2.1": _THINKING_FULL,
    "gemini-3.1-flash-image": _THINKING_LITE,
    "gemini-3.1-flash-lite-image": _THINKING_LITE,
}
#: The only model that takes a background choice and the edit control.
NANO_BANANA_3 = "gemini-nano-banana-3"
BACKGROUNDS = ("auto", "transparent", "opaque")
#: The image limits: 14 images in total, 14,000,000 raw bytes, and the base image's shape.
MAX_IMAGES = 14
MAX_TOTAL_BYTES = 14_000_000
MIN_BASE_SIDE = 512
MAX_SIDE_RATIO = 8
#: Each image sent counts as this many input tokens in the quote.
TOKENS_PER_IMAGE = 1120
#: The file signatures the runner reads; it never decodes an image.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
PNG_HEADER_BYTES = 24
PNG_MIME = "image/png"
JPEG_MIME = "image/jpeg"
#: The edit control's roles, as the request and the record name them.
BASE_ROLE = "base_image"
MASK_ROLE = "mask"
#: The manifest's input names, kebab-case as the registry requires.
BASE_INPUT = "base-image"
MASK_INPUT = "mask"
ASPECT_INPUT = "aspect-ratio"
THINKING_INPUT = "thinking-level"


class Image(NamedTuple):
    """One image file the request sends: its MIME type, raw bytes and SHA-256 hex."""

    mime: str
    data: bytes
    sha256: str


class Controls(NamedTuple):
    """The validated controls of one piece; empty values mean the control is unset."""

    references: tuple[Image, ...]
    base: Image | None
    mask: Image | None
    aspect_ratio: str
    background: str
    thinking_level: str


def png_size(data: bytes) -> tuple[int, int] | None:
    """The width and height of a PNG from its IHDR header, or none when it is not one."""
    if len(data) < PNG_HEADER_BYTES or not data.startswith(PNG_SIGNATURE):
        return None
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    if width < 1 or height < 1:
        return None
    return width, height


def _given(inputs: Mapping[str, Any], key: str) -> Any:
    """The input's value, or none when the piece does not set it."""
    value = inputs.get(key)
    return None if value in (None, "") else value


def _choice(value: Any, allowed: tuple[str, ...], model: str, name: str) -> str:
    """The value when the model allows it, refused with the allowed values otherwise."""
    if value is None:
        return ""
    if value not in allowed:
        raise ValueError(f"{model} does not take {name} {value!r}: one of {', '.join(allowed)}")
    return str(value)


def _background(inputs: Mapping[str, Any], model: str) -> str:
    """The background choice, refused on every model but the one that supports it."""
    value = _given(inputs, "background")
    if value is not None and model != NANO_BANANA_3:
        raise ValueError(f"{model} does not take background: only {NANO_BANANA_3} does")
    return _choice(value, BACKGROUNDS, model, "background")


def _reference_paths(inputs: Mapping[str, Any], model: str) -> list[str]:
    """The reference paths the piece names, in order; an empty list when none are set."""
    raw = inputs.get("references")
    if raw is None or raw == []:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{model} takes references as a list of {{path}} items")
    paths: list[str] = []
    for item in raw:
        path = item.get("path") if isinstance(item, Mapping) else None
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"{model}: each reference needs a path to a PNG or JPEG file")
        paths.append(path)
    return paths


def _edit_paths(inputs: Mapping[str, Any], model: str) -> tuple[str, str] | None:
    """The base image and mask paths of the edit control, or none when it is unset."""
    raw = inputs.get("edit")
    if raw is None:
        return None
    if model != NANO_BANANA_3:
        raise ValueError(f"{model} does not take edit: only {NANO_BANANA_3} does")
    base = raw.get(BASE_INPUT) if isinstance(raw, Mapping) else None
    mask = raw.get(MASK_INPUT) if isinstance(raw, Mapping) else None
    if not (isinstance(base, str) and base.strip() and isinstance(mask, str) and mask.strip()):
        raise ValueError(f"{model}: edit needs both base-image and mask, each a PNG path")
    return base, mask


def _check_count(references: int, edit: bool, model: str) -> None:
    """The image count: 14 in total, the base image and the mask included."""
    total = references + (2 if edit else 0)
    if total > MAX_IMAGES:
        raise ValueError(
            f"{model} takes at most {MAX_IMAGES} images in total, references, base image "
            f"and mask included; got {total}"
        )


def _read(piece_dir: Path, name: str, model: str) -> bytes:
    """The bytes of one file the piece names, resolved relative to the piece."""
    try:
        return (piece_dir / name).read_bytes()
    except OSError:
        raise ValueError(f"{model}: cannot read {name}") from None


def _reference(piece_dir: Path, name: str, model: str) -> Image:
    """One reference image, refused unless its signature says PNG or JPEG."""
    data = _read(piece_dir, name, model)
    if data.startswith(PNG_SIGNATURE):
        return _image(PNG_MIME, data)
    if data.startswith(JPEG_SIGNATURE):
        return _image(JPEG_MIME, data)
    raise ValueError(f"{model} takes PNG or JPEG references: {name} is neither")


def _image(mime: str, data: bytes) -> Image:
    """The image record of one file: its MIME type, bytes and SHA-256 hex."""
    return Image(mime, data, hashlib.sha256(data).hexdigest())


def _png(piece_dir: Path, name: str, role: str, model: str) -> tuple[bytes, tuple[int, int]]:
    """The bytes and the IHDR size of one PNG the edit names; refused when it is not a PNG."""
    data = _read(piece_dir, name, model)
    size = png_size(data) if data.startswith(PNG_SIGNATURE) else None
    if size is None:
        raise ValueError(f"{model} needs a PNG {role}: {name} is not a PNG")
    return data, size


def _check_base(size: tuple[int, int], name: str, model: str) -> None:
    """The base image's shape: at least 512 pixels on each side, no side ratio above 8:1."""
    width, height = size
    if min(size) < MIN_BASE_SIDE:
        raise ValueError(
            f"{model} needs a base-image at least {MIN_BASE_SIDE} pixels on each side: "
            f"{name} is {width}x{height}"
        )
    if max(size) > MAX_SIDE_RATIO * min(size):
        raise ValueError(
            f"{model} needs a base-image with sides no more than {MAX_SIDE_RATIO}:1 apart: "
            f"{name} is {width}x{height}"
        )


def _load_edit(piece_dir: Path, paths: tuple[str, str], model: str) -> tuple[Image, Image]:
    """The base image and the mask, checked against each other and the base image's shape."""
    base_name, mask_name = paths
    base_data, base_size = _png(piece_dir, base_name, BASE_INPUT, model)
    _check_base(base_size, base_name, model)
    mask_data, mask_size = _png(piece_dir, mask_name, MASK_INPUT, model)
    if mask_size != base_size:
        raise ValueError(
            f"{model} needs the mask the same size as the base-image: {mask_name} is "
            f"{mask_size[0]}x{mask_size[1]}, base-image is {base_size[0]}x{base_size[1]}"
        )
    return _image(PNG_MIME, base_data), _image(PNG_MIME, mask_data)


def _check_total(images: list[Image], model: str) -> None:
    """The raw size of all images together, refused above the limit."""
    total = sum(len(image.data) for image in images)
    if total > MAX_TOTAL_BYTES:
        raise ValueError(
            f"{model} takes at most {MAX_TOTAL_BYTES:,} bytes of images in total; got {total:,}"
        )


def read_controls(inputs: Mapping[str, Any], piece_dir: Path, model: str) -> Controls:
    """The validated controls of one piece for one model; every refusal names the model."""
    references = _reference_paths(inputs, model)
    edit = _edit_paths(inputs, model)
    _check_count(len(references), edit is not None, model)
    aspect = _choice(_given(inputs, ASPECT_INPUT), ASPECT_RATIOS[model], model, ASPECT_INPUT)
    background = _background(inputs, model)
    thinking = _choice(
        _given(inputs, THINKING_INPUT), THINKING_LEVELS[model], model, THINKING_INPUT
    )
    images = tuple(_reference(piece_dir, name, model) for name in references)
    base: Image | None = None
    mask: Image | None = None
    if edit is not None:
        base, mask = _load_edit(piece_dir, edit, model)
    sent = [*images, *(image for image in (base, mask) if image is not None)]
    _check_total(sent, model)
    return Controls(images, base, mask, aspect, background, thinking)


def image_count(controls: Controls) -> int:
    """The images the request sends: the references, and the base image and mask when set."""
    return len(controls.references) + (2 if controls.base is not None else 0)


def _part(image: Image) -> dict[str, Any]:
    """One image content item of the request input."""
    return {"type": "image", "mime_type": image.mime, "data": base64.b64encode(image.data).decode()}


def _edit_part(image: Image, role: str) -> dict[str, Any]:
    """The base image or the mask, annotated with the role the request gives it."""
    part = _part(image)
    part["annotations"] = [{"type": "image_metadata", "reference_type": role}]
    return part


def parts(controls: Controls) -> list[dict[str, Any]]:
    """The image items that follow the text part: references in order, then the edit pair."""
    items = [_part(image) for image in controls.references]
    if controls.base is not None and controls.mask is not None:
        items.append(_edit_part(controls.base, BASE_ROLE))
        items.append(_edit_part(controls.mask, MASK_ROLE))
    return items


def format_extras(controls: Controls) -> dict[str, str]:
    """The response_format keys the set controls add, in request order."""
    extras: dict[str, str] = {}
    if controls.aspect_ratio:
        extras["aspect_ratio"] = controls.aspect_ratio
    if controls.background:
        extras["background"] = controls.background
    return extras


def body_extras(controls: Controls) -> dict[str, Any]:
    """The top-level request keys the set controls add: the edit modalities, the thinking level."""
    extras: dict[str, Any] = {}
    if controls.base is not None:
        extras["response_modalities"] = ["text", "image"]
    if controls.thinking_level:
        extras["generation_config"] = {"thinking_level": controls.thinking_level}
    return extras


def record(controls: Controls) -> dict[str, Any]:
    """The asset record of the set controls: image hashes and choices, never paths or bytes."""
    kept: dict[str, Any] = {}
    if controls.references:
        kept["references"] = [image.sha256 for image in controls.references]
    if controls.base is not None and controls.mask is not None:
        kept["edit"] = {BASE_ROLE: controls.base.sha256, MASK_ROLE: controls.mask.sha256}
    if controls.aspect_ratio:
        kept["aspect_ratio"] = controls.aspect_ratio
    if controls.background:
        kept["background"] = controls.background
    if controls.thinking_level:
        kept["thinking_level"] = controls.thinking_level
    return kept
