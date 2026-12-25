"""The byok-openai adapter: manifest, prices, dry run, run, verify, doctor, skill.

The dry run sends nothing and reads no key, so these tests run the runner
in-process against a stub ``facet_runner_sdk`` and a fake ``urlopen`` that
records every request: any test that reaches the real network fails. The
expected prices are typed here from the price date, not read from
``prices.toml``, so a wrong table cannot pass its own tests.
"""

from __future__ import annotations

import base64
import contextlib
import email.message
import http.client
import importlib.util
import io
import json
import os
import sys
import tomllib
import types
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "byok-openai"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
CAPABILITY = MANIFEST["capabilities"]["generate"]
INPUTS = CAPABILITY["inputs"]
KEY = "sk-Q7xw2Lm9RtV4bNz8KdHe3Yp6Ca1Gs5Uj0Fi"
SECRET_ENV = "FACET_SECRET_BYOK_OPENAI_API_KEY"
SECRET_NAME = "byok-openai-api-key"
MODELS_ENDPOINT = "https://api.openai.com/v1/models"
ENDPOINT = "https://api.openai.com/v1/images/generations"
MAY_BE_CHARGED = "may still have been charged"
NO_CREDIT = (
    "The vendor reports that your OpenAI account has no credit left. "
    "Add credit at https://platform.openai.com/settings/organization/billing/ and run again."
)
REFUSED_KEY = "OpenAI refused the key. Renew it with `facet auth` and run again."
OTHER_400 = "OpenAI answered HTTP 400. No image was returned."
#: The per-image output cost read 2026-12-23: quality -> (1024x1024, 1024x1536 or 1536x1024).
PRICES = {
    "low": (0.00588, 0.00474),
    "medium": (0.01317, 0.01029),
    "high": (0.05268, 0.04116),
    "xhigh": (0.09366, 0.07377),
    "max": (0.21072, 0.16464),
}
MODELS = ("gpt-image-2.5-flare", "gpt-image-2.5-sunburst")
#: Stills in the two-image cases, and the most one call renders.
PAIR = 2
FOUR = 4
#: Longest obtain paragraph the secret may carry.
OBTAIN_LIMIT = 300
#: Longest one-line description the core wizard shows; mirrors the core limit.
DESCRIPTION_MIN = 20
DESCRIPTION_MAX = 200


def _stub_sdk(calls: list[str]) -> types.ModuleType:
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(self, data: dict[str, Any]) -> None:
            self.verb = str(data.get("verb", ""))
            self.capability = str(data.get("capability", ""))
            self.depth = str(data.get("depth", "quick"))
            self.inputs = dict(data.get("inputs") or {})
            self.out_dir = Path(str(data.get("out_dir", "")))
            self.piece_dir = Path(str(data.get("piece_dir", "")))
            self.assets = [Path(str(item)) for item in data.get("assets") or []]
            self.sources = [item for item in data.get("sources") or []]
            self.post = dict(data.get("post") or {})

    class Runner:
        def __init__(self) -> None:
            self._verbs: dict[str, Any] = {}

        def verb(self, name: str):  # type: ignore[no-untyped-def]
            def register(function):  # type: ignore[no-untyped-def]
                self._verbs[name] = function
                return function

            return register

        def main(self) -> None:
            raise SystemExit(0)

    def secret(name: str) -> str:
        calls.append(name)
        variable = f"FACET_SECRET_{name.upper().replace('-', '_')}"
        try:
            return os.environ[variable]
        except KeyError:
            raise KeyError(f"secret {name} is not set; run facet secret set") from None

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    return stub


CALLS: list[str] = []
STUB = _stub_sdk(CALLS)
sys.modules["facet_runner_sdk"] = STUB


def _load_runner() -> Any:
    if "byok_openai_runner" in sys.modules:
        return sys.modules["byok_openai_runner"]
    spec = importlib.util.spec_from_file_location("byok_openai_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["byok_openai_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x04\x00"
    b"\x00\x00\x04\x00\x08\x06\x00\x00\x00\x00\x00\x00\x00"
)
PNG_1024 = PNG
LARGE_WIDTH = 1536


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: Any) -> bool:
        return False


class _Wire:
    """The fake HTTP layer: records each request and answers with one reply."""

    def __init__(self) -> None:
        self.requests: list[Any] = []
        self.timeouts: list[Any] = []
        self.reply: Any = None

    def __call__(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        self.requests.append(request)
        self.timeouts.append(kwargs.get("timeout"))
        if isinstance(self.reply, BaseException):
            raise self.reply
        return _FakeResponse(self.reply)


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> _Wire:
    """The only network path: every test that needs HTTP asks for this."""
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


def _request(tmp_path: Path, inputs: dict[str, Any], **extra: Any) -> Any:
    data = {
        "verb": "dry-run",
        "capability": "byok-openai.generate",
        "depth": "quick",
        "inputs": inputs,
        "out_dir": str(tmp_path),
        "piece_dir": str(tmp_path),
        "assets": [],
        "sources": [],
        "post": {},
    }
    data.update(extra)
    return STUB.Request(data)  # type: ignore[attr-defined]


def _inputs(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"prompt": "A vice on the bench.", "n": 2}
    base.update(overrides)
    return base


def _images_body(count: int) -> bytes:
    item = {"b64_json": base64.b64encode(PNG).decode()}
    return json.dumps({"data": [item] * count, "usage": {"total_tokens": 42}}).encode()


def _auth_of(request: Any) -> str | None:
    for name, value in request.header_items():
        if name.lower() == "authorization":
            return str(value)
    return None


def _check(out: dict[str, Any], name: str) -> dict[str, Any]:
    return next(item for item in out["checks"] if item["name"] == name)


def _http_error(
    code: int, body: bytes = b"{}", headers: dict[str, str] | None = None
) -> urllib.error.HTTPError:
    message = email.message.Message()
    for name, value in (headers or {}).items():
        message[name] = value
    return urllib.error.HTTPError(ENDPOINT, code, "x", message, io.BytesIO(body))  # type: ignore[arg-type]


# The manifest: a paid, experimental image adapter beside the local default.


def test_the_package_is_an_experimental_light_python_env() -> None:
    assert MANIFEST["name"] == "byok-openai"
    assert MANIFEST["version"] == "0.6.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b5,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "image"
    assert MANIFEST["experimental"] is True
    assert MANIFEST["engine"] == {"type": "python-env", "python": "3.12"}
    assert MANIFEST["transport"] == {"type": "cli", "entry": "runner.py"}
    assert MANIFEST["requirements"]["gpu"] is False
    assert MANIFEST["requirements"]["platforms"] == ["linux"]
    assert [entry["spdx"] for entry in MANIFEST["licenses"]] == ["MIT"]


def test_the_vendor_is_openai_and_the_tool_is_named() -> None:
    assert MANIFEST["provider"] == "OpenAI"
    assert MANIFEST["tool_name"] == "BYOK OpenAI"


def test_the_pyproject_is_stdlib_only_and_locked() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []
    assert pyproject["project"]["name"] == "facet-byok-openai"
    assert (PACKAGE / "uv.lock").is_file()


def test_the_package_directory_is_renamed_and_the_old_name_is_gone() -> None:
    assert not (ROOT / "packages" / "byok-image").exists()
    assert not (ROOT / "docs" / "byok-image.md").exists()
    assert "byok-image" not in (ROOT / "index.toml").read_text(encoding="utf-8")


def test_the_single_secret_is_required_and_its_sign_in_is_one_paragraph() -> None:
    secrets = MANIFEST["secrets"]
    assert [entry["name"] for entry in secrets] == [SECRET_NAME]
    entry = secrets[0]
    assert entry["required"] is True
    assert "repo" in entry["description"].lower()
    assert "\n" not in entry["obtain"]
    assert 0 < len(entry["obtain"]) <= OBTAIN_LIMIT
    assert entry["link"] == "https://platform.openai.com/api-keys"


def test_the_sign_in_names_the_steps_in_order() -> None:
    obtain = MANIFEST["secrets"][0]["obtain"]
    steps = [
        obtain.index("OpenAI platform"),
        obtain.index("API keys"),
        obtain.index("Billing"),
        obtain.index("Monthly spend limit"),
        obtain.index("Edit spend limit"),
        obtain.index("Enforce a hard limit"),
        obtain.index("Organization Verification"),
    ]
    assert steps == sorted(steps)
    assert "alerts only notify" in obtain or "only notifies" in obtain
    assert "overshoot" in obtain


def test_the_capability_is_generate_and_keeps_the_image_kind() -> None:
    assert set(MANIFEST["capabilities"]) == {"generate"}
    assert CAPABILITY["kind"] == "image"
    assert CAPABILITY["preview"] == {"viewer": "image"}
    assert "generate" in CAPABILITY["summary"].lower()
    assert CAPABILITY["i18n"]["es"]["summary"]


def test_the_generate_capability_is_paid() -> None:
    assert CAPABILITY["paid"] is True


def test_the_backend_models_are_the_model_input_values_with_the_openai_terms() -> None:
    models = MANIFEST["models"]
    assert {entry["id"] for entry in models} == set(INPUTS["model"]["values"]) == set(MODELS)
    for entry in models:
        assert entry["backend"] is True
        assert entry["provider"] == "OpenAI"
        assert entry["requires_acceptance"] is False
        assert entry["commercial_use"] is True
        assert entry["spdx"] == "LicenseRef-OpenAI-Services-Agreement"
        assert entry["terms_url"] == "https://openai.com/policies/services-agreement/"


def test_the_model_enum_offers_the_two_gpt_image_models_only() -> None:
    assert INPUTS["model"]["type"] == "enum"
    assert INPUTS["model"]["values"] == list(MODELS)
    assert INPUTS["model"]["default"] == "gpt-image-2.5-flare"
    assert "gpt-image-1" not in INPUTS["model"]["values"]


def test_the_quality_enum_defaults_to_medium_and_offers_five_levels() -> None:
    assert INPUTS["quality"]["type"] == "enum"
    assert INPUTS["quality"]["values"] == ["low", "medium", "high", "xhigh", "max"]
    assert INPUTS["quality"]["default"] == "medium"


def test_the_size_and_count_bounds_hold() -> None:
    assert INPUTS["prompt"]["required"] is True
    assert INPUTS["size"]["values"] == ["1024x1024", "1536x1024", "1024x1536"]
    assert INPUTS["n"]["type"] == "integer"
    assert INPUTS["n"]["min"] == 1
    assert INPUTS["n"]["max"] == RUNNER.MAX_IMAGES == FOUR


def test_the_prices_table_holds_the_dated_quotes() -> None:
    prices = tomllib.loads((PACKAGE / "prices.toml").read_text(encoding="utf-8"))
    assert prices["price_date"] == "2026-12-23"
    assert prices["tokens"] == {
        "output_per_million": 30.0,
        "text_input_per_million": 5.0,
        "image_input_per_million": 8.0,
    }
    for model in MODELS:
        for quality, (square, portrait) in PRICES.items():
            table = prices["models"][model][quality]
            assert table == {
                "1024x1024": square,
                "1024x1536": portrait,
                "1536x1024": portrait,
            }


def test_the_registry_indexes_the_package_as_experimental() -> None:
    entries = {entry["name"]: entry for entry in INDEX["packages"]}
    assert "byok-openai" in entries
    assert entries["byok-openai"]["experimental"] is True


def test_the_local_default_is_untouched() -> None:
    comfy = tomllib.loads(
        (ROOT / "packages" / "comfy" / "package.toml").read_text(encoding="utf-8")
    )
    assert "still" in comfy["capabilities"]


# The dry run: quotes per model, quality and size, with no credentials.


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("quality", list(PRICES))
@pytest.mark.parametrize("size", ["1024x1024", "1536x1024", "1024x1536"])
def test_dry_run_quotes_per_model_quality_and_size(
    tmp_path: Path, model: str, quality: str, size: str
) -> None:
    square, portrait = PRICES[quality]
    expected = square if size == "1024x1024" else portrait
    out = RUNNER.dry_run(_request(tmp_path, _inputs(model=model, quality=quality, size=size)))
    cost = out["images"][0]["cost"]
    assert cost["model"] == model
    assert cost["quality"] == quality
    assert cost["size"] == size
    assert cost["units"] == PAIR
    assert cost["amount"] == round(PAIR * expected, 6)
    assert cost["basis"] == "estimate"
    assert cost["currency"] == "USD"
    assert out["images"][0]["account"] == "(not set)"


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("quality", list(PRICES))
@pytest.mark.parametrize("size", ["1024x1024", "1536x1024", "1024x1536"])
def test_dry_run_quote_equals_the_recorded_estimate_for_one_still(
    tmp_path: Path, model: str, quality: str, size: str
) -> None:
    square, portrait = PRICES[quality]
    expected = square if size == "1024x1024" else portrait
    out = RUNNER.dry_run(_request(tmp_path, _inputs(model=model, quality=quality, size=size, n=1)))
    quote = out["quote"]
    assert quote["amount"] == round(expected, 6) == out["images"][0]["cost"]["amount"]
    assert quote["currency"] == "USD"
    assert "2026-12-23" in quote["basis"]
    assert "prices.toml" in quote["basis"]
    assert "input tokens are billed on top" in quote["basis"]


def test_dry_run_quote_totals_every_still_asked(tmp_path: Path) -> None:
    single = RUNNER.dry_run(_request(tmp_path, _inputs(n=1)))["quote"]["amount"]
    double = RUNNER.dry_run(_request(tmp_path, _inputs(n=2)))["quote"]["amount"]
    assert double == round(2 * single, 6)


def test_dry_run_defaults_to_flare_at_medium_and_square(tmp_path: Path) -> None:
    out = RUNNER.dry_run(_request(tmp_path, {"prompt": "A vice."}))
    rendered = out["images"][0]
    assert rendered["model"] == "gpt-image-2.5-flare"
    assert rendered["quality"] == "medium"
    assert rendered["size"] == "1024x1024"
    assert rendered["cost"]["amount"] == PRICES["medium"][0]


def test_dry_run_names_the_missing_secret_and_says_it_is_billed_to_you(tmp_path: Path) -> None:
    out = RUNNER.dry_run(_request(tmp_path, _inputs()))
    assert any(
        f"secret {SECRET_NAME} is not set" in warning and "facet auth login byok-openai" in warning
        for warning in out["warnings"]
    )
    assert any("billed to your OpenAI account" in warning for warning in out["warnings"])


def test_dry_run_never_reads_the_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    out = RUNNER.dry_run(_request(tmp_path, _inputs()))
    assert CALLS == []
    assert KEY not in json.dumps(out)


def test_dry_run_sends_nothing(tmp_path: Path, wire: _Wire) -> None:
    RUNNER.dry_run(_request(tmp_path, _inputs()))
    assert wire.requests == []


def test_dry_run_refuses_gpt_image_1(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown model"):
        RUNNER.dry_run(_request(tmp_path, _inputs(model="gpt-image-1")))


def test_dry_run_refuses_an_unknown_quality(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown quality"):
        RUNNER.dry_run(_request(tmp_path, _inputs(quality="ultra")))


def test_dry_run_refuses_an_empty_prompt(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no prompt"):
        RUNNER.dry_run(_request(tmp_path, _inputs(prompt="  ")))


def test_dry_run_refuses_a_bad_count(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="1 to 4"):
        RUNNER.dry_run(_request(tmp_path, _inputs(n=9)))


def test_dry_run_refuses_an_unknown_size(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown size"):
        RUNNER.dry_run(_request(tmp_path, _inputs(size="9x9")))


# The run: one call, key in its own header, quality always sent, receipt split.


def test_run_sends_the_key_in_its_own_header_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(2)
    out = RUNNER.run(_request(tmp_path, _inputs()))
    assert len(wire.requests) == 1
    request = wire.requests[0]
    assert request.full_url == ENDPOINT
    assert _auth_of(request) == f"Bearer {KEY}"
    assert KEY not in request.full_url
    assert KEY.encode() not in (request.data or b"")
    assert KEY not in json.dumps(out)
    assert CALLS == [SECRET_NAME]
    for name in ("still-1.png", "still-2.png"):
        saved = (tmp_path / name).read_bytes()
        assert saved == PNG
        assert b"facet-prompt" not in saved
        assert b"A vice on the bench." not in saved
        assert base64.b64encode(b"A vice on the bench.") not in saved


def test_run_always_sends_the_quality_with_its_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(1)
    RUNNER.run(_request(tmp_path, {"prompt": "A vice.", "n": 1}))
    sent = json.loads(wire.requests[0].data.decode("utf-8"))
    assert sent["quality"] == "medium"
    assert sent["model"] == "gpt-image-2.5-flare"
    assert sent["size"] == "1024x1024"
    assert sent["n"] == 1


def test_run_sends_the_chosen_quality_and_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(1)
    RUNNER.run(_request(tmp_path, _inputs(n=1, quality="high", size="1536x1024")))
    sent = json.loads(wire.requests[0].data.decode("utf-8"))
    assert sent["quality"] == "high"
    assert sent["size"] == "1536x1024"


def test_run_splits_the_receipt_into_the_estimate_and_the_reported_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(2)
    image = _image(RUNNER.run(_request(tmp_path, _inputs(quality="low"))))
    assert image["provider"] == "OpenAI"
    assert image["model"] == "gpt-image-2.5-flare"
    assert image["quality"] == "low"
    assert image["size"] == "1024x1024"
    assert image["state"] == "generated"
    assert image["files"] == ["still-1.png", "still-2.png"]
    assert image["cost"]["basis"] == "estimate"
    assert image["cost"]["amount"] == round(PRICES["low"][0], 6)
    assert image["usage"] == {"total_tokens": 42}


def test_run_records_no_usage_when_the_vendor_reports_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = json.dumps({"data": [{"b64_json": base64.b64encode(PNG).decode()}]}).encode()
    image = _image(RUNNER.run(_request(tmp_path, _inputs(n=1))))
    assert "usage" not in image


def test_run_fails_closed_without_the_key(tmp_path: Path, wire: _Wire) -> None:
    with pytest.raises(ValueError, match="facet auth login byok-openai"):
        RUNNER.run(_request(tmp_path, _inputs()))
    assert wire.requests == []


def test_run_refuses_an_empty_vendor_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = json.dumps({"data": []}).encode()
    with pytest.raises(RUNNER.RunFailedError, match="no stills"):
        RUNNER.run(_request(tmp_path, _inputs()))


def test_run_saves_a_body_that_is_not_json_and_says_it_was_probably_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = b"<html>"
    with pytest.raises(RUNNER.RunFailedError, match="not JSON") as caught:
        RUNNER.run(_request(tmp_path, _inputs()))
    assert "probably charged" in str(caught.value)
    assert (tmp_path / "raw-answer.json").read_bytes() == b"<html>"
    assert not (tmp_path / "still-1.png").exists()


def test_run_gives_every_network_call_a_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _images_body(2)
    RUNNER.run(_request(tmp_path, _inputs()))
    assert wire.timeouts == [RUNNER.GENERATE_TIMEOUT]
    assert isinstance(RUNNER.GENERATE_TIMEOUT, int | float)
    assert RUNNER.GENERATE_TIMEOUT > 0


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("timed out"),
        urllib.error.URLError("reset"),
        http.client.IncompleteRead(b"x"),
        http.client.HTTPException("x"),
    ],
)
def test_run_says_a_dropped_call_may_have_been_charged_and_is_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire, failure: BaseException
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = failure
    with pytest.raises(RUNNER.RunFailedError, match="vendor call failed") as excinfo:
        RUNNER.run(_request(tmp_path, _inputs()))
    message = str(excinfo.value)
    assert MAY_BE_CHARGED in message
    assert "does not retry on its own" in message
    assert KEY not in message
    assert len(wire.requests) == 1


def test_run_shows_the_providers_own_message_on_a_4xx_without_the_charge_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _http_error(400, b'{"error": {"message": "Prompt is empty"}}')
    with pytest.raises(RUNNER.RunFailedError) as excinfo:
        RUNNER._run(_request(tmp_path, _inputs()))
    assert str(excinfo.value) == OTHER_400 + " (vendor said: Prompt is empty)"
    assert MAY_BE_CHARGED not in str(excinfo.value)
    assert len(wire.requests) == 1


def _wait(seconds: int) -> str:
    return f"OpenAI says there are too many requests. Wait {seconds} seconds and run again."


_REFUSALS = [
    pytest.param(
        402,
        b'{"error": {"message": "Payment needed"}}',
        None,
        NO_CREDIT + " (vendor said: Payment needed)",
        id="402-no-credit",
    ),
    pytest.param(
        429,
        b'{"error": {"code": "insufficient_quota", "message": "Over quota"}}',
        None,
        NO_CREDIT + " (vendor said: Over quota)",
        id="429-insufficient-quota",
    ),
    pytest.param(
        429,
        b'{"error": {"code": "INSUFFICIENT_QUOTA"}}',
        None,
        NO_CREDIT,
        id="429-insufficient-quota-upper-case",
    ),
    pytest.param(
        429,
        b'{"error": {"message": "Account has No Credits left"}}',
        None,
        NO_CREDIT + " (vendor said: Account has No Credits left)",
        id="429-no-credits-message",
    ),
    pytest.param(
        429,
        b'{"error": {"code": "insufficient_quota"}}',
        "7",
        NO_CREDIT,
        id="429-insufficient-quota-ignores-retry-after",
    ),
    pytest.param(
        429,
        b'{"error": {"code": "rate_limit_exceeded", "message": "Slow"}}',
        "7",
        _wait(7) + " (vendor said: Slow)",
        id="429-rate-limit-retry-7",
    ),
    pytest.param(429, b"<html>busy</html>", None, _wait(60), id="429-non-json"),
    pytest.param(429, b"{}", "0", _wait(60), id="429-retry-zero"),
    pytest.param(429, b"{}", "5000", _wait(60), id="429-retry-above-3600"),
    pytest.param(429, b"{}", " 007 ", _wait(7), id="429-retry-padded-leading-zeros"),
    pytest.param(429, b"{}", "Wed, 21 Oct 2026 07:28:00 GMT", _wait(60), id="429-retry-date"),
    pytest.param(429, b"{}", "3600", _wait(3600), id="429-retry-max"),
    pytest.param(
        429, b'{"error": {"code": 5, "message": ["x"]}}', None, _wait(60), id="429-fields-not-text"
    ),
    pytest.param(
        429, b'{"error": "insufficient_quota"}', None, _wait(60), id="429-error-not-object"
    ),
    pytest.param(
        401,
        b'{"error": {"message": "Incorrect API key"}}',
        None,
        REFUSED_KEY + " (vendor said: Incorrect API key)",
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
    pytest.param(404, b"{}", None, "OpenAI answered HTTP 404. No image was returned.", id="404"),
]


def test_no_credit_and_wait_refusals_differ() -> None:
    no_credit = RUNNER._refusal(429, b'{"error": {"code": "insufficient_quota"}}', "7", KEY)
    wait = RUNNER._refusal(429, b'{"error": {"code": "rate_limit_exceeded"}}', "7", KEY)
    assert no_credit == NO_CREDIT
    assert wait == _wait(7)
    assert no_credit != wait


@pytest.mark.parametrize(("status", "body", "retry_after", "expected"), _REFUSALS)
def test_a_4xx_refusal_says_what_happened_and_what_to_do(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wire: _Wire,
    status: int,
    body: bytes,
    retry_after: str | None,
    expected: str,
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    wire.reply = _http_error(status, body, headers)
    with pytest.raises(RUNNER.RunFailedError) as excinfo:
        RUNNER._run(_request(tmp_path, _inputs()))
    assert str(excinfo.value) == expected
    assert excinfo.value.status == status
    assert MAY_BE_CHARGED not in str(excinfo.value)
    assert len(wire.requests) == 1


def test_a_4xx_refusal_is_one_stderr_line_and_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _http_error(402, b"{}")
    with pytest.raises(SystemExit) as exit_info:
        RUNNER.run(_request(tmp_path, _inputs()))
    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert captured.err == f"refused: {NO_CREDIT}\n"
    assert captured.out == ""
    assert "Traceback" not in captured.err


def test_the_whole_refusal_line_is_masked_around_its_sentence() -> None:
    line = RUNNER._refusal(
        429,
        json.dumps({"error": {"code": "insufficient_quota", "message": KEY[4:12]}}).encode(),
        None,
        KEY,
    )
    assert line.startswith(NO_CREDIT)
    assert "***" in line
    for start in range(len(KEY) - 5):
        assert KEY[start : start + 6] not in line


def test_a_4xx_line_never_shows_six_characters_of_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    echo = f"bad {KEY} and part {KEY[8:20]} echoed"
    wire.reply = _http_error(
        400, json.dumps({"error": {"message": echo}}).encode(), {"X-Echo": KEY}
    )
    with pytest.raises(RUNNER.RunFailedError) as excinfo:
        RUNNER._run(_request(tmp_path, _inputs()))
    line = str(excinfo.value)
    assert KEY not in line
    assert "***" in line
    for start in range(len(KEY) - 5):
        assert KEY[start : start + 6] not in line


def test_run_says_a_5xx_may_have_been_charged_and_shows_the_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _http_error(500, b'{"error": {"message": "Server had an error"}}')
    with pytest.raises(RUNNER.RunFailedError, match="HTTP 500: Server had an error") as excinfo:
        RUNNER.run(_request(tmp_path, _inputs()))
    assert MAY_BE_CHARGED in str(excinfo.value)
    assert "does not retry" in str(excinfo.value)
    assert len(wire.requests) == 1


def test_run_scrubs_the_key_from_a_providers_echoed_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    echo = json.dumps({"error": {"message": f"bad key {KEY} sent"}}).encode()
    wire.reply = _http_error(400, echo)
    with pytest.raises(RUNNER.RunFailedError) as excinfo:
        RUNNER._run(_request(tmp_path, _inputs()))
    assert KEY not in str(excinfo.value)
    assert "[key removed]" in str(excinfo.value)


def test_run_cuts_a_long_providers_message_to_200_characters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _http_error(400, json.dumps({"error": {"message": "y" * 500}}).encode())
    with pytest.raises(RUNNER.RunFailedError) as excinfo:
        RUNNER._run(_request(tmp_path, _inputs()))
    shown = str(excinfo.value).removeprefix(OTHER_400 + " (vendor said: ")
    assert shown == "y" * 200 + "...)"


@pytest.mark.parametrize(
    "answer",
    [
        json.dumps({"data": []}).encode(),
        json.dumps({"data": [{"b64_json": "!!not-base64!!"}]}).encode(),
        json.dumps({"data": [{"url": "https://example.invalid/still.png"}]}).encode(),
    ],
)
def test_run_saves_a_paid_answer_with_no_readable_still_and_says_it_was_probably_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire, answer: bytes
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = answer
    with pytest.raises(RUNNER.RunFailedError, match="probably charged") as excinfo:
        RUNNER.run(_request(tmp_path, _inputs()))
    assert f"raw answer saved as {tmp_path.absolute() / 'raw-answer.json'}" in str(excinfo.value)
    assert (tmp_path / "raw-answer.json").read_bytes() == answer
    assert not (tmp_path / "still-1.png").exists()


def test_run_keeps_the_key_out_of_the_saved_raw_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = json.dumps({"data": [], "echo": KEY}).encode()
    with pytest.raises(RUNNER.RunFailedError, match="probably charged"):
        RUNNER.run(_request(tmp_path, _inputs()))
    saved = (tmp_path / "raw-answer.json").read_text(encoding="utf-8")
    assert KEY not in saved
    assert "[key removed]" in saved


def test_the_sign_in_hint_reads_the_same_wherever_it_appears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    hint = "run facet auth login byok-openai to store it"
    dry = RUNNER.dry_run(_request(tmp_path, _inputs()))
    assert any(hint in warning for warning in dry["warnings"])
    with pytest.raises(ValueError, match="facet auth login byok-openai to store it"):
        RUNNER.run(_request(tmp_path, _inputs()))
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _http_error(401, b"{}")
    session = _check(RUNNER.doctor(_request(tmp_path, _inputs(), depth="full")), "session")
    assert hint in session["fix"]
    assert "store it with" not in session["fix"]


def _answer_with_stills(stills: list[bytes]) -> bytes:
    data = [{"b64_json": base64.b64encode(still).decode()} for still in stills]
    return json.dumps({"data": data, "usage": {"total_tokens": 42}}).encode()


# Verify and preview: each still re-opens as a PNG of the size the inputs name.


def _image(out: dict[str, Any]) -> dict[str, Any]:
    """The first asset's params with its file list, the shape the receipt used to carry."""
    assets = out["assets"]
    return {**assets[0]["params"], "files": [asset["file"] for asset in assets]}


def _png_header(width: int, height: int) -> bytes:
    """A PNG with a well-formed IHDR naming the size, and nothing after it."""
    ihdr = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x06\x00\x00\x00"
    crc = zlib.crc32(b"IHDR" + ihdr).to_bytes(4, "big")
    head = b"\x89PNG\r\n\x1a\n" + len(ihdr).to_bytes(4, "big") + b"IHDR" + ihdr + crc
    return head


def _asset_request(tmp_path: Path, verb: str, inputs: dict[str, Any], names: list[str]) -> Any:
    return _request(tmp_path, inputs, verb=verb, assets=[str(tmp_path / name) for name in names])


def test_run_returns_one_image_asset_with_estimate_and_usage(
    tmp_path: Path, wire: _Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _answer_with_stills([PNG_1024, PNG_1024])
    out = RUNNER.run(_request(tmp_path, _inputs(n=2), verb="run"))
    assert [asset["file"] for asset in out["assets"]] == ["still-1.png", "still-2.png"]
    first = out["assets"][0]
    assert first["kind"] == "image"
    assert first["mime"] == "image/png"
    assert first["properties"] == {"width": 1024, "height": 1024, "format": "PNG"}
    assert first["params"]["cost"]["basis"] == "estimate"
    assert first["params"]["usage"] == {"total_tokens": 42}
    assert first["params"]["prompt"] == "A vice on the bench."
    assert "provider" not in first["params"]["cost"]
    assert KEY not in json.dumps(out)


def test_verify_passes_each_still_that_is_a_png_at_a_rendered_size_only(tmp_path: Path) -> None:
    (tmp_path / "still-1.png").write_bytes(_png_header(1024, 1024))
    (tmp_path / "still-2.png").write_bytes(_png_header(LARGE_WIDTH, 1024))
    (tmp_path / "still-3.png").write_bytes(_png_header(1000, 1024))
    out = RUNNER.verify(
        _asset_request(tmp_path, "verify", _inputs(), ["still-1.png", "still-2.png", "still-3.png"])
    )
    assert [verdict["passed"] for verdict in out["assets"]] == [True, True, False]
    assert out["assets"][1]["metrics"]["width"] == LARGE_WIDTH


def test_verify_refuses_a_still_at_a_size_the_vendor_never_renders(tmp_path: Path) -> None:
    (tmp_path / "still-1.png").write_bytes(_png_header(64, 64))
    out = RUNNER.verify(_asset_request(tmp_path, "verify", _inputs(), ["still-1.png"]))
    assert out["assets"][0]["passed"] is False
    assert out["assets"][0]["thresholds"] == {"side_min": 64.0}


def test_verify_fails_a_still_that_is_not_a_png(tmp_path: Path) -> None:
    (tmp_path / "still-1.png").write_bytes(b"<html>")
    out = RUNNER.verify(_asset_request(tmp_path, "verify", _inputs(), ["still-1.png"]))
    assert out["assets"][0]["passed"] is False


def _write_record(tmp_path: Path, name: str, prompt: str) -> None:
    """The facet record beside a still, carrying the prompt under provenance.params."""
    record = {"provenance": {"params": {"prompt": prompt}}}
    (tmp_path / (name + ".facet.json")).write_text(json.dumps(record), encoding="utf-8")


def test_preview_shows_the_prompt_the_record_holds_and_empty_without_one(tmp_path: Path) -> None:
    (tmp_path / "still-1.png").write_bytes(_png_header(1024, 1024))
    (tmp_path / "still-2.png").write_bytes(_png_header(1024, 1024))
    _write_record(tmp_path, "still-1.png", "A vice on the bench.")
    RUNNER.preview(_asset_request(tmp_path, "preview", _inputs(), ["still-1.png", "still-2.png"]))
    with_record = json.loads((tmp_path / "still-1.png.preview.json").read_text("utf-8"))
    without = json.loads((tmp_path / "still-2.png.preview.json").read_text("utf-8"))
    assert with_record["prompt"] == "A vice on the bench."
    assert without["prompt"] == ""


def test_preview_never_reads_a_prompt_out_of_the_image_bytes(tmp_path: Path) -> None:
    hidden = b"facet-prompt\x00" + base64.b64encode(b"A vice on the bench.")
    (tmp_path / "still-1.png").write_bytes(_png_header(1024, 1024) + hidden)
    RUNNER.preview(_asset_request(tmp_path, "preview", _inputs(n=1), ["still-1.png"]))
    data = json.loads((tmp_path / "still-1.png.preview.json").read_text("utf-8"))
    assert data["prompt"] == ""


def test_the_prompt_embedding_is_gone_from_the_runner() -> None:
    for name in ("PROMPT_KEY", "PNG_IHDR_END", "_with_prompt", "_prompt_of"):
        assert not hasattr(RUNNER, name)


def test_preview_writes_the_image_schema_per_still_without_the_key(tmp_path: Path) -> None:
    (tmp_path / "still-1.png").write_bytes(_png_header(1024, 1024))
    _write_record(tmp_path, "still-1.png", "A vice on the bench.")
    out = RUNNER.preview(_asset_request(tmp_path, "preview", _inputs(n=1), ["still-1.png"]))
    assert out["assets"] == [
        {"file": "still-1.png", "preview": "still-1.png.preview.json", "images": []}
    ]
    text = (tmp_path / "still-1.png.preview.json").read_text(encoding="utf-8")
    data = json.loads(text)
    schema = json.loads((ROOT / "schemas" / "preview" / "image.schema.json").read_text("utf-8"))
    assert set(schema["required"]) <= set(data) <= set(schema["properties"])
    assert (data["kind"], data["name"], data["seed"]) == ("image", "still-1", 0)
    assert (data["width"], data["height"]) == (1024, 1024)
    assert data["prompt"] == "A vice on the bench."
    assert KEY not in text


def test_preview_refuses_a_still_that_is_not_a_png(tmp_path: Path) -> None:
    (tmp_path / "still-1.png").write_bytes(b"<html>")
    with pytest.raises(ValueError, match="not a PNG"):
        RUNNER.preview(_asset_request(tmp_path, "preview", _inputs(n=1), ["still-1.png"]))


def test_a_second_unreadable_answer_never_overwrites_the_first(
    tmp_path: Path, wire: _Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = b"<html>first</html>"
    with pytest.raises(RUNNER.RunFailedError):
        RUNNER.run(_request(tmp_path, _inputs(), verb="run"))
    wire.reply = b"<html>second</html>"
    with pytest.raises(RUNNER.RunFailedError) as caught:
        RUNNER.run(_request(tmp_path, _inputs(), verb="run"))
    assert (tmp_path / "raw-answer.json").read_bytes() == b"<html>first</html>"
    assert (tmp_path / "raw-answer-2.json").read_bytes() == b"<html>second</html>"
    assert str(tmp_path.absolute() / "raw-answer-2.json") in str(caught.value)


# Doctor: the stored key at quick; the free models listing at full.


def test_doctor_quick_names_the_missing_key_without_reading_it(tmp_path: Path, wire: _Wire) -> None:
    out = RUNNER.doctor(_request(tmp_path, _inputs()))
    assert CALLS == []
    assert wire.requests == []
    check = _check(out, SECRET_NAME)
    assert check["ok"] is False
    assert "facet auth login byok-openai" in check["fix"]
    assert KEY not in json.dumps(out)


def test_doctor_full_says_the_key_works_and_sends_the_key_in_its_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = b"{}"
    out = RUNNER.doctor(_request(tmp_path, _inputs(), depth="full"))
    session = _check(out, "session")
    assert session["ok"] is True
    assert session["fix"] == ""
    assert wire.requests[0].full_url == MODELS_ENDPOINT
    assert wire.requests[0].get_method() == "GET"
    assert _auth_of(wire.requests[0]) == f"Bearer {KEY}"
    assert KEY not in json.dumps(out)


@pytest.mark.parametrize(
    ("code", "body", "detail", "fix"),
    [
        (401, b"{}", "wrong or revoked", "create a new key under API keys"),
        (403, b"{}", "API Organization Verification is missing", "Organization Verification"),
        (429, b"{}", "billing is missing", "add a payment method and credits under Billing"),
        (
            400,
            b'{"error": {"code": "insufficient_quota"}}',
            "billing is missing",
            "add a payment method and credits under Billing",
        ),
    ],
)
def test_doctor_full_names_each_refusal_and_its_fix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wire: _Wire,
    code: int,
    body: bytes,
    detail: str,
    fix: str,
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = _http_error(code, body)
    out = RUNNER.doctor(_request(tmp_path, _inputs(), depth="full"))
    session = _check(out, "session")
    assert session["ok"] is False
    assert detail in session["detail"]
    assert fix in session["fix"]
    assert KEY not in json.dumps(out)


@pytest.mark.parametrize(
    "failure",
    [urllib.error.URLError("no route"), http.client.IncompleteRead(b"x")],
)
def test_doctor_full_says_when_openai_cannot_be_reached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: _Wire, failure: BaseException
) -> None:
    monkeypatch.setenv(SECRET_ENV, KEY)
    wire.reply = failure
    out = RUNNER.doctor(_request(tmp_path, _inputs(), depth="full"))
    session = _check(out, "session")
    assert session["ok"] is False
    assert "could not reach OpenAI" in session["detail"]
    assert KEY not in json.dumps(out)


def test_session_outcome_reads_only_the_status_and_quota_code() -> None:
    assert RUNNER._session_outcome(200, "")[0] is True
    assert RUNNER._session_outcome(418, "")[0] is False
    ok, detail, _fix = RUNNER._session_outcome(500, "insufficient_quota")
    assert ok is False
    assert "billing" in detail


# The skill: experimental notice, pricing, data policy and the auth handoff.


def _skill() -> str:
    return (PACKAGE / "skill" / "SKILL.md").read_text(encoding="utf-8")


def _readme() -> str:
    return (PACKAGE / "README.md").read_text(encoding="utf-8")


def _docs() -> str:
    return " ".join((ROOT / "docs" / "byok-openai.md").read_text(encoding="utf-8").split())


def test_the_skill_front_matter_names_the_package() -> None:
    first, second, _rest = _skill().split("---", 2)
    assert first == ""
    assert "name: byok-openai" in second.splitlines()
    description = next(
        line.removeprefix("description:").strip()
        for line in second.splitlines()
        if line.startswith("description:")
    )
    assert DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_opens_with_the_experimental_notice_and_the_billing_line(text: Any) -> None:
    body = text()
    assert "Experimental" in body
    assert "billed to your own OpenAI account" in body or "billed to your OpenAI account" in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_lists_the_models_and_the_dated_prices(text: Any) -> None:
    body = text()
    assert "gpt-image-2.5-flare" in body
    assert "gpt-image-2.5-sunburst" in body
    assert "0.00588" in body
    assert "0.21072" in body
    assert "2026-12-23" in body


def test_the_skill_states_pricing_and_the_key_handoff_and_never_handles_a_secret() -> None:
    body = _skill()
    assert "## Pricing and data" in body
    assert "## Authentication" in body
    assert SECRET_NAME in body
    assert "facet auth login byok-openai" in body
    assert "never handles a secret" in body
    assert "gpt-image-1" not in body


def test_the_docs_page_states_the_sign_in_steps_and_the_timeout_rule() -> None:
    body = _docs()
    assert "API Organization Verification" in body
    assert "may still have been charged" in body
    assert "does not retry" in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_says_the_prompt_lives_in_the_record_and_how_to_mark_ai(text: Any) -> None:
    body = " ".join(text().split())
    assert "kept in the record next to the image" in body
    assert "not inside the file" in body
    assert "lists the model that made it" in body
    assert "counts the image as AI-generated" in body
    assert "AI-generated notice" not in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_describes_the_dry_run_quote_and_the_confirmation(text: Any) -> None:
    body = " ".join(text().split())
    assert "--dry-run" in body
    assert "--yes" in body
    assert "quote: " in body
    assert "exits 11" in body


@pytest.mark.parametrize("text", [_skill, _readme, _docs])
def test_each_page_names_the_saved_raw_answer_for_a_paid_unreadable_answer(text: Any) -> None:
    body = " ".join(text().split())
    assert "raw-answer.json" in body
    assert "probably charged" in body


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


def _assert_preview_opens_empty(tmp_path: Path, out: dict[str, Any], name: str) -> None:
    preview_file = tmp_path / (name + ".preview.json")
    assert preview_file.is_file()
    assert out["assets"] == [{"file": name, "preview": name + ".preview.json", "images": []}]
    text = preview_file.read_bytes().decode("utf-8")
    assert json.loads(text)["prompt"] == ""
    assert "SECRET-MARKER" not in text


@pytest.mark.parametrize("record", UNREADABLE_RECORDS, ids=[f"case-{i}" for i in range(8)])
def test_preview_opens_with_an_empty_prompt_when_the_record_is_unreadable(
    tmp_path: Path, record: bytes
) -> None:
    (tmp_path / "still-1.png").write_bytes(_png_header(1024, 1024))
    (tmp_path / "still-1.png.facet.json").write_bytes(record)
    out = RUNNER.preview(_asset_request(tmp_path, "preview", _inputs(n=1), ["still-1.png"]))
    _assert_preview_opens_empty(tmp_path, out, "still-1.png")


def test_preview_opens_with_an_empty_prompt_when_the_record_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "still-1.png").write_bytes(_png_header(1024, 1024))
    _write_record(tmp_path, "still-1.png", "SECRET-MARKER a vice on the bench.")

    def unreadable(self: Path, *args: Any, **kwargs: Any) -> str:
        raise OSError("SECRET-MARKER unreadable")

    monkeypatch.setattr(Path, "read_text", unreadable)
    out = RUNNER.preview(_asset_request(tmp_path, "preview", _inputs(n=1), ["still-1.png"]))
    _assert_preview_opens_empty(tmp_path, out, "still-1.png")
