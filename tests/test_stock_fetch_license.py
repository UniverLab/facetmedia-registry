"""Stock fetch with the download replaced by fixed bytes.

The stub HTTP layer returns canned file bytes, so these tests pin the
asset record — sha256, provenance and licence — the commercial refusal
naming the licence, and the missing-key failure naming the variable,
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

FILE_BYTES = b"fake stock footage bytes"
FILE_URL = "https://videos.pexels.com/video-files/3129671/3129671-hd.mp4"
PAGE_URL = "https://www.pexels.com/video/3129671/"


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


def _fetch_request(tmp_path: Path, **inputs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "provider": "pexels",
        "remote-id": "3129671",
        "url": FILE_URL,
        "accepted-by": "jheison",
    }
    base.update(inputs)
    return {
        "verb": "run",
        "capability": "stock.fetch",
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
    monkeypatch.setattr(module.stock_client, "_http_get", lambda url, headers: FILE_BYTES)
    return module


def test_fetch_writes_the_asset_and_its_license_record(runner: Any, tmp_path: Path) -> None:
    request = _fetch_request(tmp_path, **{"page-url": PAGE_URL})
    result = runner.runner._verbs["run"](runner.Request(request))
    asset = tmp_path / "3129671-hd.mp4"
    assert asset.read_bytes() == FILE_BYTES
    assert result["assets"] == [{"file": "3129671-hd.mp4"}]
    record = json.loads((tmp_path / result["record"]).read_text(encoding="utf-8"))
    assert record["sha256"] == hashlib.sha256(FILE_BYTES).hexdigest()
    assert result["sha256"] == record["sha256"]
    assert record["provenance"] == {
        "provider": "pexels",
        "remote_id": "3129671",
        "page_url": PAGE_URL,
        "capability": "stock.fetch",
    }
    assert record["license"] == {
        "spdx": "LicenseRef-Pexels-License",
        "commercial_use": True,
        "redistribution": True,
        "modification": True,
        "accepted_by": "jheison",
    }
    assert record["created"].endswith("Z")
    assert result["license"]["spdx"] == "LicenseRef-Pexels-License"


def test_fetch_without_page_url_credits_the_file_url(runner: Any, tmp_path: Path) -> None:
    result = runner.runner._verbs["run"](runner.Request(_fetch_request(tmp_path)))
    record = json.loads((tmp_path / result["record"]).read_text(encoding="utf-8"))
    assert record["provenance"]["page_url"] == FILE_URL


def test_commercial_fetch_refuses_bytes_no_provider_covers(runner: Any, tmp_path: Path) -> None:
    request = _fetch_request(tmp_path, url="https://example.com/clip.mp4", commercial=True)
    with pytest.raises(ValueError, match="LicenseRef-Stock-Unknown-License"):
        runner.runner._verbs["run"](runner.Request(request))
    assert [path for path in tmp_path.iterdir() if path.is_file()] == []


def test_fetch_without_its_key_fails_naming_the_variable(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FACET_SECRET_PEXELS_API_KEY", raising=False)
    request = _fetch_request(tmp_path)
    with pytest.raises(KeyError, match="FACET_SECRET_PEXELS_API_KEY"):
        runner.runner._verbs["run"](runner.Request(request))


def test_fetch_needs_acceptance_and_a_known_provider(runner: Any, tmp_path: Path) -> None:
    request = _fetch_request(tmp_path)
    del request["inputs"]["accepted-by"]
    with pytest.raises(ValueError, match="accepted-by"):
        runner.runner._verbs["run"](runner.Request(request))
    request = _fetch_request(tmp_path, provider="other")
    with pytest.raises(ValueError, match="provider"):
        runner.runner._verbs["run"](runner.Request(request))


def test_verify_checks_the_record_against_the_bytes(runner: Any, tmp_path: Path) -> None:
    runner.runner._verbs["run"](runner.Request(_fetch_request(tmp_path)))
    asset = tmp_path / "3129671-hd.mp4"
    request = _fetch_request(tmp_path)
    request["verb"] = "verify"
    request["assets"] = [str(asset)]
    checks = runner.runner._verbs["verify"](runner.Request(request))["checks"]
    assert len(checks) == 1 and checks[0]["ok"] is True
    asset.write_bytes(b"tampered bytes")
    checks = runner.runner._verbs["verify"](runner.Request(request))["checks"]
    assert checks[0]["ok"] is False
    assert "sha256" in checks[0]["detail"]


def test_verify_without_assets_has_nothing_to_check(runner: Any, tmp_path: Path) -> None:
    request = _fetch_request(tmp_path)
    request["verb"] = "verify"
    checks = runner.runner._verbs["verify"](runner.Request(request))["checks"]
    assert checks[0]["ok"] is True


def test_dry_run_names_the_plan_and_the_missing_key(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = _fetch_request(tmp_path)
    request["verb"] = "dry-run"
    result = runner.runner._verbs["dry-run"](runner.Request(request))
    assert "3129671" in result["posts"][0]["text"]
    assert result["warnings"] == []
    monkeypatch.delenv("FACET_SECRET_PEXELS_API_KEY", raising=False)
    result = runner.runner._verbs["dry-run"](runner.Request(request))
    assert result["warnings"] == [
        "secret pexels-api-key is not set; run facet secret set stock pexels-api-key"
    ]


def test_doctor_reports_stored_and_missing_keys(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = _fetch_request(tmp_path)
    request["verb"] = "doctor"
    checks = runner.runner._verbs["doctor"](runner.Request(request))["checks"]
    assert [check["ok"] for check in checks] == [True, True, True]
    monkeypatch.delenv("FACET_SECRET_PIXABAY_API_KEY", raising=False)
    checks = runner.runner._verbs["doctor"](runner.Request(request))["checks"]
    assert [check["ok"] for check in checks] == [True, True, False]
