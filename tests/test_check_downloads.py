"""The download gate fails only on pinned URLs that answer 404 or 410.

``scripts/check-downloads.py`` runs against temporary registry trees whose
pinned URLs point at a local ``http.server`` thread. Nothing leaves 127.0.0.1.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-downloads.py"

ATTEMPTS = 2
MISSING_INDEX_EXIT = 2

STATUS_ROUTES = {
    "/ok": 200,
    "/missing": 404,
    "/gone": 410,
    "/gated": 403,
    "/limited": 429,
    "/broken": 500,
}
SUMMARY = "summary: ok={ok} gated={gated} warnings={warn} failures={fail}"


class _Handler(BaseHTTPRequestHandler):
    def do_HEAD(self) -> None:
        self._answer("HEAD")

    def do_GET(self) -> None:
        self._answer("GET")

    def _answer(self, method: str) -> None:
        path = self.path
        self.server.hits[path] += 1  # type: ignore[attr-defined]
        headers: dict[str, str] = {}
        if path == "/head-405":
            code = 405 if method == "HEAD" else 200
        elif path == "/redirect":
            code = 302
            headers["Location"] = "/ok"
        else:
            code = STATUS_ROUTES.get(path, 404)
        self.send_response(code)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture(scope="module")
def server() -> Iterator[tuple[str, Counter[str]]]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.hits = Counter()  # type: ignore[attr-defined]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address[:2]
    try:
        yield f"http://{host}:{port}", httpd.hits  # type: ignore[attr-defined]
    finally:
        httpd.shutdown()
        httpd.server_close()


def _tree(base: Path, packages: dict[str, list[str]], listed: list[str] | None = None) -> Path:
    """Write index.toml listing ``listed`` and a package.toml per package."""
    names = list(packages) if listed is None else listed
    lines = ["version = 1"]
    lines += [f'\n[[packages]]\nname = "{name}"' for name in names]
    (base / "index.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for name, urls in packages.items():
        folder = base / "packages" / name
        folder.mkdir(parents=True)
        body = f'name = "{name}"\nversion = "1.0.0"\n'
        for index, url in enumerate(urls):
            body += f'\n[files.part{index}]\nurl = "{url}"\nsha256 = "{"a" * 64}"\n'
        (folder / "package.toml").write_text(body, encoding="utf-8")
    return base


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--timeout", "5"],
        capture_output=True,
        text=True,
        check=False,
    )


def _summary(**counts: int) -> str:
    base = {"ok": 0, "gated": 0, "warn": 0, "fail": 0}
    base.update(counts)
    return SUMMARY.format(**base)


@pytest.mark.parametrize(
    ("route", "code", "expected_line", "expected_summary"),
    [
        ("/ok", 0, None, _summary(ok=1)),
        ("/missing", 1, "FAIL 404 {url} (foo)", _summary(fail=1)),
        ("/gone", 1, "FAIL 410 {url} (foo)", _summary(fail=1)),
        ("/gated", 0, "WARN 403 {url} (foo)", _summary(warn=1)),
        ("/limited", 0, "WARN 429 {url} (foo)", _summary(warn=1)),
        ("/broken", 0, "WARN 500 {url} (foo)", _summary(warn=1)),
        ("/head-405", 0, None, _summary(ok=1)),
        ("/redirect", 0, None, _summary(ok=1)),
    ],
)
def test_single_url_outcome(
    tmp_path: Path,
    server: tuple[str, Counter[str]],
    route: str,
    code: int,
    expected_line: str | None,
    expected_summary: str,
) -> None:
    base, _hits = server
    url = f"{base}{route}"
    root = _tree(tmp_path, {"foo": [url]})
    result = _run(root)
    assert result.returncode == code, result.stdout + result.stderr
    assert expected_summary in result.stdout
    if expected_line is not None:
        assert expected_line.format(url=url) in result.stdout
    else:
        assert "FAIL" not in result.stdout
        assert "WARN" not in result.stdout


def test_server_error_is_attempted_twice(tmp_path: Path, server: tuple[str, Counter[str]]) -> None:
    base, hits = server
    url = f"{base}/broken"
    before = hits["/broken"]
    root = _tree(tmp_path, {"foo": [url]})
    _run(root)
    assert hits["/broken"] - before == ATTEMPTS


def test_head_refusal_falls_back_to_get(tmp_path: Path, server: tuple[str, Counter[str]]) -> None:
    base, hits = server
    url = f"{base}/head-405"
    before = hits["/head-405"]
    root = _tree(tmp_path, {"foo": [url]})
    result = _run(root)
    assert result.returncode == 0
    assert hits["/head-405"] - before == ATTEMPTS


def test_shared_404_names_every_pinning_package(
    tmp_path: Path, server: tuple[str, Counter[str]]
) -> None:
    base, _hits = server
    url = f"{base}/missing"
    root = _tree(tmp_path, {"alpha": [url], "beta": [url]})
    result = _run(root)
    assert result.returncode == 1
    assert f"FAIL 404 {url} (alpha, beta)" in result.stdout


def test_unlisted_package_folder_is_not_checked(
    tmp_path: Path, server: tuple[str, Counter[str]]
) -> None:
    base, _hits = server
    url = f"{base}/missing"
    root = _tree(tmp_path, {"foo": [f"{base}/ok"], "beta": [url]}, listed=["foo"])
    result = _run(root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert url not in result.stdout


def test_listed_name_without_manifest_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path, {}, listed=["ghost"])
    result = _run(root)
    assert result.returncode == 1
    assert "FAIL missing-manifest ghost" in result.stdout


def test_missing_index_exits_two(tmp_path: Path) -> None:
    result = _run(tmp_path)
    assert result.returncode == MISSING_INDEX_EXIT
    assert "index.toml" in result.stderr


def _load_script() -> object:
    spec = importlib.util.spec_from_file_location("check_downloads", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_gated_only_on_huggingface_hosts() -> None:
    module = _load_script()
    classify = module.classify  # type: ignore[attr-defined]
    assert classify("https://huggingface.co/org/model/resolve/main/w.bin", 403) == "gated"
    assert classify("https://cdn.huggingface.co/w.bin", 401) == "gated"
    assert classify("https://example.com/w.bin", 403) == "warn"
    assert classify("https://example.com/w.bin", 404) == "fail"
