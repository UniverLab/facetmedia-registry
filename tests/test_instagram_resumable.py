"""The resumable video upload of the unified method, against the fake Graph and the fake bucket.

A reel, a video story and a carousel's video are uploaded from disk with no
storage secret stored; an interrupted send resumes from the confirmed byte;
an image still needs the bucket; an old-method account still stages its
video. The fakes answer on 127.0.0.1 and nothing touches ~/.facet.
"""

from __future__ import annotations

import importlib
import os
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from instagram_fakes import FakeGraph, FakeS3, Reply, fake_graph, fake_s3, meta_error
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"
sys.path.insert(0, str(PACKAGE))

FAKE_TOKEN = "IGQVJ-fake-resumable-token-0123456789"
ACCOUNT_ID = "17"
CREATE = f"/v27.0/{ACCOUNT_ID}/media"
PUBLISH = f"/v27.0/{ACCOUNT_ID}/media_publish"
ME = "/v27.0/me"
ASSIGNED = "/v27.0/me/assigned_instagram_accounts"
LIMIT = f"/v27.0/{ACCOUNT_ID}/content_publishing_limit"
CAROUSEL_ID = "CAROUSEL-1"
CAROUSEL_PATH = f"/v27.0/{CAROUSEL_ID}"
MEDIA = "M-1"
MEDIA_PATH = f"/v27.0/{MEDIA}"
PERMALINK = "https://www.instagram.com/p/RES123/"
PROFILE = "https://www.instagram.com/facetlab/"
ENV_NAMES = {
    "access-token": "FACET_SECRET_ACCESS_TOKEN",
    "token-expires-at": "FACET_SECRET_TOKEN_EXPIRES_AT",
    "signin-method": "FACET_SECRET_SIGNIN_METHOD",
    "storage-endpoint": "FACET_SECRET_STORAGE_ENDPOINT",
    "storage-bucket": "FACET_SECRET_STORAGE_BUCKET",
    "storage-region": "FACET_SECRET_STORAGE_REGION",
    "storage-access-key": "FACET_SECRET_STORAGE_ACCESS_KEY",
    "storage-secret-key": "FACET_SECRET_STORAGE_SECRET_KEY",
}
STORAGE_VALUES = {
    "storage-bucket": "facet-staging",
    "storage-region": "auto",
    "storage-access-key": "FAKE-RES-ACCESS-KEY",
    "storage-secret-key": "FAKE-RES-SECRET-KEY",
}
VIDEO = bytes(range(256)) * 4
CONFIRMED = 500
EXPECTED_UPLOADS = 4
RESUMES_ALLOWED = 3
RESTARTED_CONTAINERS = 2
CAPTION = "Un vídeo del laboratorio #taller"


def _stub_sdk() -> types.ModuleType:
    """The runner SDK stand-in: each secret comes from its FACET_SECRET_* variable."""
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(self, inputs: dict[str, Any], piece_dir: Path, sources: Any = None) -> None:
            self.inputs = inputs
            self.piece_dir = piece_dir
            self.sources = sources or []
            self.depth = "quick"

    class Runner:
        def verb(self, name: str):  # type: ignore[no-untyped-def]
            return lambda function: function

        def main(self) -> None:
            raise SystemExit(0)

    def secret(name: str) -> str:
        try:
            return os.environ[ENV_NAMES[name]]
        except KeyError:
            raise KeyError(f"secret {name} is not set; run facet secret set") from None

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    return stub


def _load_post() -> types.ModuleType:
    """The package's post module, loaded fresh against this file's SDK stand-in."""
    sys.modules["facet_runner_sdk"] = _stub_sdk()
    for name in ("instagram_post", "instagram_resumable", "instagram_storage", "instagram_client"):
        sys.modules.pop(name, None)
    return importlib.import_module("instagram_post")


POST = _load_post()
Request = sys.modules["facet_runner_sdk"].Request  # type: ignore[attr-defined]


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """No secret is stored until a test stores one; the poll never sleeps."""
    for variable in ENV_NAMES.values():
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(POST, "SLEEP", lambda seconds: None)
    return monkeypatch


@pytest.fixture
def unified(env: pytest.MonkeyPatch) -> Iterator[FakeGraph]:
    """A unified account: the access token only, no expiry and no storage secret."""
    env.setenv(ENV_NAMES["access-token"], FAKE_TOKEN)
    env.setenv(ENV_NAMES["signin-method"], "unified")
    with fake_graph() as fake:
        env.setattr(POST.instagram_client, "API_BASE", fake.url)
        _route_account(fake)
        _route_unified_account(fake)
        yield fake


@pytest.fixture
def bucket(env: pytest.MonkeyPatch) -> Iterator[FakeS3]:
    with fake_s3() as store:
        env.setenv(ENV_NAMES["storage-endpoint"], store.url)
        for name, value in STORAGE_VALUES.items():
            env.setenv(ENV_NAMES[name], value)
        yield store


def _route_account(graph: FakeGraph) -> None:
    """The account read, the quota, the publish and the permalink of a professional account."""
    graph.route(
        "GET",
        ME,
        {"user_id": ACCOUNT_ID, "username": "facetlab", "account_type": "BUSINESS"},
    )
    graph.route("GET", LIMIT, {"data": [{"quota_usage": 1, "config": {"quota_total": 50}}]})
    graph.route("POST", PUBLISH, {"id": MEDIA})
    graph.route("GET", MEDIA_PATH, {"permalink": PERMALINK})


def _route_unified_account(graph: FakeGraph) -> None:
    """A system-user token: the account is the assigned one, and /me refuses user_id like Meta."""
    graph.route(
        "GET",
        ME,
        meta_error("(#100) Tried accessing nonexisting field (user_id)", code=100),
        status=400,
    )
    graph.route(
        "GET",
        ASSIGNED,
        {"data": [{"id": ACCOUNT_ID, "username": "facetlab"}]},
    )


def _route_containers(graph: FakeGraph, uploads: int = 1) -> None:
    """Answer each resumable create with its own container id and upload address, in order."""
    numbers = iter(range(1, 100))

    def create(query: dict[str, str]) -> dict[str, Any]:
        if query.get("media_type") == "CAROUSEL":
            return {"id": CAROUSEL_ID}
        number = next(numbers)
        return {"id": f"C-{number}", "uri": f"{graph.url}/ig-api-upload/U-{number}"}

    graph.respond("POST", CREATE, create)
    for number in range(1, uploads + 1):
        graph.route("POST", f"/ig-api-upload/U-{number}", {"success": True})
        graph.route("GET", f"/v27.0/C-{number}", {"status_code": "FINISHED"})
    graph.route("GET", CAROUSEL_PATH, {"status_code": "FINISHED"})


def _video(tmp_path: Path, name: str = "clip.mp4", data: bytes = VIDEO) -> str:
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def _request(tmp_path: Path, media: list[dict[str, str]], story: bool = False) -> Any:
    inputs: dict[str, Any] = {"caption": CAPTION, "media": media}
    if story:
        inputs["story"] = True
    return Request(inputs, tmp_path)


def _creates(graph: FakeGraph) -> list[dict[str, str]]:
    return [item["query"] for item in graph.seen(CREATE)]


def _uploads(graph: FakeGraph) -> list[dict[str, Any]]:
    return [item for item in graph.requests if item["path"].startswith("/ig-api-upload/")]


def _publish_query(graph: FakeGraph) -> dict[str, str]:
    return graph.seen(PUBLISH)[0]["query"]


def test_a_reel_uploads_from_disk_with_no_storage_secret(
    tmp_path: Path, unified: FakeGraph
) -> None:
    _route_containers(unified)
    receipt = POST.publish(_request(tmp_path, [{"path": _video(tmp_path)}]))
    assert receipt["state"] == "published"
    assert receipt["posts"] == [{"id": MEDIA, "url": PERMALINK}]
    [create] = _creates(unified)
    assert create == {
        "media_type": "REELS",
        "caption": CAPTION,
        "upload_type": "resumable",
    }
    [upload] = _uploads(unified)
    assert upload["headers"]["Authorization"] == f"OAuth {FAKE_TOKEN}"
    assert upload["headers"]["offset"] == "0"
    assert upload["headers"]["file_size"] == str(len(VIDEO))
    assert upload["body"] == VIDEO
    assert _publish_query(unified) == {"creation_id": "C-1"}


def test_a_story_uploads_as_stories_with_no_caption(tmp_path: Path, unified: FakeGraph) -> None:
    _route_containers(unified)
    request = _request(tmp_path, [{"path": _video(tmp_path)}], story=True)
    receipt = POST.publish(request)
    assert receipt["state"] == "published"
    [create] = _creates(unified)
    assert create == {"media_type": "STORIES", "upload_type": "resumable"}
    assert _uploads(unified)[0]["body"] == VIDEO


def test_a_carousel_of_two_videos_uploads_each_child_from_disk(
    tmp_path: Path, unified: FakeGraph
) -> None:
    _route_containers(unified, uploads=2)
    media = [{"path": _video(tmp_path, "a.mp4")}, {"path": _video(tmp_path, "b.mp4")}]
    receipt = POST.publish(_request(tmp_path, media))
    assert receipt["state"] == "published"
    children = [query for query in _creates(unified) if query.get("media_type") == "VIDEO"]
    assert children == [
        {"media_type": "VIDEO", "is_carousel_item": "true", "upload_type": "resumable"},
        {"media_type": "VIDEO", "is_carousel_item": "true", "upload_type": "resumable"},
    ]
    [carousel] = [query for query in _creates(unified) if query.get("media_type") == "CAROUSEL"]
    assert carousel["children"] == "C-1,C-2"
    assert [item["body"] for item in _uploads(unified)] == [VIDEO, VIDEO]


def test_an_interrupted_send_resumes_from_the_confirmed_byte(
    tmp_path: Path, unified: FakeGraph
) -> None:
    _route_containers(unified)
    unified.sequence(
        "POST",
        "/ig-api-upload/U-1",
        [Reply(status=500, body=b"{}"), Reply(body=b'{"success": true}')],
    )
    unified.respond("GET", "/v27.0/C-1", _confirmed(CONFIRMED))
    receipt = POST.publish(_request(tmp_path, [{"path": _video(tmp_path)}]))
    assert receipt["state"] == "published"
    first, second = _uploads(unified)
    assert first["headers"]["offset"] == "0"
    assert second["headers"]["offset"] == str(CONFIRMED)
    assert second["headers"]["Content-Length"] == str(len(VIDEO) - CONFIRMED)
    assert second["body"] == VIDEO[CONFIRMED:]
    [status] = [
        item for item in unified.seen("/v27.0/C-1") if item["query"].get("fields") == "video_status"
    ]
    assert status["query"] == {"fields": "video_status"}
    assert len(_creates(unified)) == 1


def test_a_container_instagram_no_longer_knows_starts_the_upload_again(
    tmp_path: Path, unified: FakeGraph
) -> None:
    _route_containers(unified, uploads=2)
    unified.sequence("POST", "/ig-api-upload/U-1", [Reply(status=500, body=b"{}")])
    unified.route("GET", "/v27.0/C-1", meta_error("Unknown", code=100), status=404)
    receipt = POST.publish(_request(tmp_path, [{"path": _video(tmp_path)}]))
    assert receipt["state"] == "published"
    assert len(_creates(unified)) == RESTARTED_CONTAINERS
    second = _uploads(unified)[-1]
    assert second["path"] == "/ig-api-upload/U-2"
    assert second["headers"]["offset"] == "0"
    assert second["body"] == VIDEO
    assert _publish_query(unified) == {"creation_id": "C-2"}


def test_more_than_three_resumes_fail_and_name_the_confirmed_bytes(
    tmp_path: Path, unified: FakeGraph
) -> None:
    _route_containers(unified)
    unified.route("POST", "/ig-api-upload/U-1", {"error": "down"}, status=500)
    unified.respond("GET", "/v27.0/C-1", _confirmed(CONFIRMED))
    with pytest.raises(ValueError, match=f"after {RESUMES_ALLOWED} resumes") as raised:
        POST.publish(_request(tmp_path, [{"path": _video(tmp_path)}]))
    assert f"Instagram confirmed {CONFIRMED} bytes" in str(raised.value)
    assert len(_uploads(unified)) == EXPECTED_UPLOADS
    assert unified.seen(PUBLISH) == []


def test_an_image_still_needs_the_storage_secrets(tmp_path: Path, unified: FakeGraph) -> None:
    image = tmp_path / "banco.png"
    Image.new("RGB", (800, 1000), "red").save(image, "PNG")
    request = _request(tmp_path, [{"path": str(image), "alt": "Una escuadra"}])
    with pytest.raises(ValueError, match="storage-endpoint is not stored"):
        POST.publish(request)
    dry = POST.dry_run_answer(request)
    assert (
        "secret storage-bucket is not set; run facet secret set instagram storage-bucket"
        in (dry["posts"][0]["warnings"])
    )


def test_an_old_method_account_still_stages_its_video_in_the_bucket(
    tmp_path: Path, env: pytest.MonkeyPatch, bucket: FakeS3
) -> None:
    env.setenv(ENV_NAMES["access-token"], FAKE_TOKEN)
    env.setenv(ENV_NAMES["token-expires-at"], "2027-01-01T00:00:00Z")
    with fake_graph() as graph:
        env.setattr(POST.instagram_client, "API_BASE", graph.url)
        _route_account(graph)
        graph.route("POST", CREATE, {"id": "C-1"})
        graph.route("GET", "/v27.0/C-1", {"status_code": "FINISHED"})
        POST.publish(_request(tmp_path, [{"path": _video(tmp_path)}]))
    [create] = _creates(graph)
    assert create["media_type"] == "REELS"
    assert create["video_url"].startswith(bucket.url)
    assert "upload_type" not in create
    assert len(bucket.uploads()) == 1
    assert bucket.objects == {}


def test_a_story_is_refused_on_the_old_method(tmp_path: Path, env: pytest.MonkeyPatch) -> None:
    env.setenv(ENV_NAMES["access-token"], FAKE_TOKEN)
    env.setenv(ENV_NAMES["token-expires-at"], "2027-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="Unified Login"):
        POST.piece_of(
            {"caption": CAPTION, "media": [{"path": _video(tmp_path)}], "story": True}, tmp_path
        )


def _confirmed(sent: int) -> Any:
    """A video_status answer that says ``sent`` bytes are confirmed; other GETs answer FINISHED."""

    def answer(query: dict[str, str]) -> dict[str, Any]:
        if query.get("fields") == "video_status":
            return {"video_status": {"uploading_phase": {"bytes_transferred": sent}}}
        return {"status_code": "FINISHED"}

    return answer


def test_a_unified_account_rehearses_publishes_links_and_verifies_without_me_or_the_old_host(
    tmp_path: Path, unified: FakeGraph, env: pytest.MonkeyPatch
) -> None:
    """The system-user token has no /me account: every step reads the assigned one on one host."""

    def old_host() -> str:
        raise AssertionError("the old method's host was used on a unified account")

    env.setattr(POST.instagram_client, "legacy_base", old_host)
    _route_containers(unified)
    unified.route(
        "GET",
        MEDIA_PATH,
        {"permalink": PERMALINK, "media_type": "VIDEO", "caption": CAPTION},
    )
    request = _request(tmp_path, [{"path": _video(tmp_path)}])
    rehearsal = POST.dry_run_answer(request)["posts"][0]
    assert rehearsal["account"] == "@facetlab"
    receipt = POST.publish(request)
    assert receipt["state"] == "published"
    assert receipt["account"] == "@facetlab"
    assert receipt["posts"][0] == {"id": MEDIA, "url": PERMALINK}
    sys.modules.pop("instagram_verify", None)
    env.setitem(sys.modules, "instagram_post", POST)
    env.setitem(sys.modules, "instagram_client", POST.instagram_client)
    verify = importlib.import_module("instagram_verify")
    answer = verify.verify_answer(
        types.SimpleNamespace(inputs=request.inputs, post=receipt, sources=[], depth="quick")
    )
    assert answer["state"] == "published"
    assert unified.seen(ME) == []
    assert unified.seen(ASSIGNED)
