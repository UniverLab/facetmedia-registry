"""The instagram metrics read: ``metrics`` answers one published post's insights from Meta.

Read only: the capability reads the media's type and permalink, then its
insights, and writes ``<name>.json`` in the output directory. No write call is
made. Insights need a Unified Login connection that holds
instagram_manage_insights; an old-method token is refused before any call.
A carousel or any media without an insights product is refused before the
insights call itself.

Requires: the instagram_client and instagram_post modules beside this one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import instagram_client
import instagram_post
from facet_runner_sdk import Request
from instagram_client import InstagramError

#: The capability this module answers, as facet names it.
CAPABILITY = "instagram.metrics"
#: The permission an insights read needs on the Unified Login token.
PERMISSION = "instagram_manage_insights"
#: The sign-in command the refusals name.
AUTH_FIX = "facet auth login instagram"
#: The fix a permission refusal names: the permission goes in the configuration, then a sign-in.
PERMISSION_FIX = f"add {PERMISSION} to the configuration and sign in again with {AUTH_FIX}"
#: Meta's error codes for a missing permission (10 and 200-299 answer permission errors).
PERMISSION_CODES = (10, *range(200, 300))
#: Meta's error code and subcode for an unknown, deleted or expired object.
MISSING_CODE = 100
MISSING_SUBCODE = 33
#: The media type of a carousel: its insights are not available, only its children's.
CAROUSEL = "CAROUSEL_ALBUM"
#: The fields the media read asks for.
MEDIA_FIELDS = "media_type,media_product_type,permalink"
#: The metrics of a reel, in the order the answer lists them.
REEL_METRICS = (
    "views",
    "reach",
    "saved",
    "shares",
    "total_interactions",
    "comments",
    "likes",
    "ig_reels_avg_watch_time",
)
#: A feed post's metrics: the reel's, without the watch time.
FEED_METRICS = tuple(name for name in REEL_METRICS if name != "ig_reels_avg_watch_time")
#: A story's metrics.
STORY_METRICS = ("views", "reach", "shares")
#: Meta's product type of each readable media, with the label the answer names and its metrics.
PRODUCTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "REELS": ("reel", REEL_METRICS),
    "FEED": ("feed", FEED_METRICS),
    "STORY": ("story", STORY_METRICS),
}
#: The notes every answer carries.
NOTES = (
    "insights can be up to 48 hours late",
    "story insights last 24 hours",
)
#: A numeric Instagram media id.
MEDIA_ID = re.compile(r"[0-9]+")
#: The output base name, as the manifest pattern states it.
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


def _is_permission(exc: InstagramError) -> bool:
    """True when Meta's answer is a permission refusal, not a missing or expired object."""
    if exc.code == MISSING_CODE and exc.subcode == MISSING_SUBCODE:
        return False
    if exc.code in PERMISSION_CODES:
        return True
    return exc.code != MISSING_CODE and "permission" in str(exc).lower()


def _refuse_permission(exc: InstagramError) -> None:
    """Raise the permission refusal, naming the permission and its fix; otherwise return."""
    if _is_permission(exc):
        raise ValueError(f"Meta refused the insights read: {PERMISSION_FIX}") from None


def require_unified() -> None:
    """Refuse an old-method token: insights need the Unified Login connection."""
    if not instagram_post.unified_connection():
        raise ValueError(
            f"insights need a Unified Login account with {PERMISSION}; "
            f"sign in again with {AUTH_FIX} using Unified Login"
        )


def _media_id_of_receipt(path: Path) -> str:
    """The first post id of a receipt file; refused when the file names none."""
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"the receipt {path.name} is not JSON") from exc
    posts = receipt.get("posts") if isinstance(receipt, dict) else None
    first = posts[0] if isinstance(posts, list) and posts else None
    media_id = first.get("id") if isinstance(first, dict) else None
    if not isinstance(media_id, str) or not MEDIA_ID.fullmatch(media_id):
        raise ValueError(f"the receipt {path.name} names no post id")
    return media_id


def resolve_media_id(post: str, piece_dir: Path) -> str:
    """The media id: the receipt's first post when ``post`` is a file, else ``post`` itself."""
    candidate = piece_dir / post
    if candidate.is_file():
        return _media_id_of_receipt(candidate)
    if MEDIA_ID.fullmatch(post):
        return post
    raise ValueError("post must be a receipt path or a numeric media id")


def _read_media(token: str, media_id: str) -> dict[str, Any]:
    """The media's type, product type and permalink."""
    return instagram_client._request(
        "GET",
        f"/{media_id}",
        token,
        query={"fields": MEDIA_FIELDS},
        base=instagram_post._base(),
    )


def shape_of(media: Mapping[str, Any]) -> tuple[str, tuple[str, ...]]:
    """The label and metric list of a readable media; a carousel or an unknown type is refused."""
    product = media.get("media_product_type")
    if media.get("media_type") == CAROUSEL or not isinstance(product, str):
        raise ValueError("insights are not available for it")
    if product not in PRODUCTS:
        raise ValueError("insights are not available for it")
    return PRODUCTS[product]


def _metric_value(entry: Mapping[str, Any]) -> int | float | None:
    """One metric's number from Meta's ``values`` or ``total_value``; None when none is given."""
    values = entry.get("values")
    if isinstance(values, list) and values and isinstance(values[0], dict):
        value = values[0].get("value")
    else:
        total = entry.get("total_value")
        value = total.get("value") if isinstance(total, dict) else None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value


def _insight_entries(answer: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """Meta's insight entries keyed by metric name; a malformed entry is skipped."""
    data = answer.get("data")
    if not isinstance(data, list):
        return {}
    return {
        item["name"]: item
        for item in data
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }


def read_values(
    token: str, media_id: str, metrics: tuple[str, ...]
) -> dict[str, int | float | None]:
    """Each requested metric's value; a metric Meta leaves out is None, never 0."""
    answer = instagram_client._request(
        "GET",
        f"/{media_id}/insights",
        token,
        query={"metric": ",".join(metrics)},
        base=instagram_post._base(),
    )
    entries = _insight_entries(answer)
    return {name: _metric_value(entries[name]) if name in entries else None for name in metrics}


def _answer(
    media: Mapping[str, Any],
    media_id: str,
    label: str,
    values: Mapping[str, int | float | None],
) -> dict[str, Any]:
    """The JSON the capability writes: no token, the read time in UTC, one entry per metric."""
    permalink = media.get("permalink")
    return {
        "media_id": media_id,
        "permalink": permalink if isinstance(permalink, str) and permalink else None,
        "product_type": label,
        "read_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "metrics": [{"name": name, "value": value} for name, value in values.items()],
        "notes": list(NOTES),
    }


def _fetch(token: str, media_id: str) -> tuple[dict[str, Any], str, dict[str, int | float | None]]:
    """The media, its label and its metric values; a permission refusal names its fix."""
    try:
        media = _read_media(token, media_id)
        label, metrics = shape_of(media)
        values = read_values(token, media_id, metrics)
    except InstagramError as exc:
        _refuse_permission(exc)
        raise
    return media, label, values


def _verify_one(path: Path) -> dict[str, Any]:
    """One written metrics file passes when it parses as the answer with its metrics list."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = None
    passed = isinstance(document, dict) and isinstance(document.get("metrics"), list)
    return {
        "file": path.name,
        "passed": passed,
        "metrics": {"metrics": len(document.get("metrics", [])) if passed else 0},
        "thresholds": {},
        "verifier": CAPABILITY,
    }


def verify_answer(req: Request) -> dict[str, Any]:
    """The read-back of a metrics run: each written ``<name>.json`` must parse as the answer."""
    return {"assets": [_verify_one(Path(path)) for path in req.assets]}


def metrics_answer(req: Request) -> dict[str, Any]:
    """Write ``<name>.json`` with one published post's insights and answer its asset."""
    require_unified()
    name = str(req.inputs["name"])
    if not NAME.fullmatch(name):
        raise ValueError("name must be lowercase letters, digits and dashes")
    post = str(req.inputs["post"])
    media_id = resolve_media_id(post, req.piece_dir)
    token = instagram_post._token()
    media, label, values = _fetch(token, media_id)
    document = _answer(media, media_id, label, values)
    file = f"{name}.json"
    (req.out_dir / file).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return {
        "assets": [
            {
                "file": file,
                "name": name,
                "kind": "text",
                "mime": "application/json",
                "properties": {"media_id": media_id, "product_type": label},
                "params": {"post": post, "name": name},
                "seed": None,
                "inputs": [],
            }
        ]
    }
