"""Thin YouTube Data API v3 client for facet's youtube package.

Google libraries are imported lazily so tests can replace this module's
network-facing functions without the SDK installed.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]
UPLOAD_CHUNK_SIZE = -1
UPLOAD_RETRIES = 3


class YouTubeError(Exception):
    """A YouTube API or OAuth failure."""


@dataclass(frozen=True)
class ChannelInfo:
    """The channel the credentials belong to."""

    id: str
    title: str
    handle: str | None


def _lazy_google() -> dict[str, Any]:
    try:
        from google.oauth2.credentials import Credentials  # noqa: PLC0415
        from google_auth_oauthlib.flow import InstalledAppFlow  # noqa: PLC0415
        from googleapiclient.discovery import build  # noqa: PLC0415
        from googleapiclient.http import MediaFileUpload  # noqa: PLC0415
    except Exception as exc:  # pragma: no cover - exercised when deps missing
        raise YouTubeError(f"google libraries unavailable: {exc}") from exc
    return {
        "Credentials": Credentials,
        "InstalledAppFlow": InstalledAppFlow,
        "build": build,
        "MediaFileUpload": MediaFileUpload,
    }


def authorize(client_id: str, client_secret: str) -> dict[str, str]:
    """Run an installed-app OAuth flow and return the stored secrets."""
    libs = _lazy_google()
    client_config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }
    flow = libs["InstalledAppFlow"].from_client_config(client_config, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    refresh = getattr(creds, "refresh_token", None)
    if not isinstance(refresh, str) or not refresh:
        raise YouTubeError("no refresh token was returned; authorize again with consent")
    return {
        "client-id": client_id,
        "client-secret": client_secret,
        "refresh-token": refresh,
    }


def _credentials(client_id: str, client_secret: str, refresh_token: str) -> Any:
    libs = _lazy_google()
    # scopes=None: renewal asks Google for no scope list, so it keeps the
    # scopes the refresh token was granted (sign-ins made before youtube.force-ssl
    # was added would otherwise fail with invalid_scope).
    creds = libs["Credentials"](
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=None,
    )
    try:
        from google.auth.transport.requests import (  # noqa: PLC0415
            Request as GoogleRequest,
        )

        creds.refresh(GoogleRequest())
    except Exception as exc:
        raise YouTubeError(f"refresh token failed: {exc}") from exc
    return creds


def _service(client_id: str, client_secret: str, refresh_token: str) -> Any:
    libs = _lazy_google()
    creds = _credentials(client_id, client_secret, refresh_token)
    try:
        return libs["build"]("youtube", "v3", credentials=creds, cache_discovery=False)
    except Exception as exc:
        raise YouTubeError(f"youtube client unavailable: {exc}") from exc


def channel(client_id: str, client_secret: str, refresh_token: str) -> ChannelInfo:
    """Return the channel (title and handle) for the authenticated token."""
    service = _service(client_id, client_secret, refresh_token)
    try:
        response = service.channels().list(part="snippet", mine=True, maxResults=1).execute()
    except Exception as exc:
        raise YouTubeError(f"channel lookup failed: {exc}") from exc
    items = response.get("items") or [] if isinstance(response, dict) else []
    if not items:
        raise YouTubeError("no channel was found for this token")
    item = items[0] if isinstance(items[0], dict) else {}
    snippet = item.get("snippet") if isinstance(item.get("snippet"), dict) else {}
    title = str(snippet.get("title") or "")
    handle = snippet.get("customUrl")
    if isinstance(handle, str) and handle and not handle.startswith("@"):
        handle = "@" + handle
    channel_id = str(item.get("id") or "")
    if not title:
        raise YouTubeError("the channel has no title")
    return ChannelInfo(
        id=channel_id, title=title, handle=handle if isinstance(handle, str) else None
    )


def upload_video(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    path: str | Path,
    body: dict[str, Any],
    notify_subscribers: bool,
    on_progress: Callable[[Any], None] | None = None,
) -> str:
    """Upload a video resumably and return its video id."""
    libs = _lazy_google()
    service = _service(client_id, client_secret, refresh_token)
    try:
        media = libs["MediaFileUpload"](str(path), chunksize=UPLOAD_CHUNK_SIZE, resumable=True)
        request = service.videos().insert(
            part="snippet,status",
            body=body,
            notifySubscribers=bool(notify_subscribers),
            media_body=media,
        )
    except Exception as exc:
        raise YouTubeError(f"upload could not start: {exc}") from exc
    response = None
    retries = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status and on_progress:
                on_progress(status)
        except Exception as exc:
            retries += 1
            if retries > UPLOAD_RETRIES:
                raise YouTubeError(f"upload failed: {exc}") from exc
    if not isinstance(response, dict) or not response.get("id"):
        raise YouTubeError("upload finished without a video id")
    return str(response["id"])


def set_thumbnail(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    video_id: str,
    path: str | Path,
) -> None:
    """Upload a custom thumbnail for ``video_id``."""
    libs = _lazy_google()
    service = _service(client_id, client_secret, refresh_token)
    try:
        media = libs["MediaFileUpload"](str(path), resumable=False)
        service.thumbnails().set(videoId=video_id, media_body=media).execute()
    except Exception as exc:
        raise YouTubeError(f"thumbnail upload failed: {exc}") from exc


def video_state(
    client_id: str, client_secret: str, refresh_token: str, video_id: str
) -> dict[str, Any]:
    """Return the video's status and processing details."""
    service = _service(client_id, client_secret, refresh_token)
    try:
        response = (
            service.videos()
            .list(part="status,processingDetails", id=video_id, maxResults=1)
            .execute()
        )
    except Exception as exc:
        raise YouTubeError(f"video lookup failed: {exc}") from exc
    items = response.get("items") or [] if isinstance(response, dict) else []
    if not items:
        raise YouTubeError("video not found")
    item = items[0] if isinstance(items[0], dict) else {}
    status = item.get("status") if isinstance(item.get("status"), dict) else {}
    processing = (
        item.get("processingDetails") if isinstance(item.get("processingDetails"), dict) else {}
    )
    return {"status": status, "processingDetails": processing}


def _call(label: str, action: Callable[[], Any]) -> Any:
    try:
        return action()
    except Exception as exc:
        raise YouTubeError(f"{label}: {exc}") from exc


def playlist_channel_id(
    client_id: str, client_secret: str, refresh_token: str, playlist_id: str
) -> str | None:
    """Return the channel that owns ``playlist_id``, or None when it does not exist."""
    service = _service(client_id, client_secret, refresh_token)
    response = _call(
        "playlist lookup failed",
        lambda: service.playlists().list(part="snippet", id=playlist_id, maxResults=1).execute(),
    )
    items = response.get("items") or [] if isinstance(response, dict) else []
    if not items or not isinstance(items[0], dict):
        return None
    snippet = items[0].get("snippet") if isinstance(items[0].get("snippet"), dict) else {}
    owner = snippet.get("channelId")
    return str(owner) if owner else None


def add_to_playlist(
    client_id: str, client_secret: str, refresh_token: str, playlist_id: str, video_id: str
) -> None:
    """Append ``video_id`` to the playlist ``playlist_id``."""
    service = _service(client_id, client_secret, refresh_token)
    body = {
        "snippet": {
            "playlistId": playlist_id,
            "resourceId": {"kind": "youtube#video", "videoId": video_id},
        }
    }
    _call(
        "playlist insert failed",
        lambda: service.playlistItems().insert(part="snippet", body=body).execute(),
    )


def playlist_video_ids(
    client_id: str, client_secret: str, refresh_token: str, playlist_id: str
) -> set[str]:
    """Return every video id in the playlist, following the pages."""
    service = _service(client_id, client_secret, refresh_token)
    found: set[str] = set()
    token: str | None = None
    while True:
        request = service.playlistItems().list(
            part="contentDetails", playlistId=playlist_id, maxResults=50, pageToken=token
        )
        response = _call("playlist read failed", request.execute)
        if not isinstance(response, dict):
            break
        for item in response.get("items") or []:
            details = item.get("contentDetails") if isinstance(item, dict) else None
            if isinstance(details, dict) and details.get("videoId"):
                found.add(str(details["videoId"]))
        token = response.get("nextPageToken")
        if not token:
            break
    return found


def upload_captions(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    video_id: str,
    path: str | Path,
    language: str,
) -> None:
    """Upload a captions file (.srt or .vtt) for ``video_id`` in ``language``."""
    libs = _lazy_google()
    service = _service(client_id, client_secret, refresh_token)
    body = {
        "snippet": {
            "videoId": video_id,
            "language": language,
            "name": language,
            "isDraft": False,
        }
    }
    media = _call(
        "captions file could not be read",
        lambda: libs["MediaFileUpload"](str(path), resumable=False),
    )
    _call(
        "captions upload failed",
        lambda: service.captions().insert(part="snippet", body=body, media_body=media).execute(),
    )


def caption_tracks(
    client_id: str, client_secret: str, refresh_token: str, video_id: str
) -> dict[str, str]:
    """Return each captions track on ``video_id`` as language -> track id."""
    service = _service(client_id, client_secret, refresh_token)
    response = _call(
        "captions read failed",
        lambda: service.captions().list(part="snippet", videoId=video_id).execute(),
    )
    items = response.get("items") or [] if isinstance(response, dict) else []
    tracks: dict[str, str] = {}
    for item in items:
        snippet = item.get("snippet") if isinstance(item, dict) else None
        if not isinstance(snippet, dict) or _is_asr(snippet):
            continue
        if snippet.get("language") and item.get("id"):
            tracks[str(snippet["language"])] = str(item["id"])
    return tracks


def _is_asr(snippet: dict[str, Any]) -> bool:
    """True for YouTube's automatic speech-recognition track, which we never manage."""
    return str(snippet.get("trackKind") or "").lower() == "asr"


def caption_languages(
    client_id: str, client_secret: str, refresh_token: str, video_id: str
) -> set[str]:
    """Return the language of every captions track on ``video_id``."""
    return set(caption_tracks(client_id, client_secret, refresh_token, video_id))


def update_caption(
    client_id: str, client_secret: str, refresh_token: str, track_id: str, path: str | Path
) -> None:
    """Replace the file of captions track ``track_id`` with the file at ``path``."""
    libs = _lazy_google()
    service = _service(client_id, client_secret, refresh_token)
    media = _call(
        "captions file could not be read",
        lambda: libs["MediaFileUpload"](str(path), resumable=False),
    )
    body = {"id": track_id, "snippet": {"isDraft": False}}
    _call(
        "captions update failed",
        lambda: service.captions().update(part="snippet", body=body, media_body=media).execute(),
    )


def delete_caption(client_id: str, client_secret: str, refresh_token: str, track_id: str) -> None:
    """Delete the captions track ``track_id``."""
    service = _service(client_id, client_secret, refresh_token)
    _call("captions delete failed", lambda: service.captions().delete(id=track_id).execute())


def video_full(
    client_id: str, client_secret: str, refresh_token: str, video_id: str
) -> dict[str, Any] | None:
    """Return the video's snippet and status, or None when the video does not exist."""
    service = _service(client_id, client_secret, refresh_token)
    response = _call(
        "video lookup failed",
        lambda: service.videos().list(part="snippet,status", id=video_id, maxResults=1).execute(),
    )
    items = response.get("items") or [] if isinstance(response, dict) else []
    if not items or not isinstance(items[0], dict):
        return None
    snippet = items[0].get("snippet")
    status = items[0].get("status")
    return {
        "snippet": dict(snippet) if isinstance(snippet, dict) else {},
        "status": dict(status) if isinstance(status, dict) else {},
    }


def update_snippet(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    video_id: str,
    snippet: dict[str, Any],
) -> None:
    """Write ``snippet`` back as the video's whole snippet part (the caller copies the rest)."""
    service = _service(client_id, client_secret, refresh_token)
    body = {"id": video_id, "snippet": snippet}
    _call(
        "video update failed",
        lambda: service.videos().update(part="snippet", body=body).execute(),
    )


def remove_from_playlist(
    client_id: str, client_secret: str, refresh_token: str, playlist_id: str, video_id: str
) -> None:
    """Remove ``video_id`` from the playlist ``playlist_id``; a no-op when it is not a member."""
    service = _service(client_id, client_secret, refresh_token)
    item_id = _playlist_item_id(service, playlist_id, video_id)
    if item_id is None:
        return
    _call(
        "playlist remove failed",
        lambda: service.playlistItems().delete(id=item_id).execute(),
    )


def _playlist_item_id(service: Any, playlist_id: str, video_id: str) -> str | None:
    """The playlist item that holds ``video_id``, following the pages; None when absent."""
    token: str | None = None
    while True:
        request = service.playlistItems().list(
            part="id,contentDetails", playlistId=playlist_id, maxResults=50, pageToken=token
        )
        response = _call("playlist read failed", request.execute)
        if not isinstance(response, dict):
            return None
        for item in response.get("items") or []:
            details = item.get("contentDetails") if isinstance(item, dict) else None
            if isinstance(details, dict) and details.get("videoId") == video_id and item.get("id"):
                return str(item["id"])
        token = response.get("nextPageToken")
        if not token:
            return None


def video_snippet(
    client_id: str, client_secret: str, refresh_token: str, video_id: str
) -> dict[str, Any]:
    """Return the video's snippet, with its title and audio languages."""
    service = _service(client_id, client_secret, refresh_token)
    response = _call(
        "video snippet lookup failed",
        lambda: service.videos().list(part="snippet", id=video_id, maxResults=1).execute(),
    )
    items = response.get("items") or [] if isinstance(response, dict) else []
    if not items or not isinstance(items[0], dict):
        raise YouTubeError("video not found")
    snippet = items[0].get("snippet")
    return dict(snippet) if isinstance(snippet, dict) else {}


def granted_scopes(client_id: str, client_secret: str, refresh_token: str) -> set[str]:
    """Return the scopes the current access token was granted."""
    creds = _credentials(client_id, client_secret, refresh_token)
    query = urllib.parse.urlencode({"access_token": str(creds.token)})
    url = f"https://oauth2.googleapis.com/tokeninfo?{query}"
    raw = _call("token check failed", lambda: urllib.request.urlopen(url, timeout=30).read())
    info = _call("token check failed", lambda: json.loads(raw))
    if not isinstance(info, dict):
        raise YouTubeError("token check failed: no scope list")
    return set(str(info.get("scope") or "").split())
