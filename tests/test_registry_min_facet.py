"""Minimum facet declared by the registry index."""

import importlib.metadata
import tomllib
from pathlib import Path

import pytest
from packaging.version import InvalidVersion, Version

ROOT = Path(__file__).parents[1]


def _load_index() -> dict:
    return tomllib.loads((ROOT / "index.toml").read_text())


def test_min_facet_present_and_valid() -> None:
    data = _load_index()
    assert "min_facet" in data, "index.toml must declare min_facet"
    min_facet = data["min_facet"]
    assert isinstance(min_facet, str), "index.toml min_facet must be a string"
    try:
        Version(min_facet)
    except InvalidVersion:
        pytest.fail(f"index.toml min_facet {min_facet!r} is not a valid version")


def test_min_facet_not_greater_than_installed_core() -> None:
    data = _load_index()
    declared = data["min_facet"]
    installed = importlib.metadata.version("facetmedia")
    assert Version(declared) <= Version(installed), (
        f"index.toml min_facet {declared} > installed facetmedia {installed}: "
        "lower min_facet or bump the core pin deliberately"
    )
