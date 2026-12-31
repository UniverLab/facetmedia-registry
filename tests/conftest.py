"""Session-shared registry tree: copied once, linked per test."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from byok_e2e_support import REGISTRY_PARTS, ROOT, build_private_facet


@pytest.fixture(scope="session")
def shared_registry(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The registry directories copied once per session; tests link, never write."""
    shared = tmp_path_factory.mktemp("shared-registry")
    for part in REGISTRY_PARTS:
        source = ROOT / part
        if source.is_dir():
            shutil.copytree(source, shared / part)
    return shared


@pytest.fixture(scope="session")
def private_facet_bin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The private facet, built once per session and reused by every e2e test."""
    return build_private_facet(tmp_path_factory.mktemp("private-facet"))
