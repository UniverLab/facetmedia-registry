"""YouTube run, verify, preview, doctor and auth with the network replaced."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "youtube"
FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"
SECRETS = ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")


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
YouTubeError = RUNNER.YouTubeError
ChannelInfo = RUNNER.youtube_client.ChannelInfo


class FakeYouTube:
    def __init__(self) -> None:
        self.channel_info = ChannelInfo(id="UC123", title="Laboratorio", handle="@lab")
        self.upload_calls: list[dict[str, Any]] = []
        self.thumbnail_calls: list[dict[str, Any]] = []
        self.video_states: dict[str, dict[str, Any]] = {}
        self.counter = 0
        self.thumbnail_error: Exception | None = None
        self.channel_error: Exception | None = None
        self.playlists: dict[str, str] = {"PL1": "UC123"}
        self.playlist_members: dict[str, set[str]] = {"PL1": set()}
        self.playlist_add_error: Exception | None = None
        self.snippets: dict[str, dict[str, Any]] = {}
        self.caption_uploads: list[dict[str, Any]] = []
        self.scopes: set[str] = {FORCE_SSL, "https://www.googleapis.com/auth/youtube.upload"}

    def channel(self, client_id: str, client_secret: str, refresh_token: str) -> Any:
        if self.channel_error:
            raise self.channel_error
        return self.channel_info

    def upload_video(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        path: Any,
        body: dict[str, Any],
        notify_subscribers: bool,
        on_progress: Any = None,
    ) -> str:
        self.upload_calls.append(
            {
                "path": str(path),
                "body": body,
                "notify": notify_subscribers,
                "creds": (client_id, client_secret, refresh_token),
            }
        )
        self.counter += 1
        vid = f"vid{self.counter}"
        self.snippets[vid] = dict(body["snippet"])
        self.video_states.setdefault(
            vid,
            {
                "status": {
                    "privacyStatus": body["status"]["privacyStatus"],
                    "uploadStatus": "uploaded",
                    "publishAt": body["status"].get("publishAt", ""),
                },
                "processingDetails": {"processingStatus": "succeeded"},
            },
        )
        return vid

    def set_thumbnail(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        video_id: str,
        path: Any,
    ) -> None:
        self.thumbnail_calls.append({"video_id": video_id, "path": str(path)})
        if self.thumbnail_error:
            raise self.thumbnail_error

    def video_state(
        self, client_id: str, client_secret: str, refresh_token: str, video_id: str
    ) -> dict[str, Any]:
        if video_id not in self.video_states:
            raise YouTubeError("video not found")
        return self.video_states[video_id]

    def playlist_channel_id(
        self, client_id: str, client_secret: str, refresh_token: str, playlist_id: str
    ) -> str | None:
        return self.playlists.get(playlist_id)

    def add_to_playlist(
        self, client_id: str, client_secret: str, refresh_token: str, playlist_id: str, vid: str
    ) -> None:
        if self.playlist_add_error:
            raise self.playlist_add_error
        self.playlist_members.setdefault(playlist_id, set()).add(vid)

    def playlist_video_ids(
        self, client_id: str, client_secret: str, refresh_token: str, playlist_id: str
    ) -> set[str]:
        return set(self.playlist_members.get(playlist_id, set()))

    def upload_captions(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        video_id: str,
        path: Any,
        language: str,
    ) -> None:
        self.caption_uploads.append({"video_id": video_id, "path": str(path), "lang": language})

    def caption_languages(
        self, client_id: str, client_secret: str, refresh_token: str, video_id: str
    ) -> set[str]:
        return {c["lang"] for c in self.caption_uploads if c["video_id"] == video_id}

    def video_snippet(
        self, client_id: str, client_secret: str, refresh_token: str, video_id: str
    ) -> dict[str, Any]:
        return dict(self.snippets.get(video_id, {}))

    def granted_scopes(self, client_id: str, client_secret: str, refresh_token: str) -> set[str]:
        return set(self.scopes)


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeYouTube:
    net = FakeYouTube()
    for name in SECRETS:
        monkeypatch.setenv(f"FACET_SECRET_{name}", "s3cr3t")
    monkeypatch.setattr(RUNNER.youtube_client, "channel", net.channel)
    monkeypatch.setattr(RUNNER.youtube_client, "upload_video", net.upload_video)
    monkeypatch.setattr(RUNNER.youtube_client, "set_thumbnail", net.set_thumbnail)
    monkeypatch.setattr(RUNNER.youtube_client, "video_state", net.video_state)
    for name in (
        "playlist_channel_id",
        "add_to_playlist",
        "playlist_video_ids",
        "upload_captions",
        "caption_languages",
        "video_snippet",
        "granted_scopes",
    ):
        monkeypatch.setattr(RUNNER.youtube_client, name, getattr(net, name))
    monkeypatch.setattr(RUNNER.video_meta, "probe", lambda path: None)
    return net


@pytest.fixture()
def files(tmp_path: Path) -> dict[str, Path]:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\x00" * 64)
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"\xff\xd8\xff" + b"\x00" * 16)
    return {"video": video, "thumb": thumb, "dir": tmp_path}


def _inputs(files: dict[str, Path], **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "video": str(files["video"]),
        "title": "La escuadra",
        "description": "Recién salida del banco.",
        "tags": ["taller"],
        "category": "28",
        "privacy": "private",
        "made-for-kids": False,
        "notify-subscribers": False,
    }
    data.update(over)
    return data


def _req(verb: str, files: dict[str, Path], data: dict[str, Any] | None = None) -> Any:
    payload = {
        "verb": verb,
        "capability": "youtube.upload",
        "inputs": _inputs(files),
        "out_dir": str(files["dir"]),
        "piece_dir": str(files["dir"]),
    }
    if data:
        payload.update(data)
    return STUB.Request(payload)


def test_run_uploads_with_body_and_notify_and_receipt(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    result = RUNNER.runner._verbs["run"](_req("run", files))
    assert result["tool"] == {"name": "YouTube", "version": "0.1.10"}
    post = result["post"]
    assert post["network"] == "youtube"
    assert post["account"] in {"@lab", "Laboratorio"}
    assert post["state"] == "private"
    assert post["posts"] == [{"id": "vid1", "url": "https://www.youtube.com/watch?v=vid1"}]
    assert post["cost"] is None
    assert len(fake.upload_calls) == 1
    call = fake.upload_calls[0]
    assert call["notify"] is False
    body = call["body"]
    assert body["snippet"] == {
        "title": "La escuadra",
        "description": "Recién salida del banco.",
        "tags": ["taller"],
        "categoryId": "28",
    }
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert body["status"]["containsSyntheticMedia"] is False


@pytest.mark.parametrize("privacy", ["unlisted", "public"])
def test_run_and_verify_published_for_unlisted_or_public(
    privacy: str, files: dict[str, Path], fake: FakeYouTube
) -> None:
    req = _req("run", files, {"inputs": _inputs(files, privacy=privacy)})
    run_res = RUNNER.runner._verbs["run"](req)
    assert run_res["post"]["state"] == "published"
    assert fake.upload_calls[-1]["body"]["status"]["privacyStatus"] == privacy
    v_req = _req(
        "verify",
        files,
        {"post": run_res["post"], "sources": [{"path": str(files["video"])}]},
    )
    v_res = RUNNER.runner._verbs["verify"](v_req)
    assert v_res["state"] == "published"


def test_run_sets_synthetic_from_provenance(files: dict[str, Path], fake: FakeYouTube) -> None:
    req = _req("run", files, {"sources": [{"generated": True}]})
    RUNNER.runner._verbs["run"](req)
    assert fake.upload_calls[-1]["body"]["status"]["containsSyntheticMedia"] is True


def test_run_refuses_missing_made_for_kids(files: dict[str, Path], fake: FakeYouTube) -> None:
    inputs = _inputs(files)
    inputs.pop("made-for-kids")
    with pytest.raises(ValueError, match="made-for-kids"):
        RUNNER.runner._verbs["run"](_req("run", files, {"inputs": inputs}))


def test_run_thumbnail_failure_keeps_receipt_and_warns(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    fake.thumbnail_error = YouTubeError("channel not verified")
    req = _req("run", files, {"inputs": _inputs(files, thumbnail=str(files["thumb"]))})
    result = RUNNER.runner._verbs["run"](req)
    post = result["post"]
    assert post["posts"][0]["id"] == "vid1"
    assert post["state"] == "private"
    assert any(
        "thumbnail" in w.lower() or "warning" in w.lower() or "failed" in w.lower()
        for w in post.get("warnings", [])
    ) or post.get("warnings")
    assert fake.thumbnail_calls


def test_verify_ok(files: dict[str, Path], fake: FakeYouTube) -> None:
    run_res = RUNNER.runner._verbs["run"](_req("run", files))
    req = _req(
        "verify",
        files,
        {"post": run_res["post"], "sources": [{"path": str(files["video"])}]},
    )
    result = RUNNER.runner._verbs["verify"](req)
    assert result["state"] == "private"
    assert len(result["media"]) == 1


def test_verify_mismatch_privacy(files: dict[str, Path], fake: FakeYouTube) -> None:
    run_res = RUNNER.runner._verbs["run"](_req("run", files))
    fake.video_states["vid1"]["status"]["privacyStatus"] = "public"
    req = _req(
        "verify", files, {"post": run_res["post"], "sources": [{"path": str(files["video"])}]}
    )
    with pytest.raises(ValueError, match="privacy"):
        RUNNER.runner._verbs["verify"](req)


def test_verify_failed_upload_status(files: dict[str, Path], fake: FakeYouTube) -> None:
    run_res = RUNNER.runner._verbs["run"](_req("run", files))
    fake.video_states["vid1"]["status"]["uploadStatus"] = "failed"
    req = _req(
        "verify", files, {"post": run_res["post"], "sources": [{"path": str(files["video"])}]}
    )
    with pytest.raises(ValueError):
        RUNNER.runner._verbs["verify"](req)


def test_verify_processing_terminated(files: dict[str, Path], fake: FakeYouTube) -> None:
    run_res = RUNNER.runner._verbs["run"](_req("run", files))
    fake.video_states["vid1"]["processingDetails"]["processingStatus"] = "terminated"
    req = _req(
        "verify", files, {"post": run_res["post"], "sources": [{"path": str(files["video"])}]}
    )
    with pytest.raises(ValueError):
        RUNNER.runner._verbs["verify"](req)


def test_verify_absent_video(files: dict[str, Path], fake: FakeYouTube) -> None:
    req = _req(
        "verify",
        files,
        {
            "post": {
                "network": "youtube",
                "state": "private",
                "posts": [{"id": "missing", "url": "https://www.youtube.com/watch?v=missing"}],
            },
            "sources": [{"path": str(files["video"])}],
        },
    )
    with pytest.raises(ValueError):
        RUNNER.runner._verbs["verify"](req)


def test_preview_writes_post_schema(files: dict[str, Path], fake: FakeYouTube) -> None:
    receipt = files["dir"] / "clip.post.json"
    receipt.write_text(
        json.dumps(
            {
                "network": "youtube",
                "account": "@lab",
                "state": "private",
                "posts": [{"id": "vid1", "url": "https://www.youtube.com/watch?v=vid1"}],
            }
        )
    )
    req = _req("preview", files, {"assets": [str(receipt)]})
    result = RUNNER.runner._verbs["preview"](req)
    preview = json.loads((files["dir"] / "clip.post.json.preview.json").read_text())
    assert result == {"assets": [{"file": "clip.post.json.preview.json"}]}
    assert preview["preview"] == 1
    assert preview["kind"] == "post"
    assert preview["network"] == "youtube"
    assert preview["account"] == "@lab"
    assert preview["state"] == "private"
    assert preview["posts"][0]["text"] == "La escuadra\n\nRecién salida del banco."
    assert preview["posts"][0]["url"] == "https://www.youtube.com/watch?v=vid1"
    assert "clip.mp4" in preview["images"]


def test_doctor_full_reports_channel(files: dict[str, Path], fake: FakeYouTube) -> None:
    req = _req("doctor", files, {"depth": "full"})
    checks = {c["name"]: c for c in RUNNER.runner._verbs["doctor"](req)["checks"]}
    assert checks["session"]["ok"] is True
    assert "Laboratorio" in checks["session"]["detail"]
    assert "@lab" in checks["session"]["detail"]


def test_doctor_quick_names_missing_secret(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("CLIENT_ID", "CLIENT_SECRET"):
        monkeypatch.setenv(f"FACET_SECRET_{name}", "s3cr3t")
    req = _req("doctor", files, {"depth": "quick"})
    checks = {c["name"]: c for c in RUNNER.runner._verbs["doctor"](req)["checks"]}
    assert checks["refresh-token"]["ok"] is False
    assert (
        "facet auth youtube" in checks["refresh-token"]["fix"]
        or "facet" in checks["refresh-token"]["fix"]
    )


def test_auth_returns_secrets(files: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACET_SECRET_CLIENT_ID", "cid")
    monkeypatch.setenv("FACET_SECRET_CLIENT_SECRET", "csecret")

    def _authorize(cid: str, csecret: str) -> dict[str, str]:
        return {"client-id": cid, "client-secret": csecret, "refresh-token": "rtok"}

    monkeypatch.setattr(RUNNER.youtube_client, "authorize", _authorize)
    req = _req("auth", files)
    result = RUNNER.runner._verbs["auth"](req)
    assert result == {
        "secrets": {"client-id": "cid", "client-secret": "csecret", "refresh-token": "rtok"}
    }


def test_auth_refuses_no_refresh(files: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACET_SECRET_CLIENT_ID", "cid")
    monkeypatch.setenv("FACET_SECRET_CLIENT_SECRET", "csecret")

    def _authorize(cid: str, csecret: str) -> dict[str, str]:
        raise YouTubeError("no refresh token was returned")

    monkeypatch.setattr(RUNNER.youtube_client, "authorize", _authorize)
    with pytest.raises(ValueError, match="refresh"):
        RUNNER.runner._verbs["auth"](_req("auth", files))


def test_auth_requires_client_id_secret(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FACET_SECRET_CLIENT_ID", raising=False)
    monkeypatch.setenv("FACET_SECRET_CLIENT_SECRET", "csecret")
    with pytest.raises((ValueError, KeyError)):
        RUNNER.runner._verbs["auth"](_req("auth", files))


def _at(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_run_scheduled_sets_private_publish_at_and_state(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    value = _at(timedelta(hours=2))
    req = _req("run", files, {"inputs": _inputs(files, **{"publish-at": value})})
    result = RUNNER.runner._verbs["run"](req)
    assert result["post"]["state"] == "scheduled"
    body = fake.upload_calls[-1]["body"]
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["publishAt"] == value


def test_run_refuses_publish_at_with_public_privacy(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    inputs = _inputs(files, privacy="public", **{"publish-at": _at(timedelta(hours=2))})
    with pytest.raises(ValueError, match="publish-at needs privacy private"):
        RUNNER.runner._verbs["run"](_req("run", files, {"inputs": inputs}))


def test_run_refuses_publish_at_less_than_a_minute_ahead(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    inputs = _inputs(files, **{"publish-at": _at(timedelta(seconds=30))})
    with pytest.raises(ValueError, match="minute ahead"):
        RUNNER.runner._verbs["run"](_req("run", files, {"inputs": inputs}))


def test_verify_scheduled_accepts_private_and_public(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    value = _at(timedelta(hours=2))
    run_res = RUNNER.runner._verbs["run"](
        _req("run", files, {"inputs": _inputs(files, **{"publish-at": value})})
    )
    assert run_res["post"]["state"] == "scheduled"
    req = _req(
        "verify",
        files,
        {"post": run_res["post"], "sources": [{"path": str(files["video"])}]},
    )
    assert RUNNER.runner._verbs["verify"](req)["state"] == "scheduled"
    fake.video_states["vid1"]["status"]["privacyStatus"] = "public"
    assert RUNNER.runner._verbs["verify"](req)["state"] == "scheduled"


def test_verify_scheduled_refuses_unlisted(files: dict[str, Path], fake: FakeYouTube) -> None:
    value = _at(timedelta(hours=2))
    run_res = RUNNER.runner._verbs["run"](
        _req("run", files, {"inputs": _inputs(files, **{"publish-at": value})})
    )
    assert run_res["post"]["state"] == "scheduled"
    fake.video_states["vid1"]["status"]["privacyStatus"] = "unlisted"
    req = _req(
        "verify",
        files,
        {"post": run_res["post"], "sources": [{"path": str(files["video"])}]},
    )
    with pytest.raises(ValueError, match="privacy"):
        RUNNER.runner._verbs["verify"](req)


def test_verify_scheduled_refuses_private_without_publish_at(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    value = _at(timedelta(hours=2))
    run_res = RUNNER.runner._verbs["run"](
        _req("run", files, {"inputs": _inputs(files, **{"publish-at": value})})
    )
    fake.video_states["vid1"]["status"]["privacyStatus"] = "private"
    fake.video_states["vid1"]["status"]["publishAt"] = ""
    req = _req(
        "verify",
        files,
        {"post": run_res["post"], "sources": [{"path": str(files["video"])}]},
    )
    with pytest.raises(ValueError, match="privacy"):
        RUNNER.runner._verbs["verify"](req)


def test_run_refuses_without_secrets(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in SECRETS:
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    with pytest.raises((ValueError, KeyError)):
        RUNNER.runner._verbs["run"](_req("run", files))


def _captions(files: dict[str, Path]) -> Path:
    path = files["dir"] / "subs.es.srt"
    path.write_text("1\n00:00:00,000 --> 00:00:01,000\nHola\n", encoding="utf-8")
    return path


def _fields_run(files: dict[str, Path], **over: Any) -> Any:
    inputs = _inputs(files, language="es", **{"audio-language": "es"})
    inputs.update(over)
    return _req("run", files, {"inputs": inputs})


def _full_run(files: dict[str, Path], fake: FakeYouTube) -> dict[str, Any]:
    captions = _captions(files)
    inputs = _inputs(
        files,
        language="es",
        **{"audio-language": "es", "playlist": "PL1", "captions": str(captions)},
    )
    inputs["captions-language"] = "es"
    return RUNNER.runner._verbs["run"](_req("run", files, {"inputs": inputs}))


def test_run_sends_language_tags_in_the_snippet(files: dict[str, Path], fake: FakeYouTube) -> None:
    RUNNER.runner._verbs["run"](_fields_run(files))
    snippet = fake.upload_calls[-1]["body"]["snippet"]
    assert snippet["defaultLanguage"] == "es"
    assert snippet["defaultAudioLanguage"] == "es"


def test_run_without_new_fields_keeps_todays_body_and_no_expected(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    result = RUNNER.runner._verbs["run"](_req("run", files))
    snippet = fake.upload_calls[-1]["body"]["snippet"]
    assert "defaultLanguage" not in snippet
    assert "defaultAudioLanguage" not in snippet
    assert "expected" not in result["post"]
    assert fake.playlist_members["PL1"] == set()
    assert fake.caption_uploads == []


def test_run_adds_playlist_and_captions_and_verify_reads_them_back(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    result = _full_run(files, fake)
    post = result["post"]
    assert post["expected"] == {
        "language": "es",
        "audio-language": "es",
        "playlist": "PL1",
        "captions-language": "es",
    }
    assert fake.playlist_members["PL1"] == {"vid1"}
    assert fake.caption_uploads == [
        {"video_id": "vid1", "path": str(files["dir"] / "subs.es.srt"), "lang": "es"}
    ]
    v_req = _req("verify", files, {"post": post, "sources": [{"path": str(files["video"])}]})
    verified = RUNNER.runner._verbs["verify"](v_req)
    assert verified["state"] == "private"
    checks = {c["field"]: c for c in verified["checks"]}
    assert set(checks) == {"language", "audio-language", "playlist", "captions-language"}
    assert all(c["ok"] is True for c in checks.values())


def test_verify_mismatch_on_stored_language_fails(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    post = _full_run(files, fake)["post"]
    fake.snippets["vid1"]["defaultLanguage"] = "en"
    v_req = _req("verify", files, {"post": post, "sources": [{"path": str(files["video"])}]})
    with pytest.raises(ValueError, match="language"):
        RUNNER.runner._verbs["verify"](v_req)


def test_verify_missing_captions_track_fails(files: dict[str, Path], fake: FakeYouTube) -> None:
    post = _full_run(files, fake)["post"]
    fake.caption_uploads.clear()
    v_req = _req("verify", files, {"post": post, "sources": [{"path": str(files["video"])}]})
    with pytest.raises(ValueError, match="captions-language"):
        RUNNER.runner._verbs["verify"](v_req)


def test_verify_video_missing_from_playlist_fails(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    post = _full_run(files, fake)["post"]
    fake.playlist_members["PL1"].clear()
    v_req = _req("verify", files, {"post": post, "sources": [{"path": str(files["video"])}]})
    with pytest.raises(ValueError, match="playlist"):
        RUNNER.runner._verbs["verify"](v_req)


def test_run_playlist_add_failure_warns_and_verify_then_fails(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    fake.playlist_add_error = YouTubeError("quota exceeded")
    post = _full_run(files, fake)["post"]
    assert post["posts"][0]["id"] == "vid1"
    assert any("playlist add failed" in w for w in post["warnings"])
    v_req = _req("verify", files, {"post": post, "sources": [{"path": str(files["video"])}]})
    with pytest.raises(ValueError, match="playlist"):
        RUNNER.runner._verbs["verify"](v_req)


def test_run_refuses_a_playlist_of_another_channel_before_upload(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    fake.playlists["PL9"] = "UC999"
    inputs = _inputs(files, playlist="PL9")
    with pytest.raises(ValueError, match="does not belong to the channel"):
        RUNNER.runner._verbs["run"](_req("run", files, {"inputs": inputs}))
    assert fake.upload_calls == []


def test_run_refuses_a_missing_playlist_and_never_creates_one(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    inputs = _inputs(files, playlist="PLnope")
    with pytest.raises(ValueError, match="does not exist"):
        RUNNER.runner._verbs["run"](_req("run", files, {"inputs": inputs}))
    assert fake.upload_calls == []
    assert "PLnope" not in fake.playlists


def test_run_refuses_before_upload_when_the_sign_in_lacks_the_permission(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    fake.scopes = {"https://www.googleapis.com/auth/youtube.upload"}
    inputs = _inputs(files, playlist="PL1")
    with pytest.raises(ValueError, match="youtube.force-ssl") as caught:
        RUNNER.runner._verbs["run"](_req("run", files, {"inputs": inputs}))
    assert "facet auth login youtube" in str(caught.value)
    assert fake.upload_calls == []


def test_doctor_full_names_a_missing_permission(files: dict[str, Path], fake: FakeYouTube) -> None:
    fake.scopes = {"https://www.googleapis.com/auth/youtube.upload"}
    req = _req("doctor", files, {"depth": "full"})
    checks = {c["name"]: c for c in RUNNER.runner._verbs["doctor"](req)["checks"]}
    assert checks["permission"]["ok"] is False
    assert "youtube.force-ssl" in checks["permission"]["detail"]
    assert checks["permission"]["fix"] == "facet auth login youtube"


def test_doctor_full_grants_permission_when_scope_held(
    files: dict[str, Path], fake: FakeYouTube
) -> None:
    req = _req("doctor", files, {"depth": "full"})
    checks = {c["name"]: c for c in RUNNER.runner._verbs["doctor"](req)["checks"]}
    assert checks["permission"]["ok"] is True
