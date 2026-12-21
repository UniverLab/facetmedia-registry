"""Run the pinned Sculta binary on a Sculta-Pipe script, without a shell.

``run_pipe`` is the only place this package spawns the engine: the argument
vector is passed as a list (never through a shell), the pipe script travels
on stdin exactly as ``sculta eval`` documents, and the only environment
override is ``FACET_HOME`` pointing at caller-provided scratch, so nothing
under ``~/.facet`` is ever touched. A non-zero exit, a timeout or an
unparseable launch becomes a ``ScultaError`` carrying the stderr tail.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path

#: The stderr tail a failed sculta call reports.
TAIL_CHARS = 2000
#: A watertight part evaluates in milliseconds; two minutes is already broken.
TIMEOUT_S = 120.0


class ScultaError(RuntimeError):
    """The engine failed: missing binary, timeout or a non-zero exit."""


def _tail(text: str | None) -> str:
    """The last TAIL_CHARS of the engine's stderr, stripped."""
    return (text or "")[-TAIL_CHARS:].strip()


def run_pipe(
    binary: Path,
    argv: Sequence[str],
    pipe: bytes,
    facet_home: Path,
    timeout_s: float = TIMEOUT_S,
) -> subprocess.CompletedProcess[str]:
    """Run ``binary`` with ``argv`` on the pipe script, returning the output.

    ``argv`` holds the full argument vector without the executable; ``pipe``
    is fed on stdin; ``facet_home`` is the scratch ``FACET_HOME`` the engine
    sees. Raises ``ScultaError`` when the binary is missing, times out or
    exits non-zero.
    """
    if not binary.is_file():
        raise ScultaError(f"sculta binary not found: {binary}")
    try:
        text = pipe.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ScultaError(f"sculta pipe script is not UTF-8 text: {exc}") from exc
    env = {**os.environ, "FACET_HOME": str(facet_home)}
    try:
        done = subprocess.run(
            [str(binary), *argv],
            input=text,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
            start_new_session=True,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise ScultaError(f"sculta timed out after {timeout_s:g}s: {_tail(exc.stderr)}") from exc
    except OSError as exc:
        raise ScultaError(f"sculta failed to launch {binary}: {exc}") from exc
    if done.returncode != 0:
        raise ScultaError(f"sculta exited {done.returncode}: {_tail(done.stderr)}")
    return done
