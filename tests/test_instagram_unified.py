"""The instagram Unified Login: the dialog URL, the wizard, the exchange and the stored method.

The fake Graph answers with the response shapes from Meta's documentation
examples for the token exchange and the assigned accounts. No request leaves
the machine.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import sys
import types
import urllib.parse
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from instagram_fakes import FakeGraph, fake_graph, meta_error

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"

CLIENT_ID = "META-APP-ID-1"
CLIENT_SECRET = "META-APP-SECRET-1"
CONFIG_ID = "CONFIGURATION-ID-1"
REDIRECT_URI = "https://owned.example/cb"
CODE = "UNIFIED-CODE-1"
TOKEN = "UNIFIED-SYSTEM-TOKEN-1"
NOW = datetime(2030, 5, 4, 3, 2, 1, tzinfo=UTC)
EXCHANGE = {"access_token": TOKEN, "token_type": "bearer", "expires_in": 5183999}
EXPECTED_EXPIRY = "2030-07-03T03:02:00Z"
ONE_ACCOUNT = {"data": [{"id": "17841400001", "username": "facetlab"}]}
TWO_ACCOUNTS = {
    "data": [
        {"id": "17841400001", "username": "first-shop"},
        {"id": "17841400002", "username": "second-shop"},
    ]
}
STORAGE_VALUES = {
    "storage_endpoint": "https://account.r2.example.com",
    "storage_bucket": "facet-staging",
    "storage_region": "auto",
    "storage_access_key": "FAKE-ACCESS-KEY-0001",
    "storage_secret_key": "FAKE-SECRET-KEY-0001",
}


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

        def verb(self, name):  # type: ignore[no-untyped-def]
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
SDK = sys.modules["facet_runner_sdk"]
Request = SDK.Request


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
        "STORAGE_ENDPOINT",
        "STORAGE_BUCKET",
        "STORAGE_REGION",
        "STORAGE_ACCESS_KEY",
        "STORAGE_SECRET_KEY",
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


def _state_of(url: str) -> str:
    return str(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0])


class _FixedClock(SIGNIN.Clock):
    def now(self) -> datetime:
        return NOW


def _authorize(
    announced: list[str],
    prompts: list[str],
    answers: list[str],
    *,
    client_secret: str = CLIENT_SECRET,
    clock: Any = None,
) -> dict[str, str]:
    """Run the unified authorize against scripted pastes, recording every prompt."""

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        return answers.pop(0)

    return SIGNIN.authorize(
        CLIENT_ID,
        client_secret,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=clock or _FixedClock(),
    )


def test_the_dialog_url_carries_every_parameter() -> None:
    url = SIGNIN.authorize_url(CLIENT_ID, CONFIG_ID, REDIRECT_URI, "STATE-1")
    assert url.startswith("https://www.facebook.com/dialog/oauth?")
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert query == {
        "client_id": [CLIENT_ID],
        "config_id": [CONFIG_ID],
        "redirect_uri": [REDIRECT_URI],
        "response_type": ["code"],
        "override_default_response_type": ["true"],
        "display": ["popup"],
        "prompt": ["login"],
        "state": ["STATE-1"],
    }


def test_the_whole_panel_login_url_is_pasted_once() -> None:
    panel_url = (
        "https://www.facebook.com/dialog/oauth?client_id=PANEL-APP&config_id=PANEL-CONFIG"
        "&redirect_uri=https%3A%2F%2Fpanel.example%2Fcb&response_type=code"
        "&override_default_response_type=true&display=popup&prompt=login&state=PANEL-STATE"
    )
    assert SIGNIN.parse_login_url(panel_url) == (
        "PANEL-APP",
        "PANEL-CONFIG",
        "https://panel.example/cb",
    )


def test_the_login_url_state_is_ignored() -> None:
    first = "https://www.facebook.com/dialog/oauth?client_id=A&config_id=B&redirect_uri=https%3A%2F%2Fx.example%2F&state=ONE"
    second = "https://www.facebook.com/dialog/oauth?client_id=A&config_id=B&redirect_uri=https%3A%2F%2Fx.example%2F&state=TWO"
    assert SIGNIN.parse_login_url(first) == SIGNIN.parse_login_url(second)


def test_the_login_url_names_a_missing_config_id() -> None:
    url = (
        "https://www.facebook.com/dialog/oauth?client_id=A&redirect_uri=https%3A%2F%2Fx.example%2F"
    )
    with pytest.raises(ValueError, match="config-id"):
        SIGNIN.parse_login_url(url)


def test_a_state_mismatch_refuses(graph: FakeGraph) -> None:
    announced: list[str] = []
    prompts: list[str] = []
    graph.route("GET", "/v27.0/oauth/access_token", EXCHANGE)
    with pytest.raises(ValueError, match="state mismatch"):
        _authorize(announced, prompts, ["https://owned.example/cb?code=X&state=WRONG"])
    assert graph.requests == []


def test_the_pasted_address_exchanges_without_a_redirect(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/oauth/access_token", EXCHANGE)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    announced: list[str] = []
    prompts: list[str] = []
    answers = ["PLACEHOLDER"]

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        if answers[0] == "PLACEHOLDER":
            answers[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return answers.pop(0)

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=_FixedClock(),
    )
    assert prompts == ["paste the full address the browser ended on:\n"]
    assert result == {
        "access-token": TOKEN,
        "signin-method": "unified",
        "token-expires-at": EXPECTED_EXPIRY,
    }
    (exchange,) = graph.seen("/v27.0/oauth/access_token")
    assert exchange["query"] == {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "code": CODE,
    }
    (assigned,) = graph.seen("/v27.0/me/assigned_instagram_accounts")
    assert assigned["query"] == {"fields": "id,username"}


def test_the_exchange_repeats_once_with_the_redirect_uri(graph: FakeGraph) -> None:
    def responder(query: dict[str, str]) -> dict[str, Any]:
        if "redirect_uri" not in query:
            return meta_error(
                "This authorization code requires a redirect_uri that matches", code=100
            )
        return dict(EXCHANGE)

    graph.respond("GET", "/v27.0/oauth/access_token", responder)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    announced: list[str] = []
    prompts: list[str] = []
    answers = ["PLACEHOLDER"]

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        if answers[0] == "PLACEHOLDER":
            answers[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return answers.pop(0)

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=_FixedClock(),
    )
    assert result["access-token"] == TOKEN
    first, second = graph.seen("/v27.0/oauth/access_token")
    assert "redirect_uri" not in first["query"]
    assert second["query"]["redirect_uri"] == REDIRECT_URI


def test_the_exchange_retries_only_once(graph: FakeGraph) -> None:
    graph.route(
        "GET",
        "/v27.0/oauth/access_token",
        meta_error("A redirect_uri is required for this code", code=100),
        400,
    )
    with pytest.raises(CLIENT.InstagramError):
        CLIENT.exchange_with_retry(CLIENT_ID, CLIENT_SECRET, CODE, REDIRECT_URI)
    first, second = graph.seen("/v27.0/oauth/access_token")
    assert "redirect_uri" not in first["query"]
    assert second["query"]["redirect_uri"] == REDIRECT_URI


def test_an_unrelated_refusal_does_not_retry(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/oauth/access_token", meta_error("Invalid code", code=100), 400)
    with pytest.raises(CLIENT.InstagramError):
        CLIENT.exchange_with_retry(CLIENT_ID, CLIENT_SECRET, CODE, REDIRECT_URI)
    assert len(graph.seen("/v27.0/oauth/access_token")) == 1


def test_one_account_connects_without_a_choice(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/oauth/access_token", EXCHANGE)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    announced: list[str] = []
    prompts: list[str] = []
    answers = ["PLACEHOLDER"]

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        if answers[0] == "PLACEHOLDER":
            answers[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return answers.pop(0)

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=_FixedClock(),
    )
    assert result["signin-method"] == "unified"
    assert len(prompts) == 1


def test_several_accounts_are_chosen_by_username_never_silently_first(
    graph: FakeGraph,
) -> None:
    graph.route("GET", "/v27.0/oauth/access_token", EXCHANGE)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", TWO_ACCOUNTS)
    announced: list[str] = []
    prompts: list[str] = []
    answers = ["PLACEHOLDER", "second-shop"]

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        if answers[0] == "PLACEHOLDER":
            answers[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return answers.pop(0)

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=_FixedClock(),
    )
    assert result["access-token"] == TOKEN
    [callback_prompt, choice_prompt] = prompts
    assert "paste" in callback_prompt
    assert "first-shop" in choice_prompt
    assert "second-shop" in choice_prompt


def test_no_assigned_account_names_the_cause(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/oauth/access_token", EXCHANGE)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", {"data": []})
    announced: list[str] = []
    prompts: list[str] = []
    answers = ["PLACEHOLDER"]

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        if answers[0] == "PLACEHOLDER":
            answers[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return answers.pop(0)

    with pytest.raises(ValueError, match="no Instagram account"):
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            REDIRECT_URI,
            CONFIG_ID,
            announce=announced.append,
            read_paste=read_paste,
            clock=_FixedClock(),
        )


def test_a_token_without_an_expiry_stores_no_expiry(graph: FakeGraph) -> None:
    graph.route("GET", "/v27.0/oauth/access_token", {"access_token": TOKEN, "token_type": "bearer"})
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    announced: list[str] = []
    prompts: list[str] = []
    answers = ["PLACEHOLDER"]

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        if answers[0] == "PLACEHOLDER":
            answers[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return answers.pop(0)

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=_FixedClock(),
    )
    assert result == {"access-token": TOKEN, "signin-method": "unified"}


def test_the_wizard_takes_the_triple_from_one_pasted_url(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, client_secret=CLIENT_SECRET)
    graph.route("GET", "/v27.0/oauth/access_token", EXCHANGE)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    announced = SDK.announced
    announced.clear()
    panel_url = (
        "https://www.facebook.com/dialog/oauth?client_id=PANEL-APP&config_id=PANEL-CONFIG"
        f"&redirect_uri={urllib.parse.quote(REDIRECT_URI, safe='')}"
        "&response_type=code&override_default_response_type=true&display=popup&prompt=login"
    )
    pasted = [panel_url]

    def fake_input(prompt: str) -> str:
        if "login URL" in prompt:
            return pasted.pop(0)
        return f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"

    env.setattr("builtins.input", fake_input)
    result = RUNNER.auth(Request())
    assert result["secrets"]["access-token"] == TOKEN
    assert result["secrets"]["signin-method"] == "unified"
    expiry = datetime.strptime(result["secrets"]["token-expires-at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=UTC
    )
    assert expiry > datetime.now(UTC) + timedelta(seconds=5183999 - 60)
    (exchange,) = graph.seen("/v27.0/oauth/access_token")
    assert exchange["query"]["client_id"] == "PANEL-APP"


def test_the_wizard_accepts_the_three_values_typed_separately(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, client_secret=CLIENT_SECRET)
    graph.route("GET", "/v27.0/oauth/access_token", EXCHANGE)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    announced = SDK.announced
    announced.clear()
    script = iter(["", CLIENT_ID, CONFIG_ID, REDIRECT_URI])

    def fake_input(prompt: str) -> str:
        if "login URL" in prompt or prompt in ("client-id:\n", "config-id:\n", "redirect-uri:\n"):
            return next(script)
        return f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"

    env.setattr("builtins.input", fake_input)
    result = RUNNER.auth(Request())
    assert result["secrets"]["access-token"] == TOKEN
    assert result["secrets"]["signin-method"] == "unified"


def test_the_redirect_uri_must_be_https(env: pytest.MonkeyPatch) -> None:
    _store(
        env,
        client_secret=CLIENT_SECRET,
        client_id=CLIENT_ID,
        config_id=CONFIG_ID,
        redirect_uri="http://127.0.0.1:8080/callback/",
    )
    with pytest.raises(ValueError, match="https"):
        RUNNER.auth(Request())


def test_a_hand_made_token_is_validated_not_refreshed(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN)
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    result = RUNNER.auth(Request())
    assert result == {"secrets": {"access-token": TOKEN, "signin-method": "unified"}}
    assert graph.seen("/v27.0/refresh_access_token") == []


def test_a_stored_unified_token_validates_on_sign_in(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, signin_method="unified")
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    result = RUNNER.auth(Request())
    assert result == {"secrets": {"access-token": TOKEN, "signin-method": "unified"}}


def test_a_stored_unified_token_keeps_its_expiry_on_sign_in(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(
        env,
        access_token=TOKEN,
        signin_method="unified",
        token_expires_at="2030-07-03T03:02:00Z",
    )
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    result = RUNNER.auth(Request())
    assert result == {
        "secrets": {
            "access-token": TOKEN,
            "signin-method": "unified",
            "token-expires-at": "2030-07-03T03:02:00Z",
        }
    }


def test_an_old_method_connection_renews_unchanged(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token="IGQ-old-token", token_expires_at="2030-06-01T00:00:00Z")
    graph.route(
        "GET",
        "/v27.0/refresh_access_token",
        {"access_token": "IGQ-renewed", "expires_in": 5184000},
    )
    result = RUNNER.auth(Request())
    assert result["secrets"]["access-token"] == "IGQ-renewed"
    assert "token-expires-at" in result["secrets"]
    (seen,) = graph.seen("/v27.0/refresh_access_token")
    assert seen["query"] == {"grant_type": "ig_refresh_token", "access_token": "IGQ-old-token"}
    assert graph.seen("/v27.0/me/assigned_instagram_accounts") == []


def test_the_doctor_says_a_unified_token_does_not_expire(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(env, access_token=TOKEN, signin_method="unified", **STORAGE_VALUES)
    checks = {check["name"]: check for check in RUNNER.doctor(Request())["checks"]}
    expiry = checks["token-expires-at"]
    assert expiry["ok"] is True
    assert "does not expire" in expiry["detail"]


def test_the_full_doctor_reads_the_assigned_accounts(
    env: pytest.MonkeyPatch, graph: FakeGraph
) -> None:
    _store(
        env,
        access_token=TOKEN,
        signin_method="unified",
        token_expires_at="2030-07-03T03:02:00Z",
        **STORAGE_VALUES,
    )
    graph.route("GET", "/v27.0/me/assigned_instagram_accounts", ONE_ACCOUNT)
    checks = {check["name"]: check for check in RUNNER.doctor(Request("full"))["checks"]}
    assert checks["account"]["ok"] is True
    assert "@facetlab" in checks["account"]["detail"]
    assert graph.seen("/v27.0/me") == []
