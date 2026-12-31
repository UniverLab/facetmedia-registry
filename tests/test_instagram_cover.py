"""The reel cover of instagram.post: validation, the millisecond instant and the query part.

A reel takes one cover, either ``cover`` (an image file) or ``cover-at`` (an
instant of the video in seconds); anything else is refused before anything is
sent. The instant is sent as ``thumb_offset`` in whole milliseconds, the file
as ``cover_url``.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"
sys.path.insert(0, str(PACKAGE))

instagram_cover = importlib.import_module("instagram_cover")
instagram_media = importlib.import_module("instagram_media")

COVER = instagram_cover.Cover


def _image(path: Path, size: tuple[int, int] = (800, 1000)) -> str:
    """A PNG image file of ``size``, answering its file name."""
    Image.new("RGB", size, "red").save(path, "PNG")
    return path.name


def test_no_cover_keys_means_no_cover(tmp_path: Path) -> None:
    assert instagram_cover.cover_of({"caption": "c"}, tmp_path, "reel") is None


def test_giving_both_a_file_and_an_instant_is_refused(tmp_path: Path) -> None:
    name = _image(tmp_path / "cover.png")
    with pytest.raises(ValueError, match="give cover or cover-at, not both"):
        instagram_cover.cover_of({"cover": name, "cover-at": 1.5}, tmp_path, "reel")


@pytest.mark.parametrize("shape", ["single", "story", "carousel"])
def test_a_cover_on_anything_but_a_reel_is_refused(tmp_path: Path, shape: str) -> None:
    name = _image(tmp_path / "cover.png")
    with pytest.raises(ValueError, match="a cover applies to a reel only"):
        instagram_cover.cover_of({"cover": name}, tmp_path, shape)
    with pytest.raises(ValueError, match="a cover applies to a reel only"):
        instagram_cover.cover_of({"cover-at": 1.5}, tmp_path, shape)


def test_a_missing_cover_image_is_refused_naming_cover(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cover gone.png is not a file"):
        instagram_cover.cover_of({"cover": "gone.png"}, tmp_path, "reel")


def test_a_cover_of_another_kind_is_refused_naming_cover(tmp_path: Path) -> None:
    (tmp_path / "cover.txt").write_text("not an image", encoding="utf-8")
    with pytest.raises(ValueError, match="cover cover.txt must be a PNG, JPEG or WebP image"):
        instagram_cover.cover_of({"cover": "cover.txt"}, tmp_path, "reel")


def test_a_non_path_cover_is_refused_naming_cover(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cover must be the path"):
        instagram_cover.cover_of({"cover": 7}, tmp_path, "reel")


def test_a_cover_image_resolves_relative_to_the_piece(tmp_path: Path) -> None:
    name = _image(tmp_path / "cover.png")
    cover = instagram_cover.cover_of({"cover": name}, tmp_path, "reel")
    assert cover == COVER(path=tmp_path / "cover.png", at_ms=None)


@pytest.mark.parametrize("value", [True, "soon"])
def test_a_cover_instant_that_is_not_a_number_is_refused(tmp_path: Path, value: object) -> None:
    with pytest.raises(ValueError, match="cover-at must be a number of seconds"):
        instagram_cover.cover_of({"cover-at": value}, tmp_path, "reel")


def test_a_negative_cover_instant_is_refused_naming_cover_at(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cover-at is -1 seconds: it must be zero or more"):
        instagram_cover.cover_of({"cover-at": -1}, tmp_path, "reel")


@pytest.mark.parametrize(("seconds", "expected_ms"), [(0, 0), (1.5, 1500), (2, 2000)])
def test_a_cover_instant_is_rounded_to_whole_milliseconds(
    tmp_path: Path, seconds: float, expected_ms: int
) -> None:
    cover = instagram_cover.cover_of({"cover-at": seconds}, tmp_path, "reel")
    assert cover == COVER(path=None, at_ms=expected_ms)


def test_only_a_cover_file_stages_in_the_bucket(tmp_path: Path) -> None:
    assert instagram_cover.stages(None) is False
    assert instagram_cover.stages(COVER(path=None, at_ms=1500)) is False
    assert instagram_cover.stages(COVER(path=tmp_path / "cover.png", at_ms=None)) is True


def test_the_query_part_names_thumb_offset_or_cover_url() -> None:
    assert instagram_cover.query_part(None, "http://bucket.example/c.jpg") == {}
    assert instagram_cover.query_part(COVER(path=None, at_ms=1500), "") == {"thumb_offset": "1500"}
    assert instagram_cover.query_part(
        COVER(path=Path("cover.png"), at_ms=None), "http://bucket.example/c.jpg"
    ) == {"cover_url": "http://bucket.example/c.jpg"}


def test_nine_by_sixteen_is_exact(tmp_path: Path) -> None:
    assert instagram_media.is_nine_by_sixteen(900, 1600) is True
    assert instagram_media.is_nine_by_sixteen(800, 1000) is False


def test_prepare_cover_keeps_nine_by_sixteen_that_prepare_image_refuses(
    tmp_path: Path,
) -> None:
    _image(tmp_path / "cover.png", (900, 1600))
    with pytest.raises(ValueError, match="aspect ratio"):
        instagram_media.prepare_image(tmp_path / "cover.png", tmp_path / "refused")
    prepared = instagram_media.prepare_cover(tmp_path / "cover.png", tmp_path / "cover")
    assert prepared.path.suffix == ".jpg"
    assert (prepared.width, prepared.height) == (900, 1600)
