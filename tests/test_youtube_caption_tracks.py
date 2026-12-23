"""Automatic speech-recognition captions are invisible to every captions operation.

YouTube lists an automatic ("asr") track beside an uploaded one in the same
language. caption_tracks must skip it, so an edit updates or adds our track, a
removal never targets YouTube's track, and verify counts only the uploaded one.
Google is never reached: the API service is a MagicMock and the write methods
are recorders.
"""

from __future__ import annotations

import importlib
import sys
import types
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "youtube"
CREDS = ("cid", "sec", "rtok")


@dataclass
class Modules:
    client: types.ModuleType
    edit: types.ModuleType
    writes: dict[str, MagicMock]
    listing: MagicMock


def _track(track_id: str, language: str, kind: str | None) -> dict[str, Any]:
    snippet: dict[str, Any] = {"language": language}
    if kind is not None:
        snippet["trackKind"] = kind
    return {"id": track_id, "snippet": snippet}


@pytest.fixture
def modules(monkeypatch: pytest.MonkeyPatch) -> Iterator[Modules]:
    """Import youtube_client and video_edit fresh, with the API and writes replaced."""
    stub = types.ModuleType("facet_runner_sdk")
    stub.secret = lambda _name: ""  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", stub)
    monkeypatch.syspath_prepend(str(PACKAGE))
    for name in ("youtube_client", "video_edit", "youtube_guard", "youtube_fields"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    client = importlib.import_module("youtube_client")
    edit = importlib.import_module("video_edit")
    listing = MagicMock(name="captions-list")
    service = MagicMock(name="youtube-service")
    service.captions.return_value.list.return_value.execute = listing
    monkeypatch.setattr(client, "_service", lambda *_args: service)
    writes = {
        name: MagicMock(name=name)
        for name in ("update_caption", "upload_captions", "delete_caption")
    }
    for name, recorder in writes.items():
        monkeypatch.setattr(client, name, recorder)
    yield Modules(client=client, edit=edit, writes=writes, listing=listing)


def _listing(modules: Modules, items: list[dict[str, Any]]) -> None:
    modules.listing.return_value = {"items": items}


def test_an_asr_and_an_uploaded_track_in_one_language_leave_only_the_uploaded(
    modules: Modules,
) -> None:
    # The ASR track comes last, so without the filter it would overwrite ours.
    _listing(modules, [_track("U-es", "es", "standard"), _track("A-es", "es", "asr")])
    assert modules.client.caption_tracks(*CREDS, "vid") == {"es": "U-es"}


def test_an_asr_track_alone_is_no_captions_at_all(modules: Modules) -> None:
    _listing(modules, [_track("A-es", "es", "asr")])
    assert modules.client.caption_tracks(*CREDS, "vid") == {}
    assert modules.client.caption_languages(*CREDS, "vid") == set()


def test_the_asr_kind_is_ignored_whatever_its_letter_case(modules: Modules) -> None:
    _listing(modules, [_track("A-fr", "fr", "ASR"), _track("A-de", "de", "Asr")])
    assert modules.client.caption_tracks(*CREDS, "vid") == {}


def test_a_removal_targets_the_uploaded_track_not_the_asr_track(modules: Modules) -> None:
    edit = modules.edit.Edit(video="vid", captions_remove_language="es")
    warnings: list[str] = []
    modules.edit._write_captions(CREDS, edit, "vid", {"es": "U-es"}, warnings)
    modules.writes["delete_caption"].assert_called_once_with(*CREDS, "U-es")
    assert warnings == []


def test_an_edit_over_an_asr_only_language_uploads_and_a_removal_says_no_uploaded_track(
    modules: Modules, tmp_path: Path
) -> None:
    captions = tmp_path / "es.vtt"
    edit = modules.edit.Edit(
        video="vid",
        captions=captions,
        captions_language="es",
        captions_remove_language="es",
    )
    warnings: list[str] = []
    modules.edit._write_captions(CREDS, edit, "vid", {}, warnings)
    modules.writes["upload_captions"].assert_called_once_with(*CREDS, "vid", captions, "es")
    modules.writes["update_caption"].assert_not_called()
    modules.writes["delete_caption"].assert_not_called()
    assert warnings == ["captions-remove (es): no uploaded track in that language"]
