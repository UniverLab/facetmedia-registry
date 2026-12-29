"""The instagram package's thin Instagram API client over ``urllib``.

Stdlib only: the token renewal (``refresh_access_token``), the account read
(``/me``) and the expiry format the doctor and the auth verb share, plus the
Unified Login calls (the code exchange and ``assigned_instagram_accounts``).
Every call names the endpoint it hits, sends the token as a bearer header
(the renewal passes it as its documented query parameter over HTTPS), and
returns the decoded JSON object, so a failure reads as Meta's own code and
message. The token never appears in an error text: every message is
scrubbed of the token, plain or percent-encoded.

Requires: stdlib
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

#: How long one API call may take; the endpoints answer in well under a second.
TIMEOUT_S = 30.0
#: The host every call of the unified method goes to; the fakes in the tests replace it.
API_BASE = "https://graph.facebook.com"
#: The host the old (Instagram-login) method keeps using for its refresh and reads.
LEGACY_API_BASE = "https://graph.instagram.com"
#: The host the sign-in code exchange goes to; it takes no version prefix.
SIGNIN_HOST = "https://api.instagram.com"
#: The endpoint that trades the sign-in code for a short-lived token.
TOKEN_PATH = "/oauth/access_token"
#: The unversioned endpoint that trades the short-lived token for a 60-day one.
EXCHANGE_URL = "https://graph.instagram.com/access_token"
#: The permission scopes the unified sign-in asks Meta for.
SCOPES = ("instagram_basic", "instagram_content_publish")
#: The Graph API version every path is pinned to.
API_VERSION = "v27.0"
#: The format of the expiry the auth verb stores and the doctor reads (UTC).
EXPIRY_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
#: The replacement every occurrence of the token becomes in an error text.
MASK = "***"
#: The account types Instagram publishing accepts.
PROFESSIONAL_TYPES = ("BUSINESS", "MEDIA_CREATOR")
#: The fields the account read asks for.
ME_FIELDS = "user_id,username,account_type"


class InstagramError(RuntimeError):
    """One refused Instagram call: Meta's status, code, subcode and message."""

    def __init__(self, status: int, code: int | None, subcode: int | None, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.subcode = subcode


class Renewal(NamedTuple):
    """A renewed token and its expiry, as the auth verb stores them."""

    access_token: str
    expires_at: str


class UnifiedExchange(NamedTuple):
    """A system-user token from the unified code exchange and its lifetime.

    ``expires_in`` is None when Meta reports no expiry: the token does not expire.
    """

    access_token: str
    expires_in: int | None


def legacy_base() -> str:
    """The host the old (Instagram-login) calls go to.

    In production that is ``LEGACY_API_BASE``, so connections made with the
    old method keep using it. The tests redirect the whole API surface by
    pointing ``API_BASE`` at the fake (by patching or by rewriting the line,
    as the end-to-end copy does), and the legacy calls follow that address.
    """
    if API_BASE == "https://graph.facebook.com":
        return LEGACY_API_BASE
    return API_BASE


def scrub(text: str, token: str) -> str:
    """The text with every form of the token replaced by ``***``.

    The plain token, its ``quote`` form and its ``quote_plus`` form are all
    masked, longest first, so a percent-encoded copy never survives.
    """
    if not token:
        return text
    forms = {token, urllib.parse.quote(token, safe=""), urllib.parse.quote_plus(token)}
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, MASK)
    return text


def scrub_all(text: str, values: object) -> str:
    """The text with every secret in ``values`` masked, longest first.

    The code, the short-lived token and the app secret never reach an
    error text: each is scrubbed in its plain and percent-encoded forms.
    """
    if not isinstance(values, (list, tuple, set)):
        return text
    cleaned = [value for value in values if isinstance(value, str) and value]
    for value in sorted(set(cleaned), key=len, reverse=True):
        text = scrub(text, value)
    return text


def _error_fields(body: object) -> tuple[int | None, int | None, str] | None:
    """Meta's ``error`` object as code, subcode and message, or None when absent."""
    if not isinstance(body, dict) or not isinstance(body.get("error"), dict):
        return None
    error = body["error"]
    code = error.get("code")
    subcode = error.get("error_subcode")
    message = error.get("message")
    return (
        code if isinstance(code, int) else None,
        subcode if isinstance(subcode, int) else None,
        str(message) if message else "the request was refused",
    )


def _meta_error(status: int, body: object, token: str) -> InstagramError:
    """A refusal from Meta's JSON error envelope, scrubbed of the token."""
    fields = _error_fields(body)
    code, subcode, message = fields if fields is not None else (None, None, f"HTTP {status}")
    text = scrub(f"Instagram error {code}: {message}", token)
    return InstagramError(status, code, subcode, text)


def _decode(raw: bytes) -> dict[str, Any]:
    """The JSON object of a body; anything else is a bad response."""
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise RuntimeError("Instagram request failed: bad response") from exc
    if not isinstance(decoded, dict):
        raise RuntimeError("Instagram request failed: bad response")
    return decoded


def _transport_error(exc: BaseException) -> RuntimeError:
    """A network failure as a timeout or a connection failure, never the URL."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    kind = "timeout" if isinstance(reason, TimeoutError) else "connection"
    return RuntimeError(f"Instagram request failed: {kind}")


def _read_answer(request: urllib.request.Request, token: str) -> dict[str, Any]:
    """Send one request and return its JSON object, or raise the scrubbed error."""
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        try:
            body: object = json.loads(exc.read().decode("utf-8"))
        except (ValueError, OSError, http.client.HTTPException):
            body = None
        if _error_fields(body) is None:
            raise RuntimeError("Instagram request failed: bad response") from None
        raise _meta_error(exc.code, body, token) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        raise _transport_error(exc) from None
    answer = _decode(raw)
    if _error_fields(answer) is not None:
        raise _meta_error(200, answer, token) from None
    return answer


def _request(
    method: str,
    path: str,
    token: str,
    query: dict[str, str] | None = None,
    token_in_query: bool = False,
    base: str | None = None,
) -> dict[str, Any]:
    """One call to ``{base or API_BASE}/{API_VERSION}{path}``, the token as bearer or query."""
    params = dict(query or {})
    if token_in_query:
        params["access_token"] = token
    url = f"{base or API_BASE}/{API_VERSION}{path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, method=method)
    if not token_in_query:
        request.add_header("Authorization", f"Bearer {token}")
    return _read_answer(request, token)


def format_expiry(moment: datetime) -> str:
    """A moment as the stored expiry: UTC in ``%Y-%m-%dT%H:%M:%SZ``."""
    return moment.astimezone(UTC).strftime(EXPIRY_FORMAT)


def parse_expiry(text: str) -> datetime | None:
    """The moment a stored expiry names, or None when it does not parse."""
    try:
        return datetime.strptime(text, EXPIRY_FORMAT).replace(tzinfo=UTC)
    except (ValueError, TypeError):
        return None


def _expires_in(value: object) -> int | None:
    """The lifetime in seconds Meta answers, or None when it is not a number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(value)


def refresh(token: str, now: datetime) -> Renewal:
    """Renew the long-lived token; the expiry is ``now`` plus Meta's ``expires_in``."""
    answer = _request(
        "GET",
        "/refresh_access_token",
        token,
        query={"grant_type": "ig_refresh_token"},
        token_in_query=True,
        base=legacy_base(),
    )
    new_token = answer.get("access_token")
    lifetime = _expires_in(answer.get("expires_in"))
    if not isinstance(new_token, str) or not new_token or lifetime is None:
        raise ValueError("the refresh answer is incomplete")
    expires_at = format_expiry(now + timedelta(seconds=lifetime))
    return Renewal(access_token=new_token, expires_at=expires_at)


def me(token: str, base: str | None = None) -> dict[str, Any]:
    """The signed-in account's user id, username and account type, read from ``base``."""
    return _request("GET", "/me", token, query={"fields": ME_FIELDS}, base=base or legacy_base())


#: The path that trades the unified sign-in code for the system-user token.
UNIFIED_TOKEN_PATH = "/oauth/access_token"
#: The path that lists the Instagram accounts one login can publish to.
ASSIGNED_ACCOUNTS_PATH = "/me/assigned_instagram_accounts"
#: The fields the assigned-accounts read asks for.
ASSIGNED_FIELDS = "id,username"


def exchange_token(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str | None = None,
) -> UnifiedExchange:
    """Trade the unified sign-in code for the system-user token, as Meta documents it.

    One GET to ``{API_BASE}/{API_VERSION}/oauth/access_token`` with the client
    id, the client secret and the code, and no ``redirect_uri``. The answer
    carries the token and, usually, its lifetime in seconds; it carries no
    lifetime when the token does not expire.
    """
    query = {"client_id": client_id, "client_secret": client_secret, "code": code}
    if redirect_uri is not None:
        query["redirect_uri"] = redirect_uri
    url = f"{API_BASE}/{API_VERSION}{UNIFIED_TOKEN_PATH}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(url, method="GET")
    answer = _read_signin_answer(request, (client_secret, code))
    token = answer.get("access_token")
    if not isinstance(token, str) or not token:
        raise ValueError("the code exchange answer holds no access token")
    return UnifiedExchange(access_token=token, expires_in=_expires_in(answer.get("expires_in")))


def exchange_with_retry(
    client_id: str, client_secret: str, code: str, redirect_uri: str
) -> UnifiedExchange:
    """The code exchange, repeated once with the redirect URI when Meta asks for it.

    The first call sends no ``redirect_uri``. When Meta refuses it saying a
    redirect URI is required or does not match, the call repeats exactly once
    with the same redirect URI the dialog opened with; any other refusal, and
    a second refusal, raise.
    """
    try:
        return exchange_token(client_id, client_secret, code)
    except InstagramError as exc:
        if "redirect_uri" not in str(exc).lower():
            raise
    return exchange_token(client_id, client_secret, code, redirect_uri)


def assigned_accounts(token: str) -> list[dict[str, str]]:
    """The Instagram accounts the unified login reaches, each with its id and username."""
    answer = _request(
        "GET",
        ASSIGNED_ACCOUNTS_PATH,
        token,
        query={"fields": ASSIGNED_FIELDS},
    )
    data = answer.get("data")
    if not isinstance(data, list):
        return []
    accounts: list[dict[str, str]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        user_id = entry.get("id")
        username = entry.get("username")
        if isinstance(user_id, str) and user_id and isinstance(username, str) and username:
            accounts.append({"id": user_id, "username": username})
    return accounts


def _signin_error(status: int, body: object, secrets: tuple[str, ...]) -> InstagramError:
    """A refused sign-in call as Meta's code and message, scrubbed of every secret."""
    fields = _error_fields(body)
    code, subcode, message = fields if fields is not None else (None, None, f"HTTP {status}")
    text = scrub_all(f"Instagram error {code}: {message}", secrets)
    return InstagramError(status, code, subcode, text)


def _read_signin_answer(
    request: urllib.request.Request, secrets: tuple[str, ...]
) -> dict[str, Any]:
    """Send one sign-in request and return its JSON object, scrubbed of every secret."""
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        try:
            body: object = json.loads(exc.read().decode("utf-8"))
        except (ValueError, OSError, http.client.HTTPException):
            body = None
        if _error_fields(body) is None:
            raise RuntimeError("Instagram request failed: bad response") from None
        raise _signin_error(exc.code, body, secrets) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        raise _transport_error(exc) from None
    answer = _decode(raw)
    if _error_fields(answer) is not None:
        raise _signin_error(200, answer, secrets) from None
    return answer


def _token_of(answer: dict[str, Any]) -> str | None:
    """The access token of a sign-in answer, flat or inside a ``data`` list."""
    data = answer.get("data")
    if isinstance(data, list) and data and isinstance(data[0], dict):
        candidate: object = data[0].get("access_token")
    else:
        candidate = answer.get("access_token")
    return candidate if isinstance(candidate, str) and candidate else None


def short_lived(client_id: str, client_secret: str, code: str, redirect_uri: str) -> str:
    """Trade the sign-in code for the short-lived token, flat or in a ``data`` list."""
    secrets = (client_secret, code)
    payload = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code": code,
        }
    ).encode("utf-8")
    request = urllib.request.Request(SIGNIN_HOST + TOKEN_PATH, data=payload, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    answer = _read_signin_answer(request, secrets)
    token = _token_of(answer)
    if token is None:
        raise ValueError("the code exchange answer holds no access token")
    return token


def long_lived(client_secret: str, short_token: str, now: datetime) -> Renewal:
    """Trade the short-lived token for the 60-day one; the expiry is ``now`` plus ``expires_in``."""
    secrets = (client_secret, short_token)
    query = urllib.parse.urlencode(
        {
            "grant_type": "ig_exchange_token",
            "client_secret": client_secret,
            "access_token": short_token,
        }
    )
    request = urllib.request.Request(f"{EXCHANGE_URL}?{query}", method="GET")
    answer = _read_signin_answer(request, secrets)
    new_token = _token_of(answer)
    lifetime = _expires_in(answer.get("expires_in"))
    if new_token is None or lifetime is None:
        raise ValueError("the token exchange answer is incomplete")
    return Renewal(
        access_token=new_token, expires_at=format_expiry(now + timedelta(seconds=lifetime))
    )
