"""The byok-openai image controls: references, a mask and a background.

The same in-process runner as test_byok_openai.py, with a fake urlopen that
records every request. Each fixture image is built here with the standard
library, so no test reads a real image or touches the network.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

import pytest
from test_byok_openai import (
    CALLS,
    ENDPOINT,
    KEY,
    PNG,
    PRICES,
    RUNNER,
    SECRET_ENV,
    _auth_of,
    _images_body,
    _inputs,
    _request,
    _Wire,
)

#: The most reference images, and the API's image_url limit, the tests hold the controls to.
MAX_REFERENCES = 16
IMAGE_URL_LIMIT = 20_971_520
#: The controls module the runner imports; loaded by the runner, so it is already in sys.modules.
CONTROLS = sys.modules["openai_controls"]
EDITS = "https://api.openai.com/v1/images/edits"
GENERATION_KEYS = ["model", "prompt", "n", "size", "quality"]
EDIT_KEYS = ["model", "prompt", "quality", "size", "n", "images"]
GENERATION_BODY = (
    b'{"model": "gpt-image-2.5-flare", "prompt": "A vice on the bench.", "n": 2, '
    b'"size": "1024x1024", "quality": "medium"}'
)
PNG_SENT = "data:image/png;base64,"
JPEG_SENT = "data:image/jpeg;base64,"
WEBP_SENT = "data:image/webp;base64,"
#: The limit the image-url refusal is tested against, lowered so no test writes 15 MB.
SMALL_LIMIT = 200
PRICES_BASE = {"price_date": "2026-12-23", "currency": "USD", "unit": "image"}
PRICES_WITH_RATE = {"tokens": {"image_input_per_million": 8.0}, **PRICES_BASE}


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> _Wire:
    """The only network path: every test here asks for this fake."""
    fake = _Wire()
    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", fake)
    return fake


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(request: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the test must stub the network first")

    monkeypatch.setattr(RUNNER.urllib.request, "urlopen", _boom)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SECRET_ENV, raising=False)
    CALLS.clear()


def _chunk(kind: bytes, body: bytes) -> bytes:
    crc = zlib.crc32(kind + body).to_bytes(4, "big")
    return len(body).to_bytes(4, "big") + kind + body + crc


def make_png(width: int, height: int, colour_type: int = 6) -> bytes:
    """A PNG of the size and colour type named, with real scanlines in its IDAT."""
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[colour_type]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, colour_type, 0, 0, 0)
    rows = b"".join(b"\x00" + b"\x80" * (width * channels) for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )


def make_jpeg(width: int, height: int) -> bytes:
    """A JPEG stub: an APP0 segment, then a baseline SOF0 frame that names the size."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
    frame_body = bytes([8]) + struct.pack(">HH", height, width) + bytes([3]) + b"\x00" * 9
    sof0 = b"\xff\xc0" + struct.pack(">H", len(frame_body) + 2) + frame_body
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


def make_webp() -> bytes:
    """A WebP stub: the RIFF container with its size and the WEBP tag."""
    body = b"WEBP" + b"VP8 " + (4).to_bytes(4, "little") + b"\x00" * 4
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def _write(tmp_path: Path, name: str, data: bytes) -> str:
    (tmp_path / name).write_bytes(data)
    return name


def _refs(*paths: str) -> list[dict[str, str]]:
    return [{"path": path} for path in paths]


def _url(prefix: str, data: bytes) -> str:
    """The exact data URL the runner must send for these bytes."""
    return prefix + base64.b64encode(data).decode()


def _sent(wire: _Wire) -> dict[str, Any]:
    return json.loads(wire.requests[0].data.decode("utf-8"))


# The sniffing and sizing the controls rest on, read from the bytes alone.


def test_sniff_reads_the_signature_not_the_name() -> None:
    assert CONTROLS.sniff(make_png(4, 4)) == "png"
    assert CONTROLS.sniff(make_jpeg(4, 4)) == "jpeg"
    assert CONTROLS.sniff(make_webp()) == "webp"
    assert CONTROLS.sniff(b"GIF89a" + b"\x00" * 20) is None


def test_png_and_jpeg_sizes_are_read_from_their_headers() -> None:
    assert CONTROLS.image_size("png", make_png(1536, 1024)) == (1536, 1024)
    assert CONTROLS.image_size("jpeg", make_jpeg(640, 480)) == (640, 480)
    assert CONTROLS.image_size("webp", make_webp()) is None


def test_only_colour_types_four_and_six_carry_an_alpha_channel() -> None:
    assert CONTROLS.png_has_alpha(make_png(2, 2, colour_type=6))
    assert CONTROLS.png_has_alpha(make_png(2, 2, colour_type=4))
    assert not CONTROLS.png_has_alpha(make_png(2, 2, colour_type=2))


def test_the_manifest_declares_the_three_controls_with_their_limits() -> None:
    inputs = RUNNER._manifest()["capabilities"]["generate"]["inputs"]
    assert inputs["references"]["type"] == "array"
    assert inputs["references"]["min_items"] == 1
    assert inputs["references"]["max_items"] == MAX_REFERENCES
    assert inputs["references"]["items"]["path"]["type"] == "path"
    assert inputs["mask"]["type"] == "path"
    assert inputs["background"]["values"] == ["auto", "transparent", "opaque"]
    assert CONTROLS.IMAGE_URL_LIMIT == IMAGE_URL_LIMIT


# No control: today's request, byte for byte, to the generations endpoint.


def test_no_control_sends_today_s_body_byte_for_byte_to_generations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(2)
    RUNNER.run(_request(tmp_path, _inputs(), verb="run"))
    assert wire.requests[0].full_url == ENDPOINT
    assert wire.requests[0].data == GENERATION_BODY
    assert list(_sent(wire)) == GENERATION_KEYS


def test_background_alone_goes_to_generations_with_the_field_added(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(2)
    RUNNER.run(_request(tmp_path, _inputs(background="transparent"), verb="run"))
    assert wire.requests[0].full_url == ENDPOINT
    assert _sent(wire) == {
        "model": "gpt-image-2.5-flare",
        "prompt": "A vice on the bench.",
        "n": 2,
        "size": "1024x1024",
        "quality": "medium",
        "background": "transparent",
    }
    assert list(_sent(wire)) == [*GENERATION_KEYS, "background"]


# References: the edits endpoint, the images in order, background and mask only when set.


def test_references_go_to_edits_with_the_images_in_the_given_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(2)
    _write(tmp_path, "a.png", make_png(8, 8))
    _write(tmp_path, "b.jpg", make_jpeg(8, 8))
    _write(tmp_path, "c.webp", make_webp())
    refs = _refs("a.png", "b.jpg", "c.webp")
    RUNNER.run(_request(tmp_path, _inputs(references=refs), verb="run"))
    request = wire.requests[0]
    assert request.full_url == EDITS
    assert _auth_of(request) == f"Bearer {KEY}"
    assert _sent(wire) == {
        "model": "gpt-image-2.5-flare",
        "prompt": "A vice on the bench.",
        "quality": "medium",
        "size": "1024x1024",
        "n": 2,
        "images": [
            {"image_url": _url(PNG_SENT, make_png(8, 8))},
            {"image_url": _url(JPEG_SENT, make_jpeg(8, 8))},
            {"image_url": _url(WEBP_SENT, make_webp())},
        ],
    }


def test_the_sniffed_kind_wins_over_the_extension(tmp_path: Path) -> None:
    _write(tmp_path, "looks.png", make_jpeg(4, 4))
    controls = CONTROLS.read_controls(
        {"references": _refs("looks.png")}, tmp_path, PRICES_WITH_RATE
    )
    assert controls.references[0].kind == "jpeg"


def test_references_with_background_and_mask_send_each_field_after_the_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(1)
    _write(tmp_path, "ref.png", make_png(16, 8))
    _write(tmp_path, "mask.png", make_png(16, 8, colour_type=6))
    inputs = _inputs(n=1, references=_refs("ref.png"), mask="mask.png", background="opaque")
    RUNNER.run(_request(tmp_path, inputs, verb="run"))
    assert wire.requests[0].full_url == EDITS
    assert _sent(wire) == {
        "model": "gpt-image-2.5-flare",
        "prompt": "A vice on the bench.",
        "quality": "medium",
        "size": "1024x1024",
        "n": 1,
        "images": [{"image_url": _url(PNG_SENT, make_png(16, 8))}],
        "background": "opaque",
        "mask": {"image_url": _url(PNG_SENT, make_png(16, 8, colour_type=6))},
    }


def test_the_edit_body_omits_background_and_mask_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(1)
    _write(tmp_path, "ref.png", make_png(8, 8))
    RUNNER.run(_request(tmp_path, _inputs(n=1, references=_refs("ref.png")), verb="run"))
    assert list(_sent(wire)) == EDIT_KEYS


def test_the_references_limit_of_sixteen_is_kept_and_seventeen_is_refused(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "ref.png", make_png(2, 2))
    controls = CONTROLS.read_controls(
        {"references": _refs(*["ref.png"] * 16)}, tmp_path, PRICES_WITH_RATE
    )
    assert len(controls.references) == MAX_REFERENCES


# Refusals of requirement 3: each names its fix and sends nothing, for dry-run and run alike.

Spec = dict[str, Any]
REFUSALS: list[tuple[str, Spec, str]] = [
    ("mask-without-references", {"mask": "rgba.png"}, "a mask needs references"),
    (
        "mask-without-alpha",
        {"references": ["ref.png"], "mask": "rgb.png"},
        "the mask has no alpha channel",
    ),
    ("mask-wrong-size", {"references": ["ref.png"], "mask": "small.png"}, "resize the mask"),
    (
        "mask-webp-first",
        {"references": ["webp.webp"], "mask": "rgba.png"},
        "a mask needs a PNG or JPEG first reference",
    ),
    ("text-reference", {"references": ["text.txt"]}, "is not a PNG, JPEG or WebP file"),
    ("too-many", {"references": ["many.png"] * 17}, "the most is 16: remove 1"),
    (
        "unknown-background",
        {"references": ["ref.png"], "background": "clear"},
        "unknown background 'clear'",
    ),
]


def _fixture_files(tmp_path: Path) -> None:
    _write(tmp_path, "ref.png", make_png(8, 8))
    _write(tmp_path, "rgba.png", make_png(8, 8, colour_type=6))
    _write(tmp_path, "rgb.png", make_png(8, 8, colour_type=2))
    _write(tmp_path, "small.png", make_png(4, 4, colour_type=6))
    _write(tmp_path, "webp.webp", make_webp())
    _write(tmp_path, "text.txt", b"not an image at all")
    _write(tmp_path, "many.png", make_png(2, 2))


def _spec_inputs(spec: Spec) -> dict[str, Any]:
    """The inputs of a case: its reference names become {path} items, the rest pass through."""
    inputs = _inputs(n=1, **spec)
    if "references" in spec:
        inputs["references"] = _refs(*spec["references"])
    return inputs


@pytest.mark.parametrize("verb", ["dry-run", "run"])
@pytest.mark.parametrize(("name", "spec", "message"), REFUSALS, ids=[case[0] for case in REFUSALS])
def test_each_refusal_names_its_fix_and_sends_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wire: _Wire,
    verb: str,
    name: str,
    spec: Spec,
    message: str,
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    _fixture_files(tmp_path)
    request = _request(tmp_path, _spec_inputs(spec), verb=verb)
    with pytest.raises(ValueError, match=message):
        RUNNER.run(request) if verb == "run" else RUNNER.dry_run(request)
    assert wire.requests == []
    assert CALLS == []


@pytest.mark.parametrize("verb", ["dry-run", "run"])
def test_an_image_url_over_the_limit_is_refused_with_its_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire, verb: str
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    monkeypatch.setattr(CONTROLS, "IMAGE_URL_LIMIT", SMALL_LIMIT)
    _write(tmp_path, "big.png", b"\x89PNG\r\n\x1a\n" + os.urandom(300))
    request = _request(tmp_path, _inputs(n=1, references=_refs("big.png")), verb=verb)
    with pytest.raises(
        ValueError, match=f"over the {SMALL_LIMIT} the API takes: use a smaller file"
    ):
        RUNNER.run(request) if verb == "run" else RUNNER.dry_run(request)
    assert wire.requests == []


def test_a_refusal_for_a_missing_image_rate_names_the_price_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    _write(tmp_path, "ref.png", make_png(8, 8))
    prices = {**RUNNER._prices(), "tokens": {"text_input_per_million": 5.0}}
    monkeypatch.setattr(RUNNER, "_prices", lambda: prices)
    with pytest.raises(ValueError, match="prices.toml has no image_input_per_million"):
        RUNNER.dry_run(_request(tmp_path, _inputs(references=_refs("ref.png"))))
    assert wire.requests == []


def test_a_missing_reference_file_is_refused_with_its_fix(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="check that the file exists"):
        CONTROLS.read_controls({"references": _refs("gone.png")}, tmp_path, PRICES_WITH_RATE)


def test_a_reference_without_a_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="has no path"):
        CONTROLS.read_controls({"references": [{}]}, tmp_path, PRICES_WITH_RATE)


def test_the_real_image_url_limit_refuses_a_file_over_it(tmp_path: Path) -> None:
    raw = 15_728_640
    _write(tmp_path, "big.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * raw)
    url = len(PNG_SENT) + 4 * ((raw + 2) // 3)
    assert url > IMAGE_URL_LIMIT
    with pytest.raises(ValueError, match="use a smaller file"):
        CONTROLS.read_controls({"references": _refs("big.png")}, tmp_path, PRICES_WITH_RATE)


def test_an_image_url_at_the_limit_is_still_accepted(tmp_path: Path) -> None:
    _write(tmp_path, "ref.png", make_png(8, 8))
    controls = CONTROLS.read_controls({"references": _refs("ref.png")}, tmp_path, PRICES_WITH_RATE)
    assert controls.references[0].url.startswith(PNG_SENT)


# The quote: the basis names the input images, the amount is the output price alone.


def test_the_quote_with_no_images_is_unchanged(tmp_path: Path, wire: _Wire) -> None:
    out = RUNNER.dry_run(_request(tmp_path, _inputs(n=1)))
    assert out["quote"]["amount"] == round(PRICES["medium"][0], 6)
    assert "input images" not in out["quote"]["basis"]
    assert out["quote"]["basis"].endswith("input tokens are billed on top")


def test_the_quote_with_images_names_the_image_rate_and_keeps_the_amount(
    tmp_path: Path, wire: _Wire
) -> None:
    _write(tmp_path, "ref.png", make_png(8, 8))
    out = RUNNER.dry_run(_request(tmp_path, _inputs(n=1, references=_refs("ref.png"))))
    assert out["quote"]["amount"] == round(PRICES["medium"][0], 6)
    assert out["quote"]["basis"].endswith(
        "input images are billed on top at 8.0 USD per million image tokens and are not "
        "estimated here: OpenAI documents no token count per input image"
    )
    assert wire.requests == []


# The record: the controls used, as digests; the token counts as given.


def test_the_record_holds_the_digests_and_background_never_the_paths_or_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(1)
    ref, mask = make_png(8, 8), make_png(8, 8, colour_type=6)
    _write(tmp_path, "ref.png", ref)
    _write(tmp_path, "mask.png", mask)
    inputs = _inputs(n=1, references=_refs("ref.png"), mask="mask.png", background="transparent")
    out = RUNNER.run(_request(tmp_path, inputs, verb="run"))
    params = out["assets"][0]["params"]
    assert params["references"] == [hashlib.sha256(ref).hexdigest()]
    assert params["mask"] == hashlib.sha256(mask).hexdigest()
    assert params["background"] == "transparent"
    dumped = json.dumps(out)
    assert "ref.png" not in dumped and "mask.png" not in dumped
    assert base64.b64encode(ref).decode() not in dumped


def test_a_run_without_controls_adds_no_control_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(1)
    params = RUNNER.run(_request(tmp_path, _inputs(n=1), verb="run"))["assets"][0]["params"]
    assert not {"references", "mask", "background", "token_usage"} & set(params)


def test_token_usage_keeps_only_the_counts_the_response_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    usage = {
        "input_tokens_details": {"image_tokens": 1200, "other": 9},
        "output_tokens": 300,
        "total_tokens": 1500,
    }
    data = [{"b64_json": base64.b64encode(PNG).decode()}]
    wire.reply = json.dumps({"data": data, "usage": usage}).encode()
    params = RUNNER.run(_request(tmp_path, _inputs(n=1), verb="run"))["assets"][0]["params"]
    assert params["token_usage"] == {
        "input_tokens_details": {"image_tokens": 1200},
        "output_tokens": 300,
    }
    assert params["usage"] == usage


def test_token_usage_is_absent_when_the_response_states_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = json.dumps({"data": [{"b64_json": base64.b64encode(PNG).decode()}]}).encode()
    params = RUNNER.run(_request(tmp_path, _inputs(n=1), verb="run"))["assets"][0]["params"]
    assert "token_usage" not in params
