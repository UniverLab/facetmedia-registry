"""The canvas review server: gating, rounds and stopping.

Stdlib over ``server.py`` against a real loopback server: the token
(address, header, cookie), the ``Host`` and ``Origin`` checks, the JSON
content type and the 5 MB cap, the 20-round cap with atomic writes, and
the ``Done`` and idle exits. No browser, no network beyond loopback.
"""

from __future__ import annotations

import dataclasses
import http.client
import io
import json
import struct
import sys
import time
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


#: An editable scene with one agent rectangle for the scene-only session.
SCENE_TEXT = json.dumps(
    {
        "elements": [
            {"id": "ag-box-1", "type": "rectangle", "x": 1, "y": 2, "width": 10, "height": 5}
        ],
        "files": {},
    }
)


@pytest.fixture()
def scene_session(tmp_path: Path) -> Any:
    """A live scene-only session: no image, one editable agent rectangle."""
    scene_path = tmp_path / "loaded.excalidraw"
    scene_path.write_text(SCENE_TEXT, encoding="utf-8")
    store = server.ReviewStore(tmp_path, "shot", None, "px", 1.0, [0.0, 0.0], scene_path.name)
    app = server.CanvasServer(None, store, TOKEN, port=0, scene_path=scene_path)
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


#: Per-attempt socket timeout for loopback test requests, in seconds.
TIMEOUT_S = 30
#: Number of attempts for transient loopback stalls in ``_fetch``.
TRIES = 3
#: Pause between retry attempts in seconds.
RETRY_DELAY_S = 0.2


def _open_with_retry(request: urllib.request.Request) -> tuple[int, bytes, dict[str, str]]:
    """Send ``request``, retrying transient loopback timeouts and disconnects."""
    for attempt in range(TRIES):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                return response.status, response.read(), dict(response.headers)
        except urllib.error.HTTPError as error:
            return error.code, error.read(), dict(error.headers)
        except (TimeoutError, http.client.RemoteDisconnected):
            if attempt + 1 >= TRIES:
                raise
        except urllib.error.URLError as error:
            if not isinstance(error.reason, TimeoutError) or attempt + 1 >= TRIES:
                raise
        time.sleep(RETRY_DELAY_S)
    raise AssertionError("unreachable")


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
    return _open_with_retry(request)


def _content_length_refused(app: server.CanvasServer, length: int) -> int:
    """The status for headers promising ``length`` bytes the server refuses.

    The body is never sent: the server answers from the headers alone, so
    a raw connection proves the refusal without a broken pipe.
    """
    connection = http.client.HTTPConnection("127.0.0.1", app.port, timeout=TIMEOUT_S)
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


def test_the_scene_endpoint_needs_the_token(scene_session: server.CanvasServer) -> None:
    assert _fetch(scene_session, "/scene")[0] == HTTPStatus.FORBIDDEN
    status, raw, _ = _fetch(scene_session, "/scene", VIA_ADDRESS)
    assert status == HTTPStatus.OK
    assert json.loads(raw)["elements"] == [
        {"id": "ag-box-1", "type": "rectangle", "x": 1, "y": 2, "width": 10, "height": 5}
    ]
    assert set(json.loads(raw)) == {"elements", "files", "appState"}


def test_the_scene_endpoint_reports_no_scene_without_one(
    session: server.CanvasServer,
) -> None:
    status, raw, _ = _fetch(session, "/scene", VIA_ADDRESS)
    assert status == HTTPStatus.NOT_FOUND
    assert json.loads(raw) == {"error": "no scene"}


def test_the_image_endpoint_reports_no_image_without_one(
    scene_session: server.CanvasServer,
) -> None:
    status, raw, _ = _fetch(scene_session, "/image", VIA_ADDRESS)
    assert status == HTTPStatus.NOT_FOUND
    assert json.loads(raw) == {"error": "no image"}


def test_the_page_names_which_inputs_it_holds(
    session: server.CanvasServer, scene_session: server.CanvasServer, tmp_path: Path
) -> None:
    _, image_raw, _ = _fetch(session, "/", VIA_ADDRESS)
    assert b'<meta name="canvas-has-image" content="1" />' in image_raw
    assert b'<meta name="canvas-has-scene" content="0" />' in image_raw
    _, scene_raw, _ = _fetch(scene_session, "/", VIA_ADDRESS)
    assert b'<meta name="canvas-has-image" content="0" />' in scene_raw
    assert b'<meta name="canvas-has-scene" content="1" />' in scene_raw
    image = tmp_path / "both.svg"
    image.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="6"></svg>',
        encoding="utf-8",
    )
    scene = tmp_path / "both.excalidraw"
    scene.write_text(SCENE_TEXT, encoding="utf-8")
    store = server.ReviewStore(tmp_path, "both", image.name, "px", 1.0, [0.0, 0.0], scene.name)
    both = server.CanvasServer(image, store, TOKEN, port=0, scene_path=scene)
    thread = both.start_background()
    try:
        _, both_raw, _ = _fetch(both, "/", VIA_ADDRESS)
        assert b'<meta name="canvas-has-image" content="1" />' in both_raw
        assert b'<meta name="canvas-has-scene" content="1" />' in both_raw
        assert _fetch(both, "/image", VIA_ADDRESS)[0] == HTTPStatus.OK
        assert _fetch(both, "/scene", VIA_ADDRESS)[0] == HTTPStatus.OK
    finally:
        both.finish()
        both.shutdown()
        thread.join(timeout=10)


def test_load_scene_refuses_bad_files(tmp_path: Path) -> None:
    missing = tmp_path / "gone.excalidraw"
    with pytest.raises(ValueError, match="no such scene"):
        server.load_scene(missing)
    wrong = tmp_path / "scene.txt"
    wrong.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match=".excalidraw or .json"):
        server.load_scene(wrong)
    broken = tmp_path / "broken.excalidraw"
    broken.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not a JSON object"):
        server.load_scene(broken)
    bare = tmp_path / "bare.json"
    bare.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError, match="not a JSON object"):
        server.load_scene(bare)
    empty = tmp_path / "empty.excalidraw"
    empty.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="no elements list"):
        server.load_scene(empty)
    wild = tmp_path / "wild.excalidraw"
    wild.write_text('{"elements": [], "files": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="files is not an object"):
        server.load_scene(wild)


def test_the_server_refuses_neither_input(tmp_path: Path) -> None:
    store = server.ReviewStore(tmp_path, "shot", None, "px", 1.0, [0.0, 0.0])
    with pytest.raises(ValueError, match="image, a scene, or both"):
        server.CanvasServer(None, store, TOKEN)


def test_sanitize_keeps_initial_scene_agent_ids() -> None:
    kept = server._sanitize_element({"id": "ag-box-1"}, frozenset({"ag-box-1"}))
    assert kept["id"] == "ag-box-1"
    renamed = server._sanitize_element({"id": "ag-box-1"})
    assert renamed["id"] == "m-box-1"
    fresh = server._sanitize_element({"id": "ag-new"}, frozenset({"ag-box-1"}))
    assert fresh["id"] == "m-new"


def test_saving_keeps_initial_scene_agent_ids(
    scene_session: server.CanvasServer,
) -> None:
    status, _ = _save(
        scene_session,
        [
            {"id": "ag-box-1", "type": "rectangle", "x": 1, "y": 2},
            {"id": "ag-new", "type": "rectangle", "x": 3, "y": 4},
        ],
    )
    assert status == HTTPStatus.OK
    stored = json.loads((scene_session.store.directory / "shot.review.json").read_text())
    assert stored["image"] is None
    assert stored["scene"] == "loaded.excalidraw"
    assert [element["id"] for element in stored["rounds"][0]["elements"]] == [
        "ag-box-1",
        "m-new",
    ]


def test_nothing_names_cors(session: server.CanvasServer) -> None:
    for path in ("/health", f"/?token={TOKEN}"):
        _, _, headers = _fetch(session, path)
        assert not [key for key in headers if key.lower().startswith("access-control-")]


#: A sorted reference grid: x axes 1/2 at 0/4, y axes A/B at 0/8.
GRID = {
    "x": [{"label": "1", "at": 0}, {"label": "2", "at": 4}],
    "y": [{"label": "A", "at": 0}, {"label": "B", "at": 8}],
    "snap": 0.5,
}


@pytest.fixture()
def grid_session(tmp_path: Path) -> Any:
    """A live image-only session whose store carries the reference grid."""
    image = tmp_path / "shot.svg"
    image.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="6"></svg>',
        encoding="utf-8",
    )
    store = server.ReviewStore(
        tmp_path, "shot", image.name, "m", 1.0, [0.0, 0.0], None, False, dict(GRID)
    )
    app = server.CanvasServer(image, store, TOKEN, port=0)
    thread = app.start_background()
    yield app
    app.finish()
    app.shutdown()
    thread.join(timeout=10)


def _scene_ids(app: server.CanvasServer) -> tuple[int, dict[str, Any]]:
    """The ``/scene`` payload of one session, decoded as id-keyed elements."""
    status, raw, _ = _fetch(app, "/scene", VIA_HEADER)
    assert status == HTTPStatus.OK
    payload = json.loads(raw)
    return status, {item["id"]: item for item in payload["elements"]}


def test_the_scene_serves_grid_elements_without_a_scene(
    grid_session: server.CanvasServer,
) -> None:
    _, page_raw, _ = _fetch(grid_session, "/", VIA_ADDRESS)
    assert b'<meta name="canvas-has-scene" content="1" />' in page_raw
    _, by_id = _scene_ids(grid_session)
    assert set(by_id) == {
        "ag-grid-x-1",
        "ag-grid-x-1-label",
        "ag-grid-x-2",
        "ag-grid-x-2-label",
        "ag-grid-y-A",
        "ag-grid-y-A-label",
        "ag-grid-y-B",
        "ag-grid-y-B-label",
    }
    line = by_id["ag-grid-x-2"]
    assert line["type"] == "line" and line["locked"] is True
    assert line["strokeStyle"] == "dashed" and line["x"] == GRID["x"][1]["at"]
    assert by_id["ag-grid-x-2-label"]["text"] == "2"
    bar = by_id["ag-grid-y-B"]
    assert bar["type"] == "line" and bar["locked"] is True
    assert bar["strokeStyle"] == "dashed" and bar["y"] == GRID["y"][1]["at"]
    assert by_id["ag-grid-y-A-label"]["text"] == "A"


def test_the_scene_appends_grid_elements_after_a_loaded_scene(
    tmp_path: Path,
) -> None:
    """A scene file's own elements come first, then the grid overlay."""
    scene_path = tmp_path / "loaded.excalidraw"
    scene_path.write_text(SCENE_TEXT, encoding="utf-8")
    store = server.ReviewStore(
        tmp_path, "shot", None, "m", 2.0, [10.0, 20.0], scene_path.name, True, dict(GRID)
    )
    app = server.CanvasServer(None, store, TOKEN, port=0, scene_path=scene_path)
    thread = app.start_background()
    try:
        _, by_id = _scene_ids(app)
        assert by_id["ag-box-1"]["type"] == "rectangle"
        assert by_id["ag-grid-x-2"]["x"] == 10.0 + 4 * 2.0
        assert by_id["ag-grid-y-B"]["y"] == 20.0 - 8 * 2.0
    finally:
        app.finish()
        app.shutdown()
        thread.join(timeout=10)


def test_saving_keeps_grid_ids_and_records_the_grid(
    grid_session: server.CanvasServer,
) -> None:
    status, _ = _save(
        grid_session,
        [
            {"id": "ag-grid-x-1", "type": "line", "x": 0, "y": 1},
            {"id": "ag-new", "type": "rectangle", "x": 3, "y": 4},
        ],
    )
    assert status == HTTPStatus.OK
    stored = json.loads((grid_session.store.directory / "shot.review.json").read_text())
    assert [element["id"] for element in stored["rounds"][0]["elements"]] == [
        "ag-grid-x-1",
        "m-new",
    ]
    assert stored["rounds"][0]["grid"] == GRID


def test_rounds_without_a_grid_record_a_null_grid(session: server.CanvasServer) -> None:
    assert _save(session, [])[0] == HTTPStatus.OK
    stored = json.loads((session.store.directory / "shot.review.json").read_text())
    assert stored["rounds"][0]["grid"] is None


A2_WIDTH = 3507.0
A2_HEIGHT = 2480.0
A2_ORIGIN = [1329.0, 1488.0]
A2_SCALE = 100.0
LABEL_MARGIN = 8.0
LABEL_X_OFFSET = 6.0
LABEL_BOTTOM_PAD = 24.0


def _png_bytes(width: int, height: int) -> bytes:
    """Minimal PNG header bytes carrying an IHDR width and height."""
    return (
        server.PNG_MAGIC
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x02\x00\x00\x00"
    )


def _jpeg_bytes(width: int, height: int, sof_marker: int = 0xC0) -> bytes:
    """Minimal JPEG bytes with an APP0 segment followed by a SOF header."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = bytes([0xFF, sof_marker]) + struct.pack(">HBHH", 11, 8, height, width) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def test_grid_elements_fit_image_bounds_and_place_labels_inside() -> None:
    grid = {
        "x": [{"label": "1", "at": 0.0}, {"label": "2", "at": 8.0}],
        "y": [
            {"label": "BOT", "at": -10.0},
            {"label": "A", "at": 0.0},
            {"label": "B", "at": 6.0},
            {"label": "TOP", "at": 14.88},
        ],
        "snap": 0.5,
    }
    elements = server.grid_elements(
        grid, A2_ORIGIN, A2_SCALE, y_up=True, image_size=(A2_WIDTH, A2_HEIGHT)
    )
    by_id = {item["id"]: item for item in elements}
    x_line = by_id["ag-grid-x-1"]
    assert x_line["y"] == 0.0
    assert x_line["height"] == A2_HEIGHT
    assert x_line["points"] == [[0.0, 0.0], [0.0, A2_HEIGHT]]
    y_line = by_id["ag-grid-y-A"]
    assert y_line["x"] == 0.0
    assert y_line["width"] == A2_WIDTH
    assert y_line["points"] == [[0.0, 0.0], [A2_WIDTH, 0.0]]
    for item in elements:
        if item["type"] == "text":
            assert 0.0 <= item["x"] <= A2_WIDTH
            assert 0.0 <= item["y"] <= A2_HEIGHT
    assert by_id["ag-grid-x-2-label"]["x"] == A2_ORIGIN[0] + 8.0 * A2_SCALE + LABEL_X_OFFSET
    assert by_id["ag-grid-x-2-label"]["y"] == LABEL_MARGIN
    assert by_id["ag-grid-y-TOP-label"]["x"] == LABEL_MARGIN
    assert by_id["ag-grid-y-TOP-label"]["y"] == LABEL_MARGIN
    assert by_id["ag-grid-y-B-label"]["y"] == A2_ORIGIN[1] - 6.0 * A2_SCALE - 18.0
    assert by_id["ag-grid-y-BOT-label"]["y"] == A2_HEIGHT - LABEL_BOTTOM_PAD


def test_grid_elements_without_image_size_keeps_default_span() -> None:
    elements = server.grid_elements(GRID, A2_ORIGIN, 1.0, y_up=False, image_size=None)
    by_id = {item["id"]: item for item in elements}
    half = server.GRID_SPAN_PX / 2
    assert by_id["ag-grid-x-1"]["height"] == server.GRID_SPAN_PX
    assert by_id["ag-grid-x-1"]["y"] == A2_ORIGIN[1] - half
    assert by_id["ag-grid-x-1-label"]["y"] == A2_ORIGIN[1] - half
    assert by_id["ag-grid-y-A"]["width"] == server.GRID_SPAN_PX
    assert by_id["ag-grid-y-A"]["x"] == A2_ORIGIN[0] - half
    assert by_id["ag-grid-y-A-label"]["x"] == A2_ORIGIN[0] + half


def test_image_size_reads_png_and_jpeg_and_rejects_others(tmp_path: Path) -> None:
    assert server._image_size(None) is None
    assert server._image_size(tmp_path / "missing.png") is None
    png = tmp_path / "plan.png"
    png.write_bytes(_png_bytes(int(A2_WIDTH), int(A2_HEIGHT)))
    assert server._image_size(png) == (A2_WIDTH, A2_HEIGHT)
    jpg_sof0 = tmp_path / "plan_sof0.jpg"
    jpg_sof0.write_bytes(_jpeg_bytes(int(A2_WIDTH), int(A2_HEIGHT), sof_marker=0xC0))
    assert server._image_size(jpg_sof0) == (A2_WIDTH, A2_HEIGHT)
    jpg_sof2 = tmp_path / "plan_sof2.jpg"
    jpg_sof2.write_bytes(_jpeg_bytes(int(A2_WIDTH), int(A2_HEIGHT), sof_marker=0xC2))
    assert server._image_size(jpg_sof2) == (A2_WIDTH, A2_HEIGHT)
    svg = tmp_path / "plan.svg"
    svg.write_text("<svg width='10' height='10'/>", encoding="utf-8")
    assert server._image_size(svg) is None
    corrupt = tmp_path / "corrupt.jpg"
    corrupt.write_bytes(b"\xff\xd8\xff\xda\x00\x00")
    assert server._image_size(corrupt) is None


def test_scene_endpoint_sizes_grid_to_png_image_bounds(tmp_path: Path) -> None:
    image = tmp_path / "sheet.png"
    image.write_bytes(_png_bytes(int(A2_WIDTH), int(A2_HEIGHT)))
    store = server.ReviewStore(
        tmp_path, "sheet", image.name, "m", A2_SCALE, list(A2_ORIGIN), None, True, dict(GRID)
    )
    app = server.CanvasServer(image, store, TOKEN, port=0)
    thread = app.start_background()
    try:
        _, by_id = _scene_ids(app)
        assert by_id["ag-grid-x-1"]["y"] == 0.0
        assert by_id["ag-grid-x-1"]["height"] == A2_HEIGHT
        assert by_id["ag-grid-y-A"]["x"] == 0.0
        assert by_id["ag-grid-y-A"]["width"] == A2_WIDTH
        assert _save(app, [{"id": "ag-grid-x-1", "type": "line"}])[0] == HTTPStatus.OK
    finally:
        app.finish()
        app.shutdown()
        thread.join(timeout=10)


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("timed out"),
        urllib.error.URLError(TimeoutError("timed out")),
        http.client.RemoteDisconnected("closed"),
    ],
)
def test_fetch_retries_transient_errors_and_uses_timeout(
    session: server.CanvasServer,
    monkeypatch: pytest.MonkeyPatch,
    exc: BaseException,
) -> None:
    real_urlopen = urllib.request.urlopen
    timeouts: list[float | None] = []
    sleeps: list[float] = []

    def flaky(request: Any, *, timeout: float | None = None) -> Any:
        timeouts.append(timeout)
        if len(timeouts) == 1:
            raise exc
        return real_urlopen(request, timeout=timeout)

    monkeypatch.setattr(urllib.request, "urlopen", flaky)
    monkeypatch.setattr(time, "sleep", sleeps.append)

    status, raw, _ = _fetch(session, "/health")

    assert status == HTTPStatus.OK
    assert json.loads(raw) == {"ok": True}
    assert timeouts == [TIMEOUT_S, TIMEOUT_S]
    assert sleeps == [RETRY_DELAY_S]


def test_fetch_gives_up_after_bounded_retries(
    session: server.CanvasServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    sleeps: list[float] = []

    def always_timeout(_request: Any, *, timeout: float | None = None) -> Any:
        nonlocal attempts
        attempts += 1
        assert timeout == TIMEOUT_S
        raise TimeoutError("never answered")

    monkeypatch.setattr(urllib.request, "urlopen", always_timeout)
    monkeypatch.setattr(time, "sleep", sleeps.append)

    with pytest.raises(TimeoutError, match="never answered"):
        _fetch(session, "/health")

    assert attempts == TRIES
    assert sleeps == [RETRY_DELAY_S] * (TRIES - 1)


def test_fetch_returns_http_error_without_retrying(
    session: server.CanvasServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    def http_error(request: Any, *, timeout: float | None = None) -> Any:
        nonlocal attempts
        attempts += 1
        assert timeout == TIMEOUT_S
        raise urllib.error.HTTPError(
            request.full_url,
            HTTPStatus.BAD_REQUEST,
            "bad",
            http.client.HTTPMessage(),
            io.BytesIO(b"nope"),
        )

    monkeypatch.setattr(urllib.request, "urlopen", http_error)

    status, raw, _ = _fetch(session, "/health")

    assert status == HTTPStatus.BAD_REQUEST
    assert raw == b"nope"
    assert attempts == 1


def test_fetch_does_not_retry_non_timeout_url_error(
    session: server.CanvasServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    def refused(_request: Any, *, timeout: float | None = None) -> Any:
        nonlocal attempts
        attempts += 1
        assert timeout == TIMEOUT_S
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(urllib.request, "urlopen", refused)

    with pytest.raises(urllib.error.URLError, match="refused"):
        _fetch(session, "/health")

    assert attempts == 1


def test_content_length_refused_uses_timeout_constant(
    session: server.CanvasServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_conn = http.client.HTTPConnection
    timeouts: list[float | None] = []

    def recording_conn(host: str, port: int, timeout: float | None = None) -> Any:
        timeouts.append(timeout)
        return real_conn(host, port, timeout=timeout)

    monkeypatch.setattr(http.client, "HTTPConnection", recording_conn)

    assert (
        _content_length_refused(session, server.MAX_SAVE_BYTES + 1)
        == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    )
    assert timeouts == [TIMEOUT_S]
