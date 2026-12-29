"""The instagram browser sign-in with the person's own Meta app.

Stdlib only: the authorize address, the loopback listener the other
packages use, the paste fallback for any other redirect URI, and the two
exchanges that turn the code into the 60-day token facet stores. The
loopback listener answers the browser with the same completed/denied page
the other packages show. The code, the short-lived token and the app
secret never reach an error text: every exchange failure is re-scrubbed
over all three before it leaves.

Requires: stdlib
"""

from __future__ import annotations

import html
import http.server
import secrets
import threading
import time
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime

try:
    from facet_lib.oauth_page import render as _render_oauth_page
except ImportError:  # pragma: no cover - standalone test fallback
    try:
        from lib.oauth_page import render as _render_oauth_page
    except ImportError:

        def _render_oauth_page(ok: bool, provider: str, detail: str = "") -> bytes:
            msg = f"{provider} signed in; return to the terminal" if ok else f"{provider}: {detail}"
            return f"<!doctype html><html><body><p>{html.escape(msg)}</p></body></html>".encode()


import instagram_client
from instagram_client import InstagramError

#: Where the browser sign-in starts.
AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
#: How long the loopback listener waits for the redirect before the paste fallback.
SIGNIN_TIMEOUT_S = 300.0
#: The hosts a redirect URI must name for the listener to bind it.
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")
#: The message a refused state carries, on the page and in the terminal.
STATE_MESSAGE = "OAuth state mismatch"
#: The message a denied grant ends with; nothing is stored then.
DENIED_MESSAGE = "you denied the request: nothing was stored"


class Clock:
    """The time the sign-in reads: the real clock, or a fake in the tests."""

    def now(self) -> datetime:
        """The current UTC moment, for the stored expiry."""
        return datetime.now(UTC)

    def monotonic(self) -> float:
        """The steady clock the listener's deadline reads."""
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        """Pause between listener polls."""
        time.sleep(seconds)


#: The real clock the sign-in uses unless a test injects one.
SYSTEM_CLOCK = Clock()


class _NoRedirectError(Exception):
    """No redirect arrived before the deadline: the caller falls back to paste."""


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    """The browser address that starts the sign-in with the person's own app."""
    query = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": ",".join(instagram_client.SCOPES),
            "state": state,
        }
    )
    return f"{AUTHORIZE_URL}?{query}"


def _code_from_query(query: dict[str, list[str]], state: str) -> str:
    """The code in one redirect query, or the refusal the query carries."""
    if query.get("state", [""])[0] != state:
        raise ValueError(STATE_MESSAGE)
    error = query.get("error", [""])[0]
    found = query.get("code", [""])[0]
    if error == "access_denied":
        raise ValueError(DENIED_MESSAGE)
    if error or not found:
        detail = query.get("error_description", [""])[0] or error
        raise ValueError(detail or "no authorization code returned")
    return found


def parse_redirect(address: str, state: str) -> str:
    """The code in the pasted address the browser ended on, ``#_`` stripped."""
    text = address.strip()
    if text.endswith("#_"):
        text = text[:-2]
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(text).query)
    return _code_from_query(query, state)


def _is_loopback(redirect_uri: str) -> bool:
    """Whether the listener can bind the redirect URI: http to this machine."""
    try:
        parsed = urllib.parse.urlparse(redirect_uri)
    except ValueError:
        return False
    return parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS


def _print_address(address: str) -> None:
    """Show the sign-in address on the terminal, whole and copyable."""
    print(f"open this address and sign in:\n{address}")


def _send_html(handler: http.server.BaseHTTPRequestHandler, status: int, body: bytes) -> None:
    """Send an HTML response with Content-Type and Content-Length."""
    handler.send_response(status)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def listen(
    redirect_uri: str,
    state: str,
    clock: Clock = SYSTEM_CLOCK,
    timeout_s: float = SIGNIN_TIMEOUT_S,
) -> str:
    """Wait on the loopback redirect URI for the code; refuse or time out loudly.

    A refused grant or a mismatched state raises ``ValueError``; a bind
    failure raises ``OSError`` and a silent browser raises ``_NoRedirectError``,
    and both fall back to paste in :func:`authorize`.
    """
    parsed = urllib.parse.urlparse(redirect_uri)
    expected_path = parsed.path.removesuffix("/")
    code_holder: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            req_url = urllib.parse.urlparse(self.path)
            if req_url.path.removesuffix("/") != expected_path:
                self.send_response(404)
                self.end_headers()
                return
            query = urllib.parse.parse_qs(req_url.query)
            try:
                code_holder["code"] = _code_from_query(query, state)
            except ValueError as exc:
                code_holder["error"] = str(exc)
                _send_html(self, 400, _render_oauth_page(False, "Instagram", str(exc)))
            else:
                _send_html(self, 200, _render_oauth_page(True, "Instagram"))

        def log_message(self, *args: object) -> None:
            return

    server = http.server.HTTPServer((parsed.hostname or "127.0.0.1", parsed.port or 80), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    deadline = clock.monotonic() + timeout_s
    while "code" not in code_holder and "error" not in code_holder and clock.monotonic() < deadline:
        clock.sleep(0.2)
    server.server_close()
    if code_holder.get("error"):
        raise ValueError(code_holder["error"])
    code = code_holder.get("code")
    if not code:
        raise _NoRedirectError("no redirect arrived before the sign-in timed out")
    return code


def authorize(
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    announce: Callable[[str], None] = _print_address,
    read_paste: Callable[[str], str] = input,
    clock: Clock = SYSTEM_CLOCK,
    timeout_s: float = SIGNIN_TIMEOUT_S,
) -> dict[str, str]:
    """Run the browser sign-in and answer the secrets map facet stores."""
    state = secrets.token_urlsafe(16)
    announce(authorize_url(client_id, redirect_uri, state))
    code: str | None = None
    if _is_loopback(redirect_uri):
        try:
            code = listen(redirect_uri, state, clock, timeout_s)
        except (OSError, _NoRedirectError):
            code = None
    if code is None:
        address = read_paste("paste the full address the browser ended on:\n")
        code = parse_redirect(address, state)
    known = (client_secret, code)
    try:
        short_token = instagram_client.short_lived(client_id, client_secret, code, redirect_uri)
    except (InstagramError, ValueError, RuntimeError) as exc:
        raise ValueError(instagram_client.scrub_all(str(exc), known)) from exc
    try:
        renewal = instagram_client.long_lived(client_secret, short_token, clock.now())
    except (InstagramError, ValueError, RuntimeError) as exc:
        raise ValueError(instagram_client.scrub_all(str(exc), (*known, short_token))) from exc
    return {"access-token": renewal.access_token, "token-expires-at": renewal.expires_at}
