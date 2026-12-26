"""Every package runner imports its sibling modules under ``python -I``.

facet starts a runner with ``python -I``, which leaves the runner's own folder
off ``sys.path`` and ignores PYTHONPATH. A runner that imports a helper beside
it must put its folder first. Each probe loads one runner the way facet does,
in a scratch folder with an empty environment, and fails when a sibling module
named by the runner cannot be imported. Missing third-party packages are not
this test's concern.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNERS = sorted((ROOT / "packages").glob("*/runner.py"))
PROBE = "import runpy, sys; runpy.run_path(sys.argv[1], run_name='probe')"
MISSING_RE = re.compile(r"ModuleNotFoundError: No module named '([^']+)'")


def siblings(runner: Path) -> set[str]:
    """The module names beside a runner that a runner may import."""
    return {
        path.stem
        for path in runner.parent.glob("*.py")
        if path.name != "runner.py" and not path.name.startswith("test_")
    }


def broken_siblings(runner: Path, stderr: str) -> list[str]:
    """The sibling modules a failed probe reports as not importable."""
    missing = set(MISSING_RE.findall(stderr))
    return sorted(missing & siblings(runner))


@pytest.mark.parametrize("runner", RUNNERS, ids=lambda path: path.parent.name)
def test_runner_imports_siblings_under_isolated_mode(runner: Path, tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(runner)],
        cwd=tmp_path,
        env={},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode == 0:
        return
    for module in broken_siblings(runner, proc.stderr):
        pytest.fail(f"{runner.parent.name}: runner cannot import sibling module {module}")
