"""Checks the upload and edit capabilities share: the playlist owner and the sign-in grant.

Each check raises ValueError with the reason, so a refusal reads the same in
both capabilities. The checks read the network and write nothing.
"""

from __future__ import annotations

import youtube_client
import youtube_fields
from youtube_client import YouTubeError

Creds = tuple[str, str, str]


def require_playlist(creds: Creds, playlist: str, channel_id: str) -> None:
    """Refuse a playlist that does not exist or is not on the signed-in channel."""
    try:
        owner = youtube_client.playlist_channel_id(*creds, playlist)
    except YouTubeError as exc:
        raise ValueError(f"the playlist could not be read: {exc}") from exc
    if owner is None:
        raise ValueError(f"playlist {playlist} does not exist")
    if owner != channel_id:
        raise ValueError(f"playlist {playlist} does not belong to the channel")


def missing_grant(creds: Creds, perms: list[str]) -> list[str]:
    """The permissions in ``perms`` that the sign-in does not hold."""
    if not perms:
        return []
    try:
        granted = youtube_client.granted_scopes(*creds)
    except YouTubeError as exc:
        raise ValueError(f"the permissions could not be read: {exc}") from exc
    return [] if youtube_fields.FORCE_SSL in granted else perms
