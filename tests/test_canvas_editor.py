"""The review page in pinned headless Chromium, skipped when absent.

Loads the real page in the real editor: the Excalidraw canvas mounts,
the Spanish interface appears, one round saves through the same API the
page button uses, and every request the server saw came from the
loopback host with no error. The test never invents the DOM: it reads
what headless Chromium dumped.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "canvas"

sys.path.insert(0, str(PACKAGE))

import server  # noqa: E402

TOKEN = "editor-probe-token"
CHROME_BINARIES = ("google-chrome", "chromium", "chromium-browser")


def _chromium() -> str | None:
    """The pinned headless Chromium, or ``None`` when not installed."""
    wanted = os.environ.get("FACET_BROWSER")
    if wanted and Path(wanted).is_file():
        return wanted
    for name in CHROME_BINARIES:
        found = shutil.which(name)
        if found:
            return found
    return None


CHROMIUM = _chromium()
needs_chromium = pytest.mark.skipif(CHROMIUM is None, reason="no headless Chromium installed")


def test_the_page_defaults_to_dark_and_autosaves_on_done() -> None:
    """The page opens dark by default and saves unsaved marks before done."""
    page = (PACKAGE / "page.html").read_text(encoding="utf-8")
    assert '<meta name="canvas-theme" content="__CANVAS_THEME__" />' in page
    assert 'META_THEME === "light" ? "light" : "dark"' in page
    assert "document.documentElement.dataset.theme = THEME" in page
    assert "theme: THEME" in page
    assert "unsavedMarks" in page
    assert "await saveRound()" in page
    assert "element.version || 1" in page
    assert "initialIds.has(e.id)" in page
    entry = (PACKAGE / "scripts" / "editor-entry.jsx").read_text(encoding="utf-8")
    assert 'theme = "dark"' in entry
    assert "scrollToContent: true" in entry


def _load(url: str, lang: str) -> str:
    """The page DOM as headless Chromium renders it, modules executed."""
    assert CHROMIUM is not None
    completed = subprocess.run(
        [
            CHROMIUM,
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            f"--accept-lang={lang}",
            "--virtual-time-budget=25000",
            "--dump-dom",
            url,
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return completed.stdout


@needs_chromium
def test_the_editor_mounts_in_spanish_with_no_off_host_request(tmp_path: Path) -> None:
    image = tmp_path / "probe.svg"
    image.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="48">'
        '<rect width="64" height="48" fill="#f4f0ea"/></svg>',
        encoding="utf-8",
    )
    store = server.ReviewStore(tmp_path, "probe", image.name, "px", 1.0, [0.0, 0.0])
    app = server.CanvasServer(image, store, TOKEN, port=0)
    thread = app.start_background()
    try:
        dom = _load(f"http://127.0.0.1:{app.port}/?token={TOKEN}", "es")
        assert "<canvas" in dom, "the Excalidraw canvas never mounted"
        assert '<html lang="es' in dom, "the page did not detect Spanish"
        assert 'id="save" type="button">Guardar ronda<' in dom, (
            "the Spanish interface never appeared"
        )
        assert "Selección" in dom, "the Excalidraw editor stayed in English"
        png = (
            "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
            "AAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        )
        body = json.dumps({"elements": [{"id": "x", "type": "text"}], "png": png}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{app.port}/save",
            data=body,
            headers={"Content-Type": "application/json", "X-Facet-Token": TOKEN},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            assert json.loads(response.read()) == {"round": 1}
    finally:
        app.finish()
        app.shutdown()
        thread.join(timeout=10)
    assert app.errors == [], app.errors
    assert app.requests, "the server saw no request at all"
    for entry in app.requests:
        assert entry["host"] == f"127.0.0.1:{app.port}", entry


@needs_chromium
def test_the_editor_mounts_a_scene_without_an_image(tmp_path: Path) -> None:
    scene_path = tmp_path / "sample.excalidraw"
    scene_path.write_text(
        (PACKAGE / "examples" / "sample.excalidraw").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    store = server.ReviewStore(tmp_path, "scene", None, "px", 1.0, [0.0, 0.0], scene_path.name)
    app = server.CanvasServer(None, store, TOKEN, port=0, scene_path=scene_path)
    thread = app.start_background()
    try:
        dom = _load(f"http://127.0.0.1:{app.port}/?token={TOKEN}", "en")
        assert "<canvas" in dom, "the Excalidraw canvas never mounted for scene-only review"
    finally:
        app.finish()
        app.shutdown()
        thread.join(timeout=10)
    assert app.errors == [], app.errors
    paths = [entry["path"] for entry in app.requests]
    assert "/scene" in paths
    assert "/image" not in paths
    for entry in app.requests:
        assert entry["host"] == f"127.0.0.1:{app.port}", entry
