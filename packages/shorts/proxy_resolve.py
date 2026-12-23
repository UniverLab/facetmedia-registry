"""Resolve stock proxies to their heavy files at render time.

The edit bench cuts with lightweight proxies — 720p video, sample stills —
and each proxy travels with its ficha: the origin and licence of the heavy
file it stands in for. The final render swaps every proxy for the heavy
file its ficha names and fails when the heavy is missing or its origin
(``provider``, ``remote_id``) differs from the registered download. The
comparison is of origin, never of bytes, because the proxy is lightweight
by definition.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


class ProxyError(ValueError):
    """A proxy whose ficha cannot reach its heavy file."""


def _ficha_path(media: Path) -> Path:
    """The stock record beside a media file."""
    return Path(f"{media}.facet.json")


def _load_ficha(media: Path) -> dict[str, Any]:
    """The parsed stock ficha beside a media file, refused when unreadable."""
    try:
        record = json.loads(_ficha_path(media).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProxyError(f"{media.name}: the proxy ficha cannot be read: {exc}") from exc
    if not isinstance(record, dict):
        raise ProxyError(f"{media.name}: the proxy ficha is not an object")
    return record


def _heavy_name(heavy_url: str, remote_id: str) -> str:
    """The heavy file name: the URL's base name, or the remote id."""
    stem = urlsplit(heavy_url).path.rsplit("/", 1)[-1]
    if not stem:
        stem = f"stock-{remote_id}"
    if "." not in stem:
        stem = f"{stem}.bin"
    return stem


def _require_heavy(proxy: Path, piece_dir: Path) -> Path:
    """The heavy file a proxy ficha names, or the input unchanged.

    Plain media without a proxy ficha pass through, so editing keeps the
    proxy; a proxy resolves to the heavy file in the piece directory. The
    heavy fails when it is missing, when its ficha is missing or shapeless,
    or when its ``provider``/``remote_id`` differ from the registered
    download — origin, never bytes.
    """
    if not _ficha_path(proxy).is_file():
        return proxy
    record = _load_ficha(proxy)
    if record.get("proxy") is not True:
        return proxy
    provenance = record.get("provenance")
    if not isinstance(provenance, dict):
        raise ProxyError(f"{proxy.name}: the proxy ficha has no provenance")
    heavy_url = provenance.get("heavy_url")
    if not isinstance(heavy_url, str) or not heavy_url:
        raise ProxyError(f"{proxy.name}: the proxy ficha names no heavy file")
    heavy = piece_dir / _heavy_name(heavy_url, str(provenance.get("remote_id") or ""))
    if not heavy.is_file():
        raise ProxyError(
            f"{proxy.name}: the heavy file is missing: fetch {heavy.name} before the final render"
        )
    try:
        heavy_record = json.loads(Path(f"{heavy}.facet.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProxyError(f"{proxy.name}: the heavy ficha cannot be read: {exc}") from exc
    heavy_provenance = heavy_record.get("provenance") if isinstance(heavy_record, dict) else None
    if not isinstance(heavy_provenance, dict):
        raise ProxyError(f"{proxy.name}: the heavy ficha has no provenance")
    if heavy_provenance.get("provider") != provenance.get("provider") or str(
        heavy_provenance.get("remote_id")
    ) != str(provenance.get("remote_id")):
        raise ProxyError(
            f"{proxy.name}: the heavy file is not the registered download "
            f"({heavy_provenance.get('provider')}/{heavy_provenance.get('remote_id')} "
            f"instead of {provenance.get('provider')}/{provenance.get('remote_id')})"
        )
    return heavy


def _collect_fichas(visuals: Sequence[Path]) -> list[dict[str, Any]]:
    """The stock fichas beside the visuals: origin and licence each.

    Visuals without a ficha are skipped, so plain media verify as before;
    a ficha that cannot be read fails instead of passing silently.
    """
    fichas: list[dict[str, Any]] = []
    for visual in visuals:
        if not _ficha_path(visual).is_file():
            continue
        record = _load_ficha(visual)
        provenance = record.get("provenance")
        if not isinstance(provenance, dict):
            provenance = {}
        licence = record.get("license")
        if not isinstance(licence, dict):
            licence = {}
        fichas.append(
            {
                "file": visual.name,
                "provider": provenance.get("provider"),
                "remote_id": provenance.get("remote_id"),
                "page_url": provenance.get("page_url"),
                "spdx": licence.get("spdx"),
                "proxy": record.get("proxy") is True,
            }
        )
    return fichas
