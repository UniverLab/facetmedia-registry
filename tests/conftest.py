"""Session-shared registry tree: copied once, linked per test."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from byok_e2e_support import REGISTRY_PARTS, ROOT


@pytest.fixture(scope="session")
def shared_registry(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The registry directories copied once per session; tests link, never write."""
    shared = tmp_path_factory.mktemp("shared-registry")
    for part in REGISTRY_PARTS:
        source = ROOT / part
        if source.is_dir():
            shutil.copytree(source, shared / part)
    return shared
