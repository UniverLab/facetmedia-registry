"""The linkedin reshare capability: parse, dry-run, run, verify and preview.

Every test runs offline against a stub ``facet_runner_sdk`` and a fake
LinkedIn client. ``dry-run`` makes zero network calls and reads no
credentials, ``run`` sends one post whose ``reshareContext`` names the
target, the receipt keeps the post's shape, and ``verify`` rejects a
reshare pointing elsewhere or carrying other commentary.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "linkedin"
AUTHOR = "urn:li:organization:1234567"
SHARE = "urn:li:share:7123456789012345678"
UGC = "urn:li:ugcPost:6123"
SECRETS = ("CLIENT_ID", "CLIENT_SECRET", "ACCESS_TOKEN", "REFRESH_TOKEN", "ORG_ID")
FEED = "https://www.linkedin.com/feed/update/"
TEXT_LIMIT = 3000
SUMMARY_LIMIT = 160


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

    def renew_secret(name: str, value: str) -> None:
        stub.renewals.append((name, value))  # type: ignore[attr-defined]

    def announce_url(url: str) -> None:
        del url

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    stub.renew_secret = renew_secret  # type: ignore[attr-defined]
    stub.renewals = []  # type: ignore[attr-defined]
    stub.announce_url = announce_url  # type: ignore[attr-defined]
    return stub


STUB = _stub_sdk()


def _load_runner() -> Any:
    sys.modules["facet_runner_sdk"] = STUB
    # reshare binds linkedin_client at import, so it reloads with the runner.
    for name in ("linkedin_runner", "linkedin_client", "reshare"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location("linkedin_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["linkedin_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()
RESHARE = sys.modules["reshare"]
LinkedInError = RUNNER.linkedin_client.LinkedInError


class FakeReshare:
    """The LinkedIn calls a reshare makes, recorded and answered in memory."""

    def __init__(self) -> None:
        self.token_ok = "good-token"
        self.calls: list[str] = []
        self.created: list[dict[str, Any]] = []
        self.posts: dict[str, dict[str, Any]] = {}
        self.refreshed: list[tuple[str, str, str]] = []

    def _check(self, token: str) -> None:
        if token != self.token_ok:
            raise LinkedInError("rest/posts", 401, "the token expired")

    def organization(self, token: str, org_id: str) -> dict[str, Any]:
        self._check(token)
        del org_id
        self.calls.append("organization")
        return {"localizedName": "Laboratorio"}

    def create_post(self, token: str, body: dict[str, Any]) -> str:
        self._check(token)
        self.calls.append("create_post")
        post_id = f"urn:li:share:{8000 + len(self.created)}"
        self.created.append(dict(body))
        self.posts[post_id] = dict(body)
        return post_id

    def get_post(self, token: str, post_id: str) -> dict[str, Any]:
        self._check(token)
        self.calls.append("get_post")
        if post_id not in self.posts:
            raise LinkedInError("rest/posts", 404, "the post does not exist")
        return dict(self.posts[post_id])

    def refresh_tokens(self, client_id: str, client_secret: str, refresh_token: str) -> Any:
        self.refreshed.append((client_id, client_secret, refresh_token))
        tokens_cls = RUNNER.linkedin_client.Tokens
        return tokens_cls(
            access_token="fresh-token",
            refresh_token="fresh-refresh",
            scopes=("w_organization_social", "r_organization_social"),
        )


@pytest.fixture()
def net(monkeypatch: pytest.MonkeyPatch) -> FakeReshare:
    fake = FakeReshare()
    for name in SECRETS:
        monkeypatch.setenv(f"FACET_SECRET_{name}", "s3cr3t")
    monkeypatch.setenv("FACET_SECRET_ACCESS_TOKEN", fake.token_ok)
    monkeypatch.setenv("FACET_SECRET_ORG_ID", "1234567")
    STUB.renewals.clear()
    client = RUNNER.linkedin_client
    monkeypatch.setattr(client, "organization", fake.organization)
    monkeypatch.setattr(client, "create_post", fake.create_post)
    monkeypatch.setattr(client, "get_post", fake.get_post)
    monkeypatch.setattr(client, "refresh_tokens", fake.refresh_tokens)
    return fake


def _req(tmp_path: Path, verb: str, inputs: dict[str, Any], **extra: Any) -> Any:
    payload: dict[str, Any] = {
        "verb": verb,
        "capability": "linkedin.reshare",
        "inputs": inputs,
        "out_dir": str(tmp_path),
        "piece_dir": str(tmp_path),
    }
    payload.update(extra)
    return STUB.Request(payload)


def _inputs(target: str = SHARE, **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"author": AUTHOR, "target": target}
    data.update(over)
    return data


def _reshare(tmp_path: Path, net: FakeReshare, inputs: dict[str, Any]) -> dict[str, Any]:
    """Run the reshare and answer its receipt, as facet does between verbs."""
    del net
    return RUNNER.runner._verbs["run"](_req(tmp_path, "run", inputs))


def test_parse_target_accepts_a_share_or_ugc_urn() -> None:
    assert RESHARE.parse_target(SHARE) == SHARE
    assert RESHARE.parse_target(UGC) == UGC
    assert RESHARE.parse_target(f"  {SHARE}  ") == SHARE


def test_parse_target_accepts_a_feed_url_on_either_linkedin_host() -> None:
    assert RESHARE.parse_target(f"{FEED}{SHARE}") == SHARE
    assert RESHARE.parse_target(f"https://linkedin.com/feed/update/{UGC}") == UGC
    assert RESHARE.parse_target(f"http://www.linkedin.com/feed/update/{UGC}") == UGC


@pytest.mark.parametrize(
    "raw",
    [
        "urn:li:activity:1",
        "urn:li:share:abc",
        f"https://www.linkedin.com/posts/lab_{SHARE}",
        f"https://evil.example/feed/update/{SHARE}",
        f"https://linkedin.com.evil.example/feed/update/{SHARE}",
        f"{FEED}{SHARE}?utm=1",
        f"{FEED}{SHARE}#comments",
        f"{FEED}{SHARE}?",
        f"{FEED}{SHARE}#",
        f"{FEED}{SHARE}/",
        f"{FEED}urn:li:share:71\n23",
        f"{FEED}urn:li:share:71\t23",
        f"https://www.linkedin.com:443/feed/update/{SHARE}",
        f"https://user@www.linkedin.com/feed/update/{SHARE}",
        f"{FEED}urn%3Ali%3Ashare%3A7123456789012345678",
        "",
        "   ",
        None,
        42,
    ],
)
def test_parse_target_refuses_every_other_shape_naming_the_accepted_forms(raw: Any) -> None:
    with pytest.raises(ValueError) as refused:
        RESHARE.parse_target(raw)
    assert "urn:li:share:{id}" in str(refused.value)
    assert "urn:li:ugcPost:{id}" in str(refused.value)


def test_parse_commentary_keeps_text_and_reads_absence_as_a_plain_reshare() -> None:
    assert RESHARE.parse_commentary(None) is None
    assert RESHARE.parse_commentary("Texto del laboratorio") == "Texto del laboratorio"
    for blank in ("", "   ", 3):
        with pytest.raises(ValueError):
            RESHARE.parse_commentary(blank)


def test_dry_run_previews_target_and_author_with_no_credentials_or_calls(
    tmp_path: Path, net: FakeReshare, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in SECRETS:
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    result = RUNNER.runner._verbs["dry-run"](_req(tmp_path, "dry-run", _inputs()))
    assert net.calls == []
    row = result["posts"][0]
    assert row["account"] == "@not-read"
    assert row["media"] == []
    assert row["text"] == f"Reshare of {SHARE}"
    assert row["cost"] is None
    assert any(SHARE in line and AUTHOR in line for line in result["warnings"])
    assert any("PUBLIC" in line for line in result["warnings"])
    assert any("secret client-id is not set" in line for line in result["warnings"])


def test_dry_run_resolves_a_url_target_and_keeps_commentary(
    tmp_path: Path, net: FakeReshare
) -> None:
    result = RUNNER.runner._verbs["dry-run"](
        _req(tmp_path, "dry-run", _inputs(target=f"{FEED}{UGC}", commentary="Buen hallazgo"))
    )
    assert net.calls == []
    assert result["posts"][0]["text"] == "Buen hallazgo"
    assert any(UGC in line and AUTHOR in line and FEED not in line for line in result["warnings"])


def test_dry_run_warns_over_the_text_limit_without_refusing(
    tmp_path: Path, net: FakeReshare
) -> None:
    long_text = "x" * (TEXT_LIMIT + 1)
    result = RUNNER.runner._verbs["dry-run"](
        _req(tmp_path, "dry-run", _inputs(commentary=long_text))
    )
    assert result["posts"][0]["warnings"] == [
        f"the commentary is {TEXT_LIMIT + 1} characters, over the {TEXT_LIMIT} limit"
    ]
    assert net.calls == []


def test_run_reshares_the_target_and_answers_a_published_receipt(
    tmp_path: Path, net: FakeReshare
) -> None:
    result = _reshare(tmp_path, net, _inputs(commentary="Mira esto"))
    assert result["tool"] == {"name": "LinkedIn", "version": "0.2.0"}
    post = result["post"]
    assert set(post) == {"network", "account", "state", "posts", "cost"}
    assert post["network"] == "linkedin"
    assert post["account"] == "Laboratorio"
    assert post["state"] == "published"
    assert post["posts"] == [{"id": "urn:li:share:8000", "url": f"{FEED}urn:li:share:8000"}]
    assert post["cost"] is None
    body = net.created[0]
    assert body["reshareContext"] == {"parent": SHARE}
    assert body["commentary"] == "Mira esto"
    assert body["author"] == AUTHOR
    assert body["visibility"] == "PUBLIC"
    assert body["lifecycleState"] == "PUBLISHED"
    assert "content" not in body


def test_run_without_commentary_sends_a_plain_reshare(tmp_path: Path, net: FakeReshare) -> None:
    _reshare(tmp_path, net, _inputs(target=UGC))
    body = net.created[0]
    assert body["reshareContext"] == {"parent": UGC}
    assert "commentary" not in body


def test_run_normalizes_a_url_target_and_reuses_token_refresh(
    tmp_path: Path, net: FakeReshare, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FACET_SECRET_ACCESS_TOKEN", "expired-token")
    net.token_ok = "fresh-token"
    result = _reshare(tmp_path, net, _inputs(target=f"{FEED}{UGC}"))
    assert result["post"]["account"] == "Laboratorio"
    assert net.created[0]["reshareContext"] == {"parent": UGC}
    assert len(net.refreshed) == 1
    assert ("access-token", "fresh-token") in STUB.renewals
    assert ("refresh-token", "fresh-refresh") in STUB.renewals


def test_run_refuses_a_long_commentary_before_any_call(tmp_path: Path, net: FakeReshare) -> None:
    with pytest.raises(ValueError, match=f"over the {TEXT_LIMIT} limit"):
        _reshare(tmp_path, net, _inputs(commentary="x" * (TEXT_LIMIT + 1)))
    assert net.calls == []


def test_run_refuses_a_bad_target_before_any_call(tmp_path: Path, net: FakeReshare) -> None:
    with pytest.raises(ValueError, match="not a reshareable post"):
        _reshare(tmp_path, net, _inputs(target="urn:li:activity:1"))
    assert net.calls == []


def test_run_names_a_refusal_from_linkedin(
    tmp_path: Path, net: FakeReshare, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(token: str, body: dict[str, Any]) -> str:
        del token, body
        raise LinkedInError("rest/posts", 400, "bad request")

    monkeypatch.setattr(RUNNER.linkedin_client, "create_post", refuse)
    with pytest.raises(ValueError, match="the reshare was refused"):
        _reshare(tmp_path, net, _inputs())


def test_verify_passes_when_the_reshare_points_at_the_target(
    tmp_path: Path, net: FakeReshare
) -> None:
    receipt = _reshare(tmp_path, net, _inputs(commentary="Mira esto"))
    net.calls.clear()
    result = RUNNER.runner._verbs["verify"](
        _req(tmp_path, "verify", _inputs(commentary="Mira esto"), post=receipt["post"])
    )
    assert result == {"state": "published", "media": []}
    assert net.calls == ["get_post"]


def test_verify_passes_plain_reshare_with_a_url_target(tmp_path: Path, net: FakeReshare) -> None:
    receipt = _reshare(tmp_path, net, _inputs(target=f"{FEED}{UGC}"))
    net.calls.clear()
    result = RUNNER.runner._verbs["verify"](
        _req(tmp_path, "verify", _inputs(target=f"{FEED}{UGC}"), post=receipt["post"])
    )
    assert result == {"state": "published", "media": []}
    assert net.calls == ["get_post"]


def test_verify_fails_when_the_reshare_points_elsewhere(tmp_path: Path, net: FakeReshare) -> None:
    receipt = _reshare(tmp_path, net, _inputs())
    net.posts["urn:li:share:8000"]["reshareContext"] = {"parent": UGC}
    with pytest.raises(ValueError, match="points elsewhere than the target"):
        RUNNER.runner._verbs["verify"](_req(tmp_path, "verify", _inputs(), post=receipt["post"]))


def test_verify_fails_when_reshare_context_is_missing(tmp_path: Path, net: FakeReshare) -> None:
    receipt = _reshare(tmp_path, net, _inputs())
    net.posts["urn:li:share:8000"].pop("reshareContext", None)
    with pytest.raises(ValueError, match="points elsewhere than the target"):
        RUNNER.runner._verbs["verify"](_req(tmp_path, "verify", _inputs(), post=receipt["post"]))


def test_verify_fails_on_commentary_that_differs(tmp_path: Path, net: FakeReshare) -> None:
    receipt = _reshare(tmp_path, net, _inputs(commentary="Mira esto"))
    with pytest.raises(ValueError, match="another commentary"):
        RUNNER.runner._verbs["verify"](
            _req(tmp_path, "verify", _inputs(commentary="Otro texto"), post=receipt["post"])
        )


def test_verify_refuses_a_receipt_that_names_no_reshare(tmp_path: Path, net: FakeReshare) -> None:
    with pytest.raises(ValueError, match="names no reshare"):
        RUNNER.runner._verbs["verify"](_req(tmp_path, "verify", _inputs(), post={"posts": []}))
    two = {"posts": [{"id": "urn:li:share:1"}, {"id": "urn:li:share:2"}]}
    with pytest.raises(ValueError, match="names no reshare"):
        RUNNER.runner._verbs["verify"](_req(tmp_path, "verify", _inputs(), post=two))


def test_preview_writes_the_post_schema_beside_the_receipt(
    tmp_path: Path, net: FakeReshare
) -> None:
    receipt = _reshare(tmp_path, net, _inputs(commentary="Mira esto"))
    receipt_file = tmp_path / "reshare.json"
    receipt_file.write_text(json.dumps(receipt["post"]), encoding="utf-8")
    result = RUNNER.runner._verbs["preview"](
        _req(tmp_path, "preview", _inputs(commentary="Mira esto"), assets=[str(receipt_file)])
    )
    name = result["assets"][0]["file"]
    assert name == "reshare.json.preview.json"
    data = json.loads((tmp_path / name).read_text(encoding="utf-8"))
    assert data["kind"] == "post"
    assert data["images"] == []
    assert data["state"] == "published"
    assert data["posts"] == [{"text": "Mira esto", "url": f"{FEED}urn:li:share:8000", "media": []}]
    assert len(data["summary"]) <= SUMMARY_LIMIT


def test_preview_needs_the_receipt(tmp_path: Path, net: FakeReshare) -> None:
    with pytest.raises(ValueError, match="preview needs the receipt"):
        RUNNER.runner._verbs["preview"](_req(tmp_path, "preview", _inputs()))


def test_the_runner_routes_the_reshare_capability_to_its_module(
    tmp_path: Path, net: FakeReshare
) -> None:
    # The post path would refuse this piece for having no text, so a reshare
    # answer here proves the dispatch reached the reshare verbs.
    result = RUNNER.runner._verbs["dry-run"](_req(tmp_path, "dry-run", _inputs()))
    assert result["posts"][0]["account"] == "@not-read"
    receipt = RUNNER.runner._verbs["run"](_req(tmp_path, "run", _inputs()))
    assert receipt["post"]["posts"][0]["id"] == "urn:li:share:8000"


def test_the_reshare_module_holds_no_secret_and_no_sdk_import() -> None:
    text = (PACKAGE / "reshare.py").read_text(encoding="utf-8")
    assert "facet_runner_sdk" not in text
    assert "secret(" not in text
    assert "renew_secret" not in text
