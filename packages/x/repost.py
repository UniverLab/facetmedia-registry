"""The x package repost capability: a plain repost or a quote with a comment.

The runner owns the credentials and the prices; this module owns the
repost shape. ``parse_target`` accepts a bare post id or an x.com /
twitter.com post URL, ``parse_comment`` tells a plain repost (no
comment) from a quote (a comment), and the four verbs below mirror the
posting rule: the dry run sends nothing and prices the write, the
read-back and the account read, ``run`` reposts through one account
read, ``verify`` reads the repost back and checks it points at the
target, and ``preview`` writes the post schema's preview beside the
receipt. Every helper the verbs need rides the ``h`` object the runner
passes in, so no secret ever leaves the runner.
"""

from __future__ import annotations

import json
import re
from functools import partial
from typing import Any

import x_client
from x_client import XError

#: The capability these verbs serve.
CAPABILITY = "x.repost"
#: A post id, or an x.com / twitter.com post URL naming one.
TARGET_RE = re.compile(
    r"^(?:(\d+)|https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/"
    r"(?:[^/\s?#]+|i(?:/web)?)/status/(\d+)/?)$"
)
#: A quote carries at most 280 weighted characters, like any post.
WEIGHT_LIMIT = 280
#: A repost read-back names these reference types in the API answer.
QUOTE_REF = "quoted"
REPOST_REF = "retweeted"
#: The fields the read-back asks for: text, attachments and the reference.
VERIFY_FIELDS = "text,attachments,referenced_tweets"


def parse_target(raw: Any) -> str:
    """The target post id of a bare id or an x.com / twitter.com post URL."""
    if not isinstance(raw, str):
        raise ValueError("the repost names no target post")
    match = TARGET_RE.match(raw.strip())
    if match is None:
        raise ValueError(f"the target is not a post id or post URL: {raw!r}")
    return str(match.group(1) or match.group(2))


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


def _price(comment: str | None, h: Any, rates: Any) -> float:
    """The price of writing this repost once: a quote with a URL costs more."""
    if comment is not None and h.has_url(comment):
        return rates.post_with_url
    return rates.post_no_url


def dry_run(req: Any, h: Any) -> dict[str, Any]:
    """Preview the resolved target and the cost without credentials."""
    rates = h.rates()
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    warnings: list[str] = []
    if comment is not None:
        count = h.char_count(comment, rates)
        if count > WEIGHT_LIMIT:
            warnings.append(f"the comment is {count} characters, over the {WEIGHT_LIMIT} limit")
        if h.has_url(comment):
            warnings.append("the comment carries a URL, priced above a text-only post")
    price = _price(comment, h, rates)
    text = comment if comment is not None else f"Repost of {target}"
    rendered = [
        {
            "text": text,
            "account": "@not-read",
            "media": [],
            "warnings": warnings,
            "cost": h.money(price, rates),
        }
    ]
    shape = "with URL" if comment is not None and h.has_url(comment) else "text-only"
    group = [
        f"repost: ${price:.3f} ({shape})",
        f"read-back: ${rates.read_post:.3f} (1 post at ${rates.read_post:.3f} each)",
        f"account read: ${rates.read_user:.3f} (one user read at send time)",
        f"total: ${price + rates.read_post + rates.read_user:.3f} "
        f"{rates.currency}, rates read {rates.date}",
        *h.dry_missing(),
        f"prices use the bundled rates read {rates.date}; the dry run makes no network call",
    ]
    if comment is None:
        group.insert(
            0,
            "a plain repost whose answer holds no id is found with "
            "one lookup of up to 5 recent posts",
        )
    return {"posts": rendered, "warnings": group}


def _account_user(h: Any) -> tuple[str, str, str]:
    """The account id, handle and working token, read once so a refusal sends nothing."""
    try:
        user, token = h.with_token(x_client.whoami)
    except XError as exc:
        raise ValueError(f"X refused: {exc}") from exc
    user_id = user.get("id") if isinstance(user, dict) else None
    username = user.get("username") if isinstance(user, dict) else None
    if not isinstance(user_id, str) or not user_id:
        raise ValueError("the account read no user")
    if not isinstance(username, str) or not username:
        raise ValueError("the account read no user")
    return user_id, "@" + username, token


def _quote(h: Any, token: str, comment: str, target: str) -> tuple[str, str]:
    """Post the comment as a quote of the target, answering id and token."""
    try:
        created, token = h.send(
            partial(x_client.create_post, text=comment, quote_tweet_id=target), token
        )
    except XError as exc:
        raise ValueError(f"X refused: {exc}") from exc
    return str(created["id"]), token


def _plain(h: Any, token: str, user_id: str, target: str) -> tuple[str, str]:
    """Repost the target plainly, falling back to the recent-posts lookup."""
    try:
        made, token = h.send(
            partial(x_client.create_repost, user_id=user_id, tweet_id=target), token
        )
    except XError as exc:
        raise ValueError(f"X refused: {exc}") from exc
    post_id = str(made["id"])
    if post_id:
        return post_id, token
    try:
        found, token = h.send(
            partial(x_client.find_repost, user_id=user_id, tweet_id=target), token
        )
    except XError as exc:
        raise ValueError(f"X refused: {exc}") from exc
    return str(found), token


def run(req: Any, h: Any) -> dict[str, Any]:
    """Repost the target plainly or as a quote, answering the receipt's post object."""
    rates = h.rates()
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    if comment is not None and h.char_count(comment, rates) > WEIGHT_LIMIT:
        raise ValueError(f"the comment is over the {WEIGHT_LIMIT} limit")
    user_id, account, token = _account_user(h)
    if comment is not None:
        post_id, _ = _quote(h, token, comment, target)
    else:
        post_id, _ = _plain(h, token, user_id, target)
    price = _price(comment, h, rates)
    return {
        "tool": h.tool(),
        "post": {
            "network": "x",
            "account": account,
            "state": "published",
            "posts": [{"id": post_id, "url": h.public_url(post_id)}],
            "cost": h.money(price + rates.read_post + rates.read_user, rates),
        },
    }


def _read_back(h: Any, post_id: str) -> dict[str, Any]:
    """The repost as the network holds it, or a refusal naming the missing post."""
    try:
        found, _ = h.with_token(
            lambda token: x_client.get_posts(token, [post_id], fields=VERIFY_FIELDS)
        )
    except (ValueError, XError) as exc:
        raise ValueError(f"the read-back failed: {exc}") from exc
    for post in found:
        if isinstance(post, dict) and post.get("id") == post_id:
            return post
    raise ValueError(f"the network holds no post {post_id}")


def _reference(post: dict[str, Any], kind: str, target: str) -> bool:
    """Whether the read-back post references the target the way this repost should."""
    refs = post.get("referenced_tweets")
    if not isinstance(refs, list):
        return False
    return any(
        isinstance(ref, dict) and ref.get("type") == kind and str(ref.get("id")) == target
        for ref in refs
    )


def verify(req: Any, h: Any) -> dict[str, Any]:
    """Read the repost back and check it points at the target."""
    refs = req.post.get("posts")
    if (
        not isinstance(refs, list)
        or len(refs) != 1
        or not isinstance(refs[0], dict)
        or not isinstance(refs[0].get("id"), str)
        or not refs[0]["id"]
    ):
        raise ValueError("the receipt names no repost")
    post_id = str(refs[0]["id"])
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    post = _read_back(h, post_id)
    kind = QUOTE_REF if comment is not None else REPOST_REF
    if not _reference(post, kind, target):
        raise ValueError("the repost points elsewhere than the target")
    if comment is not None and not h.same_text(post.get("text"), comment):
        raise ValueError("the quote holds different text")
    return {"state": "published", "media": []}


def preview(req: Any, h: Any) -> dict[str, Any]:
    """Write the post schema's preview of the repost beside the receipt."""
    if not req.assets:
        raise ValueError("preview needs the receipt")
    receipt = json.loads(req.assets[0].read_text(encoding="utf-8"))
    refs = receipt.get("posts")
    if (
        not isinstance(refs, list)
        or len(refs) != 1
        or not isinstance(refs[0], dict)
        or not isinstance(refs[0].get("url"), str)
        or not refs[0]["url"]
    ):
        raise ValueError("the receipt holds another repost")
    inputs = dict(req.inputs)
    target = parse_target(inputs.get("target"))
    comment = parse_comment(inputs.get("comment"))
    network = receipt.get("network", "x")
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
        "posts": [{"text": text, "url": str(refs[0]["url"]), "media": []}],
    }
    name = f"{req.assets[0].name}.preview.json"
    (req.out_dir / name).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
    return {"assets": [{"file": name}]}
