"""Shared helpers for the instagram end-to-end tests: real facet, a scratch home, a fake Graph.

The tests pull the package through the installed ``facet``, store a fake
access token with ``facet secret set`` and run the sign-in and the doctor
against the fake Instagram Graph on 127.0.0.1. Only the test's own copy of
the package points its ``API_BASE`` at the fake; the shipped client keeps
Meta's address. Nothing here touches ``~/.facet`` or the network.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from byok_e2e_support import REGISTRY_PARTS, ROOT, facet

#: The fake access token the secrets store holds; it must never reach an output.
FAKE_TOKEN = "IGQVJ-fake-access-token-0123456789"
#: The fake renewed token Meta answers with; it is stored, never printed.
RENEWED_TOKEN = "IGQVJ-fake-renewed-token-9876543210"
#: The address line the test copy of the client rewrites to point at the fake.
API_BASE_LINE = 'API_BASE = "https://graph.instagram.com"'
#: The fake staging bucket's five storage secrets; the endpoint is loopback http, never a real host.
STORAGE_SECRETS = {
    "storage-endpoint": "http://127.0.0.1:9",
    "storage-bucket": "facet-e2e-staging",
    "storage-region": "auto",
    "storage-access-key": "FAKE-E2E-ACCESS-KEY",
    "storage-secret-key": "FAKE-E2E-SECRET-KEY",
}


def make_registry(tmp: Path, fake_url: str) -> Path:
    """A scratch registry holding the instagram package whose API_BASE points at the fake."""
    registry = tmp / "registry"
    registry.mkdir()
    for part in REGISTRY_PARTS:
        source = ROOT / part
        if source.is_dir():
            shutil.copytree(source, registry / part)
        else:
            shutil.copy2(source, registry / part)
    (registry / "index.toml").write_text(
        'version = 1\n\n[[packages]]\nname = "instagram"\n', encoding="utf-8"
    )
    copy = registry / "packages" / "instagram"
    shutil.copytree(
        ROOT / "packages" / "instagram", copy, ignore=shutil.ignore_patterns("__pycache__")
    )
    client = copy / "instagram_client.py"
    text = client.read_text(encoding="utf-8")
    if text.count(API_BASE_LINE) != 1:
        raise AssertionError(f"the client must hold {API_BASE_LINE!r} exactly once")
    client.write_text(text.replace(API_BASE_LINE, f'API_BASE = "{fake_url}"'), encoding="utf-8")
    return registry


def assert_token_absent(*texts: str) -> None:
    """Neither the fake token nor its renewal appears in any output the run left behind."""
    for text in texts:
        assert FAKE_TOKEN not in text
        assert RENEWED_TOKEN not in text


def store_storage_secrets(env: dict[str, str], tmp: Path, endpoint: str | None = None) -> None:
    """Store the five fake storage secrets with ``facet secret set``, as the person would.

    ``endpoint`` replaces the dead loopback address with a fake bucket's URL.
    """
    values = dict(STORAGE_SECRETS)
    if endpoint is not None:
        values["storage-endpoint"] = endpoint
    for name, value in values.items():
        stored = facet(["secret", "set", "instagram", name], env, tmp, stdin=value + "\n")
        if stored.returncode != 0:
            raise AssertionError(f"storing {name} failed: {stored.stderr}")
