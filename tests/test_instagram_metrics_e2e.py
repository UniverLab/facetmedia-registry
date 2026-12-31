"""instagram.metrics through the real installed facet: reel, feed, story and the refusals.

The fake Instagram Graph on 127.0.0.1 answers the media read and the insights
read. Only the test's own copy of the package points at it. No network, no
real token, and nothing under ~/.facet.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from byok_e2e_support import facet, facet_env
from facetmedia import record
from instagram_e2e_support import (
    FAKE_TOKEN,
    assert_token_absent,
    make_registry,
    store_storage_secrets,
)
from instagram_fakes import FakeGraph, fake_graph, meta_error

PACKAGE = "instagram"
CAPABILITY = "instagram.metrics"
EXIT_OK = 0
VERSION = "/v27.0"
REEL_ID = "17900000000000001"
FEED_ID = "17900000000000002"
STORY_ID = "17900000000000003"
CHILD_ID = "17900000000000004"
ALBUM_ID = "17900000000000005"
UNKNOWN_ID = "17900000000000009"
PERMALINK = "https://www.instagram.com/reel/E2E-REEL/"
NAME = "reel-metrics"
#: A home path as long as a real one, so no test depends on a short temporary path.
LONG_HOME = "facet-home-" + "long-path-segment-" * 3
UNIFIED = "unified"
REDIRECT_URI = "https://example.test/callback"
OLD_METHOD = "instagram-login"
PERMISSION_TEXT = "(#10) Application does not have permission for this action"
MISSING_TEXT = (
    "Unsupported get request. Object with ID '17900000000000009' does not exist, "
    "cannot be loaded due to missing permissions, or does not support this operation. "
    f"token={FAKE_TOKEN}"
)
EXPIRED_STORY_TEXT = f"Story insights are no longer available after 24 hours (token={FAKE_TOKEN})"
#: The metrics a reel answers, with the value each fake Meta insight reports.
REEL_VALUES = {
    "views": 120,
    "reach": 98,
    "saved": 4,
    "shares": 2,
    "total_interactions": 31,
    "comments": 3,
    "likes": 22,
    "ig_reels_avg_watch_time": 5400,
}


def _media(media_type: str, product: str | None, media_id: str) -> dict[str, Any]:
    """A media read's answer: the type, the product type when Meta gives one, and the permalink."""
    answer: dict[str, Any] = {"id": media_id, "media_type": media_type}
    if product is not None:
        answer["media_product_type"] = product
    answer["permalink"] = PERMALINK
    return answer


def _insights(values: dict[str, int | None]) -> dict[str, Any]:
    """Meta's insights answer: one entry per metric that has a value; a None is left out."""
    data = [
        {"name": name, "values": [{"value": value}]}
        for name, value in values.items()
        if value is not None
    ]
    return {"data": data}


def _route_media(graph: FakeGraph, media_id: str, media: dict[str, Any]) -> None:
    """Answer the media read of ``media_id`` with ``media``."""
    graph.route("GET", f"{VERSION}/{media_id}", media)


def _route_insights(graph: FakeGraph, media_id: str, values: dict[str, int | None]) -> None:
    """Answer the insights read of ``media_id`` with the metrics in ``values``."""
    graph.route("GET", f"{VERSION}/{media_id}/insights", _insights(values))


def _scratch(
    tmp_path: Path,
    graph: FakeGraph,
    shared_registry: Path,
    private_facet_bin: Path,
    method: str,
) -> dict[str, str]:
    """The scratch home and env, the package pulled from the test's copy, and the secrets stored."""
    home = tmp_path / LONG_HOME
    home.mkdir(exist_ok=True)
    registry = make_registry(tmp_path, graph.url, shared=shared_registry)
    env = facet_env(home, registry, private_facet_bin)
    pulled = facet(["pull", "--package", PACKAGE, "--yes"], env, tmp_path)
    assert pulled.returncode == EXIT_OK, pulled.stderr
    store_storage_secrets(env, tmp_path)
    secrets = (
        ("access-token", FAKE_TOKEN),
        ("signin-method", method),
        ("redirect-uri", REDIRECT_URI),
    )
    for name, value in secrets:
        stored = facet(["secret", "set", PACKAGE, name], env, tmp_path, stdin=value + "\n")
        assert stored.returncode == EXIT_OK, stored.stderr
    return env


def _piece(tmp_path: Path, post: str, name: str = NAME) -> Path:
    """A metrics piece beside a receipt directory, naming the post and the output base name."""
    piece = tmp_path / "piece"
    piece.mkdir(exist_ok=True)
    path = piece / "metrics.toml"
    path.write_text(
        f'capability = "{CAPABILITY}"\n\n[inputs]\npost = "{post}"\nname = "{name}"\n',
        encoding="utf-8",
    )
    return path


def _run(env: dict[str, str], tmp_path: Path, piece: Path) -> Any:
    """One real ``facet run`` of the metrics piece."""
    return facet(["--json", "run", CAPABILITY, str(piece)], env, tmp_path)


def _written(tmp_path: Path, name: str) -> dict[str, Any]:
    """The ``<name>.json`` the run wrote, parsed; every copy facet keeps must carry no token."""
    found = sorted(tmp_path.rglob(f"{name}.json"))
    assert found, f"no {name}.json was written"
    for path in found:
        assert_token_absent(path.read_text(encoding="utf-8"))
        assert_token_absent(json.dumps(record.read_record(path)))
    return json.loads(found[0].read_text(encoding="utf-8"))


def _metric_map(document: dict[str, Any]) -> dict[str, Any]:
    """The answer's metrics keyed by name."""
    return {entry["name"]: entry["value"] for entry in document["metrics"]}


def test_a_reel_reads_every_reel_metric_and_writes_the_json(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_media(graph, REEL_ID, _media("VIDEO", "REELS", REEL_ID))
        _route_insights(graph, REEL_ID, REEL_VALUES)
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        ran = _run(env, tmp_path, _piece(tmp_path, REEL_ID))
        assert ran.returncode == EXIT_OK, ran.stderr
        document = _written(tmp_path, NAME)
        assert document["media_id"] == REEL_ID
        assert document["permalink"] == PERMALINK
        assert document["product_type"] == "reel"
        assert document["read_at_utc"].endswith("Z")
        assert _metric_map(document) == REEL_VALUES
        insight = graph.seen(f"{VERSION}/{REEL_ID}/insights")
        assert insight[0]["query"]["metric"] == ",".join(REEL_VALUES)
        assert len(graph.seen(f"{VERSION}/{REEL_ID}")) == 1
        assert all(item["method"] == "GET" for item in graph.requests)
        assert_token_absent(ran.stdout, ran.stderr, json.dumps(document))


def test_a_feed_post_reads_the_feed_metrics_without_the_watch_time(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    values = {
        name: value for name, value in REEL_VALUES.items() if name != "ig_reels_avg_watch_time"
    }
    with fake_graph() as graph:
        _route_media(graph, FEED_ID, _media("IMAGE", "FEED", FEED_ID))
        _route_insights(graph, FEED_ID, values)
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        ran = _run(env, tmp_path, _piece(tmp_path, FEED_ID, "feed-metrics"))
        assert ran.returncode == EXIT_OK, ran.stderr
        document = _written(tmp_path, "feed-metrics")
        assert document["product_type"] == "feed"
        assert "ig_reels_avg_watch_time" not in _metric_map(document)
        assert _metric_map(document) == values
        insight = graph.seen(f"{VERSION}/{FEED_ID}/insights")
        assert insight[0]["query"]["metric"] == ",".join(values)


def test_a_metric_meta_leaves_out_or_returns_empty_is_null_and_never_zero(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    payload = _insights(dict(REEL_VALUES, saved=None, shares=None))
    payload["data"].append({"name": "shares", "values": []})
    with fake_graph() as graph:
        _route_media(graph, REEL_ID, _media("VIDEO", "REELS", REEL_ID))
        graph.route("GET", f"{VERSION}/{REEL_ID}/insights", payload)
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        ran = _run(env, tmp_path, _piece(tmp_path, REEL_ID, "empty-metric"))
        assert ran.returncode == EXIT_OK, ran.stderr
        metrics = _metric_map(_written(tmp_path, "empty-metric"))
        assert metrics["saved"] is None
        assert metrics["shares"] is None
        assert metrics["views"] == REEL_VALUES["views"]


def test_a_story_reads_views_reach_and_shares_and_says_it_lasts_a_day(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    values = {"views": 40, "reach": 35, "shares": 1}
    with fake_graph() as graph:
        _route_media(graph, STORY_ID, _media("IMAGE", "STORY", STORY_ID))
        _route_insights(graph, STORY_ID, values)
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        ran = _run(env, tmp_path, _piece(tmp_path, STORY_ID, "story-metrics"))
        assert ran.returncode == EXIT_OK, ran.stderr
        document = _written(tmp_path, "story-metrics")
        assert document["product_type"] == "story"
        assert _metric_map(document) == values
        insight = graph.seen(f"{VERSION}/{STORY_ID}/insights")
        assert insight[0]["query"]["metric"] == "views,reach,shares"
        assert any("24 hours" in note for note in document["notes"])
        assert any("48 hours" in note for note in document["notes"])


def test_a_carousel_album_is_refused_before_any_insights_call(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_media(graph, ALBUM_ID, _media("CAROUSEL_ALBUM", "FEED", ALBUM_ID))
        _route_insights(graph, ALBUM_ID, REEL_VALUES)
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        refused = _run(env, tmp_path, _piece(tmp_path, ALBUM_ID, "album-metrics"))
        assert refused.returncode != EXIT_OK
        assert "insights are not available for it" in refused.stdout + refused.stderr
        assert graph.seen(f"{VERSION}/{ALBUM_ID}/insights") == []
        assert not list(tmp_path.rglob("album-metrics.json"))
        assert_token_absent(refused.stdout, refused.stderr)


def test_an_unknown_media_id_gives_meta_message_scrubbed_of_token(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        graph.route(
            "GET",
            f"{VERSION}/{UNKNOWN_ID}",
            meta_error(MISSING_TEXT, code=100, subcode=33),
            status=400,
        )
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        refused = _run(env, tmp_path, _piece(tmp_path, UNKNOWN_ID, "missing-metrics"))
        output = refused.stdout + refused.stderr
        assert refused.returncode != EXIT_OK
        assert "Unsupported get request" in output
        assert "instagram_manage_insights" not in output
        assert "***" in output
        assert graph.seen(f"{VERSION}/{UNKNOWN_ID}/insights") == []
        assert not list(tmp_path.rglob("missing-metrics.json"))
        assert_token_absent(output)


def test_an_expired_story_gives_meta_message_scrubbed_of_token(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_media(graph, STORY_ID, _media("VIDEO", "STORY", STORY_ID))
        graph.route(
            "GET",
            f"{VERSION}/{STORY_ID}/insights",
            meta_error(EXPIRED_STORY_TEXT, code=100),
            status=400,
        )
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        refused = _run(env, tmp_path, _piece(tmp_path, STORY_ID, "expired-story"))
        output = refused.stdout + refused.stderr
        assert refused.returncode != EXIT_OK
        assert "24 hours" in output
        assert "***" in output
        assert not list(tmp_path.rglob("expired-story.json"))
        assert_token_absent(output)


def test_a_carousel_item_is_refused_before_any_insights_call(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_media(graph, CHILD_ID, _media("IMAGE", None, CHILD_ID))
        _route_insights(graph, CHILD_ID, REEL_VALUES)
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        refused = _run(env, tmp_path, _piece(tmp_path, CHILD_ID, "child-metrics"))
        assert refused.returncode != EXIT_OK
        assert "insights are not available for it" in refused.stdout + refused.stderr
        assert graph.seen(f"{VERSION}/{CHILD_ID}/insights") == []
        assert not list(tmp_path.rglob("child-metrics.json"))
        assert_token_absent(refused.stdout, refused.stderr)


def test_a_permission_error_names_the_permission_and_the_sign_in(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_media(graph, REEL_ID, _media("VIDEO", "REELS", REEL_ID))
        graph.route("GET", f"{VERSION}/{REEL_ID}/insights", meta_error(PERMISSION_TEXT, code=10))
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        refused = _run(env, tmp_path, _piece(tmp_path, REEL_ID, "denied-metrics"))
        output = refused.stdout + refused.stderr
        assert refused.returncode != EXIT_OK
        assert "instagram_manage_insights" in output
        assert "facet auth login instagram" in output
        assert not list(tmp_path.rglob("denied-metrics.json"))
        assert_token_absent(output)


def test_an_old_method_token_is_refused_before_any_call(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, OLD_METHOD)
        refused = _run(env, tmp_path, _piece(tmp_path, REEL_ID, "old-metrics"))
        output = refused.stdout + refused.stderr
        assert refused.returncode != EXIT_OK
        assert "Unified Login account with instagram_manage_insights" in output
        assert graph.requests == []
        assert_token_absent(output)


def test_a_receipt_path_resolves_to_its_first_post_id(
    tmp_path: Path, shared_registry: Path, private_facet_bin: Path
) -> None:
    with fake_graph() as graph:
        _route_media(graph, REEL_ID, _media("VIDEO", "REELS", REEL_ID))
        _route_insights(graph, REEL_ID, REEL_VALUES)
        env = _scratch(tmp_path, graph, shared_registry, private_facet_bin, UNIFIED)
        piece = _piece(tmp_path, "receipt.post.json", "from-receipt")
        receipt = piece.parent / "receipt.post.json"
        receipt.write_text(json.dumps({"posts": [{"id": REEL_ID}]}), encoding="utf-8")
        ran = _run(env, tmp_path, piece)
        assert ran.returncode == EXIT_OK, ran.stderr
        assert _written(tmp_path, "from-receipt")["media_id"] == REEL_ID
        assert graph.seen(f"{VERSION}/{REEL_ID}/insights")
