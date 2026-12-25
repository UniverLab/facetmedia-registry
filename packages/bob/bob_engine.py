"""The pinned Bob 1.3 engine, run as a private copy and never through a shell.

Bob is experimental, CPU only and Linux x86_64 only. ``staged_engine`` copies
the downloaded model to a fresh private folder as ``bob`` with mode 0700 (a
downloaded file has no executable bit), refuses unless ``--version`` answers
``bob 1.3`` on its first line, and removes the folder when the verb ends.
``evaluate`` runs ``bob eval --json`` with an argument list, the script's own
folder as working directory, an environment of only ``PATH`` and a scratch
``HOME``, and a 300 second limit that kills the whole process group.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

#: The release the manifest pins; the first line of ``--version`` must be exact.
VERSION_LINE = "bob 1.3"
#: The SHA-256 of the pinned bare executable (the release's SHA256SUMS line).
MODEL_SHA256 = "fa9dfb012445d6ab010b5dea0eb769cd670c84f156440b87eafbb2426641693a"
#: The model id in the manifest's [[models]] table.
MODEL_ID = "bob-linux-x86_64"
#: Seconds one engine call may run before its process group is killed.
TIMEOUT_S = 300.0
#: The characters of stderr (else stdout) quoted when no JSON answer arrives.
TAIL_CHARS = 500
#: The only environment variable besides HOME the engine sees.
ENGINE_PATH = "/usr/bin:/bin"


class BobError(RuntimeError):
    """The engine refused, failed, timed out or answered without JSON."""


def sha256_of(path: Path) -> str:
    """The SHA-256 of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stage_binary(model: Path, folder: Path) -> Path:
    """Copy the model into ``folder`` as an executable named ``bob``."""
    target = folder / "bob"
    shutil.copyfile(model, target)
    target.chmod(0o700)
    return target


def _launch(binary: Path, argv: list[str], cwd: Path, home: Path) -> tuple[int, str, str]:
    """Run the engine in its own session; a timeout kills the whole group."""
    env = {"PATH": ENGINE_PATH, "HOME": str(home)}
    proc = subprocess.Popen(
        [str(binary), *argv],
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise BobError(f"bob: timed out after {int(TIMEOUT_S)} seconds") from None
    return proc.returncode, out, err


def _json_object(text: str) -> dict[str, Any] | None:
    """The text as a JSON object, or None."""
    try:
        loaded = json.loads(text)
    except ValueError:
        return None
    return loaded if isinstance(loaded, dict) else None


def parse_answer(code: int, out: str, err: str) -> dict[str, Any]:
    """The engine's one JSON line; anything else is a named error."""
    text = out.strip()
    payload = _json_object(text) or _json_object(text.splitlines()[-1] if text else "")
    if payload is None:
        tail = err.strip()[-TAIL_CHARS:] or out.strip()[-TAIL_CHARS:]
        raise BobError(f"bob: no JSON answer (exit {code}): {tail}")
    return payload


def check_version(binary: Path, folder: Path, home: Path) -> None:
    """``--version`` must answer ``bob 1.3`` on its first line."""
    code, out, err = _launch(binary, ["--version"], folder, home)
    first = out.strip().splitlines()[0].strip() if out.strip() else ""
    if code != 0 or first != VERSION_LINE:
        found = first or err.strip()[-TAIL_CHARS:] or f"exit {code}"
        raise BobError(f"bob: wrong engine version: want '{VERSION_LINE}', found '{found}'")


@contextmanager
def staged_engine(model: Path, home: Path, cwd: Path) -> Iterator[Path]:
    """Yield the private executable copy; the folder goes at the end of the verb.

    ``home`` is the scratch HOME of the caller and ``cwd`` the folder that holds
    the script, so ``--version`` runs with the same environment and working
    directory as every other engine call.
    """
    with tempfile.TemporaryDirectory(prefix="facet-bob-") as folder:
        binary = stage_binary(model, Path(folder))
        check_version(binary, cwd, home)
        yield binary


def evaluate(
    binary: Path,
    script: Path,
    home: Path,
    *,
    frames: int,
    fps: int | None = None,
    size: str | None = None,
    render: Path | None = None,
) -> dict[str, Any]:
    """``bob eval --json`` on the script; the JSON answer when it succeeded."""
    argv = ["eval", "--json", "--frames", str(frames)]
    if fps is not None:
        argv += ["--fps", str(fps)]
    if size is not None:
        argv += ["--size", size]
    if render is not None:
        argv += ["--render", str(render)]
    argv.append(str(script))
    code, out, err = _launch(binary, argv, script.parent, home)
    payload = parse_answer(code, out, err)
    if code != 0 or payload.get("ok") is not True:
        reason = payload.get("error") or f"exit {code}"
        raise BobError(f"bob: {reason}")
    return payload
