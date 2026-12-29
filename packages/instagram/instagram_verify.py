"""The instagram read-back: ``verify`` answers the receipt's post from what Instagram holds.

Facet calls ``verify`` right after a send and again from ``facet check``. The
answer names the state Instagram reports for the media the receipt's post id
names, and one media entry per file Instagram holds: one for a single image
or a reel, one per child for a carousel. A media id that does not exist yet
(Meta's code 100, subcode 33) answers ``processing``; facet's contract decides
when that settles or fails. A caption that differs from the piece's caption
answers ``unknown``, so facet fails the verification.

Requires: the instagram_client and instagram_post modules beside this one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import instagram_client
import instagram_post
from facet_runner_sdk import Request
from instagram_client import InstagramError

#: The Graph error code and subcode Meta answers for a media id that does not exist yet.
MISSING_CODE = 100
MISSING_SUBCODE = 33


def _base() -> str:
    """The API host the read-back goes through: the old method's host, as publishing does."""
    return instagram_client.legacy_base()


#: The media type of a carousel: its media list is its children, not itself.
CAROUSEL = "CAROUSEL_ALBUM"
#: The fields the media read asks for.
MEDIA_FIELDS = "permalink,media_type,caption"
#: The fields the children read asks for.
CHILD_FIELDS = "id"


def _entry(file: str) -> dict[str, Any]:
    """One media entry: the file's id and no alt text (the read-back carries none)."""
    return {"file": file, "alt": None}


def _is_missing(exc: InstagramError) -> bool:
    """True when Meta answers that the media does not exist yet."""
    return exc.code == MISSING_CODE and exc.subcode == MISSING_SUBCODE


def _post_id(req: Request) -> str:
    """The receipt's first post id; refused when the receipt names none."""
    posts = req.post.get("posts")
    if not isinstance(posts, list) or not posts or not isinstance(posts[0], dict):
        raise ValueError("the receipt names no posts")
    post_id = posts[0].get("id")
    if not isinstance(post_id, str) or not post_id:
        raise ValueError("the receipt names no posts")
    return post_id


def _normalize(text: object) -> str:
    """A caption for comparison: CRLF as LF, outer whitespace stripped; non-text is empty."""
    if not isinstance(text, str):
        return ""
    return text.replace("\r\n", "\n").strip()


def _read_media(token: str, post_id: str) -> dict[str, Any] | None:
    """The media's fields, or None while Instagram does not hold the media yet."""
    try:
        return instagram_client._request(
            "GET", f"/{post_id}", token, query={"fields": MEDIA_FIELDS}, base=_base()
        )
    except InstagramError as exc:
        if _is_missing(exc):
            return None
        raise


def _child_ids(token: str, post_id: str) -> list[str] | None:
    """The carousel's child ids, or None while Instagram does not hold them yet."""
    try:
        answer = instagram_client._request(
            "GET", f"/{post_id}/children", token, query={"fields": CHILD_FIELDS}, base=_base()
        )
    except InstagramError as exc:
        if _is_missing(exc):
            return None
        raise
    data = answer.get("data")
    if not isinstance(data, list) or not all(
        isinstance(child, dict) and isinstance(child.get("id"), str) for child in data
    ):
        raise ValueError("Instagram's children answer is not a list of media ids")
    return [child["id"] for child in data]


def _media_entries(
    token: str, post_id: str, media: Mapping[str, Any]
) -> list[dict[str, Any]] | None:
    """One entry per file Instagram holds, or None while a carousel's children are missing."""
    if media.get("media_type") != CAROUSEL:
        return [_entry(post_id)]
    children = _child_ids(token, post_id)
    if children is None:
        return None
    return [_entry(child) for child in children]


def _caption_matches(media: Mapping[str, Any], inputs: Mapping[str, Any]) -> bool:
    """Whether Instagram's caption is the piece's. Without a piece caption there is nothing to
    compare: facet's check reads back with no inputs, so only a send's read-back compares."""
    if "caption" not in inputs:
        return True
    return _normalize(media.get("caption")) == _normalize(inputs["caption"])


def _processing(post_id: str) -> dict[str, Any]:
    """The answer while Instagram does not hold the media: the receipt's id, processing."""
    return {"state": "processing", "media": [_entry(post_id)]}


def verify_answer(req: Request) -> dict[str, Any]:
    """The read-back answer for the receipt's post; the token never leaves this call."""
    post_id = _post_id(req)
    if req.post.get("state") == "unknown":
        return {"state": "unknown", "media": [_entry(post_id)]}
    token = instagram_post._token()
    media = _read_media(token, post_id)
    if media is None:
        return _processing(post_id)
    permalink = media.get("permalink")
    if not isinstance(permalink, str) or not permalink:
        return _processing(post_id)
    entries = _media_entries(token, post_id, media)
    if entries is None:
        return _processing(post_id)
    state = "unknown" if not _caption_matches(media, req.inputs) else "published"
    return {"state": state, "media": entries}
