"""The byok-google optional controls: the request each sends, the refusals, the quote, the record.

Every call goes through the fake HTTP layer in ``byok_google_support``. The PNG
and JPEG fixtures are built here with the standard library: a PNG carries a real
IHDR header (its size is what the runner reads), a JPEG carries the signature
the runner checks. No test reaches the network or needs a real key.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest
from byok_google_support import (
    CALLS,
    KEY,
    RUNNER,
    SECRET_ENV,
    Wire,
    image_body,
    request_for,
)

PROMPT = "A workbench vice, three-quarter view."
NANO = "gemini-nano-banana-3"
NANO_21 = "gemini-nano-banana-2.1"
FLASH = "gemini-3.1-flash-image"
LITE = "gemini-3.1-flash-lite-image"
#: The per-image output cost of the 1K size, from prices.toml's price date.
NANO_1K = 0.0336
#: The input price per million tokens, as prices.toml states it.
INPUT_RATE = {NANO: 1.50, NANO_21: 1.50, FLASH: 0.50, LITE: 0.25}
IMAGE_FILE = "image-1.png"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
#: A JPEG fixture: the signature FF D8 FF, filler, then the end-of-image marker.
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 12 + b"\xff\xd9"
#: The byte-identical request the runner sent before any control existed.
PLAIN_BODY = {
    "model": NANO,
    "input": [{"type": "text", "text": PROMPT}],
    "response_format": {"type": "image", "mime_type": "image/png", "image_size": "1K"},
}
#: The unit the quote states and the image limit it counts against.
INPUT_TOKENS = 1120
MAX_IMAGES = 14
MAX_TOTAL_BYTES = 14_000_000
NOT_PNG = "is not a PNG"


def _chunk(kind: bytes, body: bytes) -> bytes:
    """One PNG chunk: length, type, body and the CRC over type and body."""
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(width: int, height: int) -> bytes:
    """A PNG with a real IHDR header of the given size and one compressed scanline."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"\x00"))
        + _chunk(b"IEND", b"")
    )


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    """The only network path: every test that needs HTTP asks for this."""
    fake = Wire()
    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", fake)
    return fake


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SECRET_ENV, raising=False)
    CALLS.clear()


@pytest.fixture
def stored_key(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(SECRET_ENV, KEY)
    return KEY


def _sent(wire: Wire) -> dict[str, Any]:
    """The JSON body the fake received, parsed."""
    return json.loads(wire.requests[0].data.decode("utf-8"))


def _run(tmp_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    return RUNNER.run(request_for(tmp_path, "run", inputs))


def _dry(tmp_path: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    return RUNNER.dry_run(request_for(tmp_path, "dry-run", inputs))


def _write(tmp_path: Path, name: str, data: bytes) -> str:
    (tmp_path / name).write_bytes(data)
    return name


def _refs(tmp_path: Path, count: int) -> list[dict[str, str]]:
    """Count PNG reference files in the piece, each a distinct small PNG."""
    return [
        {"path": _write(tmp_path, f"ref-{index}.png", png(64 + index, 64))}
        for index in range(count)
    ]


def _edit_files(tmp_path: Path, width: int = 512, height: int = 512) -> dict[str, str]:
    """A base image and a mask of the same size, written into the piece."""
    base = _write(tmp_path, "base.png", png(width, height))
    mask = _write(tmp_path, "mask.png", png(width, height))
    return {"base-image": base, "mask": mask}


# Each control sends exactly the JSON it should, and nothing else.


def test_no_control_sends_the_request_it_always_sent(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    _run(tmp_path, {"prompt": PROMPT})
    assert wire.requests[0].data == json.dumps(PLAIN_BODY).encode()


def test_empty_references_are_the_same_as_unset(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    _run(tmp_path, {"prompt": PROMPT, "references": []})
    assert wire.requests[0].data == json.dumps(PLAIN_BODY).encode()


def test_references_go_after_the_text_in_order_with_their_mime_types(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    first = png(64, 64)
    (tmp_path / "ref-one.png").write_bytes(first)
    (tmp_path / "ref-two.jpg").write_bytes(JPEG)
    _run(
        tmp_path,
        {
            "prompt": PROMPT,
            "references": [{"path": "ref-one.png"}, {"path": "ref-two.jpg"}],
        },
    )
    body = _sent(wire)
    assert body["input"] == [
        {"type": "text", "text": PROMPT},
        {"type": "image", "mime_type": "image/png", "data": _b64(first)},
        {"type": "image", "mime_type": "image/jpeg", "data": _b64(JPEG)},
    ]
    assert "generation_config" not in body
    assert "response_modalities" not in body


def test_a_reference_is_typed_by_its_signature_not_its_extension(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    (tmp_path / "looks-like-jpeg.jpg").write_bytes(png(64, 64))
    _run(tmp_path, {"prompt": PROMPT, "references": [{"path": "looks-like-jpeg.jpg"}]})
    assert _sent(wire)["input"][1]["mime_type"] == "image/png"


def test_aspect_ratio_goes_into_the_response_format_only(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    _run(tmp_path, {"prompt": PROMPT, "aspect-ratio": "16:9"})
    assert _sent(wire) == {
        **PLAIN_BODY,
        "response_format": {**PLAIN_BODY["response_format"], "aspect_ratio": "16:9"},
    }


def test_background_goes_into_the_response_format_of_nano_banana_3(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    _run(tmp_path, {"prompt": PROMPT, "background": "transparent"})
    assert _sent(wire)["response_format"] == {
        **PLAIN_BODY["response_format"],
        "background": "transparent",
    }


def test_thinking_level_goes_into_generation_config_alone(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    _run(tmp_path, {"prompt": PROMPT, "thinking-level": "medium"})
    body = _sent(wire)
    assert body["generation_config"] == {"thinking_level": "medium"}
    assert "response_modalities" not in body
    assert body["input"] == [{"type": "text", "text": PROMPT}]


def test_edit_sends_the_base_image_and_the_mask_annotated_with_their_roles(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    base_bytes = png(512, 512)
    mask_bytes = png(512, 512)
    (tmp_path / "base.png").write_bytes(base_bytes)
    (tmp_path / "mask.png").write_bytes(mask_bytes)
    _run(tmp_path, {"prompt": PROMPT, "edit": {"base-image": "base.png", "mask": "mask.png"}})
    body = _sent(wire)
    assert body["input"] == [
        {"type": "text", "text": PROMPT},
        {
            "type": "image",
            "mime_type": "image/png",
            "data": _b64(base_bytes),
            "annotations": [{"type": "image_metadata", "reference_type": "base_image"}],
        },
        {
            "type": "image",
            "mime_type": "image/png",
            "data": _b64(mask_bytes),
            "annotations": [{"type": "image_metadata", "reference_type": "mask"}],
        },
    ]
    assert body["response_modalities"] == ["text", "image"]
    assert "generation_config" not in body
    assert body["response_format"] == PLAIN_BODY["response_format"]


def test_edit_with_thinking_level_sends_both_and_nothing_more(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    files = _edit_files(tmp_path)
    _run(tmp_path, {"prompt": PROMPT, "edit": files, "thinking-level": "high"})
    body = _sent(wire)
    assert set(body) == {
        "model",
        "input",
        "response_format",
        "response_modalities",
        "generation_config",
    }
    assert body["generation_config"] == {"thinking_level": "high"}
    assert body["response_modalities"] == ["text", "image"]
    assert [item["annotations"][0]["reference_type"] for item in body["input"][1:]] == [
        "base_image",
        "mask",
    ]


def test_references_come_before_the_edit_pair(tmp_path: Path, wire: Wire, stored_key: str) -> None:
    wire.reply = image_body(png(64, 64))
    files = _edit_files(tmp_path)
    refs = _refs(tmp_path, 2)
    _run(tmp_path, {"prompt": PROMPT, "references": refs, "edit": files})
    items = _sent(wire)["input"]
    assert len(items) == 1 + len(refs) + 2  # text, the references, then the edit pair
    assert "annotations" not in items[1]
    assert "annotations" not in items[2]
    assert items[3]["annotations"][0]["reference_type"] == "base_image"
    assert items[4]["annotations"][0]["reference_type"] == "mask"


def test_every_control_together_sends_each_field_once(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    _run(
        tmp_path,
        {
            "prompt": PROMPT,
            "references": _refs(tmp_path, 1),
            "aspect-ratio": "4:5",
            "background": "opaque",
            "edit": _edit_files(tmp_path),
            "thinking-level": "minimal",
        },
    )
    body = _sent(wire)
    assert body["response_format"] == {
        **PLAIN_BODY["response_format"],
        "aspect_ratio": "4:5",
        "background": "opaque",
    }
    assert body["generation_config"] == {"thinking_level": "minimal"}
    assert body["response_modalities"] == ["text", "image"]
    assert len(body["input"]) == 1 + 1 + 2  # text, one reference, then the edit pair


# The model limits: every value refused names the model and what it allows.


@pytest.mark.parametrize(
    ("model", "inputs", "fragment"),
    [
        (LITE, {"aspect-ratio": "1:4"}, "does not take aspect-ratio '1:4': one of 1:1, 2:3"),
        (FLASH, {"background": "auto"}, "does not take background: only gemini-nano-banana-3"),
        (
            FLASH,
            {"edit": {"base-image": "base.png", "mask": "mask.png"}},
            "does not take edit: only gemini-nano-banana-3",
        ),
        (
            FLASH,
            {"thinking-level": "medium"},
            "does not take thinking-level 'medium': one of minimal, high",
        ),
        (
            LITE,
            {"thinking-level": "medium"},
            "does not take thinking-level 'medium': one of minimal, high",
        ),
        (
            NANO,
            {"background": "clear"},
            "does not take background 'clear': one of auto, transparent, opaque",
        ),
        (
            NANO,
            {"thinking-level": "low"},
            "does not take thinking-level 'low': one of minimal, medium, high",
        ),
    ],
)
def test_a_value_the_model_lacks_is_refused_with_the_model_and_the_allowed_values(
    tmp_path: Path, wire: Wire, model: str, inputs: dict[str, Any], fragment: str
) -> None:
    with pytest.raises(ValueError) as caught:
        _dry(tmp_path, {"prompt": PROMPT, "model": model, **inputs})
    assert model in str(caught.value)
    assert fragment in str(caught.value)
    assert wire.requests == []
    assert CALLS == []


# The image files: counts, types, sizes and the edit pair, each refused before any call.


def _refused(tmp_path: Path, wire: Wire, inputs: dict[str, Any], fragment: str) -> None:
    """The run and the dry run both refuse with the fragment, before any call or key read."""
    with pytest.raises(ValueError) as caught:
        _run(tmp_path, {"prompt": PROMPT, **inputs})
    assert fragment in str(caught.value)
    assert NANO in str(caught.value)
    with pytest.raises(ValueError):
        _dry(tmp_path, {"prompt": PROMPT, **inputs})
    assert wire.requests == []
    assert CALLS == []


def test_fifteen_references_are_refused_and_fourteen_are_allowed(
    tmp_path: Path, wire: Wire
) -> None:
    _refused(tmp_path, wire, {"references": _refs(tmp_path, 15)}, "at most 14 images in total")
    assert _dry(tmp_path, {"prompt": PROMPT, "references": _refs(tmp_path, 14)})["quote"]


def test_edit_with_twelve_references_is_allowed_and_thirteen_are_refused(
    tmp_path: Path, wire: Wire
) -> None:
    files = _edit_files(tmp_path)
    fourteen = {"prompt": PROMPT, "references": _refs(tmp_path, 12), "edit": files}
    assert _dry(tmp_path, fourteen)["quote"]
    _refused(
        tmp_path,
        wire,
        {"references": _refs(tmp_path, 13), "edit": files},
        "got 15",
    )


def test_a_file_that_is_neither_png_nor_jpeg_is_refused_by_name(tmp_path: Path, wire: Wire) -> None:
    (tmp_path / "scan.gif").write_bytes(b"GIF89a" + b"\x00" * 20)
    _refused(
        tmp_path, wire, {"references": [{"path": "scan.gif"}]}, "PNG or JPEG references: scan.gif"
    )


def test_a_missing_reference_is_refused_by_name(tmp_path: Path, wire: Wire) -> None:
    _refused(tmp_path, wire, {"references": [{"path": "absent.png"}]}, "cannot read absent.png")


def test_a_base_image_under_512_pixels_on_a_side_is_refused(tmp_path: Path, wire: Wire) -> None:
    files = _edit_files(tmp_path, width=511, height=511)
    _refused(tmp_path, wire, {"edit": files}, "at least 512 pixels on each side")


def test_a_base_image_with_sides_more_than_eight_to_one_is_refused(
    tmp_path: Path, wire: Wire
) -> None:
    files = _edit_files(tmp_path, width=4608, height=512)
    _refused(tmp_path, wire, {"edit": files}, "no more than 8:1 apart")


def test_a_base_image_at_eight_to_one_is_allowed(tmp_path: Path, wire: Wire) -> None:
    files = _edit_files(tmp_path, width=4096, height=512)
    assert _dry(tmp_path, {"prompt": PROMPT, "edit": files})["quote"]


def test_a_mask_of_another_size_than_the_base_image_is_refused(tmp_path: Path, wire: Wire) -> None:
    files = _edit_files(tmp_path)
    (tmp_path / "mask.png").write_bytes(png(512, 256))
    _refused(tmp_path, wire, {"edit": files}, "same size as the base-image")


def test_a_jpeg_mask_is_refused(tmp_path: Path, wire: Wire) -> None:
    files = _edit_files(tmp_path)
    (tmp_path / "mask.png").write_bytes(JPEG)
    _refused(tmp_path, wire, {"edit": files}, "needs a PNG mask: mask.png is not a PNG")


def test_a_jpeg_base_image_is_refused(tmp_path: Path, wire: Wire) -> None:
    files = _edit_files(tmp_path)
    (tmp_path / "base.png").write_bytes(JPEG)
    _refused(tmp_path, wire, {"edit": files}, "needs a PNG base-image: base.png is not a PNG")


def test_edit_with_only_one_path_is_refused(tmp_path: Path, wire: Wire) -> None:
    files = _edit_files(tmp_path)
    _refused(tmp_path, wire, {"edit": {"base-image": files["base-image"]}}, "needs both")


def test_raw_image_bytes_above_fourteen_million_are_refused(tmp_path: Path, wire: Wire) -> None:
    oversized = JPEG + b"\x00" * (MAX_TOTAL_BYTES + 1 - len(JPEG))
    (tmp_path / "big.jpg").write_bytes(oversized)
    _refused(tmp_path, wire, {"references": [{"path": "big.jpg"}]}, "bytes of images in total")


def test_the_total_byte_limit_is_inclusive(tmp_path: Path, wire: Wire) -> None:
    exact = JPEG + b"\x00" * (MAX_TOTAL_BYTES - len(JPEG))
    (tmp_path / "exact.jpg").write_bytes(exact)
    assert _dry(tmp_path, {"prompt": PROMPT, "references": [{"path": "exact.jpg"}]})["quote"]


# The quote: input images add their tokens, and no image leaves the amount unchanged.


def test_the_price_table_holds_the_input_rate_of_each_model() -> None:
    prices = RUNNER._prices()
    assert prices["price_date"] == "2026-12-24"
    assert prices["input_per_million"] == INPUT_RATE


@pytest.mark.parametrize(
    ("model", "images", "expected"),
    [
        (NANO, 0, 0.0336),
        (NANO, 1, 0.03528),
        (NANO, 14, 0.05712),
        (NANO_21, 2, 0.03696),
        (FLASH, 14, 0.07484),
        (LITE, 2, 0.03416),
    ],
)
def test_the_quote_adds_each_input_image_at_1120_tokens(
    tmp_path: Path, wire: Wire, model: str, images: int, expected: float
) -> None:
    inputs: dict[str, Any] = {"prompt": PROMPT, "model": model, "size": "1K"}
    if images:
        inputs["references"] = _refs(tmp_path, images)
    out = _dry(tmp_path, inputs)
    assert out["quote"]["amount"] == expected
    assert out["images"][0]["cost"]["amount"] == expected
    assert wire.requests == []
    assert CALLS == []


def test_a_quote_with_no_images_keeps_the_basis_it_always_had(tmp_path: Path) -> None:
    out = _dry(tmp_path, {"prompt": PROMPT})
    assert out["quote"]["basis"] == (
        "prices.toml, price date 2026-12-24; estimate per image, no key or network"
    )


def test_a_quote_with_images_states_the_input_tokens_and_what_is_billed_on_top(
    tmp_path: Path,
) -> None:
    out = _dry(tmp_path, {"prompt": PROMPT, "references": _refs(tmp_path, 1)})
    assert out["quote"]["basis"] == (
        "prices.toml, price date 2026-12-24; estimate; 1,120 input tokens per image; "
        "text input and thinking tokens are billed on top"
    )


def test_a_run_records_the_same_amount_the_quote_stated(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    inputs = {"prompt": PROMPT, "references": _refs(tmp_path, 3)}
    quoted = _dry(tmp_path, inputs)["quote"]["amount"]
    out = _run(tmp_path, inputs)
    assert out["assets"][0]["params"]["cost"]["amount"] == quoted


# The record: hashes and choices only, never a path or the bytes.


def test_a_record_of_no_control_holds_none_of_the_control_keys(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    params = _run(tmp_path, {"prompt": PROMPT})["assets"][0]["params"]
    for key in ("references", "edit", "aspect_ratio", "background", "thinking_level"):
        assert key not in params


def test_a_record_holds_the_reference_hashes_in_order_and_no_path(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    first = png(64, 64)
    second = JPEG
    (tmp_path / "secret-place-one.png").write_bytes(first)
    (tmp_path / "secret-place-two.jpg").write_bytes(second)
    inputs = {
        "prompt": PROMPT,
        "references": [{"path": "secret-place-one.png"}, {"path": "secret-place-two.jpg"}],
    }
    params = _run(tmp_path, inputs)["assets"][0]["params"]
    assert params["references"] == [_sha(first), _sha(second)]
    text = json.dumps(params)
    assert "secret-place" not in text
    assert _b64(first) not in text
    assert _b64(second) not in text


def test_a_record_holds_the_edit_hashes_and_the_chosen_controls(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(png(64, 64))
    base = png(512, 512)
    mask = png(512, 512)
    (tmp_path / "base.png").write_bytes(base)
    (tmp_path / "mask.png").write_bytes(mask)
    inputs = {
        "prompt": PROMPT,
        "edit": {"base-image": "base.png", "mask": "mask.png"},
        "aspect-ratio": "1:1",
        "background": "auto",
        "thinking-level": "high",
    }
    params = _run(tmp_path, inputs)["assets"][0]["params"]
    assert params["edit"] == {"base_image": _sha(base), "mask": _sha(mask)}
    assert params["aspect_ratio"] == "1:1"
    assert params["background"] == "auto"
    assert params["thinking_level"] == "high"
    assert "references" not in params
    assert "base.png" not in json.dumps(params)


def test_the_asset_still_lists_no_inputs(tmp_path: Path, wire: Wire, stored_key: str) -> None:
    wire.reply = image_body(png(64, 64))
    out = _run(tmp_path, {"prompt": PROMPT, "references": _refs(tmp_path, 1)})
    assert out["assets"][0]["inputs"] == []
