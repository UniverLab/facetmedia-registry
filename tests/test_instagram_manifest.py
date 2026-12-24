"""The instagram manifest: the publish facet's Instagram package and its index entry."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "instagram"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
INDEX = tomllib.loads((ROOT / "index.toml").read_text(encoding="utf-8"))


def test_the_package_is_experimental_publish_on_the_publish_facet() -> None:
    assert MANIFEST["name"] == "instagram"
    assert MANIFEST["version"] == "0.1.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b5,<0.2"
    assert MANIFEST["facet"] == "publish"
    assert MANIFEST["experimental"] is True
    assert MANIFEST["provider"] == "Meta Platforms · Instagram API with Instagram Login"


def test_the_secrets_are_the_access_token_and_its_expiry() -> None:
    secrets = {entry["name"]: entry for entry in MANIFEST["secrets"]}
    assert set(secrets) == {"access-token", "token-expires-at"}
    assert secrets["access-token"].get("produced_by") is None
    assert secrets["token-expires-at"]["produced_by"] == "auth"
    for entry in secrets.values():
        assert entry["required"] is True
        assert entry["description"]
        assert entry["obtain"]


def test_the_post_capability_is_outward_with_the_post_viewer() -> None:
    capability = MANIFEST["capabilities"]["post"]
    assert capability["kind"] == "post"
    assert capability["outward"] is True
    assert MANIFEST["capabilities"]["post"]["preview"]["viewer"] == "post"


def test_the_license_is_the_meta_platform_terms() -> None:
    (license_entry,) = MANIFEST["licenses"]
    assert license_entry["subject"] == "Instagram Platform (Meta Platforms)"
    assert license_entry["spdx"] == "LicenseRef-Meta-Platform-Terms"


def test_the_registry_indexes_the_package_as_experimental() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "instagram" in names
    entry = INDEX["packages"][names.index("instagram")]
    assert entry["experimental"] is True


def test_the_pyproject_is_stdlib_and_locked() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []
    assert pyproject["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()
