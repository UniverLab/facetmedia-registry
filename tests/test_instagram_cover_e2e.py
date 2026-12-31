"""The reel cover of instagram.post, end to end through the real installed facet.

A unified reel with ``cover-at`` creates its resumable container with
``thumb_offset`` and stages nothing; a unified reel with ``cover`` stages the
one JPEG, sends it as ``cover_url`` and deletes it. Both inputs, a cover on a
story, a negative instant and an unreadable image are refused before any POST.
The fake Graph and the fake bucket answer on 127.0.0.1. Nothing touches
~/.facet or the network.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from byok_e2e_support import facet
from instagram_e2e_support import (
    FAKE_TOKEN,
    assert_token_absent,
    store_storage_secrets,
)
from instagram_fakes import FakeGraph, fake_graph, fake_s3, meta_error
from PIL import Image
from test_instagram_e2e import (
    CAPABILITY,
    CONTAINER,
    EXIT_OK,
    PERMALINK,
    USER_ID,
    _route_publish,
    _scratch,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "packages" / "instagram" / "examples"
CAPTION = "Un vistazo al taller, desde el banco. #taller"
UPLOAD_PATH = "/ig-api-upload/U-1"


def _store_unified(env: dict[str, str], tmp_path: Path) -> None:
    """Store the access token with the unified sign-in and no expiry, plus the redirect URI."""
    stored = facet(
        ["secret", "set", "instagram", "access-token"], env, tmp_path, stdin=FAKE_TOKEN + "\n"
    )
    assert stored.returncode == EXIT_OK, stored.stderr
    unified = facet(
        ["secret", "set", "instagram", "signin-method"], env, tmp_path, stdin="unified\n"
    )
    assert unified.returncode == EXIT_OK, unified.stderr
    redirect = facet(
        ["secret", "set", "instagram", "redirect-uri"],
        env,
        tmp_path,
        stdin="https://facet-e2e.example/cb\n",
    )
    assert redirect.returncode == EXIT_OK, redirect.stderr


def _piece(tmp_path: Path, name: str, inputs: dict[str, Any]) -> Path:
    """A reel piece with ``inputs`` in its [inputs] table and the video beside it."""
    piece = tmp_path / f"{name}-piece"
    piece.mkdir()
    shutil.copy2(EXAMPLES / "reel.mp4", piece / "reel.mp4")
    lines = [
        'capability = "instagram.post"',
        "",
        "[inputs]",
        f'caption = "{CAPTION}"',
    ]
    for key, value in inputs.items():
        rendered = f'"{value}"' if isinstance(value, str) else str(value).lower()
        lines.append(f"{key} = {rendered}")
    lines += ["", "[[inputs.media]]", 'path = "reel.mp4"', ""]
    path = piece / f"{name}.toml"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _cover_image(piece: Path, name: str, size: tuple[int, int]) -> None:
    """A PNG cover of ``size`` beside the piece, so the relative path resolves."""
    Image.new("RGB", size, "red").save(piece.parent / name, "PNG")


def _route_unified_reel(graph: FakeGraph) -> None:
    """Answer a unified reel publish: the resumable create, its upload, the polls and the post."""
    _route_publish(graph, CAPTION, "REELS")
    graph.route(
        "GET",
        "/v27.0/me",
        meta_error("(#100) Tried accessing nonexisting field (user_id)", code=100),
        status=400,
    )
    graph.route(
        "GET",
        "/v27.0/me/assigned_instagram_accounts",
        {"data": [{"id": USER_ID, "username": "facetlab"}]},
    )
    graph.respond(
        "POST",
        f"/v27.0/{USER_ID}/media",
        lambda query: {"id": CONTAINER, "uri": f"{graph.url}{UPLOAD_PATH}"},
    )
    graph.route("POST", UPLOAD_PATH, {"success": True})
    graph.route("GET", f"/v27.0/{CONTAINER}", {"status_code": "FINISHED"})


def _create_query(graph: FakeGraph) -> dict[str, str]:
    """The one container create the run sent."""
    [create] = graph.seen(f"/v27.0/{USER_ID}/media")
    return dict(create["query"])


def _posts(graph: FakeGraph) -> list[dict[str, Any]]:
    """The recorded requests that POST anything."""
    return [item for item in graph.requests if item["method"] == "POST"]


def test_a_unified_reel_with_cover_at_sends_thumb_offset_and_stages_nothing(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_unified_reel(graph)
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_unified(env, tmp_path)
        piece = _piece(tmp_path, "instant", {"cover-at": 1.5})
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode == EXIT_OK, ran.stderr
        query = _create_query(graph)
        assert query["thumb_offset"] == "1500"
        assert "cover_url" not in query
        assert PERMALINK in ran.stdout
        assert_token_absent(ran.stdout, ran.stderr)


def test_a_unified_reel_with_a_cover_file_stages_one_jpeg_and_deletes_it(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph, fake_s3() as bucket:
        _route_unified_reel(graph)
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_unified(env, tmp_path)
        store_storage_secrets(env, tmp_path, bucket.url)
        piece = _piece(tmp_path, "file", {"cover": "cover.png"})
        _cover_image(piece, "cover.png", (900, 1600))
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode == EXIT_OK, ran.stdout + ran.stderr
        [put] = bucket.uploads()
        assert put["path"].endswith(".jpg")
        assert put["body"].startswith(b"\xff\xd8")
        query = _create_query(graph)
        assert query["cover_url"].startswith(bucket.url)
        assert "thumb_offset" not in query
        assert bucket.objects == {}
        assert {item["path"] for item in bucket.deletes()} == {put["path"]}
        assert_token_absent(ran.stdout, ran.stderr)


def test_a_unified_reel_with_a_cover_but_no_storage_secret_is_refused(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_unified_reel(graph)
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin, storage=False)
        _store_unified(env, tmp_path)
        piece = _piece(tmp_path, "secret", {"cover": "cover.png"})
        _cover_image(piece, "cover.png", (900, 1600))
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode != EXIT_OK
        assert "storage-endpoint is not stored" in ran.stdout + ran.stderr
        assert _posts(graph) == []
        assert_token_absent(ran.stdout, ran.stderr)


def test_both_a_cover_and_an_instant_are_refused_before_any_post(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_unified(env, tmp_path)
        piece = _piece(tmp_path, "both", {"cover": "cover.png", "cover-at": 1.5})
        _cover_image(piece, "cover.png", (900, 1600))
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode != EXIT_OK
        assert "give cover or cover-at, not both" in ran.stdout + ran.stderr
        assert _posts(graph) == []
        assert_token_absent(ran.stdout, ran.stderr)


def test_a_cover_on_a_story_is_refused_before_any_post(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_unified(env, tmp_path)
        piece = _piece(tmp_path, "story", {"story": True, "cover-at": 1.5})
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode != EXIT_OK
        assert "a cover applies to a reel only" in ran.stdout + ran.stderr
        assert _posts(graph) == []
        assert_token_absent(ran.stdout, ran.stderr)


def test_a_negative_cover_instant_is_refused_before_any_post(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_unified(env, tmp_path)
        piece = _piece(tmp_path, "negative", {"cover-at": -1})
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode != EXIT_OK
        assert "cover-at" in ran.stdout + ran.stderr
        assert _posts(graph) == []
        assert_token_absent(ran.stdout, ran.stderr)


def test_an_unreadable_cover_image_is_refused_naming_the_cover(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_unified_reel(graph)
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin)
        _store_unified(env, tmp_path)
        piece = _piece(tmp_path, "unreadable", {"cover": "cover.png"})
        (piece.parent / "cover.png").write_bytes(b"not an image at all")
        answered = facet(["--json", "run", CAPABILITY, str(piece), "--dry-run"], env, tmp_path)
        assert answered.returncode != EXIT_OK, answered.stderr
        assert "cover.png is not an image Instagram can read for the cover" in (
            answered.stdout + answered.stderr
        )
        assert graph.requests == []
        ran = facet(["--json", "run", CAPABILITY, str(piece), "--yes"], env, tmp_path)
        assert ran.returncode != EXIT_OK, ran.stderr
        assert "cover.png is not an image Instagram can read for the cover" in (
            ran.stdout + ran.stderr
        )
        assert _posts(graph) == []
        assert_token_absent(ran.stdout, ran.stderr)


def test_the_dry_run_names_the_cover_and_sends_nothing(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env, _ = _scratch(tmp_path, graph.url, shared_registry, private_facet_bin, storage=False)
        instant = _piece(tmp_path, "dry-at", {"cover-at": 1.5})
        answered = facet(["--json", "run", CAPABILITY, str(instant), "--dry-run"], env, tmp_path)
        assert answered.returncode == EXIT_OK, answered.stderr
        assert "the cover is the frame at 1500 ms" in answered.stdout
        wide = _piece(tmp_path, "dry-wide", {"cover": "wide.png"})
        _cover_image(wide, "wide.png", (800, 1000))
        filed = facet(["--json", "run", CAPABILITY, str(wide), "--dry-run"], env, tmp_path)
        assert filed.returncode == EXIT_OK, filed.stderr
        assert "the cover is the image wide.png" in filed.stdout
        assert "Meta crops the middle 9:16" in filed.stdout
        plain = facet(
            ["--json", "run", CAPABILITY, str(_piece(tmp_path, "dry-plain", {})), "--dry-run"],
            env,
            tmp_path,
        )
        assert plain.returncode == EXIT_OK, plain.stderr
        assert "Instagram chooses the cover" in plain.stdout
        assert graph.requests == []
        assert_token_absent(answered.stdout, answered.stderr)
