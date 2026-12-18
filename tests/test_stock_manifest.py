"""The stock manifest: the video facet's licensed stock catalogue package."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "stock"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))
SEARCH = MANIFEST["capabilities"]["search"]
FETCH = MANIFEST["capabilities"]["fetch"]


def test_the_package_is_video_on_the_video_facet() -> None:
    assert MANIFEST["name"] == "stock"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b2,<0.2"
    assert MANIFEST["protocol"] == 1
    assert MANIFEST["facet"] == "video"
    assert MANIFEST["tool_name"] == "Stock"


def test_the_package_is_a_light_cpu_python_env() -> None:
    assert MANIFEST["engine"]["type"] == "python-env"
    assert MANIFEST["engine"]["python"] == "3.12"
    assert MANIFEST["transport"]["type"] == "cli"
    assert MANIFEST["transport"]["entry"] == "runner.py"
    requirements = MANIFEST["requirements"]
    assert requirements["gpu"] is False
    assert requirements["exclusive"] is False
    assert requirements["platforms"] == ["linux"]
    assert [(entry["subject"], entry["spdx"]) for entry in MANIFEST["licenses"]] == [
        ("Pexels API (Pexels)", "LicenseRef-Pexels-Terms"),
        ("Pixabay API (Pixabay)", "LicenseRef-Pixabay-Terms"),
    ]


def test_the_pyproject_declares_no_deps_and_is_locked() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []
    assert pyproject["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_the_secrets_are_the_two_catalogue_keys() -> None:
    secrets = {entry["name"]: entry for entry in MANIFEST["secrets"]}
    assert set(secrets) == {"pexels-api-key", "pixabay-api-key"}
    for entry in secrets.values():
        assert entry["required"] is True
        assert entry["description"]
        assert entry["obtain"]
        assert entry["link"]


def test_the_search_capability_takes_query_kind_and_license_filter() -> None:
    assert SEARCH["kind"] == "video"
    assert SEARCH["preview"]["viewer"] == "generic"
    assert SEARCH["summary"]
    assert SEARCH["inputs"]["query"]["required"] is True
    assert SEARCH["inputs"]["kind"]["default"] == "video"
    assert SEARCH["inputs"]["page"]["default"] == 1
    assert SEARCH["inputs"]["page"]["min"] == 1
    assert SEARCH["inputs"]["commercial"]["default"] is False
    assert SEARCH["inputs"]["commercial"]["type"] == "boolean"
    assert "orientation" in SEARCH["inputs"]


def test_the_fetch_capability_takes_provenance_and_acceptance() -> None:
    assert FETCH["kind"] == "video"
    assert FETCH["preview"]["viewer"] == "generic"
    assert FETCH["summary"]
    assert FETCH["inputs"]["provider"]["required"] is True
    assert FETCH["inputs"]["remote-id"]["required"] is True
    assert FETCH["inputs"]["url"]["required"] is True
    assert FETCH["inputs"]["accepted-by"]["required"] is True
    assert FETCH["inputs"]["commercial"]["default"] is False


def test_the_index_lists_stock() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "stock" in names
    assert (PACKAGE / "package.toml").is_file()


def test_the_root_readme_lists_stock_under_video() -> None:
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.startswith("| video | stock |")]
    assert len(rows) == 1


def test_the_examples_parse_to_the_two_capabilities() -> None:
    for name, capability in (("search", "stock.search"), ("fetch", "stock.fetch")):
        piece = tomllib.loads((PACKAGE / "examples" / f"{name}.toml").read_text(encoding="utf-8"))
        assert piece["capability"] == capability
        assert piece["inputs"]
