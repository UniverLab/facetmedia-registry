"""The e2e tests never install or replace the global facet.

Every ``uv tool install`` in tests/ or scripts/ must run with UV_TOOL_DIR and
UV_TOOL_BIN_DIR pointed at a temporary path in the same command, the test
PATH must stay inside the private tool directory, and the build failure
message must say the global facet is untouched instead of hinting at
``uv tool install``.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import byok_e2e_support
import pytest
from byok_e2e_support import build_private_facet, facet_env

ROOT = Path(__file__).resolve().parents[1]
INSTALL = re.compile(r"""uv["', ]+tool["', ]+install""")
WINDOW = 12


def _text_files() -> list[Path]:
    """Every candidate source file the rule covers, except this check itself."""
    files = sorted(
        path for path in (ROOT / "tests").rglob("*.py") if "__pycache__" not in path.parts
    )
    files += sorted(
        path
        for path in (ROOT / "scripts").rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    return [path for path in files if path.name != Path(__file__).name]


def _window_holds_tools(lines: list[str], index: int) -> bool:
    """The twelve lines ending at the match name both private tool directories."""
    window = "\n".join(lines[max(0, index - WINDOW + 1) : index + 1])
    return "UV_TOOL_DIR" in window and "UV_TOOL_BIN_DIR" in window


def test_uv_tool_install_always_names_a_temporary_tool_dir() -> None:
    """Each install hint carries both UV_TOOL_* overrides within twelve lines."""
    offenders = []
    for path in _text_files():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for index, line in enumerate(lines):
            if INSTALL.search(line) and not _window_holds_tools(lines, index):
                offenders.append(f"{path.relative_to(ROOT)}:{index + 1}")
    assert not offenders, "uv tool install without a temporary UV_TOOL_DIR: " + ", ".join(offenders)


def test_facet_env_stays_inside_the_private_bin_dir(tmp_path: Path) -> None:
    """The test PATH starts at the private dir and never reaches the global tool."""
    home = tmp_path / "home"
    registry = tmp_path / "registry"
    bin_dir = tmp_path / "bin"
    env = facet_env(home, registry, bin_dir)
    assert env["PATH"].split(":")[0] == str(bin_dir)
    assert ".local" not in env["PATH"]
    for value in env.values():
        assert ".local/share/uv" not in value


def test_private_build_failure_says_the_global_facet_is_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed private build reports itself and never suggests a global install."""

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=["uv"], returncode=1, stderr="boom\n", stdout="")

    monkeypatch.setattr(byok_e2e_support.subprocess, "run", fake_run)
    # pytest.fail raises through BaseException, so Exception would miss it.
    with pytest.raises(BaseException) as caught:
        build_private_facet(tmp_path / "bin")
    message = str(caught.value)
    assert "global facet is untouched" in message
    assert "uv tool install" not in message
