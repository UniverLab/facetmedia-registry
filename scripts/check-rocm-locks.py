"""Fail when a package's ROCm lock pins a distribution no index serves with that hash.

For every ``packages/<name>/`` whose ``package.toml`` has ``[engine.server.amd]``,
the file named by its ``lock`` key must hold only ``name==version`` entries, each
with at least one ``--hash=sha256:`` line. At least one hash of an entry must be
the sha256 of a file of exactly that version on one of two indexes: the package's
``index_url`` and ``https://pypi.org/simple/``. Both indexes are checked, so a
hash found on either one passes.

Index pages are read from their simple API (``Accept:
application/vnd.pypi.simple.v1+json``). An index that answers HTML (PEP 503), as
download.pytorch.org does, is read from its anchors. A 404 is an empty index. No
wheel is downloaded.

Exits 1 on any failure, printing one line per failure with the package, the
distribution, the version and the index that lacked it. Stdlib only.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PYPI_INDEX = "https://pypi.org/simple/"
ACCEPT = "application/vnd.pypi.simple.v1+json"
FETCH_TIMEOUT = 60.0
HTTP_NOT_FOUND = 404
WHEEL_MIN_FIELDS = 5
USER_AGENT = "facetmedia-registry-check-rocm-locks"
HASH_PREFIX = "--hash=sha256:"
SDIST_EXTENSIONS = (".tar.gz", ".tar.bz2", ".tar.xz", ".zip")
REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
HTML_HREF = re.compile(r'href="([^"]+)"')
HTML_SHA256 = re.compile(r"sha256=([0-9a-f]{64})")

# One index page: (file name, sha256 digests of that file).
Page = list[tuple[str, set[str]]]
# Returns the page body, or None when the index has no such distribution (404).
Fetch = Callable[[str], str | None]


@dataclass(frozen=True)
class Pin:
    name: str
    version: str
    hashes: tuple[str, ...]


def fetch_index(url: str) -> str | None:
    """Return the index page at ``url``; None when it is absent (404)."""
    request = urllib.request.Request(url, headers={"Accept": ACCEPT, "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        if error.code == HTTP_NOT_FOUND:
            return None
        raise


def _logical_lines(text: str) -> list[str]:
    """Join backslash-continued lines, as pip writes them."""
    return text.replace("\\\n", " ").splitlines()


def _split_entries(text: str) -> list[tuple[str, list[str]]]:
    """Return each requirement token with the hash tokens that follow it."""
    entries: list[tuple[str, list[str]]] = []
    for line in _logical_lines(text):
        tokens = line.split()
        if not tokens or tokens[0].startswith("#"):
            continue
        if not tokens[0].startswith("--"):
            entries.append((tokens.pop(0), []))
        for token in tokens:
            if token.startswith(HASH_PREFIX) and entries:
                entries[-1][1].append(token[len(HASH_PREFIX) :])
    return entries


def parse_lock(text: str) -> tuple[list[Pin], list[str]]:
    """Return the valid pins of a lock file and the problems found in it."""
    pins: list[Pin] = []
    problems: list[str] = []
    for requirement, hashes in _split_entries(text):
        match = REQUIREMENT.match(requirement.split(";", 1)[0].strip())
        if match is None:
            problems.append(f"{requirement} is not pinned as name==version")
            continue
        if not hashes or not all(SHA256.match(digest) for digest in hashes):
            problems.append(f"{match[1]}=={match[2]} has no valid --hash=sha256: line")
            continue
        pins.append(Pin(match[1], match[2], tuple(hashes)))
    return pins, problems


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def file_version(filename: str) -> str | None:
    """Return the version a wheel or sdist file name carries, None when it has none."""
    if filename.endswith(".whl"):
        parts = filename[: -len(".whl")].split("-")
        return parts[1] if len(parts) >= WHEEL_MIN_FIELDS else None
    for extension in SDIST_EXTENSIONS:
        if filename.endswith(extension):
            _, separator, version = filename[: -len(extension)].rpartition("-")
            return version if separator else None
    return None


def _json_files(data: Any) -> Page:
    files: Page = []
    for entry in data.get("files", []) if isinstance(data, dict) else []:
        digest = entry.get("hashes", {}).get("sha256")
        if isinstance(entry.get("filename"), str) and isinstance(digest, str):
            files.append((entry["filename"], {digest}))
    return files


def _html_files(body: str) -> Page:
    files: Page = []
    for href in HTML_HREF.findall(body):
        link, _, fragment = html.unescape(href).partition("#")
        digest = HTML_SHA256.search(fragment)
        if digest is not None:
            filename = urllib.parse.unquote(link.rsplit("/", 1)[-1])
            files.append((filename, {digest[1]}))
    return files


def parse_page(body: str) -> Page:
    """Return the (file name, sha256) pairs of an index page, JSON or HTML."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return _html_files(body)
    return _json_files(data)


def _distribution_url(index_url: str, name: str) -> str:
    return f"{index_url.rstrip('/')}/{normalize(name)}/"


def _load_page(url: str, fetch: Fetch, cache: dict[str, Page]) -> Page:
    if url not in cache:
        body = fetch(url)
        cache[url] = [] if body is None else parse_page(body)
    return cache[url]


def _hashes_of_version(page: Page, version: str) -> set[str]:
    return {
        digest
        for filename, digests in page
        if file_version(filename) == version
        for digest in digests
    }


def pin_failures(
    package: str, pin: Pin, indexes: list[str], fetch: Fetch, cache: dict[str, Page]
) -> list[str]:
    """Return the failure for one pin whose hashes are not on the indexes; empty when all are."""
    found: set[str] = set()
    details: list[str] = []
    for index in indexes:
        url = _distribution_url(index, pin.name)
        try:
            page = _load_page(url, fetch, cache)
        except OSError as error:
            details.append(f"{index} could not be read ({error})")
            continue
        same_version = _hashes_of_version(page, pin.version)
        if not same_version:
            details.append(f"{index} has no file of version {pin.version}")
        found |= same_version
    if any(digest in found for digest in pin.hashes):
        return []
    return [
        f"{package}: {pin.name}=={pin.version} has no hash on any index: "
        f"{', '.join(pin.hashes)} ({'; '.join(details)})"
    ]


def lock_failures(
    package: str, package_dir: Path, amd: dict[str, Any], fetch: Fetch, cache: dict[str, Page]
) -> list[str]:
    """Return the failures of one package's ROCm lock; empty when it passes."""
    lock_name = amd.get("lock")
    index_url = amd.get("index_url")
    if not isinstance(lock_name, str) or not isinstance(index_url, str):
        return [f"{package}: [engine.server.amd] needs lock and index_url"]
    try:
        text = (package_dir / lock_name).read_text(encoding="utf-8")
    except OSError as error:
        return [f"{package}: cannot read {lock_name}: {error}"]
    pins, problems = parse_lock(text)
    failures = [f"{package}: {problem}" for problem in problems]
    for pin in pins:
        failures += pin_failures(package, pin, [index_url, PYPI_INDEX], fetch, cache)
    return failures


def _amd_table(package_dir: Path) -> dict[str, Any] | None:
    """Return the ``[engine.server.amd]`` table of a package, None when it has none."""
    if not package_dir.is_dir():
        return None
    try:
        with (package_dir / "package.toml").open("rb") as handle:
            manifest = tomllib.load(handle)
    except FileNotFoundError:
        return None
    amd = manifest.get("engine", {}).get("server", {}).get("amd")
    return amd if isinstance(amd, dict) else None


def check_all(root: Path, fetch: Fetch) -> list[str]:
    """Return the failures of every package under ``packages/`` that has a ROCm lock."""
    cache: dict[str, Page] = {}
    failures: list[str] = []
    for package_dir in sorted((root / "packages").iterdir()):
        amd = _amd_table(package_dir)
        if amd is not None:
            failures += lock_failures(package_dir.name, package_dir, amd, fetch, cache)
    return failures


def main(argv: list[str] | None = None, fetch: Fetch = fetch_index) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    args = parser.parse_args(argv)
    failures = check_all(args.root, fetch)
    for line in failures:
        print(line, file=sys.stderr)
    if failures:
        return 1
    print("rocm locks: every pinned version has a hash on its package's index or on PyPI")
    return 0


if __name__ == "__main__":
    sys.exit(main())
