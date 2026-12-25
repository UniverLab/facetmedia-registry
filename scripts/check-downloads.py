"""Fail when a download pinned by a listed package answers 404 or 410.

Reads ``index.toml`` under ``--root`` and, for every package it names, the
``packages/<name>/package.toml``. Every ``url`` that sits in the same TOML
table as a ``sha256`` key is a pinned download. Each distinct URL is probed
with HEAD (GET when HEAD answers 404, 405, 410 or 501); redirects are followed
at most five times. 404 and 410 are failures; 401 and 403 are "gated" on
Hugging Face hosts only; every other non-2xx/3xx answer, and a persistent
connection error, is a warning. A listed name without a readable manifest is
a failure. Exits 1 on any failure, 2 when ``index.toml`` is missing.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
import urllib.error
import urllib.request
from collections import Counter
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

MAX_REDIRECTS = 5
ATTEMPTS = 2
DEFAULT_TIMEOUT = 20.0
USER_AGENT = "facetmedia-registry-check-downloads"
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
FALLBACK_TO_GET = frozenset({404, 405, 410, 501})
GATED_CODES = frozenset({401, 403})
FAIL_CODES = frozenset({404, 410})
SERVER_ERROR_FLOOR = 500
CLIENT_ERROR_FLOOR = 400


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Let redirects surface as HTTPError so they can be followed by hand."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def load_index(root: Path) -> list[str]:
    """Return the names of the listed packages, deduplicated, in index order."""
    with (root / "index.toml").open("rb") as handle:
        data = tomllib.load(handle)
    names: list[str] = []
    for entry in data.get("packages", []):
        name = entry.get("name")
        if isinstance(name, str) and name not in names:
            names.append(name)
    return names


def collect_pins(node: Any) -> list[str]:
    """Return every ``url`` found in a table that also holds a ``sha256`` key."""
    urls: list[str] = []
    if isinstance(node, dict):
        if isinstance(node.get("url"), str) and "sha256" in node:
            urls.append(node["url"])
        for value in node.values():
            urls.extend(collect_pins(value))
    elif isinstance(node, list):
        for value in node:
            urls.extend(collect_pins(value))
    return urls


def _read_manifest(root: Path, name: str) -> Any | None:
    path = root / "packages" / name / "package.toml"
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return None


def gather(root: Path, names: list[str]) -> tuple[dict[str, list[str]], list[str]]:
    """Map each pinned URL to the packages that pin it; list names with no manifest."""
    pins: dict[str, list[str]] = {}
    missing: list[str] = []
    for name in names:
        manifest = _read_manifest(root, name)
        if manifest is None:
            missing.append(name)
            continue
        for url in collect_pins(manifest):
            owners = pins.setdefault(url, [])
            if name not in owners:
                owners.append(name)
    return pins, missing


def _once(method: str, url: str, timeout: float) -> tuple[int | str, str | None]:
    """Send one request without reading its body; return (status or error, Location)."""
    request = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.headers.get("Location")
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.headers.get("Location")
        finally:
            error.close()
    except (OSError, HTTPException) as error:
        return f"error: {type(error).__name__}", None


def _follow(method: str, url: str, timeout: float) -> int | str:
    """Follow redirects by hand, at most MAX_REDIRECTS of them."""
    for _hop in range(MAX_REDIRECTS + 1):
        status, location = _once(method, url, timeout)
        if not isinstance(status, int) or status not in REDIRECT_CODES:
            return status
        if not location:
            return "redirect-no-location"
        url = urljoin(url, location)
    return "redirect-limit"


def _is_retryable(result: int | str) -> bool:
    if isinstance(result, str):
        return result.startswith("error")
    return result >= SERVER_ERROR_FLOOR


def _with_retry(method: str, url: str, timeout: float) -> int | str:
    result: int | str = "unreached"
    for _attempt in range(ATTEMPTS):
        result = _follow(method, url, timeout)
        if not _is_retryable(result):
            break
    return result


def fetch(url: str, timeout: float) -> int | str:
    """Return the final status of a URL: HEAD first, then GET where HEAD refuses."""
    status = _with_retry("HEAD", url, timeout)
    if isinstance(status, int) and status in FALLBACK_TO_GET:
        status = _with_retry("GET", url, timeout)
    return status


def _is_huggingface(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    return host == "huggingface.co" or host.endswith(".huggingface.co")


def classify(url: str, status: int | str) -> str:
    """Return one of ok, gated, fail or warn for a URL and its final status."""
    if isinstance(status, str):
        return "warn"
    if status < CLIENT_ERROR_FLOOR:
        return "ok"
    if status in FAIL_CODES:
        return "fail"
    if status in GATED_CODES and _is_huggingface(url):
        return "gated"
    return "warn"


def _check_urls(pins: dict[str, list[str]], timeout: float) -> Counter[str]:
    counts: Counter[str] = Counter()
    for url, owners in pins.items():
        status = fetch(url, timeout)
        verdict = classify(url, status)
        counts[verdict] += 1
        if verdict == "fail":
            print(f"FAIL {status} {url} ({', '.join(owners)})")
        elif verdict == "warn":
            print(f"WARN {status} {url} ({', '.join(owners)})")
    return counts


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path("."), help="registry root")
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds per request"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    root: Path = args.root
    if not (root / "index.toml").is_file():
        print(f"check-downloads: no index.toml under {root}", file=sys.stderr)
        return 2
    try:
        names = load_index(root)
    except tomllib.TOMLDecodeError as error:
        print(f"check-downloads: index.toml is not valid TOML: {error}", file=sys.stderr)
        return 2
    pins, missing = gather(root, names)
    for name in missing:
        print(f"FAIL missing-manifest {name}")
    counts = _check_urls(pins, args.timeout)
    failures = counts["fail"] + len(missing)
    print(
        f"summary: ok={counts['ok']} gated={counts['gated']} "
        f"warnings={counts['warn']} failures={failures}"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
