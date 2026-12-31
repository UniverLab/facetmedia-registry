"""The canvas review server: one locked image, one Excalidraw editor, no CORS.

Stdlib only. It binds ``127.0.0.1`` on a free port and serves the review
page, the vendored editor, the image under review and a tiny JSON API:

- ``GET /health`` answers without a token so the gallery can poll it.
- ``GET /`` serves the page; ``GET /image`` the image under review.
- ``GET /vendor/...`` serves the editor files from the package.
- ``POST /save`` stores one round (the scene's elements and the PNG).
- ``POST /done`` ends the session; the runner then returns the assets.

Every route except ``/health`` requires the session token: ``GET`` routes
accept it as the ``?token=`` address parameter, the ``X-Facet-Token``
header, or the session cookie the page sets (module scripts send no
headers); the two ``POST`` routes accept the address parameter or the
header. The ``POST`` routes additionally require ``Host`` to be this
server's own ``127.0.0.1:<port>`` and, when an ``Origin`` header is
present, require it to be this server's own origin. ``/save`` requires
``Content-Type: application/json`` and a body of at most 5 MB. The server
never sends a CORS header, so only a page it served can read it back.
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import json
import mimetypes
import os
import secrets
import socket
import struct
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, BinaryIO

#: Header carrying the session token after the page address did.
TOKEN_HEADER = "X-Facet-Token"
#: Cookie carrying the token to module scripts, which send no headers.
COOKIE_NAME = "canvas-token"
#: Largest ``/save`` body the server reads: 5 MB of elements and PNG.
MAX_SAVE_BYTES = 5 * 1024 * 1024
#: Seconds without any request before the server stops on its own.
IDLE_TIMEOUT_S = 30 * 60
#: How often the serve loop re-checks for ``Done`` or idleness.
POLL_S = 1.0
#: PNG magic: ``/save`` only stores real PNG data URLs.
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
#: The review file keeps at most the newest rounds.
MAX_ROUNDS = 20
#: The scene files the review loads: editable Excalidraw scenes.
SCENE_SUFFIXES = frozenset({".excalidraw", ".json"})
#: The agent id prefix of injected reference grid elements.
GRID_PREFIX = "ag-grid-"
#: Muted line colour of the reference grid, visible on either theme.
GRID_COLOR = "#868e96"
#: Reference axis lines run this long in canvas pixels, centred on origin.
GRID_SPAN_PX = 4000.0
#: Margin in pixels for grid axis labels placed inside image bounds.
GRID_LABEL_MARGIN = 8.0
#: Horizontal offset in pixels from a vertical axis line to its label.
GRID_LABEL_X_OFFSET = 6.0
#: Upward offset in pixels from a horizontal axis line to its inside label.
GRID_LABEL_Y_OFFSET = 18.0
#: Bottom padding in pixels so a horizontal axis label stays inside the image.
GRID_LABEL_Y_BOTTOM_PAD = 24.0
#: Bytes needed to read a PNG signature, IHDR tag, and big-endian dimensions.
PNG_IHDR_BYTES = 24
#: JPEG start-of-image marker and header scanning bounds.
JPEG_SOI = b"\xff\xd8"
JPEG_SOF_MARKERS = frozenset({0xC0, 0xC2})
JPEG_STANDALONE_MARKERS = frozenset({0xD8, *range(0xD0, 0xD8)})
JPEG_EOI = 0xD9
JPEG_SOS = 0xDA
JPEG_MIN_SEGMENT_LEN = 2
JPEG_SOF_MIN_LEN = 7
JPEG_SOF_HEADER_BYTES = 5


def _next_jpeg_marker(fh: BinaryIO) -> int | None:
    """Read the next JPEG marker byte after ``0xFF`` padding, or ``None``."""
    byte = fh.read(1)
    while byte and byte != b"\xff":
        byte = fh.read(1)
    if not byte:
        return None
    marker = fh.read(1)
    while marker == b"\xff":
        marker = fh.read(1)
    return marker[0] if marker else None


def _read_sof_size(fh: BinaryIO, length: int) -> tuple[float, float] | None:
    """Read ``(width, height)`` from a JPEG SOF0/SOF2 payload, or ``None``."""
    if length < JPEG_SOF_MIN_LEN:
        return None
    sof = fh.read(JPEG_SOF_HEADER_BYTES)
    if len(sof) < JPEG_SOF_HEADER_BYTES:
        return None
    height, width = struct.unpack(">HH", sof[1:5])
    return (float(width), float(height)) if width > 0 and height > 0 else None


def _jpeg_size(fh: BinaryIO) -> tuple[float, float] | None:
    """Pixel ``(width, height)`` from a JPEG stream's SOF0/SOF2 marker."""
    fh.seek(len(JPEG_SOI))
    while (marker := _next_jpeg_marker(fh)) is not None:
        if marker == 0 or marker in JPEG_STANDALONE_MARKERS:
            continue
        if marker in (JPEG_EOI, JPEG_SOS):
            break
        raw_len = fh.read(JPEG_MIN_SEGMENT_LEN)
        if len(raw_len) < JPEG_MIN_SEGMENT_LEN:
            break
        (length,) = struct.unpack(">H", raw_len)
        if length < JPEG_MIN_SEGMENT_LEN:
            break
        if marker in JPEG_SOF_MARKERS:
            return _read_sof_size(fh, length)
        fh.seek(length - JPEG_MIN_SEGMENT_LEN, os.SEEK_CUR)
    return None


def _image_size(path: Path | None) -> tuple[float, float] | None:
    """Pixel ``(width, height)`` from a PNG or JPEG header, or ``None``."""
    if path is None:
        return None
    try:
        with path.open("rb") as fh:
            head = fh.read(PNG_IHDR_BYTES)
            if len(head) >= PNG_IHDR_BYTES and head[:8] == PNG_MAGIC and head[12:16] == b"IHDR":
                width, height = struct.unpack(">II", head[16:24])
                return (float(width), float(height)) if width > 0 and height > 0 else None
            if head[:2] == JPEG_SOI:
                return _jpeg_size(fh)
    except (OSError, ValueError, struct.error):
        return None
    return None


def _grid_axes(grid: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """One grid direction's sorted axes, each with a label and a position."""
    raw = grid.get(key, [])
    if not isinstance(raw, list):
        return []
    axes = [
        {"label": str(item["label"]), "at": float(item["at"])}
        for item in raw
        if isinstance(item, dict)
        and isinstance(item.get("label"), str)
        and isinstance(item.get("at"), int | float)
        and not isinstance(item.get("at"), bool)
    ]
    return sorted(axes, key=lambda axis: axis["at"])


def _grid_x_elements(
    axes: list[dict[str, Any]],
    ox: float,
    oy: float,
    scale: float,
    image_size: tuple[float, float] | None,
) -> list[dict[str, Any]]:
    """Vertical dashed lines and labels for ``x`` grid axes."""
    half = GRID_SPAN_PX / 2
    if image_size is not None:
        line_y, line_span, label_y = 0.0, float(image_size[1]), GRID_LABEL_MARGIN
    else:
        line_y, line_span, label_y = oy - half, GRID_SPAN_PX, oy - half
    elements: list[dict[str, Any]] = []
    for axis in axes:
        label = str(axis["label"])
        px = ox + float(axis["at"]) * scale
        elements.append(
            {
                "id": f"{GRID_PREFIX}x-{label}",
                "type": "line",
                "x": px,
                "y": line_y,
                "width": 0.0,
                "height": line_span,
                "points": [[0.0, 0.0], [0.0, line_span]],
                "strokeColor": GRID_COLOR,
                "strokeStyle": "dashed",
                "locked": True,
            }
        )
        elements.append(
            {
                "id": f"{GRID_PREFIX}x-{label}-label",
                "type": "text",
                "x": px + GRID_LABEL_X_OFFSET,
                "y": label_y,
                "text": label,
                "originalText": label,
                "fontSize": 20,
                "strokeColor": GRID_COLOR,
                "locked": True,
            }
        )
    return elements


def _grid_y_elements(
    axes: list[dict[str, Any]],
    origin: tuple[float, float],
    scale: float,
    y_up: bool,
    image_size: tuple[float, float] | None,
) -> list[dict[str, Any]]:
    """Horizontal dashed lines and labels for ``y`` grid axes."""
    ox, oy = origin
    half = GRID_SPAN_PX / 2
    if image_size is not None:
        img_w, img_h = float(image_size[0]), float(image_size[1])
        line_x, line_span, label_x = 0.0, img_w, GRID_LABEL_MARGIN
    else:
        img_h = 0.0
        line_x, line_span, label_x = ox - half, GRID_SPAN_PX, ox + half
    elements: list[dict[str, Any]] = []
    for axis in axes:
        label = str(axis["label"])
        py = oy - float(axis["at"]) * scale if y_up else oy + float(axis["at"]) * scale
        label_y = (
            max(
                GRID_LABEL_MARGIN,
                min(img_h - GRID_LABEL_Y_BOTTOM_PAD, py - GRID_LABEL_Y_OFFSET),
            )
            if image_size is not None
            else py + GRID_LABEL_X_OFFSET
        )
        elements.append(
            {
                "id": f"{GRID_PREFIX}y-{label}",
                "type": "line",
                "x": line_x,
                "y": py,
                "width": line_span,
                "height": 0.0,
                "points": [[0.0, 0.0], [line_span, 0.0]],
                "strokeColor": GRID_COLOR,
                "strokeStyle": "dashed",
                "locked": True,
            }
        )
        elements.append(
            {
                "id": f"{GRID_PREFIX}y-{label}-label",
                "type": "text",
                "x": label_x,
                "y": label_y,
                "text": label,
                "originalText": label,
                "fontSize": 20,
                "strokeColor": GRID_COLOR,
                "locked": True,
            }
        )
    return elements


def grid_elements(
    grid: dict[str, Any] | None,
    origin: list[float],
    scale: float,
    y_up: bool = False,
    image_size: tuple[float, float] | None = None,
) -> list[dict[str, Any]]:
    """Locked Excalidraw axis lines and labels for one reference grid.

    Each ``x`` axis draws a vertical dashed line at ``origin[0] + at * scale``
    and each ``y`` axis a horizontal one at ``origin[1] +/- at * scale``
    (flipped about the origin when ``y_up`` holds). When ``image_size`` is
    given as ``(width, height)``, lines span the image bounds and labels sit
    inside the top and left edges; otherwise lines span ``GRID_SPAN_PX``
    centred on ``origin``. Every id starts with ``ag-grid-`` so saves keep
    them and ``marks`` skips them.
    """
    if not grid:
        return []
    ox = float(origin[0]) if len(origin) > 0 else 0.0
    oy = float(origin[1]) if len(origin) > 1 else 0.0
    return _grid_x_elements(_grid_axes(grid, "x"), ox, oy, scale, image_size) + _grid_y_elements(
        _grid_axes(grid, "y"), (ox, oy), scale, y_up, image_size
    )


def load_scene(path: Path) -> dict[str, Any]:
    """The editable scene at ``path`` as ``elements``, ``files`` and ``appState``.

    Refused unless it is an existing ``.excalidraw`` or ``.json`` file
    holding a JSON object with an ``elements`` list and, when present, a
    ``files`` dict.
    """
    if not path.is_file():
        raise ValueError(f"{path.name}: no such scene")
    if path.suffix.lower() not in SCENE_SUFFIXES:
        raise ValueError(f"{path.name}: load an .excalidraw or .json scene file")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name}: scene is not a JSON object: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: scene is not a JSON object")
    elements = data.get("elements")
    if not isinstance(elements, list) or not all(isinstance(item, dict) for item in elements):
        raise ValueError(f"{path.name}: scene holds no elements list")
    files = data.get("files", {})
    if files is not None and not isinstance(files, dict):
        raise ValueError(f"{path.name}: scene files is not an object")
    app_state = data.get("appState", {})
    if not isinstance(app_state, dict):
        app_state = {}
    return {"elements": elements, "files": files or {}, "appState": app_state}


#: Page shell pieces; the editor bundle and the session wiring fill them.
PAGE_PATH = Path(__file__).parent / "page.html"

VENDOR_DIR = Path(__file__).parent / "vendor"
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


def new_token() -> str:
    """A fresh session token for one review or gallery serving."""
    return secrets.token_urlsafe(24)


def free_port() -> int:
    """A port the kernel has just called free on the loopback interface."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclasses.dataclass
class ReviewStore:
    """The rounds one session saved, with their atomic asset writers."""

    directory: Path
    name: str
    image_name: str | None
    unit: str
    scale: float
    origin: list[float]
    scene_name: str | None = None
    y_up: bool = False
    grid: dict[str, Any] | None = None
    rounds: list[dict[str, Any]] = dataclasses.field(default_factory=list, init=False)
    saved: int = dataclasses.field(default=0, init=False)
    lock: threading.RLock = dataclasses.field(default_factory=threading.RLock, init=False)

    @property
    def review_path(self) -> Path:
        """The ``<name>.review.json`` beside the other assets."""
        return self.directory / f"{self.name}.review.json"

    def png_name(self, number: int) -> str:
        """The ``<name>-<round>.png`` file name of one round."""
        return f"{self.name}-{number}.png"

    def save(self, elements: list[dict[str, Any]], png: bytes, saved_at: str) -> dict[str, Any]:
        """Store one round: sanitize, cap at the newest, write atomically."""
        with self.lock:
            return self._save_locked(elements, png, saved_at)

    def _save_locked(
        self,
        elements: list[dict[str, Any]],
        png: bytes,
        saved_at: str,
        preserved_ids: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        """Store one round while holding ``lock``."""
        self.saved += 1
        number = self.saved
        fixed = [_sanitize_element(element, preserved_ids) for element in elements]
        (self.directory / self.png_name(number)).write_bytes(png)
        self.rounds.append(
            {
                "round": number,
                "saved_at": saved_at,
                "unit": self.unit,
                "scale": self.scale,
                "origin": list(self.origin),
                "y_up": self.y_up,
                "grid": self.grid,
                "elements": fixed,
                "png": self.png_name(number),
            }
        )
        dropped: list[dict[str, Any]] = []
        while len(self.rounds) > MAX_ROUNDS:
            dropped.append(self.rounds.pop(0))
        self.write()
        for entry in dropped:
            png_path = self.directory / str(entry.get("png", ""))
            if png_path.is_file() and png_path.parent == self.directory:
                png_path.unlink()
        return self.rounds[-1]

    def _doc(self) -> dict[str, Any]:
        """The review document: image, rounds, and the scene when set."""
        doc: dict[str, Any] = {"image": self.image_name, "rounds": self.rounds}
        if self.scene_name is not None:
            doc["scene"] = self.scene_name
        return doc

    def write(self) -> None:
        """Write the review file atomically: unique tmp file plus rename.

        The tmp name is unique per call so two overlapping writers — a save
        racing ``Done``, or two saves on a slow disk — never share one.
        """
        with self.lock:
            body = json.dumps(
                self._doc(),
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            nonce = f"{os.getpid()}-{threading.get_ident()}-{time.monotonic_ns()}"
            tmp = self.directory / f".{self.name}.{nonce}.review.json.tmp"
            tmp.write_text(body + "\n", encoding="utf-8")
            tmp.replace(self.review_path)

    def read(self) -> dict[str, Any]:
        """The review document as the ``marks`` capability reads it."""
        with self.lock:
            doc = dict(self._doc())
            doc["rounds"] = [dict(item) for item in self.rounds]
            return doc


def _sanitize_element(
    element: dict[str, Any], preserved_ids: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """One saved element: person ids never start with the agent prefix.

    Ids the loaded scene already carried stay untouched; the page already
    renames other such ids the same deterministic way, so the two sides
    agree without another round trip. This is the backstop for elements
    drawn between the page's rename pass and the save.
    """
    fixed = dict(element)
    ident = fixed.get("id")
    if not isinstance(ident, str) or not ident.startswith("ag-"):
        return fixed
    if ident in preserved_ids:
        return fixed
    rest = ident[len("ag-") :]
    fixed["id"] = f"m-{rest}" if rest else "m-renamed"
    return fixed


def _cookie_tokens(header: str) -> list[str]:
    """The session cookie's values from a ``Cookie`` header, if any."""
    found: list[str] = []
    for part in header.split(";"):
        name, sep, value = part.partition("=")
        if sep and name.strip() == COOKIE_NAME:
            found.append(value.strip().strip('"'))
    return found


def decode_png(data_url: str) -> bytes:
    """The PNG bytes of a ``data:image/png;base64,...`` URL, validated."""
    prefix = "data:image/png;base64,"
    if not data_url.startswith(prefix):
        raise ValueError("png is not a PNG data URL")
    try:
        raw = base64.b64decode(data_url[len(prefix) :], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"png is not valid base64: {exc}") from exc
    if not raw.startswith(PNG_MAGIC):
        raise ValueError("png is not a PNG image")
    return raw


class CanvasHandler(BaseHTTPRequestHandler):
    """One review session over HTTP; see the module docstring for routes."""

    server: ThreadingHTTPServer  # narrowed by CanvasServer below

    def log_message(self, _format: str, *_args: Any) -> None:
        """Quiet: the runner owns the output, not the stdlib log."""

    def _session(self) -> CanvasServer:
        session = self.server
        assert isinstance(session, CanvasServer)
        return session

    def _token_ok(self, query: dict[str, list[str]]) -> bool:
        """Whether the address, the header or the cookie carries the token.

        The page address carries ``?token=`` and the API calls carry the
        header; module scripts the page loads (the editor bundle, its
        locales, its fonts) send neither, so the page response also sets
        the session cookie and every ``GET`` accepts it.
        """
        session = self._session()
        presented = list(query.get("token", []))
        header = self.headers.get(TOKEN_HEADER)
        if header:
            presented.append(header)
        cookie = self.headers.get("Cookie")
        if cookie:
            presented.extend(_cookie_tokens(cookie))
        return any(secrets.compare_digest(str(seen), session.token) for seen in presented)

    def _host_ok(self) -> bool:
        """Whether ``Host`` names this server's own loopback address."""
        return (self.headers.get("Host") or "") == self._session().host_port

    def _origin_ok(self) -> bool:
        """Whether ``Origin``, when present, is this server's own origin."""
        origin = self.headers.get("Origin")
        return origin is None or origin == self._session().origin

    def do_GET(self) -> None:  # noqa: N802 (http.server names the verb)
        """Serve health, page, image and vendor files."""
        session = self._session()
        parsed = urllib.parse.urlparse(self.path)
        session.touch(self.headers.get("Host") or "", parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/health":
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if not self._token_ok(query):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return
        if parsed.path in ("", "/"):
            self._send_page()
        elif parsed.path == "/image":
            self._send_image()
        elif parsed.path == "/scene":
            self._send_scene()
        elif parsed.path.startswith("/vendor/"):
            self._send_vendor(parsed.path[len("/vendor/") :])
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 (http.server names the verb)
        """Store one round (``/save``) or end the session (``/done``)."""
        session = self._session()
        parsed = urllib.parse.urlparse(self.path)
        session.touch(self.headers.get("Host") or "", parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path not in ("/save", "/done"):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        if not self._token_ok(query):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return
        if not self._host_ok():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "host"})
            return
        if not self._origin_ok():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "origin"})
            return
        if parsed.path == "/done":
            self._finish_done()
            return
        self._finish_save()

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if status >= HTTPStatus.BAD_REQUEST:
            self._session().errors.append({"path": self.path, "status": int(status)})

    def _send_page(self) -> None:
        try:
            page = PAGE_PATH.read_text(encoding="utf-8")
        except OSError:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "no page"})
            return
        page = page.replace("__CANVAS_THEME__", self._session().theme)
        page = page.replace(
            "__CANVAS_HAS_IMAGE__", "1" if self._session().image_path is not None else "0"
        )
        has_scene = self._session().scene_path is not None or bool(self._session().store.grid)
        page = page.replace("__CANVAS_HAS_SCENE__", "1" if has_scene else "0")
        body = page.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Set-Cookie", f"{COOKIE_NAME}={self._session().token}; Path=/; SameSite=Strict"
        )
        self.end_headers()
        self.wfile.write(body)

    def _send_image(self) -> None:
        image_path = self._session().image_path
        if image_path is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "no image"})
            return
        try:
            raw = image_path.read_bytes()
        except OSError:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "no image"})
            return
        suffix = image_path.suffix.lower()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", IMAGE_TYPES.get(suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_scene(self) -> None:
        store = self._session().store
        scene_path = self._session().scene_path
        if scene_path is None:
            if not store.grid:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "no scene"})
                return
            scene: dict[str, Any] = {"elements": [], "files": {}, "appState": {}}
        else:
            try:
                scene = load_scene(scene_path)
            except ValueError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "no scene"})
                return
        if store.grid:
            image_size = _image_size(self._session().image_path)
            scene = {
                **scene,
                "elements": list(scene["elements"])
                + grid_elements(store.grid, store.origin, store.scale, store.y_up, image_size),
            }
        self._send_json(HTTPStatus.OK, scene)

    def _send_vendor(self, name: str) -> None:
        target = (VENDOR_DIR / urllib.parse.unquote(name)).resolve()
        try:
            inside = target.is_relative_to(VENDOR_DIR.resolve())
        except AttributeError:  # Python 3.8 fallback, never taken on 3.12
            inside = str(target).startswith(str(VENDOR_DIR.resolve()))
        if not inside or not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        guessed, _ = mimetypes.guess_type(target.name)
        try:
            raw = target.read_bytes()
        except OSError:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", guessed or "application/octet-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _finish_done(self) -> None:
        length = self.headers.get("Content-Length")
        if length:
            self.rfile.read(min(int(length), 1024))
        # Commit first: when the person hears ``Done``, it is done.
        self._session().finish()
        try:
            self._send_json(HTTPStatus.OK, {"done": True})
            self.wfile.flush()
        finally:
            # The serve loop exits on ``done`` and the runner process may
            # leave with it, so only now report the answer as delivered:
            # leaving earlier killed this handler thread before the client
            # had read the body (an ``IncompleteRead`` on ``/done``).
            self._session().done_responded.set()

    def _finish_save(self) -> None:
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        if content_type != "application/json":
            self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "json only"})
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "length"})
            return
        if length > MAX_SAVE_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "too large"})
            return
        try:
            payload = json.loads(self.rfile.read(max(length, 0)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "json"})
            return
        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "object"})
            return
        data = _save_data(payload)
        if isinstance(data, str):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": data})
            return
        elements, png = data
        self._save_round(elements, png)

    def _save_round(self, elements: list[dict[str, Any]], png: bytes) -> None:
        """Write the round, refusing a save that raced with ``Done``."""
        try:
            stored = self._session().save_round(elements, png, _utc_now())
        except RuntimeError:
            self._send_json(HTTPStatus.CONFLICT, {"error": "done"})
            return
        self._send_json(HTTPStatus.OK, {"round": stored["round"]})


def _save_data(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], bytes] | str:
    """One round's elements and PNG, or the error message refusing them."""
    elements = payload.get("elements")
    if not isinstance(elements, list) or not all(isinstance(item, dict) for item in elements):
        return "elements"
    png_url = payload.get("png")
    if not isinstance(png_url, str):
        return "png"
    try:
        return elements, decode_png(png_url)
    except ValueError as exc:
        return str(exc)


def _utc_now() -> str:
    """Now as ISO 8601 UTC, the ``saved_at`` of a round."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class CanvasServer(ThreadingHTTPServer):
    """The review server: loopback only, token-gated, idle-expiring."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        image_path: Path | None,
        store: ReviewStore,
        token: str,
        port: int = 0,
        theme: str = "dark",
        scene_path: Path | None = None,
    ) -> None:
        if theme not in ("dark", "light"):
            raise ValueError(f"theme is {theme!r}: dark or light")
        if image_path is None and scene_path is None:
            raise ValueError("a review needs an image, a scene, or both")
        super().__init__(("127.0.0.1", port), CanvasHandler)
        self.image_path = image_path
        self.store = store
        self.token = token
        self.theme = theme
        self.scene_path = scene_path
        self.initial_agent_ids = self._initial_agent_ids()
        self.port = int(self.server_address[1])
        self.last_activity = time.monotonic()
        self.done = threading.Event()
        self.done_responded = threading.Event()
        self.requests: list[dict[str, str]] = []
        self.errors: list[dict[str, Any]] = []

    @property
    def host_port(self) -> str:
        """This server's own ``Host`` value: ``127.0.0.1:<port>``."""
        return f"127.0.0.1:{self.port}"

    @property
    def origin(self) -> str:
        """This server's own origin, the only ``Origin`` a save may carry."""
        return f"http://{self.host_port}"

    @property
    def page_url(self) -> str:
        """The address the person opens: the page with the session token."""
        return f"{self.origin}/?token={self.token}"

    def touch(self, host: str, path: str) -> None:
        """Record activity: every request, health included, resets idleness."""
        self.last_activity = time.monotonic()
        self.requests.append({"host": host, "path": path})

    def finish(self) -> None:
        """End the session: the serve loop stops after this request."""
        with self.store.lock:
            self.store.write()
            self.done.set()

    def _initial_agent_ids(self) -> frozenset[str]:
        """The ``ag-*`` ids the loaded scene already carries, kept as is."""
        kept = set(self._scene_agent_ids() if self.scene_path is not None else set())
        if self.store.grid:
            kept.update(
                str(item["id"])
                for item in grid_elements(
                    self.store.grid,
                    self.store.origin,
                    self.store.scale,
                    self.store.y_up,
                    _image_size(self.image_path),
                )
                if isinstance(item.get("id"), str)
            )
        return frozenset(kept)

    def _scene_agent_ids(self) -> set[str]:
        """The ``ag-*`` ids of the loaded scene file, if it still loads."""
        assert self.scene_path is not None
        try:
            scene = load_scene(self.scene_path)
        except ValueError:
            return set()
        return {
            str(item["id"])
            for item in scene["elements"]
            if isinstance(item.get("id"), str) and str(item["id"]).startswith("ag-")
        }

    def save_round(
        self, elements: list[dict[str, Any]], png: bytes, saved_at: str
    ) -> dict[str, Any]:
        """Persist a save unless ``Done`` has already closed the session."""
        with self.store.lock:
            if self.done.is_set():
                raise RuntimeError("session is done")
            return self.store._save_locked(elements, png, saved_at, self.initial_agent_ids)

    def idle_s(self) -> float:
        """Seconds since the last request reached the server."""
        return time.monotonic() - self.last_activity

    def run_until_done(self) -> str:
        """Serve until ``Done`` or 30 idle minutes; returns why it stopped."""
        self.timeout = POLL_S
        while not self.done.is_set():
            self.handle_request()
            if self.idle_s() >= IDLE_TIMEOUT_S:
                self.store.write()
                return "idle"
        # The ``/done`` handler signals ``done`` before its answer is on
        # the wire; wait for the delivery report so the runner cannot leave
        # (and take this process with it) before the client reads the body.
        self.done_responded.wait(timeout=10)
        return "done"

    def start_background(self) -> threading.Thread:
        """Serve in a daemon thread; the caller stops it with ``finish``."""
        thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1})
        thread.daemon = True
        thread.start()
        return thread


def serve_forever(server: CanvasServer) -> str:
    """Block serving one session; returns ``"done"`` or ``"idle"``."""
    try:
        return server.run_until_done()
    finally:
        # No shutdown: the loop above is handle_request, not serve_forever,
        # whose shutdown gate this never opened; closing suffices.
        server.server_close()
