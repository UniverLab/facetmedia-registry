"""Reshare helpers for the linkedin-member package.

Normalizes reshare targets to LinkedIn share or ugcPost URNs (refusing
activity URNs and bare URLs that the Posts API ``reshareContext.parent``
field rejects), builds the Posts API reshare payload, and validates the
read-back record against the requested target and optional commentary.
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping
from typing import Any

#: The post capability id.
CAP_POST = "linkedin-member.post"
#: The reshare capability id.
CAP_RESHARE = "linkedin-member.reshare"
#: Accepted target forms named in every refusal message.
ACCEPTED_FORMS = (
    "urn:li:share:<id>, urn:li:ugcPost:<id>, or a linkedin.com feed/post URL containing one"
)
#: Direct URN form accepted by Posts API reshareContext.parent.
_DIRECT_URN_RE = re.compile(r"^urn:li:(share|ugcPost):[A-Za-z0-9_-]+$")
#: Embedded URN inside a decoded LinkedIn feed/post URL path.
_PATH_URN_RE = re.compile(r"(urn:li:(?:share|ugcPost):[A-Za-z0-9_-]+)(?=/|$)")
#: LinkedIn /posts/ permalink suffix embedding a numeric share or ugcPost id.
#: Numeric-only on purpose: a slug like `my-share-story` is prose, not an
#: id, and must stay refused (non-numeric ids travel as direct URNs).
_POST_SLUG_RE = re.compile(r"-(share|ugcPost)-(\d+)(?=[-/?#]|$)")
#: Activity URNs are rejected server-side by reshareContext.parent.
_ACTIVITY_MARK = "activity"


def _refuse(detail: str) -> ValueError:
    return ValueError(f"{detail}; accepted forms: {ACCEPTED_FORMS}")


def _is_linkedin_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    lowered = hostname.lower().rstrip(".")
    return lowered == "linkedin.com" or lowered.endswith(".linkedin.com")


def _extract_from_url(value: str) -> str:
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme.lower() not in ("http", "https") or not _is_linkedin_host(parsed.hostname):
        raise _refuse(f"target {value!r} is not a LinkedIn URL or URN")
    path = urllib.parse.unquote(parsed.path)
    if not (path.startswith("/feed/update/") or path.startswith("/posts/")):
        raise _refuse(f"target URL {value!r} is not a LinkedIn feed/post URL")
    match = _PATH_URN_RE.search(path)
    if match is not None:
        return match.group(1)
    if path.startswith("/posts/"):
        slug = _POST_SLUG_RE.search(path)
        if slug is not None:
            return f"urn:li:{slug.group(1)}:{slug.group(2)}"
    if f"urn:li:{_ACTIVITY_MARK}:" in path or f"-{_ACTIVITY_MARK}-" in path:
        raise _refuse(f"target {value!r} uses an activity URN, which cannot be reshared")
    raise _refuse(f"target URL {value!r} holds no reshareable post URN")


def normalize_target(raw: object) -> str:
    """Resolve a reshare target URN or LinkedIn URL to a canonical share/ugcPost URN."""
    if not isinstance(raw, str):
        raise _refuse("the piece has no target")
    value = raw.strip()
    if not value:
        raise _refuse("the piece has no target")
    if _DIRECT_URN_RE.fullmatch(value):
        return value
    if value.startswith("urn:li:activity:"):
        raise _refuse(f"target {value!r} is an activity URN, which cannot be reshared")
    if value.startswith("urn:"):
        raise _refuse(f"target {value!r} is not a share or ugcPost URN")
    return _extract_from_url(value)


def optional_commentary(inputs: Mapping[str, Any]) -> str | None:
    """Return optional commentary text, or None when omitted or empty."""
    raw = inputs.get("commentary")
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError("the piece's commentary is not a string")
    return raw or None


def reshare_body(author: str, target: str, commentary: str | None = None) -> dict[str, Any]:
    """Build the Posts API body for resharing ``target`` with optional commentary."""
    parent = normalize_target(target)
    body: dict[str, Any] = {
        "author": author,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
        "reshareContext": {"parent": parent},
    }
    if commentary:
        body["commentary"] = commentary
    return body


def assert_parent(outcome: Mapping[str, Any], target: str) -> None:
    """Assert the read-back post points at ``target`` via ``reshareContext.parent``."""
    context = outcome.get("reshareContext")
    if not isinstance(context, Mapping):
        raise ValueError(f"the reshare read back no reshareContext.parent (expected {target})")
    parent = context.get("parent")
    if parent != target:
        raise ValueError(f"the reshare read back parent {parent!r}, expected {target!r}")


def check_commentary(inputs: Mapping[str, Any], outcome: Mapping[str, Any]) -> None:
    """Assert the read-back commentary matches when commentary was supplied."""
    commentary = optional_commentary(inputs)
    if commentary is not None and outcome.get("commentary") != commentary:
        raise ValueError("the reshare read back another commentary")


def dry_run_entry(
    commentary: str | None,
    text_limit: int,
    unread_account: str,
) -> dict[str, Any]:
    """Build the single rendered preview entry for a reshare dry run."""
    warnings: list[str] = []
    if commentary is not None and len(commentary) > text_limit:
        warnings.append(
            f"the commentary is {len(commentary)} characters, over the {text_limit} limit"
        )
    return {
        "text": commentary or "",
        "account": unread_account,
        "media": [],
        "warnings": warnings,
        "cost": None,
    }


def preview_payload(
    receipt: Mapping[str, Any],
    target: str,
    commentary: str | None,
    url: str,
    *,
    network: str,
    no_drafts: str,
) -> dict[str, Any]:
    """Build the post-viewer preview JSON payload for a reshare receipt."""
    account = str(receipt.get("account", ""))
    state = str(receipt.get("state", "published"))
    summary = (
        f"reshare of {target} on {network} as {account} ({state}), "
        f"public on personal profile: {no_drafts}"
    )[:160]
    return {
        "preview": 1,
        "kind": "post",
        "summary": summary,
        "network": network,
        "account": account,
        "state": state,
        "images": [],
        "posts": [{"text": commentary or "", "url": url, "media": []}],
    }
