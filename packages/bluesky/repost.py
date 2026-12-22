"""The bluesky package repost capability: a plain repost or a quote post.

The runner owns the secrets and the AT Protocol helpers; this module owns
the repost shape. ``parse_target`` accepts a post AT-URI or a ``bsky.app``
post URL (with a handle or DID), ``parse_comment`` tells a plain repost
(no comment) from a quote (a comment), and the four verbs below mirror the
posting rule: ``dry_run`` sends nothing and reads no credentials, ``run``
signs in once and writes either an ``app.bsky.feed.repost`` record or an
``app.bsky.feed.post`` record embedding the target strongRef, ``verify``
reads the repost back and checks it points at the target, and ``preview``
writes the post schema's preview beside the receipt. Every helper the
verbs need rides the ``h`` object the runner passes in, so no secret ever
leaves the runner.
"""

from __future__ import annotations

import json
import re
from typing import Any

import richtext
import xrpc_client
from xrpc_client import XrpcError

#: The capability these verbs serve.
CAPABILITY = "bluesky.repost"
#: The repost-record collection on the AT Protocol.
REPOST_COLLECTION = xrpc_client.REPOST_COLLECTION
#: The embed type for a quote post referencing another record.
RECORD_EMBED = "app.bsky.embed.record"

#: A DID accepted in AT-URIs and profile URLs (did:plc:... or did:web:...).
_DID_RE = re.compile(r"^did:[a-z0-9]+:[A-Za-z0-9._:%-]+$")
#: A Bluesky handle: at least two dot-separated DNS-like labels.
_HANDLE_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")
#: A post AT-URI: at://<did>/app.bsky.feed.post/<rkey>.
_AT_URI_RE = re.compile(
    r"^at://(did:[a-z0-9]+:[A-Za-z0-9._:%-]+)/app\.bsky\.feed\.post/([A-Za-z0-9._:~-]+)$"
)
#: A bsky.app post URL naming a handle or DID and the post record key.
_BSKY_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?bsky\.app/profile/"
    r"([A-Za-z0-9][A-Za-z0-9._:%-]*)/post/([A-Za-z0-9._:~-]+)/?$"
)


def parse_target(raw: Any) -> str:
    """Return the normalized target key from a post AT-URI or bsky.app URL.

    AT-URIs and DID-based URLs normalize to ``at://<did>/app.bsky.feed.post/<rkey>``.
    Handle-based URLs normalize to ``https://bsky.app/profile/<handle>/post/<rkey>``
    with a lowercased handle and no trailing slash, without any network call.
    """
    if not isinstance(raw, str):
        raise ValueError("the repost names no target post")
    text = raw.strip()
    if not text:
        raise ValueError("the repost names no target post")
    at_match = _AT_URI_RE.match(text)
    if at_match is not None:
        did, rkey = at_match.group(1), at_match.group(2)
        return f"at://{did}/{xrpc_client.POST_COLLECTION}/{rkey}"
    url_match = _BSKY_URL_RE.match(text)
    if url_match is not None:
        actor, rkey = url_match.group(1), url_match.group(2)
        if actor.startswith("did:"):
            if _DID_RE.match(actor) is None:
                raise ValueError(f"the target is not a post AT-URI or URL: {raw!r}")
            return f"at://{actor}/{xrpc_client.POST_COLLECTION}/{rkey}"
        handle = actor.lower()
        if _HANDLE_RE.match(handle) is None:
            raise ValueError(f"the target is not a post AT-URI or URL: {raw!r}")
        return f"https://bsky.app/profile/{handle}/post/{rkey}"
    raise ValueError(f"the target is not a post AT-URI or URL: {raw!r}")


def parse_comment(value: Any) -> str | None:
    """The quote comment, or nothing for a plain repost.

    An absent comment means a plain repost; a present one must be
    non-blank text, because a blank quote quotes nothing.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("the comment is not text")
    return value


def _split_at_uri(uri: str) -> tuple[str, str, str]:
    """Split a post AT-URI into its DID, collection and record key."""
    rest = uri.removeprefix("at://")
    did, _, tail = rest.partition("/")
    collection, _, rkey = tail.partition("/")
    if not did or not collection or not rkey:
        raise ValueError(f"{uri}: not a post URI")
    return did, collection, rkey


def resolve_uri(target: str) -> str:
    """Resolve a normalized target key to its canonical AT-URI.

    DID-based targets pass straight through; handle-based URLs call
    ``resolve_handle`` to map the handle to a DID. Never call during dry-run.
    """
    if target.startswith("at://"):
        return target
    match = _BSKY_URL_RE.match(target)
    if match is None:
        raise ValueError(f"the target is not a post AT-URI or URL: {target!r}")
    handle, rkey = match.group(1).lower(), match.group(2)
    try:
        did = xrpc_client.resolve_handle(handle)
    except XrpcError as exc:
        raise ValueError(f"target handle lookup failed: {exc}") from exc
    return f"at://{did}/{xrpc_client.POST_COLLECTION}/{rkey}"


def resolve_target(target: str) -> dict[str, str]:
    """Resolve a normalized target key to its strongRef ``{uri, cid}``.

    Resolves a handle to its DID when needed, then reads the target record
    from its PDS to obtain its CID. Run/verify only; never called in dry-run.
    """
    uri = resolve_uri(target)
    try:
        did, collection, rkey = _split_at_uri(uri)
        host = xrpc_client.pds_for(did)
        record = xrpc_client.get_record(host, did, collection, rkey)
    except (ValueError, XrpcError) as exc:
        raise ValueError(f"target lookup failed: {exc}") from exc
    cid = record.get("cid")
    if not isinstance(cid, str) or not cid:
        raise ValueError(f"target lookup failed: no cid for {uri}")
    return {"uri": uri, "cid": cid}


def dry_run(req: Any, h: Any) -> dict[str, Any]:
    """Preview the resolved target without reading credentials or making calls."""
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    warnings: list[str] = []
    if comment is not None:
        count = richtext.grapheme_count(comment)
        if count > richtext.GRAPHEME_LIMIT:
            warnings.append(
                f"the comment is {count} graphemes, over the {richtext.GRAPHEME_LIMIT} limit"
            )
    text = comment if comment is not None else f"Repost of {target}"
    rendered = [
        {
            "text": text,
            "account": h.unread_account(),
            "media": [],
            "warnings": warnings,
            "cost": None,
        }
    ]
    group = [
        *h.dry_missing(),
        "uses the documented grapheme limit; the dry run makes no network call",
    ]
    return {"posts": rendered, "warnings": group}


def _sign_in(h: Any) -> tuple[str, str, str, str]:
    """Read credentials from the runner and open one session."""
    account = h.account()
    password = h.password()
    try:
        session = xrpc_client.create_session(account, password)
        did = str(session["did"])
        host = xrpc_client.pds_for(did)
        token = str(session["accessJwt"])
    except (XrpcError, KeyError) as exc:
        raise ValueError(f"sign-in failed: {exc}") from exc
    return account, host, token, did


def _build_record(
    comment: str | None, subject: dict[str, str], h: Any
) -> tuple[str, dict[str, Any]]:
    """Build either a plain repost record or a quote post record."""
    if comment is None:
        return REPOST_COLLECTION, {
            "$type": REPOST_COLLECTION,
            "subject": subject,
            "createdAt": h.created_at(),
        }
    record: dict[str, Any] = {
        "$type": xrpc_client.POST_COLLECTION,
        "text": comment,
        "createdAt": h.created_at(),
        "embed": {"$type": RECORD_EMBED, "record": subject},
    }
    facets = richtext.facets_for(comment, h.mention_resolver())
    if facets:
        record["facets"] = facets
    return xrpc_client.POST_COLLECTION, record


def run(req: Any, h: Any) -> dict[str, Any]:
    """Repost the target plainly or as a quote, answering the receipt's post object."""
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    if comment is not None and richtext.grapheme_count(comment) > richtext.GRAPHEME_LIMIT:
        raise ValueError(f"the comment is over the {richtext.GRAPHEME_LIMIT} limit")
    account, host, token, did = _sign_in(h)
    subject = resolve_target(target)
    collection, record = _build_record(comment, subject, h)
    try:
        ref = xrpc_client.create_record(host, token, did, record, collection=collection)
    except XrpcError as exc:
        raise ValueError(f"repost failed: {exc}") from exc
    return {
        "tool": h.tool(),
        "post": {
            "network": h.network(),
            "account": account,
            "state": "published",
            "posts": [{"id": ref["uri"], "url": h.public_url(account, ref["uri"])}],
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


def verify(req: Any, h: Any) -> dict[str, Any]:
    """Read the repost back and assert it points at the target."""
    uri = _single_ref(req.post.get("posts"), "id", "the receipt names no repost")
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    target_uri = resolve_uri(target)
    try:
        did, collection, rkey = h.split_uri(uri)
        host = xrpc_client.pds_for(did)
        record = xrpc_client.get_record(host, did, collection, rkey)
    except (ValueError, XrpcError) as exc:
        raise ValueError(f"repost read-back failed: {exc}") from exc
    value = record["value"]
    if comment is None:
        subject = value.get("subject")
        if not isinstance(subject, dict) or subject.get("uri") != target_uri:
            raise ValueError("the repost points elsewhere than the target")
    else:
        embed = value.get("embed")
        embedded = embed.get("record") if isinstance(embed, dict) else None
        if (
            not isinstance(embed, dict)
            or embed.get("$type") != RECORD_EMBED
            or not isinstance(embedded, dict)
            or embedded.get("uri") != target_uri
        ):
            raise ValueError("the quote points elsewhere than the target")
        if value.get("text") != comment:
            raise ValueError("the quote holds different text")
    return {"state": "published", "media": []}


def preview(req: Any, h: Any) -> dict[str, Any]:
    """Write the post schema's preview of the repost beside the receipt."""
    if not req.assets:
        raise ValueError("preview needs the receipt")
    receipt = json.loads(req.assets[0].read_text(encoding="utf-8"))
    url = _single_ref(receipt.get("posts"), "url", "the receipt holds another repost")
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    network = receipt.get("network", h.network())
    account = receipt.get("account", "")
    state = receipt.get("state", "published")
    text = comment if comment is not None else f"Repost of {target}"
    data = {
        "preview": 1,
        "kind": "post",
        "summary": f"repost of {target} on {network} as {account}, {state}"[:160],
        "network": network,
        "account": account,
        "state": state,
        "images": [],
        "posts": [{"text": text, "url": url, "media": []}],
    }
    name = f"{req.assets[0].name}.preview.json"
    (req.out_dir / name).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
    return {"assets": [{"file": name}]}
