"""Stock proxies: lightweight edit files with the license ficha intact.

The stub HTTP layer returns canned file bytes, so these tests pin the
proxy run — the ``.proxy`` file, the ficha with provider, remote id, page
URL, capability, heavy URL and the intact licence — the fail-closed
commercial refusal, and the selector pinning (720p video, sample image),
without touching the network.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "stock"

PROXY_BYTES = b"fake lightweight proxy bytes"
PROXY_URL = "https://videos.pexels.com/video-files/3129671/3129671-sd.mp4"
HEAVY_URL = "https://videos.pexels.com/video-files/3129671/3129671-hd.mp4"
PAGE_URL = "https://www.pexels.com/video/3129671/"
FOREIGN_URL = "https://example.com/proxy.mp4"


def _mp4(link: str, width: int) -> dict[str, Any]:
    return {"link": link, "width": width, "height": width // 2, "file_type": "video/mp4"}


#: The runner SDK as a file, so the runner imports it without any test
#: touching sys.modules by hand: everything the loader borrows is restored.
STUB_SDK = '''"""The stock tests' file-backed facet_runner_sdk stub."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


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
        return cls(json.loads(Path(path).read_text()))


class Runner:
    def __init__(self) -> None:
        self._verbs: dict[str, Any] = {}

    def verb(self, name):  # type: ignore[no-untyped-def]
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
        raise KeyError(f"secret {name} is not set ({variable} is missing)") from None
'''

#: Modules the runner import may leave behind; the fixture removes them so
#: later test files import their own stubs instead of this file's.
BORROWED_MODULES = ("facet_runner_sdk", "stock_runner", "stock_client")


def _load_runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """The stock runner in-process, borrowing nothing from the suite."""
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir(exist_ok=True)
    stub_file = stub_dir / "facet_runner_sdk.py"
    stub_file.write_text(STUB_SDK, encoding="utf-8")
    monkeypatch.syspath_prepend(str(stub_dir))
    saved = dict.fromkeys(BORROWED_MODULES)
    for name in BORROWED_MODULES:
        saved[name] = sys.modules.get(name)
    before_path = list(sys.path)
    try:
        sdk_spec = importlib.util.spec_from_file_location("facet_runner_sdk", stub_file)
        assert sdk_spec is not None and sdk_spec.loader is not None
        sdk_module = importlib.util.module_from_spec(sdk_spec)
        sys.modules["facet_runner_sdk"] = sdk_module
        sdk_spec.loader.exec_module(sdk_module)
        spec = importlib.util.spec_from_file_location("stock_runner", PACKAGE / "runner.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        with contextlib.suppress(SystemExit):
            spec.loader.exec_module(module)
    finally:
        sys.path[:] = before_path
        for name, saved_module in saved.items():
            if saved_module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved_module
    return module


def _proxy_request(tmp_path: Path, **inputs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "provider": "pexels",
        "remote-id": "3129671",
        "url": PROXY_URL,
        "heavy-url": HEAVY_URL,
        "accepted-by": "jheison",
    }
    base.update(inputs)
    return {
        "verb": "run",
        "capability": "stock.proxy",
        "depth": "quick",
        "inputs": base,
        "out_dir": str(tmp_path),
        "piece_dir": str(tmp_path),
        "assets": [],
        "sources": [],
        "post": {},
    }


@pytest.fixture()
def runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.setenv("FACET_SECRET_PEXELS_API_KEY", "pexels-test-key")
    monkeypatch.setenv("FACET_SECRET_PIXABAY_API_KEY", "pixabay-test-key")
    module = _load_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module.stock_client, "_http_get", lambda url, headers: PROXY_BYTES)
    return module


def test_proxy_run_writes_the_proxy_file_and_its_intact_ficha(runner: Any, tmp_path: Path) -> None:
    request = _proxy_request(tmp_path, **{"page-url": PAGE_URL})
    result = runner.runner._verbs["run"](runner.Request(request))
    asset = tmp_path / "3129671-sd.proxy.mp4"
    assert asset.read_bytes() == PROXY_BYTES
    assert result["assets"] == [{"file": "3129671-sd.proxy.mp4"}]
    record = json.loads((tmp_path / result["record"]).read_text(encoding="utf-8"))
    assert record["sha256"] == hashlib.sha256(PROXY_BYTES).hexdigest()
    assert result["sha256"] == record["sha256"]
    assert record["provenance"] == {
        "provider": "pexels",
        "remote_id": "3129671",
        "page_url": PAGE_URL,
        "capability": "stock.proxy",
        "heavy_url": HEAVY_URL,
    }
    assert record["proxy"] is True
    assert record["license"] == {
        "spdx": "LicenseRef-Pexels-License",
        "commercial_use": True,
        "redistribution": True,
        "modification": True,
        "accepted_by": "jheison",
    }
    assert result["license"]["spdx"] == "LicenseRef-Pexels-License"


def test_proxy_run_without_heavy_url_records_it_empty(runner: Any, tmp_path: Path) -> None:
    request = _proxy_request(tmp_path)
    del request["inputs"]["heavy-url"]
    result = runner.runner._verbs["run"](runner.Request(request))
    record = json.loads((tmp_path / result["record"]).read_text(encoding="utf-8"))
    assert record["provenance"]["heavy_url"] == ""


def test_commercial_proxy_refuses_bytes_no_provider_covers(runner: Any, tmp_path: Path) -> None:
    request = _proxy_request(tmp_path, url=FOREIGN_URL, commercial=True)
    with pytest.raises(ValueError, match="LicenseRef-Stock-Unknown-License"):
        runner.runner._verbs["run"](runner.Request(request))
    assert [path for path in tmp_path.iterdir() if path.is_file()] == []


def test_proxy_run_needs_acceptance_and_a_known_provider(runner: Any, tmp_path: Path) -> None:
    request = _proxy_request(tmp_path)
    del request["inputs"]["accepted-by"]
    with pytest.raises(ValueError, match="accepted-by"):
        runner.runner._verbs["run"](runner.Request(request))
    request = _proxy_request(tmp_path, provider="other")
    with pytest.raises(ValueError, match="provider"):
        runner.runner._verbs["run"](runner.Request(request))


def test_proxy_verify_rechecks_the_record_against_the_bytes(runner: Any, tmp_path: Path) -> None:
    result = runner.runner._verbs["run"](runner.Request(_proxy_request(tmp_path)))
    asset = tmp_path / result["assets"][0]["file"]
    request = _proxy_request(tmp_path)
    request["verb"] = "verify"
    request["assets"] = [str(asset)]
    checks = runner.runner._verbs["verify"](runner.Request(request))["checks"]
    assert len(checks) == 1 and checks[0]["ok"] is True
    asset.write_bytes(b"tampered bytes")
    checks = runner.runner._verbs["verify"](runner.Request(request))["checks"]
    assert checks[0]["ok"] is False
    assert "sha256" in checks[0]["detail"]


def test_proxy_dry_run_names_the_plan_and_the_missing_key(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = _proxy_request(tmp_path)
    request["verb"] = "dry-run"
    result = runner.runner._verbs["dry-run"](runner.Request(request))
    assert "proxy" in result["posts"][0]["text"]
    assert "3129671" in result["posts"][0]["text"]
    assert result["warnings"] == []
    monkeypatch.delenv("FACET_SECRET_PEXELS_API_KEY", raising=False)
    result = runner.runner._verbs["dry-run"](runner.Request(request))
    assert result["warnings"] == [
        "secret pexels-api-key is not set; run facet secret set stock pexels-api-key"
    ]


def test_unknown_capability_is_still_refused(runner: Any, tmp_path: Path) -> None:
    request = _proxy_request(tmp_path)
    request["capability"] = "stock.remix"
    with pytest.raises(ValueError, match="unknown capability"):
        runner.runner._verbs["run"](runner.Request(request))


def test_proxy_prefers_720p_and_leaves_the_heavy_selector(runner: Any) -> None:
    client = runner.stock_client
    files = [
        _mp4("https://videos.pexels.com/video-files/1/1-uhd.mp4", 3840),
        _mp4("https://videos.pexels.com/video-files/1/1-hd.mp4", 1920),
        _mp4("https://videos.pexels.com/video-files/1/1-sd.mp4", 960),
    ]
    assert client._proxy_pexels_file(files)["link"].endswith("1-sd.mp4")
    assert client._best_pexels_file(files)["link"].endswith("1-uhd.mp4")


def test_proxy_falls_back_to_the_smallest_when_everything_is_heavy(
    runner: Any,
) -> None:
    client = runner.stock_client
    files = [
        _mp4("https://videos.pexels.com/video-files/1/1-uhd.mp4", 3840),
        _mp4("https://videos.pexels.com/video-files/1/1-hd.mp4", 1920),
    ]
    assert client._proxy_pexels_file(files)["link"].endswith("1-hd.mp4")


def test_proxy_pixabay_prefers_medium_then_smaller(runner: Any) -> None:
    client = runner.stock_client
    videos = {
        "large": {"url": "https://cdn.pixabay.com/video/l.mp4"},
        "medium": {"url": "https://cdn.pixabay.com/video/m.mp4"},
        "small": {"url": "https://cdn.pixabay.com/video/s.mp4"},
    }
    assert client._proxy_pixabay_rendition(videos)["url"].endswith("/m.mp4")
    assert client._best_pixabay_rendition(videos)["url"].endswith("/l.mp4")
    assert client._proxy_pixabay_rendition({"large": videos["large"]})["url"].endswith("/l.mp4")
    assert client._proxy_pixabay_rendition({}) == {}


def test_proxy_image_uses_the_sample(runner: Any) -> None:
    client = runner.stock_client
    pexels = {
        "src": {
            "original": "https://images.pexels.com/photos/1/o.jpeg",
            "medium": "https://images.pexels.com/photos/1/m.jpeg",
            "small": "https://images.pexels.com/photos/1/s.jpeg",
        }
    }
    assert client._proxy_image_url(pexels) == "https://images.pexels.com/photos/1/m.jpeg"
    pixabay = {
        "largeImageURL": "https://cdn.pixabay.com/photo/l.jpg",
        "webformatURL": "https://cdn.pixabay.com/photo/w.jpg",
        "previewURL": "https://cdn.pixabay.com/photo/p.jpg",
    }
    assert client._proxy_image_url(pixabay) == "https://cdn.pixabay.com/photo/p.jpg"
    assert client._proxy_image_url({}) == ""


def test_proxy_url_for_prefers_the_proxy_then_the_heavy(runner: Any) -> None:
    client = runner.stock_client
    assert client.proxy_url_for({"proxy_url": PROXY_URL, "file_url": HEAVY_URL}) == PROXY_URL
    assert client.proxy_url_for({"file_url": HEAVY_URL}) == HEAVY_URL
    assert client.proxy_url_for({}) == ""


def test_search_hits_carry_both_urls(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake(url: str, headers: dict[str, str]) -> bytes:
        payload = {
            "videos": [
                {
                    "id": 3129671,
                    "width": 1920,
                    "height": 1080,
                    "duration": 12,
                    "url": PAGE_URL,
                    "video_files": [
                        _mp4(HEAVY_URL, 1920),
                        _mp4(PROXY_URL, 960),
                    ],
                }
            ]
        }
        if "pixabay" in url:
            return json.dumps({"hits": []}).encode("utf-8")
        return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(runner.stock_client, "_http_get", fake)
    request = _proxy_request(tmp_path)
    request["capability"] = "stock.search"
    request["inputs"] = {"query": "harbour"}
    result = runner.runner._verbs["run"](runner.Request(request))
    (hit,) = [entry for entry in result["results"] if entry["provider"] == "pexels"]
    assert hit["file_url"] == HEAVY_URL
    assert hit["proxy_url"] == PROXY_URL
