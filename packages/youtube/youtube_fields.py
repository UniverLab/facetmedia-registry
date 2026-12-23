"""The optional upload fields: language tags, a playlist and a captions file.

Nothing here touches the network. The runner asks the client for a playlist's
owner and for the scopes a sign-in holds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"
PERMISSION_NAME = "youtube.force-ssl"
CAPTION_FORMATS = (".srt", ".vtt")
LANGUAGE_TAG = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*")


def language_tag(value: Any, field: str) -> str:
    """Return ``value`` when it is a language tag such as ``es`` or ``es-ES``."""
    if not isinstance(value, str) or not LANGUAGE_TAG.fullmatch(value):
        raise ValueError(f"{field} is not a language tag such as es or es-ES")
    return value


def captions_format(path: Path) -> str:
    """Return the captions suffix when YouTube accepts the format (.srt or .vtt)."""
    suffix = path.suffix.lower()
    if suffix not in CAPTION_FORMATS:
        raise ValueError(f"captions {path.name} must be an .srt or .vtt file")
    return suffix


@dataclass(frozen=True)
class Fields:
    """The validated optional fields of one upload."""

    language: str | None = None
    audio_language: str | None = None
    playlist: str | None = None
    captions: Path | None = None
    captions_language: str | None = None

    def permissions(self) -> list[str]:
        """The Google permissions these fields need beyond the upload."""
        return [PERMISSION_NAME] if self.playlist or self.captions else []

    def expected(self) -> dict[str, str]:
        """What the read-back must find; empty when no optional field is named."""
        pairs = {
            "language": self.language,
            "audio-language": self.audio_language,
            "playlist": self.playlist,
            "captions-language": self.captions_language,
        }
        return {name: value for name, value in pairs.items() if value}


def _optional_tag(inputs: dict[str, Any], key: str) -> str | None:
    value = inputs.get(key)
    return None if value is None else language_tag(value, key)


def playlist_id(value: Any, field: str = "playlist") -> str | None:
    """Return the playlist id ``value`` names, or None when the field is absent."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be the id of an existing playlist")
    return value.strip()


def tag_list(value: Any) -> list[str] | None:
    """Return the tags as strings: a bare string or an object with ``tag``; None when absent."""
    if value is None:
        return None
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


def parse(inputs: dict[str, Any], captions: Path | None) -> Fields:
    """Validate the optional fields; ``captions`` is the resolved captions path."""
    language = _optional_tag(inputs, "language")
    audio_language = _optional_tag(inputs, "audio-language")
    playlist = playlist_id(inputs.get("playlist"))
    captions_language = _optional_tag(inputs, "captions-language")
    if captions is None:
        if captions_language is not None:
            raise ValueError("captions-language needs captions")
    else:
        if not captions.is_file():
            raise ValueError(f"captions: {captions} is not a file")
        captions_format(captions)
        if captions_language is None:
            raise ValueError("captions need captions-language, the language of the file")
    return Fields(
        language=language,
        audio_language=audio_language,
        playlist=playlist,
        captions=captions,
        captions_language=captions_language,
    )
