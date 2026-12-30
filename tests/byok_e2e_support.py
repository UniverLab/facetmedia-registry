"""Shared helpers for the byok end-to-end tests: the real facet, a scratch home and a fake provider.

The tests pull the package through the installed ``facet``, store a fake key
with ``facet secret set``, run a generation against a fake HTTP server on
127.0.0.1 and then verify, check and preview the result. The provider address
changes only inside the test's own copy of the package; the shipped runner
keeps its constant. Nothing here touches ``~/.facet`` or the network.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import threading
import tomllib
import zlib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
#: The registry parts a pull needs beside one package.
REGISTRY_PARTS = ("index.toml", "lib", "schemas", "viewers")
#: The fake key the secrets store holds; it must never reach an output.
FAKE_KEY = "fake-key-for-tests-0123456789"
#: The vault passphrase the scratch home uses, so the secrets store needs no prompt.
FAKE_PASSPHRASE = "fake-passphrase-for-tests"
#: The generous timeout one facet call may take on a loaded machine.
CALL_TIMEOUT = 600
#: The address the fake provider listens on: loopback only.
LOOPBACK = "127.0.0.1"
#: The run of key characters a 4xx line may never show.
KEY_WINDOW = 6
#: A PNG signature and IHDR header of the given size, enough for every reader here.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def png_bytes(width: int, height: int) -> bytes:
    """A PNG with a well-formed IHDR chunk and no image data: enough for every reader here."""
    data = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x06\x00\x00\x00"
    crc = zlib.crc32(b"IHDR" + data).to_bytes(4, "big")
    return PNG_SIGNATURE + len(data).to_bytes(4, "big") + b"IHDR" + data + crc


@dataclass
class Answer:
    """What the fake provider answers next: a status and a body, and what it saw."""

    status: int = 200
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    seen: list[dict[str, Any]] = field(default_factory=list)


@contextmanager
def fake_provider(answer: Answer) -> Iterator[str]:
    """Serve ``answer`` on 127.0.0.1 and yield the URL path root; records each request."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - the stdlib's handler name
            length = int(self.headers.get("Content-Length", "0"))
            answer.seen.append(
                {
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "body": self.rfile.read(length).decode("utf-8", "replace"),
                }
            )
            self.send_response(answer.status)
            self.send_header("Content-Type", "application/json")
            for name, value in answer.headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(answer.body)))
            self.end_headers()
            self.wfile.write(answer.body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = http.server.ThreadingHTTPServer((LOOPBACK, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{LOOPBACK}:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def link_shared_parts(registry: Path, shared: Path) -> None:
    """Link each directory part from the session-shared tree; never a written file."""
    for part in REGISTRY_PARTS:
        if (ROOT / part).is_dir():
            (registry / part).symlink_to(shared / part, target_is_directory=True)


def make_registry(
    tmp: Path,
    package: str,
    endpoint: str,
    new_endpoint: str,
    edits: tuple[str, str] | None = None,
    *,
    shared: Path,
) -> Path:
    """A scratch registry whose ENDPOINT points at the fake; edits repoints EDITS_ENDPOINT too."""
    registry = tmp / "registry"
    registry.mkdir()
    link_shared_parts(registry, shared)
    (registry / "index.toml").write_text(
        f'version = 1\n\n[[packages]]\nname = "{package}"\n', encoding="utf-8"
    )
    copy = registry / "packages" / package
    shutil.copytree(
        ROOT / "packages" / package,
        copy,
        ignore=shutil.ignore_patterns("__pycache__", ".venv"),
    )
    runner = copy / "runner.py"
    text = runner.read_text(encoding="utf-8")
    old = f'ENDPOINT = "{endpoint}"'
    if text.count(old) != 1:
        raise AssertionError(f"the runner must hold {old} exactly once")
    text = text.replace(old, f'ENDPOINT = "{new_endpoint}"')
    if edits is not None:
        old_edits, new_edits = edits
        edits_line = f'EDITS_ENDPOINT = "{old_edits}"'
        if text.count(edits_line) != 1:
            raise AssertionError(f"the runner must hold {edits_line} exactly once")
        text = text.replace(edits_line, f'EDITS_ENDPOINT = "{new_edits}"')
    runner.write_text(text, encoding="utf-8")
    return registry


def _core_rev() -> str:
    """The core revision pinned in pyproject.toml; never hardcoded here."""
    with (ROOT / "pyproject.toml").open("rb") as handle:
        data = tomllib.load(handle)
    return str(data["tool"]["uv"]["sources"]["facetmedia"]["rev"])


def build_private_facet(bin_dir: Path) -> Path:
    """Install the pinned core into ``bin_dir``; the global facet is never touched."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["UV_TOOL_DIR"] = str(bin_dir / "tools")
    env["UV_TOOL_BIN_DIR"] = str(bin_dir)
    result = subprocess.run(
        ["uv", "tool", "install", f"git+https://github.com/UniverLab/facetmedia@{_core_rev()}"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        tail = (result.stderr or "").strip()[-2000:]
        pytest.fail(
            f"could not build the private facet for these tests: {tail}. "
            "The global facet is untouched."
        )
    return bin_dir


def facet_env(home: Path, registry: Path, bin_dir: Path) -> dict[str, str]:
    """The environment of one facet call: a scratch home and the copied registry only."""
    return {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(home),
        "FACET_HOME": str(home),
        "FACET_REGISTRY": str(registry),
        "FACET_NO_UPDATE_CHECK": "1",
        "FACET_SECRETS_PASSPHRASE": FAKE_PASSPHRASE,
    }


def facet(
    args: list[str],
    env: Mapping[str, str],
    cwd: Path,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """One real facet call, with its output captured for the assertions."""
    if shutil.which("facet", path=env["PATH"]) is None:
        pytest.fail("facet is not on the test PATH; the global facet is untouched")
    return subprocess.run(
        ["facet", *args],
        env=dict(env),
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=CALL_TIMEOUT,
        check=False,
    )


def install(env: Mapping[str, str], cwd: Path, package: str, key_name: str) -> None:
    """Pull the package and store the fake key, asserting both succeed."""
    pulled = facet(["pull", "--package", package, "--yes"], env, cwd)
    assert pulled.returncode == 0, pulled.stderr
    stored = facet(["secret", "set", package, key_name], env, cwd, stdin=FAKE_KEY + "\n")
    assert stored.returncode == 0, stored.stderr


def files_outside(tmp: Path, *skip: Path) -> list[Path]:
    """Every file the run left under ``tmp`` except the ones under the skipped folders."""
    return [
        path
        for path in tmp.rglob("*")
        if path.is_file() and not any(path.is_relative_to(folder) for folder in skip)
    ]


def write_piece(folder: Path, capability: str, inputs: Mapping[str, Any]) -> Path:
    """A piece TOML naming the capability and its inputs, as facet example writes them."""
    lines = [f'capability = "{capability}"', "", "[inputs]"]
    for key, value in inputs.items():
        lines.append(f"{key} = {json.dumps(value)}")
    piece = folder / "talk.toml"
    piece.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return piece


def assert_key_absent(*texts: str) -> None:
    """The fake key appears in no output, log or saved file the run left behind."""
    for text in texts:
        assert FAKE_KEY not in text
        assert_no_key_window(text)


def assert_no_key_window(text: str) -> None:
    """No run of six characters of the fake key appears in the text."""
    for start in range(len(FAKE_KEY) - KEY_WINDOW + 1):
        assert FAKE_KEY[start : start + KEY_WINDOW] not in text
