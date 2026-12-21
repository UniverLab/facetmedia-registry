"""Shorts mount with stock proxies: edit light, render heavy, keep fichas.

The piece media point at lightweight proxies carrying stock fichas; the
render swaps each proxy for the heavy file its ficha names and fails when
the heavy is missing or its origin differs. Unit tests pin the resolver
(origin compare, never bytes); subprocess renders prove the mount
end to end through the package environment.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any

import PIL.Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "shorts"
RUNNER = PACKAGE / "runner.py"
PYTHON = PACKAGE / ".venv" / "bin" / "python"

pytestmark = pytest.mark.skipif(
    not PYTHON.exists(), reason="sync the package env with `uv sync --project packages/shorts`"
)

PROVIDER = "pexels"
REMOTE_ID = "123"
PAGE_URL = "https://www.pexels.com/video/123/"
HEAVY_URL = "https://videos.pexels.com/video-files/123/field.png"
SPDX = "LicenseRef-Pexels-License"

#: The runner SDK surface the runner touches; the real one is copied in.
STUB_SDK = """
import json
from pathlib import Path


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text()))


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result))
        return 0

    def main(self):
        raise SystemExit(self.run(__import__("sys").argv[1:]))
"""


def _load_proxy_resolve() -> Any:
    """The resolver module in-process: stdlib only, no runner needed."""
    spec = importlib.util.spec_from_file_location("proxy_resolve", PACKAGE / "proxy_resolve.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ficha(
    sha: str,
    provider: str,
    remote_id: str,
    heavy_url: str,
    capability: str,
    proxy: bool,
) -> dict[str, Any]:
    return {
        "sha256": sha,
        "provenance": {
            "provider": provider,
            "remote_id": remote_id,
            "page_url": PAGE_URL,
            "capability": capability,
            "heavy_url": heavy_url,
        },
        "license": {
            "spdx": SPDX,
            "commercial_use": True,
            "redistribution": True,
            "modification": True,
            "accepted_by": "tester",
        },
        "created": "2026-01-01T00:00:00Z",
        **({"proxy": True} if proxy else {}),
    }


def _write_media(
    folder: Path,
    provider: str = PROVIDER,
    remote_id: str = REMOTE_ID,
    heavy_url: str = HEAVY_URL,
) -> tuple[Path, Path]:
    """A red proxy still and a blue heavy still, bytes always different."""
    proxy = folder / "field.proxy.png"
    heavy = folder / "field.png"
    PIL.Image.new("RGB", (320, 240), (200, 40, 40)).save(proxy)
    PIL.Image.new("RGB", (320, 240), (40, 60, 200)).save(heavy)
    assert proxy.read_bytes() != heavy.read_bytes()
    proxy_ficha = _ficha(
        hashlib.sha256(proxy.read_bytes()).hexdigest(),
        PROVIDER,
        REMOTE_ID,
        heavy_url,
        "stock.proxy",
        True,
    )
    heavy_ficha = _ficha(
        hashlib.sha256(heavy.read_bytes()).hexdigest(),
        provider,
        remote_id,
        "",
        "stock.fetch",
        False,
    )
    (folder / f"{proxy.name}.facet.json").write_text(
        json.dumps(proxy_ficha, sort_keys=True) + "\n", encoding="utf-8"
    )
    (folder / f"{heavy.name}.facet.json").write_text(
        json.dumps(heavy_ficha, sort_keys=True) + "\n", encoding="utf-8"
    )
    return proxy, heavy


def _wav(path: Path, seconds: float = 1.5) -> None:
    """A mono 16-bit tone with a slow tremolo, standing in for narration."""
    rate = 44100
    count = int(seconds * rate)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        frames = bytearray()
        for index in range(count):
            tick = index / rate
            envelope = 0.5 + 0.5 * math.sin(2 * math.pi * 2 * tick)
            sample = int(12000 * envelope * math.sin(2 * math.pi * 440 * tick))
            frames += struct.pack("<h", sample)
        handle.writeframes(bytes(frames))


def _stub_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "stub-modules"
    folder.mkdir(exist_ok=True)
    (folder / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
    return folder


def _request(
    verb: str, out_dir: Path, piece_dir: Path, inputs: dict[str, Any], assets: tuple[Path, ...] = ()
) -> dict[str, Any]:
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "shorts.render",
        "depth": "quick",
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(piece_dir),
        "assets": [str(path) for path in assets],
    }


def _call(
    stub_dir: Path, verb: str, request: dict[str, Any], tmp_path: Path, tag: str
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    input_path = tmp_path / f"{tag}-{verb}-request.json"
    result_path = tmp_path / f"{tag}-{verb}-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    result_path.unlink(missing_ok=True)
    env = {**os.environ, "PYTHONPATH": str(stub_dir)}
    done = subprocess.run(
        [str(PYTHON), str(RUNNER), verb, "--input", str(input_path), "--result", str(result_path)],
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
    return done, result


def _inputs() -> dict[str, Any]:
    return {
        "script": "hello bright world of vertical shorts",
        "narration": "voice.wav",
        "media": ["field.proxy.png"],
        "name": "proxy-short",
    }


def _piece(tmp_path: Path, tag: str, **ficha_overrides: Any) -> Path:
    piece = tmp_path / f"piece-{tag}"
    piece.mkdir(exist_ok=True)
    _wav(piece / "voice.wav")
    _write_media(piece, **ficha_overrides)
    return piece


def test_require_heavy_passes_plain_media_through(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    plain = tmp_path / "plain.png"
    plain.write_bytes(b"pixels")
    assert resolve._require_heavy(plain, tmp_path) == plain


def test_require_heavy_passes_a_non_proxy_ficha_through(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    heavy = tmp_path / "field.png"
    heavy.write_bytes(b"heavy")
    (tmp_path / "field.png.facet.json").write_text(
        json.dumps(_ficha("x", PROVIDER, REMOTE_ID, "", "stock.fetch", False)), encoding="utf-8"
    )
    assert resolve._require_heavy(heavy, tmp_path) == heavy


def test_require_heavy_resolves_the_registered_origin(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    proxy, heavy = _write_media(tmp_path)
    assert resolve._require_heavy(proxy, tmp_path) == heavy


def test_require_heavy_fails_when_the_heavy_is_missing(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    proxy = tmp_path / "field.proxy.png"
    proxy.write_bytes(b"proxy")
    (tmp_path / "field.proxy.png.facet.json").write_text(
        json.dumps(_ficha("x", PROVIDER, REMOTE_ID, HEAVY_URL, "stock.proxy", True)),
        encoding="utf-8",
    )
    with pytest.raises(resolve.ProxyError, match="heavy file is missing"):
        resolve._require_heavy(proxy, tmp_path)


def test_require_heavy_fails_when_the_origin_differs(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    proxy, _heavy = _write_media(tmp_path, provider="pixabay")
    with pytest.raises(resolve.ProxyError, match="not the registered download"):
        resolve._require_heavy(proxy, tmp_path)


def test_require_heavy_fails_when_the_remote_id_differs(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    proxy, _heavy = _write_media(tmp_path, remote_id="999")
    with pytest.raises(resolve.ProxyError, match="not the registered download"):
        resolve._require_heavy(proxy, tmp_path)


def test_require_heavy_fails_without_a_heavy_url(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    proxy = tmp_path / "field.proxy.png"
    proxy.write_bytes(b"proxy")
    (tmp_path / "field.proxy.png.facet.json").write_text(
        json.dumps(_ficha("x", PROVIDER, REMOTE_ID, "", "stock.proxy", True)), encoding="utf-8"
    )
    with pytest.raises(resolve.ProxyError, match="names no heavy file"):
        resolve._require_heavy(proxy, tmp_path)


def test_load_ficha_fails_on_unreadable_records(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    missing = tmp_path / "ghost.png"
    with pytest.raises(resolve.ProxyError, match="cannot be read"):
        resolve._load_ficha(missing)
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"proxy")
    (tmp_path / "broken.png.facet.json").write_text("not json", encoding="utf-8")
    with pytest.raises(resolve.ProxyError, match="cannot be read"):
        resolve._load_ficha(broken)
    flat = tmp_path / "flat.png"
    flat.write_bytes(b"proxy")
    (tmp_path / "flat.png.facet.json").write_text("[]", encoding="utf-8")
    with pytest.raises(resolve.ProxyError, match="not an object"):
        resolve._load_ficha(flat)


def test_collect_fichas_skips_plain_media_and_reports_proxies(tmp_path: Path) -> None:
    resolve = _load_proxy_resolve()
    plain = tmp_path / "plain.png"
    plain.write_bytes(b"pixels")
    proxy, _heavy = _write_media(tmp_path)
    fichas = resolve._collect_fichas([plain, proxy])
    assert fichas == [
        {
            "file": "field.proxy.png",
            "provider": PROVIDER,
            "remote_id": REMOTE_ID,
            "page_url": PAGE_URL,
            "spdx": SPDX,
            "proxy": True,
        }
    ]


def test_mount_with_proxies_renders_the_heavy_and_keeps_fichas(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    piece = _piece(tmp_path, "ok")
    out = tmp_path / "out-ok"
    out.mkdir()
    done, result = _call(stub_dir, "run", _request("run", out, piece, _inputs()), tmp_path, "ok")
    assert done.returncode == 0, done.stderr
    assert result is not None
    video = out / "proxy-short.mp4"
    assert video.stat().st_size > 0
    record = json.loads((out / "proxy-short.facet.json").read_text(encoding="utf-8"))
    heavy = piece / "field.png"
    proxy = piece / "field.proxy.png"
    assert record["provenance"]["media_sha256"] == [hashlib.sha256(heavy.read_bytes()).hexdigest()]
    assert record["provenance"]["media_sha256"] != [hashlib.sha256(proxy.read_bytes()).hexdigest()]
    done, verdict = _call(
        stub_dir,
        "verify",
        _request("verify", out, piece, _inputs(), assets=(video,)),
        tmp_path,
        "ok-verify",
    )
    assert done.returncode == 0, done.stderr
    assert verdict is not None
    (entry,) = verdict["assets"]
    assert entry["passed"] is True
    assert entry["metrics"]["fichas"] == [
        {
            "file": "field.proxy.png",
            "provider": PROVIDER,
            "remote_id": REMOTE_ID,
            "page_url": PAGE_URL,
            "spdx": SPDX,
            "proxy": True,
        }
    ]


def test_render_fails_when_the_heavy_is_missing(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    piece = tmp_path / "piece-missing"
    piece.mkdir(exist_ok=True)
    _wav(piece / "voice.wav")
    proxy = piece / "field.proxy.png"
    PIL.Image.new("RGB", (320, 240), (200, 40, 40)).save(proxy)
    (piece / "field.proxy.png.facet.json").write_text(
        json.dumps(
            _ficha(
                hashlib.sha256(proxy.read_bytes()).hexdigest(),
                PROVIDER,
                REMOTE_ID,
                HEAVY_URL,
                "stock.proxy",
                True,
            )
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out-missing"
    out.mkdir()
    done, _result = _call(
        stub_dir, "run", _request("run", out, piece, _inputs()), tmp_path, "missing"
    )
    assert done.returncode != 0
    assert "heavy file is missing" in (done.stderr or "")


def test_render_fails_when_the_heavy_origin_differs(tmp_path: Path) -> None:
    stub_dir = _stub_dir(tmp_path)
    piece = _piece(tmp_path, "wrong-origin", provider="pixabay", remote_id="999")
    out = tmp_path / "out-wrong-origin"
    out.mkdir()
    done, _result = _call(
        stub_dir, "run", _request("run", out, piece, _inputs()), tmp_path, "wrong-origin"
    )
    assert done.returncode != 0
    assert "not the registered download" in (done.stderr or "")
