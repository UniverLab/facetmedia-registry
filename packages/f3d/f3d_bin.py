"""F3D binary resolution, format table, source staging, and subprocess execution.

Resolves the pinned F3D 4.0.1 binary in strict precedence:
1. ``F3D_BIN`` environment override (explicit executable path).
2. Manifest model archive via ``req.model_path(MODEL_ID)`` — extracted once
   beside the archive (or under ``F3D_HOME``) and guarded by a ``.sha256``
   marker so stale extractions are replaced automatically.
3. ``f3d`` on ``PATH`` as a host fallback.

Every render runs with ``HOME`` and ``XDG_*`` pointed at an isolated scratch
directory so F3D never touches ``~/.facet`` or user config/cache state.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODEL_ID = "f3d-4.0.1-linux-x86_64"
BINARY_ENV = "F3D_BIN"
HOME_ENV = "F3D_HOME"
BACKEND_ENV = "F3D_RENDERING_BACKEND"
BINARY_NAME = "f3d"
ARCHIVE_SUBDIR = "F3D-4.0.1-Linux-x86_64"
EXTRACT_DIRNAME = "_f3d-4.0.1-linux-x86_64"
MARKER_NAME = ".sha256"
BUILD_TIMEOUT_S = 120
PROBE_TIMEOUT_S = 15
LOG_TAIL_LINES = 40
FIX_HINT = "facet pull f3d"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class FormatSpec:
    """F3D reader, plugin, family, and stdin-streaming metadata for one suffix."""

    family: str
    reader: str
    plugin: str
    streamable: bool


@dataclass(frozen=True)
class RenderOptions:
    """Render geometry and viewport flags passed to F3D."""

    width: int
    height: int
    up: str
    background: str


FORMAT_SPECS: dict[str, FormatSpec] = {
    ".glb": FormatSpec(family="gltf", reader="GLB", plugin="native", streamable=True),
    ".gltf": FormatSpec(family="gltf", reader="GLTF", plugin="native", streamable=True),
    ".step": FormatSpec(family="step", reader="STEP", plugin="occt", streamable=True),
    ".stp": FormatSpec(family="step", reader="STEP", plugin="occt", streamable=True),
    ".stl": FormatSpec(family="stl", reader="STL", plugin="native", streamable=True),
    ".obj": FormatSpec(family="obj", reader="OBJ", plugin="native", streamable=True),
    ".fcstd": FormatSpec(family="fcstd", reader="FCStd", plugin="occt", streamable=True),
    ".ifc": FormatSpec(family="ifc", reader="IFC", plugin="webifc", streamable=True),
    ".las": FormatSpec(family="pointcloud", reader="LAS", plugin="pdal", streamable=False),
    ".laz": FormatSpec(family="pointcloud", reader="LAS", plugin="pdal", streamable=False),
}


def format_spec(source: Path) -> FormatSpec:
    """Look up the :class:`FormatSpec` for ``source`` or raise ``ValueError``."""
    suffix = source.suffix.lower()
    spec = FORMAT_SPECS.get(suffix)
    if spec is None:
        supported = ", ".join(sorted(FORMAT_SPECS))
        raise ValueError(f"source: unsupported extension {source.suffix!r} (expected {supported})")
    return spec


def _sha256(path: Path) -> str:
    """Hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_root(archive: Path) -> Path:
    """Where the tar.xz archive is unpacked: ``F3D_HOME`` or beside the archive."""
    override = os.environ.get(HOME_ENV, "").strip()
    base = Path(override) if override else archive.parent
    return base / EXTRACT_DIRNAME


def _find_extracted_binary(root: Path) -> Path | None:
    """Locate the ``f3d`` executable inside an unpacked archive directory."""
    for candidate in (
        root / "bin" / BINARY_NAME,
        root / ARCHIVE_SUBDIR / "bin" / BINARY_NAME,
        root / BINARY_NAME,
    ):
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


def _unpack_tar_xz(archive: Path, root: Path, digest: str) -> Path:
    """Safely extract ``archive`` into ``root`` and record ``digest`` in ``.sha256``."""
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:xz") as bundle:
            bundle.extractall(root, filter="data")
    except (OSError, tarfile.TarError) as exc:
        raise RuntimeError(f"{archive}: cannot extract f3d archive: {exc}") from exc
    binary = _find_extracted_binary(root)
    if binary is None:
        raise RuntimeError(f"{archive}: archive contains no {BINARY_NAME} executable")
    _ensure_executable(binary)
    (root / MARKER_NAME).write_text(f"{digest}\n", encoding="utf-8")
    return binary


def _resolve_model_path(req: Any) -> Path | None:
    """Resolve ``MODEL_ID`` via ``req.model_path``, unpacking tar.xz if needed."""
    try:
        candidate = Path(req.model_path(MODEL_ID))
    except (AttributeError, KeyError):
        return None
    if not candidate.is_file():
        return None
    if candidate.name.endswith(".tar.xz") or candidate.suffix == ".xz":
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
        return _unpack_tar_xz(candidate, root, digest)
    return _ensure_executable(candidate)


def resolve_binary(req: Any) -> Path:
    """Resolve the F3D executable: ``F3D_BIN`` -> model archive -> ``PATH``."""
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
        f"f3d binary not found (checked {BINARY_ENV}, {MODEL_ID}, and PATH); fix: {FIX_HINT}"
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
    with tempfile.TemporaryDirectory(prefix="f3d-stage-") as folder:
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
def scratch_env() -> Iterator[dict[str, str]]:
    """Build an isolated subprocess environment with scratch ``HOME`` and ``XDG_*``."""
    parent = Path(tempfile.gettempdir())
    root = parent / f"f3d-home-scratch-{secrets.token_hex(8)}"
    config = root / "config"
    cache = root / "cache"
    data = root / "data"
    state = root / "state"
    for folder in (root, config, cache, data, state):
        folder.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["HOME"] = str(root)
    env["XDG_CONFIG_HOME"] = str(config)
    env["XDG_CACHE_HOME"] = str(cache)
    env["XDG_DATA_HOME"] = str(data)
    env["XDG_STATE_HOME"] = str(state)
    try:
        yield env
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _gltf_has_external_uris(source: Path) -> bool:
    """Whether a ``.gltf`` JSON references external buffers or images."""
    try:
        doc = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(doc, dict):
        return False
    for section in ("buffers", "images"):
        entries = doc.get(section)
        if not isinstance(entries, list):
            continue
        for item in entries:
            uri = item.get("uri") if isinstance(item, dict) else None
            if isinstance(uri, str) and uri.strip() and not uri.startswith("data:"):
                return True
    return False


def _obj_has_external_assets(source: Path) -> bool:
    """Whether a ``.obj`` file declares ``mtllib`` or sits beside a matching ``.mtl``."""
    if source.with_suffix(".mtl").is_file():
        return True
    try:
        with source.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                stripped = line.lstrip().lower()
                if stripped.startswith(("mtllib ", "mtllib\t")):
                    return True
    except OSError:
        return False
    return False


def needs_staging(source: Path, spec: FormatSpec) -> bool:
    """Return ``True`` when F3D must read ``source`` from a staged directory."""
    if not spec.streamable:
        return True
    suffix = source.suffix.lower()
    if suffix == ".gltf":
        return _gltf_has_external_uris(source)
    if suffix == ".obj":
        return _obj_has_external_assets(source)
    return False


def rendering_backend() -> str:
    """Headless rendering backend: ``F3D_RENDERING_BACKEND`` or ``auto``."""
    value = os.environ.get(BACKEND_ENV, "").strip()
    return value or "auto"


def build_render_args(spec: FormatSpec, options: RenderOptions, input_arg: str) -> list[str]:
    """Assemble deterministic headless F3D CLI flags for one render."""
    args = [
        "--output=-",
        "--no-config",
        "--no-cache",
        f"--resolution={options.width},{options.height}",
        f"--up={options.up}",
        f"--rendering-backend={rendering_backend()}",
        f"--force-reader={spec.reader}",
    ]
    if spec.plugin != "native":
        args.append(f"--load-plugins={spec.plugin}")
    if options.background == "transparent":
        args.append("--no-background")
    args.append(input_arg)
    return args


def tail_lines(text: str, limit: int = LOG_TAIL_LINES) -> str:
    """Trailing lines of process output for concise error messages."""
    return "\n".join(text.strip().splitlines()[-limit:])


def _run_bytes(
    binary: Path,
    args: Sequence[str],
    cwd: Path,
    *,
    stdin_bytes: bytes | None,
    timeout_s: int,
) -> subprocess.CompletedProcess[bytes]:
    """Invoke ``binary`` inside ``scratch_env()`` returning raw byte streams."""
    with scratch_env() as env:
        try:
            return subprocess.run(
                [str(binary), *args],
                cwd=str(cwd),
                env=env,
                input=stdin_bytes,
                capture_output=True,
                text=False,
                check=False,
                timeout=timeout_s,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"f3d {args[0] if args else ''} cannot run: {exc}") from exc


def run_f3d(
    binary: Path,
    source: Path,
    out_dir: Path,
    options: RenderOptions,
    *,
    timeout_s: int = BUILD_TIMEOUT_S,
) -> bytes:
    """Render ``source`` headlessly with F3D and return validated PNG stdout bytes."""
    spec = format_spec(source)
    if needs_staging(source, spec):
        with stage_sources(source, out_dir) as (stage, staged_main):
            args = build_render_args(spec, options, staged_main.name)
            done = _run_bytes(binary, args, stage, stdin_bytes=None, timeout_s=timeout_s)
    else:
        payload = source.read_bytes()
        args = build_render_args(spec, options, "-")
        done = _run_bytes(binary, args, source.parent, stdin_bytes=payload, timeout_s=timeout_s)
    if done.returncode != 0:
        err = done.stderr.decode("utf-8", errors="replace")
        out = done.stdout.decode("utf-8", errors="replace")
        tail = tail_lines(f"{out}\n{err}")
        raise RuntimeError(f"f3d render failed (exited {done.returncode}):\n{tail}")
    if not done.stdout.startswith(PNG_MAGIC):
        raise RuntimeError("f3d stdout did not produce valid PNG bytes")
    return done.stdout


def probe_f3d(
    binary: Path,
    args: Sequence[str],
    cwd: Path,
    *,
    timeout_s: int = PROBE_TIMEOUT_S,
) -> subprocess.CompletedProcess[str]:
    """Run a non-render F3D probe command (e.g. ``--version``, ``--list-readers``)."""
    done = _run_bytes(binary, args, cwd, stdin_bytes=None, timeout_s=timeout_s)
    return subprocess.CompletedProcess(
        args=done.args,
        returncode=done.returncode,
        stdout=done.stdout.decode("utf-8", errors="replace"),
        stderr=done.stderr.decode("utf-8", errors="replace"),
    )
