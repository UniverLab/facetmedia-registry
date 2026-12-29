"""A fake Instagram Graph server on 127.0.0.1, shared by the instagram tests.

The server answers the routes a test registers and records every request it
receives, with its method, path, query and headers, so a test can assert on
what the client sent. An unregistered route answers 404 with Meta's error
envelope. The address is loopback only and no request leaves the machine.
"""

from __future__ import annotations

import http.server
import json
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

#: The loopback address the fake listens on.
LOOPBACK = "127.0.0.1"
#: The version prefix every fake path carries, as the client builds it.
VERSION_PREFIX = "/v27.0"


@dataclass
class Reply:
    """What the fake answers on one route: a status and a raw body."""

    status: int = 200
    body: bytes = b""
    delay_s: float = 0.0


#: An answer computed from the request's query, for a route whose answer differs per call.
Responder = Callable[[dict[str, str]], dict[str, Any]]


@dataclass
class FakeGraph:
    """The routes a test registers and the requests the server has seen."""

    url: str
    routes: dict[tuple[str, str], Reply] = field(default_factory=dict)
    responders: dict[tuple[str, str], Responder] = field(default_factory=dict)
    sequences: dict[tuple[str, str], list[Reply]] = field(default_factory=dict)
    requests: list[dict[str, Any]] = field(default_factory=list)

    def route(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | bytes | None = None,
        status: int = 200,
        delay_s: float = 0.0,
    ) -> None:
        """Answer ``method path`` (path with the version prefix) with ``body``."""
        if isinstance(body, bytes):
            raw = body
        else:
            raw = json.dumps(body if body is not None else {}).encode("utf-8")
        self.routes[(method, path)] = Reply(status=status, body=raw, delay_s=delay_s)

    def sequence(self, method: str, path: str, replies: list[Reply]) -> None:
        """Answer the calls of ``method path`` in order with ``replies``; the last one repeats."""
        self.sequences[(method, path)] = list(replies)

    def respond(self, method: str, path: str, responder: Responder) -> None:
        """Answer ``method path`` with what ``responder`` computes from each request's query."""
        self.responders[(method, path)] = responder

    def seen(self, path: str) -> list[dict[str, Any]]:
        """The recorded requests whose path matches ``path`` exactly."""
        return [item for item in self.requests if item["path"] == path]


def meta_error(message: str, code: int = 190, subcode: int | None = None) -> dict[str, Any]:
    """Meta's JSON error envelope for ``message``."""
    error: dict[str, Any] = {"message": message, "type": "OAuthException", "code": code}
    if subcode is not None:
        error["error_subcode"] = subcode
    return {"error": error}


def _make_handler(graph: FakeGraph) -> type[http.server.BaseHTTPRequestHandler]:
    """A request handler bound to ``graph``: it records, then answers the route."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def _answer(self) -> None:
            parts = urllib.parse.urlsplit(self.path)
            query = {key: values[-1] for key, values in urllib.parse.parse_qs(parts.query).items()}
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length else b""
            graph.requests.append(
                {
                    "method": self.command,
                    "path": parts.path,
                    "query": query,
                    "headers": dict(self.headers.items()),
                    "body": body,
                }
            )
            key = (self.command, parts.path)
            responder = graph.responders.get(key)
            queued = graph.sequences.get(key)
            if queued:
                reply = queued.pop(0) if len(queued) > 1 else queued[0]
            elif responder is not None:
                reply = Reply(status=200, body=json.dumps(responder(query)).encode("utf-8"))
            else:
                reply = graph.routes.get(key)
            if reply is None:
                reply = Reply(
                    status=404,
                    body=json.dumps(meta_error("Unknown path", code=100)).encode("utf-8"),
                )
            if reply.delay_s:
                time.sleep(reply.delay_s)
            self.send_response(reply.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply.body)))
            self.end_headers()
            self.wfile.write(reply.body)

        def do_GET(self) -> None:  # noqa: N802 - the stdlib's handler name
            self._answer()

        def do_POST(self) -> None:  # noqa: N802 - the stdlib's handler name
            self._answer()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    return Handler


@contextmanager
def fake_graph() -> Iterator[FakeGraph]:
    """Serve a fresh fake Graph on 127.0.0.1 for the length of the block."""
    graph = FakeGraph(url="")
    server = http.server.ThreadingHTTPServer((LOOPBACK, 0), _make_handler(graph))
    graph.url = f"http://{LOOPBACK}:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield graph
    finally:
        server.shutdown()
        server.server_close()


@dataclass
class FakeS3:
    """The objects a fake S3 bucket holds, and every request it has seen.

    A PUT stores the body under its path; a GET returns it or 404; a DELETE removes
    it and answers 204, or 500 for a path listed in ``fail_delete``.
    """

    url: str
    objects: dict[str, bytes] = field(default_factory=dict)
    requests: list[dict[str, Any]] = field(default_factory=list)
    fail_delete: set[str] = field(default_factory=set)

    def uploads(self) -> list[dict[str, Any]]:
        """The recorded PUT requests, in the order they were made."""
        return [item for item in self.requests if item["method"] == "PUT"]

    def deletes(self) -> list[dict[str, Any]]:
        """The recorded DELETE requests, in the order they were made."""
        return [item for item in self.requests if item["method"] == "DELETE"]


def _make_s3_handler(store: FakeS3) -> type[http.server.BaseHTTPRequestHandler]:
    """A request handler bound to ``store``: it records the call, then stores or answers."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def _body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0") or 0)
            return self.rfile.read(length) if length else b""

        def _reply(self, status: int, body: bytes = b"") -> None:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _handle(self, method: str) -> None:
            parts = urllib.parse.urlsplit(self.path)
            body = self._body() if method == "PUT" else b""
            store.requests.append(
                {
                    "method": method,
                    "path": parts.path,
                    "query": parts.query,
                    "headers": dict(self.headers.items()),
                    "body": body,
                }
            )
            if method == "PUT":
                store.objects[parts.path] = body
                self._reply(200)
            elif method == "GET":
                if parts.path in store.objects:
                    self._reply(200, store.objects[parts.path])
                else:
                    self._reply(404, _s3_error("NoSuchKey"))
            elif parts.path in store.fail_delete:
                self._reply(500, _s3_error("InternalError"))
            else:
                store.objects.pop(parts.path, None)
                self._reply(204)

        def _dispatch(self) -> None:
            self._handle(self.command)

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    for method in ("do_PUT", "do_GET", "do_DELETE"):
        setattr(Handler, method, Handler._dispatch)
    return Handler


def _s3_error(code: str) -> bytes:
    """An S3 XML error body carrying ``code``."""
    return f'<?xml version="1.0"?><Error><Code>{code}</Code></Error>'.encode()


@contextmanager
def fake_s3() -> Iterator[FakeS3]:
    """Serve a fresh fake S3 bucket on 127.0.0.1 for the length of the block."""
    store = FakeS3(url="")
    server = http.server.ThreadingHTTPServer((LOOPBACK, 0), _make_s3_handler(store))
    store.url = f"http://{LOOPBACK}:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield store
    finally:
        server.shutdown()
        server.server_close()
