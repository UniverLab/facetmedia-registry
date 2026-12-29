"""The registry's shared ComfyUI client: server, flows, video probe and doctor.

The package-agnostic half of a ComfyUI package runner, pulled into the
environment as ``facet_lib.comfyclient`` and declared with the top-level
``uses`` key. Every function receives what used to come from a package's
module state as explicit parameters; none of them reads a package's own
files. The calling package keeps only its flow and capability names, its
size defaults, its model map and its thin entry-point wiring.

Requires: imageio-ffmpeg
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import imageio_ffmpeg

#: The server facet starts for the verb; the fallback is the lab's own port.
DEFAULT_SERVER_URL = "http://127.0.0.1:8188"
HEALTH_TIMEOUT_S = 2.0
HEALTHY_STATUS = (200, 300)
HISTORY_TIMEOUT_S = 900.0
HISTORY_POLL_S = 0.5
NVIDIA_SMI_TIMEOUT_S = 4.0
ERROR_TAIL_CHARS = 2000
#: The lab's multipart boundary and timeout for posting an image.
UPLOAD_BOUNDARY = "----facet-upload"
UPLOAD_TIMEOUT_S = 60.0
FFMPEG_TIMEOUT_S = 300.0
#: Every FFmpeg call: no stdin, so a terminal keypress never cuts a probe.
FFMPEG_FLAGS = ("-nostdin", "-hide_banner")
#: FFmpeg's ``-i`` header: the stream's ``1280x704`` and its ``24 fps``.
VIDEO_STREAM = re.compile(r"Video: .*?, (\d+)x(\d+)")
VIDEO_RATE = re.compile(r"(\d+(?:\.\d+)?) fps")
#: The final ``frame=  49`` of a decode-to-null pass.
FRAME_COUNT = re.compile(r"frame=\s*(\d+)")


def manifest(package_dir: Path) -> dict[str, Any]:
    """The parsed package.toml, for the tool identity and the server pin."""
    return tomllib.loads((package_dir / "package.toml").read_text(encoding="utf-8"))


def tool(manifest: dict[str, Any]) -> dict[str, str]:
    """The manifest's tool identity, so records name the real tool."""
    return {"name": str(manifest["tool_name"]), "version": str(manifest["version"])}


def server_dir(manifest: dict[str, Any]) -> Path:
    """The checkout ``facet pull`` made, under ``<home>/servers/<name>/<version>``.

    ``FACET_MODELS`` is ``<home>/models/direct``, so two parents reach the
    facet home; the checkout's own directory is named after the short rev.
    """
    home = Path(os.environ.get("FACET_MODELS", "")).parent.parent
    rev = str(manifest["engine"]["server"]["rev"])
    return home / "servers" / str(manifest["name"]) / str(manifest["version"]) / rev[:12]


def checkout(manifest: dict[str, Any], pull_fix: str) -> Path:
    """The ComfyUI checkout; missing means facet has not pulled it yet."""
    directory = server_dir(manifest)
    if not (directory / "main.py").is_file():
        raise ValueError(f"{directory}: no ComfyUI checkout; run {pull_fix}")
    return directory


def link_models(req: Any, checkout: Path, model_dirs: dict[str, str]) -> None:
    """Link every model into the clone where ComfyUI looks, refreshed each run."""
    for model_id, relative in model_dirs.items():
        source = req.model_path(model_id)
        target = checkout / relative / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        target.symlink_to(source)


def flow(flows_dir: Path, name: str) -> dict[str, Any]:
    """The API graph of ``name``, shipped beside the runner as ``flows/<name>.json``."""
    return json.loads((flows_dir / f"{name}.json").read_text(encoding="utf-8"))


#: A loader input carries a model file, except the sampler picked by name.
MODEL_NAME_SUFFIX = "_name"
MODEL_NAME_EXCEPTIONS = frozenset({"sampler_name"})


def flow_path(req: Any) -> Path:
    """The piece's own flow file, resolved relative to the piece."""
    raw = req.inputs.get("flow")
    path = Path(str(raw))
    return path if path.is_absolute() else req.piece_dir / path


def custom_flow(path: Path) -> dict[str, Any]:
    """The piece's own flow file: the package shape (about/params/graph)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: cannot read the flow: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("graph"), dict):
        raise ValueError(f"{path}: the flow needs a dict graph")
    params = data.get("params", {})
    if not isinstance(params, dict):
        raise ValueError(f"{path}: the flow params need a dict")
    return data


def flow_digest(path: Path) -> str:
    """The sha256 of the flow file, for the record's provenance."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def model_files(manifest: dict[str, Any]) -> list[str]:
    """The basenames of the manifest's model files, the only ones a flow may load."""
    models = manifest.get("models")
    names = {
        Path(str(model["path"])).name
        for model in models
        if isinstance(models, list) and isinstance(model, dict) and "path" in model
    }
    return sorted(names)


def model_inputs(graph: dict[str, Any]) -> list[tuple[str, Any]]:
    """Every ``(key, value)`` the graph loads a model file through."""
    found: list[tuple[str, Any]] = []
    for body in graph.values():
        inputs = body.get("inputs") if isinstance(body, dict) else None
        if not isinstance(inputs, dict):
            continue
        for key, value in inputs.items():
            if key.endswith(MODEL_NAME_SUFFIX) and key not in MODEL_NAME_EXCEPTIONS:
                found.append((key, value))
    return found


def check_models(graph: dict[str, Any], filled: dict[str, Any], allowed: list[str]) -> None:
    """Every model file the graph loads is one of facet's pinned files.

    A ``"$key"`` placeholder resolves through the filled values first; facet
    installs no custom nodes or models, so anything else fails before the
    server starts.
    """
    names = sorted(set(allowed))
    for key, raw in model_inputs(graph):
        if isinstance(raw, str) and raw.startswith("$"):
            name = raw[1:]
            if name not in filled:
                raise ValueError(f"the flow needs {name}, which the piece does not give")
            value = filled[name]
        else:
            value = raw
        if not isinstance(value, str) or value not in names:
            raise ValueError(f"{key}: {value!r} is not a facet model; allowed: {', '.join(names)}")


def values(flow: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """The flow's params first, then the entry: the lab's fill order."""
    params = flow.get("params")
    filled = params if isinstance(params, dict) else {}
    unknown = set(entry) - set(filled) - placeholders(flow["graph"])
    if unknown:
        raise ValueError(f"unknown keys {sorted(unknown)} for this flow")
    return {**filled, **entry}


def placeholders(value: Any) -> set[str]:
    """Every ``"$key"`` the graph fills, as the lab's ``placeholders`` does."""
    if isinstance(value, dict):
        return set().union(*(placeholders(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(placeholders(item) for item in value))
    if isinstance(value, str) and value.startswith("$"):
        return {value[1:]}
    return set()


def fill(value: Any, values: dict[str, Any]) -> Any:
    """Replace every ``"$key"`` with ``values[key]``, keeping the value's type."""
    if isinstance(value, dict):
        return {key: fill(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [fill(item, values) for item in value]
    if isinstance(value, str) and value.startswith("$"):
        name = value[1:]
        if name not in values:
            raise ValueError(f"the flow needs {name}, which the piece does not give")
        return values[name]
    return value


def server_url() -> str:
    return os.environ.get("FACET_SERVER_URL", DEFAULT_SERVER_URL).rstrip("/")


def open_url(url: str, payload: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
    """One HTTP call: a JSON body on POST, none on GET."""
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(request, timeout=timeout)


def get_json(path: str, timeout: float = 30.0) -> Any:
    with open_url(server_url() + path, None, timeout) as response:
        return json.load(response)


def post_json(path: str, payload: dict[str, Any], timeout: float = 30.0) -> Any:
    with open_url(server_url() + path, payload, timeout) as response:
        return json.load(response)


def get_bytes(path: str, timeout: float = 60.0) -> bytes:
    with open_url(server_url() + path, timeout=timeout) as response:
        return response.read()


def upload_body(path: Path) -> bytes:
    """The lab's multipart body: ``overwrite`` first, then the file as ``image``."""
    head = (
        f"--{UPLOAD_BOUNDARY}\r\n"
        'Content-Disposition: form-data; name="overwrite"\r\n\r\n'
        "true\r\n"
        f"--{UPLOAD_BOUNDARY}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{path.name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    return head + path.read_bytes() + f"\r\n--{UPLOAD_BOUNDARY}--\r\n".encode()


def upload(path: Path) -> str:
    """Upload ``path`` to the server's input folder; the name a LoadImage expects."""
    request = urllib.request.Request(
        server_url() + "/upload/image",
        data=upload_body(path),
        headers={"Content-Type": f"multipart/form-data; boundary={UPLOAD_BOUNDARY}"},
    )
    with urllib.request.urlopen(request, timeout=UPLOAD_TIMEOUT_S) as response:
        answer = json.load(response)
    name = answer.get("name") if isinstance(answer, dict) else None
    if not isinstance(name, str) or not name:
        raise RuntimeError(f"{path}: the server uploaded no name")
    subfolder = answer.get("subfolder")
    return f"{subfolder}/{name}" if subfolder else name


#: Stall watches opened by ``submit`` for a job, taken over by ``history`` for the same prompt id.
_PENDING_WATCHES: dict[str, _StallWatch] = {}


def submit(graph: dict[str, Any]) -> str:
    """POST the graph; ComfyUI answers the prompt id that owns the job.

    On AMD under WSL2 the stall watch's websocket is opened first and its client
    id goes in the request too: ComfyUI sends ``executing`` and ``executed``
    only to the client that submitted the job, so the watch needs to be that
    client. Everywhere else the request is the bare graph, as always.
    """
    payload: dict[str, Any] = {"prompt": graph}
    ws: _Ws | None = None
    if _is_amd_wsl2():
        client_id = str(uuid.uuid4())
        try:
            ws = _ws_connect(_ws_url(client_id))
            payload["client_id"] = client_id
        except OSError:
            ws = None
    try:
        answer = post_json("/prompt", payload)
    except urllib.error.HTTPError as error:
        if ws is not None:
            ws.sock.close()
        detail = error.read().decode("utf-8", "replace")[:ERROR_TAIL_CHARS]
        raise RuntimeError(f"ComfyUI rejected the flow: {detail}") from None
    except BaseException:
        if ws is not None:
            ws.sock.close()
        raise
    prompt_id = answer.get("prompt_id") if isinstance(answer, dict) else None
    if not isinstance(prompt_id, str) or not prompt_id:
        if ws is not None:
            ws.sock.close()
        raise RuntimeError("ComfyUI answered no prompt id")
    if ws is not None:
        _PENDING_WATCHES[prompt_id] = _StallWatch(ws, prompt_id, time.monotonic())
    return prompt_id


def history(prompt_id: str, timeout_s: float = HISTORY_TIMEOUT_S) -> dict[str, Any]:
    """Poll /history until the job is complete, as the lab's script does.

    The deadline is ``timeout_s`` seconds of total wait from this call. On AMD
    under WSL2 a websocket also ends a job that stops advancing (see
    ``_StallWatch``); everywhere else the wait is the total deadline alone.
    """
    path = f"/history/{urllib.parse.quote(prompt_id)}"
    deadline = time.monotonic() + timeout_s
    watch = _PENDING_WATCHES.pop(prompt_id, None) or _stall_watch(prompt_id)
    try:
        while time.monotonic() < deadline:
            answer = get_json(path)
            entry = answer.get(prompt_id) if isinstance(answer, dict) else None
            if isinstance(entry, dict) and entry.get("status", {}).get("completed") is not None:
                return entry
            if watch is not None:
                watch.poll(time.monotonic())
            time.sleep(HISTORY_POLL_S)
    finally:
        if watch is not None:
            watch.close()
    raise RuntimeError(f"{prompt_id}: ComfyUI did not finish within {timeout_s:.0f} s")


#: Silence a job may keep before it counts as stopped. Loading a model is
#: silent until the first sampling step, and a slow WSL disk can take minutes.
STALL_BEFORE_PROGRESS_S = 900.0
STALL_AFTER_PROGRESS_S = 300.0
#: How long one drain of the websocket waits for the next frame.
WS_DRAIN_S = 0.05
WS_RECV_BYTES = 65536
#: Frame layout: two header bytes, then a 16- or 64-bit length when the short length says so.
WS_HEAD_BYTES = 2
WS_LEN_MASK = 0x7F
WS_LEN_SHORT_MAX = 125
WS_LEN_16 = 126
WS_LEN_64 = 127
WS_MASK_BYTES = 4
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_TEXT = 0x1
WS_CLOSE = 0x8
WS_PING = 0x9
WS_PONG = 0xA
#: The ComfyUI events that show a job moving; ``progress`` also ends the loading wait.
ADVANCING_EVENTS = frozenset({"progress", "executing", "executed"})
#: A system-stats device name or type that marks an AMD card.
AMD_DEVICE_MARKERS = ("amd", "radeon", "gfx")
STALL_TEMPLATE = (
    "{prompt_id}: the job stopped advancing after {seconds:.0f} s with no progress from "
    "ComfyUI. On AMD under WSL2 a full card can hang the process instead of raising a memory "
    "error. Try a smaller size or fewer frames, close other programs that use the card, then "
    "stop the hung ComfyUI server process before trying again."
)


class _Ws:
    """A connected websocket: its socket and the bytes not yet read as frames."""

    def __init__(self, sock: socket.socket, buffer: bytes = b"") -> None:
        self.sock = sock
        self.buffer = bytearray(buffer)


def _take_frame(buffer: bytearray) -> tuple[int, bytes] | None:
    """Remove one whole server frame from ``buffer`` and return its opcode and payload."""
    if len(buffer) < WS_HEAD_BYTES:
        return None
    opcode = buffer[0] & 0x0F
    length = buffer[1] & WS_LEN_MASK
    offset = WS_HEAD_BYTES
    if length in (WS_LEN_16, WS_LEN_64):
        size = 2 if length == WS_LEN_16 else 8
        offset = WS_HEAD_BYTES + size
        if len(buffer) < offset:
            return None
        length = int.from_bytes(buffer[WS_HEAD_BYTES:offset], "big")
    if len(buffer) < offset + length:
        return None
    payload = bytes(buffer[offset : offset + length])
    del buffer[: offset + length]
    return opcode, payload


def _masked_frame(opcode: int, payload: bytes) -> bytes:
    """A client frame: FIN set, the payload masked as RFC 6455 requires."""
    mask = os.urandom(WS_MASK_BYTES)
    size = len(payload)
    if size <= WS_LEN_SHORT_MAX:
        head = bytes([0x80 | opcode, 0x80 | size])
    else:
        head = bytes([0x80 | opcode, 0x80 | WS_LEN_16]) + size.to_bytes(2, "big")
    return (
        head
        + mask
        + bytes(byte ^ mask[index % WS_MASK_BYTES] for index, byte in enumerate(payload))
    )


def _read_head(sock: socket.socket) -> tuple[bytes, bytes]:
    """The HTTP response head and whatever followed it in the same reads."""
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(WS_RECV_BYTES)
        if not chunk:
            raise ConnectionError("ComfyUI closed the websocket handshake")
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    return head, rest


def _handshake(sock: socket.socket, url: str, key: str) -> bytes:
    """Send the upgrade request and check the 101 answer; returns the bytes read past it."""
    parts = urllib.parse.urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    sock.sendall(
        (
            f"GET {target} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ).encode()
    )
    head, rest = _read_head(sock)
    digest = hashlib.sha1((key + WS_GUID).encode(), usedforsecurity=False).digest()
    accept = base64.b64encode(digest).decode()
    lines = head.decode("latin-1").split("\r\n")
    if " 101 " not in lines[0] or f"Sec-WebSocket-Accept: {accept}" not in lines:
        raise ConnectionError(f"{url}: ComfyUI refused the websocket: {lines[0]}")
    return rest


def _ws_connect(url: str) -> _Ws:
    """Open a ``ws://`` URL with the stdlib: the RFC 6455 handshake, nothing else."""
    parts = urllib.parse.urlsplit(url)
    sock = socket.create_connection(
        (parts.hostname or "127.0.0.1", parts.port or 80), timeout=HEALTH_TIMEOUT_S
    )
    key = base64.b64encode(os.urandom(16)).decode()
    try:
        rest = _handshake(sock, url, key)
    except OSError:
        sock.close()
        raise
    return _Ws(sock, rest)


def _ws_recv_text(ws: _Ws, timeout: float) -> str | None:
    """The next text message, or ``None`` when none arrives within ``timeout``.

    Binary frames (ComfyUI's previews) are read and dropped; a ping is answered.
    """
    ws.sock.settimeout(timeout)
    while True:
        frame = _take_frame(ws.buffer)
        if frame is None:
            try:
                chunk = ws.sock.recv(WS_RECV_BYTES)
            except TimeoutError:
                return None
            if not chunk:
                raise ConnectionError("ComfyUI closed the websocket")
            ws.buffer.extend(chunk)
            continue
        opcode, payload = frame
        if opcode == WS_TEXT:
            return payload.decode("utf-8", "replace")
        if opcode == WS_CLOSE:
            raise ConnectionError("ComfyUI closed the websocket")
        if opcode == WS_PING:
            ws.sock.sendall(_masked_frame(WS_PONG, payload))


def _ws_url(client_id: str | None = None) -> str:
    """The server websocket, under the given client id (a new one by default)."""
    return (
        f"ws://{urllib.parse.urlsplit(server_url()).netloc}/ws?clientId={client_id or uuid.uuid4()}"
    )


class _StallWatch:
    """Ends a job that stops advancing: silence on its websocket past the limit.

    A ``progress``, ``executing`` or ``executed`` event for the job resets the
    silence. The limit is ``STALL_BEFORE_PROGRESS_S`` until the first
    ``progress`` event, then ``STALL_AFTER_PROGRESS_S``. A closed websocket
    turns the watch off: the total deadline still holds.
    """

    def __init__(self, ws: _Ws, prompt_id: str, now: float) -> None:
        self._ws = ws
        self._prompt_id = prompt_id
        self._last = now
        self._progressed = False
        self._lost = False

    def poll(self, now: float) -> None:
        """Read what ComfyUI sent since the last poll; raise once the job is silent too long."""
        self._drain(now)
        limit = STALL_AFTER_PROGRESS_S if self._progressed else STALL_BEFORE_PROGRESS_S
        silent = now - self._last
        if not self._lost and silent >= limit:
            raise RuntimeError(STALL_TEMPLATE.format(prompt_id=self._prompt_id, seconds=silent))

    def close(self) -> None:
        self._ws.sock.close()

    def _drain(self, now: float) -> None:
        if self._lost:
            return
        try:
            while (text := _ws_recv_text(self._ws, WS_DRAIN_S)) is not None:
                self._note(text, now)
        except OSError:
            self._lost = True

    def _note(self, text: str, now: float) -> None:
        try:
            message = json.loads(text)
        except ValueError:
            return
        data = message.get("data") if isinstance(message, dict) else None
        if not isinstance(data, dict) or data.get("prompt_id") != self._prompt_id:
            return
        kind = message.get("type")
        if kind not in ADVANCING_EVENTS:
            return
        self._last = now
        self._progressed = self._progressed or kind == "progress"


def _is_wsl2() -> bool:
    """True under WSL2: the kernel release says so, or WSL sets its variables."""
    if "microsoft" in platform.release().lower():
        return True
    return bool(os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"))


def _is_amd_device(device: Any) -> bool:
    if not isinstance(device, dict):
        return False
    text = f"{device.get('name', '')} {device.get('type', '')}".lower()
    return any(marker in text for marker in AMD_DEVICE_MARKERS)


def _is_amd_wsl2() -> bool:
    """True on an AMD card under WSL2, read from ComfyUI's system stats; any failure is False."""
    if not _is_wsl2():
        return False
    try:
        stats = get_json("/system_stats", HEALTH_TIMEOUT_S)
    except (OSError, ValueError):
        return False
    devices = stats.get("devices") if isinstance(stats, dict) else None
    return isinstance(devices, list) and any(_is_amd_device(device) for device in devices)


def _stall_watch(prompt_id: str) -> _StallWatch | None:
    """A stall watch for the job on AMD under WSL2; ``None`` everywhere else."""
    if not _is_amd_wsl2():
        return None
    try:
        ws = _ws_connect(_ws_url())
    except OSError:
        return None
    return _StallWatch(ws, prompt_id, time.monotonic())


def error_detail(status: dict[str, Any]) -> Any:
    """The execution error's message, or the status itself when there is none."""
    messages = status.get("messages")
    for message in messages if isinstance(messages, list) else []:
        if not isinstance(message, list) or not message or message[0] != "execution_error":
            continue
        payload = message[1:]
        if not payload:
            continue
        if isinstance(payload[0], dict):
            return payload[0].get("exception_message", "") or payload[0]
    return status


def images(history: dict[str, Any]) -> list[dict[str, Any]]:
    """The output images of a completed job; a failed job raises."""
    status = history.get("status")
    status = status if isinstance(status, dict) else {}
    if status.get("status_str") != "success":
        raise RuntimeError(f"generation failed: {error_detail(status)}")
    outputs = history.get("outputs")
    found = [
        image
        for output in (outputs if isinstance(outputs, dict) else {}).values()
        for image in output.get("images", [])
        if isinstance(image, dict)
    ]
    if not found:
        raise RuntimeError("generation finished without an image")
    return found


def ffmpeg_exe() -> str:
    """The FFmpeg binary ``imageio-ffmpeg`` ships; the package depends on it."""
    return str(imageio_ffmpeg.get_ffmpeg_exe())


def ffmpeg_output(*args: str) -> str:
    """One FFmpeg pass, its stdout and stderr together: the info it prints."""
    done = subprocess.run(
        [ffmpeg_exe(), *FFMPEG_FLAGS, *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=FFMPEG_TIMEOUT_S,
    )
    return done.stdout + done.stderr


def probe_video(path: Path) -> dict[str, Any]:
    """The MP4's width, height, frame rate and frame count, as FFmpeg reads them."""
    header = ffmpeg_output("-i", str(path))
    stream = VIDEO_STREAM.search(header)
    rate = VIDEO_RATE.search(header)
    if stream is None or rate is None:
        raise ValueError(f"{path}: FFmpeg read no video stream")
    counted = ffmpeg_output("-i", str(path), "-map", "0:v:0", "-f", "null", "-")
    frames = FRAME_COUNT.findall(counted)
    if not frames:
        raise ValueError(f"{path}: FFmpeg counted no frames")
    return {
        "width": int(stream.group(1)),
        "height": int(stream.group(2)),
        "fps": float(rate.group(1)),
        "frames": int(frames[-1]),
    }


def verify_video(path: Path, thresholds: dict[str, Any], fps_tolerance: float) -> dict[str, Any]:
    """The MP4 opens, at the thresholds' size, frame rate and frame count."""
    try:
        metrics = probe_video(path)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": thresholds,
            "verifier": "ffmpeg",
        }
    passed = (
        metrics["width"] == thresholds["width"]
        and metrics["height"] == thresholds["height"]
        and abs(metrics["fps"] - thresholds["fps"]) <= fps_tolerance
        and metrics["frames"] == thresholds["frames"]
    )
    return {
        "file": path.name,
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": "ffmpeg",
    }


def check(name: str, ok: bool, detail: str, fix: str = "") -> dict[str, Any]:
    """One doctor check; every failure names what fixes it."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix}


def nvidia_smi(*args: str) -> subprocess.CompletedProcess[str] | None:
    """One nvidia-smi query, or ``None`` when the command cannot run."""
    try:
        return subprocess.run(
            ["nvidia-smi", *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=NVIDIA_SMI_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def healthy(url: str) -> bool:
    """True when ``url`` answers 2xx within the short health timeout."""
    try:
        with urllib.request.urlopen(url, timeout=HEALTH_TIMEOUT_S) as response:
            status: int = response.status
            return HEALTHY_STATUS[0] <= status < HEALTHY_STATUS[1]
    except (OSError, ValueError):
        return False


AMD_PCI_VENDOR = "0x1002"


def _amd_card_without_nvidia_smi() -> bool:
    """True on a machine with an AMD card: native (/dev/kfd, the AMD vendor in sysfs) or under WSL2.

    Under WSL2 /dev/dxg also exists with an NVIDIA card, so it proves nothing here: facet itself
    sets HSA_ENABLE_DXG_DETECTION=1 in the runner's environment only when it found an AMD card
    through WSL2, and that variable is what this reads. Only asked after nvidia-smi could not
    run, so a working NVIDIA machine never gets here.
    """
    if os.environ.get("HSA_ENABLE_DXG_DETECTION") == "1" or Path("/dev/kfd").exists():
        return True
    try:
        vendors = [
            path.read_text().strip() for path in Path("/sys/class/drm").glob("card*/device/vendor")
        ]
    except OSError:
        return False
    return AMD_PCI_VENDOR in vendors


def doctor_gpu() -> dict[str, Any]:
    """nvidia-smi sees an NVIDIA GPU; on an AMD machine facet's own doctor owns the card check."""
    done = nvidia_smi("-L")
    if done is None and _amd_card_without_nvidia_smi():
        return check(
            "gpu", True, "an AMD card: facet's own GPU check covers it, nvidia-smi does not apply"
        )
    if done is None:
        return check("gpu", False, "nvidia-smi cannot run", "install the NVIDIA driver")
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    ok = done.returncode == 0 and bool(lines)
    detail = lines[0] if ok else f"nvidia-smi exited {done.returncode} with no GPU"
    return check("gpu", ok, detail, "install the NVIDIA driver")


def doctor_gpu_free() -> dict[str, Any]:
    """No other process holds GPU memory: one model at a time."""
    if healthy(server_url() + "/system_stats"):
        return check("gpu_free", True, "the server facet started owns the GPU")
    done = nvidia_smi("--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader")
    if done is None and _amd_card_without_nvidia_smi():
        return check("gpu_free", True, "an AMD card: no per-process listing, one model at a time")
    if done is None:
        return check("gpu_free", False, "nvidia-smi cannot list compute apps", "check nvidia-smi")
    users = [line for line in done.stdout.splitlines() if line.strip()]
    ok = done.returncode == 0 and not users
    detail = "no other process holds GPU memory" if ok else "; ".join(users[:3])
    return check("gpu_free", ok, detail, "stop the other GPU job: one model at a time")


def doctor_models(req: Any, manifest: dict[str, Any], pull_fix: str) -> dict[str, Any]:
    """Every manifest model is downloaded with its declared byte count.

    A model that asks for the person's acceptance (``requires_acceptance``) and is not
    downloaded is information, named in the detail: facet does not fetch it until the
    licence is accepted, and the run gates it per piece. A model with no such condition that
    is missing, and any downloaded model of another size, is a failure.
    """
    present: list[str] = []
    problems: list[str] = []
    pending: list[str] = []
    models = manifest.get("models")
    for model in models if isinstance(models, list) else []:
        model_id = str(model["id"])
        expected = int(model["bytes"])
        waiting = bool(model.get("requires_acceptance"))
        try:
            path = req.model_path(model_id)
            size = path.stat().st_size
        except (KeyError, FileNotFoundError):
            (pending if waiting else problems).append(
                model_id if waiting else f"{model_id}: missing"
            )
            continue
        except OSError:
            problems.append(f"{model_id}: missing")
            continue
        if size == expected:
            present.append(model_id)
        else:
            problems.append(f"{model_id}: {size} of {expected} bytes")
    ok = not problems
    detail = f"{len(present)} model(s) present" if ok else "; ".join(problems)
    if pending:
        detail += f"; not downloaded, licence not accepted yet: {', '.join(pending)}"
    return check("models", ok, detail) if ok else check("models", ok, detail, pull_fix)


#: The fix doctor names for capped weights unless a package gives its own.
FLUX_CAPPED_FIX = (
    "commercial use of the capped models needs under US$5M/yr revenue "
    "(FLUX Kommunity License); for uncapped commercial use pick workflow "
    '"flux2-klein-4b"'
)


def doctor_licenses(manifest: dict[str, Any], capped_fix: str | None = None) -> dict[str, Any]:
    """Every capped model id with its license tier, as information.

    A model with ``commercial_use`` false (the FLUX Kommunity rows, capped
    at US$5M/yr revenue) is named in the detail with the cap, so a capped
    weight is never mistaken for an uncapped one, but the check passes: a
    cap says what the produced asset may be used for, not that this machine
    cannot run. Refusing to use a model whose licence is not accepted is the
    per-piece gate's job in ``facet run``. ``capped_fix`` replaces the FLUX
    cap text for a package whose capped tier is another license.
    """
    models = manifest.get("models")
    rows = [model for model in models if isinstance(models, list) and isinstance(model, dict)]
    capped = sorted(str(model["id"]) for model in rows if not model.get("commercial_use", True))
    if not capped:
        return check("licenses", True, "every model allows commercial use")
    tiers = sorted({str(model["spdx"]) for model in rows if not model.get("commercial_use", True)})
    allowed = len(rows) - len(capped)
    detail = f"{allowed} of {len(rows)} models allow commercial use"
    detail += f"; capped: {', '.join(capped)} ({', '.join(tiers)})"
    fix = capped_fix if capped_fix is not None else FLUX_CAPPED_FIX
    return check("licenses", True, f"{detail}. {fix}")


def doctor_checkout(manifest: dict[str, Any], pull_fix: str) -> dict[str, Any]:
    """The pinned ComfyUI checkout exists with its main.py."""
    directory = server_dir(manifest)
    ok = (directory / "main.py").is_file()
    detail = f"ComfyUI checkout at {directory}" if ok else f"{directory}: no main.py"
    return check("checkout", ok, detail, pull_fix)


def doctor_server() -> dict[str, Any]:
    """Full depth: the server facet started for the doctor answers /system_stats."""
    url = server_url() + "/system_stats"
    ok = healthy(url)
    detail = f"{url} answers" if ok else f"{url} does not answer"
    return check("server", ok, detail, "run a piece so facet starts ComfyUI; check its log")
