"""Forty real requests guard what ``facet find`` offers first.

The fixture holds 20 English and 20 Spanish requests as a person or an
agent would phrase them, each with the capability that must appear among
the first three ``facet find`` options. The tests drive the real CLI
in-process (a binary could not spoof RAM, disk, sysfs or CDLL reads) on
a stand-in machine that can run everything and again on one with no GPU.
"""

from __future__ import annotations

import collections
import contextlib
import io
import json
import signal
import tomllib
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from facetmedia import cli
from facetmedia.registry import load_registry
from facetmedia.registry_types import TASKS

ROOT = Path(__file__).resolve().parents[1]
REQUESTS = tomllib.loads(
    (ROOT / "tests" / "fixtures" / "find_requests.toml").read_text(encoding="utf-8")
)["requests"]
FULL_GPU_TEXT = "RTX, 24576 MiB, 0 MiB"
Usage = collections.namedtuple("Usage", "total used free")
ROOMY_DISK = Usage(5e11, 1e11, 4e11)
WANT_REQUESTS = 40
WANT_PER_LANG = 20
MAX_PER_CAPABILITY = 2
MIN_TASKS = 20
CLIP_QUERY = "make a short video clip from an image"
CLIP_EXPECTED = "comfy.clip"


def registry_capabilities() -> dict[str, Any]:
    """Every capability of this registry, keyed by capability id."""
    found: dict[str, Any] = {}
    for package in load_registry(ROOT).packages.values():
        for capability in package.capabilities:
            found[capability.id] = capability
    return found


def registry_packages() -> dict[str, Any]:
    """Every package of this registry, keyed by package name."""
    return dict(load_registry(ROOT).packages)


def machine_patches(gpu_text: str | None) -> list[Any]:
    """The stand-in machine: generous RAM and disk, one GPU text or none."""
    return [
        mock.patch("facetmedia.probes._nvidia_text", return_value=gpu_text),
        mock.patch("facetmedia.probes._amd_gpus", return_value=[]),
        mock.patch("facetmedia.doctor.gpu_info", return_value=gpu_text),
        mock.patch("facetmedia.doctor.mem_total_gb", return_value=64),
        mock.patch("facetmedia.doctor.mem_available_gb", return_value=60),
        mock.patch("shutil.disk_usage", return_value=ROOMY_DISK),
        mock.patch("facetmedia.doctor.host_lib_error", return_value=None),
        mock.patch("facetmedia.config.host_app_check", return_value=(Path("/x"), None)),
        mock.patch("facetmedia.config.host_app_found_text", return_value="ok"),
        mock.patch("facetmedia.env.is_installed", return_value=False),
    ]


def find_options(
    query: str, gpu_text: str | None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[str, list[dict[str, Any]]]:
    """The ``facet find --json`` options for one request on one machine."""
    home = tmp_path / "home"
    facet_home = tmp_path / "facet-home"
    home.mkdir(exist_ok=True)
    facet_home.mkdir(exist_ok=True)
    monkeypatch.setenv("FACET_HOME", str(facet_home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("FACET_REGISTRY", str(ROOT))
    monkeypatch.setenv("FACET_NO_UPDATE_CHECK", "1")
    # `find` resets SIGPIPE to the default and never restores it; a later
    # test writing to a closed socket would then die on the signal.
    previous_sigpipe = signal.getsignal(signal.SIGPIPE)
    try:
        with ExitStack() as stack:
            for patched in machine_patches(gpu_text):
                stack.enter_context(patched)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["find", "--json", query])
    finally:
        signal.signal(signal.SIGPIPE, previous_sigpipe)
    assert code == 0, query
    body = json.loads(out.getvalue())
    data = body.get("data", body)
    return data["tier"], data["options"]


def check_request_shape(problems: list[str]) -> None:
    """The fixture holds 40 requests, 20 in each language."""
    if len(REQUESTS) != WANT_REQUESTS:
        problems.append(f"fixture holds {len(REQUESTS)} requests, want {WANT_REQUESTS}")
    counts = collections.Counter(row["lang"] for row in REQUESTS)
    if counts.get("en", 0) != WANT_PER_LANG or counts.get("es", 0) != WANT_PER_LANG:
        problems.append(
            f"fixture holds {counts.get('en', 0)} en and {counts.get('es', 0)} es,"
            f" want {WANT_PER_LANG} and {WANT_PER_LANG}"
        )


def check_request_row(
    row: dict[str, Any],
    capabilities: dict[str, Any],
    packages: dict[str, Any],
    tasks: set[str],
) -> list[str]:
    """The ids, task and fallback of one fixture row."""
    problems: list[str] = []
    for key in ("expected", "no_gpu_fallback"):
        if row.get(key) is not None and row[key] not in capabilities:
            problems.append(f"{row['query']!r}: unknown capability {row[key]!r}")
    task = capabilities[row["expected"]].task if row["expected"] in capabilities else None
    if task is None:
        problems.append(f"{row['query']!r}: {row['expected']!r} names no task")
    elif task not in TASKS:
        problems.append(f"{row['query']!r}: task {task!r} not in core TASKS")
    else:
        tasks.add(task)
    problems.extend(check_row_fallback(row, capabilities, packages))
    return problems


def check_row_fallback(
    row: dict[str, Any], capabilities: dict[str, Any], packages: dict[str, Any]
) -> list[str]:
    """A fallback is CPU-only and only backs a GPU-bound expectation."""
    fallback = row.get("no_gpu_fallback")
    if fallback is None or fallback not in capabilities:
        return []
    problems: list[str] = []
    if packages[fallback.split(".")[0]].requirements.gpu:
        problems.append(f"{row['query']!r}: fallback {fallback!r} needs a GPU")
    if not packages[row["expected"].split(".")[0]].requirements.gpu:
        problems.append(
            f"{row['query']!r}: fallback {fallback!r} for a capability that needs no GPU"
        )
    return problems


def check_clip_request() -> list[str]:
    """The English clip request expects comfy.clip, order not asserted."""
    rows = [row for row in REQUESTS if row["query"] == CLIP_QUERY]
    if len(rows) != 1 or rows[0]["lang"] != "en":
        return ["English clip request is not one row of the fixture"]
    if rows[0]["expected"] != CLIP_EXPECTED:
        return [f"English clip request expects {rows[0]['expected']!r}, want {CLIP_EXPECTED!r}"]
    return []


def fixture_problems() -> list[str]:
    """Every way the fixture breaks its own rules, as one line each."""
    problems: list[str] = []
    check_request_shape(problems)
    capabilities = registry_capabilities()
    packages = registry_packages()
    seen: collections.Counter[str] = collections.Counter()
    tasks: set[str] = set()
    for row in REQUESTS:
        seen[row["expected"]] += 1
        problems.extend(check_request_row(row, capabilities, packages, tasks))
    for capability, count in sorted(seen.items()):
        if count > MAX_PER_CAPABILITY:
            problems.append(f"{capability} expected {count} times, want at most 2")
    if len(tasks) < MIN_TASKS:
        problems.append(f"fixture covers {len(tasks)} tasks, want at least {MIN_TASKS}")
    problems.extend(check_clip_request())
    return problems


def test_fixture_rules() -> None:
    assert not fixture_problems(), "\n".join(fixture_problems())


def check_full_row(row: dict[str, Any], options: list[dict[str, Any]]) -> list[str]:
    """Why one request misses its capability on the machine that runs all."""
    top = [option["capability"] for option in options[:3]]
    if row["expected"] not in top:
        return [f"{row['query']!r}: {row['expected']} not in {top}"]
    option = next(item for item in options if item["capability"] == row["expected"])
    if not option["runnable"]:
        return [f"{row['query']!r}: {row['expected']} not runnable: {option['reason']}"]
    return []


def test_find_full_machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    misses: list[str] = []
    for row in REQUESTS:
        tier, options = find_options(row["query"], FULL_GPU_TEXT, monkeypatch, tmp_path)
        if tier != "gpu-24":
            misses.append(f"{row['query']!r}: tier is {tier}, want gpu-24")
        misses.extend(check_full_row(row, options))
    assert not misses, "\n".join(misses)


def check_no_gpu_row(row: dict[str, Any], options: list[dict[str, Any]]) -> list[str]:
    """Why one request misses its mark on the machine with no GPU."""
    problems: list[str] = []
    top = [option["capability"] for option in options[:3]]
    by_id = {option["capability"]: option for option in options}
    expected = by_id.get(row["expected"])
    if expected is not None and expected["runnable"]:
        if row["expected"] not in top:
            problems.append(f"{row['query']!r}: {row['expected']} not in {top}")
    elif row.get("no_gpu_fallback") is not None:
        fallback = row["no_gpu_fallback"]
        if fallback not in top:
            problems.append(f"{row['query']!r}: fallback {fallback} not in {top}")
        elif not by_id[fallback]["runnable"]:
            problems.append(
                f"{row['query']!r}: fallback {fallback} not runnable: {by_id[fallback]['reason']}"
            )
    else:
        if row["expected"] not in top:
            problems.append(f"{row['query']!r}: {row['expected']} not in {top}")
        if any(option["runnable"] for option in options):
            runnable = [o["capability"] for o in options if o["runnable"]]
            problems.append(f"{row['query']!r}: runnable options remain: {runnable}")
    for option in options:
        if not option["runnable"] and not option["reason"]:
            problems.append(f"{row['query']!r}: {option['capability']} refuses without a reason")
    return problems


def test_find_no_gpu_machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    misses: list[str] = []
    for row in REQUESTS:
        tier, options = find_options(row["query"], None, monkeypatch, tmp_path)
        if tier != "no-gpu":
            misses.append(f"{row['query']!r}: tier is {tier}, want no-gpu")
        misses.extend(check_no_gpu_row(row, options))
    assert not misses, "\n".join(misses)
