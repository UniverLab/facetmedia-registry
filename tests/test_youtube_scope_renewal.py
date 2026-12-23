"""Access-token renewal asks Google for the granted scopes, never the full list.

Google answers invalid_scope to a refresh that names a scope the refresh token
was not granted. A sign-in made before youtube.force-ssl was added holds only
upload and readonly, so renewal must send no scope list at all. Google is
replaced: the credentials, the token endpoint and the API client are fakes.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "youtube"
UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
READONLY = "https://www.googleapis.com/auth/youtube.readonly"
OLD_GRANT = {UPLOAD, READONLY}
SECRET_STORE = {"client-id": "cid", "client-secret": "sec", "refresh-token": "rtok"}


class FakeCreds:
    """Stands in for google.oauth2.credentials.Credentials.

    Google rejects a refresh that names a scope outside the grant, so refresh()
    raises for any scope list that is not a subset of the granted scopes.
    """

    def __init__(self, granted: set[str], **kwargs: Any) -> None:
        self.granted = granted
        self.kwargs = kwargs
        self.token: str | None = None
        self.refresh_calls = 0

    def refresh(self, _request: object) -> None:
        self.refresh_calls += 1
        requested = self.kwargs.get("scopes")
        if requested is not None and not set(requested) <= self.granted:
            raise RuntimeError("invalid_scope: Bad Request")
        self.token = "access-token"


def _service() -> MagicMock:
    service = MagicMock(name="youtube-service")
    snippet = {"snippet": {"title": "Laboratorio", "customUrl": "lab"}, "id": "UC1"}
    service.channels.return_value.list.return_value.execute.return_value = {"items": [snippet]}
    service.videos.return_value.insert.return_value.next_chunk.return_value = (
        None,
        {"id": "vid1"},
    )
    service.videos.return_value.list.return_value.execute.return_value = {
        "items": [{"status": {"uploadStatus": "processed"}, "processingDetails": {}}]
    }
    return service


def _load_client(monkeypatch: pytest.MonkeyPatch) -> Any:
    spec = importlib.util.spec_from_file_location("youtube_client", PACKAGE / "youtube_client.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "youtube_client", module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """Fake the google packages and the client library behind youtube_client."""
    client = _load_client(monkeypatch)
    service = _service()
    creds_made: list[FakeCreds] = []

    def make_creds(**kwargs: Any) -> FakeCreds:
        creds = FakeCreds(OLD_GRANT, **kwargs)
        creds_made.append(creds)
        return creds

    google_pkg = types.ModuleType("google")
    auth = types.ModuleType("google.auth")
    transport = types.ModuleType("google.auth.transport")
    requests_mod = types.ModuleType("google.auth.transport.requests")
    requests_mod.Request = object  # type: ignore[attr-defined]
    for name, module in {
        "google": google_pkg,
        "google.auth": auth,
        "google.auth.transport": transport,
        "google.auth.transport.requests": requests_mod,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    libs = {
        "Credentials": make_creds,
        "build": lambda *_a, **_k: service,
        "MediaFileUpload": lambda *_a, **_k: object(),
    }
    monkeypatch.setattr(client, "_lazy_google", lambda: libs)
    yield {"client": client, "service": service, "creds": creds_made}


def _write_video(tmp_path: Path) -> Path:
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"\x00")
    return path


def test_renewal_sends_no_scope_list_and_keeps_the_granted_scopes(google: dict[str, Any]) -> None:
    creds = google["client"]._credentials("cid", "sec", "rtok")
    assert len(google["creds"]) == 1
    assert creds.kwargs["scopes"] is None
    assert creds.refresh_calls == 1
    assert creds.token == "access-token"


def test_a_two_scope_sign_in_still_uploads_verifies_and_reads_the_channel(
    google: dict[str, Any], tmp_path: Path
) -> None:
    client = google["client"]
    info = client.channel("cid", "sec", "rtok")
    assert info.title == "Laboratorio"
    video_id = client.upload_video(
        "cid", "sec", "rtok", _write_video(tmp_path), {"snippet": {}}, False
    )
    assert video_id == "vid1"
    state = client.video_state("cid", "sec", "rtok", video_id)
    assert state["status"] == {"uploadStatus": "processed"}
    assert all(creds.refresh_calls == 1 for creds in google["creds"])
    assert all(creds.kwargs["scopes"] is None for creds in google["creds"])


def _load_runner(monkeypatch: pytest.MonkeyPatch) -> Any:
    stub = types.ModuleType("facet_runner_sdk")

    class Runner:
        def __init__(self) -> None:
            self._verbs: dict[str, Any] = {}

        def verb(self, name: str) -> Any:
            def register(function: Any) -> Any:
                self._verbs[name] = function
                return function

            return register

        def main(self) -> None:
            """The stub runner has no command loop to start."""

    def secret(name: str) -> str:
        try:
            return SECRET_STORE[name]
        except KeyError:
            raise KeyError(f"secret {name} is not set; run facet secret set") from None

    stub.Request = object  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "facet_runner_sdk", stub)
    spec = importlib.util.spec_from_file_location("youtube_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "youtube_runner", module)
    spec.loader.exec_module(module)
    return module


def test_doctor_passes_quick_and_names_the_permission_on_full_for_a_two_scope_sign_in(
    google: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(google["client"], "granted_scopes", lambda *_a: set(OLD_GRANT))
    runner = _load_runner(monkeypatch)
    verb = runner.runner._verbs["doctor"]

    quick = {c["name"]: c for c in verb(types.SimpleNamespace(depth="quick"))["checks"]}
    assert quick["imports"]["ok"] is True
    assert quick["client-id"]["ok"] is True
    assert quick["refresh-token"]["ok"] is True
    assert "permission" not in quick

    full = {c["name"]: c for c in verb(types.SimpleNamespace(depth="full"))["checks"]}
    assert full["session"]["ok"] is True
    assert full["permission"]["ok"] is False
    assert full["permission"]["fix"] == "facet auth login youtube"
    assert "youtube.force-ssl" in full["permission"]["detail"]
