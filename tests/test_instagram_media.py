"""The instagram media preparation: image conversion, size and ratio limits, and video checks."""

from __future__ import annotations

import importlib.util
import io
import random
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image, ImageCms

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"
MAX_VIDEO = 300_000_000
RED_FLOOR = 150
SPEC_IMAGE_BYTES = 8_000_000


def _load_media() -> ModuleType:
    """The package's media module, loaded from its file."""
    spec = importlib.util.spec_from_file_location("instagram_media", PACKAGE / "instagram_media.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MEDIA = _load_media()


def _noise(width: int, height: int, seed: int = 1) -> Image.Image:
    """A high-entropy RGB image, so its JPEG is large."""
    rng = random.Random(seed)
    data = bytes(rng.randrange(256) for _ in range(width * height * 3))
    return Image.frombytes("RGB", (width, height), data)


def _save(image: Image.Image, path: Path, icc_profile: bytes | None = None) -> Path:
    if icc_profile is None:
        image.save(path)
    else:
        image.save(path, icc_profile=icc_profile)
    return path


def test_a_png_with_alpha_is_flattened_onto_white(tmp_path: Path) -> None:
    rgba = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    rgba.paste((200, 30, 30, 255), (0, 0, 200, 400))
    source = _save(rgba, tmp_path / "alpha.png")
    prepared = MEDIA.prepare_image(source, tmp_path)
    result = Image.open(prepared.path)
    assert result.mode == "RGB"
    assert result.getpixel((390, 200)) == (255, 255, 255)
    assert result.getpixel((10, 200))[0] > RED_FLOOR


def test_an_untagged_image_is_taken_as_srgb_and_converted_without_a_profile(
    tmp_path: Path,
) -> None:
    source = _save(_noise(400, 400), tmp_path / "plain.png")
    prepared = MEDIA.prepare_image(source, tmp_path)
    result = Image.open(prepared.path)
    assert result.format == "JPEG"
    assert "icc_profile" not in result.info


def test_a_tagged_profile_is_converted_to_srgb_and_not_carried(tmp_path: Path) -> None:
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    source = _save(_noise(400, 400), tmp_path / "tagged.png", icc_profile=profile)
    prepared = MEDIA.prepare_image(source, tmp_path)
    result = Image.open(prepared.path)
    assert result.mode == "RGB"
    assert "icc_profile" not in result.info


def test_the_output_is_a_jpeg_named_after_the_input(tmp_path: Path) -> None:
    source = _save(_noise(400, 300), tmp_path / "shot.png")
    prepared = MEDIA.prepare_image(source, tmp_path / "out")
    assert prepared.path.name == "shot.jpg"
    assert prepared.path.parent == tmp_path / "out"
    assert Image.open(prepared.path).format == "JPEG"


def test_an_oversized_image_is_scaled_down_to_1440_wide(tmp_path: Path) -> None:
    source = _save(_noise(3000, 2000, seed=2), tmp_path / "big.png")
    prepared = MEDIA.prepare_image(source, tmp_path)
    assert (prepared.width, prepared.height) == (1440, 960)
    assert Image.open(prepared.path).size == (1440, 960)


def test_an_undersized_image_is_scaled_up_to_320_wide(tmp_path: Path) -> None:
    source = _save(_noise(100, 100), tmp_path / "small.png")
    prepared = MEDIA.prepare_image(source, tmp_path)
    assert (prepared.width, prepared.height) == (320, 320)


def test_an_image_within_the_bounds_keeps_its_size(tmp_path: Path) -> None:
    source = _save(_noise(800, 600), tmp_path / "steady.png")
    prepared = MEDIA.prepare_image(source, tmp_path)
    assert (prepared.width, prepared.height) == (800, 600)


def test_a_too_wide_ratio_is_refused_with_the_ratio_and_the_range(tmp_path: Path) -> None:
    source = _save(_noise(2000, 1000), tmp_path / "wide.png")
    with pytest.raises(ValueError) as caught:
        MEDIA.prepare_image(source, tmp_path)
    text = str(caught.value)
    assert "2.000" in text
    assert "0.8 (4:5) to 1.91" in text
    assert "not cropped" in text


def test_a_too_tall_ratio_is_refused(tmp_path: Path) -> None:
    source = _save(_noise(800, 1100), tmp_path / "tall.png")
    with pytest.raises(ValueError, match="aspect ratio is 0.727"):
        MEDIA.prepare_image(source, tmp_path)


@pytest.mark.parametrize(("width", "height"), [(800, 1000), (1910, 1000)])
def test_the_ratio_limits_are_inclusive(tmp_path: Path, width: int, height: int) -> None:
    source = _save(_noise(width, height), tmp_path / "edge.png")
    prepared = MEDIA.prepare_image(source, tmp_path)
    assert prepared.path.exists()


def test_the_quality_ladder_stops_at_the_first_size_that_fits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = _noise(1000, 800, seed=4)
    sizes: dict[int, int] = {}
    for quality in MEDIA.JPEG_QUALITIES:
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=quality)
        sizes[quality] = buffer.tell()
    limit = sizes[87]
    assert sizes[92] > limit >= sizes[87]
    monkeypatch.setattr(MEDIA, "MAX_IMAGE_BYTES", limit)
    source = _save(image, tmp_path / "ladder.png")
    prepared = MEDIA.prepare_image(source, tmp_path)
    assert prepared.path.stat().st_size == sizes[87]


def test_an_image_still_over_the_limit_at_quality_70_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = _noise(1000, 800, seed=5)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=MEDIA.JPEG_QUALITIES[-1])
    lowest = buffer.tell()
    monkeypatch.setattr(MEDIA, "MAX_IMAGE_BYTES", lowest - 1)
    source = _save(image, tmp_path / "huge.png")
    with pytest.raises(ValueError, match="quality 70") as caught:
        MEDIA.prepare_image(source, tmp_path)
    assert f"{lowest - 1:,} bytes" in str(caught.value)
    assert not (tmp_path / "huge.jpg").exists()


def test_the_jpeg_limit_and_the_quality_ladder_are_the_spec_values() -> None:
    assert MEDIA.MAX_IMAGE_BYTES == SPEC_IMAGE_BYTES
    assert MEDIA.JPEG_QUALITIES == (92, 87, 82, 77, 72, 70)


def test_a_video_of_the_right_extension_and_size_passes(tmp_path: Path) -> None:
    for name in ("clip.mp4", "clip.mov"):
        path = tmp_path / name
        path.write_bytes(b"x")
        assert MEDIA.check_video(path) == path


def test_a_video_at_the_one_byte_floor_passes_and_an_empty_one_is_refused(tmp_path: Path) -> None:
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="takes 1 to 300,000,000 bytes"):
        MEDIA.check_video(empty)
    one = tmp_path / "one.mp4"
    one.write_bytes(b"x")
    assert MEDIA.check_video(one) == one


def test_a_video_at_the_byte_ceiling_passes_and_one_byte_more_is_refused(tmp_path: Path) -> None:
    at_limit = tmp_path / "limit.mp4"
    with at_limit.open("wb") as handle:
        handle.truncate(MAX_VIDEO)
    assert MEDIA.check_video(at_limit) == at_limit
    over = tmp_path / "over.mov"
    with over.open("wb") as handle:
        handle.truncate(MAX_VIDEO + 1)
    with pytest.raises(ValueError, match="300,000,001 bytes"):
        MEDIA.check_video(over)


@pytest.mark.parametrize("name", ["clip.mkv", "clip.webm", "clip"])
def test_a_video_of_another_extension_is_refused(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"x")
    with pytest.raises(ValueError, match="must be an .mp4 or .mov file"):
        MEDIA.check_video(path)
