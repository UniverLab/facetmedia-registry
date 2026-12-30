"""The instagram.post capability: the dry-run answer and the publish, against the fakes.

The fake Instagram Graph and the fake S3 bucket answer on 127.0.0.1. The
poll clock is injected, so no test sleeps. The secrets come from a stand-in
for facet's secret reader; nothing touches the network or ~/.facet.
"""

from __future__ import annotations

import importlib
import io
import itertools
import os
import sys
import types
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from instagram_fakes import FakeGraph, FakeS3, fake_graph, fake_s3
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"
sys.path.insert(0, str(PACKAGE))

FAKE_TOKEN = "IGQVJ-fake-post-token-0123456789"
ACCOUNT_ID = "17"
CONTAINER = "C-1"
MEDIA = "M-1"
PERMALINK = "https://www.instagram.com/p/ABC123/"
PROFILE = "https://www.instagram.com/facetlab/"
ME = "/v27.0/me"
LIMIT = f"/v27.0/{ACCOUNT_ID}/content_publishing_limit"
CREATE = f"/v27.0/{ACCOUNT_ID}/media"
PUBLISH = f"/v27.0/{ACCOUNT_ID}/media_publish"
CONTAINER_PATH = f"/v27.0/{CONTAINER}"
MEDIA_PATH = f"/v27.0/{MEDIA}"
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
    "storage-access-key": "FAKE-POST-ACCESS-KEY",
    "storage-secret-key": "FAKE-POST-SECRET-KEY",
}
SECRET_TEXTS = (FAKE_TOKEN, "FAKE-POST-SECRET-KEY")
JPEG_MAGIC = b"\xff\xd8"
POLL_GAP_S = 60.0
FULL_WAIT_S = 300.0
FINISH_ON_POLL = 2
POLLS_WHEN_FINISHED_LATER = 3
DRY_RUN_IMAGE_SIZE = "800x1000"


def _stub_sdk() -> types.ModuleType:
    """The runner SDK stand-in: each secret comes from its FACET_SECRET_* variable."""
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(
            self,
            inputs: dict[str, Any],
            piece_dir: Path,
            sources: list[dict[str, Any]] | None = None,
            depth: str = "quick",
        ) -> None:
            self.inputs = inputs
            self.piece_dir = piece_dir
            self.sources = sources or []
            self.depth = depth
            self.post: dict[str, Any] = {}

    class Runner:
        def __init__(self) -> None:
            self.verbs: dict[str, Any] = {}

        def verb(self, name: str):  # type: ignore[no-untyped-def]
            def register(function):  # type: ignore[no-untyped-def]
                self.verbs[name] = function
                return function

            return register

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
    for name in ("instagram_post", "instagram_storage", "instagram_client", "instagram_media"):
        sys.modules.pop(name, None)
    return importlib.import_module("instagram_post")


POST = _load_post()
Request = sys.modules["facet_runner_sdk"].Request  # type: ignore[attr-defined]


class Clock:
    """A fake monotonic clock: each sleep advances it, nothing waits for real.

    ``hook`` runs after each sleep with the number of sleeps so far, so a test
    can change what the fake Graph answers between two polls.
    """

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []
        self.hook: Callable[[int], None] = lambda count: None

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        self.hook(len(self.sleeps))


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """No secret is stored until a test stores one."""
    for variable in ENV_NAMES.values():
        monkeypatch.delenv(variable, raising=False)
    return monkeypatch


@pytest.fixture
def clock(env: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    env.setattr(POST, "CLOCK", fake)
    env.setattr(POST, "SLEEP", fake.sleep)
    return fake


@pytest.fixture
def graph(env: pytest.MonkeyPatch) -> Iterator[FakeGraph]:
    """A fake Graph that answers the whole publish of a professional account."""
    with fake_graph() as fake:
        env.setattr(POST.instagram_client, "API_BASE", fake.url)
        _route_publish(fake)
        yield fake


@pytest.fixture
def bucket(env: pytest.MonkeyPatch) -> Iterator[FakeS3]:
    """A fake staging bucket, with the storage secrets stored to point at it."""
    with fake_s3() as store:
        env.setenv(ENV_NAMES["storage-endpoint"], store.url)
        for name, value in STORAGE_VALUES.items():
            env.setenv(ENV_NAMES[name], value)
        yield store


def _route_publish(graph: FakeGraph, account_type: str = "BUSINESS") -> None:
    """The routes of a successful publish: account, quota, container, publish and permalink."""
    graph.route(
        "GET",
        ME,
        {"user_id": ACCOUNT_ID, "username": "facetlab", "account_type": account_type},
    )
    graph.route(
        "GET",
        LIMIT,
        {"data": [{"quota_usage": 3, "config": {"quota_total": 100}}]},
    )
    graph.route("POST", CREATE, {"id": CONTAINER})
    graph.route("GET", CONTAINER_PATH, {"status_code": "FINISHED"})
    graph.route("POST", PUBLISH, {"id": MEDIA})
    graph.route("GET", MEDIA_PATH, {"permalink": PERMALINK})


def _token(env: pytest.MonkeyPatch) -> None:
    """A stored old-method token: its sign-in stored an expiry, so media stages in the bucket."""
    env.setenv(ENV_NAMES["access-token"], FAKE_TOKEN)
    env.setenv(ENV_NAMES["token-expires-at"], "2027-01-01T00:00:00Z")


def _image(tmp_path: Path, size: tuple[int, int] = (800, 1000)) -> Path:
    path = tmp_path / "banco.png"
    Image.new("RGB", size, "red").save(path, "PNG")
    return path


def _request(
    tmp_path: Path,
    caption: str = "La escuadra del laboratorio #taller",
    media: list[dict[str, Any]] | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> Any:
    image = _image(tmp_path)
    items = media if media is not None else [{"path": str(image), "alt": "Una escuadra"}]
    return Request({"caption": caption, "media": items}, tmp_path, sources=sources)


def _secrets_absent(*texts: str) -> None:
    for text in texts:
        for secret_text in SECRET_TEXTS:
            assert secret_text not in text


def test_the_dry_run_answers_one_post_and_sends_nothing(
    tmp_path: Path, graph: FakeGraph, bucket: FakeS3
) -> None:
    answer = POST.dry_run_answer(_request(tmp_path))
    assert graph.requests == []
    assert bucket.requests == []
    [post] = answer["posts"]
    assert post["text"] == "La escuadra del laboratorio #taller"
    assert post["account"] == "@not-read"
    assert post["media"] == [str(tmp_path / "banco.png")]
    assert post["cost"] is None
    joined = " ".join(post["warnings"])
    assert f"a JPEG of {DRY_RUN_IMAGE_SIZE} pixels" in joined
    assert "facet/" in joined and "then deleted" in joined
    assert "the post goes to the account of the stored token" in post["warnings"]
    assert "marked as AI-generated" not in joined


def test_the_dry_run_names_each_unset_secret_with_its_fix(tmp_path: Path, env: Any) -> None:
    post = POST.dry_run_answer(_request(tmp_path))["posts"][0]
    assert (
        "secret access-token is not set; run facet secret set instagram access-token"
        in (post["warnings"])
    )
    assert (
        "secret storage-bucket is not set; run facet secret set instagram storage-bucket"
        in (post["warnings"])
    )


def test_the_dry_run_names_the_ai_flag_only_for_a_generated_source(
    tmp_path: Path, env: Any
) -> None:
    generated = [{"id": "a1", "generated": True}]
    flagged = POST.dry_run_answer(_request(tmp_path, sources=generated))["posts"][0]
    assert POST.AI_WARNING in flagged["warnings"]
    plain = POST.dry_run_answer(_request(tmp_path, sources=[{"id": "a1", "generated": False}]))
    assert POST.AI_WARNING not in plain["posts"][0]["warnings"]


@pytest.mark.parametrize(
    ("caption", "message"),
    [
        ("x" * 2201, "the caption is 2201 characters"),
        (" ".join(f"#t{n}" for n in range(31)), "the caption has 31 hashtags"),
    ],
)
def test_a_caption_over_the_limit_is_refused_locally(
    tmp_path: Path, caption: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        POST.piece_of({"caption": caption, "media": [{"path": "x", "alt": "a"}]}, tmp_path)


def test_two_items_or_a_video_are_refused_as_not_a_single_image(tmp_path: Path) -> None:
    image = str(_image(tmp_path))
    (tmp_path / "clip.mp4").write_bytes(b"video")
    reel = POST.piece_of({"caption": "c", "media": [{"path": "clip.mp4"}]}, tmp_path)
    assert reel.shape == "reel"
    assert reel.paths == [tmp_path / "clip.mp4"]
    two = [{"path": image, "alt": "a"}, {"path": image, "alt": "b"}]
    carousel = POST.piece_of({"caption": "c", "media": two}, tmp_path)
    assert carousel.shape == "carousel"
    assert carousel.paths == [Path(image), Path(image)]


@pytest.mark.parametrize(
    ("media", "message"),
    [
        ([], "the piece has no media"),
        ([{"path": "a.png"}] * 21, "21 media items, over Instagram's 20 limit"),
    ],
)
def test_an_empty_or_oversized_media_array_is_refused(
    tmp_path: Path, media: list[dict[str, str]], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        POST.piece_of({"caption": "c", "media": media}, tmp_path)


def test_a_file_that_is_neither_an_image_nor_a_video_is_refused(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("text", encoding="utf-8")
    with pytest.raises(ValueError, match="neither an image Instagram takes"):
        POST.piece_of({"caption": "c", "media": [{"path": "notes.txt", "alt": "a"}]}, tmp_path)


def test_the_only_image_needs_alt_text(tmp_path: Path) -> None:
    image = str(_image(tmp_path))
    with pytest.raises(ValueError, match="the only image needs alt text"):
        POST.piece_of({"caption": "c", "media": [{"path": image}]}, tmp_path)


def test_a_personal_account_is_refused_before_any_upload(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3
) -> None:
    _token(env)
    graph.route("GET", ME, {"user_id": ACCOUNT_ID, "username": "x", "account_type": "PERSONAL"})
    with pytest.raises(ValueError, match="professional \\(business or creator\\) account"):
        POST.publish(_request(tmp_path))
    assert [item["method"] for item in graph.requests] == ["GET"]
    assert bucket.requests == []


def test_the_limit_reached_refuses_with_both_numbers_and_no_upload(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3
) -> None:
    _token(env)
    graph.route(
        "GET",
        LIMIT,
        {"data": [{"quota_usage": 100, "config": {"quota_total": 100}}]},
    )
    with pytest.raises(ValueError) as caught:
        POST.publish(_request(tmp_path))
    assert "100 of its 100" in str(caught.value)
    assert graph.seen(CREATE) == []
    assert bucket.requests == []


def test_a_finished_container_publishes_and_answers_the_receipt(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    receipt = POST.publish(_request(tmp_path))
    assert receipt == {
        "network": "instagram",
        "account": "@facetlab",
        "state": "published",
        "posts": [{"id": MEDIA, "url": PERMALINK}],
        "cost": {"amount": "0", "currency": "USD"},
    }
    _secrets_absent(repr(receipt), repr(bucket.requests))
    assert clock.sleeps == []


def test_the_staged_jpeg_is_uploaded_with_a_presigned_url_and_removed(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    POST.publish(_request(tmp_path))
    [put] = bucket.uploads()
    assert put["path"].startswith("/facet-staging/facet/") and put["path"].endswith(".jpg")
    assert put["body"].startswith(JPEG_MAGIC)
    [create] = graph.seen(CREATE)
    assert create["query"]["image_url"].startswith(bucket.url)
    assert "X-Amz-Signature=" in create["query"]["image_url"]
    assert bucket.objects == {}
    assert any(item["method"] == "DELETE" for item in bucket.requests)


def test_a_meta_error_masks_the_presigned_url(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3
) -> None:
    _token(env)
    original = POST.instagram_client._request

    def fail(
        method: str,
        path: str,
        token: str,
        query: dict[str, str] | None = None,
        token_in_query: bool = False,
        base: str | None = None,
    ) -> dict[str, Any]:
        if path == f"/{ACCOUNT_ID}/media":
            image_url = (query or {}).get("image_url")
            raise POST.instagram_client.InstagramError(400, 100, None, f"bad image {image_url}")
        return original(method, path, token, query=query, token_in_query=token_in_query, base=base)

    env.setattr(POST.instagram_client, "_request", fail)
    with pytest.raises(POST.instagram_client.InstagramError) as caught:
        POST.publish(_request(tmp_path))
    text = str(caught.value)
    assert "bad image ***" in text
    assert "X-Amz-Signature=" not in text
    assert bucket.url not in text
    assert bucket.objects == {}


def test_the_ai_flag_is_sent_only_when_a_source_is_generated(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    POST.publish(_request(tmp_path, sources=[{"id": "a1", "generated": True}]))
    POST.publish(_request(tmp_path, sources=[{"id": "a2", "generated": False}]))
    flagged, plain = graph.seen(CREATE)
    assert flagged["query"]["is_ai_generated"] == "true"
    assert "is_ai_generated" not in plain["query"]


def test_an_error_container_fails_the_run_and_removes_the_staged_copy(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    graph.route("GET", CONTAINER_PATH, {"status_code": "ERROR"})
    with pytest.raises(ValueError, match="ERROR; nothing was published"):
        POST.publish(_request(tmp_path))
    assert graph.seen(PUBLISH) == []
    assert bucket.objects == {}


def test_an_expired_container_fails_the_run(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    graph.route("GET", CONTAINER_PATH, {"status_code": "EXPIRED"})
    with pytest.raises(ValueError, match="EXPIRED"):
        POST.publish(_request(tmp_path))
    assert bucket.objects == {}


def test_a_container_still_in_progress_after_six_polls_fails_with_the_repeat_text(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    graph.route("GET", CONTAINER_PATH, {"status_code": "IN_PROGRESS"})
    with pytest.raises(ValueError) as caught:
        POST.publish(_request(tmp_path))
    assert "nothing was published" in str(caught.value)
    assert "can be repeated" in str(caught.value)
    assert len(graph.seen(CONTAINER_PATH)) == POST.POLL_COUNT
    assert clock.sleeps == [POST.POLL_INTERVAL_S] * (POST.POLL_COUNT - 1)
    assert clock.now == FULL_WAIT_S
    assert graph.seen(PUBLISH) == []
    assert bucket.objects == {}


def test_a_container_that_finishes_on_a_later_poll_publishes(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    graph.route("GET", CONTAINER_PATH, {"status_code": "IN_PROGRESS"})
    clock.hook = lambda count: (
        graph.route("GET", CONTAINER_PATH, {"status_code": "FINISHED"})
        if count == FINISH_ON_POLL
        else None
    )
    receipt = POST.publish(_request(tmp_path))
    assert receipt["state"] == "published"
    assert len(graph.seen(CONTAINER_PATH)) == POLLS_WHEN_FINISHED_LATER
    assert clock.sleeps == [POLL_GAP_S] * FINISH_ON_POLL
    assert bucket.objects == {}


def test_a_lost_publish_answer_is_unknown_and_never_repeated(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    env.setattr(POST.instagram_client, "TIMEOUT_S", 0.2)
    graph.route("POST", PUBLISH, {"id": MEDIA}, delay_s=1.0)
    receipt = POST.publish(_request(tmp_path))
    assert receipt["state"] == "unknown"
    assert receipt["posts"] == [{"id": CONTAINER, "url": PROFILE}]
    assert any("look at the account in the Instagram app" in text for text in receipt["warnings"])
    assert len(graph.seen(PUBLISH)) == 1
    assert bucket.objects == {}


def test_an_unreadable_permalink_answers_processing_with_the_profile(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    graph.route("GET", MEDIA_PATH, {"error": {"message": "unavailable", "code": 10}}, status=400)
    receipt = POST.publish(_request(tmp_path))
    assert receipt["state"] == "processing"
    assert receipt["posts"] == [{"id": MEDIA, "url": PROFILE}]
    assert any("permalink is not readable yet" in text for text in receipt["warnings"])


def test_a_missing_token_is_refused_with_the_command_that_stores_it(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    with pytest.raises(ValueError, match="run facet secret set instagram access-token"):
        POST.publish(_request(tmp_path))
    assert graph.requests == []


CHILD_PREFIX = "CHILD-"
CAROUSEL_ID = "CAROUSEL-1"
CHILDREN = 3
SAME_TWICE = 2
CAROUSEL_PATH = f"/v27.0/{CAROUSEL_ID}"
VIDEO_BYTES = b"video"


def _route_carousel(graph: FakeGraph, children: int) -> None:
    """Answer the container creates in order: one id per child, then the carousel's own id."""
    ids = itertools.count(1)

    def create(query: dict[str, str]) -> dict[str, Any]:
        if query.get("media_type") == "CAROUSEL":
            return {"id": CAROUSEL_ID}
        return {"id": f"{CHILD_PREFIX}{next(ids)}"}

    graph.respond("POST", CREATE, create)
    for number in range(1, children + 1):
        graph.route("GET", f"/v27.0/{CHILD_PREFIX}{number}", {"status_code": "FINISHED"})
    graph.route("GET", CAROUSEL_PATH, {"status_code": "FINISHED"})


def _named_image(tmp_path: Path, name: str, colour: str = "blue") -> str:
    path = tmp_path / name
    Image.new("RGB", (800, 1000), colour).save(path, "PNG")
    return str(path)


def _dominant_channel(body: bytes) -> int:
    """The index of the strongest colour channel (0 red, 1 green, 2 blue) of a staged JPEG."""
    pixel = Image.open(io.BytesIO(body)).convert("RGB").getpixel((0, 0))
    return max(range(3), key=pixel.__getitem__)


def _video(tmp_path: Path, name: str = "clip.mp4") -> str:
    path = tmp_path / name
    path.write_bytes(VIDEO_BYTES)
    return str(path)


def _three_images(tmp_path: Path) -> list[dict[str, str]]:
    return [{"path": _named_image(tmp_path, f"photo-{n}.png")} for n in range(3)]


def _creates(graph: FakeGraph) -> list[dict[str, str]]:
    return [item["query"] for item in graph.seen(CREATE)]


def _carousel_queries(graph: FakeGraph) -> list[dict[str, str]]:
    return [query for query in _creates(graph) if query.get("media_type") == "CAROUSEL"]


def test_a_reel_publishes_through_the_reels_container_with_no_alt_text(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    media = [{"path": _video(tmp_path), "alt": "ignored"}]
    receipt = POST.publish(_request(tmp_path, media=media, sources=[{"generated": True}]))
    assert receipt["state"] == "published"
    assert receipt["posts"] == [{"id": MEDIA, "url": PERMALINK}]
    [create] = _creates(graph)
    assert create["media_type"] == "REELS"
    assert create["video_url"].startswith(bucket.url)
    assert create["caption"] == "La escuadra del laboratorio #taller"
    assert create["is_ai_generated"] == "true"
    assert "alt_text" not in create and "image_url" not in create
    [put] = bucket.uploads()
    assert put["path"].endswith(".mp4")
    assert put["body"] == VIDEO_BYTES
    assert graph.seen(PUBLISH)[0]["query"] == {"creation_id": CONTAINER}
    assert clock.sleeps == []
    assert bucket.objects == {}


def test_a_reel_still_in_progress_after_the_cap_fails_and_deletes_the_video(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    graph.route("GET", CONTAINER_PATH, {"status_code": "IN_PROGRESS"})
    with pytest.raises(ValueError, match="nothing was published") as caught:
        POST.publish(_request(tmp_path, media=[{"path": _video(tmp_path)}]))
    assert "can be repeated" in str(caught.value)
    assert len(graph.seen(CONTAINER_PATH)) == POST.POLL_COUNT
    assert clock.now == FULL_WAIT_S
    assert graph.seen(PUBLISH) == []
    assert bucket.objects == {}


def test_a_reel_with_an_error_status_fails_with_metas_status_text(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    graph.route("GET", CONTAINER_PATH, {"status_code": "ERROR"})
    with pytest.raises(ValueError, match="ERROR; nothing was published"):
        POST.publish(_request(tmp_path, media=[{"path": _video(tmp_path)}]))
    assert graph.seen(PUBLISH) == []
    assert bucket.objects == {}


def test_a_carousel_creates_every_child_before_the_carousel_and_flags_only_the_carousel(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    _route_carousel(graph, 3)
    media = _three_images(tmp_path)
    receipt = POST.publish(_request(tmp_path, media=media, sources=[{"generated": True}]))
    assert receipt["state"] == "published"
    creates = _creates(graph)
    assert len(creates) == CHILDREN + 1
    for child in creates[:3]:
        assert child["is_carousel_item"] == "true"
        assert child["image_url"].startswith(bucket.url)
        assert "alt_text" not in child and "caption" not in child
        assert "is_ai_generated" not in child
    carousel = creates[3]
    assert carousel["media_type"] == "CAROUSEL"
    assert carousel["children"] == "CHILD-1,CHILD-2,CHILD-3"
    assert carousel["caption"] == "La escuadra del laboratorio #taller"
    assert carousel["is_ai_generated"] == "true"
    assert graph.seen(PUBLISH)[0]["query"] == {"creation_id": CAROUSEL_ID}
    assert len(bucket.uploads()) == CHILDREN
    assert bucket.objects == {}


def test_a_carousel_orders_its_children_by_the_media_array_and_each_is_polled_in_turn(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    _route_carousel(graph, 3)
    colours = ("red", "green", "blue")
    media = [{"path": _named_image(tmp_path, f"p-{n}.png", c)} for n, c in enumerate(colours)]
    POST.publish(_request(tmp_path, media=media))
    puts = bucket.uploads()
    assert [_dominant_channel(put["body"]) for put in puts] == [0, 1, 2]
    for query, put in zip(_creates(graph)[:3], puts, strict=True):
        assert put["path"].rsplit("/", 1)[1].split(".")[0] in query["image_url"]
    calls = [(item["method"], item["path"]) for item in graph.requests]
    last_child_poll = max(calls.index(("GET", f"/v27.0/CHILD-{n}")) for n in (1, 2, 3))
    assert calls.index(("POST", CREATE)) < last_child_poll
    assert calls.index(("GET", CAROUSEL_PATH)) > last_child_poll


def test_a_carousel_of_an_image_and_a_video_stages_each_as_its_own_file(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    _route_carousel(graph, 2)
    media = [{"path": _named_image(tmp_path, "photo.png")}, {"path": _video(tmp_path)}]
    receipt = POST.publish(_request(tmp_path, media=media))
    assert receipt["state"] == "published"
    image_child, video_child = _creates(graph)[:2]
    assert image_child["image_url"] and "video_url" not in image_child
    assert video_child["media_type"] == "VIDEO"
    assert video_child["video_url"].startswith(bucket.url)
    puts = bucket.uploads()
    assert puts[0]["body"].startswith(JPEG_MAGIC) and puts[1]["body"] == VIDEO_BYTES
    assert bucket.objects == {}


def test_a_carousel_of_the_same_video_twice_stages_two_objects(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    _route_carousel(graph, 2)
    clip = _video(tmp_path)
    POST.publish(_request(tmp_path, media=[{"path": clip}, {"path": clip}]))
    puts = bucket.uploads()
    assert len(puts) == SAME_TWICE
    assert puts[0]["path"] != puts[1]["path"]
    assert all(item["body"] == VIDEO_BYTES for item in puts)
    assert [q["media_type"] for q in _creates(graph)[:2]] == ["VIDEO", "VIDEO"]
    assert bucket.objects == {}


def test_a_failed_child_leaves_no_carousel_publishes_nothing_and_deletes_every_object(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    _route_carousel(graph, 3)
    graph.route("GET", f"/v27.0/{CHILD_PREFIX}2", {"status_code": "ERROR"})
    with pytest.raises(ValueError, match="ERROR; nothing was published"):
        POST.publish(_request(tmp_path, media=_three_images(tmp_path)))
    assert _carousel_queries(graph) == []
    assert graph.seen(PUBLISH) == []
    assert bucket.objects == {}
    deleted = {item["path"] for item in bucket.deletes()}
    staged = {item["path"] for item in bucket.uploads()}
    assert staged == deleted


def test_a_child_still_in_progress_past_its_cap_fails_and_stops_before_the_next_child(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    _route_carousel(graph, 3)
    graph.route("GET", f"/v27.0/{CHILD_PREFIX}2", {"status_code": "IN_PROGRESS"})
    with pytest.raises(ValueError, match="nothing was published") as caught:
        POST.publish(_request(tmp_path, media=_three_images(tmp_path)))
    assert "can be repeated" in str(caught.value)
    assert len(graph.seen(f"/v27.0/{CHILD_PREFIX}2")) == POST.POLL_COUNT
    assert clock.sleeps == [POST.POLL_INTERVAL_S] * (POST.POLL_COUNT - 1)
    assert graph.seen(f"/v27.0/{CHILD_PREFIX}3") == []
    assert _carousel_queries(graph) == []
    assert graph.seen(PUBLISH) == []
    assert bucket.objects == {}


def test_an_interruption_during_the_polls_deletes_every_staged_object(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3, clock: Clock
) -> None:
    _token(env)
    _route_carousel(graph, 3)
    graph.route("GET", f"/v27.0/{CHILD_PREFIX}2", {"status_code": "IN_PROGRESS"})

    def interrupt(count: int) -> None:
        raise KeyboardInterrupt

    clock.hook = interrupt
    with pytest.raises(KeyboardInterrupt):
        POST.publish(_request(tmp_path, media=_three_images(tmp_path)))
    staged = {item["path"] for item in bucket.uploads()}
    deleted = {item["path"] for item in bucket.deletes()}
    assert len(staged) == CHILDREN
    assert staged == deleted
    assert bucket.objects == {}


def test_the_dry_run_of_a_reel_and_a_carousel_names_the_shape_and_sends_nothing(
    tmp_path: Path, env: Any, graph: FakeGraph, bucket: FakeS3
) -> None:
    _token(env)
    reel = POST.dry_run_answer(
        Request({"caption": "c", "media": [{"path": _video(tmp_path)}]}, tmp_path)
    )["posts"][0]
    assert POST.REEL_WARNING in reel["warnings"]
    assert "1 object will be staged" in " ".join(reel["warnings"])
    carousel = POST.dry_run_answer(_request(tmp_path, media=_three_images(tmp_path)))["posts"][0]
    assert "the post is a carousel of 3 items" in carousel["warnings"]
    assert POST.CROP_WARNING in carousel["warnings"]
    assert "3 objects will be staged" in " ".join(carousel["warnings"])
    assert reel["account"] == "@facetlab"
    assert {item["method"] for item in graph.requests} == {"GET"}
    assert {item["path"] for item in graph.requests} <= {ME, LIMIT}
    assert bucket.requests == []


def test_a_unified_video_dry_run_stages_nothing_and_asks_for_no_storage(
    tmp_path: Path, env: Any, graph: FakeGraph
) -> None:
    env.setenv(ENV_NAMES["access-token"], FAKE_TOKEN)
    env.setenv(ENV_NAMES["signin-method"], "unified")
    graph.route(
        "GET",
        "/v27.0/me/assigned_instagram_accounts",
        {"data": [{"id": ACCOUNT_ID, "username": "facetlab"}]},
    )
    reel = POST.dry_run_answer(
        Request({"caption": "c", "media": [{"path": _video(tmp_path)}]}, tmp_path)
    )["posts"][0]
    assert POST.REEL_WARNING in reel["warnings"]
    assert not any("staged" in warning for warning in reel["warnings"])
    assert not any("storage" in warning for warning in reel["warnings"])
    assert reel["account"] == "@facetlab"
    assert {item["method"] for item in graph.requests} == {"GET"}
    assert {item["path"] for item in graph.requests} <= {
        "/v27.0/me/assigned_instagram_accounts",
        LIMIT,
    }
