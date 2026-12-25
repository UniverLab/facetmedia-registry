"""The byok-google network path: run, the key placement, timeouts and the doctor.

Every call goes through the fake HTTP layer in ``byok_google_support``: the
tests inspect the requests it recorded, and no test reaches the network or
needs a real key.
"""

from __future__ import annotations

import base64
import http.client
import json
import urllib.error
import zlib
from pathlib import Path
from typing import Any

import pytest
from byok_google_support import (
    CALLS,
    GENERATE_URL,
    KEY,
    MAY_BE_CHARGED,
    MODELS_URL,
    PNG,
    RUNNER,
    SECRET_ENV,
    SECRET_NAME,
    Wire,
    answer_with,
    headers_of,
    http_error,
    image_body,
    image_part,
    model_output,
    request_for,
)

PRICES: dict[str, dict[str, float]] = {
    "gemini-nano-banana-3": {"1K": 0.0336, "2K": 0.0504, "4K": 0.113, "8K": 0.3402},
    "gemini-nano-banana-2.1": {"1K": 0.0336, "2K": 0.0504, "4K": 0.113},
    "gemini-3.1-flash-lite-image": {"1K": 0.0336},
    "gemini-3.1-flash-image": {"0.5K": 0.045, "1K": 0.067, "2K": 0.101, "4K": 0.151},
}
#: The seconds a generation and the key check may take, as the runner sets them.
GENERATE_SECONDS = 300
CHECK_SECONDS = 30
#: The receipt file the run saves beside the piece.
IMAGE_FILE = "image-1.png"
FREE_TIER = (
    "The vendor reports that this model is not available on the free tier. "
    "Billing options are at https://aistudio.google.com/rate-limit; or use another model."
)
DAILY_QUOTA = (
    "The vendor reports that the daily quota for this model is used up. "
    "It resets once a day. Billing options are at https://aistudio.google.com/rate-limit."
)
NO_CREDIT = (
    "The vendor reports that your Google account has no credit left. "
    "Add credit at https://aistudio.google.com/rate-limit and run again."
)
REFUSED_KEY = "Google refused the key. Renew it with `facet auth` and run again."
OTHER_400 = "Google answered HTTP 400. No image was returned."


def _wait(seconds: int) -> str:
    return f"Google says there are too many requests. Wait {seconds} seconds and run again."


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


RUN_PROMPT = "A workbench vice, three-quarter view."


def _run(tmp_path: Path, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    given = inputs or {"prompt": RUN_PROMPT}
    return RUNNER.run(request_for(tmp_path, "run", given))


def _run_inner(tmp_path: Path) -> dict[str, Any]:
    """The run verb's body, where a 4xx refusal is raised as RunFailedError rather than exiting."""
    return RUNNER._run(request_for(tmp_path, "run", {"prompt": RUN_PROMPT}))


def _image(out: dict[str, Any]) -> dict[str, Any]:
    """The first asset's params with its file list, the shape the receipt used to carry."""
    assets = out["assets"]
    return {**assets[0]["params"], "files": [asset["file"] for asset in assets]}


def _sent_body(wire: Wire) -> dict[str, Any]:
    data = wire.requests[0].data
    return json.loads(data.decode("utf-8"))


# The success path: one call, one image, the receipt split.


def test_run_saves_the_image_and_answers_the_receipt(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(PNG)
    out = _run(tmp_path)
    saved = (tmp_path / IMAGE_FILE).read_bytes()
    assert saved == PNG
    assert b"facet-prompt" not in saved
    assert RUN_PROMPT.encode() not in saved
    assert base64.b64encode(RUN_PROMPT.encode()) not in saved
    image = _image(out)
    assert image["prompt"] == RUN_PROMPT
    assert image["provider"] == "Google"
    assert image["model"] == "gemini-nano-banana-3"
    assert image["size"] == "1K"
    assert image["state"] == "generated"
    assert image["files"] == [IMAGE_FILE]
    assert image["cost"]["amount"] == PRICES["gemini-nano-banana-3"]["1K"]
    assert out["tool"] == {"name": "BYOK Google", "version": "0.6.0"}


def test_run_splits_the_receipt_into_the_estimate_and_the_reported_usage(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body(PNG)
    image = _image(_run(tmp_path))
    assert image["cost"]["basis"] == "estimate"
    assert image["usage"] == {"total_tokens": 42}


def test_run_records_no_usage_when_the_vendor_reports_none(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = answer_with(model_output(image_part()))
    assert "usage" not in _image(_run(tmp_path))


def test_run_takes_the_last_model_image_of_the_answer(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    first, last = PNG + b"first", PNG + b"last"
    wire.reply = answer_with(
        model_output(image_part(first)),
        model_output(image_part(last)),
    )
    _run(tmp_path)
    assert (tmp_path / IMAGE_FILE).read_bytes() == last


def test_run_never_takes_a_thought_image_as_the_result(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = answer_with(
        {"type": "thought", "content": [image_part(b"\x89PNG-early-thought")]},
        model_output(image_part(PNG)),
        {"type": "thought", "content": [image_part(b"\x89PNG-late-thought")]},
    )
    _run(tmp_path)
    assert (tmp_path / IMAGE_FILE).read_bytes() == PNG


# The key: only in the x-goog-api-key header, never in the URL, body or receipt.


def test_run_sends_the_key_in_its_own_header_only(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body()
    out = _run(tmp_path)
    request = wire.requests[0]
    headers = headers_of(request)
    assert headers["x-goog-api-key"] == KEY
    assert "authorization" not in headers
    assert request.full_url == GENERATE_URL
    assert KEY not in request.full_url
    assert KEY.encode() not in request.data
    assert KEY not in json.dumps(out)


def test_run_sends_the_api_revision_and_the_json_type(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body()
    _run(tmp_path)
    headers = headers_of(wire.requests[0])
    assert headers["api-revision"] == "2026-05-20"
    assert headers["content-type"] == "application/json"
    assert wire.requests[0].get_method() == "POST"


def test_run_sends_the_interactions_body_with_the_image_format(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = image_body()
    _run(tmp_path, {"prompt": "A vice.", "model": "gemini-3.1-flash-image", "size": "2K"})
    assert _sent_body(wire) == {
        "model": "gemini-3.1-flash-image",
        "input": [{"type": "text", "text": "A vice."}],
        "response_format": {"type": "image", "mime_type": "image/png", "image_size": "2K"},
    }


# Quoting per model and size: the request and the receipt carry the chosen pair.


@pytest.mark.parametrize(
    ("model", "size", "amount"),
    [(model, size, price) for model, sizes in PRICES.items() for size, price in sizes.items()],
)
def test_run_sends_and_quotes_each_model_and_size(
    tmp_path: Path, wire: Wire, stored_key: str, model: str, size: str, amount: float
) -> None:
    wire.reply = image_body()
    image = _image(_run(tmp_path, {"prompt": "A vice.", "model": model, "size": size}))
    body = _sent_body(wire)
    assert body["model"] == model
    assert body["response_format"]["image_size"] == size
    assert image["cost"]["model"] == model
    assert image["cost"]["size"] == size
    assert image["cost"]["amount"] == amount


@pytest.mark.parametrize(
    ("model", "size"),
    [("gemini-3.1-flash-image", "8K"), ("gemini-3.1-flash-lite-image", "4K")],
)
def test_run_refuses_a_size_the_model_lacks_before_any_call(
    tmp_path: Path, wire: Wire, stored_key: str, model: str, size: str
) -> None:
    with pytest.raises(ValueError, match="does not render"):
        _run(tmp_path, {"prompt": "A vice.", "model": model, "size": size})
    assert wire.requests == []


def test_run_fails_closed_without_the_key(tmp_path: Path, wire: Wire) -> None:
    with pytest.raises(ValueError, match="run facet auth login byok-google"):
        _run(tmp_path)
    assert wire.requests == []


# Timeouts and failures: every call has a timeout, and a dropped call is never retried.


def test_run_gives_the_generation_a_timeout(tmp_path: Path, wire: Wire, stored_key: str) -> None:
    wire.reply = image_body()
    _run(tmp_path)
    assert wire.timeouts == [GENERATE_SECONDS]


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("timed out"),
        OSError("connection reset"),
        http.client.IncompleteRead(b"x"),
        http.client.HTTPException("x"),
    ],
)
def test_run_says_a_dropped_call_may_have_been_charged_and_is_not_retried(
    tmp_path: Path, wire: Wire, stored_key: str, failure: BaseException
) -> None:
    wire.reply = failure
    with pytest.raises(RUNNER.RunFailedError, match=MAY_BE_CHARGED) as caught:
        _run(tmp_path)
    assert "does not retry" in str(caught.value)
    assert len(wire.requests) == 1
    assert not (tmp_path / IMAGE_FILE).exists()


def test_run_shows_the_providers_own_message_and_says_a_5xx_may_be_charged(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = http_error(GENERATE_URL, 500, b'{"error": {"message": "Model overloaded"}}')
    with pytest.raises(
        RUNNER.RunFailedError, match="Google answered HTTP 500: Model overloaded"
    ) as caught:
        _run(tmp_path)
    assert MAY_BE_CHARGED in str(caught.value)
    assert len(wire.requests) == 1


def test_run_shows_the_providers_message_on_a_4xx_without_the_charge_warning(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = http_error(GENERATE_URL, 400, b'{"error": {"message": "Prompt is empty"}}')
    with pytest.raises(RUNNER.RunFailedError) as caught:
        _run_inner(tmp_path)
    assert str(caught.value) == OTHER_400 + " (vendor said: Prompt is empty)"
    assert MAY_BE_CHARGED not in str(caught.value)


def test_run_scrubs_the_key_from_a_providers_echoed_message(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    echo = json.dumps({"error": {"message": f"bad key {KEY} sent"}}).encode()
    wire.reply = http_error(GENERATE_URL, 400, echo)
    with pytest.raises(RUNNER.RunFailedError) as caught:
        _run_inner(tmp_path)
    assert KEY not in str(caught.value)
    assert "[key removed]" in str(caught.value)


def test_run_cuts_a_long_providers_message_to_200_characters(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    long_message = "x" * 500
    wire.reply = http_error(
        GENERATE_URL, 400, json.dumps({"error": {"message": long_message}}).encode()
    )
    with pytest.raises(RUNNER.RunFailedError) as caught:
        _run_inner(tmp_path)
    shown = str(caught.value).removeprefix(OTHER_400 + " (vendor said: ")
    assert shown == "x" * 200 + "...)"


_REFUSALS = [
    pytest.param(
        429,
        b'{"error": {"message": "quota limit: 0, model x"}}',
        None,
        FREE_TIER + " (vendor said: quota limit: 0, model x)",
        id="429-free-tier",
    ),
    pytest.param(
        429,
        b'{"error": {"message": "Billing: PerDay quota hit"}}',
        None,
        DAILY_QUOTA + " (vendor said: Billing: PerDay quota hit)",
        id="429-per-day-upper-case",
    ),
    pytest.param(
        429,
        b'{"error": {"message": "per day, limit: 0"}}',
        None,
        FREE_TIER + " (vendor said: per day, limit: 0)",
        id="429-free-tier-beats-daily",
    ),
    pytest.param(
        402,
        b'{"error": {"message": "Payment needed"}}',
        None,
        NO_CREDIT + " (vendor said: Payment needed)",
        id="402-no-credit",
    ),
    pytest.param(
        429,
        b'{"error": {"message": "Credits are depleted"}}',
        None,
        NO_CREDIT + " (vendor said: Credits are depleted)",
        id="429-credits-depleted",
    ),
    pytest.param(
        429,
        b'{"error": {"message": "Slow down"}}',
        "12",
        _wait(12) + " (vendor said: Slow down)",
        id="429-retry-12",
    ),
    pytest.param(429, b"<html>busy</html>", None, _wait(60), id="429-non-json"),
    pytest.param(429, b"{}", " 007 ", _wait(7), id="429-retry-padded-leading-zeros"),
    pytest.param(429, b"{}", "0", _wait(60), id="429-retry-zero"),
    pytest.param(429, b"{}", "5000", _wait(60), id="429-retry-above-3600"),
    pytest.param(429, b"{}", "Wed, 21 Oct 2026 07:28:00 GMT", _wait(60), id="429-retry-date"),
    pytest.param(
        401,
        b'{"error": {"message": "API key not valid"}}',
        None,
        REFUSED_KEY + " (vendor said: API key not valid)",
        id="401",
    ),
    pytest.param(403, b"{}", None, REFUSED_KEY, id="403"),
    pytest.param(
        400,
        b'{"error": {"message": "Prompt is empty"}}',
        None,
        OTHER_400 + " (vendor said: Prompt is empty)",
        id="400",
    ),
    pytest.param(404, b"{}", None, "Google answered HTTP 404. No image was returned.", id="404"),
]


def test_no_credit_and_wait_refusals_differ() -> None:
    no_credit = RUNNER._refusal(429, b'{"error": {"message": "Credits are depleted"}}', None, KEY)
    wait = RUNNER._refusal(429, b'{"error": {"message": "Slow down"}}', "12", KEY)
    assert no_credit == NO_CREDIT + " (vendor said: Credits are depleted)"
    assert wait == _wait(12) + " (vendor said: Slow down)"
    assert no_credit != wait


@pytest.mark.parametrize(("status", "body", "retry_after", "expected"), _REFUSALS)
def test_a_4xx_refusal_says_what_happened_and_what_to_do(
    tmp_path: Path,
    wire: Wire,
    stored_key: str,
    status: int,
    body: bytes,
    retry_after: str | None,
    expected: str,
) -> None:
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    wire.reply = http_error(GENERATE_URL, status, body, headers)
    with pytest.raises(RUNNER.RunFailedError) as caught:
        _run_inner(tmp_path)
    assert str(caught.value) == expected
    assert caught.value.status == status
    assert MAY_BE_CHARGED not in str(caught.value)
    assert len(wire.requests) == 1


def test_a_4xx_refusal_is_one_stderr_line_and_exit_1(
    tmp_path: Path, wire: Wire, stored_key: str, capsys: pytest.CaptureFixture[str]
) -> None:
    wire.reply = http_error(GENERATE_URL, 402, b"{}")
    with pytest.raises(SystemExit) as exit_info:
        _run(tmp_path)
    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.err == f"refused: {NO_CREDIT}\n"
    assert captured.out == ""
    assert "Traceback" not in captured.err


def test_the_whole_refusal_line_is_masked_around_its_sentence() -> None:
    line = RUNNER._refusal(
        429,
        json.dumps({"error": {"message": f"Credits are depleted {KEY[4:12]}"}}).encode(),
        None,
        KEY,
    )
    assert line.startswith(NO_CREDIT)
    assert "***" in line
    for start in range(len(KEY) - 5):
        assert KEY[start : start + 6] not in line


def test_a_4xx_line_never_shows_six_characters_of_the_key(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    echo = f"bad {KEY} and part {KEY[8:20]} echoed"
    wire.reply = http_error(
        GENERATE_URL, 400, json.dumps({"error": {"message": echo}}).encode(), {"X-Echo": KEY}
    )
    with pytest.raises(RUNNER.RunFailedError) as caught:
        _run_inner(tmp_path)
    line = str(caught.value)
    assert KEY not in line
    assert "***" in line
    for start in range(len(KEY) - 5):
        assert KEY[start : start + 6] not in line


@pytest.mark.parametrize(
    "answer",
    [
        answer_with(),
        b"<html>not json</html>",
        b'{"steps": [{"type": "model_output", "content": [{"output_image": {"data": "AAAA"}}]}]}',
        answer_with(model_output({"type": "image", "data": "!!not-base64!!"})),
    ],
)
def test_run_saves_a_paid_answer_it_cannot_read_and_says_it_was_probably_charged(
    tmp_path: Path, wire: Wire, stored_key: str, answer: bytes
) -> None:
    wire.reply = answer
    with pytest.raises(RUNNER.RunFailedError, match="probably charged") as caught:
        _run(tmp_path)
    assert f"raw answer saved as {tmp_path.absolute() / 'raw-answer.json'}" in str(caught.value)
    assert (tmp_path / "raw-answer.json").read_bytes() == answer
    assert not (tmp_path / IMAGE_FILE).exists()


def test_run_keeps_the_key_out_of_the_saved_raw_answer(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = answer_with(model_output(), echo=KEY)
    with pytest.raises(RUNNER.RunFailedError, match="probably charged"):
        _run(tmp_path)
    saved = (tmp_path / "raw-answer.json").read_text(encoding="utf-8")
    assert KEY not in saved
    assert "[key removed]" in saved


def test_the_sign_in_hint_reads_the_same_wherever_it_appears(
    tmp_path: Path, wire: Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    hint = "run facet auth login byok-google to store it"
    dry = RUNNER.dry_run(request_for(tmp_path, "dry-run", {"prompt": "A vice."}))
    assert any(hint in warning for warning in dry["warnings"])
    with pytest.raises(ValueError, match=hint):
        _run(tmp_path)
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = http_error(MODELS_URL, 401, b"{}")
    session = _check(_doctor(tmp_path, "full"), "session")
    assert hint in session["fix"]
    assert "store it with" not in session["fix"]


# The doctor: quick checks the stored key without reading it; full asks Google for free.


def _doctor(tmp_path: Path, depth: str) -> dict[str, Any]:
    return RUNNER.doctor(request_for(tmp_path, "doctor", {}, depth=depth))


def _check(out: dict[str, Any], name: str) -> dict[str, Any]:
    return next(item for item in out["checks"] if item["name"] == name)


def test_doctor_quick_names_the_missing_key_without_reading_it(tmp_path: Path, wire: Wire) -> None:
    out = _doctor(tmp_path, "quick")
    secret = _check(out, SECRET_NAME)
    assert secret["ok"] is False
    assert "run facet auth login byok-google" in secret["fix"]
    assert CALLS == []
    assert wire.requests == []


def test_doctor_full_says_the_key_works_and_sends_only_the_key_header(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = b"{}"
    out = _doctor(tmp_path, "full")
    session = _check(out, "session")
    assert session["ok"] is True
    assert "works" in session["detail"]
    assert session["fix"] == ""
    request = wire.requests[0]
    assert request.full_url == MODELS_URL
    assert request.get_method() == "GET"
    assert headers_of(request) == {"x-goog-api-key": KEY}
    assert KEY not in request.full_url
    assert wire.timeouts == [CHECK_SECONDS]
    assert KEY not in json.dumps(out)


@pytest.mark.parametrize(
    ("code", "body", "detail", "fix"),
    [
        (400, b"{}", "wrong or revoked", "Create API key"),
        (401, b"{}", "wrong or revoked", "Create API key"),
        (
            403,
            b'{"error": {"message": "Billing account not found"}}',
            "billing is missing",
            "Set up billing",
        ),
        (403, b'{"error": {"message": "API not enabled"}}', "rejected", "unrestricted standard"),
        (429, b"{}", "spend cap or the quota", "Monthly spend cap"),
    ],
)
def test_doctor_full_names_each_refusal_and_its_fix(
    tmp_path: Path,
    wire: Wire,
    stored_key: str,
    code: int,
    body: bytes,
    detail: str,
    fix: str,
) -> None:
    wire.reply = http_error(MODELS_URL, code, body)
    session = _check(_doctor(tmp_path, "full"), "session")
    assert session["ok"] is False
    assert detail in session["detail"]
    assert fix in session["fix"]
    assert "Billing account not found" not in json.dumps(session)


def test_doctor_full_names_an_unexpected_status_and_never_prints_its_body(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    wire.reply = http_error(MODELS_URL, 500, b"secret server detail")
    session = _check(_doctor(tmp_path, "full"), "session")
    assert session["detail"] == "Google answered HTTP 500"
    assert "secret server detail" not in json.dumps(session)


@pytest.mark.parametrize(
    "failure",
    [urllib.error.URLError("no route"), http.client.IncompleteRead(b"x")],
)
def test_doctor_full_says_when_google_cannot_be_reached(
    tmp_path: Path, wire: Wire, stored_key: str, failure: BaseException
) -> None:
    wire.reply = failure
    session = _check(_doctor(tmp_path, "full"), "session")
    assert session["ok"] is False
    assert session["detail"] == "could not reach Google"
    assert wire.timeouts == [CHECK_SECONDS]


# Verify, preview and the raw answer's name: the assets are judged on their own files.


def _png_header(width: int, height: int) -> bytes:
    """A PNG whose IHDR names the size and nothing after it."""
    head = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
    ihdr = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x06\x00\x00\x00"
    crc = zlib.crc32(b"IHDR" + ihdr).to_bytes(4, "big")
    return head + ihdr + crc


def _asset_request(tmp_path: Path, verb: str, names: list[str]) -> Any:
    return request_for(
        tmp_path,
        verb,
        {"prompt": "A workbench vice, three-quarter view."},
        assets=[str(tmp_path / name) for name in names],
    )


def test_verify_passes_a_saved_png_and_refuses_a_file_that_is_not(tmp_path: Path) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(512, 512))
    (tmp_path / "image-2.png").write_bytes(b"<html>")
    out = RUNNER.verify(_asset_request(tmp_path, "verify", [IMAGE_FILE, "image-2.png"]))
    assert [verdict["passed"] for verdict in out["assets"]] == [True, False]
    assert out["assets"][0]["metrics"] == {"format": "PNG", "width": 512, "height": 512}


def test_verify_refuses_a_png_below_the_manifest_minimum(tmp_path: Path) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(32, 512))
    out = RUNNER.verify(_asset_request(tmp_path, "verify", [IMAGE_FILE]))
    assert out["assets"][0]["passed"] is False
    assert out["assets"][0]["thresholds"] == {"side_min": 64.0}


def _write_record(tmp_path: Path, prompt: str) -> None:
    """The facet record beside the image, carrying the prompt under provenance.params."""
    record = {"provenance": {"params": {"prompt": prompt}}}
    (tmp_path / (IMAGE_FILE + ".facet.json")).write_text(json.dumps(record), encoding="utf-8")


def test_preview_shows_the_prompt_the_record_holds(tmp_path: Path) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(2, 3))
    _write_record(tmp_path, RUN_PROMPT)
    RUNNER.preview(_asset_request(tmp_path, "preview", [IMAGE_FILE]))
    data = json.loads((tmp_path / (IMAGE_FILE + ".preview.json")).read_text(encoding="utf-8"))
    assert data["prompt"] == RUN_PROMPT


def test_preview_leaves_the_prompt_empty_without_a_record(tmp_path: Path) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(2, 3))
    RUNNER.preview(_asset_request(tmp_path, "preview", [IMAGE_FILE]))
    data = json.loads((tmp_path / (IMAGE_FILE + ".preview.json")).read_text(encoding="utf-8"))
    assert data["prompt"] == ""


def test_preview_never_reads_a_prompt_out_of_the_image_bytes(tmp_path: Path) -> None:
    hidden = b"facet-prompt\x00" + base64.b64encode(RUN_PROMPT.encode())
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(2, 3) + hidden)
    RUNNER.preview(_asset_request(tmp_path, "preview", [IMAGE_FILE]))
    data = json.loads((tmp_path / (IMAGE_FILE + ".preview.json")).read_text(encoding="utf-8"))
    assert data["prompt"] == ""


def test_the_prompt_embedding_is_gone_from_the_runner() -> None:
    for name in ("PROMPT_KEY", "PNG_IHDR_END", "_with_prompt", "_prompt_of"):
        assert not hasattr(RUNNER, name)


def test_preview_writes_the_image_schema_without_the_key(tmp_path: Path) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(2, 3))
    out = RUNNER.preview(_asset_request(tmp_path, "preview", [IMAGE_FILE]))
    assert out["assets"] == [
        {"file": IMAGE_FILE, "preview": IMAGE_FILE + ".preview.json", "images": []}
    ]
    text = (tmp_path / (IMAGE_FILE + ".preview.json")).read_text(encoding="utf-8")
    data = json.loads(text)
    schema_path = Path(__file__).resolve().parents[1] / "schemas/preview/image.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert set(schema["required"]) <= set(data) <= set(schema["properties"])
    assert (data["kind"], data["name"], data["seed"]) == ("image", "image-1", 0)
    assert (data["width"], data["height"]) == (2, 3)
    assert KEY not in text


def test_preview_refuses_a_file_that_is_not_a_png(tmp_path: Path) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(b"<html>")
    with pytest.raises(ValueError, match="not a PNG"):
        RUNNER.preview(_asset_request(tmp_path, "preview", [IMAGE_FILE]))


def test_a_second_unreadable_answer_never_overwrites_the_first(
    tmp_path: Path, wire: Wire, stored_key: str
) -> None:
    first = answer_with(model_output())
    wire.reply = first
    with pytest.raises(RUNNER.RunFailedError, match="probably charged"):
        _run(tmp_path)
    wire.reply = b"<html>second</html>"
    with pytest.raises(RUNNER.RunFailedError) as caught:
        _run(tmp_path)
    assert (tmp_path / "raw-answer.json").read_bytes() == first
    assert (tmp_path / "raw-answer-2.json").read_bytes() == b"<html>second</html>"
    assert str(tmp_path.absolute() / "raw-answer-2.json") in str(caught.value)


UNREADABLE_RECORDS = [
    b'{"provenance": SECRET-MARKER',
    b"[1,2]",
    b'"SECRET-MARKER"',
    b'{"provenance":[]}',
    b'{"provenance":{"params":"SECRET-MARKER"}}',
    b'{"provenance":{"params":{"prompt":5}}}',
    b"\xff\xfe{SECRET-MARKER",
    b"[" * 100000,
]


def _assert_preview_opens_empty(tmp_path: Path, out: dict[str, Any]) -> None:
    preview_file = tmp_path / (IMAGE_FILE + ".preview.json")
    assert preview_file.is_file()
    assert out["assets"] == [
        {"file": IMAGE_FILE, "preview": IMAGE_FILE + ".preview.json", "images": []}
    ]
    text = preview_file.read_bytes().decode("utf-8")
    assert json.loads(text)["prompt"] == ""
    assert "SECRET-MARKER" not in text


@pytest.mark.parametrize("record", UNREADABLE_RECORDS, ids=[f"case-{i}" for i in range(8)])
def test_preview_opens_with_an_empty_prompt_when_the_record_is_unreadable(
    tmp_path: Path, record: bytes
) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(2, 3))
    (tmp_path / (IMAGE_FILE + ".facet.json")).write_bytes(record)
    out = RUNNER.preview(_asset_request(tmp_path, "preview", [IMAGE_FILE]))
    _assert_preview_opens_empty(tmp_path, out)


def test_preview_opens_with_an_empty_prompt_when_the_record_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / IMAGE_FILE).write_bytes(_png_header(2, 3))
    _write_record(tmp_path, "SECRET-MARKER a vice on the bench")

    def unreadable(self: Path, *args: Any, **kwargs: Any) -> str:
        raise OSError("SECRET-MARKER unreadable")

    monkeypatch.setattr(Path, "read_text", unreadable)
    out = RUNNER.preview(_asset_request(tmp_path, "preview", [IMAGE_FILE]))
    _assert_preview_opens_empty(tmp_path, out)
