"""A failed media container names Meta's own status text, and a finished one passes.

The fake answers the container read in place of Meta's Graph: nothing touches
the network, the token or ~/.facet, and no poll sleeps.
"""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "instagram"))


def _sdk_stand_in() -> None:
    """Stand in for the runner SDK, as the verify tests do: the post module imports two names."""
    stub = types.ModuleType("facet_runner_sdk")

    def secret(name: str) -> str:
        raise KeyError(name)

    vars(stub).update(secret=secret, Request=type("Request", (), {}))
    sys.modules["facet_runner_sdk"] = stub


_sdk_stand_in()
POST = importlib.import_module("instagram_post")
CONTAINER = "C-FAILED"
CODEC_TEXT = "The video codec is not supported; use H.264"


def _answer(answer: dict[str, Any]) -> Any:
    """A stand-in for the Graph read that returns ``answer`` whatever it is asked."""

    def read(*args: Any, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["query"] == {"fields": "status_code,status"}
        return answer

    return read


def test_a_failed_container_refusal_carries_metas_status_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = {"status_code": "ERROR", "status": CODEC_TEXT}
    monkeypatch.setattr(POST.instagram_client, "_request", _answer(answer))
    with pytest.raises(ValueError) as caught:
        POST._wait_finished("token", CONTAINER)
    message = str(caught.value)
    assert CODEC_TEXT in message
    assert "ERROR" in message
    assert "nothing was published" in message


def test_a_failed_container_without_a_status_text_still_names_its_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(POST.instagram_client, "_request", _answer({"status_code": "EXPIRED"}))
    with pytest.raises(ValueError, match="could not process the media: EXPIRED; nothing"):
        POST._wait_finished("token", CONTAINER)


def test_a_finished_container_returns_without_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(POST.instagram_client, "_request", _answer({"status_code": "FINISHED"}))
    assert POST._wait_finished("token", CONTAINER) is None
