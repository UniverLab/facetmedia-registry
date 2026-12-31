"""The instagram runner: sign-in renewal, the doctor and an image, reel, story or carousel post.

The ``auth`` verb renews a stored old-method token in place through Meta's
refresh endpoint and stores its new expiry beside it; a stored unified token
has no refresh and is validated against the assigned accounts instead, and a
first sign-in connects with Unified Login. ``doctor`` checks the two secrets
at ``quick`` and, at ``full``, the account type Instagram publishing needs.
``dry-run`` validates the caption and the media and sends nothing; ``run``
publishes the post and answers the receipt's ``post`` object, or, for the
``metrics`` capability, reads a published post's insights into ``<name>.json``. ``verify``
reads the post back from Instagram and answers its state and one media entry
for each file Instagram holds; ``preview`` refuses until its release lands.
"""

from __future__ import annotations

import sys
import tomllib
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import instagram_client
import instagram_metrics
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
#: Where the person generates the token by hand, in English and Spanish.
DASHBOARD = (
    "Instagram > API setup with Unified login > Generate access tokens (Generar tokens de acceso)"
)
#: The panel that holds the Meta App ID and the Meta App Secret.
APP_PANEL = "App Dashboard > Settings > Basic"
#: The panel that holds the Instagram configuration and its login URL, in English and Spanish.
CONFIG_PANEL = (
    "Instagram > API setup with Unified login (Configuración de la API "
    "con inicio de sesión unificado) > Create new configuration (Crear una configuración nueva)"
)
#: Meta's error subcode that names an expired token in a refused renewal.
EXPIRED_SUBCODE = 463
#: The hint a refused renewal carries: a fresh token replaces the stored one.
RENEW_HINT = f"generate a fresh token in the App Dashboard ({DASHBOARD}) and run {SECRET_FIX}"
#: The lead time the expiry must keep: a token inside it fails the doctor.
EXPIRY_WINDOW = timedelta(days=10)
#: The fix for an account type that cannot publish.
ACCOUNT_FIX = "switch to a professional (business or creator) account in the Instagram app"
#: The scopes the unified sign-in asks and checks.
SCOPES_TEXT = "instagram_basic and instagram_content_publish"
#: The role the account needs in the app, in English and Spanish.
ROLE_TEXT = (
    "with the Instagram Tester (Evaluador de Instagram) role, not the pre-selected "
    "Developer (Desarrollador) role, which fails with does not resolve to a valid user ID"
)
#: The wizard prompt for the panel login URL.
LOGIN_URL_PROMPT = (
    "paste the panel login URL from "
    + CONFIG_PANEL
    + " (or press Enter to type client-id, config-id and redirect-uri separately):\n"
)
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


def _storage_check(name: str, unified: bool) -> dict[str, Any]:
    """A storage secret check: a video-only unified piece with no cover needs none."""
    if _stored(name) is not None:
        return _check(name, True, f"{name} is stored")
    if unified:
        return _check(
            name,
            True,
            f"{name} is not stored: optional, needed for images, covers and old-method accounts",
        )
    return _check(name, False, f"{name} is not stored", f"facet secret set instagram {name}")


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


def _unified_account(token: str) -> dict[str, Any]:
    """The unified account check: Meta must assign at least one Instagram account."""
    try:
        accounts = instagram_client.assigned_accounts(token)
    except (RuntimeError, ValueError) as exc:
        return _check("account", False, str(exc), AUTH_FIX)
    if not accounts:
        return _check(
            "account",
            False,
            "Meta reports no Instagram account for this login: add the account to the app "
            f"({CONFIG_PANEL}) {ROLE_TEXT}",
            AUTH_FIX,
        )
    names = ", @".join(account["username"] for account in accounts)
    return _check("account", True, f"signed in as @{names}")


def _doctor_account() -> dict[str, Any]:
    """The signed-in account must be a business or creator account."""
    token = _stored("access-token")
    if token is None:
        return _check("account", False, "access-token is not stored", SECRET_FIX)
    if instagram_post.unified_connection():
        return _unified_account(token)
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
    return "the stored token may be under 24 hours old, expired, or lack instagram_basic"


def _renewal_error(exc: Exception) -> ValueError:
    """A refused or incomplete renewal, carrying its reason and the way back to a sign-in."""
    return ValueError(
        f"{exc}; {_refusal_reason(exc)}; remove it with {REMOVE_FIX} "
        f"and run {AUTH_FIX} again; {RENEW_HINT}"
    )


def _secret_message() -> str:
    """The one message when the sign-in has no app secret to sign in with."""
    return (
        "no access token is stored, and client-secret (the Meta App Secret in "
        f"{APP_PANEL}) is missing: store it with facet secret set instagram client-secret; "
        f"create the app's use cases in Use cases (Casos de uso), then its configuration in "
        f"{CONFIG_PANEL}; list the redirect URI in that configuration's OAuth redirect URIs, "
        "character for character; the Instagram account must be a professional "
        f"(business or creator) account added to the app {ROLE_TEXT}, with the permissions "
        f"{SCOPES_TEXT}; or generate the token by hand under {DASHBOARD} and run {SECRET_FIX}"
    )


def _prompt_missing(name: str, read: Callable[[str], str]) -> str:
    """The stored value of one wizard input, or the person's typed answer."""
    stored = _stored(name)
    if stored is not None:
        return stored
    answer = read(f"{name}:\n").strip()
    if not answer:
        raise ValueError(
            f"{name} is missing: store it with facet secret set instagram {name}, "
            f"or run {AUTH_FIX} again and paste the panel login URL"
        )
    return answer


def _resolve_triple(read: Callable[[str], str]) -> tuple[str, str, str]:
    """The ``(client_id, config_id, redirect_uri)`` triple the wizard signs in with.

    Stored values win; when any is missing the person pastes the panel's whole
    login URL once and the triple comes from it, or presses Enter and types the
    missing values separately.
    """
    stored = (_stored("client-id"), _stored("config-id"), _stored("redirect-uri"))
    if all(stored):
        assert stored[0] is not None and stored[1] is not None and stored[2] is not None
        return (stored[0], stored[1], stored[2])
    pasted = read(LOGIN_URL_PROMPT)
    if pasted.strip():
        triple = instagram_signin.parse_login_url(pasted)
        _require_https(triple[2])
        return triple
    return (
        _prompt_missing("client-id", read),
        _prompt_missing("config-id", read),
        _require_https(_prompt_missing("redirect-uri", read)),
    )


def _require_https(redirect_uri: str) -> str:
    """The redirect URI when it is an https address the person owns, else a refusal."""
    try:
        is_https = urllib.parse.urlparse(redirect_uri).scheme == "https"
    except ValueError:
        is_https = False
    if not is_https:
        actual = redirect_uri or "nothing stored"
        raise ValueError(
            f"redirect-uri must be an https address you own, not {actual}: register it in "
            f"{CONFIG_PANEL}, store it with facet secret set instagram redirect-uri, "
            f"and run {AUTH_FIX} again"
        )
    return redirect_uri


def _auth_validate(token: str) -> dict[str, Any]:
    """Check a stored unified token against the assigned accounts; it has no refresh."""
    try:
        instagram_client.assigned_accounts(token)
    except (InstagramError, ValueError, RuntimeError) as exc:
        raise ValueError(
            f"{exc}; remove it with {REMOVE_FIX} and run {AUTH_FIX} again; {RENEW_HINT}"
        ) from exc
    kept = {"access-token": token, "signin-method": instagram_signin.SIGNIN_METHOD}
    expiry = _stored("token-expires-at")
    if expiry is not None:
        kept["token-expires-at"] = expiry
    return {"secrets": kept}


@runner.verb("auth")
def auth(req: Request) -> dict[str, Any]:
    token = _stored("access-token")
    if token is not None:
        if instagram_post.unified_connection():
            return _auth_validate(token)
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
    client_secret = _stored("client-secret")
    if client_secret is None:
        raise ValueError(_secret_message())
    client_id, config_id, redirect_uri = _resolve_triple(input)
    stored = instagram_signin.authorize(
        client_id, client_secret, redirect_uri, config_id, announce=announce_url, read_paste=input
    )
    return {"secrets": stored}


def _signin_secret_check(name: str) -> dict[str, Any]:
    """A client secret check: a warning while a token is stored, else the sign-in fix."""
    if _stored(name) is not None:
        return _check(name, True, f"{name} is stored")
    if _stored("access-token") is not None:
        return _check(name, True, f"{name} is not stored: optional, renewal does not need it")
    return _check(name, False, f"{name} is not stored", AUTH_FIX)


def _expiry_presence_check() -> dict[str, Any]:
    """The expiry presence check: a unified token without one does not expire."""
    if _stored("token-expires-at") is not None:
        return _check("token-expires-at", True, "token-expires-at is stored")
    token = _stored("access-token")
    if token is not None and instagram_post.unified_connection():
        return _check("token-expires-at", True, "the token does not expire")
    return _check("token-expires-at", False, "token-expires-at is not stored", AUTH_FIX)


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    unified = instagram_post.unified_connection()
    checks = [
        _stored_check("access-token", SECRET_FIX),
        _expiry_presence_check(),
        _signin_secret_check("client-id"),
        _signin_secret_check("client-secret"),
        *(_storage_check(name, unified) for name in STORAGE_SECRETS),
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
    """Publish a post, or read a published post's metrics: facet routes both through run."""
    if req.capability == instagram_metrics.CAPABILITY:
        return {"tool": _tool(), **instagram_metrics.metrics_answer(req)}
    return {"tool": _tool(), "post": instagram_post.publish(req)}


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """The read-back: the state Instagram reports for the receipt's post, and its media.

    Facet calls verify after every real send and from ``facet check``. A post
    Instagram does not hold yet answers ``processing``; facet records it so a
    later check settles it.
    """
    if getattr(req, "capability", None) == instagram_metrics.CAPABILITY:
        return instagram_metrics.verify_answer(req)
    return instagram_verify.verify_answer(req)


@runner.verb("preview")
def _preview(req: Request) -> dict[str, Any]:
    """The preview refuses until its release lands."""
    raise ValueError(UNAVAILABLE)


runner.main()
