"""The pre-publish licence gate: no piece ships on a licence doubt.

The stub HTTP layer returns canned file bytes, so these tests pin the
verify behaviour — an incompatible licence blocks naming the asset and
the restriction, a clean piece passes and leaves its receipt — through
the runner's verify verb, without touching the network.
"""

from __future__ import annotations

import contextlib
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
FOREIGN_URL = "https://example.com/clip.mp4"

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
BORROWED_MODULES = ("facet_runner_sdk", "stock_runner", "stock_client", "prepublish")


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


def _verify_request(tmp_path: Path, assets: list[Path], **inputs: Any) -> dict[str, Any]:
    return {
        "verb": "verify",
        "capability": "stock.fetch",
        "depth": "quick",
        "inputs": dict(inputs),
        "out_dir": str(tmp_path),
        "piece_dir": str(tmp_path),
        "assets": [str(asset) for asset in assets],
        "sources": [],
        "post": {},
    }


def _verify(runner: Any, tmp_path: Path, assets: list[Path], **inputs: Any) -> dict[str, Any]:
    request = _verify_request(tmp_path, assets, **inputs)
    return runner.runner._verbs["verify"](runner.Request(request))


@pytest.fixture()
def runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.setenv("FACET_SECRET_PEXELS_API_KEY", "pexels-test-key")
    monkeypatch.setenv("FACET_SECRET_PIXABAY_API_KEY", "pixabay-test-key")
    module = _load_runner(monkeypatch, tmp_path)
    monkeypatch.setattr(module.stock_client, "_http_get", lambda url, headers: FILE_BYTES)
    return module


def _fetched_asset(runner: Any, tmp_path: Path, **inputs: Any) -> Path:
    result = runner.runner._verbs["run"](runner.Request(_fetch_request(tmp_path, **inputs)))
    return tmp_path / result["assets"][0]["file"]


def test_unknown_license_blocks_commercial_use_naming_asset_and_spdx(
    runner: Any, tmp_path: Path
) -> None:
    asset = _fetched_asset(runner, tmp_path, url=FOREIGN_URL)
    result = _verify(runner, tmp_path, [asset], commercial=True)
    assert len(result["checks"]) == 1
    check = result["checks"][0]
    assert check["ok"] is False
    assert asset.name in check["detail"]
    assert "LicenseRef-Stock-Unknown-License" in check["detail"]
    assert "receipt" not in result
    assert not (tmp_path / "prepublish-receipt.json").exists()


def test_clean_piece_passes_and_leaves_its_receipt(runner: Any, tmp_path: Path) -> None:
    asset = _fetched_asset(runner, tmp_path)
    result = _verify(runner, tmp_path, [asset], commercial=True, network=True)
    assert [check["ok"] for check in result["checks"]] == [True]
    assert result["receipt"] == "prepublish-receipt.json"
    receipt = json.loads((tmp_path / "prepublish-receipt.json").read_text(encoding="utf-8"))
    assert receipt["ok"] is True
    assert receipt["usage"] == {"commercial": True, "network": True, "modify": False}
    assert [check["name"] for check in receipt["checks"]] == [asset.name]


def test_asset_without_a_ficha_is_blocked(runner: Any, tmp_path: Path) -> None:
    asset = tmp_path / "orphan.mp4"
    asset.write_bytes(FILE_BYTES)
    result = _verify(runner, tmp_path, [asset])
    assert result["checks"][0]["ok"] is False
    assert asset.name in result["checks"][0]["detail"]
    assert "receipt" not in result


def test_modify_refused_when_the_license_forbids_it(runner: Any, tmp_path: Path) -> None:
    asset = _fetched_asset(runner, tmp_path)
    record_path = tmp_path / f"{asset.name}.facet.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["license"]["modification"] = False
    record_path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    result = _verify(runner, tmp_path, [asset], modify=True)
    assert result["checks"][0]["ok"] is False
    assert asset.name in result["checks"][0]["detail"]
    assert "modification" in result["checks"][0]["detail"]
    assert "receipt" not in result


def test_ficha_without_an_spdx_is_blocked(runner: Any, tmp_path: Path) -> None:
    asset = _fetched_asset(runner, tmp_path)
    record_path = tmp_path / f"{asset.name}.facet.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    del record["license"]["spdx"]
    record_path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    result = _verify(runner, tmp_path, [asset], commercial=True)
    assert result["checks"][0]["ok"] is False
    assert asset.name in result["checks"][0]["detail"]
    assert "receipt" not in result
    assert not (tmp_path / "prepublish-receipt.json").exists()


def test_verify_piece_writes_its_receipt_on_an_all_pass_run(runner: Any, tmp_path: Path) -> None:
    asset = _fetched_asset(runner, tmp_path)
    receipt_path = tmp_path / "batch-receipt.json"
    result = runner.prepublish.verify_piece(
        [str(asset)],
        {"commercial": True, "network": False, "modify": False},
        receipt_path,
    )
    assert [check["ok"] for check in result["checks"]] == [True]
    assert result["receipt"]["ok"] is True
    assert receipt_path.exists()
    stored = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert stored["usage"] == {"commercial": True, "network": False, "modify": False}
    assert [check["name"] for check in stored["checks"]] == [asset.name]


def test_verify_piece_blocks_a_missing_ficha_without_a_receipt(runner: Any, tmp_path: Path) -> None:
    receipt_path = tmp_path / "batch-receipt.json"
    result = runner.prepublish.verify_piece(["orphan.mp4"], {"commercial": True}, receipt_path)
    assert result["checks"][0]["ok"] is False
    assert "orphan.mp4" in result["checks"][0]["detail"]
    assert result["receipt"]["ok"] is False
    assert not receipt_path.exists()
