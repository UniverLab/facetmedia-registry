"""The youtube edit capability: correct a published video without uploading it again.

The piece names the video (id or watch URL) and only the fields to change. The
snippet is written back whole, copied from the current one, so the category and
every unnamed field stay as they are. The video's address and status never move.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import youtube_client
import youtube_fields
import youtube_guard
from facet_runner_sdk import secret
from youtube_client import YouTubeError

NETWORK = "youtube"
TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 5000
SNIPPET_FIELDS = ("title", "description", "tags")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
ID_IN_URL = re.compile(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})")
SHORTS_URL = re.compile(
    r"^(?:https?://)?(?:www\.)?youtube\.com/shorts/([A-Za-z0-9_-]{11})(?:[/?#]|$)"
)
Creds = tuple[str, str, str]


def parse_target(value: Any) -> str:
    """Return the video id the piece names: a bare id or a watch, youtu.be or Shorts link."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("the piece names no video")
    text = value.strip()
    shorts = SHORTS_URL.match(text)
    if shorts:
        return shorts.group(1)
    found = ID_IN_URL.search(text)
    if found:
        return found.group(1)
    if VIDEO_ID.fullmatch(text):
        return text
    raise ValueError(
        f"video {text} is neither a YouTube video id, a watch URL, a youtu.be link "
        "nor a youtube.com/shorts/ link"
    )


@dataclass(frozen=True)
class Edit:
    """The fields one edit names; None means the piece does not name the field."""

    video: str
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    thumbnail: Path | None = None
    playlist: str | None = None
    playlist_remove: str | None = None
    captions: Path | None = None
    captions_language: str | None = None
    captions_remove_language: str | None = None

    def named(self) -> list[str]:
        """The names of the fields the piece sets, removes or replaces."""
        pairs = {
            "title": self.title,
            "description": self.description,
            "tags": self.tags,
            "thumbnail": self.thumbnail,
            "playlist": self.playlist,
            "playlist-remove": self.playlist_remove,
            "captions": self.captions,
            "captions-remove-language": self.captions_remove_language,
        }
        return [name for name, value in pairs.items() if value is not None]

    def permissions(self) -> list[str]:
        """Every edit writes through the signed-in channel, which needs youtube.force-ssl."""
        return [youtube_fields.PERMISSION_NAME] if self.named() else []


@dataclass(frozen=True)
class Line:
    """One field of the dry run: its value on YouTube now and the value it would become."""

    field: str
    old: str
    new: str
    changed: bool

    def text(self) -> str:
        if not self.changed:
            return f"{self.field}: kept ({self.old})"
        return f"{self.field}: {self.old} -> {self.new}"


@dataclass(frozen=True)
class Before:
    """What the network holds for the named fields, read before any write."""

    snippet: dict[str, Any]
    privacy: str
    members: dict[str, bool]
    tracks: dict[str, str]


def _text(inputs: dict[str, Any], key: str, limit: int) -> str | None:
    value = inputs.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    if key == "title" and not value.strip():
        raise ValueError("title must not be empty")
    if len(value) > limit:
        raise ValueError(f"{key} is over the {limit} limit")
    return value


def _file(piece_dir: Path, value: Any, field: str) -> Path | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"the piece has no {field}")
    path = Path(value)
    if not path.is_absolute():
        path = piece_dir / path
    if not path.is_file():
        raise ValueError(f"{field}: {path} is not a file")
    return path


def _captions(piece_dir: Path, value: Any) -> Path | None:
    path = _file(piece_dir, value, "captions")
    if path is not None:
        youtube_fields.captions_format(path)
    return path


def _language(inputs: dict[str, Any], key: str) -> str | None:
    value = inputs.get(key)
    return None if value is None else youtube_fields.language_tag(value, key)


def _check_combinations(edit: Edit) -> None:
    if edit.captions is None and edit.captions_language is not None:
        raise ValueError("captions-language needs captions")
    if edit.captions is not None and edit.captions_language is None:
        raise ValueError("captions need captions-language, the language of the file")
    if edit.playlist is not None and edit.playlist == edit.playlist_remove:
        raise ValueError("playlist and playlist-remove name the same playlist")
    language = edit.captions_language
    if language is not None and language == edit.captions_remove_language:
        raise ValueError("captions and captions-remove-language name the same language")


def parse(inputs: dict[str, Any], piece_dir: Path) -> Edit:
    """Validate the piece's edit fields; no network call."""
    edit = Edit(
        video=parse_target(inputs.get("video")),
        title=_text(inputs, "title", TITLE_LIMIT),
        description=_text(inputs, "description", DESCRIPTION_LIMIT),
        tags=youtube_fields.tag_list(inputs.get("tags")),
        thumbnail=_file(piece_dir, inputs.get("thumbnail"), "thumbnail"),
        playlist=youtube_fields.playlist_id(inputs.get("playlist"), "playlist"),
        playlist_remove=youtube_fields.playlist_id(
            inputs.get("playlist-remove"), "playlist-remove"
        ),
        captions=_captions(piece_dir, inputs.get("captions")),
        captions_language=_language(inputs, "captions-language"),
        captions_remove_language=_language(inputs, "captions-remove-language"),
    )
    _check_combinations(edit)
    return edit


def _creds() -> Creds:
    return secret("client-id"), secret("client-secret"), secret("refresh-token")


def _channel(creds: Creds) -> tuple[str, str]:
    """The signed-in channel's id and its label (handle, title or id)."""
    try:
        info = youtube_client.channel(*creds)
    except YouTubeError as exc:
        raise ValueError(f"the channel could not be read: {exc}") from exc
    return info.id, info.handle or info.title or info.id


def _owned_video(creds: Creds, video_id: str, channel_id: str) -> dict[str, Any]:
    """The video, refused unless it exists and is on the signed-in channel."""
    try:
        found = youtube_client.video_full(*creds, video_id)
    except YouTubeError as exc:
        raise ValueError(f"the video could not be read: {exc}") from exc
    snippet = found.get("snippet") if found else None
    if not isinstance(snippet, dict) or str(snippet.get("channelId") or "") != channel_id:
        raise ValueError(f"video {video_id} is not on the signed-in channel or does not exist")
    return found or {}


def _members(creds: Creds, video_id: str, edit: Edit) -> dict[str, bool]:
    playlists = {pl for pl in (edit.playlist, edit.playlist_remove) if pl is not None}
    members: dict[str, bool] = {}
    for playlist in sorted(playlists):
        try:
            found = youtube_client.playlist_video_ids(*creds, playlist)
        except YouTubeError as exc:
            raise ValueError(f"the playlist could not be read: {exc}") from exc
        members[playlist] = video_id in found
    return members


def _tracks(creds: Creds, video_id: str, edit: Edit) -> dict[str, str]:
    if edit.captions is None and edit.captions_remove_language is None:
        return {}
    try:
        return youtube_client.caption_tracks(*creds, video_id)
    except YouTubeError as exc:
        raise ValueError(f"the captions could not be read: {exc}") from exc


def _before(creds: Creds, edit: Edit, video: dict[str, Any]) -> Before:
    status = video.get("status") or {}
    return Before(
        snippet=dict(video.get("snippet") or {}),
        privacy=str(status.get("privacyStatus") or "private"),
        members=_members(creds, edit.video, edit),
        tracks=_tracks(creds, edit.video, edit),
    )


def _show(values: list[str]) -> str:
    return ", ".join(values) if values else "(none)"


def _snippet_lines(edit: Edit, snippet: dict[str, Any]) -> list[Line]:
    lines: list[Line] = []
    if edit.title is not None:
        old = str(snippet.get("title") or "")
        lines.append(Line("title", old, edit.title, old != edit.title))
    if edit.description is not None:
        old = str(snippet.get("description") or "")
        lines.append(Line("description", old, edit.description, old != edit.description))
    if edit.tags is not None:
        old_tags = [str(tag) for tag in snippet.get("tags") or []]
        lines.append(Line("tags", _show(old_tags), _show(edit.tags), old_tags != list(edit.tags)))
    return lines


def _playlist_lines(edit: Edit, members: dict[str, bool]) -> list[Line]:
    lines: list[Line] = []
    if edit.playlist is not None:
        member = members[edit.playlist]
        lines.append(
            Line(
                "playlist",
                "member" if member else "not a member",
                "member",
                not member,
            )
        )
    if edit.playlist_remove is not None:
        member = members[edit.playlist_remove]
        lines.append(
            Line(
                "playlist-remove",
                "member" if member else "not a member",
                "not a member",
                member,
            )
        )
    return lines


def _caption_lines(edit: Edit, tracks: dict[str, str]) -> list[Line]:
    lines: list[Line] = []
    if edit.captions is not None and edit.captions_language is not None:
        present = edit.captions_language in tracks
        lines.append(
            Line(
                f"captions ({edit.captions_language})",
                "present" if present else "absent",
                "replaced" if present else "added",
                True,
            )
        )
    language = edit.captions_remove_language
    if language is not None:
        present = language in tracks
        lines.append(
            Line(
                f"captions-remove ({language})",
                "present" if present else "absent",
                "removed" if present else "absent",
                present,
            )
        )
    return lines


def _lines(edit: Edit, before: Before) -> list[Line]:
    """Every named field as a line, changed or kept; a thumbnail is always a change."""
    lines = _snippet_lines(edit, before.snippet)
    if edit.thumbnail is not None:
        lines.append(Line("thumbnail", "(not read back)", edit.thumbnail.name, True))
    lines.extend(_playlist_lines(edit, before.members))
    lines.extend(_caption_lines(edit, before.tracks))
    return lines


def _refuse_empty(lines: list[Line]) -> None:
    if not any(line.changed for line in lines):
        raise ValueError("empty change: every named field already holds its value")


def _state(privacy: str) -> str:
    return "private" if privacy == "private" else "published"


def _public_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def dry_run(req: Any) -> dict[str, Any]:
    """Show each named field's value now and as it would become; writes nothing."""
    edit = parse(dict(req.inputs), req.piece_dir)
    try:
        creds = _creds()
    except KeyError as exc:
        raise ValueError(str(exc)) from exc
    channel_id, account = _channel(creds)
    if edit.playlist is not None:
        youtube_guard.require_playlist(creds, edit.playlist, channel_id)
    if edit.playlist_remove is not None:
        youtube_guard.require_playlist(creds, edit.playlist_remove, channel_id)
    video = _owned_video(creds, edit.video, channel_id)
    before = _before(creds, edit, video)
    lines = _lines(edit, before)
    _refuse_empty(lines)
    warnings = [line.text() for line in lines]
    missing = youtube_guard.missing_grant(creds, edit.permissions())
    if missing:
        warnings.append(
            f"permission missing: {', '.join(missing)}; run facet auth login youtube to grant it"
        )
    post: dict[str, Any] = {
        "text": "\n".join(line.text() for line in lines if line.changed),
        "account": account,
        "media": [],
        "warnings": [],
        "cost": None,
        "state": _state(before.privacy),
    }
    warnings.append("the dry run reads the video, its playlists and captions; it writes nothing")
    return {"posts": [post], "warnings": warnings}


def merged_snippet(current: dict[str, Any], edit: Edit) -> dict[str, Any]:
    """The whole current snippet with only the named title, description and tags replaced."""
    if not current.get("categoryId"):
        raise ValueError("the video has no category; the edit is refused")
    snippet = dict(current)
    if edit.title is not None:
        snippet["title"] = edit.title
    if edit.description is not None:
        snippet["description"] = edit.description
    if edit.tags is not None:
        snippet["tags"] = list(edit.tags)
    return snippet


def _step(warnings: list[str], label: str, action: Callable[[], Any]) -> None:
    """Run one write; a failure becomes a receipt warning and the other steps still run."""
    try:
        action()
    except YouTubeError as exc:
        warnings.append(f"{label} failed: {exc}")


def _write_captions(
    creds: Creds, edit: Edit, video_id: str, tracks: dict[str, str], warnings: list[str]
) -> None:
    language = edit.captions_language
    if edit.captions is not None and language is not None:
        path = edit.captions
        if language in tracks:
            track = tracks[language]
            _step(
                warnings,
                "captions update",
                lambda: youtube_client.update_caption(*creds, track, path),
            )
        else:
            _step(
                warnings,
                "captions upload",
                lambda: youtube_client.upload_captions(*creds, video_id, path, language),
            )
    removal = edit.captions_remove_language
    if removal is None:
        return
    if removal in tracks:
        track = tracks[removal]
        _step(
            warnings,
            "captions removal",
            lambda: youtube_client.delete_caption(*creds, track),
        )
    else:
        warnings.append(f"captions-remove ({removal}): no uploaded track in that language")


def _write_all(
    creds: Creds, edit: Edit, video: dict[str, Any], before: Before, lines: list[Line]
) -> list[str]:
    """The writes in order: snippet, thumbnail, playlist add, playlist remove, captions."""
    warnings: list[str] = []
    if any(line.changed for line in lines if line.field in SNIPPET_FIELDS):
        snippet = merged_snippet(dict(video.get("snippet") or {}), edit)
        _step(
            warnings,
            "video update",
            lambda: youtube_client.update_snippet(*creds, edit.video, snippet),
        )
    if edit.thumbnail is not None:
        thumb = edit.thumbnail
        _step(
            warnings,
            "thumbnail upload",
            lambda: youtube_client.set_thumbnail(*creds, edit.video, thumb),
        )
    if edit.playlist is not None and not before.members[edit.playlist]:
        playlist = edit.playlist
        _step(
            warnings,
            "playlist add",
            lambda: youtube_client.add_to_playlist(*creds, playlist, edit.video),
        )
    if edit.playlist_remove is not None and before.members[edit.playlist_remove]:
        playlist = edit.playlist_remove
        _step(
            warnings,
            "playlist remove",
            lambda: youtube_client.remove_from_playlist(*creds, playlist, edit.video),
        )
    _write_captions(creds, edit, edit.video, before.tracks, warnings)
    return warnings


def _changes(lines: list[Line]) -> list[dict[str, str]]:
    return [
        {"field": line.field, "old": line.old, "new": line.new} for line in lines if line.changed
    ]


def _expected(edit: Edit) -> dict[str, str]:
    """What the read-back must find for each named field, in the same form verify reads it."""
    expected: dict[str, str] = {}
    if edit.title is not None:
        expected["title"] = edit.title
    if edit.description is not None:
        expected["description"] = edit.description
    if edit.tags is not None:
        expected["tags"] = json.dumps(list(edit.tags))
    if edit.thumbnail is not None:
        expected["thumbnail"] = "set"
    if edit.playlist is not None:
        expected["playlist"] = f"{edit.playlist}=in"
    if edit.playlist_remove is not None:
        expected["playlist-remove"] = f"{edit.playlist_remove}=out"
    if edit.captions_language is not None and edit.captions is not None:
        expected["captions-language"] = f"{edit.captions_language}=in"
    if edit.captions_remove_language is not None:
        expected["captions-remove-language"] = f"{edit.captions_remove_language}=out"
    return expected


def run(req: Any) -> dict[str, Any]:
    """Apply the named fields to the video, then receipt them; the video is never re-uploaded."""
    edit = parse(dict(req.inputs), req.piece_dir)
    creds = _creds()
    channel_id, account = _channel(creds)
    missing = youtube_guard.missing_grant(creds, edit.permissions())
    if missing:
        raise ValueError(
            f"the sign-in lacks {', '.join(missing)}; run facet auth login youtube, then run again"
        )
    if edit.playlist is not None:
        youtube_guard.require_playlist(creds, edit.playlist, channel_id)
    if edit.playlist_remove is not None:
        youtube_guard.require_playlist(creds, edit.playlist_remove, channel_id)
    video = _owned_video(creds, edit.video, channel_id)
    before = _before(creds, edit, video)
    lines = _lines(edit, before)
    _refuse_empty(lines)
    warnings = _write_all(creds, edit, video, before, lines)
    url = _public_url(edit.video)
    post: dict[str, Any] = {
        "id": edit.video,
        "url": url,
        "posts": [{"id": edit.video, "url": url}],
        "network": NETWORK,
        "account": account,
        "action": "edit",
        "state": _state(before.privacy),
        "cost": None,
        "changes": _changes(lines),
        "expected": _expected(edit),
    }
    if warnings:
        post["warnings"] = warnings
    return {"post": post}


def _expected_of(post: dict[str, Any]) -> dict[str, str]:
    value = post.get("expected")
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("the receipt holds a bad expected block")
    return {str(name): str(found) for name, found in value.items()}


def _flag(present: bool) -> str:
    return "in" if present else "out"


def _stored(
    creds: Creds,
    video_id: str,
    snippet: dict[str, Any],
    expected: dict[str, str],
    post: dict[str, Any],
) -> dict[str, str]:
    """What the network holds for each expected field, in the same form as the expected value."""
    stored: dict[str, str] = {}
    for field, want in expected.items():
        if field in ("title", "description"):
            stored[field] = str(snippet.get(field) or "")
        elif field == "tags":
            stored[field] = json.dumps([str(tag) for tag in snippet.get("tags") or []])
        elif field == "thumbnail":
            failed = any(
                str(w).startswith("thumbnail upload failed") for w in post.get("warnings") or []
            )
            stored[field] = "failed" if failed else "set"
        elif field in ("playlist", "playlist-remove"):
            playlist = want.rsplit("=", 1)[0]
            members = _read(youtube_client.playlist_video_ids, *creds, playlist)
            stored[field] = f"{playlist}={_flag(video_id in members)}"
        else:
            language = want.rsplit("=", 1)[0]
            tracks = _read(youtube_client.caption_tracks, *creds, video_id)
            stored[field] = f"{language}={_flag(language in tracks)}"
    return stored


def _read(action: Callable[..., Any], *args: Any) -> Any:
    try:
        return action(*args)
    except YouTubeError as exc:
        raise ValueError(f"the read-back failed: {exc}") from exc


def _checks(
    expected: dict[str, str], stored: dict[str, str], changes: dict[str, str]
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    for field, want in expected.items():
        found = stored.get(field, "")
        ok = found == want
        checks.append({"field": field, "expected": want, "ok": ok})
        if not ok:
            old = changes.get(field)
            was = f" (was {old})" if old is not None else ""
            raise ValueError(
                f"the network holds a different {field}{was}: expected {want}, found {found}"
            )
    return checks


def _video_id(receipt: dict[str, Any]) -> str:
    """The video id the receipt names: posts[0].id, the place the core's receipt keeps it."""
    posts = receipt.get("posts")
    if not isinstance(posts, list) or not posts:
        return ""
    first = posts[0]
    if not isinstance(first, dict):
        return ""
    value = first.get("id")
    return value if isinstance(value, str) else ""


def verify(req: Any) -> dict[str, Any]:
    """Read the video back and compare each named field with what the receipt says it became."""
    post = dict(req.post)
    video_id = _video_id(post)
    if not video_id:
        raise ValueError("the receipt names no video id")
    creds = _creds()
    video = _read(youtube_client.video_full, *creds, video_id)
    if video is None:
        raise ValueError(f"the network holds no video {video_id}")
    snippet = video.get("snippet") or {}
    expected = _expected_of(post)
    stored = _stored(creds, video_id, snippet, expected, post)
    olds = {
        str(c.get("field")): str(c.get("old"))
        for c in post.get("changes") or []
        if isinstance(c, dict)
    }
    checks = _checks(expected, stored, olds)
    return {"state": str(post.get("state") or ""), "media": [], "checks": checks}


def preview(req: Any) -> dict[str, Any]:
    """Write the preview JSON the viewer shows: each changed field, old to new, with the link."""
    if not req.assets:
        raise ValueError("preview needs the receipt")
    receipt = json.loads(req.assets[0].read_text(encoding="utf-8"))
    changes = receipt.get("changes") or []
    text = "\n".join(f"{c['field']}: {c['old']} -> {c['new']}" for c in changes)
    network = str(receipt.get("network", NETWORK))
    account = str(receipt.get("account", ""))
    video_id = _video_id(receipt)
    data = {
        "preview": 1,
        "kind": "post",
        "summary": f"edit of video {video_id} on {network} as {account}"[:160],
        "network": network,
        "account": account,
        "state": str(receipt.get("state", "private")),
        "images": [],
        "posts": [{"text": text, "url": str(receipt.get("url") or ""), "media": []}],
    }
    name = f"{req.assets[0].name}.preview.json"
    (req.out_dir / name).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
    return {"assets": [{"file": name}]}
