"""The instagram client: headers, versioned paths, token scrubbing, errors and renewal parsing."""

from __future__ import annotations

import importlib.util
import socket
import sys
import urllib.parse
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import quote, quote_plus

import pytest
from instagram_fakes import FakeGraph, fake_graph, meta_error

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"


def _load_client() -> ModuleType:
    """The package's client as the runner imports it, under the same module name."""
    spec = importlib.util.spec_from_file_location(
        "instagram_client", PACKAGE / "instagram_client.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["instagram_client"] = module
    spec.loader.exec_module(module)
    return module


client = _load_client()

TOKEN = "IGQVJ-fake-token-0123456789"
HTTP_BAD_REQUEST = 400
META_CODE = 190
META_SUBCODE = 463
NOW = datetime(2026, 12, 24, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGraph]:
    with fake_graph() as fake:
        monkeypatch.setattr(client, "API_BASE", fake.url)
        yield fake


def test_the_paths_are_versioned_under_the_api_base() -> None:
    assert client.API_BASE == "https://graph.facebook.com"
    assert client.LEGACY_API_BASE == "https://graph.instagram.com"
    assert client.API_VERSION == "v27.0"


def test_the_legacy_calls_follow_the_patched_api_base(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/me", {"user_id": "1", "username": "lab", "account_type": "BUSINESS"})
    client.me(TOKEN)
    assert graph.seen("/v27.0/me")


def test_the_legacy_calls_use_the_old_host_without_a_patch(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    class _ProbeError(Exception):
        pass

    def fake_request(request: Any, timeout: Any = None) -> Any:
        seen.append(request.get_full_url())
        raise _ProbeError()

    monkeypatch.setattr("urllib.request.urlopen", fake_request)
    with pytest.raises(_ProbeError):
        client.me(TOKEN)
    (address,) = seen
    assert address.startswith("https://graph.instagram.com/v27.0/me?")
    fields = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query)
    assert fields == {"fields": [client.ME_FIELDS]}


def test_a_bearer_call_sends_the_token_in_the_header_not_the_query(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/me", {"user_id": "1", "username": "lab", "account_type": "BUSINESS"})
    client.me(TOKEN)
    (seen,) = graph.seen("/v27.0/me")
    assert seen["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert "access_token" not in seen["query"]
    assert seen["query"] == {"fields": "user_id,username,account_type"}


def test_the_refresh_passes_the_token_as_the_query_parameter(graph: FakeGraph) -> None:
    graph.route(
        "GET",
        "/v27.0/refresh_access_token",
        {"access_token": "IGQ-new", "expires_in": 5184000},
    )
    client.refresh(TOKEN, NOW)
    (seen,) = graph.seen("/v27.0/refresh_access_token")
    assert seen["query"] == {"grant_type": "ig_refresh_token", "access_token": TOKEN}
    assert "Authorization" not in seen["headers"]


def test_the_scrub_masks_the_plain_and_percent_encoded_token() -> None:
    odd = "ab+c/d=e f%g"
    text = f"plain {odd} quoted {quote(odd, safe='')} plus {quote_plus(odd)} done"
    scrubbed = client.scrub(text, odd)
    assert odd not in scrubbed
    assert quote(odd, safe="") not in scrubbed
    assert quote_plus(odd) not in scrubbed
    assert scrubbed == "plain *** quoted *** plus *** done"


def test_the_scrub_leaves_text_without_the_token_alone() -> None:
    assert client.scrub("nothing secret here", TOKEN) == "nothing secret here"
    assert client.scrub("unchanged", "") == "unchanged"


def test_a_meta_error_raises_with_its_status_code_subcode_and_text(graph: FakeGraph) -> None:
    graph.route(
        "GET",
        "/v27.0/me",
        meta_error("Session expired", code=META_CODE, subcode=META_SUBCODE),
        HTTP_BAD_REQUEST,
    )
    with pytest.raises(client.InstagramError) as caught:
        client.me(TOKEN)
    error = caught.value
    assert error.status == HTTP_BAD_REQUEST
    assert error.code == META_CODE
    assert error.subcode == META_SUBCODE
    assert str(error) == f"Instagram error {META_CODE}: Session expired"


def test_a_meta_error_without_a_subcode_has_none(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/me", meta_error("Bad", code=10), 403)
    with pytest.raises(client.InstagramError) as caught:
        client.me(TOKEN)
    assert caught.value.subcode is None


def test_a_meta_error_that_echoes_the_token_masks_it(graph: FakeGraph) -> None:
    graph.route(
        "GET",
        "/v27.0/me",
        meta_error(f"token {TOKEN} and {quote(TOKEN, safe='')} rejected", code=190),
        401,
    )
    with pytest.raises(client.InstagramError) as caught:
        client.me(TOKEN)
    assert TOKEN not in str(caught.value)
    assert quote(TOKEN, safe="") not in str(caught.value)
    assert str(caught.value) == "Instagram error 190: token *** and *** rejected"


def test_a_refused_refresh_never_carries_the_request_url(graph: FakeGraph) -> None:
    graph.route(
        "GET",
        "/v27.0/refresh_access_token",
        meta_error(f"Invalid token {TOKEN}", code=190),
        401,
    )
    with pytest.raises(client.InstagramError) as caught:
        client.refresh(TOKEN, NOW)
    text = str(caught.value)
    assert TOKEN not in text
    assert "refresh_access_token" not in text
    assert "grant_type" not in text


def test_a_non_json_body_raises_a_bad_response(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/me", b"<html>gateway</html>", 502)
    with pytest.raises(RuntimeError, match="^Instagram request failed: bad response$"):
        client.me(TOKEN)


def test_a_json_body_that_is_not_an_object_raises_a_bad_response(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/me", b"[1, 2]")
    with pytest.raises(RuntimeError, match="bad response"):
        client.me(TOKEN)


def test_a_slow_answer_raises_a_timeout(graph: FakeGraph, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "TIMEOUT_S", 0.2)
    graph.route("GET", "/v27.0/me", {"user_id": "1"}, delay_s=1.0)
    with pytest.raises(RuntimeError, match="^Instagram request failed: timeout$"):
        client.me(TOKEN)


def test_an_unreachable_host_raises_a_connection_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    monkeypatch.setattr(client, "API_BASE", f"http://127.0.0.1:{port}")
    with pytest.raises(RuntimeError, match="^Instagram request failed: connection$"):
        client.me(TOKEN)


def test_the_refresh_parses_the_answer_into_the_new_token_and_expiry(graph: FakeGraph) -> None:
    graph.route(
        "GET",
        "/v27.0/refresh_access_token",
        {"access_token": "IGQ-new", "expires_in": 5184000},
    )
    renewal = client.refresh(TOKEN, NOW)
    assert renewal.access_token == "IGQ-new"
    expected = NOW + timedelta(seconds=5184000)
    assert renewal.expires_at == expected.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert renewal.expires_at == "2027-02-22T10:00:00Z"


def test_an_answer_without_an_access_token_is_incomplete(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/refresh_access_token", {"expires_in": 60})
    with pytest.raises(ValueError, match="^the refresh answer is incomplete$"):
        client.refresh(TOKEN, NOW)


def test_an_answer_without_expires_in_is_incomplete(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/refresh_access_token", {"access_token": "IGQ-new"})
    with pytest.raises(ValueError, match="^the refresh answer is incomplete$"):
        client.refresh(TOKEN, NOW)


def test_a_boolean_expires_in_is_incomplete(graph: FakeGraph) -> None:
    graph.route(
        "GET",
        "/v27.0/refresh_access_token",
        {"access_token": "IGQ-new", "expires_in": True},
    )
    with pytest.raises(ValueError, match="incomplete"):
        client.refresh(TOKEN, NOW)


def test_the_expiry_round_trips_in_utc() -> None:
    stamp = client.format_expiry(datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC))
    assert stamp == "2027-01-02T03:04:05Z"
    assert client.parse_expiry(stamp) == datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_an_unparseable_expiry_is_none() -> None:
    assert client.parse_expiry("next tuesday") is None
    assert client.parse_expiry("2027-01-02 03:04:05") is None
    assert client.parse_expiry("") is None
