"""The x repost: target parsing, dry run, send, read-back and preview, offline.

The network is replaced, never touched: these tests run the runner
in-process against a stub ``facet_runner_sdk`` and a fake ``x_client``
whose calls are recorded, so the account read before the send, the 401
retry, the plain repost, the quote, the fallback lookup and the
read-back reference check are the runner's own answers. A test that
still passed with the repost removed would be sent back.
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
PACKAGE = ROOT / "packages" / "x"
HANDLE = "lab"
USER_ID = "123456"
TARGET = "1900000000000000042"
SECRETS = ("CLIENT_ID", "CLIENT_SECRET", "ACCESS_TOKEN", "REFRESH_TOKEN")
#: One attempt before the 401 plus the single retry the runner allows.
TRY_AND_RETRY = 2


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
        stub.announced.append(url)  # type: ignore[attr-defined]

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    stub.renew_secret = renew_secret  # type: ignore[attr-defined]
    stub.renewals = []  # type: ignore[attr-defined]
    stub.announce_url = announce_url  # type: ignore[attr-defined]
    stub.announced = []  # type: ignore[attr-defined]
    return stub


STUB = _stub_sdk()


def _load_runner() -> Any:
    sys.modules["facet_runner_sdk"] = STUB
    for name in ("x_runner", "x_client", "repost"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location("x_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["x_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()
REPOST = sys.modules["repost"]


class FakeNet:
    """The whole network: auth, the account, reposts, quotes and reads."""

    def __init__(self) -> None:
        self.posts: dict[str, dict[str, Any]] = {}
        self.timeline: list[str] = []
        self.counter = 0
        self.reads = 0
        self.fields_seen: list[str] = []
        self.refreshes = 0
        self.rotate = True
        self.empty_repost_id = False
        self.refresh_error: Exception | None = None
        self.create_error: Exception | None = None

    def refresh_tokens(self, client_id: str, client_secret: str, refresh_token: str) -> Any:
        self.refreshes += 1
        assert (client_id, client_secret) == ("s3cr3t", "s3cr3t")
        if self.refresh_error is not None:
            raise self.refresh_error
        tokens_cls = RUNNER.x_client.Tokens
        return tokens_cls(
            access_token="fresh-access",
            refresh_token="fresh-refresh" if self.rotate else None,
        )

    def whoami(self) -> dict[str, Any]:
        return {"id": USER_ID, "name": "Laboratorio", "username": HANDLE}

    def create_post(self, text: str, quote_tweet_id: str | None = None) -> dict[str, str]:
        if self.create_error is not None:
            raise self.create_error
        self.counter += 1
        post_id = f"90000000000000000{self.counter:02d}"
        refs = [{"type": "quoted", "id": quote_tweet_id}] if quote_tweet_id else []
        self.posts[post_id] = {"id": post_id, "text": text, "referenced_tweets": refs}
        return {"id": post_id, "text": text}

    def create_repost(self, user_id: str, tweet_id: str) -> dict[str, Any]:
        assert user_id == USER_ID
        if self.create_error is not None:
            raise self.create_error
        post_id = "" if self.empty_repost_id else f"91000000000000000{self.counter:02d}"
        self.counter += 1
        if post_id:
            self.posts[post_id] = {
                "id": post_id,
                "text": "",
                "referenced_tweets": [{"type": "retweeted", "id": tweet_id}],
            }
            self.timeline.append(post_id)
        return {"id": post_id, "retweeted": True}

    def find_repost(self, user_id: str, tweet_id: str) -> str:
        assert user_id == USER_ID
        for post_id in self.timeline:
            refs = self.posts[post_id].get("referenced_tweets")
            if any(
                isinstance(ref, dict)
                and ref.get("type") == "retweeted"
                and ref.get("id") == tweet_id
                for ref in (refs if isinstance(refs, list) else [])
            ):
                return post_id
        raise RUNNER.x_client.XError(
            f"GET /2/users/{user_id}/tweets", 404, "the repost is not in the last posts"
        )

    def get_posts(self, ids: list[str], fields: str = "") -> list[dict[str, Any]]:
        self.reads += 1
        self.fields_seen.append(fields)
        found = []
        for post_id in ids:
            if post_id not in self.posts:
                raise RUNNER.x_client.XError("GET /2/tweets", 404, "not found")
            found.append(self.posts[post_id])
        return found


@pytest.fixture()
def net(monkeypatch: pytest.MonkeyPatch) -> FakeNet:
    fake = FakeNet()
    for name in SECRETS:
        monkeypatch.setenv(f"FACET_SECRET_{name}", "s3cr3t")
    monkeypatch.setattr(RUNNER, "_REFRESH_CACHE", {})
    STUB.renewals.clear()
    monkeypatch.setattr(RUNNER.x_client, "refresh_tokens", fake.refresh_tokens)
    monkeypatch.setattr(RUNNER.x_client, "whoami", lambda token: fake.whoami())
    monkeypatch.setattr(
        RUNNER.x_client,
        "create_post",
        lambda token, text, **kwargs: fake.create_post(
            text, quote_tweet_id=kwargs.get("quote_tweet_id")
        ),
    )
    monkeypatch.setattr(
        RUNNER.x_client,
        "create_repost",
        lambda token, user_id, tweet_id: fake.create_repost(user_id, tweet_id),
    )
    monkeypatch.setattr(
        RUNNER.x_client,
        "find_repost",
        lambda token, user_id, tweet_id: fake.find_repost(user_id, tweet_id),
    )
    monkeypatch.setattr(
        RUNNER.x_client,
        "get_posts",
        lambda token, ids, **kwargs: fake.get_posts(ids, kwargs.get("fields", "")),
    )
    return fake


def _request(verb: str, tmp_path: Path, data: dict[str, Any]) -> Any:
    return STUB.Request({"verb": verb, "capability": "x.repost", **data})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (TARGET, TARGET),
        (f"https://x.com/univerlab/status/{TARGET}", TARGET),
        (f"http://x.com/univerlab/status/{TARGET}/", TARGET),
        (f"https://www.x.com/i/status/{TARGET}", TARGET),
        (f"https://mobile.x.com/i/web/status/{TARGET}", TARGET),
        (f"https://twitter.com/univerlab/status/{TARGET}", TARGET),
        (f"https://www.twitter.com/i/status/{TARGET}/", TARGET),
    ],
)
def test_parse_target_accepts_ids_and_post_urls(raw: str, expected: str) -> None:
    assert REPOST.parse_target(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not a target",
        "https://x.com/univerlab",
        "https://example.com/univerlab/status/123",
        "ftp://x.com/univerlab/status/123",
        "x.com/univerlab/status/123",
        123,
        None,
    ],
)
def test_parse_target_refuses_anything_else(raw: Any) -> None:
    with pytest.raises(ValueError, match="target"):
        REPOST.parse_target(raw)


def test_parse_comment_tells_a_plain_repost_from_a_quote() -> None:
    assert REPOST.parse_comment(None) is None
    assert REPOST.parse_comment("Mira esto.") == "Mira esto."


@pytest.mark.parametrize("value", ["", "   ", 12, ["x"]])
def test_parse_comment_refuses_blank_and_non_text(value: Any) -> None:
    with pytest.raises(ValueError, match="comment"):
        REPOST.parse_comment(value)


def test_dry_run_plain_resolves_the_target_and_prices_the_send(
    tmp_path: Path, net: FakeNet, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in SECRETS:
        monkeypatch.delenv(f"FACET_SECRET_{name}", raising=False)
    result = RUNNER.runner._verbs["dry-run"](
        _request("dry-run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    )
    assert net.refreshes == 0
    assert [post["text"] for post in result["posts"]] == [f"Repost of {TARGET}"]
    assert all(post["account"] == "@not-read" for post in result["posts"])
    assert result["posts"][0]["media"] == []
    assert result["posts"][0]["cost"] == {"amount": 0.015, "currency": "USD"}
    flat = " ".join(result["warnings"])
    assert "repost: $0.015" in flat
    assert "read-back: $0.005" in flat
    assert "account read: $0.010" in flat
    assert "total: $0.030" in flat
    assert "2026-11-17" in flat
    assert "up to 5 recent posts" in flat
    for name in ("client-id", "client-secret", "access-token", "refresh-token"):
        assert f"secret {name} is not set" in flat
    assert "no network call" in flat


def test_dry_run_quote_with_a_url_costs_more(tmp_path: Path, net: FakeNet) -> None:
    result = RUNNER.runner._verbs["dry-run"](
        _request(
            "dry-run",
            tmp_path,
            {
                "inputs": {"target": TARGET, "comment": "Lee https://univerlab.org/x ya."},
                "out_dir": str(tmp_path),
            },
        )
    )
    assert net.refreshes == 0
    assert [post["text"] for post in result["posts"]] == ["Lee https://univerlab.org/x ya."]
    assert result["posts"][0]["cost"] == {"amount": 0.2, "currency": "USD"}
    flat = " ".join(result["warnings"])
    assert "up to 5 recent posts" not in flat
    assert "total: $0.215" in flat


def test_dry_run_warns_about_an_over_long_comment(tmp_path: Path, net: FakeNet) -> None:
    result = RUNNER.runner._verbs["dry-run"](
        _request(
            "dry-run",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": "y" * 281}, "out_dir": str(tmp_path)},
        )
    )
    assert any("281" in warning and "280" in warning for warning in result["posts"][0]["warnings"])


def test_dry_run_refuses_an_unknown_target(tmp_path: Path, net: FakeNet) -> None:
    with pytest.raises(ValueError, match="target"):
        RUNNER.runner._verbs["dry-run"](
            _request(
                "dry-run",
                tmp_path,
                {"inputs": {"target": "nowhere"}, "out_dir": str(tmp_path)},
            )
        )


def test_run_plain_reposts_and_answers_the_receipt_shape(tmp_path: Path, net: FakeNet) -> None:
    req = _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    result = RUNNER.runner._verbs["run"](req)
    assert result["tool"] == {"name": "X", "version": "0.3.0"}
    post = result["post"]
    assert post["network"] == "x"
    assert post["account"] == "@lab"
    assert post["state"] == "published"
    assert set(post) == {"network", "account", "state", "posts", "cost"}
    assert post["cost"] == {"amount": 0.03, "currency": "USD"}
    assert len(post["posts"]) == 1
    assert set(post["posts"][0]) == {"id", "url"}
    assert post["posts"][0]["url"] == f"https://x.com/i/status/{post['posts'][0]['id']}"
    assert net.refreshes == 1
    assert ("access-token", "fresh-access") in STUB.renewals


def test_run_plain_falls_back_to_the_recent_lookup(tmp_path: Path, net: FakeNet) -> None:
    net.empty_repost_id = True
    net.timeline.append("9155555555555555555")
    net.posts["9155555555555555555"] = {
        "id": "9155555555555555555",
        "text": "",
        "referenced_tweets": [{"type": "retweeted", "id": TARGET}],
    }
    req = _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    result = RUNNER.runner._verbs["run"](req)
    assert result["post"]["posts"] == [
        {"id": "9155555555555555555", "url": "https://x.com/i/status/9155555555555555555"}
    ]


def test_run_quote_posts_the_comment_with_the_quote_id(tmp_path: Path, net: FakeNet) -> None:
    req = _request(
        "run",
        tmp_path,
        {"inputs": {"target": TARGET, "comment": "Mira esto."}, "out_dir": str(tmp_path)},
    )
    result = RUNNER.runner._verbs["run"](req)
    assert result["post"]["cost"] == {"amount": 0.03, "currency": "USD"}
    assert len(result["post"]["posts"]) == 1
    stored = net.posts[result["post"]["posts"][0]["id"]]
    assert stored["text"] == "Mira esto."
    assert stored["referenced_tweets"] == [{"type": "quoted", "id": TARGET}]


def test_run_refuses_an_over_long_comment_before_anything_leaves(
    tmp_path: Path, net: FakeNet
) -> None:
    req = _request(
        "run",
        tmp_path,
        {"inputs": {"target": TARGET, "comment": "y" * 281}, "out_dir": str(tmp_path)},
    )
    with pytest.raises(ValueError, match="280"):
        RUNNER.runner._verbs["run"](req)
    assert net.counter == 0
    assert net.refreshes == 0


def test_a_401_refreshes_once_and_retries_once(
    tmp_path: Path, net: FakeNet, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"count": 0}
    real_whoami = net.whoami

    def flaky() -> dict[str, Any]:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RUNNER.x_client.XError("GET /2/users/me", 401, "expired")
        return real_whoami()

    monkeypatch.setattr(RUNNER.x_client, "whoami", lambda token: flaky())
    req = _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    result = RUNNER.runner._verbs["run"](req)
    assert result["post"]["account"] == "@lab"
    assert net.refreshes == TRY_AND_RETRY


def test_run_spends_no_refresh_when_the_send_is_refused(tmp_path: Path, net: FakeNet) -> None:
    net.create_error = RUNNER.x_client.XError("POST /2/users/123456/retweets", 403, "no")
    req = _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    with pytest.raises(ValueError, match="X refused"):
        RUNNER.runner._verbs["run"](req)
    assert net.refreshes == 1


def test_verify_reads_back_a_plain_repost_pointing_at_the_target(
    tmp_path: Path, net: FakeNet
) -> None:
    sent = RUNNER.runner._verbs["run"](
        _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    )["post"]
    measured = RUNNER.runner._verbs["verify"](
        _request(
            "verify",
            tmp_path,
            {"inputs": {"target": TARGET}, "post": sent, "sources": []},
        )
    )
    assert measured == {"state": "published", "media": []}
    assert net.fields_seen and all("referenced_tweets" in fields for fields in net.fields_seen)


def test_verify_reads_back_a_quote_with_matching_text(tmp_path: Path, net: FakeNet) -> None:
    sent = RUNNER.runner._verbs["run"](
        _request(
            "run",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": "Mira esto."}, "out_dir": str(tmp_path)},
        )
    )["post"]
    measured = RUNNER.runner._verbs["verify"](
        _request(
            "verify",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": "Mira esto."}, "post": sent, "sources": []},
        )
    )
    assert measured == {"state": "published", "media": []}


def test_verify_raises_when_the_repost_points_elsewhere(tmp_path: Path, net: FakeNet) -> None:
    sent = RUNNER.runner._verbs["run"](
        _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    )["post"]
    net.posts[sent["posts"][0]["id"]]["referenced_tweets"] = [
        {"type": "retweeted", "id": "1111111111111111111"}
    ]
    with pytest.raises(ValueError, match="points elsewhere"):
        RUNNER.runner._verbs["verify"](
            _request(
                "verify",
                tmp_path,
                {"inputs": {"target": TARGET}, "post": sent, "sources": []},
            )
        )


def test_verify_raises_when_the_quote_holds_different_text(tmp_path: Path, net: FakeNet) -> None:
    sent = RUNNER.runner._verbs["run"](
        _request(
            "run",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": "Mira esto."}, "out_dir": str(tmp_path)},
        )
    )["post"]
    net.posts[sent["posts"][0]["id"]]["text"] = "Otro texto."
    with pytest.raises(ValueError, match="different text"):
        RUNNER.runner._verbs["verify"](
            _request(
                "verify",
                tmp_path,
                {
                    "inputs": {"target": TARGET, "comment": "Mira esto."},
                    "post": sent,
                    "sources": [],
                },
            )
        )


def test_verify_raises_when_the_receipt_names_no_single_repost(
    tmp_path: Path, net: FakeNet
) -> None:
    for post in ({"posts": []}, {"posts": [{}, {}]}, {"posts": [{"id": ""}]}):
        with pytest.raises(ValueError, match="no repost"):
            RUNNER.runner._verbs["verify"](
                _request(
                    "verify",
                    tmp_path,
                    {"inputs": {"target": TARGET}, "post": post, "sources": []},
                )
            )


def test_verify_raises_when_the_reference_type_or_list_is_wrong(
    tmp_path: Path, net: FakeNet
) -> None:
    plain = RUNNER.runner._verbs["run"](
        _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    )["post"]
    net.posts[plain["posts"][0]["id"]]["referenced_tweets"] = [{"type": "quoted", "id": TARGET}]
    with pytest.raises(ValueError, match="points elsewhere"):
        RUNNER.runner._verbs["verify"](
            _request("verify", tmp_path, {"inputs": {"target": TARGET}, "post": plain})
        )
    net.posts[plain["posts"][0]["id"]].pop("referenced_tweets")
    with pytest.raises(ValueError, match="points elsewhere"):
        RUNNER.runner._verbs["verify"](
            _request("verify", tmp_path, {"inputs": {"target": TARGET}, "post": plain})
        )
    quote = RUNNER.runner._verbs["run"](
        _request(
            "run",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": "Mira esto."}, "out_dir": str(tmp_path)},
        )
    )["post"]
    net.posts[quote["posts"][0]["id"]]["referenced_tweets"] = [{"type": "retweeted", "id": TARGET}]
    with pytest.raises(ValueError, match="points elsewhere"):
        RUNNER.runner._verbs["verify"](
            _request(
                "verify",
                tmp_path,
                {"inputs": {"target": TARGET, "comment": "Mira esto."}, "post": quote},
            )
        )


def test_verify_accepts_a_quote_whose_url_was_rewritten_by_x(tmp_path: Path, net: FakeNet) -> None:
    comment = "Lee https://univerlab.org/x ya."
    sent = RUNNER.runner._verbs["run"](
        _request(
            "run",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": comment}, "out_dir": str(tmp_path)},
        )
    )["post"]
    net.posts[sent["posts"][0]["id"]]["text"] = "Lee https://t.co/abc123 ya."
    measured = RUNNER.runner._verbs["verify"](
        _request(
            "verify",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": comment}, "post": sent},
        )
    )
    assert measured == {"state": "published", "media": []}


def test_run_resolves_a_url_target_before_calling_x(tmp_path: Path, net: FakeNet) -> None:
    url = f"https://x.com/univerlab/status/{TARGET}"
    dry = RUNNER.runner._verbs["dry-run"](
        _request("dry-run", tmp_path, {"inputs": {"target": url}, "out_dir": str(tmp_path)})
    )
    assert dry["posts"][0]["text"] == f"Repost of {TARGET}"
    sent = RUNNER.runner._verbs["run"](
        _request("run", tmp_path, {"inputs": {"target": url}, "out_dir": str(tmp_path)})
    )["post"]
    assert net.posts[sent["posts"][0]["id"]]["referenced_tweets"] == [
        {"type": "retweeted", "id": TARGET}
    ]


def test_verify_raises_when_the_network_holds_no_post(tmp_path: Path, net: FakeNet) -> None:
    with pytest.raises(ValueError, match="read-back failed"):
        RUNNER.runner._verbs["verify"](
            _request(
                "verify",
                tmp_path,
                {
                    "inputs": {"target": TARGET},
                    "post": {
                        "posts": [
                            {
                                "id": "1999999999999999999",
                                "url": "https://x.com/i/status/1",
                            }
                        ]
                    },
                    "sources": [],
                },
            )
        )


def test_preview_writes_the_post_schema_beside_the_receipt(tmp_path: Path, net: FakeNet) -> None:
    sent = RUNNER.runner._verbs["run"](
        _request(
            "run",
            tmp_path,
            {"inputs": {"target": TARGET, "comment": "Mira esto."}, "out_dir": str(tmp_path)},
        )
    )["post"]
    receipt = tmp_path / "repost.post.json"
    receipt.write_text(json.dumps(sent))
    result = RUNNER.runner._verbs["preview"](
        _request(
            "preview",
            tmp_path,
            {
                "inputs": {"target": TARGET, "comment": "Mira esto."},
                "out_dir": str(tmp_path),
                "assets": [str(receipt)],
            },
        )
    )
    assert result == {"assets": [{"file": "repost.post.json.preview.json"}]}
    data = json.loads((tmp_path / "repost.post.json.preview.json").read_text())
    assert data["preview"] == 1
    assert data["kind"] == "post"
    assert data["images"] == []
    assert data["posts"] == [{"text": "Mira esto.", "url": sent["posts"][0]["url"], "media": []}]


def test_preview_names_the_target_for_a_plain_repost(tmp_path: Path, net: FakeNet) -> None:
    sent = RUNNER.runner._verbs["run"](
        _request("run", tmp_path, {"inputs": {"target": TARGET}, "out_dir": str(tmp_path)})
    )["post"]
    receipt = tmp_path / "repost.post.json"
    receipt.write_text(json.dumps(sent))
    RUNNER.runner._verbs["preview"](
        _request(
            "preview",
            tmp_path,
            {
                "inputs": {"target": TARGET},
                "out_dir": str(tmp_path),
                "assets": [str(receipt)],
            },
        )
    )
    data = json.loads((tmp_path / "repost.post.json.preview.json").read_text())
    assert data["posts"] == [
        {"text": f"Repost of {TARGET}", "url": sent["posts"][0]["url"], "media": []}
    ]


def test_preview_refuses_a_receipt_with_an_empty_url(tmp_path: Path, net: FakeNet) -> None:
    receipt = tmp_path / "repost.post.json"
    receipt.write_text(json.dumps({"posts": [{"id": "1", "url": ""}]}))
    with pytest.raises(ValueError, match="another repost"):
        RUNNER.runner._verbs["preview"](
            _request(
                "preview",
                tmp_path,
                {
                    "inputs": {"target": TARGET},
                    "out_dir": str(tmp_path),
                    "assets": [str(receipt)],
                },
            )
        )
