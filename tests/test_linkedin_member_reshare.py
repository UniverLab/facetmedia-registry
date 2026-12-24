"""LinkedIn Member reshare capability: target rules, dry-run, run, verify and preview."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import types
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "linkedin-member"
MEMBER_ID = "sub-member-42"
AUTHOR = f"urn:li:person:{MEMBER_ID}"
TARGET_SHARE = "urn:li:share:123456"
TARGET_UGC = "urn:li:ugcPost:987654"
RESHARE_ID = "urn:li:share:9001"
SECRETS = ("CLIENT_ID", "CLIENT_SECRET", "ACCESS_TOKEN", "MEMBER_ID", "REFRESH_TOKEN")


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
    stub.renew_secret = lambda name, value: None  # type: ignore[attr-defined]
    stub.announce_url = lambda url: None  # type: ignore[attr-defined]
    return stub


STUB = _stub_sdk()


def _load_runner() -> Any:
    sys.modules["facet_runner_sdk"] = STUB
    for name in ("linkedin_member_reshare_runner", "linkedin_member_client", "reshare"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(
        "linkedin_member_reshare_runner", PACKAGE / "runner.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["linkedin_member_reshare_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()


class FakeClient:
    """In-memory fake for linkedin_member_client Posts API calls."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.read_record: dict[str, Any] | None = None
        self.read_forbidden = False

    def userinfo(self, token: str) -> dict[str, Any]:
        return {"sub": MEMBER_ID, "name": "Ada Lovelace"}

    def create_post(self, token: str, body: dict[str, Any]) -> str:
        self.bodies.append(body)
        if self.read_record is None:
            record: dict[str, Any] = {"reshareContext": dict(body["reshareContext"])}
            if "commentary" in body:
                record["commentary"] = body["commentary"]
            self.read_record = record
        return RESHARE_ID

    def get_post(self, token: str, post_id: str) -> dict[str, Any]:
        if self.read_forbidden:
            raise RUNNER.linkedin_member_client.LinkedInError(
                "/rest/posts", HTTPStatus.FORBIDDEN, "Not enough permissions"
            )
        return self.read_record or {}


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    for name in SECRETS:
        monkeypatch.setenv(f"FACET_SECRET_{name}", f"val-{name.lower()}")
    monkeypatch.setenv("FACET_SECRET_MEMBER_ID", MEMBER_ID)
    client = FakeClient()
    monkeypatch.setattr(RUNNER.linkedin_member_client, "userinfo", client.userinfo)
    monkeypatch.setattr(RUNNER.linkedin_member_client, "create_post", client.create_post)
    monkeypatch.setattr(RUNNER.linkedin_member_client, "get_post", client.get_post)
    return client


def _req(
    verb: str,
    tmp_path: Path,
    inputs: dict[str, Any],
    *,
    capability: str = "linkedin-member.reshare",
    **extra: Any,
) -> Any:
    payload: dict[str, Any] = {
        "verb": verb,
        "capability": capability,
        "inputs": inputs,
        "out_dir": str(tmp_path),
        "piece_dir": str(tmp_path),
    }
    payload.update(extra)
    return STUB.Request(payload)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (TARGET_SHARE, TARGET_SHARE),
        (TARGET_UGC, TARGET_UGC),
        ("urn:li:share:x", "urn:li:share:x"),
        ("  urn:li:share:abc-1_2  ", "urn:li:share:abc-1_2"),
        (f"https://www.linkedin.com/feed/update/{TARGET_SHARE}", TARGET_SHARE),
        (
            f"https://www.linkedin.com/feed/update/{TARGET_SHARE}/?utm_source=test",
            TARGET_SHARE,
        ),
        (
            "https://linkedin.com/feed/update/urn%3Ali%3AugcPost%3A987654/",
            TARGET_UGC,
        ),
        (
            "https://www.linkedin.com/posts/alice_hello-share-123456-abcd",
            TARGET_SHARE,
        ),
        (
            "https://www.linkedin.com/posts/alice_hello-ugcPost-987654-wxyz",
            TARGET_UGC,
        ),
    ],
)
def test_normalize_target_accepts_urns_and_linkedin_urls(raw: str, expected: str) -> None:
    assert RUNNER.reshare.normalize_target(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        None,
        42,
        "urn:li:activity:123456",
        "urn:li:person:123456",
        "urn:li:share:",
        "https://www.linkedin.com/feed/update/urn:li:activity:123456",
        "https://www.linkedin.com/posts/alice_topic-activity-123456-abcd",
        "https://www.linkedin.com/feed/update/",
        "https://www.linkedin.com/feed/",
        "https://www.linkedin.com/posts/alice_just-a-slug",
        "https://www.linkedin.com/posts/alice_my-share-story",
        f"https://example.com/feed/update/{TARGET_SHARE}",
    ],
)
def test_normalize_target_refuses_unsupported_targets_naming_accepted_forms(raw: object) -> None:
    with pytest.raises(ValueError, match="urn:li:share:") as exc_info:
        RUNNER.reshare.normalize_target(raw)
    detail = str(exc_info.value)
    assert "urn:li:ugcPost:" in detail
    assert "linkedin.com" in detail


def test_dry_run_reshare_resolves_target_without_secrets_or_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in SECRETS:
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)

    def bomb(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("dry run touched the network")

    monkeypatch.setattr(RUNNER.linkedin_member_client, "create_post", bomb)
    monkeypatch.setattr(RUNNER.linkedin_member_client, "get_post", bomb)
    monkeypatch.setattr(RUNNER.linkedin_member_client, "userinfo", bomb)

    url = f"https://www.linkedin.com/feed/update/{TARGET_SHARE}/"
    result = RUNNER.runner._verbs["dry-run"](_req("dry-run", tmp_path, {"target": url}))
    post = result["posts"][0]
    assert post == {
        "text": "",
        "account": "@not-read",
        "media": [],
        "warnings": [],
        "cost": None,
    }
    flat = "\n".join(result["warnings"])
    assert TARGET_SHARE in flat
    assert "secret client-id is not set" in flat
    assert "no network call" in flat


def test_dry_run_reshare_warns_when_commentary_exceeds_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER, "TEXT_LIMIT", 10)
    result = RUNNER.runner._verbs["dry-run"](
        _req("dry-run", tmp_path, {"target": TARGET_SHARE, "commentary": "a" * 11})
    )
    assert any("over the 10 limit" in w for w in result["posts"][0]["warnings"])


def test_run_reshare_posts_context_reads_back_and_returns_closed_receipt(
    tmp_path: Path, fake: FakeClient
) -> None:
    result = RUNNER.runner._verbs["run"](
        _req("run", tmp_path, {"target": TARGET_SHARE, "commentary": "Worth reading."})
    )
    assert result["tool"] == {"name": "LinkedIn Member", "version": "0.2.7"}
    (body,) = fake.bodies
    assert body["author"] == AUTHOR
    assert body["reshareContext"] == {"parent": TARGET_SHARE}
    assert body["commentary"] == "Worth reading."
    post = result["post"]
    assert set(post) == {"network", "account", "state", "posts", "cost"}
    assert post["network"] == "linkedin-member"
    assert post["account"] == "Ada Lovelace"
    assert post["state"] == "published"
    assert post["cost"] is None
    assert post["posts"] == [
        {
            "id": RESHARE_ID,
            "url": f"https://www.linkedin.com/feed/update/{RESHARE_ID}",
        }
    ]


def test_run_reshare_without_commentary_omits_commentary_key(
    tmp_path: Path, fake: FakeClient
) -> None:
    RUNNER.runner._verbs["run"](_req("run", tmp_path, {"target": TARGET_UGC}))
    (body,) = fake.bodies
    assert body["reshareContext"] == {"parent": TARGET_UGC}
    assert "commentary" not in body


def test_run_reshare_refuses_commentary_over_limit(
    tmp_path: Path, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RUNNER, "TEXT_LIMIT", 10)
    with pytest.raises(ValueError, match="over the 10 limit"):
        RUNNER.runner._verbs["run"](
            _req("run", tmp_path, {"target": TARGET_SHARE, "commentary": "a" * 11})
        )
    assert fake.bodies == []


def test_run_reshare_fails_when_read_back_parent_mismatches(
    tmp_path: Path, fake: FakeClient
) -> None:
    fake.read_record = {"reshareContext": {"parent": "urn:li:share:999999"}}
    with pytest.raises(ValueError, match="parent"):
        RUNNER.runner._verbs["run"](_req("run", tmp_path, {"target": TARGET_SHARE}))
    fake.read_record = {}
    with pytest.raises(ValueError, match="no reshareContext.parent"):
        RUNNER.runner._verbs["run"](_req("run", tmp_path, {"target": TARGET_SHARE}))


def test_run_reshare_forbidden_read_back_returns_unknown_with_closed_shape(
    tmp_path: Path, fake: FakeClient
) -> None:
    fake.read_forbidden = True
    result = RUNNER.runner._verbs["run"](_req("run", tmp_path, {"target": TARGET_SHARE}))
    post = result["post"]
    assert set(post) == {"network", "account", "state", "posts", "cost", "warnings"}
    assert post["state"] == "unknown"
    assert post["cost"] is None
    assert post["posts"] == [
        {
            "id": RESHARE_ID,
            "url": f"https://www.linkedin.com/feed/update/{RESHARE_ID}",
        }
    ]
    assert any("read-back forbidden" in w for w in post["warnings"])


def test_verify_reshare_checks_parent_and_commentary_and_skips_media_count(
    tmp_path: Path, fake: FakeClient
) -> None:
    fake.read_record = {"reshareContext": {"parent": TARGET_SHARE}, "commentary": "Good note."}
    req = _req(
        "verify",
        tmp_path,
        {"target": TARGET_SHARE, "commentary": "Good note."},
        post={"posts": [{"id": RESHARE_ID, "url": "https://x"}], "state": "published"},
        sources=[{"id": "sha256:ignored", "path": "ignored.png"}],
    )
    assert RUNNER.runner._verbs["verify"](req) == {"state": "published", "media": []}


def test_verify_reshare_fails_on_missing_target_or_mismatch(
    tmp_path: Path, fake: FakeClient
) -> None:
    base_post = {"posts": [{"id": RESHARE_ID, "url": "https://x"}], "state": "published"}
    with pytest.raises(ValueError, match="no target"):
        RUNNER.runner._verbs["verify"](_req("verify", tmp_path, {}, post=base_post))
    fake.read_record = {"reshareContext": {"parent": "urn:li:share:other"}}
    with pytest.raises(ValueError, match="parent"):
        RUNNER.runner._verbs["verify"](
            _req("verify", tmp_path, {"target": TARGET_SHARE}, post=base_post)
        )
    fake.read_record = {"reshareContext": {"parent": TARGET_SHARE}, "commentary": "Different"}
    with pytest.raises(ValueError, match="another commentary"):
        RUNNER.runner._verbs["verify"](
            _req(
                "verify",
                tmp_path,
                {"target": TARGET_SHARE, "commentary": "Expected"},
                post=base_post,
            )
        )


def test_verify_reshare_forbidden_returns_unknown_with_warning(
    tmp_path: Path, fake: FakeClient
) -> None:
    fake.read_forbidden = True
    req = _req(
        "verify",
        tmp_path,
        {"target": TARGET_SHARE},
        post={"posts": [{"id": RESHARE_ID, "url": "https://x"}], "state": "published"},
    )
    verdict = RUNNER.runner._verbs["verify"](req)
    assert verdict["state"] == "unknown"
    assert verdict["media"] == []
    assert any("read-back forbidden" in w for w in verdict["warnings"])


def test_verify_reshare_reraises_token_refresh_403(
    tmp_path: Path, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def expired(token: str, post_id: str) -> dict[str, Any]:
        raise RUNNER.linkedin_member_client.LinkedInError(
            "/rest/posts", HTTPStatus.UNAUTHORIZED, "expired token"
        )

    def refresh_403(cid: str, csec: str, rt: str) -> Any:
        raise RUNNER.linkedin_member_client.LinkedInError(
            "/oauth/v2/accessToken", HTTPStatus.FORBIDDEN, "revoked"
        )

    monkeypatch.setattr(RUNNER.linkedin_member_client, "get_post", expired)
    monkeypatch.setattr(RUNNER.linkedin_member_client, "refresh_tokens", refresh_403)
    req = _req(
        "verify",
        tmp_path,
        {"target": TARGET_SHARE},
        post={"posts": [{"id": RESHARE_ID, "url": "https://x"}], "state": "published"},
    )
    with pytest.raises(ValueError, match="token refresh failed"):
        RUNNER.runner._verbs["verify"](req)


def test_preview_reshare_writes_post_viewer_file(tmp_path: Path) -> None:
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(
        json.dumps(
            {
                "network": "linkedin-member",
                "account": "Ada Lovelace",
                "state": "published",
                "posts": [
                    {"id": RESHARE_ID, "url": f"https://www.linkedin.com/feed/update/{RESHARE_ID}"}
                ],
            }
        ),
        encoding="utf-8",
    )
    req = _req(
        "preview",
        tmp_path,
        {"target": TARGET_SHARE, "commentary": "My take"},
        assets=[str(receipt_path)],
    )
    result = RUNNER.runner._verbs["preview"](req)
    preview_file = tmp_path / result["assets"][0]["file"]
    data = json.loads(preview_file.read_text(encoding="utf-8"))
    assert data["kind"] == "post"
    assert TARGET_SHARE in data["summary"]
    assert data["posts"][0]["text"] == "My take"
    assert data["posts"][0]["media"] == []


@pytest.mark.parametrize("verb", ["dry-run", "run", "verify", "preview"])
def test_unknown_capability_is_refused(tmp_path: Path, verb: str) -> None:
    with pytest.raises(ValueError, match="unknown capability"):
        RUNNER.runner._verbs[verb](_req(verb, tmp_path, {}, capability="linkedin-member.bogus"))
