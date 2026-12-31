"""The instagram runner: the doctor's checks, the auth renewal and the posting refusals."""

from __future__ import annotations

import contextlib
import importlib.util
import json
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
ACCESS_FIX = "facet secret set instagram access-token"
STORAGE_VALUES = {
    "storage_endpoint": "https://account.r2.example.com",
    "storage_bucket": "facet-staging",
    "storage_region": "auto",
    "storage_access_key": "FAKE-ACCESS-KEY-0001",
    "storage_secret_key": "FAKE-SECRET-KEY-0001",
}
STORAGE_NAMES = tuple(name.upper() for name in STORAGE_VALUES)
AUTH_FIX = "facet auth login instagram"


def _stub_sdk() -> types.ModuleType:
    """The runner SDK stand-in: secrets come from the environment, as facet exports them."""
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
    for name in (
        "instagram_runner",
        "instagram_client",
        "instagram_post",
        "instagram_resumable",
        "instagram_signin",
        "instagram_storage",
        "instagram_media",
        "instagram_verify",
    ):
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
        *STORAGE_NAMES,
    ):
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    return monkeypatch


@pytest.fixture
def graph(env: pytest.MonkeyPatch) -> Iterator[FakeGraph]:
    with fake_graph() as fake:
        env.setattr(CLIENT, "API_BASE", fake.url)
        yield fake


def _store(monkeypatch: pytest.MonkeyPatch, **secrets: str) -> None:
    """Store the given secrets, plus the five storage secrets unless a test sets them."""
    for name, value in {**STORAGE_VALUES, **secrets}.items():
        monkeypatch.setenv(f"FACET_SECRET_{name.upper().replace('-', '_')}", value)


def _future(days: float) -> str:
    moment = datetime.now(UTC) + timedelta(days=days)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _checks(depth: str = "quick") -> dict[str, dict[str, Any]]:
    result = RUNNER.doctor(Request(depth))
    return {check["name"]: check for check in result["checks"]}


def test_a_stored_pair_with_a_long_expiry_passes_the_quick_doctor(
    env: pytest.MonkeyPatch,
) -> None:
    _store(
        env,
        access_token=TOKEN,
        token_expires_at=_future(30),
        client_id="APP-ID-1",
        client_secret="APP-SECRET-1",
    )
    checks = _checks()
    assert set(checks) == {
        "access-token",
        "token-expires-at",
        "client-id",
        "client-secret",
        "token expiry",
        *(name.replace("_", "-") for name in STORAGE_VALUES),
    }
    assert all(check["ok"] for check in checks.values())
    assert all(check["fix"] == "" for check in checks.values())


def test_missing_secrets_fail_with_the_fix_that_stores_them(env: pytest.MonkeyPatch) -> None:
    checks = _checks()
    token = checks["access-token"]
    expiry = checks["token-expires-at"]
    assert token["ok"] is False
    assert token["fix"] == ACCESS_FIX
    assert expiry["ok"] is False
    assert expiry["fix"] == AUTH_FIX
    assert "token expiry" not in checks


@pytest.mark.parametrize(
    "name",
    [
        "storage-endpoint",
        "storage-bucket",
        "storage-region",
        "storage-access-key",
        "storage-secret-key",
    ],
)
def test_a_missing_storage_secret_fails_with_its_own_fix(
    env: pytest.MonkeyPatch, name: str
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    env.delenv(f"FACET_SECRET_{name.upper().replace('-', '_')}")
    check = _checks()[name]
    assert check["ok"] is False
    assert check["fix"] == f"facet secret set instagram {name}"


def test_the_storage_checks_pass_when_all_five_are_stored(env: pytest.MonkeyPatch) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    checks = _checks()
    for name in (
        "storage-endpoint",
        "storage-bucket",
        "storage-region",
        "storage-access-key",
        "storage-secret-key",
    ):
        assert checks[name]["ok"] is True


def test_an_expiry_nine_days_away_fails_and_names_the_sign_in(env: pytest.MonkeyPatch) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(9))
    expiry = _checks()["token expiry"]
    assert expiry["ok"] is False
    assert expiry["fix"] == AUTH_FIX


def test_an_expiry_eleven_days_away_passes(env: pytest.MonkeyPatch) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(11))
    assert _checks()["token expiry"]["ok"] is True


def test_a_past_expiry_fails_the_expiry_check(env: pytest.MonkeyPatch) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(-1))
    expiry = _checks()["token expiry"]
    assert expiry["ok"] is False
    assert expiry["fix"] == AUTH_FIX


def test_an_unparseable_expiry_fails_the_expiry_check(env: pytest.MonkeyPatch) -> None:
    _store(env, access_token=TOKEN, token_expires_at="2027-01-02 03:04:05")
    expiry = _checks()["token expiry"]
    assert expiry["ok"] is False
    assert expiry["fix"] == AUTH_FIX
    assert "not a timestamp" in expiry["detail"]


def test_the_doctor_never_prints_the_token(env: pytest.MonkeyPatch) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    assert TOKEN not in json.dumps(RUNNER.doctor(Request("quick")))


def test_the_full_doctor_passes_for_a_business_account(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    graph.route(
        "GET",
        "/v27.0/me",
        {"user_id": "17", "username": "facetlab", "account_type": "BUSINESS"},
    )
    account = _checks("full")["account"]
    assert account["ok"] is True
    assert account["detail"] == "signed in as @facetlab (BUSINESS)"
    (seen,) = graph.seen("/v27.0/me")
    assert seen["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_the_full_doctor_passes_for_a_creator_account(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    graph.route(
        "GET",
        "/v27.0/me",
        {"user_id": "18", "username": "maker", "account_type": "MEDIA_CREATOR"},
    )
    assert _checks("full")["account"]["detail"] == "signed in as @maker (MEDIA_CREATOR)"


def test_a_personal_account_fails_with_the_professional_account_text(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    graph.route("GET", "/v27.0/me", {"user_id": "19", "username": "me", "account_type": "PERSONAL"})
    account = _checks("full")["account"]
    assert account["ok"] is False
    assert (
        "Instagram publishing needs a professional (business or creator) account"
        in (account["detail"])
    )


def test_a_refused_account_read_fails_the_full_check_without_the_token(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    graph.route("GET", "/v27.0/me", meta_error(f"bad {TOKEN}", code=190), 401)
    account = _checks("full")["account"]
    assert account["ok"] is False
    assert account["fix"] == AUTH_FIX
    assert TOKEN not in account["detail"]


def test_the_full_check_without_a_token_names_the_secret(env: pytest.MonkeyPatch) -> None:
    account = _checks("full")["account"]
    assert account["ok"] is False
    assert account["fix"] == ACCESS_FIX


def test_the_auth_renews_the_token_and_returns_the_new_expiry(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    graph.route(
        "GET",
        "/v27.0/refresh_access_token",
        {"access_token": "IGQ-renewed", "expires_in": 5184000},
    )
    result = RUNNER.auth(Request())
    assert set(result) == {"secrets"}
    secrets = result["secrets"]
    assert secrets["access-token"] == "IGQ-renewed"
    assert datetime.strptime(secrets["token-expires-at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=UTC
    ) > datetime.now(UTC) + timedelta(days=59)
    (seen,) = graph.seen("/v27.0/refresh_access_token")
    assert seen["query"]["access_token"] == TOKEN


def test_the_auth_without_a_stored_token_names_the_dashboard(env: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError) as caught:
        RUNNER.auth(Request())
    text = str(caught.value)
    assert "Generate access tokens" in text
    assert ACCESS_FIX in text


def test_a_refused_renewal_keeps_the_stored_token_and_names_a_fresh_one(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    graph.route("GET", "/v27.0/refresh_access_token", meta_error("Expired", code=190), 400)
    with pytest.raises(ValueError) as caught:
        RUNNER.auth(Request())
    text = str(caught.value)
    assert "Instagram error 190: Expired" in text
    assert "generate a fresh token in the App Dashboard" in text
    assert ACCESS_FIX in text
    assert TOKEN not in text


def test_an_incomplete_renewal_names_the_fresh_token_hint(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    graph.route("GET", "/v27.0/refresh_access_token", {"expires_in": 60})
    with pytest.raises(ValueError) as caught:
        RUNNER.auth(Request())
    assert str(caught.value).startswith("the refresh answer is incomplete; ")
    assert "generate a fresh token in the App Dashboard" in str(caught.value)


def test_a_network_failure_during_the_renewal_is_not_rewritten(
    env: pytest.MonkeyPatch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    monkeypatch.setattr(CLIENT, "API_BASE", "http://127.0.0.1:9")
    with pytest.raises(RuntimeError, match="^Instagram request failed: connection$"):
        RUNNER.auth(Request())


@pytest.mark.parametrize("verb", ["preview"])
def test_the_posting_verbs_refuse_until_the_posting_release(verb: str) -> None:
    with pytest.raises(ValueError) as caught:
        RUNNER.runner.verbs[verb](Request())
    assert str(caught.value) == "instagram posting is not available in this version"


def test_verify_of_an_unknown_receipt_answers_unknown_with_its_one_media_entry() -> None:
    request = Request()
    request.post = {"state": "unknown", "posts": [{"id": "17", "url": "https://x"}]}
    assert RUNNER.runner.verbs["verify"](request) == {
        "state": "unknown",
        "media": [{"file": "17", "alt": None}],
    }


def test_verify_never_counts_the_request_sources_for_its_media() -> None:
    request = Request()
    request.post = {"state": "unknown", "posts": [{"id": "17", "url": "https://x"}]}
    request.sources = [{"id": "sha256:a"}, {"id": "sha256:a"}, {"id": "sha256:b"}]
    assert RUNNER.runner.verbs["verify"](request)["media"] == [{"file": "17", "alt": None}]


def test_verify_refuses_a_receipt_that_names_no_post() -> None:
    request = Request()
    request.post = {"state": "published", "posts": []}
    with pytest.raises(ValueError, match="the receipt names no posts"):
        RUNNER.runner.verbs["verify"](request)


def test_the_runner_declares_the_auth_doctor_and_posting_verbs() -> None:
    assert set(RUNNER.runner.verbs) == {"auth", "doctor", "dry-run", "run", "verify", "preview"}


@pytest.mark.parametrize("name", ["client-id", "client-secret"])
def test_a_stored_client_secret_passes_its_check(env: pytest.MonkeyPatch, name: str) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30), **{name: "STORED-1"})
    check = _checks()[name]
    assert check["ok"] is True
    assert check["detail"] == f"{name} is stored"
    assert check["fix"] == ""


@pytest.mark.parametrize("name", ["client-id", "client-secret"])
def test_a_missing_client_secret_is_a_warning_while_a_token_is_stored(
    env: pytest.MonkeyPatch, name: str
) -> None:
    _store(env, access_token=TOKEN, token_expires_at=_future(30))
    check = _checks()[name]
    assert check["ok"] is True
    assert "optional" in check["detail"]
    assert "renewal does not need it" in check["detail"]
    assert check["fix"] == ""


@pytest.mark.parametrize("name", ["client-id", "client-secret"])
def test_a_missing_client_secret_fails_without_a_token_and_names_the_sign_in(
    env: pytest.MonkeyPatch, name: str
) -> None:
    check = _checks()[name]
    assert check["ok"] is False
    assert check["fix"] == AUTH_FIX


STORAGE_CHECKS = (
    "storage-endpoint",
    "storage-bucket",
    "storage-region",
    "storage-access-key",
    "storage-secret-key",
)
UNIFIED_STORAGE_OPTIONAL = "optional, needed for images, covers and old-method accounts"


def _unified_video_only(env: pytest.MonkeyPatch) -> None:
    """A unified token with no storage secret: the account publishes video only."""
    env.setenv("FACET_SECRET_ACCESS_TOKEN", TOKEN)
    env.setenv("FACET_SECRET_SIGNIN_METHOD", "unified")


def test_a_unified_video_only_quick_doctor_passes_with_no_storage_secrets(
    env: pytest.MonkeyPatch,
) -> None:
    _unified_video_only(env)
    checks = _checks()
    for name in STORAGE_CHECKS:
        check = checks[name]
        assert check["ok"] is True
        assert UNIFIED_STORAGE_OPTIONAL in check["detail"]
        assert check["fix"] == ""


def test_a_unified_video_only_full_doctor_passes_with_no_storage_secrets(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _unified_video_only(env)
    graph.route(
        "GET",
        "/v27.0/me/assigned_instagram_accounts",
        {"data": [{"id": "17", "username": "facetlab"}]},
    )
    checks = _checks("full")
    for name in STORAGE_CHECKS:
        assert checks[name]["ok"] is True
    assert checks["account"]["ok"] is True
