"""Stock search with the providers replaced by synthetic catalogues.

The stub HTTP layer answers Pexels photo/video JSON and Pixabay
image/video JSON, so these tests pin the merged hit shape — provider, id,
page and file URLs, dimensions or duration, and licence — without touching
the network.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "stock"

PEXELS_PHOTO = {
    "id": 123,
    "width": 4000,
    "height": 3000,
    "url": "https://www.pexels.com/photo/123/",
    "src": {"original": "https://images.pexels.com/photos/123/pexels-photo-123.jpeg"},
}

PEXELS_VIDEO_ID = 3129671
PEXELS_VIDEO_DURATION = 12
PIXABAY_VIDEO_ID = 789
PIXABAY_VIDEO_DURATION = 30
TWO_CATALOGUES = 2

PEXELS_VIDEO = {
    "id": PEXELS_VIDEO_ID,
    "width": 1920,
    "height": 1080,
    "duration": PEXELS_VIDEO_DURATION,
    "url": "https://www.pexels.com/video/3129671/",
    "video_files": [
        {
            "link": "https://videos.pexels.com/video-files/3129671/3129671-sd.mp4",
            "width": 960,
            "height": 540,
            "file_type": "video/mp4",
        },
        {
            "link": "https://videos.pexels.com/video-files/3129671/3129671-hd.mp4",
            "width": 1920,
            "height": 1080,
            "file_type": "video/mp4",
        },
    ],
}

PIXABAY_IMAGE = {
    "id": 456,
    "pageURL": "https://pixabay.com/photos/harbour-456/",
    "largeImageURL": "https://cdn.pixabay.com/photo/harbour-456.jpg",
    "imageWidth": 6000,
    "imageHeight": 4000,
}

PIXABAY_VIDEO = {
    "id": PIXABAY_VIDEO_ID,
    "pageURL": "https://pixabay.com/videos/harbour-789/",
    "duration": PIXABAY_VIDEO_DURATION,
    "videos": {
        "medium": {
            "url": "https://cdn.pixabay.com/video/harbour-789.mp4",
            "width": 1280,
            "height": 720,
        }
    },
}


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
    """The stock runner in-process, borrowing nothing from the suite.

    The SDK stub loads straight from its file and is registered only for
    the import below, so neither a stub another test file left in
    ``sys.modules`` nor a stubs directory it left on ``sys.path`` can
    redirect the runner's import; everything borrowed is restored after.
    """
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


def _http_stub(seen: list[str], headers_seen: dict[str, dict[str, str]]) -> Any:
    def fake(url: str, headers: dict[str, str]) -> bytes:
        seen.append(url)
        headers_seen[url] = dict(headers)
        host = urlparse(url).hostname or ""
        path = urlparse(url).path
        if "pexels" in host:
            payload = {"videos": [PEXELS_VIDEO]} if "videos" in path else {"photos": [PEXELS_PHOTO]}
        elif path.endswith("/videos/"):
            payload = {"hits": [PIXABAY_VIDEO]}
        else:
            payload = {"hits": [PIXABAY_IMAGE]}
        return json.dumps(payload).encode("utf-8")

    return fake


@pytest.fixture()
def runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.setenv("FACET_SECRET_PEXELS_API_KEY", "pexels-test-key")
    monkeypatch.setenv("FACET_SECRET_PIXABAY_API_KEY", "pixabay-test-key")
    return _load_runner(monkeypatch, tmp_path)


@pytest.fixture()
def search_request(tmp_path: Path) -> dict[str, Any]:
    return {
        "verb": "run",
        "capability": "stock.search",
        "depth": "quick",
        "inputs": {"query": "harbour at dawn"},
        "out_dir": str(tmp_path),
        "piece_dir": str(tmp_path),
        "assets": [],
        "sources": [],
        "post": {},
    }


def test_video_search_merges_both_catalogues(
    runner: Any, search_request: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    headers_seen: dict[str, dict[str, str]] = {}
    monkeypatch.setattr(runner.stock_client, "_http_get", _http_stub(seen, headers_seen))
    result = runner.runner._verbs["run"](runner.Request(search_request))
    assert result["count"] == TWO_CATALOGUES
    by_provider = {hit["provider"]: hit for hit in result["results"]}
    video = by_provider["pexels"]
    assert video["id"] == PEXELS_VIDEO_ID
    assert video["page_url"] == "https://www.pexels.com/video/3129671/"
    assert video["file_url"].endswith("3129671-hd.mp4")
    assert video["duration"] == PEXELS_VIDEO_DURATION
    assert (video["width"], video["height"]) == (1920, 1080)
    assert video["license"]["spdx"] == "LicenseRef-Pexels-License"
    assert video["license"]["commercial_use"] is True
    pixabay = by_provider["pixabay"]
    assert pixabay["id"] == PIXABAY_VIDEO_ID
    assert pixabay["duration"] == PIXABAY_VIDEO_DURATION
    assert pixabay["license"]["spdx"] == "LicenseRef-Pixabay-Content-License"
    assert pixabay["license"]["commercial_use"] is True


def test_image_search_carries_dimensions_and_the_key_each_way(
    runner: Any, search_request: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = []
    headers_seen: dict[str, dict[str, str]] = {}
    monkeypatch.setattr(runner.stock_client, "_http_get", _http_stub(seen, headers_seen))
    search_request["inputs"] = {
        "query": "harbour",
        "kind": "image",
        "orientation": "landscape",
    }
    result = runner.runner._verbs["run"](runner.Request(search_request))
    assert result["count"] == TWO_CATALOGUES
    photo = next(hit for hit in result["results"] if hit["provider"] == "pexels")
    assert (photo["width"], photo["height"]) == (4000, 3000)
    assert photo["duration"] is None
    assert photo["file_url"].startswith("https://images.pexels.com/")
    image = next(hit for hit in result["results"] if hit["provider"] == "pixabay")
    assert (image["width"], image["height"]) == (6000, 4000)
    pexels_url = next(url for url in seen if "pexels" in url)
    assert "orientation=landscape" in pexels_url
    assert headers_seen[pexels_url]["Authorization"] == "pexels-test-key"
    pixabay_url = next(url for url in seen if "pixabay" in url)
    assert "orientation=horizontal" in pixabay_url
    assert "key=pixabay-test-key" in pixabay_url


def test_search_sends_the_requested_page_to_both_catalogues(
    runner: Any, search_request: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(runner.stock_client, "_http_get", _http_stub(seen, {}))
    search_request["inputs"] = {"query": "harbour", "page": 2}
    result = runner.runner._verbs["run"](runner.Request(search_request))
    assert result["count"] == TWO_CATALOGUES
    assert len(seen) == TWO_CATALOGUES
    for url in seen:
        # A leading & keeps per_page=20 from matching: only the page param counts.
        assert "&page=2" in url


def test_audio_search_returns_no_hits_without_network(
    runner: Any, search_request: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(runner.stock_client, "_http_get", _http_stub(seen, {}))
    search_request["inputs"] = {"query": "harbour", "kind": "audio"}
    result = runner.runner._verbs["run"](runner.Request(search_request))
    assert result == {"tool": result["tool"], "results": [], "count": 0}
    assert seen == []


def test_commercial_search_refuses_a_forbidden_license(
    runner: Any, search_request: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    forbidden = dict(PEXELS_PHOTO, license="editorial-only")

    def fake(url: str, headers: dict[str, str]) -> bytes:
        if "pexels" in url:
            return json.dumps({"photos": [forbidden]}).encode("utf-8")
        return json.dumps({"hits": []}).encode("utf-8")

    monkeypatch.setattr(runner.stock_client, "_http_get", fake)
    search_request["inputs"] = {"query": "harbour", "kind": "image", "commercial": True}
    with pytest.raises(ValueError, match="LicenseRef-Stock-Unknown-License"):
        runner.runner._verbs["run"](runner.Request(search_request))


def test_search_validates_its_inputs(runner: Any, search_request: dict[str, Any]) -> None:
    for inputs in (
        {"query": ""},
        {"query": "harbour", "kind": "clip-art"},
        {"query": "harbour", "orientation": "round"},
        {"query": "harbour", "page": 0},
        {"query": "harbour", "page": True},
    ):
        search_request["inputs"] = inputs
        with pytest.raises(ValueError):
            runner.runner._verbs["run"](runner.Request(dict(search_request)))


def test_search_without_keys_fails_naming_the_variable(
    runner: Any, search_request: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FACET_SECRET_PEXELS_API_KEY", raising=False)
    monkeypatch.delenv("FACET_SECRET_PIXABAY_API_KEY", raising=False)
    with pytest.raises(KeyError, match="FACET_SECRET_PEXELS_API_KEY"):
        runner.runner._verbs["run"](runner.Request(search_request))
