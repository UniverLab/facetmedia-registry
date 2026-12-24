"""The instagram package runner: sign-in renewal and the doctor, posting to follow.

The ``auth`` verb renews the stored long-lived access token in place through
Meta's refresh endpoint and stores its new expiry beside it. ``doctor``
checks the two secrets at ``quick`` and, at ``full``, the account type
Instagram publishing needs. The posting verbs (``dry-run``, ``run``,
``verify``, ``preview``) are declared here and refuse until the posting
release lands.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import instagram_client
from facet_runner_sdk import Request, Runner, secret
from instagram_client import InstagramError

runner = Runner()

#: The one-line sign-in fix the doctor and the errors name.
AUTH_FIX = "facet auth login instagram"
#: The fix for a missing access token: the sign-in needs one to renew.
SECRET_FIX = "facet secret set instagram access-token"
#: Where the person generates the long-lived token.
DASHBOARD = "Instagram > API setup with Instagram login > Generate access tokens"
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
    """A secret check: passes when stored, otherwise names the fix that stores it."""
    if _stored(name) is None:
        return _check(f"secret {name}", False, f"{name} is not stored", fix)
    return _check(f"secret {name}", True, f"{name} is stored")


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


def _renewal_error(exc: Exception) -> ValueError:
    """A refused or incomplete renewal, carrying its text and the fresh-token hint."""
    return ValueError(f"{exc}; {RENEW_HINT}")


@runner.verb("auth")
def auth(req: Request) -> dict[str, Any]:
    token = _stored("access-token")
    if token is None:
        raise ValueError(f"no access token is stored: {DASHBOARD}, then run {SECRET_FIX}")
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


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [
        _stored_check("access-token", SECRET_FIX),
        _stored_check("token-expires-at", AUTH_FIX),
        *(_stored_check(name, f"facet secret set instagram {name}") for name in STORAGE_SECRETS),
    ]
    expiry = _doctor_expiry(datetime.now(UTC))
    if expiry is not None:
        checks.append(expiry)
    if req.depth == "full":
        checks.append(_doctor_account())
    return {"checks": checks}


def _posting_unavailable(req: Request) -> dict[str, Any]:
    """The posting verbs refuse until the posting release lands."""
    raise ValueError(UNAVAILABLE)


for _verb in ("dry-run", "run", "verify", "preview"):
    runner.verb(_verb)(_posting_unavailable)


runner.main()
