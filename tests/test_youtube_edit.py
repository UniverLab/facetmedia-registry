"""The youtube edit capability: dry run, run, read-back and refusals, with the network replaced."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import tomllib
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "youtube"
FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"
UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
SECRETS = ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")
VID = "abcDEFgh123"
OTHER_VID = "zyxWVUts987"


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
            self.sources = list(data.get("sources") or [])
            self.post = dict(data.get("post") or {})

    class Runner:
        def verb(self, name: str):  # type: ignore[no-untyped-def]
            def register(function):  # type: ignore[no-untyped-def]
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
YouTubeError = RUNNER.youtube_client.YouTubeError
ChannelInfo = RUNNER.youtube_client.ChannelInfo
EDIT = RUNNER.video_edit


def _snippet(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "channelId": "UC123",
        "title": "Old",
        "description": "old description",
        "tags": ["a"],
        "categoryId": "28",
        "defaultLanguage": "es",
    }
    data.update(over)
    return data


class FakeEdit:
    """A recorded YouTube: the videos, playlists and captions, and every write it receives."""

    def __init__(self) -> None:
        self.channel_info = ChannelInfo(id="UC123", title="Laboratorio", handle="@lab")
        self.videos: dict[str, dict[str, Any]] = {
            VID: {"snippet": _snippet(), "status": {"privacyStatus": "public"}},
            OTHER_VID: {
                "snippet": _snippet(channelId="UCOTHER"),
                "status": {"privacyStatus": "public"},
            },
        }
        self.playlists: dict[str, str] = {"PL1": "UC123", "PLX": "UCOTHER"}
        self.members: dict[str, set[str]] = {"PL1": set()}
        self.tracks: dict[str, dict[str, str]] = {VID: {}}
        self.scopes: set[str] = {FORCE_SSL, UPLOAD}
        self.writes: list[str] = []
        self.snippet_calls: list[dict[str, Any]] = []
        self.fail: dict[str, Exception] = {}

    def _maybe_fail(self, name: str) -> None:
        self.writes.append(name)
        if name in self.fail:
            raise self.fail[name]

    def channel(self, client_id: str, client_secret: str, refresh_token: str) -> Any:
        return self.channel_info

    def video_full(
        self, client_id: str, client_secret: str, refresh_token: str, video_id: str
    ) -> dict[str, Any] | None:
        found = self.videos.get(video_id)
        return None if found is None else json.loads(json.dumps(found))

    def update_snippet(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        video_id: str,
        snippet: dict[str, Any],
    ) -> None:
        self._maybe_fail("update_snippet")
        self.snippet_calls.append({"video_id": video_id, "snippet": snippet})
        self.videos[video_id]["snippet"] = dict(snippet)

    def set_thumbnail(
        self, client_id: str, client_secret: str, refresh_token: str, video_id: str, path: Any
    ) -> None:
        self._maybe_fail("set_thumbnail")

    def playlist_channel_id(
        self, client_id: str, client_secret: str, refresh_token: str, playlist_id: str
    ) -> str | None:
        return self.playlists.get(playlist_id)

    def playlist_video_ids(
        self, client_id: str, client_secret: str, refresh_token: str, playlist_id: str
    ) -> set[str]:
        return set(self.members.get(playlist_id, set()))

    def add_to_playlist(
        self, client_id: str, client_secret: str, refresh_token: str, playlist_id: str, vid: str
    ) -> None:
        self._maybe_fail("add_to_playlist")
        self.members.setdefault(playlist_id, set()).add(vid)

    def remove_from_playlist(
        self, client_id: str, client_secret: str, refresh_token: str, playlist_id: str, vid: str
    ) -> None:
        self._maybe_fail("remove_from_playlist")
        self.members.setdefault(playlist_id, set()).discard(vid)

    def caption_tracks(
        self, client_id: str, client_secret: str, refresh_token: str, video_id: str
    ) -> dict[str, str]:
        return dict(self.tracks.get(video_id, {}))

    def upload_captions(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        video_id: str,
        path: Any,
        language: str,
    ) -> None:
        self._maybe_fail("upload_captions")
        self.tracks.setdefault(video_id, {})[language] = f"new-{language}"

    def update_caption(
        self, client_id: str, client_secret: str, refresh_token: str, track_id: str, path: Any
    ) -> None:
        self._maybe_fail(f"update_caption:{track_id}")

    def delete_caption(
        self, client_id: str, client_secret: str, refresh_token: str, track_id: str
    ) -> None:
        self._maybe_fail(f"delete_caption:{track_id}")

    def granted_scopes(self, client_id: str, client_secret: str, refresh_token: str) -> set[str]:
        return set(self.scopes)


@pytest.fixture()
def net(monkeypatch: pytest.MonkeyPatch) -> FakeEdit:
    fake = FakeEdit()
    for name in SECRETS:
        monkeypatch.setenv(f"FACET_SECRET_{name}", "s3cr3t")
    for name in (
        "channel",
        "video_full",
        "update_snippet",
        "set_thumbnail",
        "playlist_channel_id",
        "playlist_video_ids",
        "add_to_playlist",
        "remove_from_playlist",
        "caption_tracks",
        "upload_captions",
        "update_caption",
        "delete_caption",
        "granted_scopes",
    ):
        monkeypatch.setattr(RUNNER.youtube_client, name, getattr(fake, name))
    return fake


@pytest.fixture()
def files(tmp_path: Path) -> Path:
    (tmp_path / "subs.es.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHola\n")
    (tmp_path / "thumb.jpg").write_bytes(b"\xff\xd8\xff" + b"\x00" * 16)
    return tmp_path


def _req(verb: str, tmp: Path, inputs: dict[str, Any] | None = None, **extra: Any) -> Any:
    data: dict[str, Any] = {
        "verb": verb,
        "capability": "youtube.edit",
        "inputs": {"video": VID, **(inputs or {})},
        "out_dir": str(tmp),
        "piece_dir": str(tmp),
    }
    data.update(extra)
    return STUB.Request(data)


def test_parse_target_takes_a_bare_id_or_a_watch_url() -> None:
    assert EDIT.parse_target(VID) == VID
    assert EDIT.parse_target(f"https://www.youtube.com/watch?v={VID}&t=4") == VID
    assert EDIT.parse_target(f"https://youtu.be/{VID}") == VID


def test_parse_target_takes_a_shorts_link() -> None:
    assert EDIT.parse_target(f"https://www.youtube.com/shorts/{VID}") == VID
    assert EDIT.parse_target(f"https://youtube.com/shorts/{VID}") == VID
    assert EDIT.parse_target(f"https://youtube.com/shorts/{VID}/") == VID
    assert EDIT.parse_target(f"https://www.youtube.com/shorts/{VID}?feature=share") == VID
    assert EDIT.parse_target(f"youtube.com/shorts/{VID}") == VID


def test_parse_target_refuses_a_shorts_link_on_another_host() -> None:
    with pytest.raises(ValueError, match="youtube.com/shorts/"):
        EDIT.parse_target(f"https://example.com/shorts/{VID}")


@pytest.mark.parametrize(
    "value",
    [
        "not a video",
        "https://example.com/x",
        "https://youtube.com/shorts/",
        "https://youtube.com/shorts/short",
        "",
        None,
        7,
    ],
)
def test_parse_target_refuses_anything_else(value: Any) -> None:
    with pytest.raises(ValueError, match="video|names no video"):
        EDIT.parse_target(value)


def test_parse_target_error_lists_the_shorts_form() -> None:
    with pytest.raises(ValueError, match="youtube.com/shorts/ link"):
        EDIT.parse_target("https://example.com/x")


def test_dry_run_shows_each_field_as_old_to_new_and_writes_nothing(
    files: Path, net: FakeEdit
) -> None:
    result = RUNNER.dry_run(_req("dry-run", files, {"title": "New", "tags": ["a"]}))
    assert "title: Old -> New" in result["warnings"]
    assert "tags: kept (a)" in result["warnings"]
    assert net.writes == []


def test_dry_run_refuses_a_video_not_on_the_channel_or_missing(files: Path, net: FakeEdit) -> None:
    with pytest.raises(ValueError, match="not on the signed-in channel or does not exist"):
        RUNNER.dry_run(_req("dry-run", files, {"video": OTHER_VID, "title": "New"}))
    with pytest.raises(ValueError, match="not on the signed-in channel or does not exist"):
        RUNNER.dry_run(_req("dry-run", files, {"video": "missingvid1", "title": "New"}))
    assert net.writes == []


def test_run_refuses_a_video_not_on_the_channel_before_any_write(
    files: Path, net: FakeEdit
) -> None:
    with pytest.raises(ValueError, match="not on the signed-in channel"):
        RUNNER.run(_req("run", files, {"video": OTHER_VID, "title": "New"}))
    assert net.writes == []


def test_an_edit_that_changes_nothing_is_refused_as_an_empty_change(
    files: Path, net: FakeEdit
) -> None:
    with pytest.raises(ValueError, match="empty change"):
        RUNNER.dry_run(_req("dry-run", files, {"title": "Old", "tags": ["a"]}))
    with pytest.raises(ValueError, match="empty change"):
        RUNNER.run(_req("run", files, {"title": "Old"}))
    assert net.writes == []


def test_run_keeps_the_category_and_every_unnamed_field(files: Path, net: FakeEdit) -> None:
    RUNNER.run(_req("run", files, {"title": "New"}))
    assert len(net.snippet_calls) == 1
    snippet = net.snippet_calls[0]["snippet"]
    assert snippet["title"] == "New"
    assert snippet["categoryId"] == "28"
    assert snippet["defaultLanguage"] == "es"
    assert snippet["description"] == "old description"
    assert snippet["tags"] == ["a"]
    assert "status" not in net.snippet_calls[0]


def test_run_replaces_the_tags_it_names(files: Path, net: FakeEdit) -> None:
    RUNNER.run(_req("run", files, {"tags": [{"tag": "x"}, "y"]}))
    assert net.snippet_calls[0]["snippet"]["tags"] == ["x", "y"]


def test_a_playlist_the_video_is_already_in_is_kept_not_inserted(
    files: Path, net: FakeEdit
) -> None:
    net.members["PL1"] = {VID}
    result = RUNNER.dry_run(_req("dry-run", files, {"playlist": "PL1", "title": "New"}))
    assert "playlist: kept (member)" in result["warnings"]
    RUNNER.run(_req("run", files, {"playlist": "PL1", "title": "New"}))
    assert "add_to_playlist" not in net.writes


def test_a_playlist_the_video_is_not_in_is_added(files: Path, net: FakeEdit) -> None:
    RUNNER.run(_req("run", files, {"playlist": "PL1", "title": "New"}))
    assert "add_to_playlist" in net.writes
    assert VID in net.members["PL1"]


def test_a_playlist_of_another_channel_is_refused_before_any_write(
    files: Path, net: FakeEdit
) -> None:
    with pytest.raises(ValueError, match="does not belong to the channel"):
        RUNNER.run(_req("run", files, {"playlist": "PLX", "title": "New"}))
    assert net.writes == []


def test_playlist_remove_only_acts_when_the_video_is_a_member(files: Path, net: FakeEdit) -> None:
    RUNNER.run(_req("run", files, {"title": "New"}))
    assert "remove_from_playlist" not in net.writes
    net.members["PL1"] = {VID}
    RUNNER.run(_req("run", files, {"playlist-remove": "PL1", "title": "New"}))
    assert "remove_from_playlist" in net.writes
    assert VID not in net.members["PL1"]


def test_captions_in_a_language_the_video_has_are_replaced(files: Path, net: FakeEdit) -> None:
    net.tracks[VID] = {"es": "T-es"}
    captions = {"captions": "subs.es.srt", "captions-language": "es"}
    result = RUNNER.dry_run(_req("dry-run", files, captions))
    assert "captions (es): present -> replaced" in result["warnings"]
    RUNNER.run(_req("run", files, captions))
    assert "update_caption:T-es" in net.writes
    assert "upload_captions" not in net.writes


def test_captions_in_a_new_language_are_uploaded(files: Path, net: FakeEdit) -> None:
    RUNNER.run(_req("run", files, {"captions": "subs.es.srt", "captions-language": "es"}))
    assert "upload_captions" in net.writes
    assert "update_caption:T-es" not in net.writes


def test_captions_are_removed_only_when_the_piece_names_the_language(
    files: Path, net: FakeEdit
) -> None:
    net.tracks[VID] = {"en": "T-en"}
    RUNNER.run(_req("run", files, {"title": "New"}))
    assert not [w for w in net.writes if w.startswith("delete_caption")]
    RUNNER.run(_req("run", files, {"captions-remove-language": "en"}))
    assert "delete_caption:T-en" in net.writes


def test_a_missing_youtube_force_ssl_grant_is_named_in_the_dry_run(
    files: Path, net: FakeEdit
) -> None:
    net.scopes = {UPLOAD}
    result = RUNNER.dry_run(_req("dry-run", files, {"title": "New"}))
    line = next(w for w in result["warnings"] if w.startswith("permission missing"))
    assert "youtube.force-ssl" in line
    assert "facet auth login youtube" in line
    assert net.writes == []


def test_run_refuses_before_writing_when_the_grant_is_missing(files: Path, net: FakeEdit) -> None:
    net.scopes = {UPLOAD}
    with pytest.raises(ValueError, match="youtube.force-ssl") as caught:
        RUNNER.run(_req("run", files, {"title": "New"}))
    assert "facet auth login youtube" in str(caught.value)
    assert net.writes == []


def test_verify_passes_after_a_run_reads_the_fields_back(files: Path, net: FakeEdit) -> None:
    net.tracks[VID] = {}
    inputs = {
        "title": "New",
        "tags": ["x"],
        "playlist": "PL1",
        "captions": "subs.es.srt",
        "captions-language": "es",
    }
    post = RUNNER.run(_req("run", files, inputs))["post"]
    assert post["action"] == "edit"
    assert post["id"] == VID
    result = RUNNER.verify(_req("verify", files, post=post))
    assert all(check["ok"] for check in result["checks"])
    assert {check["field"] for check in result["checks"]} >= {"title", "tags", "playlist"}


def test_verify_names_a_title_that_does_not_read_back(files: Path, net: FakeEdit) -> None:
    post = RUNNER.run(_req("run", files, {"title": "New"}))["post"]
    net.videos[VID]["snippet"]["title"] = "Somebody else"
    with pytest.raises(ValueError, match="different title"):
        RUNNER.verify(_req("verify", files, post=post))


def test_a_failed_write_is_a_warning_and_the_read_back_then_fails(
    files: Path, net: FakeEdit
) -> None:
    net.fail["update_snippet"] = YouTubeError("quota")
    post = RUNNER.run(_req("run", files, {"title": "New"}))["post"]
    assert any("video update failed" in w for w in post["warnings"])
    with pytest.raises(ValueError, match="different title"):
        RUNNER.verify(_req("verify", files, post=post))


def test_verify_names_a_playlist_membership_that_was_lost(files: Path, net: FakeEdit) -> None:
    post = RUNNER.run(_req("run", files, {"playlist": "PL1", "title": "New"}))["post"]
    net.members["PL1"] = set()
    with pytest.raises(ValueError, match="different playlist"):
        RUNNER.verify(_req("verify", files, post=post))


def test_the_receipt_names_each_changed_field_with_old_and_new(files: Path, net: FakeEdit) -> None:
    post = RUNNER.run(_req("run", files, {"title": "New", "tags": ["a"]}))["post"]
    assert post["changes"] == [{"field": "title", "old": "Old", "new": "New"}]


def test_preview_writes_the_changed_fields_next_to_the_link(files: Path, net: FakeEdit) -> None:
    post = RUNNER.run(_req("run", files, {"title": "New"}))["post"]
    receipt = files / "receipt.json"
    receipt.write_text(json.dumps(post))
    result = RUNNER.preview(_req("preview", files, assets=[receipt]))
    data = json.loads((files / result["assets"][0]["file"]).read_text())
    assert data["posts"][0]["text"] == "title: Old -> New"
    assert data["posts"][0]["url"].endswith(VID)


def test_captions_need_their_language_and_a_playlist_is_not_both_add_and_remove(
    files: Path, net: FakeEdit
) -> None:
    with pytest.raises(ValueError, match="captions need captions-language"):
        RUNNER.dry_run(_req("dry-run", files, {"captions": "subs.es.srt"}))
    with pytest.raises(ValueError, match="same playlist"):
        RUNNER.dry_run(_req("dry-run", files, {"playlist": "PL1", "playlist-remove": "PL1"}))


def test_the_edit_capability_is_declared_as_an_outward_post() -> None:
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    edit = manifest["capabilities"]["edit"]
    assert edit["kind"] == "post"
    assert edit["outward"] is True
    assert edit["preview"] == {"viewer": "post"}
    assert {"video", "playlist-remove", "captions-remove-language"} <= set(edit["inputs"])
    assert edit["i18n"]["es"]["summary"]


CORE_POST_FIXTURE = ROOT / "tests" / "fixtures" / "youtube-edit-post.json"


def _core_post() -> dict[str, Any]:
    """The post section the core's receipt writer produced for a youtube edit."""
    return json.loads(CORE_POST_FIXTURE.read_text(encoding="utf-8"))


def test_verify_reads_the_video_from_the_core_post_section(
    files: Path, net: FakeEdit, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[str] = []
    original = net.video_full

    def spy(*args: Any) -> Any:
        read.append(args[-1])
        return original(*args)

    monkeypatch.setattr(RUNNER.youtube_client, "video_full", spy)
    post = _core_post()
    assert "id" not in post
    result = RUNNER.verify(_req("verify", files, post=post))
    assert read == [post["posts"][0]["id"]]
    assert result["state"] == post["state"]


@pytest.mark.parametrize(
    "post",
    [
        {"state": "published"},
        {"state": "published", "posts": []},
        {"state": "published", "posts": [{"url": "https://www.youtube.com/watch?v=x"}]},
        {"state": "published", "posts": [{"id": ""}]},
        {"state": "published", "posts": ["abcDEFgh123"]},
    ],
)
def test_verify_refuses_a_receipt_with_no_video_id_in_posts(
    files: Path, net: FakeEdit, post: dict[str, Any]
) -> None:
    with pytest.raises(ValueError, match="the receipt names no video id"):
        RUNNER.verify(_req("verify", files, post=post))


def test_preview_names_the_video_from_the_core_post_section(files: Path, net: FakeEdit) -> None:
    receipt = files / "receipt.json"
    receipt.write_text(json.dumps({**_core_post(), "changes": []}))
    result = RUNNER.preview(_req("preview", files, assets=[receipt]))
    data = json.loads((files / result["assets"][0]["file"]).read_text())
    assert VID in data["summary"]
