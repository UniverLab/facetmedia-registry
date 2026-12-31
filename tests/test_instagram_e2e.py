"""instagram through the real installed facet: pull, sign-in renewal and the doctor.

The fake Instagram Graph on 127.0.0.1 answers the refresh and the account
read. Only the test's own copy of the package points at it. No network, no
real token, and nothing under ~/.facet.
"""

from __future__ import annotations

import itertools
import json
import shutil
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from byok_e2e_support import facet, facet_env
from facetmedia import record
from instagram_e2e_support import (
    FAKE_TOKEN,
    RENEWED_TOKEN,
    assert_token_absent,
    make_registry,
    store_storage_secrets,
)
from instagram_fakes import FakeGraph, fake_graph, fake_s3, meta_error

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PIECE = ROOT / "packages" / "instagram" / "examples" / "image.toml"
EXAMPLE_IMAGE = ROOT / "packages" / "instagram" / "examples" / "banco.png"
CAPABILITY = "instagram.post"
EXIT_NEEDS_APPROVAL = 11
PERMALINK = "https://www.instagram.com/p/E2E-PERMALINK/"
CONTAINER = "E2E-CONTAINER"
MEDIA = "E2E-MEDIA"
USER_ID = "17"

PACKAGE = "instagram"
EXIT_OK = 0
#: A home path as long as a real one, so no test depends on a short temporary path.
LONG_HOME = "facet-home-" + "long-path-segment-" * 3
REFRESH = "/v27.0/refresh_access_token"
RENEWAL_LIFETIME_S = 5184000


def _scratch(
    tmp_path: Path,
    fake_url: str,
    shared_registry: Path,
    private_facet_bin: Path,
    *,
    storage: bool = True,
) -> tuple[dict[str, str], Path]:
    """The scratch home and env, with the package pulled from the test's copy.

    ``storage=False`` leaves every secret unset, as a dry run with no secrets needs.
    """
    home = tmp_path / LONG_HOME
    home.mkdir(exist_ok=True)
    registry = make_registry(tmp_path, fake_url, shared=shared_registry)
    env = facet_env(home, registry, private_facet_bin)
    pulled = facet(["pull", "--package", PACKAGE, "--yes"], env, tmp_path)
    assert pulled.returncode == EXIT_OK, pulled.stderr
    if storage:
        store_storage_secrets(env, tmp_path)
    return env, home


def test_pull_then_store_the_token_and_the_doctor_reads_it(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        stored = facet(
            ["secret", "set", PACKAGE, "access-token"],
            env,
            tmp_path,
            stdin=FAKE_TOKEN + "\n",
        )
        assert stored.returncode == EXIT_OK, stored.stderr
        assert_token_absent(stored.stdout, stored.stderr)
        doctor = facet(["doctor", PACKAGE], env, tmp_path)
        assert "access-token is stored" in doctor.stdout
        assert_token_absent(doctor.stdout, doctor.stderr)


def test_auth_login_renews_the_token_and_stores_its_expiry(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        graph.route(
            "GET",
            REFRESH,
            {"access_token": RENEWED_TOKEN, "expires_in": RENEWAL_LIFETIME_S},
        )
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        stored = facet(
            ["secret", "set", PACKAGE, "access-token"],
            env,
            tmp_path,
            stdin=FAKE_TOKEN + "\n",
        )
        assert stored.returncode == EXIT_OK, stored.stderr
        expiry = (datetime.now(UTC) + timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
        dated = facet(
            ["secret", "set", PACKAGE, "token-expires-at"],
            env,
            tmp_path,
            stdin=expiry + "\n",
        )
        assert dated.returncode == EXIT_OK, dated.stderr

        login = facet(["auth", "login", PACKAGE], env, tmp_path)
        assert login.returncode == EXIT_OK, login.stderr
        assert_token_absent(login.stdout, login.stderr)

        doctor = facet(["doctor", PACKAGE], env, tmp_path)
        assert doctor.returncode == EXIT_OK, doctor.stderr
        assert "token expiry" in doctor.stdout
        assert_token_absent(doctor.stdout, doctor.stderr)

        # A second renewal sends the renewed token, so the first one replaced the stored token.
        again = facet(["auth", "login", PACKAGE], env, tmp_path)
        assert again.returncode == EXIT_OK, again.stderr
        first, second = graph.seen(REFRESH)
        assert first["query"] == {"grant_type": "ig_refresh_token", "access_token": FAKE_TOKEN}
        assert second["query"] == {"grant_type": "ig_refresh_token", "access_token": RENEWED_TOKEN}
        assert_token_absent(again.stdout, again.stderr)


def test_the_full_doctor_reads_the_account_type(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        graph.route(
            "GET",
            "/v27.0/me",
            {"user_id": "17", "username": "facetlab", "account_type": "BUSINESS"},
        )
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        stored = facet(
            ["secret", "set", PACKAGE, "access-token"],
            env,
            tmp_path,
            stdin=FAKE_TOKEN + "\n",
        )
        assert stored.returncode == EXIT_OK, stored.stderr
        expiry = (datetime.now(UTC) + timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
        dated = facet(
            ["secret", "set", PACKAGE, "token-expires-at"],
            env,
            tmp_path,
            stdin=expiry + "\n",
        )
        assert dated.returncode == EXIT_OK, dated.stderr
        full = facet(["doctor", PACKAGE, "--full"], env, tmp_path)
        assert "account" in full.stdout
        assert "@facetlab (BUSINESS)" in full.stdout
        assert_token_absent(full.stdout, full.stderr)


def _store_access(env: dict[str, str], tmp_path: Path) -> None:
    """Store the access token and an expiry sixty days out, as the sign-in leaves them.

    Also stores the required redirect URI facet asks for before a run.
    """
    stored = facet(
        ["secret", "set", PACKAGE, "access-token"], env, tmp_path, stdin=FAKE_TOKEN + "\n"
    )
    assert stored.returncode == EXIT_OK, stored.stderr
    expiry = (datetime.now(UTC) + timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    dated = facet(
        ["secret", "set", PACKAGE, "token-expires-at"], env, tmp_path, stdin=expiry + "\n"
    )
    assert dated.returncode == EXIT_OK, dated.stderr
    redirect = facet(
        ["secret", "set", PACKAGE, "redirect-uri"],
        env,
        tmp_path,
        stdin="https://facet-e2e.example/cb\n",
    )
    assert redirect.returncode == EXIT_OK, redirect.stderr


def _piece(tmp_path: Path) -> Path:
    """The example piece copied beside its image, so the relative path resolves."""
    piece = tmp_path / "piece"
    piece.mkdir()
    shutil.copy2(EXAMPLE_IMAGE, piece / "banco.png")
    shutil.copy2(EXAMPLE_PIECE, piece / "image.toml")
    return piece / "image.toml"


def _example_caption(name: str) -> str:
    """The caption of an example piece, as the piece file states it."""
    text = (ROOT / "packages" / PACKAGE / "examples" / f"{name}.toml").read_text(encoding="utf-8")
    return str(tomllib.loads(text)["inputs"]["caption"])


def _route_publish(graph: FakeGraph, caption: str | None = None, media_type: str = "IMAGE") -> None:
    """The fake Graph's answers for a whole publish of a professional account.

    The media read answers the caption the piece carries, so facet's read-back
    after the send matches it.
    """
    media = {
        "permalink": PERMALINK,
        "media_type": media_type,
        "caption": caption or _example_caption("image"),
    }
    graph.route(
        "GET",
        "/v27.0/me",
        {"user_id": USER_ID, "username": "facetlab", "account_type": "BUSINESS"},
    )
    graph.route(
        "GET",
        f"/v27.0/{USER_ID}/content_publishing_limit",
        {"data": [{"quota_usage": 1, "config": {"quota_total": 50}}]},
    )
    graph.route("POST", f"/v27.0/{USER_ID}/media", {"id": CONTAINER})
    graph.route("GET", f"/v27.0/{CONTAINER}", {"status_code": "FINISHED"})
    graph.route("POST", f"/v27.0/{USER_ID}/media_publish", {"id": MEDIA})
    graph.route("GET", f"/v27.0/{MEDIA}", media)


def test_the_dry_run_answers_one_post_with_no_secrets_at_all(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin, storage=False)
        piece = _piece(tmp_path)
        dry = facet(["--json", "run", CAPABILITY, str(piece), "--dry-run"], env, tmp_path)
        assert dry.returncode == EXIT_OK, dry.stderr
        assert "@not-read" in dry.stdout
        assert "secret access-token is not set" in dry.stdout
        assert "secret storage-endpoint is not set" in dry.stdout
        assert graph.requests == []
        assert_token_absent(dry.stdout, dry.stderr)


def test_a_real_run_without_yes_is_refused_and_uploads_nothing(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph, fake_s3() as bucket:
        _route_publish(graph)
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_access(env, tmp_path)
        store_storage_secrets(env, tmp_path, bucket.url)
        refused = facet(["--json", "run", CAPABILITY, str(_piece(tmp_path))], env, tmp_path)
        assert refused.returncode == EXIT_NEEDS_APPROVAL, refused.stderr
        # The preview only reads the account and the quota; nothing is created or uploaded.
        assert {item["method"] for item in graph.requests} <= {"GET"}
        assert bucket.requests == []
        assert_token_absent(refused.stdout, refused.stderr)


def test_a_real_run_with_yes_publishes_and_writes_the_receipt_with_the_permalink(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    with fake_graph() as graph, fake_s3() as bucket:
        _route_publish(graph)
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_access(env, tmp_path)
        store_storage_secrets(env, tmp_path, bucket.url)
        ran = facet(["--json", "run", CAPABILITY, str(_piece(tmp_path)), "--yes"], env, tmp_path)
        assert ran.returncode == EXIT_OK, ran.stderr
        assert PERMALINK in ran.stdout
        receipt_path = tmp_path / "piece" / "image.post.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        assert receipt["state"] == "published"
        assert receipt["posts"] == [{"id": MEDIA, "url": PERMALINK}]
        assert graph.seen(f"/v27.0/{USER_ID}/media_publish")
        assert bucket.objects == {}
        assert_token_absent(ran.stdout, ran.stderr)
        assert_token_absent(receipt_path.read_text(encoding="utf-8"), "")


def _example_piece(tmp_path: Path, name: str, media: list[str]) -> Path:
    """An example piece copied with its media files, so the relative paths resolve."""
    piece = tmp_path / f"{name}-piece"
    piece.mkdir()
    examples = ROOT / "packages" / PACKAGE / "examples"
    for file in [f"{name}.toml", *media]:
        shutil.copy2(examples / file, piece / file)
    return piece / f"{name}.toml"


def test_a_real_reel_run_with_yes_publishes_the_video_through_the_reels_container(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    with fake_graph() as graph, fake_s3() as bucket:
        _route_publish(graph, _example_caption("reel"), "REELS")
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_access(env, tmp_path)
        store_storage_secrets(env, tmp_path, bucket.url)
        reel = _example_piece(tmp_path, "reel", ["reel.mp4"])
        ran = facet(["--json", "run", CAPABILITY, str(reel), "--yes"], env, tmp_path)
        assert ran.returncode == EXIT_OK, ran.stderr
        [create] = graph.seen(f"/v27.0/{USER_ID}/media")
        assert create["query"]["media_type"] == "REELS"
        assert create["query"]["video_url"].startswith(bucket.url)
        assert "alt_text" not in create["query"]
        receipt_path = reel.parent / "reel.post.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        assert receipt["state"] == "published"
        assert receipt["posts"] == [{"id": MEDIA, "url": PERMALINK}]
        assert bucket.objects == {}
        assert_token_absent(ran.stdout, ran.stderr)


def test_the_dry_run_of_a_carousel_names_its_shape_and_sends_nothing(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin, storage=False)
        carousel = _example_piece(tmp_path, "carousel", ["banco.png"])
        dry = facet(["--json", "run", CAPABILITY, str(carousel), "--dry-run"], env, tmp_path)
        assert dry.returncode == EXIT_OK, dry.stderr
        assert "the post is a carousel of 3 items" in dry.stdout
        assert "Instagram crops all images to the aspect ratio of the first one" in dry.stdout
        assert "3 objects will be staged" in dry.stdout
        assert graph.requests == []
        assert_token_absent(dry.stdout, dry.stderr)


CHILD_PREFIX = "E2E-CHILD-"
CAROUSEL_ID = "E2E-CAROUSEL"
CAROUSEL_MEDIA = f"/v27.0/{USER_ID}/media"
THREE = 3
TWO = 2


CAROUSEL_CAPTION = "Tres vistas del taller. #taller"


def _route_children(graph: FakeGraph, count: int) -> None:
    """The carousel's children read answers one id for each item of the post."""
    children = [{"id": f"{CHILD_PREFIX}{number}"} for number in range(1, count + 1)]
    graph.route("GET", f"/v27.0/{MEDIA}/children", {"data": children})


def _route_carousel(graph: FakeGraph) -> None:
    """Answer the container creates in order: one id per child, then the carousel's own id."""
    ids = itertools.count(1)

    def create(query: dict[str, str]) -> dict[str, str]:
        if query.get("media_type") == "CAROUSEL":
            return {"id": CAROUSEL_ID}
        return {"id": f"{CHILD_PREFIX}{next(ids)}"}

    graph.respond("POST", CAROUSEL_MEDIA, create)
    for number in range(1, 4):
        graph.route("GET", f"/v27.0/{CHILD_PREFIX}{number}", {"status_code": "FINISHED"})
    graph.route("GET", f"/v27.0/{CAROUSEL_ID}", {"status_code": "FINISHED"})


def _media_piece(tmp_path: Path, name: str, media: list[str]) -> Path:
    """A carousel piece whose items are the named example files, in the order given."""
    piece = tmp_path / f"{name}-piece"
    piece.mkdir()
    examples = ROOT / "packages" / PACKAGE / "examples"
    for file in set(media):
        shutil.copy2(examples / file, piece / file)
    lines = [
        f'capability = "{CAPABILITY}"',
        "",
        "[inputs]",
        f'caption = "{CAROUSEL_CAPTION}"',
        "",
    ]
    for file in media:
        lines += ["[[inputs.media]]", f'path = "{file}"', ""]
    (piece / f"{name}.toml").write_text("\n".join(lines), encoding="utf-8")
    return piece / f"{name}.toml"


def _publish_carousel(
    tmp_path: Path,
    name: str,
    media: list[str],
    shared_registry: Path,
    private_facet_bin: Path,
) -> tuple[Any, ...]:
    """Run a carousel with --yes against the fakes; answer the run, the graph and the bucket."""
    with fake_graph() as graph, fake_s3() as bucket:
        _route_publish(graph, CAROUSEL_CAPTION, "CAROUSEL_ALBUM")
        _route_children(graph, len(media))
        _route_carousel(graph)
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_access(env, tmp_path)
        store_storage_secrets(env, tmp_path, bucket.url)
        piece = _media_piece(tmp_path, name, media)
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode == EXIT_OK, ran.stderr
        assert_token_absent(ran.stdout, ran.stderr)
        receipt = json.loads((piece.parent / f"{name}.post.json").read_text(encoding="utf-8"))
        assert receipt["state"] == "published"
        assert receipt["posts"] == [{"id": MEDIA, "url": PERMALINK}]
        assert bucket.objects == {}
        creates = [item["query"] for item in graph.seen(CAROUSEL_MEDIA)]
        puts = bucket.uploads()
        deleted = {item["path"] for item in bucket.deletes()}
        return creates, puts, deleted, graph


def test_a_real_carousel_run_with_yes_publishes_three_images_as_one_carousel(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    creates, puts, deleted, graph = _publish_carousel(
        tmp_path, "carousel", ["banco.png"] * 3, shared_registry, private_facet_bin
    )
    assert len(puts) == THREE and {item["path"] for item in puts} == deleted
    children, carousel = creates[:THREE], creates[THREE]
    assert all(child["is_carousel_item"] == "true" and "image_url" in child for child in children)
    assert carousel["media_type"] == "CAROUSEL"
    assert carousel["children"] == "E2E-CHILD-1,E2E-CHILD-2,E2E-CHILD-3"
    assert "is_ai_generated" not in carousel
    assert graph.seen(f"/v27.0/{USER_ID}/media_publish")[0]["query"] == {"creation_id": CAROUSEL_ID}


def test_a_real_carousel_run_with_yes_stages_an_image_and_a_video_each_as_its_own_file(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    creates, puts, deleted, _ = _publish_carousel(
        tmp_path, "mixed", ["banco.png", "reel.mp4"], shared_registry, private_facet_bin
    )
    image_child, video_child, carousel = creates
    assert image_child["image_url"] and "video_url" not in image_child
    assert video_child["media_type"] == "VIDEO" and video_child["video_url"]
    assert carousel["children"] == f"{CHILD_PREFIX}1,{CHILD_PREFIX}2"
    assert puts[0]["path"].endswith(".jpg") and puts[1]["path"].endswith(".mp4")
    assert {item["path"] for item in puts} == deleted


def test_a_real_carousel_run_with_yes_of_the_same_video_twice_stages_two_objects(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    creates, puts, deleted, _ = _publish_carousel(
        tmp_path, "twice", ["reel.mp4", "reel.mp4"], shared_registry, private_facet_bin
    )
    assert [child["media_type"] for child in creates[:2]] == ["VIDEO", "VIDEO"]
    assert len(puts) == TWO and puts[0]["path"] != puts[1]["path"]
    assert {item["path"] for item in puts} == deleted


MEDIA_PATH = f"/v27.0/{MEDIA}"
NOT_YET = meta_error("the media does not exist yet", code=100, subcode=33)
EXIT_VERIFICATION_FAILED = 3
DAY_AND_A_HOUR = timedelta(hours=25)
LOST_PUBLISH_DELAY_S = 31.0


def _read_media_route(graph: FakeGraph, caption: str) -> None:
    """Serve the media as Instagram holds it: permalink, type and the given caption."""
    graph.route(
        "GET",
        MEDIA_PATH,
        {"permalink": PERMALINK, "media_type": "IMAGE", "caption": caption},
    )


def _receipt_file(piece: Path) -> Path:
    return piece.parent / "image.post.json"


def _read_receipt(piece: Path) -> dict[str, Any]:
    return json.loads(_receipt_file(piece).read_text(encoding="utf-8"))


def _edit_receipt(piece: Path, **changes: Any) -> None:
    """Change fields of the receipt and refresh its record, as facet does when it settles one."""
    path = _receipt_file(piece)
    receipt = json.loads(path.read_text(encoding="utf-8"))
    receipt.update(changes)
    path.write_text(json.dumps(receipt), encoding="utf-8")
    stored = record.read_record(path)
    stored["id"] = record.asset_id(path)
    stored["bytes"] = path.stat().st_size
    record.write_record(path, stored)


def _check_receipt(env: dict[str, str], tmp_path: Path, piece: Path) -> Any:
    return facet(["--json", "check", str(_receipt_file(piece))], env, tmp_path)


def _processing_publish(
    tmp_path: Path, graph: FakeGraph, bucket: Any, shared_registry: Path, private_facet_bin: Path
) -> tuple[Any, Path]:
    """A publish whose read-back finds Instagram not holding the media yet."""
    _route_publish(graph)
    env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
    _store_access(env, tmp_path)
    store_storage_secrets(env, tmp_path, bucket.url)
    piece = _piece(tmp_path)
    graph.route("GET", MEDIA_PATH, NOT_YET, status=400)
    ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
    assert ran.returncode == EXIT_OK, ran.stderr
    assert_token_absent(ran.stdout, ran.stderr)
    assert _read_receipt(piece)["state"] == "processing"
    return env, piece


def test_a_post_read_back_too_early_is_processing_and_a_later_check_settles_it(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    with fake_graph() as graph, fake_s3() as bucket:
        env, piece = _processing_publish(
            tmp_path, graph, bucket, shared_registry, private_facet_bin
        )
        still = _check_receipt(env, tmp_path, piece)
        assert still.returncode == EXIT_OK, still.stderr
        assert "still processing" in still.stdout
        assert '"settled":false' in still.stdout
        assert _read_receipt(piece)["state"] == "processing"
        _read_media_route(graph, _example_caption("image"))
        settled = _check_receipt(env, tmp_path, piece)
        assert settled.returncode == EXIT_OK, settled.stderr
        assert '"settled":true' in settled.stdout
        assert _read_receipt(piece)["state"] == "published"
        assert_token_absent(still.stdout, settled.stdout)


def test_a_publish_whose_read_back_shows_another_caption_fails_with_exit_3(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph, fake_s3() as bucket:
        _route_publish(graph)
        _read_media_route(graph, "Una leyenda que Instagram guarda")
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_access(env, tmp_path)
        store_storage_secrets(env, tmp_path, bucket.url)
        piece = _piece(tmp_path)
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode == EXIT_VERIFICATION_FAILED, ran.stdout
        assert_token_absent(ran.stdout, ran.stderr)


def test_a_lost_publish_answer_leaves_an_unknown_receipt_that_check_keeps_passing(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    # The client gives up after its 30 s timeout; the fake answers the publish only after that.
    with fake_graph() as graph, fake_s3() as bucket:
        _route_publish(graph)
        graph.route(
            "POST",
            f"/v27.0/{USER_ID}/media_publish",
            {"id": MEDIA},
            delay_s=LOST_PUBLISH_DELAY_S,
        )
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_access(env, tmp_path)
        store_storage_secrets(env, tmp_path, bucket.url)
        piece = _piece(tmp_path)
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode == EXIT_OK, ran.stderr
        assert _read_receipt(piece)["state"] == "unknown"
        checked = _check_receipt(env, tmp_path, piece)
        assert checked.returncode == EXIT_OK, checked.stderr
        assert _read_receipt(piece)["state"] == "unknown"
        assert_token_absent(ran.stdout, checked.stdout, checked.stderr)


def test_a_processing_receipt_older_than_a_day_fails_the_check_and_ends_unknown(
    tmp_path: Path,
    shared_registry: Path,
    private_facet_bin: Path,
) -> None:
    with fake_graph() as graph, fake_s3() as bucket:
        env, piece = _processing_publish(
            tmp_path, graph, bucket, shared_registry, private_facet_bin
        )
        sent = datetime.now(UTC) - DAY_AND_A_HOUR
        _edit_receipt(piece, sent_at=sent.strftime("%Y-%m-%dT%H:%M:%SZ"))
        checked = _check_receipt(env, tmp_path, piece)
        assert checked.returncode == EXIT_VERIFICATION_FAILED, checked.stdout
        assert _read_receipt(piece)["state"] == "unknown"
        assert_token_absent(checked.stdout, checked.stderr)
