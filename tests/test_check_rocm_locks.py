"""The ROCm-lock gate fails when a pinned hash is on neither of its indexes.

``scripts/check-rocm-locks.py`` runs against temporary package trees whose index
pages come from in-memory fakes built from JSON and HTML bodies. Nothing reaches
the network, except the test that reads the committed locks from disk.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-rocm-locks.py"
PACKAGE = "demo"
ROCM_INDEX = "https://download.pytorch.org/whl/rocm7.2"
ROCM_TORCH = f"{ROCM_INDEX}/torch/"
PYPI_TORCH = "https://pypi.org/simple/torch/"
H_ROCM = "1" * 64
H_PYPI = "2" * 64
H_OTHER = "3" * 64
WHEEL = "torch-2.14.1+rocm7.2-cp312-cp312-manylinux_2_28_x86_64.whl"
TORCH_LOCK = f"torch==2.14.1+rocm7.2 \\\n    --hash=sha256:{H_ROCM}\n"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_rocm_locks", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CHECK = _load_script()
MIN_LOCK_HASHES = 2000


def _index(*files: tuple[str, str]) -> str:
    """A PEP 691 JSON index page: (file name, sha256) per file."""
    body = {"files": [{"filename": name, "hashes": {"sha256": digest}} for name, digest in files]}
    return json.dumps(body)


class FakeIndexes:
    """Serve the given index bodies by URL; any other URL is a 404."""

    def __init__(self, pages: dict[str, str | None]) -> None:
        self.pages = pages
        self.requested: list[str] = []

    def __call__(self, url: str) -> str | None:
        self.requested.append(url)
        return self.pages.get(url)


def _write_package(root: Path, lock: str, *, amd: bool = True) -> Path:
    package = root / "packages" / PACKAGE
    package.mkdir(parents=True)
    manifest = f'name = "{PACKAGE}"\nversion = "0.1.0"\n\n[engine.server]\nrev = "abc"\n'
    if amd:
        manifest += f'\n[engine.server.amd]\nlock = "rocm.lock"\nindex_url = "{ROCM_INDEX}"\n'
    (package / "package.toml").write_text(manifest, encoding="utf-8")
    (package / "rocm.lock").write_text(lock, encoding="utf-8")
    return package


def _failures(root: Path, lock: str, pages: dict[str, str | None]) -> list[str]:
    _write_package(root, lock)
    return CHECK.check_all(root, FakeIndexes(pages))


def test_a_hash_on_the_rocm_index_alone_passes(tmp_path: Path) -> None:
    pages = {ROCM_TORCH: _index((WHEEL, H_ROCM))}
    assert _failures(tmp_path, TORCH_LOCK, pages) == []


def test_hashes_split_across_the_two_indexes_pass(tmp_path: Path) -> None:
    lock = f"demo-dist==1.0 \\\n    --hash=sha256:{H_ROCM} \\\n    --hash=sha256:{H_PYPI}\n"
    pages = {
        f"{ROCM_INDEX}/demo-dist/": _index(("demo_dist-1.0-py3-none-any.whl", H_ROCM)),
        "https://pypi.org/simple/demo-dist/": _index(("demo_dist-1.0.tar.gz", H_PYPI)),
    }
    assert _failures(tmp_path, lock, pages) == []


def test_one_matching_hash_of_an_entry_is_enough(tmp_path: Path) -> None:
    lock = f"torch==2.14.1+rocm7.2 \\\n    --hash=sha256:{H_OTHER} \\\n    --hash=sha256:{H_ROCM}\n"
    pages = {ROCM_TORCH: _index((WHEEL, H_ROCM))}
    assert _failures(tmp_path, lock, pages) == []


def test_a_missing_hash_fails_and_names_the_pin_and_the_index(tmp_path: Path) -> None:
    lock = f"torch==2.14.1+rocm7.2 \\\n    --hash=sha256:{H_OTHER}\n"
    pages = {ROCM_TORCH: _index((WHEEL, H_ROCM))}
    failures = _failures(tmp_path, lock, pages)
    assert len(failures) == 1
    assert PACKAGE in failures[0]
    assert "torch==2.14.1+rocm7.2" in failures[0]
    assert H_OTHER in failures[0]


def test_a_version_absent_from_both_indexes_fails(tmp_path: Path) -> None:
    lock = f"torch==1.0 \\\n    --hash=sha256:{H_ROCM}\n"
    pages = {ROCM_TORCH: _index((WHEEL, H_ROCM)), PYPI_TORCH: _index(("torch-2.0.tar.gz", H_PYPI))}
    failures = _failures(tmp_path, lock, pages)
    assert len(failures) == 1
    assert "torch==1.0" in failures[0]
    assert f"{ROCM_INDEX} has no file of version 1.0" in failures[0]
    assert "https://pypi.org/simple/ has no file of version 1.0" in failures[0]


def test_the_version_must_match_exactly(tmp_path: Path) -> None:
    lock = f"torch==2.14.1 \\\n    --hash=sha256:{H_ROCM}\n"
    pages = {ROCM_TORCH: _index((WHEEL, H_ROCM))}
    failures = _failures(tmp_path, lock, pages)
    assert len(failures) == 1
    assert "torch==2.14.1 " in failures[0]


def test_an_unpinned_line_fails(tmp_path: Path) -> None:
    failures = _failures(tmp_path, f"torch>=2.14 \\\n    --hash=sha256:{H_ROCM}\n", {})
    assert failures == [f"{PACKAGE}: torch>=2.14 is not pinned as name==version"]


def test_an_entry_without_a_hash_fails(tmp_path: Path) -> None:
    failures = _failures(tmp_path, "numpy==2.5.4\n", {})
    assert failures == [f"{PACKAGE}: numpy==2.5.4 has no valid --hash=sha256: line"]


def test_a_malformed_hash_fails(tmp_path: Path) -> None:
    failures = _failures(tmp_path, "numpy==2.5.4 \\\n    --hash=sha256:nothex\n", {})
    assert failures == [f"{PACKAGE}: numpy==2.5.4 has no valid --hash=sha256: line"]


def test_continuations_comments_and_option_lines_parse(tmp_path: Path) -> None:
    lock = (
        "# autogenerated\n"
        "--extra-index-url https://example.invalid/whl\n"
        "\n"
        "demo-dist==3.0 ; python_version >= '3.12' \\\n"
        f"    --hash=sha256:{H_ROCM} \\\n"
        f"    --hash=sha256:{H_PYPI}\n"
        "    # via other\n"
    )
    pages = {
        f"{ROCM_INDEX}/demo-dist/": _index(("demo_dist-3.0-py3-none-any.whl", H_ROCM)),
        "https://pypi.org/simple/demo-dist/": _index(("demo_dist-3.0.tar.gz", H_PYPI)),
    }
    pins, problems = CHECK.parse_lock(lock)
    assert problems == []
    assert [(pin.name, pin.version, pin.hashes) for pin in pins] == [
        ("demo-dist", "3.0", (H_ROCM, H_PYPI))
    ]
    assert _failures(tmp_path, lock, pages) == []


def test_a_server_error_fails_and_names_the_index(tmp_path: Path) -> None:
    def broken(url: str) -> str | None:
        if url.startswith(ROCM_INDEX):
            raise OSError("HTTP Error 500")
        return _index(("torch-2.14.1-py3-none-any.whl", H_ROCM))

    _write_package(tmp_path, TORCH_LOCK)
    failures = CHECK.check_all(tmp_path, broken)
    assert len(failures) == 1
    assert f"{ROCM_INDEX} could not be read (HTTP Error 500)" in failures[0]


def test_the_pytorch_html_index_is_read_from_its_anchors(tmp_path: Path) -> None:
    html_page = (
        "<!DOCTYPE html><html><body><h1>Links for torch</h1>\n"
        f'<a href="https://download-r2.pytorch.org/whl/rocm7.2/{WHEEL.replace("+", "%2B")}'
        f'#sha256={H_ROCM}">{WHEEL}</a>\n'
        "</body></html>\n"
    )
    assert _failures(tmp_path, TORCH_LOCK, {ROCM_TORCH: html_page}) == []


def test_a_404_on_the_index_is_an_empty_page(monkeypatch: pytest.MonkeyPatch) -> None:
    def not_found(request: object, timeout: float) -> None:
        raise urllib.error.HTTPError("https://x", 404, "Not Found", {}, None)

    monkeypatch.setattr(CHECK.urllib.request, "urlopen", not_found)
    assert CHECK.fetch_index("https://x/simple/none/") is None


def test_a_500_on_the_index_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(request: object, timeout: float) -> None:
        raise urllib.error.HTTPError("https://x", 500, "Boom", {}, None)

    monkeypatch.setattr(CHECK.urllib.request, "urlopen", broken)
    with pytest.raises(urllib.error.HTTPError):
        CHECK.fetch_index("https://x/simple/torch/")


def test_a_package_without_an_amd_table_is_not_checked(tmp_path: Path) -> None:
    _write_package(tmp_path, "not a pin at all\n", amd=False)
    fake = FakeIndexes({})
    assert CHECK.check_all(tmp_path, fake) == []
    assert fake.requested == []


def test_main_fails_with_a_printed_failure_and_passes_when_clean(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write_package(tmp_path, f"torch==1.0 \\\n    --hash=sha256:{H_OTHER}\n")
    assert (
        CHECK.main(["--root", str(tmp_path)], FakeIndexes({ROCM_TORCH: _index((WHEEL, H_ROCM))}))
        == 1
    )
    assert "demo: torch==1.0" in capsys.readouterr().err

    clean = tmp_path / "clean"
    _write_package(clean, TORCH_LOCK)
    assert (
        CHECK.main(["--root", str(clean)], FakeIndexes({ROCM_TORCH: _index((WHEEL, H_ROCM))})) == 0
    )


@pytest.mark.parametrize(
    ("filename", "version"),
    [
        (WHEEL, "2.14.1+rocm7.2"),
        ("torch-2.14.1-1-cp312-none-any.whl", "2.14.1"),
        ("demo_dist-1.0.tar.gz", "1.0"),
        ("demo_dist-1.0.zip", "1.0"),
        ("demo.tar.gz", None),
        ("demo-1.0.exe", None),
    ],
)
def test_the_version_of_a_file_comes_from_its_name(filename: str, version: str | None) -> None:
    assert CHECK.file_version(filename) == version


def test_the_committed_rocm_locks_parse_with_no_problems() -> None:
    for package in ("comfy", "comfy-xl"):
        text = (ROOT / "packages" / package / "rocm.lock").read_text(encoding="utf-8")
        pins, problems = CHECK.parse_lock(text)
        assert problems == [], package
        assert sum(len(pin.hashes) for pin in pins) > MIN_LOCK_HASHES, package
        assert all(pin.hashes for pin in pins), package
