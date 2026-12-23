"""D2 binary resolution, source staging, and subprocess execution.

Resolves the pinned D2 0.12.0 binary in strict precedence:
1. ``D2_BIN`` environment override (explicit executable path).
2. Manifest model archive via ``req.model_path(MODEL_ID)`` — extracted once
   beside the archive (or under ``D2_HOME``) and guarded by a ``.sha256``
   marker so stale extractions are replaced automatically.
3. ``d2`` on ``PATH`` as a host fallback.

Every render runs with ``HOME`` pointed at an isolated scratch directory so
D2 never touches ``~/.facet``.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

MODEL_ID = "d2-0.12.0-linux-amd64"
BINARY_ENV = "D2_BIN"
HOME_ENV = "D2_HOME"
BINARY_NAME = "d2"
EXTRACT_DIRNAME = "_d2-0.12.0-linux-amd64"
MARKER_NAME = ".sha256"
BUILD_TIMEOUT_S = 120
PROBE_TIMEOUT_S = 15
LOG_TAIL_LINES = 40
FIX_HINT = "facet pull d2"


def _sha256(path: Path) -> str:
    """Hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_root(archive: Path) -> Path:
    """Where the tar.gz archive is unpacked: ``D2_HOME`` or beside the archive."""
    override = os.environ.get(HOME_ENV, "").strip()
    base = Path(override) if override else archive.parent
    return base / EXTRACT_DIRNAME


def _find_extracted_binary(root: Path) -> Path | None:
    """Locate the ``d2`` executable inside an unpacked archive directory."""
    for candidate in (root / BINARY_NAME, root / "bin" / BINARY_NAME):
        if candidate.is_file():
            return candidate
    for match in sorted(root.rglob(BINARY_NAME)):
        if match.is_file():
            return match
    return None


def _ensure_executable(path: Path) -> Path:
    """Ensure ``path`` has executable bits set."""
    if not os.access(path, os.X_OK):
        path.chmod(0o755)
    return path


def _unpack_tar_gz(archive: Path, root: Path, digest: str) -> Path:
    """Safely extract ``archive`` into ``root`` and record ``digest`` in ``.sha256``."""
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:gz") as bundle:
            bundle.extractall(root, filter="data")
    except (OSError, tarfile.TarError) as exc:
        raise RuntimeError(f"{archive}: cannot extract d2 archive: {exc}") from exc
    binary = _find_extracted_binary(root)
    if binary is None:
        raise RuntimeError(f"{archive}: archive contains no {BINARY_NAME} executable")
    _ensure_executable(binary)
    (root / MARKER_NAME).write_text(f"{digest}\n", encoding="utf-8")
    return binary


def _resolve_model_path(req: Any) -> Path | None:
    """Resolve ``MODEL_ID`` via ``req.model_path``, unpacking tar.gz if needed."""
    try:
        candidate = Path(req.model_path(MODEL_ID))
    except (AttributeError, KeyError):
        return None
    if not candidate.is_file():
        return None
    if candidate.name.endswith(".tar.gz") or candidate.suffix == ".gz":
        digest = _sha256(candidate)
        root = _extract_root(candidate)
        marker = root / MARKER_NAME
        existing = _find_extracted_binary(root)
        if (
            existing is not None
            and marker.is_file()
            and marker.read_text(encoding="utf-8").strip() == digest
        ):
            return _ensure_executable(existing)
        return _unpack_tar_gz(candidate, root, digest)
    return _ensure_executable(candidate)


def resolve_binary(req: Any) -> Path:
    """Resolve the D2 executable: ``D2_BIN`` -> model archive -> ``PATH``."""
    explicit = os.environ.get(BINARY_ENV, "").strip()
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return _ensure_executable(candidate)
        raise RuntimeError(f"{BINARY_ENV} names no file: {explicit}")
    from_model = _resolve_model_path(req)
    if from_model is not None:
        return from_model
    on_path = shutil.which(BINARY_NAME)
    if on_path:
        return Path(on_path)
    raise RuntimeError(
        f"d2 binary not found (checked {BINARY_ENV}, {MODEL_ID}, and PATH); fix: {FIX_HINT}"
    )


def _is_out_dir(entry: Path, out_dir: Path) -> bool:
    """Whether ``entry`` is the runner's output directory and must not be copied."""
    try:
        return entry.resolve() == out_dir.resolve()
    except OSError:
        return False


@contextmanager
def stage_sources(main: Path, out_dir: Path) -> Iterator[tuple[Path, Path]]:
    """Copy ``main`` and its sibling assets into a scratch build directory."""
    if not main.is_file():
        raise ValueError(f"source: {main} is not a file")
    source_dir = main.parent
    with tempfile.TemporaryDirectory(prefix="d2-stage-") as folder:
        stage = Path(folder)
        for entry in source_dir.iterdir():
            if _is_out_dir(entry, out_dir):
                continue
            target = stage / entry.name
            if entry.is_dir():
                shutil.copytree(entry, target, dirs_exist_ok=True)
            elif entry.is_file():
                shutil.copy2(entry, target)
        yield stage, stage / main.name


@contextmanager
def scratch_home() -> Iterator[Path]:
    """Yield an isolated ``HOME`` directory with a long random name."""
    parent = Path(tempfile.gettempdir())
    name = f"d2-home-scratch-{secrets.token_hex(8)}"
    home = parent / name
    home.mkdir(parents=True, exist_ok=True)
    try:
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


def tail_lines(text: str, limit: int = LOG_TAIL_LINES) -> str:
    """Trailing lines of process output for concise error messages."""
    return "\n".join(text.strip().splitlines()[-limit:])


def run_d2(
    binary: Path,
    args: Sequence[str],
    cwd: Path,
    *,
    timeout_s: int = BUILD_TIMEOUT_S,
) -> subprocess.CompletedProcess[str]:
    """Run ``binary`` with ``args`` inside ``cwd`` and a scratch ``HOME``."""
    env = dict(os.environ)
    with scratch_home() as home:
        env["HOME"] = str(home)
        try:
            return subprocess.run(
                [str(binary), *args],
                cwd=str(cwd),
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_s,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"d2 {args[0] if args else ''} cannot run: {exc}") from exc
