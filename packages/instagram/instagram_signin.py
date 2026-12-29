"""The instagram browser sign-in with the person's own Meta app through Unified Login.

Stdlib only: the authorize address (Facebook Login for Business with an
Instagram configuration), the paste of the address the browser ends on, the
code exchange that turns the code into the system-user token, and the
assigned-accounts read that confirms which Instagram account the login
reaches. The sign-in is paste-only: the redirect URI is an https address the
person owns, so no listener can bind it. The code, the token and the app
secret never reach an error text: every exchange failure is re-scrubbed over
all three before it leaves.

Requires: stdlib
"""

from __future__ import annotations

import secrets
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import instagram_client
from instagram_client import InstagramError

#: Where the browser sign-in starts: the Facebook dialog with an Instagram configuration.
AUTHORIZE_URL = "https://www.facebook.com/dialog/oauth"
#: The message a refused state carries, in the terminal.
STATE_MESSAGE = "OAuth state mismatch"
#: The message a denied grant ends with; nothing is stored then.
DENIED_MESSAGE = "you denied the request: nothing was stored"
#: The stored sign-in method a unified connection carries; old connections have none.
SIGNIN_METHOD = "unified"


class Clock:
    """The time the sign-in reads: the real clock, or a fake in the tests."""

    def now(self) -> datetime:
        """The current UTC moment, for the stored expiry."""
        return datetime.now(UTC)


#: The real clock the sign-in uses unless a test injects one.
SYSTEM_CLOCK = Clock()


def authorize_url(client_id: str, config_id: str, redirect_uri: str, state: str) -> str:
    """The browser address that starts the sign-in with the person's own app.

    The eight parameters are the ones the real panel's login URL carries: the
    Meta App ID, the configuration ID, the redirect URI, ``response_type=code``
    with the default response type overridden, the popup display, the login
    prompt, and facet's own state.
    """
    query = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "config_id": config_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "override_default_response_type": "true",
            "display": "popup",
            "prompt": "login",
            "state": state,
        }
    )
    return f"{AUTHORIZE_URL}?{query}"


def parse_login_url(url: str) -> tuple[str, str, str]:
    """The ``(client_id, config_id, redirect_uri)`` triple a pasted panel login URL carries.

    The person pastes the panel's whole login URL once instead of typing the
    three values separately. A ``state`` the URL carries is ignored: facet
    generates and verifies its own when the address comes back.
    """
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url.strip()).query)
    values = {
        name: query.get(name, [""])[0].strip()
        for name in ("client_id", "config_id", "redirect_uri")
    }
    missing = [name.replace("_", "-") for name, value in values.items() if not value]
    if missing:
        raise ValueError(f"the pasted login URL names no {' or '.join(missing)}")
    return (values["client_id"], values["config_id"], values["redirect_uri"])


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


def _print_address(address: str) -> None:
    """Show the sign-in address on the terminal, whole and copyable."""
    print(f"open this address and sign in:\n{address}")


def _redirect_is_https(redirect_uri: str) -> bool:
    """Whether the redirect URI is an https address the person owns."""
    try:
        return urllib.parse.urlparse(redirect_uri).scheme == "https"
    except ValueError:
        return False


def _choose_account(accounts: list[dict[str, str]], read_paste: Callable[[str], str]) -> str:
    """The username the person connects: the only one, or their pick, never the first by silence."""
    if not accounts:
        raise ValueError(
            "Meta reports no Instagram account for this login: add the account to the app "
            "(Instagram > API setup with Unified login), accept the invitation from the "
            "Instagram account with the Instagram Tester role, then run facet auth login "
            "instagram again"
        )
    if len(accounts) == 1:
        return accounts[0]["username"]
    names = [account["username"] for account in accounts]
    listing = "\n".join(f"- @{name}" for name in names)
    answer = (
        read_paste(
            "several Instagram accounts share this login; type the username to connect:\n"
            f"{listing}\nusername:\n"
        )
        .strip()
        .removeprefix("@")
    )
    if answer in names:
        return answer
    raise ValueError(f"no account named {answer}: choose one of {', '.join(names)}")


def authorize(
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    config_id: str,
    announce: Callable[[str], None] = _print_address,
    read_paste: Callable[[str], str] = input,
    clock: Clock = SYSTEM_CLOCK,
) -> dict[str, str]:
    """Run the unified browser sign-in and answer the secrets map facet stores."""
    if not _redirect_is_https(redirect_uri):
        actual = redirect_uri or "nothing stored"
        raise ValueError(
            f"redirect-uri must be an https address you own, not {actual}: register it in the app "
            "(Instagram > API setup with Unified login), store it with "
            "facet secret set instagram redirect-uri, and run facet auth login instagram again"
        )
    state = secrets.token_urlsafe(16)
    announce(authorize_url(client_id, config_id, redirect_uri, state))
    address = read_paste("paste the full address the browser ended on:\n")
    code = parse_redirect(address, state)
    known = (client_secret, code)
    try:
        exchange = instagram_client.exchange_with_retry(
            client_id, client_secret, code, redirect_uri
        )
    except (InstagramError, ValueError, RuntimeError) as exc:
        raise ValueError(instagram_client.scrub_all(str(exc), known)) from exc
    token = exchange.access_token
    try:
        accounts = instagram_client.assigned_accounts(token)
    except (InstagramError, ValueError, RuntimeError) as exc:
        raise ValueError(instagram_client.scrub_all(str(exc), (*known, token))) from exc
    # The pick is the person's confirmation of which account the login reaches.
    _choose_account(accounts, read_paste)
    stored = {"access-token": token, "signin-method": SIGNIN_METHOD}
    if exchange.expires_in is not None:
        expiry = clock.now() + timedelta(seconds=exchange.expires_in)
        stored["token-expires-at"] = instagram_client.format_expiry(expiry)
    return stored
