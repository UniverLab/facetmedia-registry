"""Verified-clip cache for the voicestudio package.

Clips live under ``<FACET_HOME|~/.facet>/data/voicestudio/clip-cache``. Only
clips that passed verification when produced are stored. Lookup touches mtime;
store evicts oldest by mtime so the cache stays at or below 1 GiB.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

CAP_BYTES = 1024 * 1024 * 1024


def _home() -> Path:
    return Path(os.environ.get("FACET_HOME") or str(Path.home() / ".facet"))


def cache_dir() -> Path:
    return _home() / "data" / "voicestudio" / "clip-cache"


def enabled(params: dict[str, Any]) -> bool:
    return bool(params.get("cache", True))


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def key(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def attempt_key(
    clip: dict[str, Any],
    seed: int | None,
    tool_version: str,
) -> str:
    return key(
        {
            "tool_version": tool_version,
            "model": clip["model"],
            "voice": clip["voice"],
            "text": clip["text"],
            "language": clip["language"],
            "num_step": clip.get("num_step"),
            "guidance_scale": clip.get("guidance_scale"),
            "seed": None if seed is None else int(seed),
        }
    )


def _path(digest: str) -> Path:
    return cache_dir() / f"{digest}.wav"


def lookup(digest: str, dest: Path) -> bool:
    """Copy a cached clip to ``dest`` if present, touching its mtime. Return hit."""
    src = _path(digest)
    if not src.is_file():
        return False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        os.utime(src, None)
    except OSError:
        return False
    return True


def _evict(folder: Path) -> None:
    try:
        entries = [p for p in folder.iterdir() if p.is_file()]
    except OSError:
        return
    sized: list[tuple[float, int, Path]] = []
    total = 0
    for path in entries:
        try:
            st = path.stat()
        except OSError:
            continue
        sized.append((st.st_mtime, st.st_size, path))
        total += st.st_size
    if total <= CAP_BYTES:
        return
    sized.sort(key=lambda item: (item[0], item[2].name))
    for _mtime, size, path in sized:
        if total <= CAP_BYTES:
            break
        try:
            path.unlink()
            total -= size
        except OSError:
            continue


def store(digest: str, src: Path) -> None:
    """Store ``src`` in the cache and enforce the 1 GiB cap."""
    folder = cache_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, _path(digest))
    except OSError:
        return
    _evict(folder)


def verify_cache_path() -> Path:
    """The passing-verification record, beside the clip cache."""
    return _home() / "data" / "voicestudio" / "verify-cache.json"


def verify_key(path: Path) -> str:
    """The cache key of one verification: the sha256 of the file bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_cached(path: Path, verifier: str) -> dict[str, Any] | None:
    """Stored passing metrics for these exact file bytes, else None.

    A hit needs the same verifier and a passing record: a changed file
    hashes differently and a changed verifier never matches, so both
    re-transcribe. Never fails: a missing or broken record means verify.
    """
    try:
        cached = json.loads(verify_cache_path().read_text(encoding="utf-8"))
        if not isinstance(cached, dict):
            return None
        record = cached.get(verify_key(path))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    if record.get("verifier") != verifier or record.get("passed") is not True:
        return None
    metrics = record.get("metrics")
    return metrics if isinstance(metrics, dict) else None


def verify_store(path: Path, record: dict[str, Any]) -> None:
    """Remember one passing verification under the file's sha256. Never fails."""
    tmp_path: Path | None = None
    try:
        cache_path = verify_cache_path()
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = {}
        if not isinstance(cached, dict):
            cached = {}
        cached[verify_key(path)] = record
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
        tmp_path.write_text(json.dumps(cached, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp_path, cache_path)
    except (OSError, TypeError):
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return
