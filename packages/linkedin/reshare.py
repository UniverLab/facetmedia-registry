"""The linkedin reshare capability: reshare a post, with optional commentary.

The runner owns the secrets and the token refresh; this module owns the
reshare shape. ``parse_target`` accepts a share or ugcPost URN, or a
linkedin.com feed URL naming one, and refuses anything else with the
accepted forms; ``parse_commentary`` tells a plain reshare (no commentary)
from one with text. The four verbs mirror the posting rule: ``dry_run``
sends nothing and reads no credentials, ``run`` creates one post whose
``reshareContext`` names the target, ``verify`` reads the reshare back and
checks it points at the target, and ``preview`` writes the post schema's
preview beside the receipt. Every helper the verbs need rides the ``h``
object the runner passes in, so no secret ever leaves the runner.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import linkedin_client
from linkedin_client import LinkedInError

#: The capability these verbs serve.
CAPABILITY = "linkedin.reshare"
#: The accepted target forms, named in every refusal.
ACCEPTED = (
    "urn:li:share:{id}, urn:li:ugcPost:{id}, "
    "or linkedin.com/feed/update/urn:li:{share|ugcPost}:{id}"
)
#: The hosts a feed URL may name.
HOSTS = ("linkedin.com", "www.linkedin.com")
#: A bare share or ugcPost URN.
_URN_RE = re.compile(r"^urn:li:(?:share|ugcPost):[0-9]+$")
#: The feed path of a share or ugcPost, with no quoting, query or fragment.
_FEED_PATH_RE = re.compile(r"^/feed/update/(urn:li:(?:share|ugcPost):[0-9]+)$")
#: The embed a reshare answers its parent under, as LinkedIn names it.
PARENT_KEY = "parent"


def _refused(raw: Any) -> str:
    """The refusal for a target that is not an accepted post."""
    return f"the target {raw!r} is not a reshareable post; accepted forms: {ACCEPTED}"


def parse_target(raw: Any) -> str:
    """Return the normalized target URN from a share/ugcPost URN or feed URL.

    A feed URL must be http(s) on linkedin.com or www.linkedin.com, with a
    path of exactly ``/feed/update/urn:li:{share|ugcPost}:{id}``; any query,
    fragment, embedded whitespace, other host or other path is refused. No
    network call is made.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(_refused(raw))
    text = raw.strip()
    if _URN_RE.fullmatch(text) is not None:
        return text
    if re.search(r"[?#\s]", text) is None:
        parts = urlsplit(text)
        if parts.scheme in ("http", "https") and parts.netloc.lower() in HOSTS:
            match = _FEED_PATH_RE.fullmatch(parts.path)
            if match is not None:
                return match.group(1)
    raise ValueError(_refused(raw))


def parse_commentary(value: Any) -> str | None:
    """The reshare's commentary, or nothing for a plain reshare.

    An absent commentary means a plain reshare; a present one must be
    non-blank text, because a blank commentary is not commentary.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("the commentary is not text")
    return value


def _target_and_commentary(inputs: Mapping[str, Any]) -> tuple[str, str | None]:
    """The reshare's target and commentary, each validated."""
    return parse_target(inputs.get("target")), parse_commentary(inputs.get("commentary"))


def _over_limit(commentary: str | None, limit: int) -> str | None:
    """The note naming a commentary over the text limit, or nothing when it fits."""
    if commentary is None or len(commentary) <= limit:
        return None
    return f"the commentary is {len(commentary)} characters, over the {limit} limit"


def dry_run(req: Any, h: Any) -> dict[str, Any]:
    """Preview the resolved target and author without reading credentials or making calls."""
    inputs = dict(req.inputs)
    author = h.author(inputs)
    target, commentary = _target_and_commentary(inputs)
    note = _over_limit(commentary, h.text_limit())
    warnings = [note] if note is not None else []
    rendered = {
        "text": commentary if commentary is not None else f"Reshare of {target}",
        "account": h.unread_account(),
        "media": [],
        "warnings": warnings,
        "cost": None,
    }
    group = [
        f"reshares {target} as {author} on the organization's feed as PUBLIC",
        h.no_drafts(),
        h.no_resend(),
        *h.dry_missing(),
        "uses the documented text limit; the dry run makes no network call",
    ]
    return {"posts": [rendered], "warnings": group}


def _body(author: str, target: str, commentary: str | None) -> dict[str, Any]:
    """The Posts API body of a reshare: the post's flags plus the parent reference."""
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
        "reshareContext": {PARENT_KEY: target},
    }
    if commentary is not None:
        body["commentary"] = commentary
    return body


def run(req: Any, h: Any) -> dict[str, Any]:
    """Reshare the target, answering the receipt's post object with the reshare's id."""
    inputs = dict(req.inputs)
    author = h.author(inputs)
    target, commentary = _target_and_commentary(inputs)
    note = _over_limit(commentary, h.text_limit())
    if note is not None:
        raise ValueError(note)
    account, token = h.account(author)
    try:
        post_id = linkedin_client.create_post(token, _body(author, target, commentary))
    except LinkedInError as exc:
        raise ValueError(f"the reshare was refused: {exc}") from exc
    return {
        "tool": h.tool(),
        "post": {
            "network": h.network(),
            "account": account,
            "state": "published",
            "posts": [{"id": post_id, "url": h.public_url(post_id)}],
            "cost": None,
        },
    }


def _single_ref(refs: Any, field: str, error: str) -> str:
    """Extract a required non-empty string field from a single-post receipt list."""
    if (
        not isinstance(refs, list)
        or len(refs) != 1
        or not isinstance(refs[0], dict)
        or not isinstance(refs[0].get(field), str)
        or not refs[0][field]
    ):
        raise ValueError(error)
    return str(refs[0][field])


def _check_parent(record: Mapping[str, Any], target: str) -> None:
    """Refuse a read-back reshare whose parent is not the target."""
    context = record.get("reshareContext")
    if not isinstance(context, dict) or context.get(PARENT_KEY) != target:
        raise ValueError("the reshare points elsewhere than the target")


def verify(req: Any, h: Any) -> dict[str, Any]:
    """Read the reshare back and assert it points at the target."""
    post_id = _single_ref(req.post.get("posts"), "id", "the receipt names no reshare")
    target, commentary = _target_and_commentary(dict(req.inputs))
    outcome, _ = h.with_token(lambda token: linkedin_client.get_post(token, post_id))
    if not isinstance(outcome, dict):
        raise ValueError("the reshare read back no record")
    _check_parent(outcome, target)
    if commentary is not None and outcome.get("commentary") != commentary:
        raise ValueError("the reshare read back another commentary")
    return {"state": "published", "media": []}


def preview(req: Any, h: Any) -> dict[str, Any]:
    """Write the post schema's preview of the reshare beside the receipt."""
    if not req.assets:
        raise ValueError("preview needs the receipt")
    receipt = json.loads(req.assets[0].read_text(encoding="utf-8"))
    if not isinstance(receipt, dict):
        raise ValueError("the receipt is not a JSON object")
    url = _single_ref(receipt.get("posts"), "url", "the receipt holds another reshare")
    target, commentary = _target_and_commentary(dict(req.inputs))
    network = str(receipt.get("network", h.network()))
    account = str(receipt.get("account", ""))
    state = str(receipt.get("state", "published"))
    text = commentary if commentary is not None else f"Reshare of {target}"
    data = {
        "preview": 1,
        "kind": "post",
        "summary": f"reshare of {target} on {network} as {account}, {state}"[:160],
        "network": network,
        "account": account,
        "state": state,
        "images": [],
        "posts": [{"text": text, "url": url, "media": []}],
    }
    name = f"{req.assets[0].name}.preview.json"
    (req.out_dir / name).write_text(
        json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {"assets": [{"file": name}]}
