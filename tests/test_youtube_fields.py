"""The youtube optional fields: language tags, playlist and captions, no network."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "packages" / "youtube"


def _load_fields() -> ModuleType:
    spec = importlib.util.spec_from_file_location("youtube_fields", PACKAGE / "youtube_fields.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["youtube_fields"] = module
    spec.loader.exec_module(module)
    return module


youtube_fields = _load_fields()
FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"


@pytest.mark.parametrize("tag", ["es", "es-ES", "pt-BR", "zh-Hant-TW", "eng"])
def test_language_tag_accepts_bcp47_like_tags(tag: str) -> None:
    assert youtube_fields.language_tag(tag, "language") == tag


@pytest.mark.parametrize("tag", ["", "spanish", "es_ES", "E", "es-", "1s", None, 3])
def test_language_tag_refuses_what_youtube_would_not_take(tag: object) -> None:
    with pytest.raises(ValueError, match="language tag"):
        youtube_fields.language_tag(tag, "language")


@pytest.mark.parametrize("name", ["subs.es.srt", "SUBS.VTT"])
def test_captions_format_accepts_srt_and_vtt(name: str) -> None:
    assert youtube_fields.captions_format(Path(name)) in {".srt", ".vtt"}


@pytest.mark.parametrize("name", ["subs.txt", "subs.ass", "subs"])
def test_captions_format_refuses_other_formats(name: str) -> None:
    with pytest.raises(ValueError, match=r"\.srt or \.vtt"):
        youtube_fields.captions_format(Path(name))


def test_parse_with_no_optional_fields_needs_nothing() -> None:
    fields = youtube_fields.parse({}, None)
    assert fields.expected() == {}
    assert fields.permissions() == []


def test_playlist_and_captions_need_force_ssl_and_language_does_not(tmp_path: Path) -> None:
    only_language = youtube_fields.parse({"language": "es"}, None)
    assert only_language.permissions() == []
    playlist = youtube_fields.parse({"playlist": "PL1"}, None)
    assert playlist.permissions() == ["youtube.force-ssl"]
    assert youtube_fields.PERMISSION_NAME == "youtube.force-ssl"
    assert youtube_fields.FORCE_SSL == FORCE_SSL


def test_expected_keeps_only_the_named_fields(tmp_path: Path) -> None:
    captions = tmp_path / "subs.es.srt"
    captions.write_text("x", encoding="utf-8")
    fields = youtube_fields.parse(
        {
            "language": "es",
            "audio-language": "es-ES",
            "playlist": " PL1 ",
            "captions-language": "es",
        },
        captions,
    )
    assert fields.expected() == {
        "language": "es",
        "audio-language": "es-ES",
        "playlist": "PL1",
        "captions-language": "es",
    }


def test_parse_refuses_captions_language_without_captions() -> None:
    with pytest.raises(ValueError, match="needs captions"):
        youtube_fields.parse({"captions-language": "es"}, None)


def test_parse_refuses_captions_without_their_language(tmp_path: Path) -> None:
    captions = tmp_path / "subs.srt"
    captions.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="captions-language"):
        youtube_fields.parse({}, captions)


def test_parse_refuses_a_playlist_that_is_not_an_id() -> None:
    with pytest.raises(ValueError, match="playlist"):
        youtube_fields.parse({"playlist": "   "}, None)
