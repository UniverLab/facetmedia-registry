"""The instagram package runner: sign-in renewal, the doctor and an image, reel or carousel post.

The ``auth`` verb renews the stored long-lived access token in place through
Meta's refresh endpoint and stores its new expiry beside it. ``doctor``
checks the two secrets at ``quick`` and, at ``full``, the account type
Instagram publishing needs. ``dry-run`` validates the caption and the media
and sends nothing; ``run`` publishes the post and answers the receipt's
``post`` object. ``verify`` reads the post back from Instagram and answers
its state and one media entry for each file Instagram holds; ``preview``
refuses until its release lands.
"""

from __future__ import annotations

import sys
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import instagram_client
import instagram_post
import instagram_signin
import instagram_verify
from facet_runner_sdk import Request, Runner, announce_url, secret
from instagram_client import InstagramError

runner = Runner()

#: The one-line sign-in fix the doctor and the errors name.
AUTH_FIX = "facet auth login instagram"
#: The fix for a missing access token: the sign-in needs one to renew.
SECRET_FIX = "facet secret set instagram access-token"
#: The command that forgets the stored access token so the next sign-in connects again.
REMOVE_FIX = "facet secret rm instagram access-token"
#: Where the person generates the long-lived token.
DASHBOARD = "Instagram > API setup with Instagram login > Generate access tokens"
#: The panel that holds the Instagram App ID, the App Secret and the redirect URIs.
PANEL = (
    "App Dashboard > Instagram > API setup with Instagram login > "
    "3. Set up Instagram business login > Business login settings"
)
#: The redirect URI the sign-in listens on when none is stored.
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8080/callback/"
#: Meta's error subcode that names an expired token in a refused renewal.
EXPIRED_SUBCODE = 463
#: The hint a refused renewal carries: a fresh token replaces the stored one.
RENEW_HINT = f"generate a fresh token in the App Dashboard ({DASHBOARD}) and run {SECRET_FIX}"
#: The lead time the expiry must keep: a token inside it fails the doctor.
EXPIRY_WINDOW = timedelta(days=10)
#: The fix for an account type that cannot publish.
ACCOUNT_FIX = "switch to a professional (business or creator) account in the Instagram app"
#: The bucket secrets that stage the media for Meta; the doctor checks each one.
STORAGE_SECRETS = (
    "storage-endpoint",
    "storage-bucket",
    "storage-region",
    "storage-access-key",
    "storage-secret-key",
)
#: The message a posting verb answers until the posting release lands.
UNAVAILABLE = "instagram posting is not available in this version"


def _tool() -> dict[str, str]:
    """The tool identity a receipt names: the manifest's tool name and version."""
    manifest = tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _stored(name: str) -> str | None:
    """One stored secret's value, or None when nobody stored it."""
    try:
        return secret(name)
    except KeyError:
        return None


def _stored_check(name: str, fix: str) -> dict[str, Any]:
    """A secret check named as the bare secret; passes when stored, else names the fix."""
    if _stored(name) is None:
        return _check(name, False, f"{name} is not stored", fix)
    return _check(name, True, f"{name} is stored")


def _expiry_check(text: str, now: datetime) -> dict[str, Any]:
    """The token expiry passes only when it parses and lies more than ten days ahead."""
    expires = instagram_client.parse_expiry(text)
    if expires is None:
        return _check("token expiry", False, "token-expires-at is not a timestamp", AUTH_FIX)
    if expires - now <= EXPIRY_WINDOW:
        return _check(
            "token expiry",
            False,
            f"the token expires at {text}, within ten days or already past",
            AUTH_FIX,
        )
    return _check("token expiry", True, f"the token lasts until {text}")


def _doctor_expiry(now: datetime) -> dict[str, Any] | None:
    """The expiry check, or None while the secret is unset (the check is skipped)."""
    text = _stored("token-expires-at")
    if text is None:
        return None
    return _expiry_check(text, now)


def _doctor_account() -> dict[str, Any]:
    """The signed-in account must be a business or creator account."""
    token = _stored("access-token")
    if token is None:
        return _check("account", False, "access-token is not stored", SECRET_FIX)
    try:
        account = instagram_client.me(token)
    except (RuntimeError, ValueError) as exc:
        return _check("account", False, str(exc), AUTH_FIX)
    account_type = account.get("account_type")
    if account_type in instagram_client.PROFESSIONAL_TYPES:
        return _check("account", True, f"signed in as @{account.get('username')} ({account_type})")
    return _check(
        "account",
        False,
        f"the account is {account_type or 'of an unknown type'}: Instagram publishing "
        "needs a professional (business or creator) account",
        ACCOUNT_FIX,
    )


def _refusal_reason(exc: Exception) -> str:
    """Which stored-token problem Meta's answer names, or the ones it cannot tell apart."""
    if isinstance(exc, InstagramError) and exc.subcode == EXPIRED_SUBCODE:
        return "the stored token expired"
    return "the stored token may be under 24 hours old, expired, or lack instagram_business_basic"


def _renewal_error(exc: Exception) -> ValueError:
    """A refused or incomplete renewal, carrying its reason and the way back to a sign-in."""
    return ValueError(
        f"{exc}; {_refusal_reason(exc)}; remove it with {REMOVE_FIX} "
        f"and run {AUTH_FIX} again; {RENEW_HINT}"
    )


def _missing_message(missing: list[str], redirect_uri: str) -> str:
    """The one message when the first sign-in has nothing to sign in with."""
    sources = {
        "client-id": f"client-id (the Instagram App ID in {PANEL})",
        "client-secret": f"client-secret (the Instagram App Secret in {PANEL})",
    }
    names = " and ".join(sources[name] for name in missing)
    return (
        f"no access token is stored, and {names} is missing: "
        f"list {redirect_uri} in the OAuth redirect URIs of {PANEL}, "
        "character for character; the Instagram account must be a professional "
        "(business or creator) account added to the app "
        "(Instagram > API setup with Instagram login > Add account, "
        "with the invitation accepted from the Instagram account) with the permissions "
        "instagram_business_basic and instagram_business_content_publish; "
        f"or generate the token by hand under {DASHBOARD} and run {SECRET_FIX}"
    )


def _redirect_uri() -> str:
    """The stored redirect URI, or the loopback default when none is stored."""
    return _stored("redirect-uri") or DEFAULT_REDIRECT_URI


@runner.verb("auth")
def auth(req: Request) -> dict[str, Any]:
    token = _stored("access-token")
    if token is not None:
        try:
            renewal = instagram_client.refresh(token, datetime.now(UTC))
        except (InstagramError, ValueError) as exc:
            raise _renewal_error(exc) from exc
        return {
            "secrets": {
                "access-token": renewal.access_token,
                "token-expires-at": renewal.expires_at,
            }
        }
    client_id = _stored("client-id")
    client_secret = _stored("client-secret")
    redirect_uri = _redirect_uri()
    missing = [
        name
        for name, value in (("client-id", client_id), ("client-secret", client_secret))
        if value is None
    ]
    if missing:
        raise ValueError(_missing_message(missing, redirect_uri))
    assert client_id is not None and client_secret is not None
    stored = instagram_signin.authorize(
        client_id, client_secret, redirect_uri, announce=announce_url, read_paste=input
    )
    return {"secrets": stored}


def _signin_secret_check(name: str) -> dict[str, Any]:
    """A client secret check: a warning while a token is stored, else the sign-in fix."""
    if _stored(name) is not None:
        return _check(name, True, f"{name} is stored")
    if _stored("access-token") is not None:
        return _check(name, True, f"{name} is not stored: optional, renewal does not need it")
    return _check(name, False, f"{name} is not stored", AUTH_FIX)


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [
        _stored_check("access-token", SECRET_FIX),
        _stored_check("token-expires-at", AUTH_FIX),
        _signin_secret_check("client-id"),
        _signin_secret_check("client-secret"),
        *(_stored_check(name, f"facet secret set instagram {name}") for name in STORAGE_SECRETS),
    ]
    expiry = _doctor_expiry(datetime.now(UTC))
    if expiry is not None:
        checks.append(expiry)
    if req.depth == "full":
        checks.append(_doctor_account())
    return {"checks": checks}


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    return instagram_post.dry_run_answer(req)


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    return {"tool": _tool(), "post": instagram_post.publish(req)}


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """The read-back: the state Instagram reports for the receipt's post, and its media.

    Facet calls verify after every real send and from ``facet check``. A post
    Instagram does not hold yet answers ``processing``; facet records it so a
    later check settles it.
    """
    return instagram_verify.verify_answer(req)


@runner.verb("preview")
def _preview(req: Request) -> dict[str, Any]:
    """The preview refuses until its release lands."""
    raise ValueError(UNAVAILABLE)


runner.main()
