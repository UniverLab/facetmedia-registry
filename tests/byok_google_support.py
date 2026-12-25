"""Shared fakes for the byok-google tests: a stub SDK, the loaded runner and a fake HTTP layer.

The runner is loaded in-process against a stub ``facet_runner_sdk``; every
network call goes through ``_Wire``, so a test that reaches the real network
fails. Nothing here reads a real key.
"""

from __future__ import annotations

import base64
import contextlib
import email.message
import importlib.util
import io
import json
import os
import sys
import types
import urllib.error
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "byok-google"
KEY = "AIzaQ7xw2Lm9RtV4bNz8KdHe3Yp6Ca1Gs5Uj0"
SECRET_ENV = "FACET_SECRET_BYOK_GOOGLE_API_KEY"
SECRET_NAME = "byok-google-api-key"
GENERATE_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
MAY_BE_CHARGED = "may still have been charged"
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x04\x00"
    b"\x00\x00\x04\x00\x08\x06\x00\x00\x00\x00\x00\x00\x00"
)


def _stub_sdk(calls: list[str]) -> types.ModuleType:
    stub = types.ModuleType("facet_runner_sdk")

    class Request:
        def __init__(self, data: dict[str, Any]) -> None:
            self.verb = str(data.get("verb", ""))
            self.capability = str(data.get("capability", ""))
            self.depth = str(data.get("depth", "quick"))
            self.inputs = dict(data.get("inputs") or {})
            self.out_dir = Path(str(data.get("out_dir", "")))
            self.piece_dir = Path(str(data.get("piece_dir", "")))
            self.assets = [Path(str(item)) for item in data.get("assets") or []]
            self.sources = [item for item in data.get("sources") or []]
            self.post = dict(data.get("post") or {})

    class Runner:
        def __init__(self) -> None:
            self._verbs: dict[str, Any] = {}

        def verb(self, name: str):  # type: ignore[no-untyped-def]
            def register(function):  # type: ignore[no-untyped-def]
                self._verbs[name] = function
                return function

            return register

        def main(self) -> None:
            raise SystemExit(0)

    def secret(name: str) -> str:
        calls.append(name)
        variable = f"FACET_SECRET_{name.upper().replace('-', '_')}"
        try:
            return os.environ[variable]
        except KeyError:
            raise KeyError(f"secret {name} is not set; run facet secret set") from None

    stub.Request = Request  # type: ignore[attr-defined]
    stub.Runner = Runner  # type: ignore[attr-defined]
    stub.secret = secret  # type: ignore[attr-defined]
    return stub


CALLS: list[str] = []
STUB = _stub_sdk(CALLS)
sys.modules["facet_runner_sdk"] = STUB


def _load_runner() -> Any:
    if "byok_google_runner" in sys.modules:
        return sys.modules["byok_google_runner"]
    spec = importlib.util.spec_from_file_location("byok_google_runner", PACKAGE / "runner.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["byok_google_runner"] = module
    with contextlib.suppress(SystemExit):
        spec.loader.exec_module(module)
    return module


RUNNER = _load_runner()


class FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: Any) -> bool:
        return False


class Wire:
    """The fake HTTP layer: records each request and answers with one reply."""

    def __init__(self) -> None:
        self.requests: list[Any] = []
        self.timeouts: list[Any] = []
        self.reply: Any = None

    def __call__(self, request: Any, *args: Any, **kwargs: Any) -> Any:
        self.requests.append(request)
        self.timeouts.append(kwargs.get("timeout"))
        if isinstance(self.reply, BaseException):
            raise self.reply
        return FakeResponse(self.reply)


def request_for(out_dir: Path, verb: str, inputs: dict[str, Any], **extra: Any) -> Any:
    data: dict[str, Any] = {
        "verb": verb,
        "capability": "byok-google.generate",
        "depth": "quick",
        "inputs": inputs,
        "out_dir": str(out_dir),
        "piece_dir": str(out_dir),
        "assets": [],
        "sources": [],
        "post": {},
    }
    data.update(extra)
    return STUB.Request(data)  # type: ignore[attr-defined]


def image_part(payload: bytes = PNG) -> dict[str, Any]:
    """One image content item, as the Interactions REST answer documents it."""
    return {"type": "image", "data": base64.b64encode(payload).decode()}


def answer_with(*steps: dict[str, Any], **extra: Any) -> bytes:
    """A generation answer in the documented Interactions shape, with the given steps."""
    answer: dict[str, Any] = {"id": "interaction-1", "status": "completed", "steps": list(steps)}
    answer.update(extra)
    return json.dumps(answer).encode()


def model_output(*content: dict[str, Any]) -> dict[str, Any]:
    """A model_output step holding the given content items."""
    return {"type": "model_output", "content": list(content)}


def image_body(payload: bytes = PNG) -> bytes:
    """A generation answer in the Interactions shape, carrying one image."""
    return answer_with(model_output(image_part(payload)), usage={"total_tokens": 42})


def headers_of(request: Any) -> dict[str, str]:
    """The request headers, keyed in lower case."""
    return {name.lower(): str(value) for name, value in request.header_items()}


def http_error(
    url: str, code: int, body: bytes = b"{}", headers: dict[str, str] | None = None
) -> urllib.error.HTTPError:
    message = email.message.Message()
    for name, value in (headers or {}).items():
        message[name] = value
    return urllib.error.HTTPError(url, code, "x", message, io.BytesIO(body))  # type: ignore[arg-type]
