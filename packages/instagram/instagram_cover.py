"""The reel cover of an instagram.post: an image file or an instant of the video.

A reel published with ``instagram.post`` takes the frame Instagram picks as
its cover unless the piece says otherwise. The piece names one cover, either
``cover`` (an image resolved relative to the piece) or ``cover-at`` (an
instant of the video in seconds); giving both is refused. A cover on anything
but a reel is refused. ``cover-at`` needs no bucket and no storage secret: the
container is created with ``thumb_offset`` in whole milliseconds. ``cover``
stages like the other images and the container is created with ``cover_url``.
"""

from __future__ import annotations

from collections.abc import Mapping
from numbers import Real
from pathlib import Path
from typing import Any, NamedTuple

#: The image extensions a cover takes, resolved relative to the piece.
COVER_SUFFIXES = (".png", ".webp", ".jpg", ".jpeg")
#: The reel shape, the only one a cover applies to.
REEL = "reel"


class Cover(NamedTuple):
    """A validated reel cover: an image file, or an instant of the video in whole milliseconds."""

    path: Path | None
    at_ms: int | None


def cover_of(inputs: Mapping[str, Any], piece_dir: Path, shape: str) -> Cover | None:
    """The piece's reel cover, or None when the piece names none.

    Both ``cover`` and ``cover-at`` together are refused, and so is a cover on
    anything but a reel. A cover image must be a PNG, JPEG or WebP file the
    piece holds; ``cover-at`` must be a number of seconds, zero or more.
    """
    cover = inputs.get("cover")
    cover_at = inputs.get("cover-at")
    if cover is None and cover_at is None:
        return None
    if cover is not None and cover_at is not None:
        raise ValueError("give cover or cover-at, not both")
    if shape != REEL:
        raise ValueError("a cover applies to a reel only")
    if cover is not None:
        return Cover(path=_cover_path(cover, piece_dir), at_ms=None)
    return Cover(path=None, at_ms=_cover_ms(cover_at))


def _cover_path(cover: Any, piece_dir: Path) -> Path:
    """The cover image file, relative to the piece; anything else is refused naming ``cover``."""
    if not isinstance(cover, str) or not cover:
        raise ValueError("cover must be the path of a PNG, JPEG or WebP image")
    path = Path(cover)
    if not path.is_absolute():
        path = piece_dir / path
    if not path.is_file():
        raise ValueError(f"cover {path.name} is not a file")
    if path.suffix.lower() not in COVER_SUFFIXES:
        raise ValueError(f"cover {path.name} must be a PNG, JPEG or WebP image")
    return path


def _cover_ms(cover_at: Any) -> int:
    """The cover instant in whole milliseconds; a negative value or a non-number is refused."""
    if isinstance(cover_at, bool) or not isinstance(cover_at, Real):
        raise ValueError("cover-at must be a number of seconds, zero or more")
    if cover_at < 0:
        raise ValueError(f"cover-at is {cover_at} seconds: it must be zero or more")
    return round(float(cover_at) * 1000)


def stages(cover: Cover | None) -> bool:
    """Whether the cover stages in the bucket: only an image file does."""
    return cover is not None and cover.path is not None


def query_part(cover: Cover | None, cover_url: str) -> dict[str, str]:
    """The container query of the cover: an instant sends ``thumb_offset``, a file ``cover_url``."""
    if cover is None:
        return {}
    if cover.at_ms is not None:
        return {"thumb_offset": str(cover.at_ms)}
    return {"cover_url": cover_url}
