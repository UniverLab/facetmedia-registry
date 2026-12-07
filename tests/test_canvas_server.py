"""The canvas review server: gating, rounds and stopping.

Stdlib over ``server.py`` against a real loopback server: the token
(address, header, cookie), the ``Host`` and ``Origin`` checks, the JSON
content type and the 5 MB cap, the 20-round cap with atomic writes, and
the ``Done`` and idle exits. No browser, no network beyond loopback.
"""

from __future__ import annotations

import dataclasses
import http.client
import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "canvas"

sys.path.insert(0, str(PACKAGE))

import server  # noqa: E402

TOKEN = "test-token-for-canvas"
PNG = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADU"
    "lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@pytest.fixture()
def session(tmp_path: Path) -> Any:
    """A live session on a free port, stopped after the test."""
    image = tmp_path / "shot.svg"
    image.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="6"></svg>',
        encoding="utf-8",
    )
    store = server.ReviewStore(tmp_path, "shot", image.name, "px", 1.0, [0.0, 0.0])
    app = server.CanvasServer(image, store, TOKEN, port=0)
    thread = app.start_background()
    yield app
    app.finish()
    app.shutdown()
    thread.join(timeout=10)


def _url(app: server.CanvasServer, path: str) -> str:
    return f"http://127.0.0.1:{app.port}{path}"


@dataclasses.dataclass(frozen=True)
class Control:
    """How one request carries the token and which headers it asserts with."""

    token: str | None = None
    header: bool = False
    cookie: bool = False
    content_type: str | None = None
    host: str | None = None
    origin: str | None = None


#: No token at all.
ANONYMOUS = Control()
#: The token in the address only.
VIA_ADDRESS = Control(token=TOKEN)
#: The token in the address and the header.
VIA_HEADER = Control(token=TOKEN, header=True)
#: The token in the cookie, as module scripts send it.
VIA_COOKIE = Control(token=TOKEN, cookie=True)


def _fetch(
    app: server.CanvasServer,
    path: str,
    control: Control = ANONYMOUS,
    method: str = "GET",
    data: bytes | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    """One request with the token carried the control's way."""
    if control.token is not None and "token=" not in path:
        path = f"{path}?token={control.token}"
    headers: dict[str, str] = {}
    if control.header and control.token is not None:
        headers["X-Facet-Token"] = control.token
    if control.cookie and control.token is not None:
        headers["Cookie"] = f"canvas-token={control.token}"
    if control.content_type is not None:
        headers["Content-Type"] = control.content_type
    if control.host is not None:
        headers["Host"] = control.host
    if control.origin is not None:
        headers["Origin"] = control.origin
    request = urllib.request.Request(_url(app, path), data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def _content_length_refused(app: server.CanvasServer, length: int) -> int:
    """The status for headers promising ``length`` bytes the server refuses.

    The body is never sent: the server answers from the headers alone, so
    a raw connection proves the refusal without a broken pipe.
    """
    connection = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
    try:
        connection.putrequest("POST", "/save")
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Content-Length", str(length))
        connection.putheader("X-Facet-Token", TOKEN)
        connection.endheaders()
        return connection.getresponse().status
    finally:
        connection.close()


def _save(
    app: server.CanvasServer,
    elements: list[dict[str, Any]] | None = None,
    control: Control = VIA_HEADER,
) -> tuple[int, bytes]:
    """One save round through the API the page button uses."""
    body = json.dumps({"elements": elements or [], "png": PNG}).encode("utf-8")
    if control.content_type is None:
        control = dataclasses.replace(control, content_type="application/json")
    status, raw, _ = _fetch(app, "/save", control, method="POST", data=body)
    return status, raw


def test_health_answers_without_a_token(session: server.CanvasServer) -> None:
    status, raw, _ = _fetch(session, "/health")
    assert status == HTTPStatus.OK
    assert json.loads(raw) == {"ok": True}


def test_the_page_needs_the_token(session: server.CanvasServer) -> None:
    assert _fetch(session, "/")[0] == HTTPStatus.FORBIDDEN
    assert _fetch(session, "/", Control(token="wrong"))[0] == HTTPStatus.FORBIDDEN
    assert _fetch(session, "/", VIA_ADDRESS)[0] == HTTPStatus.OK
    assert _fetch(session, "/", VIA_HEADER)[0] == HTTPStatus.OK


def test_the_page_sets_the_cookie_for_module_loads(session: server.CanvasServer) -> None:
    _, _, headers = _fetch(session, "/", VIA_ADDRESS)
    cookie = headers.get("Set-Cookie", "")
    assert f"canvas-token={TOKEN}" in cookie
    status, _, _ = _fetch(session, "/vendor/editor.js", VIA_COOKIE)
    assert status == HTTPStatus.OK


def test_vendor_blocks_escape_and_missing_files(session: server.CanvasServer) -> None:
    assert _fetch(session, "/vendor/../../pyproject.toml", VIA_ADDRESS)[0] == HTTPStatus.NOT_FOUND
    assert _fetch(session, "/vendor/no-such-file.js", VIA_ADDRESS)[0] == HTTPStatus.NOT_FOUND
    assert _fetch(session, "/vendor/editor.js", VIA_ADDRESS)[0] == HTTPStatus.OK


def test_save_needs_json_under_the_cap(session: server.CanvasServer) -> None:
    assert (
        _save(session, [], Control(token=TOKEN, header=True, content_type="text/plain"))[0]
        == HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    )
    assert (
        _content_length_refused(session, server.MAX_SAVE_BYTES + 1)
        == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    )
    control = Control(token="wrong", header=True, content_type="application/json")
    status, _, _ = _fetch(session, "/save", control, method="POST", data=b"{}")
    assert status == HTTPStatus.FORBIDDEN


def test_save_checks_host_and_origin(session: server.CanvasServer) -> None:
    body = json.dumps({"elements": [], "png": PNG}).encode("utf-8")
    control = dataclasses.replace(VIA_HEADER, content_type="application/json", host="example.com")
    status, _, _ = _fetch(session, "/save", control, method="POST", data=body)
    assert status == HTTPStatus.FORBIDDEN
    refused = dataclasses.replace(VIA_HEADER, origin="http://example.com")
    assert _save(session, [], refused)[0] == HTTPStatus.FORBIDDEN
    own = dataclasses.replace(VIA_HEADER, origin=f"http://127.0.0.1:{session.port}")
    assert _save(session, [], own)[0] == HTTPStatus.OK


def _post_json(app: server.CanvasServer, data: bytes, control: Control | None = None) -> int:
    """One JSON save attempt; returns its status."""
    control = control or dataclasses.replace(VIA_HEADER, content_type="application/json")
    status, _, _ = _fetch(app, "/save", control, method="POST", data=data)
    return status


def test_save_rejects_garbage(session: server.CanvasServer) -> None:
    assert _post_json(session, b"not json") == HTTPStatus.BAD_REQUEST
    bad = json.dumps({"elements": [{"id": "x"}], "png": "data:image/png;base64,!!!"}).encode()
    assert _post_json(session, bad) == HTTPStatus.BAD_REQUEST
    missing = json.dumps({"elements": []}).encode()
    assert _post_json(session, missing) == HTTPStatus.BAD_REQUEST


def test_save_stores_a_round_and_renames_agent_ids(session: server.CanvasServer) -> None:
    status, raw = _save(session, [{"id": "ag-1", "type": "rectangle", "x": 1, "y": 2}])
    assert status == HTTPStatus.OK
    assert json.loads(raw) == {"round": 1}
    stored = json.loads((session.store.directory / "shot.review.json").read_text())
    assert stored["image"] == "shot.svg"
    assert stored["rounds"][0]["elements"][0]["id"] == "m-1"
    assert (session.store.directory / "shot-1.png").read_bytes()[:8] == server.PNG_MAGIC


def test_twenty_first_round_drops_the_oldest(session: server.CanvasServer) -> None:
    for _ in range(21):
        assert _save(session, [])[0] == HTTPStatus.OK
    stored = json.loads((session.store.directory / "shot.review.json").read_text())
    assert [entry["round"] for entry in stored["rounds"]] == list(range(2, 22))
    assert not (session.store.directory / "shot-1.png").exists()
    assert (session.store.directory / "shot-21.png").is_file()
    leftovers = [path for path in session.store.directory.iterdir() if path.suffix == ".tmp"]
    assert leftovers == []


def test_concurrent_saves_keep_unique_rounds_and_files(session: server.CanvasServer) -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(lambda _index: _save(session, [])[0], range(24)))
    assert statuses == [HTTPStatus.OK] * 24
    stored = json.loads((session.store.directory / "shot.review.json").read_text())
    assert [entry["round"] for entry in stored["rounds"]] == list(range(5, 25))
    assert all(
        (session.store.directory / f"shot-{number}.png").is_file() for number in range(5, 25)
    )


def test_done_stops_the_session(session: server.CanvasServer) -> None:
    assert _save(session, [])[0] == HTTPStatus.OK
    control = Control(content_type="application/json")
    status, raw, _ = _fetch(session, "/done?token=x", control, method="POST", data=b"")
    assert status == HTTPStatus.FORBIDDEN
    status, raw, _ = _fetch(session, "/done", VIA_HEADER, method="POST", data=b"")
    assert status == HTTPStatus.OK
    assert json.loads(raw) == {"done": True}
    assert session.done.is_set()
    with pytest.raises(RuntimeError, match="done"):
        session.save_round([], server.decode_png(PNG), "2026-12-04T00:00:00Z")


def test_idleness_stops_a_server_that_nobody_touches(tmp_path: Path) -> None:
    image = tmp_path / "idle.svg"
    image.write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
    store = server.ReviewStore(tmp_path, "idle", image.name, "px", 1.0, [0.0, 0.0])
    app = server.CanvasServer(image, store, TOKEN, port=0)
    app.last_activity -= server.IDLE_TIMEOUT_S + 1
    assert app.run_until_done() == "idle"
    app.server_close()


def test_the_page_carries_the_configured_theme(session: server.CanvasServer) -> None:
    _, raw, _ = _fetch(session, "/", VIA_ADDRESS)
    assert b'<meta name="canvas-theme" content="dark" />' in raw


def test_the_page_carries_the_light_theme_when_configured(tmp_path: Path) -> None:
    image = tmp_path / "shot.svg"
    image.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="6"></svg>',
        encoding="utf-8",
    )
    store = server.ReviewStore(tmp_path, "shot", image.name, "px", 1.0, [0.0, 0.0])
    app = server.CanvasServer(image, store, TOKEN, port=0, theme="light")
    thread = app.start_background()
    try:
        _, raw, _ = _fetch(app, "/", VIA_ADDRESS)
        assert b'<meta name="canvas-theme" content="light" />' in raw
    finally:
        app.finish()
        app.shutdown()
        thread.join(timeout=10)


def test_nothing_names_cors(session: server.CanvasServer) -> None:
    for path in ("/health", f"/?token={TOKEN}"):
        _, _, headers = _fetch(session, path)
        assert not [key for key in headers if key.lower().startswith("access-control-")]
