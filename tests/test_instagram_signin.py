"""The instagram Unified Login sign-in: the dialog URL, paste, refusals, exchanges and masking."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"

CLIENT_ID = "META-APP-ID-1"
CLIENT_SECRET = "META-APP-SECRET-1"
CONFIG_ID = "CONFIGURATION-ID-1"
REDIRECT_URI = "https://owned.example/cb"
CODE = "SIGNIN-CODE-1"
SHORT_TOKEN = "SHORT-LIVED-TOKEN-1"
LONG_TOKEN = "IGQ-LONG-LIVED-TOKEN-1"
SYSTEM_TOKEN = "UNIFIED-SYSTEM-TOKEN-1"
NOW = datetime(2030, 5, 4, 3, 2, 1, tzinfo=UTC)


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, PACKAGE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CLIENT = _load("instagram_client")
SIGNIN = _load("instagram_signin")


class _FixedClock(SIGNIN.Clock):
    """A clock stuck at the fixed moment, for the stored expiry."""

    def now(self) -> datetime:
        return NOW


def _state_of(url: str) -> str:
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return str(query["state"][0])


def _stub_unified(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]) -> None:
    """The fake Meta: the code becomes the system token, assigned to one account."""

    def fake_exchange(client_id: str, secret: str, code: str, redirect: str) -> Any:
        seen["exchange"] = (client_id, secret, code, redirect)
        return CLIENT.UnifiedExchange(SYSTEM_TOKEN, 5183999)

    def fake_accounts(token: str) -> list[dict[str, str]]:
        seen["accounts"] = token
        return [{"id": "17841400001", "username": "facetlab"}]

    monkeypatch.setattr(CLIENT, "exchange_with_retry", fake_exchange)
    monkeypatch.setattr(CLIENT, "assigned_accounts", fake_accounts)


def _authorize(
    monkeypatch: pytest.MonkeyPatch,
    seen: dict[str, Any],
    pasted: list[str],
    prompts: list[str] | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Run the unified authorize against scripted pastes; answer the announced URL and result."""
    _stub_unified(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        if prompts is not None:
            prompts.append(prompt)
        if len(pasted) == 1 and pasted[0] == "CALLBACK":
            pasted[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return pasted.pop(0)

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=_FixedClock(),
    )
    return announced, result


def test_unified_signin_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    announced, result = _authorize(monkeypatch, seen, ["CALLBACK"])
    assert result == {
        "access-token": SYSTEM_TOKEN,
        "signin-method": "unified",
        "token-expires-at": (NOW + timedelta(seconds=5183999)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    assert seen["exchange"] == (CLIENT_ID, CLIENT_SECRET, CODE, REDIRECT_URI)
    assert seen["accounts"] == SYSTEM_TOKEN
    (address,) = announced
    assert CLIENT_SECRET not in address
    assert address.startswith("https://www.facebook.com/dialog/oauth?")
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query)
    assert query == {
        "client_id": [CLIENT_ID],
        "config_id": [CONFIG_ID],
        "redirect_uri": [REDIRECT_URI],
        "response_type": ["code"],
        "override_default_response_type": ["true"],
        "display": ["popup"],
        "prompt": ["login"],
        "state": [query["state"][0]],
    }


def test_a_non_https_redirect_uri_refuses_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    announced: list[str] = []
    with pytest.raises(ValueError, match="https"):
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            "http://127.0.0.1:8080/callback/",
            CONFIG_ID,
            announce=announced.append,
            read_paste=lambda prompt: "unused",
        )
    assert announced == []


def test_denied_grant_fails_without_calling_the_exchange(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    _stub_unified(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        return f"{REDIRECT_URI}?error=access_denied&state={_state_of(announced[0])}"

    with pytest.raises(ValueError, match="you denied the request"):
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            REDIRECT_URI,
            CONFIG_ID,
            announce=announced.append,
            read_paste=read_paste,
        )
    assert seen == {}


def test_paste_path_strips_the_hash_suffix(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_unified(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        assert "paste" in prompt
        return f"{REDIRECT_URI}?code=PASTE-CODE-1&state={_state_of(announced[0])}#_"

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
    )
    assert result["access-token"] == SYSTEM_TOKEN
    assert seen["exchange"][2] == "PASTE-CODE-1"


def test_paste_path_with_a_state_mismatch_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_unified(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        return f"{REDIRECT_URI}?code=PASTE-CODE-1&state=WRONG-STATE"

    with pytest.raises(ValueError, match="state mismatch"):
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            REDIRECT_URI,
            CONFIG_ID,
            announce=announced.append,
            read_paste=read_paste,
        )
    assert seen == {}


def test_several_accounts_pick_by_username(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_exchange(client_id: str, secret: str, code: str, redirect: str) -> Any:
        return CLIENT.UnifiedExchange(SYSTEM_TOKEN, None)

    def fake_accounts(token: str) -> list[dict[str, str]]:
        return [
            {"id": "1", "username": "first-shop"},
            {"id": "2", "username": "second-shop"},
        ]

    monkeypatch.setattr(CLIENT, "exchange_with_retry", fake_exchange)
    monkeypatch.setattr(CLIENT, "assigned_accounts", fake_accounts)
    announced: list[str] = []
    prompts: list[str] = []
    pasted = ["CALLBACK", "second-shop"]

    def read_paste(prompt: str) -> str:
        prompts.append(prompt)
        if pasted[0] == "CALLBACK":
            pasted[0] = f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"
        return pasted.pop(0)

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        REDIRECT_URI,
        CONFIG_ID,
        announce=announced.append,
        read_paste=read_paste,
        clock=_FixedClock(),
    )
    assert result == {"access-token": SYSTEM_TOKEN, "signin-method": "unified"}
    [callback_prompt, choice_prompt] = prompts
    assert "paste" in callback_prompt
    assert "first-shop" in choice_prompt
    assert "second-shop" in choice_prompt


def test_authorize_masks_a_raw_code_exchange_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    announced: list[str] = []

    def fake_exchange(client_id: str, secret: str, code: str, redirect: str) -> Any:
        raise CLIENT.InstagramError(400, 1, None, f"refused {code} with {secret}")

    monkeypatch.setattr(CLIENT, "exchange_with_retry", fake_exchange)

    def read_paste(prompt: str) -> str:
        return f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"

    with pytest.raises(ValueError) as caught:
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            REDIRECT_URI,
            CONFIG_ID,
            announce=announced.append,
            read_paste=read_paste,
        )
    text = str(caught.value)
    assert "***" in text
    assert CODE not in text
    assert CLIENT_SECRET not in text


def test_authorize_masks_a_raw_assigned_accounts_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    announced: list[str] = []

    def fake_exchange(client_id: str, secret: str, code: str, redirect: str) -> Any:
        return CLIENT.UnifiedExchange(SYSTEM_TOKEN, None)

    def fake_accounts(token: str) -> list[dict[str, str]]:
        raise CLIENT.InstagramError(400, 1, None, f"refused {token}")

    monkeypatch.setattr(CLIENT, "exchange_with_retry", fake_exchange)
    monkeypatch.setattr(CLIENT, "assigned_accounts", fake_accounts)

    def read_paste(prompt: str) -> str:
        return f"{REDIRECT_URI}?code={CODE}&state={_state_of(announced[0])}"

    with pytest.raises(ValueError) as caught:
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            REDIRECT_URI,
            CONFIG_ID,
            announce=announced.append,
            read_paste=read_paste,
        )
    text = str(caught.value)
    assert "***" in text
    assert SYSTEM_TOKEN not in text
    assert CLIENT_SECRET not in text


class _Answer:
    """One canned JSON answer behind the urlopen seam."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


def _serve(monkeypatch: pytest.MonkeyPatch, answer: Any) -> list[Any]:
    """Answer every urlopen with ``answer``, or raise it when it is an exception."""
    requests: list[Any] = []

    def fake(request: Any, timeout: float | None = None) -> _Answer:
        requests.append(request)
        if isinstance(answer, BaseException):
            raise answer
        return _Answer(answer)

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return requests


def _http_error(url: str, status: int, payload: dict[str, Any]) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url, status, "refused", {}, io.BytesIO(json.dumps(payload).encode("utf-8"))
    )


def test_code_exchange_posts_the_form_meta_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _serve(monkeypatch, {"access_token": SHORT_TOKEN})
    assert CLIENT.short_lived(CLIENT_ID, CLIENT_SECRET, "CODE-9", "http://127.0.0.1:1/cb/") == (
        SHORT_TOKEN
    )
    (request,) = requests
    assert request.get_full_url() == CLIENT.SIGNIN_HOST + CLIENT.TOKEN_PATH
    form = urllib.parse.parse_qs(request.data.decode("utf-8"))
    assert form == {
        "client_id": [CLIENT_ID],
        "client_secret": [CLIENT_SECRET],
        "grant_type": ["authorization_code"],
        "redirect_uri": ["http://127.0.0.1:1/cb/"],
        "code": ["CODE-9"],
    }


def test_code_exchange_accepts_a_data_list(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, {"data": [{"access_token": SHORT_TOKEN}]})
    assert CLIENT.short_lived(CLIENT_ID, CLIENT_SECRET, CODE, "http://127.0.0.1:1/cb/") == (
        SHORT_TOKEN
    )


def test_code_exchange_masks_the_code_and_the_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {"error": {"message": f"bad {CODE} for {CLIENT_SECRET}", "type": "OAuth", "code": 1}}
    _serve(monkeypatch, _http_error(CLIENT.SIGNIN_HOST, 400, body))
    with pytest.raises(CLIENT.InstagramError) as caught:
        CLIENT.short_lived(CLIENT_ID, CLIENT_SECRET, CODE, "http://127.0.0.1:1/cb/")
    text = str(caught.value)
    assert "***" in text
    assert CODE not in text
    assert CLIENT_SECRET not in text


def test_code_exchange_refuses_an_answer_without_a_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve(monkeypatch, {"access_token": ""})
    with pytest.raises(ValueError, match="holds no access token"):
        CLIENT.short_lived(CLIENT_ID, CLIENT_SECRET, CODE, "http://127.0.0.1:1/cb/")


def test_token_exchange_uses_the_unversioned_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _serve(monkeypatch, {"access_token": LONG_TOKEN, "expires_in": 5184000})
    renewal = CLIENT.long_lived(CLIENT_SECRET, SHORT_TOKEN, NOW)
    assert renewal == CLIENT.Renewal(LONG_TOKEN, "2030-07-03T03:02:01Z")
    (request,) = requests
    url = str(request.get_full_url())
    assert url.startswith(CLIENT.EXCHANGE_URL + "?")
    assert "/v27.0" not in url
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(url).query) == {
        "grant_type": ["ig_exchange_token"],
        "client_secret": [CLIENT_SECRET],
        "access_token": [SHORT_TOKEN],
    }


def test_token_exchange_masks_the_short_token_and_the_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = {
        "error": {
            "message": f"bad {SHORT_TOKEN} for {CLIENT_SECRET}",
            "type": "OAuth",
            "code": 190,
        }
    }
    _serve(monkeypatch, _http_error(CLIENT.EXCHANGE_URL, 400, body))
    with pytest.raises(CLIENT.InstagramError) as caught:
        CLIENT.long_lived(CLIENT_SECRET, SHORT_TOKEN, NOW)
    text = str(caught.value)
    assert "***" in text
    assert SHORT_TOKEN not in text
    assert CLIENT_SECRET not in text


def test_token_exchange_refuses_an_envelope_error_on_a_200_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = {"error": {"message": f"stale {SHORT_TOKEN}", "type": "OAuth", "code": 190}}
    _serve(monkeypatch, body)
    with pytest.raises(CLIENT.InstagramError) as caught:
        CLIENT.long_lived(CLIENT_SECRET, SHORT_TOKEN, NOW)
    assert SHORT_TOKEN not in str(caught.value)


def test_token_exchange_refuses_an_incomplete_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, {"access_token": LONG_TOKEN})
    with pytest.raises(ValueError, match="exchange answer is incomplete"):
        CLIENT.long_lived(CLIENT_SECRET, SHORT_TOKEN, NOW)


def test_signin_calls_keep_the_package_timeouts_and_error_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = _serve(monkeypatch, {"access_token": LONG_TOKEN, "expires_in": 60})
    CLIENT.long_lived(CLIENT_SECRET, SHORT_TOKEN, NOW)
    assert requests != []
    _serve(monkeypatch, urllib.error.URLError(TimeoutError("slow")))
    with pytest.raises(RuntimeError, match="^Instagram request failed: timeout$"):
        CLIENT.short_lived(CLIENT_ID, CLIENT_SECRET, CODE, "http://127.0.0.1:1/cb/")
