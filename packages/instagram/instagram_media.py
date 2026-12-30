"""Local preparation of the media Instagram publishes: images to JPEG, videos checked.

An image is converted to a JPEG that Instagram accepts: its colour goes to
sRGB (an embedded ICC profile is converted with ``PIL.ImageCms``, an
untagged image is taken as sRGB), transparency is flattened onto white, the
width is kept within 320 to 1440 pixels and the file within 8,000,000 bytes.
An image whose aspect ratio lies outside 0.8 (4:5) to 1.91 is refused, never
cropped. A video is only checked for its extension and size; its codec,
duration and frame rate are Meta's to judge.

Requires: pillow==13.0.0
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import NamedTuple

from PIL import Image, ImageCms

#: The narrowest width Instagram takes; a smaller image is scaled up to it.
MIN_WIDTH = 320
#: The widest width Instagram takes; a larger image is scaled down to it.
MAX_WIDTH = 1440
#: The smallest aspect ratio (width over height), 4:5.
MIN_RATIO = 0.8
#: The largest aspect ratio (width over height), 1.91:1.
MAX_RATIO = 1.91
#: The largest JPEG the image may be saved as.
MAX_IMAGE_BYTES = 8_000_000
#: The JPEG qualities tried in turn, the first that fits wins.
JPEG_QUALITIES = (92, 87, 82, 77, 72, 70)
#: The image extensions a post takes; each is converted to a JPEG before it is staged.
IMAGE_SUFFIXES = (".png", ".webp", ".jpg", ".jpeg", ".bmp")
#: The video extensions Instagram takes.
VIDEO_SUFFIXES = (".mp4", ".mov")
#: The largest video file Instagram takes.
MAX_VIDEO_BYTES = 300_000_000
#: The backdrop transparency is flattened onto.
WHITE = (255, 255, 255)


class PreparedImage(NamedTuple):
    """A converted JPEG, its path and its pixel size."""

    path: Path
    width: int
    height: int


def _check_ratio(width: int, height: int) -> None:
    """Refuse an aspect ratio outside the allowed range; the image is never cropped."""
    ratio = width / height
    if not MIN_RATIO <= ratio <= MAX_RATIO:
        raise ValueError(
            f"the image aspect ratio is {ratio:.3f} (width divided by height); Instagram "
            f"allows {MIN_RATIO} (4:5) to {MAX_RATIO} inclusive, and the image is not cropped"
        )


def _flatten(image: Image.Image) -> Image.Image:
    """The image as RGB, with any transparency composited onto white."""
    if "transparency" not in image.info and "A" not in image.getbands():
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    backdrop = Image.new("RGB", rgba.size, WHITE)
    backdrop.paste(rgba, mask=rgba.getchannel("A"))
    return backdrop


def _to_srgb(image: Image.Image, icc: bytes | None) -> Image.Image:
    """The RGB image in sRGB: an embedded profile is converted, an untagged one is taken as sRGB."""
    if icc is None:
        return image
    source = ImageCms.ImageCmsProfile(io.BytesIO(icc))
    target = ImageCms.createProfile("sRGB")
    return ImageCms.profileToProfile(image, source, target, outputMode="RGB")


def _target_size(width: int, height: int) -> tuple[int, int]:
    """The width kept within 320 to 1440 pixels, the height in proportion."""
    target = min(MAX_WIDTH, max(MIN_WIDTH, width))
    if target == width:
        return width, height
    return target, round(height * target / width)


def _encode(image: Image.Image) -> bytes:
    """The highest-quality JPEG that fits; refused when even the lowest quality is too large."""
    for quality in JPEG_QUALITIES:
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=quality)
        if buffer.tell() <= MAX_IMAGE_BYTES:
            return buffer.getvalue()
    raise ValueError(
        f"the image is over {MAX_IMAGE_BYTES:,} bytes even as a JPEG at quality "
        f"{JPEG_QUALITIES[-1]}; use a smaller image"
    )


def is_nine_by_sixteen(width: int, height: int) -> bool:
    """Whether the pixel size is exactly 9:16, the reel cover Meta crops to."""
    return width * 16 == height * 9


def _convert(path: Path, out_dir: Path, check_ratio: bool) -> PreparedImage:
    """Convert one image to a JPEG in ``out_dir``, named after the input's stem."""
    with Image.open(path) as opened:
        width, height = opened.size
        if check_ratio:
            _check_ratio(width, height)
        icc = opened.info.get("icc_profile")
        image = _to_srgb(_flatten(opened), icc)
    new_width, new_height = _target_size(width, height)
    if (new_width, new_height) != (width, height):
        resample = Image.Resampling.LANCZOS
        image = image.resize((new_width, new_height), resample)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{path.stem}.jpg"
    out_path.write_bytes(_encode(image))
    return PreparedImage(path=out_path, width=new_width, height=new_height)


def prepare_image(path: Path, out_dir: Path) -> PreparedImage:
    """Convert one image to a JPEG in ``out_dir``, refusing a ratio outside 4:5 to 1.91."""
    return _convert(path, out_dir, True)


def prepare_cover(path: Path, out_dir: Path) -> PreparedImage:
    """Convert one reel cover to a JPEG in ``out_dir``; the ratio check is skipped."""
    return _convert(path, out_dir, False)


def check_video(path: Path) -> Path:
    """The video itself when it is an .mp4 or .mov of 1 to 300,000,000 bytes; else ValueError."""
    if path.suffix.lower() not in VIDEO_SUFFIXES:
        raise ValueError(f"the video must be an .mp4 or .mov file, not {path.suffix or 'none'}")
    size = path.stat().st_size
    if not 1 <= size <= MAX_VIDEO_BYTES:
        raise ValueError(
            f"the video is {size:,} bytes; Instagram takes 1 to {MAX_VIDEO_BYTES:,} bytes"
        )
    return path
