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
    assert MANIFEST["version"] == "0.8.0"
    assert MANIFEST["requires_facet"] == ">=0.1.0b5,<0.2"
    assert MANIFEST["facet"] == "publish"
    assert MANIFEST["experimental"] is True
    assert MANIFEST["provider"] == "Meta Platforms · Instagram API with Unified Login"


def test_the_secrets_are_the_access_token_and_its_expiry() -> None:
    secrets = {entry["name"]: entry for entry in MANIFEST["secrets"]}
    assert set(secrets) == {
        "client-id",
        "client-secret",
        "config-id",
        "redirect-uri",
        "signin-method",
        "access-token",
        "token-expires-at",
        "storage-endpoint",
        "storage-bucket",
        "storage-region",
        "storage-access-key",
        "storage-secret-key",
    }
    assert secrets["access-token"].get("produced_by") is None
    assert secrets["access-token"]["required"] is False
    assert secrets["token-expires-at"]["produced_by"] == "auth"
    assert secrets["signin-method"]["produced_by"] == "auth"
    assert secrets["client-id"]["required"] is False
    assert secrets["client-secret"]["required"] is False
    assert secrets["config-id"]["required"] is False
    assert secrets["redirect-uri"]["required"] is True
    for entry in secrets.values():
        assert entry["description"]
        assert entry["obtain"]


def test_the_sign_in_secrets_name_the_meta_app_and_the_configuration() -> None:
    secrets = {entry["name"]: entry for entry in MANIFEST["secrets"]}
    assert "Meta App ID" in secrets["client-id"]["obtain"]
    assert "Meta App Secret" in secrets["client-secret"]["obtain"]
    for name in ("client-id", "client-secret"):
        assert "Settings > Basic" in secrets[name]["obtain"]
    assert "Create new configuration" in secrets["config-id"]["obtain"]
    assert "not a secret" in secrets["config-id"]["description"]
    assert "facet secret set instagram config-id" in secrets["config-id"]["obtain"]
    assert "https" in secrets["redirect-uri"]["obtain"]
    assert "character for character" in secrets["redirect-uri"]["obtain"]
    assert "API setup with Unified login" in secrets["redirect-uri"]["obtain"]
    assert "facet secret set instagram redirect-uri" in secrets["redirect-uri"]["obtain"]
    assert "Generate access tokens" in secrets["access-token"]["obtain"]


def test_the_storage_secrets_name_r2_and_bucket_only_keys() -> None:
    secrets = {entry["name"]: entry for entry in MANIFEST["secrets"]}
    for name in ("storage-endpoint", "storage-bucket", "storage-region"):
        assert "Cloudflare R2" in secrets[name]["obtain"]
    for name in ("storage-access-key", "storage-secret-key"):
        assert "Cloudflare R2" in secrets[name]["obtain"]
        assert "read, write and delete" in secrets[name]["obtain"]
        assert "that one bucket" in secrets[name]["obtain"]
    for name in (
        "storage-endpoint",
        "storage-bucket",
        "storage-region",
        "storage-access-key",
        "storage-secret-key",
    ):
        assert secrets[name]["required"] is False
    for name in (
        "storage-endpoint",
        "storage-bucket",
        "storage-region",
        "storage-access-key",
        "storage-secret-key",
    ):
        assert "images, covers and old-method" in secrets[name]["description"]
    assert secrets["storage-endpoint"]["obtain"].startswith("Cloudflare R2")
    assert "https://s3.<region>.amazonaws.com" in secrets["storage-endpoint"]["obtain"]
    assert "Any S3-compatible storage works" in secrets["storage-endpoint"]["obtain"]
    assert set(secrets) >= {"storage-access-key", "storage-secret-key"}


def test_the_post_capability_is_outward_with_the_post_viewer() -> None:
    capability = MANIFEST["capabilities"]["post"]
    assert capability["kind"] == "post"
    assert capability["outward"] is True
    assert MANIFEST["capabilities"]["post"]["preview"]["viewer"] == "post"


def test_the_metrics_capability_is_text_with_post_and_name_inputs() -> None:
    capability = MANIFEST["capabilities"]["metrics"]
    assert capability["kind"] == "text"
    assert capability["outward"] is False
    assert "cost" not in capability
    assert capability["inputs"]["post"]["type"] == "string"
    assert capability["inputs"]["post"]["required"] is True
    assert capability["inputs"]["name"]["type"] == "string"
    assert capability["inputs"]["name"]["required"] is True
    assert "instagram_manage_insights" in capability["when"]


def test_the_license_is_the_meta_platform_terms() -> None:
    (license_entry,) = MANIFEST["licenses"]
    assert license_entry["subject"] == "Instagram Platform (Meta Platforms)"
    assert license_entry["spdx"] == "LicenseRef-Meta-Platform-Terms"


def test_the_registry_indexes_the_package_as_experimental() -> None:
    names = [entry["name"] for entry in INDEX["packages"]]
    assert "instagram" in names
    entry = INDEX["packages"][names.index("instagram")]
    assert entry["experimental"] is True


def test_the_pyproject_pins_pillow_and_is_locked() -> None:
    pyproject = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == ["pillow==13.0.0"]
    assert pyproject["tool"]["uv"]["package"] is False
    assert (PACKAGE / "uv.lock").is_file()


def test_the_story_input_is_an_optional_boolean_that_needs_unified_login() -> None:
    story = MANIFEST["capabilities"]["post"]["inputs"]["story"]
    assert story["type"] == "boolean"
    assert story["required"] is False
    assert "Unified Login" in story["description"]


def test_the_cover_inputs_are_an_optional_string_and_an_optional_number() -> None:
    inputs = MANIFEST["capabilities"]["post"]["inputs"]
    assert inputs["cover"]["type"] == "string"
    assert inputs["cover"]["required"] is False
    assert "reel only" in inputs["cover"]["description"]
    assert inputs["cover-at"]["type"] == "number"
    assert inputs["cover-at"]["required"] is False
    assert inputs["cover-at"]["min"] == 0
    assert "reel only" in inputs["cover-at"]["description"]
