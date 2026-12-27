"""Fail when a ComfyUI-backed package maps a diffusion model to a missing class.

For every ``packages/<name>/`` whose ``package.toml`` has ``[engine.server]``
and whose ``flows/`` load a model through ``UNETLoader``, two things must hold:

(a) ``comfy-classes.toml`` exists and maps every model id that those loaders
    name (matched by file name against the manifest ``[[models]]`` paths) to a
    ComfyUI class, as ``<model id> = "<class>"`` under ``[models]``;
(b) the file ``comfy/supported_models.py`` at the package's pinned ``rev``,
    fetched from raw.githubusercontent.com for that exact commit, contains
    ``class <name>`` for every class the map names.

This proves that each class exists in the pinned ComfyUI. It does not prove
that the class detects a given file: detection is only exercised by a real
``facet pull`` and ``facet run`` of the flow, which the orchestrator runs.

Exits 1 on any failure, printing one line per failure with the package, the
model id, the class and the rev. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CLASSES_FILE = "comfy-classes.toml"
SUPPORTED_PATH = "comfy/supported_models.py"
RAW_URL = "https://raw.githubusercontent.com/comfyanonymous/ComfyUI/{rev}/" + SUPPORTED_PATH
FETCH_TIMEOUT = 30.0
USER_AGENT = "facetmedia-registry-check-comfy-classes"
ATTEMPTS = 4
RETRY_DELAYS = (2, 5, 10)
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR_FIRST = 500
HTTP_SERVER_ERROR_LAST = 599

Fetch = Callable[[str], str]


def _is_retryable(error: OSError) -> bool:
    """Return True for a transient failure: HTTP 429 or 5xx, or a network error."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code == HTTP_TOO_MANY_REQUESTS or (
            HTTP_SERVER_ERROR_FIRST <= error.code <= HTTP_SERVER_ERROR_LAST
        )
    return isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError))


def _fetch_once(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
        return response.read().decode("utf-8")


def fetch_supported(rev: str) -> str:
    """Return ``comfy/supported_models.py`` as it is at the commit ``rev``.

    Transient failures are retried up to ``ATTEMPTS`` times in total; any other
    failure is raised at once. After the last failed attempt the error is raised
    again, its text ending with the attempt count.
    """
    url = RAW_URL.format(rev=rev)
    last_error: OSError | None = None
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(RETRY_DELAYS[attempt - 1])
        try:
            return _fetch_once(url)
        except OSError as error:
            if not _is_retryable(error):
                raise
            last_error = error
    assert last_error is not None
    raise OSError(f"{last_error} (after {ATTEMPTS} attempts)") from last_error


def _load_toml(path: Path) -> dict[str, Any] | None:
    """Return the parsed TOML file, None when it is absent; a broken file is an error."""
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        return None
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path.name} is not valid TOML: {error}") from error


def _unet_names(graph: Any) -> list[str]:
    """Return the ``unet_name`` of every UNETLoader node in one flow graph."""
    if not isinstance(graph, dict):
        return []
    names: list[str] = []
    for node in graph.values():
        if isinstance(node, dict) and node.get("class_type") == "UNETLoader":
            inputs = node.get("inputs")
            name = inputs.get("unet_name") if isinstance(inputs, dict) else None
            if isinstance(name, str):
                names.append(name)
    return names


def flow_unet_files(package_dir: Path) -> list[str]:
    """Return the unique file names every flow under ``flows/`` loads via UNETLoader.

    A flow that cannot be read as JSON raises ``ValueError``: skipping it would hide
    the models it loads.
    """
    names: set[str] = set()
    for flow in sorted((package_dir / "flows").glob("*.json")):
        try:
            data = json.loads(flow.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"flow {flow.name} is not readable JSON: {error}") from error
        if isinstance(data, dict):
            names.update(_unet_names(data.get("graph", data)))
    return sorted(names)


def manifest_model_ids(manifest: dict[str, Any]) -> dict[str, str]:
    """Map each manifest model's file name to its model id."""
    ids: dict[str, str] = {}
    for model in manifest.get("models", []):
        path = model.get("path")
        if isinstance(path, str) and isinstance(model.get("id"), str):
            ids[Path(path).name] = model["id"]
    return ids


def _map_failures(
    package: str, rev: str, file_name: str, model_ids: dict[str, str], class_map: dict[str, str]
) -> list[str]:
    model_id = model_ids.get(file_name)
    if model_id is None:
        return [f"{package}: UNETLoader loads {file_name}, matching no manifest path (rev {rev})"]
    if model_id not in class_map:
        return [f"{package}: model {model_id} ({file_name}) is not in {CLASSES_FILE}, rev {rev}"]
    return []


def _class_failures(package: str, rev: str, source: str, class_map: dict[str, str]) -> list[str]:
    failures: list[str] = []
    for model_id, class_name in sorted(class_map.items()):
        if not re.search(rf"^class {re.escape(class_name)}\b", source, re.MULTILINE):
            failures.append(
                f"{package}: model {model_id} names class {class_name}, "
                f"absent from {SUPPORTED_PATH} at rev {rev}"
            )
    return failures


def check_package(package_dir: Path, fetch: Fetch) -> list[str]:
    """Return the failures for one package directory; empty when it passes."""
    try:
        return _package_failures(package_dir, fetch)
    except ValueError as error:
        return [f"{package_dir.name}: {error}"]


def _package_failures(package_dir: Path, fetch: Fetch) -> list[str]:
    package = package_dir.name
    manifest = _load_toml(package_dir / "package.toml")
    if not manifest or not isinstance(manifest.get("engine", {}).get("server"), dict):
        return []
    file_names = flow_unet_files(package_dir)
    if not file_names:
        return []
    classes = _load_toml(package_dir / CLASSES_FILE)
    if classes is None:
        return [f"{package}: {CLASSES_FILE} is missing, but its flows load UNETLoader models"]
    class_map = {str(k): str(v) for k, v in classes.get("models", {}).items()}
    model_ids = manifest_model_ids(manifest)
    rev = str(manifest["engine"]["server"].get("rev", ""))
    failures: list[str] = []
    for file_name in file_names:
        failures += _map_failures(package, rev, file_name, model_ids, class_map)
    try:
        source = fetch(rev)
    except OSError as error:
        return [*failures, f"{package}: cannot fetch {SUPPORTED_PATH} at rev {rev}: {error}"]
    return failures + _class_failures(package, rev, source, class_map)


def check_all(root: Path, fetch: Fetch) -> list[str]:
    """Return the failures of every package under ``packages/``."""
    failures: list[str] = []
    for package_dir in sorted((root / "packages").iterdir()):
        if (package_dir / "package.toml").is_file():
            failures += check_package(package_dir, fetch)
    return failures


def main(argv: list[str] | None = None, fetch: Fetch = fetch_supported) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    args = parser.parse_args(argv)
    failures = check_all(args.root, fetch)
    for line in failures:
        print(line, file=sys.stderr)
    if failures:
        return 1
    print("comfy classes: every UNETLoader model is mapped to a class in its pinned ComfyUI")
    return 0


if __name__ == "__main__":
    sys.exit(main())
