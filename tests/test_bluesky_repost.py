"""The bluesky repost capability: parse, dry-run, run, verify and preview.

Every test runs offline against a stub ``facet_runner_sdk`` and a fake
``xrpc_client`` whose calls are recorded, checking that a plain repost
writes ``app.bsky.feed.repost`` with ``subject``, a quote writes
``app.bsky.feed.post`` with ``app.bsky.embed.record``, ``dry-run`` makes
zero network calls and reads no credentials, and ``verify`` rejects a
repost pointing elsewhere or carrying altered text.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "bluesky"
HANDLE = "lab.univerlab.org"
DID = "did:plc:lab123"
TARGET_HANDLE = "alice.bsky.social"
TARGET_DID = "did:plc:target999"
TARGET_RKEY = "3ktarget01"
TARGET_URI = f"at://{TARGET_DID}/app.bsky.feed.post/{TARGET_RKEY}"
TARGET_URL = f"https://bsky.app/profile/{TARGET_HANDLE}/post/{TARGET_RKEY}"
TARGET_CID = "bafyreitargetcid"
PDS = "https://pds.univerlab.org"
TARGET_PDS = "https://pds.target.example"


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
    if "bluesky_runner" in sys.modules:
        return sys.modules["bluesky_runner"]
    spec = importlib.util.spec_from_file_location("bluesky_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["bluesky_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()
REPOST = RUNNER.repost
XRPC = RUNNER.xrpc_client


class FakeNet:
    """Offline stand-in for AT Protocol session, PLC, handle and repo calls."""

    def __init__(self) -> None:
        self.records: dict[tuple[str, str, str], dict[str, Any]] = {
            (TARGET_DID, XRPC.POST_COLLECTION, TARGET_RKEY): {
                "uri": TARGET_URI,
                "cid": TARGET_CID,
                "value": {"$type": XRPC.POST_COLLECTION, "text": "Original post"},
            }
        }
        self.created: list[tuple[str, dict[str, Any]]] = []
        self.session_calls = 0
        self.resolve_calls: list[str] = []
        self.counter = 0

    def create_session(self, handle: str, password: str) -> dict[str, Any]:
        self.session_calls += 1
        assert handle == HANDLE
        assert password == "hunter2"
        return {"did": DID, "handle": handle, "accessJwt": "jwt", "refreshJwt": "refresh"}

    def pds_for(self, did: str) -> str:
        if did == DID:
            return PDS
        if did == TARGET_DID:
            return TARGET_PDS
        raise XRPC.XrpcError("plc.directory", 404, f"unknown did {did}")

    def resolve_handle(self, handle: str) -> str:
        self.resolve_calls.append(handle)
        if handle == TARGET_HANDLE:
            return TARGET_DID
        if handle == HANDLE:
            return DID
        raise XRPC.XrpcError("com.atproto.identity.resolveHandle", 400, "InvalidHandle")

    def create_record(
        self,
        host: str,
        token: str,
        did: str,
        record: dict[str, Any],
        collection: str = XRPC.POST_COLLECTION,
    ) -> dict[str, str]:
        assert host == PDS and token == "jwt" and did == DID
        self.counter += 1
        rkey = f"3krepost{self.counter:02d}"
        uri = f"at://{did}/{collection}/{rkey}"
        cid = f"bafyreib{self.counter}"
        self.created.append((collection, record))
        self.records[(did, collection, rkey)] = {"uri": uri, "cid": cid, "value": record}
        return {"uri": uri, "cid": cid}

    def get_record(self, host: str, did: str, collection: str, rkey: str) -> dict[str, Any]:
        expected_host = PDS if did == DID else TARGET_PDS
        assert host == expected_host
        key = (did, collection, rkey)
        if key not in self.records:
            raise XRPC.XrpcError("com.atproto.repo.getRecord", 400, "RecordNotFound")
        return self.records[key]


@pytest.fixture()
def net(monkeypatch: pytest.MonkeyPatch) -> FakeNet:
    fake = FakeNet()
    monkeypatch.setenv("FACET_SECRET_HANDLE", HANDLE)
    monkeypatch.setenv("FACET_SECRET_APP_PASSWORD", "hunter2")
    monkeypatch.setattr(XRPC, "create_session", fake.create_session)
    monkeypatch.setattr(XRPC, "pds_for", fake.pds_for)
    monkeypatch.setattr(XRPC, "resolve_handle", fake.resolve_handle)
    monkeypatch.setattr(XRPC, "create_record", fake.create_record)
    monkeypatch.setattr(XRPC, "get_record", fake.get_record)
    return fake


def _request(verb: str, data: dict[str, Any]) -> Any:
    return STUB.Request({"verb": verb, "capability": REPOST.CAPABILITY, **data})


def _forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("dry-run must not call the network")

    for name in ("create_session", "pds_for", "resolve_handle", "create_record", "get_record"):
        monkeypatch.setattr(XRPC, name, boom)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (TARGET_URI, TARGET_URI),
        (f"  {TARGET_URI}  ", TARGET_URI),
        (TARGET_URL, TARGET_URL),
        (f"https://bsky.app/profile/Alice.Bsky.Social/post/{TARGET_RKEY}/", TARGET_URL),
        (f"bsky.app/profile/{TARGET_HANDLE}/post/{TARGET_RKEY}", TARGET_URL),
        (f"https://www.bsky.app/profile/{TARGET_HANDLE}/post/{TARGET_RKEY}/", TARGET_URL),
        (f"https://bsky.app/profile/{TARGET_DID}/post/{TARGET_RKEY}", TARGET_URI),
        (
            f"https://bsky.app/profile/did:web:example.org/post/{TARGET_RKEY}",
            f"at://did:web:example.org/app.bsky.feed.post/{TARGET_RKEY}",
        ),
    ],
)
def test_parse_target_accepts_at_uri_and_bsky_urls(raw: str, expected: str) -> None:
    assert REPOST.parse_target(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        None,
        123,
        "",
        "   ",
        "at://alice.bsky.social/app.bsky.feed.post/3kabc",
        "at://did:plc:abc/app.bsky.feed.like/3kabc",
        "at://did:plc:abc/app.bsky.feed.post/",
        "https://bsky.app/profile/notahandle/post/3kabc",
        "https://bsky.app/profile/did:bad/post/3kabc",
        "https://bsky.app/profile/alice.bsky.social/post/3kabc?ref=1",
        "https://x.com/alice/status/123456",
    ],
)
def test_parse_target_rejects_bad_inputs(raw: Any) -> None:
    with pytest.raises(ValueError):
        REPOST.parse_target(raw)


def test_parse_comment_treats_none_as_plain_and_rejects_blank() -> None:
    assert REPOST.parse_comment(None) is None
    assert REPOST.parse_comment("Buen apunte.") == "Buen apunte."
    for bad in ("", "   ", "\n\t", 42, ["text"]):
        with pytest.raises(ValueError):
            REPOST.parse_comment(bad)


def test_dry_run_needs_no_creds_and_makes_no_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FACET_SECRET_HANDLE", raising=False)
    monkeypatch.delenv("FACET_SECRET_APP_PASSWORD", raising=False)
    _forbid_network(monkeypatch)
    req = _request("dry-run", {"inputs": {"target": TARGET_URL}})
    result = RUNNER.runner._verbs["dry-run"](req)
    assert result["posts"] == [
        {
            "text": f"Repost of {TARGET_URL}",
            "account": "(not set)",
            "media": [],
            "warnings": [],
            "cost": None,
        }
    ]
    joined = "\n".join(result["warnings"])
    assert "handle" in joined
    assert "app-password" in joined
    assert "no network call" in joined


def test_dry_run_warns_when_quote_exceeds_grapheme_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FACET_SECRET_HANDLE", raising=False)
    monkeypatch.delenv("FACET_SECRET_APP_PASSWORD", raising=False)
    _forbid_network(monkeypatch)
    exact = "a" * 300
    ok_result = RUNNER.runner._verbs["dry-run"](
        _request("dry-run", {"inputs": {"target": TARGET_URI, "comment": exact}})
    )
    assert ok_result["posts"][0]["warnings"] == []
    assert ok_result["posts"][0]["text"] == exact
    long_comment = "a" * 301
    warn_result = RUNNER.runner._verbs["dry-run"](
        _request("dry-run", {"inputs": {"target": TARGET_URI, "comment": long_comment}})
    )
    assert warn_result["posts"][0]["warnings"] == [
        "the comment is 301 graphemes, over the 300 limit"
    ]
    assert warn_result["posts"][0]["account"] == "(not set)"
    assert warn_result["posts"][0]["cost"] is None


def test_run_plain_repost_writes_repost_record_with_subject(net: FakeNet) -> None:
    req = _request("run", {"inputs": {"target": TARGET_URL}})
    result = RUNNER.runner._verbs["run"](req)
    assert set(result) == {"tool", "post"}
    assert result["tool"] == {"name": "Bluesky", "version": "0.2.0"}
    post = result["post"]
    assert set(post) == {"network", "account", "state", "posts", "cost"}
    assert post["network"] == "bluesky"
    assert post["account"] == HANDLE
    assert post["state"] == "published"
    assert post["cost"] is None
    expected_uri = f"at://{DID}/{XRPC.REPOST_COLLECTION}/3krepost01"
    assert post["posts"] == [
        {"id": expected_uri, "url": f"https://bsky.app/profile/{HANDLE}/post/3krepost01"}
    ]
    assert net.session_calls == 1
    assert net.resolve_calls == [TARGET_HANDLE]
    assert len(net.created) == 1
    collection, record = net.created[0]
    assert collection == XRPC.REPOST_COLLECTION
    assert record["$type"] == XRPC.REPOST_COLLECTION
    assert record["subject"] == {"uri": TARGET_URI, "cid": TARGET_CID}
    assert record["createdAt"].endswith("Z")


def test_run_quote_post_writes_post_record_with_embed_and_facets(net: FakeNet) -> None:
    comment = f"Mira esto @{HANDLE} https://univerlab.org #taller"
    req = _request("run", {"inputs": {"target": TARGET_URI, "comment": comment}})
    result = RUNNER.runner._verbs["run"](req)
    post = result["post"]
    assert set(post) == {"network", "account", "state", "posts", "cost"}
    expected_uri = f"at://{DID}/{XRPC.POST_COLLECTION}/3krepost01"
    assert post["posts"] == [
        {"id": expected_uri, "url": f"https://bsky.app/profile/{HANDLE}/post/3krepost01"}
    ]
    assert net.session_calls == 1
    assert net.resolve_calls == [HANDLE]
    collection, record = net.created[0]
    assert collection == XRPC.POST_COLLECTION
    assert record["$type"] == XRPC.POST_COLLECTION
    assert record["text"] == comment
    assert record["embed"] == {
        "$type": "app.bsky.embed.record",
        "record": {"uri": TARGET_URI, "cid": TARGET_CID},
    }
    feature_types = [
        feature["$type"] for facet in record["facets"] for feature in facet["features"]
    ]
    assert feature_types == [
        "app.bsky.richtext.facet#mention",
        "app.bsky.richtext.facet#link",
        "app.bsky.richtext.facet#tag",
    ]


def test_run_refuses_over_long_quote_before_sign_in(net: FakeNet) -> None:
    req = _request("run", {"inputs": {"target": TARGET_URI, "comment": "x" * 301}})
    with pytest.raises(ValueError, match="over the 300 limit"):
        RUNNER.runner._verbs["run"](req)
    assert net.session_calls == 0
    assert net.created == []


def test_run_reports_sign_in_and_target_lookup_errors(
    net: FakeNet, monkeypatch: pytest.MonkeyPatch
) -> None:
    req = _request(
        "run",
        {"inputs": {"target": f"https://bsky.app/profile/missing.bsky.social/post/{TARGET_RKEY}"}},
    )
    with pytest.raises(ValueError, match="target handle lookup failed"):
        RUNNER.runner._verbs["run"](req)
    assert net.created == []

    def bad_session(handle: str, password: str) -> dict[str, Any]:
        raise XRPC.XrpcError("com.atproto.server.createSession", 401, "AuthenticationRequired")

    monkeypatch.setattr(XRPC, "create_session", bad_session)
    with pytest.raises(ValueError, match="sign-in failed"):
        RUNNER.runner._verbs["run"](_request("run", {"inputs": {"target": TARGET_URI}}))


def test_verify_plain_repost_checks_subject_uri(net: FakeNet) -> None:
    run_res = RUNNER.runner._verbs["run"](_request("run", {"inputs": {"target": TARGET_URL}}))
    verify_req = _request(
        "verify",
        {"inputs": {"target": TARGET_URL}, "post": run_res["post"]},
    )
    assert RUNNER.runner._verbs["verify"](verify_req) == {"state": "published", "media": []}

    wrong_req = _request(
        "verify",
        {
            "inputs": {"target": f"at://{TARGET_DID}/app.bsky.feed.post/3kother"},
            "post": run_res["post"],
        },
    )
    with pytest.raises(ValueError, match="points elsewhere"):
        RUNNER.runner._verbs["verify"](wrong_req)


def test_verify_quote_checks_embed_uri_and_text(net: FakeNet) -> None:
    comment = "Comentario del laboratorio."
    run_res = RUNNER.runner._verbs["run"](
        _request("run", {"inputs": {"target": TARGET_URI, "comment": comment}})
    )
    ok_req = _request(
        "verify",
        {"inputs": {"target": TARGET_URI, "comment": comment}, "post": run_res["post"]},
    )
    assert RUNNER.runner._verbs["verify"](ok_req) == {"state": "published", "media": []}

    wrong_target = _request(
        "verify",
        {
            "inputs": {
                "target": f"at://{TARGET_DID}/app.bsky.feed.post/3kother",
                "comment": comment,
            },
            "post": run_res["post"],
        },
    )
    with pytest.raises(ValueError, match="points elsewhere"):
        RUNNER.runner._verbs["verify"](wrong_target)

    wrong_text = _request(
        "verify",
        {"inputs": {"target": TARGET_URI, "comment": "Otro texto"}, "post": run_res["post"]},
    )
    with pytest.raises(ValueError, match="different text"):
        RUNNER.runner._verbs["verify"](wrong_text)

    net.records[(DID, XRPC.POST_COLLECTION, "3krepost01")]["value"]["embed"] = {
        "$type": "app.bsky.embed.external",
        "record": {"uri": TARGET_URI, "cid": TARGET_CID},
    }
    with pytest.raises(ValueError, match="points elsewhere"):
        RUNNER.runner._verbs["verify"](ok_req)


def test_verify_rejects_bad_receipt_shape(net: FakeNet) -> None:
    for post in ({}, {"posts": []}, {"posts": [{"id": "a"}, {"id": "b"}]}, {"posts": [{"id": ""}]}):
        req = _request("verify", {"inputs": {"target": TARGET_URI}, "post": post})
        with pytest.raises(ValueError, match="names no repost"):
            RUNNER.runner._verbs["verify"](req)


def test_preview_writes_post_schema_for_plain_and_quote(tmp_path: Path) -> None:
    receipt_path = tmp_path / "receipt.json"
    url = f"https://bsky.app/profile/{HANDLE}/post/3krepost01"
    receipt_path.write_text(
        json.dumps(
            {
                "network": "bluesky",
                "account": HANDLE,
                "state": "published",
                "posts": [{"id": f"at://{DID}/app.bsky.feed.repost/3krepost01", "url": url}],
            }
        ),
        encoding="utf-8",
    )
    plain_req = _request(
        "preview",
        {"inputs": {"target": TARGET_URL}, "assets": [str(receipt_path)], "out_dir": str(tmp_path)},
    )
    plain_res = RUNNER.runner._verbs["preview"](plain_req)
    assert plain_res == {"assets": [{"file": "receipt.json.preview.json"}]}
    plain_data = json.loads((tmp_path / "receipt.json.preview.json").read_text(encoding="utf-8"))
    assert plain_data["preview"] == 1
    assert plain_data["kind"] == "post"
    assert plain_data["images"] == []
    assert plain_data["posts"] == [{"text": f"Repost of {TARGET_URL}", "url": url, "media": []}]

    quote_req = _request(
        "preview",
        {
            "inputs": {"target": TARGET_URL, "comment": "Buen hilo"},
            "assets": [str(receipt_path)],
            "out_dir": str(tmp_path),
        },
    )
    RUNNER.runner._verbs["preview"](quote_req)
    quote_data = json.loads((tmp_path / "receipt.json.preview.json").read_text(encoding="utf-8"))
    assert quote_data["posts"] == [{"text": "Buen hilo", "url": url, "media": []}]

    with pytest.raises(ValueError, match="needs the receipt"):
        RUNNER.runner._verbs["preview"](
            _request("preview", {"inputs": {"target": TARGET_URL}, "out_dir": str(tmp_path)})
        )


def test_xrpc_create_record_uses_collection_argument(monkeypatch: pytest.MonkeyPatch) -> None:
    sent_payloads: list[dict[str, Any]] = []

    class _FakeResp(io.BytesIO):
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

    def fake_urlopen(request: Any, timeout: float = 30.0) -> _FakeResp:
        sent_payloads.append(json.loads(request.data.decode("utf-8")))
        return _FakeResp(json.dumps({"uri": TARGET_URI, "cid": TARGET_CID}).encode("utf-8"))

    monkeypatch.setattr(XRPC.urllib.request, "urlopen", fake_urlopen)
    XRPC.create_record(PDS, "jwt", DID, {"$type": XRPC.POST_COLLECTION, "text": "hi"})
    XRPC.create_record(
        PDS,
        "jwt",
        DID,
        {"$type": XRPC.REPOST_COLLECTION},
        collection=XRPC.REPOST_COLLECTION,
    )
    assert [payload["collection"] for payload in sent_payloads] == [
        XRPC.POST_COLLECTION,
        XRPC.REPOST_COLLECTION,
    ]
