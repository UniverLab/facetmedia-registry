"""Every metre a piece may write reaches the ace15 flow as its timesig.

The flow's encode node takes the human metre itself (``2/4``, ``3/4``,
``4/4``, ``6/8``); the runner passes the piece value through unchanged.
``_build_sent`` and ``_entry`` are driven with each metre the manifest
declares, so every mapping is pinned with no server, no GPU and no cycle.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER_PATH = ROOT / "packages" / "acestep" / "runner.py"

#: Each declared metre, carried through as the flow's own timesig.
METRES = ("2/4", "3/4", "4/4", "6/8")


def _load_runner() -> Any:
    """The acestep runner with the runner SDK stubbed, loaded once per session."""
    cached = sys.modules.get("acestep_runner_under_test")
    if cached is not None:
        return cached
    sdk = types.ModuleType("facet_runner_sdk")

    class Request:
        pass

    class Runner:
        def verb(self, name: str) -> Any:
            def register(function: Any) -> Any:
                return function

            return register

        def main(self, *args: Any) -> int:
            return 0

    sdk.Request = Request  # type: ignore[attr-defined]
    sdk.Runner = Runner  # type: ignore[attr-defined]
    sys.modules["facet_runner_sdk"] = sdk
    spec = importlib.util.spec_from_file_location("acestep_runner_under_test", RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["acestep_runner_under_test"] = module
    spec.loader.exec_module(module)
    return module


def test_the_flow_entry_carries_every_metre_through() -> None:
    """Each declared metre lands in the flow entry as its timesig."""
    runner = _load_runner()
    for metre in METRES:
        sent = runner._build_sent({"seed": 0, "steps": 8, "guidance": 7.0, "time-signature": metre})
        assert sent["time-signature"] == metre
        entry = runner._entry("strings and harpsichord", "bed", 30.0, sent)
        assert entry["timesig"] == metre


def test_an_unknown_metre_is_refused() -> None:
    """Anything outside the manifest enum never reaches a flow."""
    runner = _load_runner()
    with pytest.raises(ValueError, match="unknown time signature"):
        runner._build_sent({"time-signature": "5/4"})
