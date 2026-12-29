"""The instagram browser sign-in: loopback, paste, refusals, exchanges and masking."""

from __future__ import annotations

import importlib.util
import io
import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"

CLIENT_ID = "INSTAGRAM-APP-ID-1"
CLIENT_SECRET = "INSTAGRAM-APP-SECRET-1"
CODE = "SIGNIN-CODE-1"
SHORT_TOKEN = "SHORT-LIVED-TOKEN-1"
LONG_TOKEN = "IGQ-LONG-LIVED-TOKEN-1"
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


class _StuckClock(SIGNIN.Clock):
    """A clock that advances one second per read, at a fixed moment."""

    def __init__(self) -> None:
        self._tick = 0.0

    def monotonic(self) -> float:
        self._tick += 1.0
        return 1e9 + self._tick

    def now(self) -> datetime:
        return NOW

    def sleep(self, seconds: float) -> None:
        return None


def _no_paste(prompt: str) -> str:
    raise AssertionError("the sign-in must not ask for a paste")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _state_of(url: str) -> str:
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return str(query["state"][0])


def _drive_browser(url: str, suffix: str) -> None:
    """Play the browser: hit the announced redirect URI until the listener answers."""
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    target = str(query["redirect_uri"][0]) + suffix.replace("STATE", query["state"][0])
    for _ in range(200):
        try:
            with urllib.request.urlopen(target, timeout=5):
                return
        except urllib.error.HTTPError:
            return
        except OSError:
            time.sleep(0.05)


def _announce_driving(announced: list[str], suffix: str):  # type: ignore[no-untyped-def]
    def announce(url: str) -> None:
        announced.append(url)
        thread = threading.Thread(target=_drive_browser, args=(url, suffix), daemon=True)
        thread.start()

    return announce


def _stub_exchanges(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]) -> None:
    """The fake Meta: the code becomes the short token, then the 60-day one."""

    def fake_short(client_id: str, secret: str, code: str, redirect: str) -> str:
        seen["short"] = (client_id, secret, code, redirect)
        return SHORT_TOKEN

    def fake_long(secret: str, short: str, now: datetime) -> Any:
        seen["long"] = (secret, short, now)
        return CLIENT.Renewal(LONG_TOKEN, "2030-07-03T03:02:01Z")

    monkeypatch.setattr(CLIENT, "short_lived", fake_short)
    monkeypatch.setattr(CLIENT, "long_lived", fake_long)


def test_loopback_signin_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_exchanges(monkeypatch, seen)
    announced: list[str] = []
    announce = _announce_driving(announced, "?code=AUTH-CODE-1&state=STATE")
    redirect = f"http://127.0.0.1:{_free_port()}/callback/"
    result = SIGNIN.authorize(
        CLIENT_ID, CLIENT_SECRET, redirect, announce=announce, read_paste=_no_paste
    )
    assert result == {"access-token": LONG_TOKEN, "token-expires-at": "2030-07-03T03:02:01Z"}
    assert seen["short"] == (CLIENT_ID, CLIENT_SECRET, "AUTH-CODE-1", redirect)
    assert seen["long"] == (CLIENT_SECRET, SHORT_TOKEN, seen["long"][2])
    (address,) = announced
    assert CLIENT_SECRET not in address
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query)
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["instagram_business_basic,instagram_business_content_publish"]
    assert query["redirect_uri"] == [redirect]


def test_loopback_denied_grant_fails_without_calling_the_exchange(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    _stub_exchanges(monkeypatch, seen)
    announced: list[str] = []
    announce = _announce_driving(announced, "?error=access_denied&state=STATE")
    redirect = f"http://127.0.0.1:{_free_port()}/callback/"
    with pytest.raises(ValueError, match="you denied the request"):
        SIGNIN.authorize(
            CLIENT_ID, CLIENT_SECRET, redirect, announce=announce, read_paste=_no_paste
        )
    assert seen == {}


def test_paste_path_strips_the_hash_suffix(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_exchanges(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        assert "paste" in prompt
        return f"https://example.com/cb?code=PASTE-CODE-1&state={_state_of(announced[0])}#_"

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        "https://example.com/cb",
        announce=announced.append,
        read_paste=read_paste,
    )
    assert result["access-token"] == LONG_TOKEN
    assert seen["short"][2] == "PASTE-CODE-1"


def test_paste_path_with_a_state_mismatch_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_exchanges(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        return "https://example.com/cb?code=PASTE-CODE-1&state=WRONG-STATE"

    with pytest.raises(ValueError, match="state mismatch"):
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            "https://example.com/cb",
            announce=announced.append,
            read_paste=read_paste,
        )
    assert seen == {}


def test_paste_path_with_access_denied_stores_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_exchanges(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        return f"https://example.com/cb?error=access_denied&state={_state_of(announced[0])}"

    with pytest.raises(ValueError, match="you denied the request"):
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            "https://example.com/cb",
            announce=announced.append,
            read_paste=read_paste,
        )
    assert seen == {}


def test_a_port_in_use_falls_back_to_paste(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_exchanges(monkeypatch, seen)
    announced: list[str] = []
    pasted: list[str] = []
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        port = int(holder.getsockname()[1])

        def read_paste(prompt: str) -> str:
            pasted.append(prompt)
            return f"http://127.0.0.1:{port}/callback/?code=PASTE-CODE-2&state={_state_of(announced[0])}"

        result = SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            f"http://127.0.0.1:{port}/callback/",
            announce=announced.append,
            read_paste=read_paste,
        )
    assert result["access-token"] == LONG_TOKEN
    assert seen["short"][2] == "PASTE-CODE-2"
    assert len(pasted) == 1


def test_a_silent_browser_falls_back_to_paste(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _stub_exchanges(monkeypatch, seen)
    announced: list[str] = []

    def read_paste(prompt: str) -> str:
        return f"http://127.0.0.1:8080/callback/?code=PASTE-CODE-3&state={_state_of(announced[0])}"

    result = SIGNIN.authorize(
        CLIENT_ID,
        CLIENT_SECRET,
        "http://127.0.0.1:8080/callback/",
        announce=announced.append,
        read_paste=read_paste,
        clock=_StuckClock(),
        timeout_s=300.0,
    )
    assert result["access-token"] == LONG_TOKEN
    assert seen["short"][2] == "PASTE-CODE-3"


def test_authorize_masks_a_raw_code_exchange_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    announced: list[str] = []

    def fake_short(client_id: str, secret: str, code: str, redirect: str) -> str:
        raise CLIENT.InstagramError(400, 1, None, f"refused {code} with {secret}")

    monkeypatch.setattr(CLIENT, "short_lived", fake_short)

    def read_paste(prompt: str) -> str:
        return f"https://example.com/cb?code={CODE}&state={_state_of(announced[0])}"

    with pytest.raises(ValueError) as caught:
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            "https://example.com/cb",
            announce=announced.append,
            read_paste=read_paste,
        )
    text = str(caught.value)
    assert "***" in text
    assert CODE not in text
    assert CLIENT_SECRET not in text


def test_authorize_masks_a_raw_token_exchange_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    announced: list[str] = []
    monkeypatch.setattr(CLIENT, "short_lived", lambda *args: SHORT_TOKEN)

    def fake_long(secret: str, short: str, now: datetime) -> Any:
        raise CLIENT.InstagramError(400, 1, None, f"refused {short} with {secret}")

    monkeypatch.setattr(CLIENT, "long_lived", fake_long)

    def read_paste(prompt: str) -> str:
        return f"https://example.com/cb?code={CODE}&state={_state_of(announced[0])}"

    with pytest.raises(ValueError) as caught:
        SIGNIN.authorize(
            CLIENT_ID,
            CLIENT_SECRET,
            "https://example.com/cb",
            announce=announced.append,
            read_paste=read_paste,
        )
    text = str(caught.value)
    assert "***" in text
    assert SHORT_TOKEN not in text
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
