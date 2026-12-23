"""The youtube package runner: upload one video, then read it back."""

from __future__ import annotations

import json
import sys
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import video_meta
import youtube_client
import youtube_fields
from facet_runner_sdk import Request, Runner, secret
from video_meta import SHORTS_MAX_S
from youtube_client import YouTubeError

runner = Runner()

NETWORK = "youtube"
TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 5000
THUMBNAIL_LIMIT = 2 * 1024 * 1024
UNREAD_ACCOUNT = "@not-read"


def _manifest() -> dict[str, Any]:
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _tool() -> dict[str, str]:
    manifest = _manifest()
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def _resolve_path(req: Request, value: Any, field: str, required: bool = True) -> Path | None:
    if value is None:
        if required:
            raise ValueError(f"the piece has no {field}")
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"the piece has no {field}")
    path = Path(value)
    if not path.is_absolute():
        path = req.piece_dir / path
    return path


def _inputs(req: Request) -> dict[str, Any]:
    return dict(req.inputs)


def _text(title: Any, description: Any) -> str:
    if not isinstance(title, str):
        raise ValueError("the piece has no title")
    if not isinstance(description, str):
        raise ValueError("the piece has no description")
    return f"{title}\n\n{description}"


def _tags(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("tags must be a list")
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict) and isinstance(item.get("tag"), str):
            out.append(item["tag"])
        else:
            raise ValueError("each tag must be a string or an object with tag")
    return out


def _privacy(value: Any) -> str:
    if value is None:
        return "private"
    if not isinstance(value, str) or value not in {"private", "unlisted", "public"}:
        raise ValueError("privacy must be private, unlisted or public")
    return value


def _publish_at(inputs: dict[str, Any], privacy: str) -> str | None:
    value = inputs.get("publish-at")
    if value is None:
        return None
    if privacy != "private":
        raise ValueError("publish-at needs privacy private")
    if not isinstance(value, str):
        raise ValueError("invalid publish-at (ISO 8601 UTC ending in Z)")
    try:
        moment = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError("invalid publish-at (ISO 8601 UTC ending in Z)") from exc
    if moment < datetime.now(UTC) + timedelta(seconds=60):
        raise ValueError("publish-at must be at least a minute ahead")
    return value


def _state_for_privacy(privacy: str, publish_at: str | None = None) -> str:
    if publish_at is not None:
        return "scheduled"
    return "private" if privacy == "private" else "published"


def _is_synthetic(req: Request, inputs: dict[str, Any]) -> bool:
    if bool(inputs.get("synthetic", False)):
        return True
    for source in getattr(req, "sources", []) or []:
        if isinstance(source, dict) and source.get("generated"):
            return True
        generated = getattr(source, "generated", None)
        if generated:
            return True
    return False


def _warnings(
    req: Request, inputs: dict[str, Any], info: video_meta.VideoInfo | None
) -> tuple[list[str], list[str]]:
    title = inputs.get("title")
    description = inputs.get("description")
    post_warnings: list[str] = []
    if isinstance(title, str) and len(title) > TITLE_LIMIT:
        post_warnings.append(f"title is {len(title)} characters, over the {TITLE_LIMIT} limit")
    if isinstance(description, str) and len(description) > DESCRIPTION_LIMIT:
        post_warnings.append(
            f"description is {len(description)} characters, over the {DESCRIPTION_LIMIT} limit"
        )
    video = _resolve_path(req, inputs.get("video"), "video", required=True)
    if video is None or not video.is_file():
        raise ValueError(f"video: {video} is not a file")
    if info is not None and info.height > info.width and info.duration_s <= SHORTS_MAX_S:
        post_warnings.append("a vertical video under 180 s will become a Short")
    thumb = _resolve_path(req, inputs.get("thumbnail"), "thumbnail", required=False)
    if thumb is not None and not thumb.is_file():
        raise ValueError(f"thumbnail: {thumb} is not a file")
    if thumb is not None:
        try:
            size = thumb.stat().st_size
        except OSError as exc:
            raise ValueError(f"thumbnail: {thumb} cannot be read") from exc
        if size > THUMBNAIL_LIMIT:
            post_warnings.append(
                f"thumbnail {thumb.name} is {size} bytes, over the {THUMBNAIL_LIMIT} limit"
            )
    privacy = _privacy(inputs.get("privacy"))
    synthetic = _is_synthetic(req, inputs)
    made_for_kids = inputs.get("made-for-kids")
    category = inputs.get("category")
    tags = _tags(inputs.get("tags"))
    notify = bool(inputs.get("notify-subscribers", True))
    group = [
        f"privacy: {privacy}",
        f"synthetic: {'yes' if synthetic else 'no'}",
        f"made for kids: {'yes' if bool(made_for_kids) else 'no'}",
        f"category: {category}",
        f"tags: {', '.join(tags) if tags else '(none)'}",
        f"notify subscribers: {'yes' if notify else 'no'}",
    ]
    return post_warnings, group


@runner.verb("dry-run")
def dry_run(req: Request) -> dict[str, Any]:
    inputs = _inputs(req)
    title = inputs.get("title")
    description = inputs.get("description")
    if not isinstance(title, str) or not title:
        raise ValueError("the piece has no title")
    if not isinstance(description, str):
        raise ValueError("the piece has no description")
    if not isinstance(inputs.get("category"), str) or not inputs.get("category"):
        raise ValueError("the piece has no category")
    if "made-for-kids" not in inputs or not isinstance(inputs.get("made-for-kids"), bool):
        raise ValueError("made-for-kids is required")
    video = _resolve_path(req, inputs.get("video"), "video", required=True)
    assert video is not None
    info = video_meta.probe(video)
    post_warnings, group = _warnings(req, inputs, info)
    media = [str(video)]
    thumb = _resolve_path(req, inputs.get("thumbnail"), "thumbnail", required=False)
    if thumb is not None:
        media.append(str(thumb))
    privacy = _privacy(inputs.get("privacy"))
    publish_at = _publish_at(inputs, privacy)
    fields = _fields(req, inputs)
    checks = _dry_grant_lines(fields)
    post = {
        "text": _text(title, description),
        "account": UNREAD_ACCOUNT,
        "media": media,
        "warnings": post_warnings,
        "cost": None,
        "state": _state_for_privacy(privacy, publish_at),
    }
    note = (
        "uses the documented upload limits; the dry run only reads the playlist and the grant"
        if fields.playlist or fields.permissions()
        else "uses the documented upload limits; the dry run makes no network call"
    )
    warnings = [
        *group,
        f"publish-at: {publish_at or '(none)'}",
        *_field_lines(fields),
        *checks,
        *_dry_missing(),
        note,
    ]
    return {"posts": [post], "warnings": warnings}


def _fields(req: Request, inputs: dict[str, Any]) -> youtube_fields.Fields:
    captions = _resolve_path(req, inputs.get("captions"), "captions", required=False)
    return youtube_fields.parse(inputs, captions)


def _field_lines(fields: youtube_fields.Fields) -> list[str]:
    lines = []
    if fields.language:
        lines.append(f"language: {fields.language}")
    if fields.audio_language:
        lines.append(f"audio-language: {fields.audio_language}")
    if fields.playlist:
        lines.append(f"playlist: {fields.playlist}")
    if fields.captions is not None:
        lines.append(f"captions: {fields.captions.name} ({fields.captions_language})")
    perms = fields.permissions()
    needs = f"{youtube_fields.PERMISSION_NAME} for playlist and captions" if perms else "none"
    lines.append(f"permission: {needs}")
    return lines


def _dry_grant_lines(fields: youtube_fields.Fields) -> list[str]:
    """The owner and grant checks of the dry run: reads only, never writes."""
    if fields.playlist is None and not fields.permissions():
        return []
    try:
        creds = _client_secrets()
    except KeyError:
        return ["playlist owner and permission are checked once the secrets are stored"]
    try:
        channel_id = youtube_client.channel(*creds).id
    except YouTubeError as exc:
        raise ValueError(f"the channel could not be read: {exc}") from exc
    lines = []
    if fields.playlist is not None:
        _require_playlist(creds, fields.playlist, channel_id)
        lines.append(f"playlist {fields.playlist} belongs to this channel")
    missing = _missing_grant(creds, fields)
    if missing:
        lines.append(
            f"permission missing: {', '.join(missing)}; run facet auth login youtube to grant it"
        )
    return lines


def _require_playlist(creds: tuple[str, str, str], playlist: str, channel_id: str) -> None:
    try:
        owner = youtube_client.playlist_channel_id(*creds, playlist)
    except YouTubeError as exc:
        raise ValueError(f"the playlist could not be read: {exc}") from exc
    if owner is None:
        raise ValueError(f"playlist {playlist} does not exist")
    if owner != channel_id:
        raise ValueError(f"playlist {playlist} does not belong to the channel")


def _missing_grant(creds: tuple[str, str, str], fields: youtube_fields.Fields) -> list[str]:
    """The permissions the fields need that the sign-in does not hold."""
    perms = fields.permissions()
    if not perms:
        return []
    try:
        granted = youtube_client.granted_scopes(*creds)
    except YouTubeError as exc:
        raise ValueError(f"the permissions could not be read: {exc}") from exc
    return [] if youtube_fields.FORCE_SSL in granted else perms


def _missing(names: list[str]) -> list[str]:
    """Each absent secret as its fix, so a dry run names what is missing."""
    absent = []
    for name in names:
        try:
            secret(name)
        except KeyError:
            absent.append(f"secret {name} is not set; run facet secret set youtube {name}")
    return absent


def _dry_missing() -> list[str]:
    """The dry run's missing-secret warnings, empty when all are stored."""
    return _missing(["client-id", "client-secret", "refresh-token"])


def _client_secrets() -> tuple[str, str, str]:
    return secret("client-id"), secret("client-secret"), secret("refresh-token")


def _channel_label(info: youtube_client.ChannelInfo) -> str:
    return info.handle or info.title or info.id


def _channel_display(info: youtube_client.ChannelInfo) -> str:
    handle = info.handle or "(no handle)"
    return f"{info.title} ({handle})"


def _public_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def _upload_body(
    title: str,
    description: str,
    inputs: dict[str, Any],
    privacy: str,
    made_for_kids: bool,
    synthetic: bool,
    publish_at: str | None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": _tags(inputs.get("tags")),
            "categoryId": str(inputs.get("category")),
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": made_for_kids,
            "containsSyntheticMedia": synthetic,
        },
    }
    if publish_at is not None:
        body["status"]["publishAt"] = publish_at
    return body


def _upload_checks(inputs: dict[str, Any]) -> None:
    title = inputs.get("title")
    description = inputs.get("description")
    category = inputs.get("category")
    if not isinstance(title, str) or not title:
        raise ValueError("the piece has no title")
    if not isinstance(description, str):
        raise ValueError("the piece has no description")
    if not isinstance(category, str) or not category:
        raise ValueError("the piece has no category")
    if "made-for-kids" not in inputs or not isinstance(inputs.get("made-for-kids"), bool):
        raise ValueError("made-for-kids is required")
    if len(title) > TITLE_LIMIT:
        raise ValueError(f"title is over the {TITLE_LIMIT} limit")
    if len(description) > DESCRIPTION_LIMIT:
        raise ValueError(f"description is over the {DESCRIPTION_LIMIT} limit")


def _languages(body: dict[str, Any], fields: youtube_fields.Fields) -> None:
    snippet = body["snippet"]
    if fields.language:
        snippet["defaultLanguage"] = fields.language
    if fields.audio_language:
        snippet["defaultAudioLanguage"] = fields.audio_language


def _refuse_before_upload(
    creds: tuple[str, str, str], fields: youtube_fields.Fields, channel_id: str
) -> None:
    if fields.playlist is not None:
        _require_playlist(creds, fields.playlist, channel_id)
    missing = _missing_grant(creds, fields)
    if missing:
        raise ValueError(
            f"the sign-in lacks {', '.join(missing)}; run facet auth login youtube, then run again"
        )


def _attach(
    creds: tuple[str, str, str],
    video_id: str,
    thumb: Path | None,
    fields: youtube_fields.Fields,
) -> list[str]:
    """The steps after the upload; each failure is a warning, the receipt stays."""
    warnings: list[str] = []
    if thumb is not None:
        try:
            youtube_client.set_thumbnail(*creds, video_id, thumb)
        except YouTubeError as exc:
            warnings.append(f"thumbnail upload failed: {exc}")
    if fields.playlist is not None:
        try:
            youtube_client.add_to_playlist(*creds, fields.playlist, video_id)
        except YouTubeError as exc:
            warnings.append(f"playlist add failed: {exc}")
    if fields.captions is not None and fields.captions_language:
        try:
            youtube_client.upload_captions(
                *creds, video_id, fields.captions, fields.captions_language
            )
        except YouTubeError as exc:
            warnings.append(f"captions upload failed: {exc}")
    return warnings


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    inputs = _inputs(req)
    _upload_checks(inputs)
    video = _resolve_path(req, inputs.get("video"), "video", required=True)
    assert video is not None
    if not video.is_file():
        raise ValueError(f"video: {video} is not a file")
    thumb = _resolve_path(req, inputs.get("thumbnail"), "thumbnail", required=False)
    if thumb is not None and not thumb.is_file():
        raise ValueError(f"thumbnail: {thumb} is not a file")
    privacy = _privacy(inputs.get("privacy"))
    publish_at = _publish_at(inputs, privacy)
    synthetic = _is_synthetic(req, inputs)
    made_for_kids = bool(inputs.get("made-for-kids"))
    notify = bool(inputs.get("notify-subscribers", True))
    fields = _fields(req, inputs)
    body = _upload_body(
        inputs["title"],
        inputs["description"],
        inputs,
        privacy,
        made_for_kids,
        synthetic,
        publish_at,
    )
    _languages(body, fields)
    client_id, client_secret, refresh_token = _client_secrets()
    creds = (client_id, client_secret, refresh_token)
    try:
        channel_info = youtube_client.channel(client_id, client_secret, refresh_token)
        account = _channel_label(channel_info)
    except YouTubeError as exc:
        raise ValueError(f"the channel could not be read: {exc}") from exc
    _refuse_before_upload(creds, fields, channel_info.id)
    try:
        video_id = youtube_client.upload_video(
            client_id, client_secret, refresh_token, video, body, notify
        )
    except YouTubeError as exc:
        raise ValueError(f"upload failed: {exc}") from exc
    warnings = _attach(creds, video_id, thumb, fields)
    state = _state_for_privacy(privacy, publish_at)
    post: dict[str, Any] = {
        "network": NETWORK,
        "account": account,
        "state": state,
        "posts": [{"id": video_id, "url": _public_url(video_id)}],
        "cost": None,
    }
    if fields.expected():
        post["expected"] = fields.expected()
    if warnings:
        post["warnings"] = warnings
    return {"tool": _tool(), "post": post}


def _privacy_matches_receipt(privacy_status: str, receipt_state: str, publish_at: str = "") -> bool:
    if receipt_state == "private":
        return privacy_status == "private"
    if receipt_state == "published":
        return privacy_status in {"public", "unlisted"}
    if receipt_state == "scheduled":
        return privacy_status == "public" or (privacy_status == "private" and bool(publish_at))
    return privacy_status == receipt_state


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    refs = req.post.get("posts")
    if not isinstance(refs, list) or not refs:
        raise ValueError("the receipt names no posts")
    first = refs[0]
    if not isinstance(first, dict) or not isinstance(first.get("id"), str):
        raise ValueError("the receipt names no video id")
    video_id = str(first["id"])
    client_id, client_secret, refresh_token = _client_secrets()
    creds = (client_id, client_secret, refresh_token)
    try:
        state = youtube_client.video_state(client_id, client_secret, refresh_token, video_id)
    except YouTubeError as exc:
        msg = str(exc).lower()
        if "not found" in msg:
            raise ValueError(f"the network holds no video {video_id}") from exc
        raise ValueError(f"the read-back failed: {exc}") from exc
    status = state.get("status") or {}
    processing = state.get("processingDetails") or {}
    privacy_status = str(status.get("privacyStatus") or "")
    receipt_state = str(req.post.get("state") or "")
    if not _privacy_matches_receipt(
        privacy_status, receipt_state, str(status.get("publishAt") or "")
    ):
        raise ValueError("the network holds a different privacy")
    upload_status = str(status.get("uploadStatus") or "")
    if upload_status in {"failed", "rejected", "deleted"}:
        raise ValueError(f"processing did not succeed: uploadStatus {upload_status}")
    processing_status = str(processing.get("processingStatus") or "")
    if processing_status in {"failed", "terminated"}:
        raise ValueError(f"processing did not succeed: processingStatus {processing_status}")
    sources = getattr(req, "sources", []) or []
    media = [{"file": f"{video_id}.video", "alt": None} for _ in sources]
    result: dict[str, Any] = {"state": receipt_state, "media": media}
    expected = _expected_of(req)
    if expected:
        result["checks"] = _check_fields(expected, _stored(creds, video_id, expected))
    return result


def _expected_of(req: Request) -> dict[str, str]:
    value = req.post.get("expected")
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("the receipt holds a bad expected block")
    return {str(name): str(found) for name, found in value.items()}


def _read(action: Callable[[], Any]) -> Any:
    try:
        return action()
    except YouTubeError as exc:
        raise ValueError(f"the read-back failed: {exc}") from exc


def _stored(
    creds: tuple[str, str, str], video_id: str, expected: dict[str, str]
) -> dict[str, str | bool]:
    """What the network holds for each expected field: a language, or whether it is there."""
    stored: dict[str, str | bool] = {}
    if "language" in expected or "audio-language" in expected:
        snippet = _read(lambda: youtube_client.video_snippet(*creds, video_id))
        stored["language"] = str(snippet.get("defaultLanguage") or "")
        stored["audio-language"] = str(snippet.get("defaultAudioLanguage") or "")
    if "playlist" in expected:
        members = _read(lambda: youtube_client.playlist_video_ids(*creds, expected["playlist"]))
        stored["playlist"] = video_id in members
    if "captions-language" in expected:
        languages = _read(lambda: youtube_client.caption_languages(*creds, video_id))
        stored["captions-language"] = expected["captions-language"] in languages
    return stored


def _check_fields(expected: dict[str, str], stored: dict[str, str | bool]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    for field, want in expected.items():
        found = stored.get(field, "")
        ok = found if isinstance(found, bool) else found.lower() == want.lower()
        checks.append({"field": field, "expected": want, "ok": ok})
        if not ok:
            raise ValueError(f"the network holds a different {field}: expected {want}")
    return checks


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    if not req.assets:
        raise ValueError("preview needs the receipt")
    receipt = json.loads(req.assets[0].read_text(encoding="utf-8"))
    inputs = _inputs(req)
    title = inputs.get("title")
    description = inputs.get("description")
    if not isinstance(title, str) or not isinstance(description, str):
        raise ValueError("the piece has no title or description")
    refs = receipt.get("posts")
    if not isinstance(refs, list) or not refs or not isinstance(refs[0], dict):
        raise ValueError("the receipt holds no post")
    url = refs[0].get("url")
    if not isinstance(url, str):
        raise ValueError("the receipt names no url")
    images: list[str] = []
    media: list[dict[str, Any]] = []
    video = _resolve_path(req, inputs.get("video"), "video", required=False)
    if video is not None:
        images.append(video.name)
        media.append({"file": video.name, "alt": None})
    thumb = _resolve_path(req, inputs.get("thumbnail"), "thumbnail", required=False)
    if thumb is not None:
        images.append(thumb.name)
        media.append({"file": thumb.name, "alt": None})
    network = str(receipt.get("network", NETWORK))
    account = str(receipt.get("account", ""))
    state = str(receipt.get("state", "private"))
    data = {
        "preview": 1,
        "kind": "post",
        "summary": f"1 video on {network} as {account}, {state}"[:160],
        "network": network,
        "account": account,
        "state": state,
        "images": images,
        "posts": [{"text": _text(title, description), "url": url, "media": media}],
    }
    name = f"{req.assets[0].name}.preview.json"
    (req.out_dir / name).write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
    return {"assets": [{"file": name}]}


def _check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def _doctor_imports() -> dict[str, Any]:
    if not callable(youtube_client.channel):
        return _check("imports", False, "the YouTube client is missing", "facet pull youtube")
    return _check("imports", True, "client and probe answer")


def _missing_secret(name: str) -> str | None:
    try:
        secret(name)
    except KeyError as exc:
        return str(exc)
    return None


def _doctor_secrets() -> list[dict[str, Any]]:
    checks = []
    for name in ("client-id", "client-secret", "refresh-token"):
        missing = _missing_secret(name)
        if missing is None:
            checks.append(_check(name, True, f"{name} is stored"))
        else:
            checks.append(_check(name, False, f"{name} is not stored", missing))
    return checks


def _doctor_session() -> dict[str, Any]:
    try:
        client_id, client_secret, refresh_token = _client_secrets()
    except KeyError as exc:
        return _check("session", False, str(exc), "facet auth youtube")
    try:
        info = youtube_client.channel(client_id, client_secret, refresh_token)
    except YouTubeError as exc:
        return _check(
            "session",
            False,
            f"token check failed: {exc}",
            "facet auth youtube",
        )
    return _check(
        "session",
        True,
        f"token works for channel {_channel_display(info)}",
    )


def _doctor_permission() -> dict[str, Any]:
    fix = "facet auth login youtube"
    try:
        creds = _client_secrets()
        granted = youtube_client.granted_scopes(*creds)
    except (KeyError, YouTubeError) as exc:
        return _check("permission", False, f"grant check failed: {exc}", fix)
    if youtube_fields.FORCE_SSL in granted:
        return _check("permission", True, "youtube.force-ssl is granted for playlists and captions")
    return _check(
        "permission",
        False,
        "youtube.force-ssl is not granted: playlists and captions need it, uploads do not",
        fix,
    )


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    checks = [_doctor_imports(), *_doctor_secrets()]
    if req.depth == "full":
        checks.append(_doctor_session())
        checks.append(_doctor_permission())
    return {"checks": checks}


@runner.verb("auth")
def auth(req: Request) -> dict[str, Any]:
    try:
        client_id = secret("client-id")
        client_secret = secret("client-secret")
    except KeyError as exc:
        raise ValueError(str(exc)) from exc
    try:
        secrets = youtube_client.authorize(client_id, client_secret)
    except YouTubeError as exc:
        raise ValueError(str(exc)) from exc
    return {"secrets": secrets}


runner.main()
