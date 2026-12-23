"""The youtube dry run: metadata, warnings and refusals, nothing sent."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import tomllib
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "youtube"


def _stub_sdk() -> types.ModuleType:
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(self, data: dict[str, Any]) -> None:
            self.verb = str(data.get("verb", ""))
            self.capability = str(data.get("capability", ""))
            self.depth = str(data.get("depth", "quick"))
            self.inputs = dict(data.get("inputs") or {})
            self.out_dir = Path(str(data.get("out_dir", "")))
            self.piece_dir = Path(str(data.get("piece_dir", "")))
            self.assets = [Path(str(item)) for item in data.get("assets") or []]
            self.sources = [item for item in data.get("sources") or []]
            self.post = dict(data.get("post") or {})

        @classmethod
        def from_file(cls, path: Path) -> Request:
            return cls(json.loads(path.read_text()))

    class Runner:
        def __init__(self) -> None:
            self._verbs: dict[str, Any] = {}

        def verb(self, name: str):  # type: ignore[no-untyped-def]
            def register(function):  # type: ignore[no-untyped-def]
                self._verbs[name] = function
                return function

            return register

        def main(self) -> None:
            raise SystemExit(0)

    def secret(name: str) -> str:
        variable = f"FACET_SECRET_{name.upper().replace('-', '_')}"
        try:
            return os.environ[variable]
        except KeyError:
            raise KeyError(f"secret {name} is not set; run facet secret set") from None

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    return stub


STUB = _stub_sdk()


def _load_runner() -> Any:
    sys.modules["facet_runner_sdk"] = STUB
    for name in ("youtube_runner", "video_meta", "youtube_client", "youtube_guard", "video_edit"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location("youtube_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["youtube_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the dry run must not touch the network")

    for name in ("authorize", "channel", "upload_video", "set_thumbnail", "video_state"):
        monkeypatch.setattr(RUNNER.youtube_client, name, _boom, raising=False)


@pytest.fixture()
def video(tmp_path: Path) -> Path:
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"\x00" * 64)
    return path


def _inputs(video: Path, **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "video": str(video),
        "title": "La escuadra",
        "description": "Recién salida del banco.",
        "tags": ["taller", "escuadra"],
        "category": "28",
        "privacy": "private",
        "made-for-kids": False,
        "notify-subscribers": True,
    }
    data.update(over)
    return data


def _request(tmp_path: Path, inputs: dict[str, Any], sources: list[Any] | None = None) -> Any:
    return STUB.Request(
        {
            "verb": "dry-run",
            "capability": "youtube.upload",
            "inputs": inputs,
            "out_dir": str(tmp_path),
            "piece_dir": str(tmp_path),
            "sources": sources or [],
        }
    )


def test_dry_run_shows_metadata_privacy_and_synthetic(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, _inputs(video)))
    assert len(result["posts"]) == 1
    post = result["posts"][0]
    assert post["text"] == "La escuadra\n\nRecién salida del banco."
    assert post["account"] == "@not-read"
    assert str(video) in post["media"]
    assert post["cost"] is None
    group = "\n".join(result["warnings"])
    assert "privacy: private" in group
    assert "synthetic: no" in group
    assert "made for kids: no" in group
    assert "category: 28" in group
    assert "tags: taller, escuadra" in group
    assert "notify subscribers: yes" in group


def test_dry_run_warns_for_title_and_description_limits(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    inputs = _inputs(video, title="x" * 101, description="y" * 5001)
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))
    warnings = " ".join(result["posts"][0]["warnings"])
    assert "101" in warnings and "100" in warnings
    assert "5001" in warnings and "5000" in warnings


def test_dry_run_warns_when_vertical_video_under_shorts_length(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = RUNNER.video_meta.VideoInfo(width=1080, height=1920, duration_s=59.0)
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: info)
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, _inputs(video)))
    assert any("Short" in w for w in result["posts"][0]["warnings"])


def test_dry_run_refuses_missing_file(tmp_path: Path) -> None:
    inputs = _inputs(tmp_path / "missing.mp4")
    with pytest.raises(ValueError):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_forces_synthetic_for_generated_source(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    req = _request(tmp_path, _inputs(video, synthetic=False), sources=[{"generated": True}])
    result = RUNNER.runner._verbs["dry-run"](req)
    assert "synthetic: yes" in "\n".join(result["warnings"])


def test_dry_run_refuses_missing_made_for_kids(tmp_path: Path, video: Path) -> None:
    inputs = _inputs(video)
    inputs.pop("made-for-kids")
    with pytest.raises(ValueError, match="made-for-kids"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))

    inputs_none = _inputs(video, **{"made-for-kids": None})
    with pytest.raises(ValueError, match="made-for-kids"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs_none))


def test_dry_run_bundled_example(tmp_path: Path) -> None:
    example = PACKAGE / "examples" / "upload.toml"
    data = tomllib.loads(example.read_text(encoding="utf-8"))
    req = STUB.Request(
        {
            "verb": "dry-run",
            "capability": data["capability"],
            "inputs": data["inputs"],
            "out_dir": str(tmp_path),
            "piece_dir": str(example.parent),
        }
    )
    result = RUNNER.runner._verbs["dry-run"](req)
    assert len(result["posts"]) == 1
    assert result["posts"][0]["account"] == "@not-read"
    assert "privacy: private" in "\n".join(result["warnings"])


def _at(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_dry_run_scheduled_reports_state_and_echoes_publish_at(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    value = _at(timedelta(hours=2))
    result = RUNNER.runner._verbs["dry-run"](
        _request(tmp_path, _inputs(video, **{"publish-at": value}))
    )
    assert result["posts"][0]["state"] == "scheduled"
    assert f"publish-at: {value}" in "\n".join(result["warnings"])


def test_dry_run_refuses_publish_at_with_public_privacy(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    inputs = _inputs(video, privacy="public", **{"publish-at": _at(timedelta(hours=2))})
    with pytest.raises(ValueError, match="publish-at needs privacy private"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_refuses_publish_at_less_than_a_minute_ahead(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    inputs = _inputs(video, **{"publish-at": _at(timedelta(seconds=30))})
    with pytest.raises(ValueError, match="minute ahead"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dryrun_no_secrets(tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    for name in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, _inputs(video)))
    post = result["posts"][0]
    assert post["text"] == "La escuadra\n\nRecién salida del banco."
    assert post["account"] == "@not-read"
    assert str(video) in post["media"]
    flat = "\n".join(result["warnings"])
    for name in ("client-id", "client-secret", "refresh-token"):
        assert f"secret {name} is not set" in flat
        assert f"run facet secret set youtube {name}" in flat
    assert "no network call" in flat


def test_dryrun_with_secrets(tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    for name in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
        monkeypatch.setenv(f"FACET_SECRET_{name}", "s3cr3t")
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, _inputs(video)))
    post = result["posts"][0]
    assert post["text"] == "La escuadra\n\nRecién salida del banco."
    assert post["account"] == "@not-read"
    assert str(video) in post["media"]
    assert not any("is not set" in warning for warning in result["warnings"])
    assert any("no network call" in warning for warning in result["warnings"])


def _secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
        monkeypatch.setenv(f"FACET_SECRET_{name}", "s3cr3t")


def _srt(tmp_path: Path, name: str = "subs.es.srt") -> Path:
    path = tmp_path / name
    path.write_text("1\n00:00:00,000 --> 00:00:01,000\nHola\n", encoding="utf-8")
    return path


def test_dry_run_shows_language_captions_and_permission(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    for name in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    captions = _srt(tmp_path)
    inputs = _inputs(
        video,
        language="es",
        **{"audio-language": "es", "captions": str(captions), "captions-language": "es"},
    )
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))
    flat = "\n".join(result["warnings"])
    assert "language: es" in flat
    assert "audio-language: es" in flat
    assert "captions: subs.es.srt (es)" in flat
    assert "permission: youtube.force-ssl for playlist and captions" in flat
    assert "checked once the secrets are stored" in flat


def test_dry_run_without_new_fields_shows_no_permission_line(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, _inputs(video)))
    flat = "\n".join(result["warnings"])
    assert "permission: none" in flat
    assert "makes no network call" in flat


@pytest.mark.parametrize("tag", ["spanish", "es_ES", "", "e"])
def test_dry_run_refuses_a_bad_language_tag(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch, tag: str
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    inputs = _inputs(video, language=tag)
    with pytest.raises(ValueError, match="language"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_refuses_a_txt_captions_file(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    txt = _srt(tmp_path, "subs.txt")
    inputs = _inputs(video, captions=str(txt), **{"captions-language": "es"})
    with pytest.raises(ValueError, match=r"\.srt or \.vtt"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_refuses_captions_without_a_language(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    inputs = _inputs(video, captions=str(_srt(tmp_path)))
    with pytest.raises(ValueError, match="captions-language"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_refuses_a_missing_captions_file(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    inputs = _inputs(video, captions="nope.srt", **{"captions-language": "es"})
    with pytest.raises(ValueError, match="is not a file"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_refuses_a_playlist_of_another_channel(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    _secrets(monkeypatch)
    monkeypatch.setattr(
        RUNNER.youtube_client,
        "channel",
        lambda *args: RUNNER.youtube_client.ChannelInfo(id="UC123", title="L", handle=None),
    )
    monkeypatch.setattr(RUNNER.youtube_client, "playlist_channel_id", lambda *args: "UC999")
    inputs = _inputs(video, playlist="PL9")
    with pytest.raises(ValueError, match="does not belong to the channel"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_refuses_a_playlist_that_does_not_exist(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    _secrets(monkeypatch)
    monkeypatch.setattr(
        RUNNER.youtube_client,
        "channel",
        lambda *args: RUNNER.youtube_client.ChannelInfo(id="UC123", title="L", handle=None),
    )
    monkeypatch.setattr(RUNNER.youtube_client, "playlist_channel_id", lambda *args: None)
    inputs = _inputs(video, playlist="PLnope")
    with pytest.raises(ValueError, match="does not exist"):
        RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))


def test_dry_run_names_a_missing_permission_with_the_sign_in_command(
    tmp_path: Path, video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    _secrets(monkeypatch)
    monkeypatch.setattr(
        RUNNER.youtube_client,
        "channel",
        lambda *args: RUNNER.youtube_client.ChannelInfo(id="UC123", title="L", handle=None),
    )
    monkeypatch.setattr(RUNNER.youtube_client, "playlist_channel_id", lambda *args: "UC123")
    monkeypatch.setattr(RUNNER.youtube_client, "granted_scopes", lambda *args: {"youtube.upload"})
    inputs = _inputs(video, playlist="PL1")
    result = RUNNER.runner._verbs["dry-run"](_request(tmp_path, inputs))
    flat = "\n".join(result["warnings"])
    assert "permission missing: youtube.force-ssl" in flat
    assert "facet auth login youtube" in flat
    assert "playlist PL1 belongs to this channel" in flat


def test_dry_run_bundled_spanish_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"):
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    example = PACKAGE / "examples" / "upload-es.toml"
    data = tomllib.loads(example.read_text(encoding="utf-8"))
    req = STUB.Request(
        {
            "verb": "dry-run",
            "capability": data["capability"],
            "inputs": data["inputs"],
            "out_dir": str(tmp_path),
            "piece_dir": str(example.parent),
        }
    )
    result = RUNNER.runner._verbs["dry-run"](req)
    flat = "\n".join(result["warnings"])
    assert "captions: subs.es.srt (es)" in flat
    assert "language: es" in flat
