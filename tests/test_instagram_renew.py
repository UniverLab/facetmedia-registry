"""The instagram auth verb: unchanged renewal, refusal reasons and the missing-secrets message."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import sys
import types
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from instagram_fakes import FakeGraph, fake_graph, meta_error

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"
TOKEN = "IGQVJ-fake-token-0123456789"
CLIENT_ID = "INSTAGRAM-APP-ID-9"
CLIENT_SECRET = "INSTAGRAM-APP-SECRET-9"
ACCESS_FIX = "facet secret set instagram access-token"
AUTH_FIX = "facet auth login instagram"
REMOVE_FIX = "facet secret rm instagram access-token"


def _stub_sdk() -> types.ModuleType:
    """The runner SDK stand-in: secrets come from the environment, announces are recorded."""
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(self, depth: str = "quick") -> None:
            self.depth = depth
            self.sources: list[dict[str, Any]] = []

    class Runner:
        def __init__(self) -> None:
            self.verbs: dict[str, Any] = {}

        def verb(self, name: str):  # type: ignore[no-untyped-def]
            def register(function):  # type: ignore[no-untyped-def]
                self.verbs[name] = function
                return function

            return register

        def main(self) -> None:
            raise SystemExit(0)

    def secret(name: str) -> str:
        variable = f"FACET_SECRET_{name.upper().replace('-', '_')}"
        try:
            return os.environ[variable]
        except KeyError:
            raise KeyError(f"secret {name} is not set; run facet secret set") from None

    def announce_url(url: str) -> None:
        stub.announced.append(url)  # type: ignore[attr-defined]

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    stub.announce_url = announce_url  # type: ignore[attr-defined]
    stub.announced = []  # type: ignore[attr-defined]
    return stub


def _load_runner() -> Any:
    sys.modules["facet_runner_sdk"] = _stub_sdk()
    for name in ("instagram_runner", "instagram_client", "instagram_signin"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location("instagram_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["instagram_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()
CLIENT = RUNNER.instagram_client
SIGNIN = RUNNER.instagram_signin
Request = sys.modules["facet_runner_sdk"].Request


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """No secret is stored until a test sets one."""
    for name in (
        "ACCESS_TOKEN",
        "TOKEN_EXPIRES_AT",
        "CLIENT_ID",
        "CLIENT_SECRET",
        "CONFIG_ID",
        "SIGNIN_METHOD",
        "REDIRECT_URI",
    ):
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    return monkeypatch


@pytest.fixture
def graph(env: pytest.MonkeyPatch) -> Iterator[FakeGraph]:
    with fake_graph() as fake:
        env.setattr(CLIENT, "API_BASE", fake.url)
        yield fake


def _store(monkeypatch: pytest.MonkeyPatch, **secrets: str) -> None:
    for name, value in secrets.items():
        monkeypatch.setenv(f"FACET_SECRET_{name.upper().replace('-', '_')}", value)


def test_renewal_with_a_stored_token_needs_no_client_secrets(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at="2030-06-01T00:00:00Z")
    graph.route(
        "GET",
        "/v27.0/refresh_access_token",
        {"access_token": "IGQ-renewed", "expires_in": 5184000},
    )
    result = RUNNER.auth(Request())
    assert result["secrets"]["access-token"] == "IGQ-renewed"
    assert datetime.strptime(result["secrets"]["token-expires-at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=UTC
    ) > datetime.now(UTC) + timedelta(days=59)
    (seen,) = graph.seen("/v27.0/refresh_access_token")
    assert seen["query"]["access_token"] == TOKEN


def test_an_expired_refusal_says_so_by_its_subcode(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at="2030-06-01T00:00:00Z")
    graph.route(
        "GET", "/v27.0/refresh_access_token", meta_error("Expired", code=190, subcode=463), 400
    )
    with pytest.raises(ValueError) as caught:
        RUNNER.auth(Request())
    text = str(caught.value)
    assert "the stored token expired" in text
    assert REMOVE_FIX in text
    assert AUTH_FIX in text
    assert TOKEN not in text


def test_an_ambiguous_refusal_names_every_possibility(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at="2030-06-01T00:00:00Z")
    graph.route("GET", "/v27.0/refresh_access_token", meta_error("Invalid", code=190), 400)
    with pytest.raises(ValueError) as caught:
        RUNNER.auth(Request())
    text = str(caught.value)
    assert "under 24 hours old" in text
    assert "expired" in text
    assert "instagram_basic" in text
    assert REMOVE_FIX in text
    assert AUTH_FIX in text
    assert TOKEN not in text


def test_an_incomplete_renewal_names_the_way_back_to_a_sign_in(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at="2030-06-01T00:00:00Z")
    graph.route("GET", "/v27.0/refresh_access_token", {"expires_in": 60})
    with pytest.raises(ValueError) as caught:
        RUNNER.auth(Request())
    text = str(caught.value)
    assert text.startswith("the refresh answer is incomplete; ")
    assert REMOVE_FIX in text
    assert "generate a fresh token in the App Dashboard" in text


def test_the_missing_secret_message_names_the_meta_app_secret(env: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError) as caught:
        RUNNER.auth(Request())
    text = str(caught.value)
    assert "client-secret (the Meta App Secret in" in text
    assert "Settings > Basic" in text
    assert "Use cases" in text
    assert "API setup with Unified login" in text
    assert "Create new configuration" in text
    assert "character for character" in text
    assert "Instagram Tester" in text
    assert "instagram_basic" in text
    assert "instagram_content_publish" in text
    assert ACCESS_FIX in text
    assert CLIENT_SECRET not in text
    assert CLIENT_ID not in text
    assert TOKEN not in text


def test_the_wizard_types_the_missing_values_separately(
    env: pytest.MonkeyPatch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(env, client_secret=CLIENT_SECRET, redirect_uri="https://owned.example/cb")
    seen: dict[str, Any] = {}

    def fake_authorize(
        client_id: str, secret: str, redirect: str, config: str, **kwargs: Any
    ) -> dict[str, str]:
        seen["args"] = (client_id, secret, redirect, config)
        return {"access-token": "IGQ-connected", "signin-method": "unified"}

    monkeypatch.setattr(SIGNIN, "authorize", fake_authorize)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    with pytest.raises(ValueError, match="client-id is missing"):
        RUNNER.auth(Request())


def test_the_full_connection_runs_when_everything_is_stored(
    env: pytest.MonkeyPatch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(
        env,
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        config_id="CONFIG-9",
        redirect_uri="https://owned.example/cb",
    )
    seen: dict[str, Any] = {}

    def fake_authorize(
        client_id: str, secret: str, redirect: str, config: str, **kwargs: Any
    ) -> dict[str, str]:
        seen["args"] = (client_id, secret, redirect, config)
        seen["announce"] = kwargs.get("announce")
        seen["read_paste"] = kwargs.get("read_paste")
        return {"access-token": "IGQ-connected", "signin-method": "unified"}

    monkeypatch.setattr(SIGNIN, "authorize", fake_authorize)
    result = RUNNER.auth(Request())
    assert result == {"secrets": {"access-token": "IGQ-connected", "signin-method": "unified"}}
    assert seen["args"] == (CLIENT_ID, CLIENT_SECRET, "https://owned.example/cb", "CONFIG-9")
    assert callable(seen["announce"])
    assert callable(seen["read_paste"])
