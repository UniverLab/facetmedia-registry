"""The monthly model-watch graph definition and its watched-pin list.

``graphs/model-watch/`` holds a portable canopy graph that checks facet's
pinned models against public release endpoints and queues one update spec per
finding. These tests pin the contract: full pin coverage, a validatable graph
document, a documented cadence, and guard rails in the watcher prompt.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WATCH_DIR = ROOT / "graphs" / "model-watch"
PINS_FILE = WATCH_DIR / "watched-pins.toml"
GRAPH_FILE = WATCH_DIR / "graph.json"
README_FILE = WATCH_DIR / "README.md"
QUEUE_ID = "11cf01d0-3a16-47c4-9b7b-7bc225c8df6e"


def _manifest_pins() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for manifest in sorted((ROOT / "packages").glob("*/package.toml")):
        with open(manifest, "rb") as handle:
            data = tomllib.load(handle)
        for model in data.get("models", []):
            found.add((manifest.parent.name, model["id"]))
    return found


def _watched_pins() -> set[tuple[str, str]]:
    with open(PINS_FILE, "rb") as handle:
        data = tomllib.load(handle)
    return {(pin["package"], pin["id"]) for pin in data["pin"]}


def _graph() -> dict:
    return json.loads(GRAPH_FILE.read_text(encoding="utf-8"))


def _agent_prompt() -> str:
    for node in _graph()["nodes"]:
        if node["kind"] == "agent":
            return str(node["config"]["prompt_template"])
    raise AssertionError("model-watch graph has no agent node")


def test_pins_cover_manifests() -> None:
    """Every [[models]] id in every package manifest has a watched-pins row."""
    missing = _manifest_pins() - _watched_pins()
    assert not missing, f"pins without a watched-pins.toml row: {sorted(missing)}"
    assert len(_watched_pins()) == len(_manifest_pins())


def test_graph_validates() -> None:
    """The graph document passes validation: shape, wiring, and no trigger."""
    doc = _graph()
    assert set(doc) == {"format_version", "name", "description", "nodes", "edges"}
    assert doc["name"] == "model-watch"
    assert "trigger" not in json.dumps(doc)
    names = [node["name"] for node in doc["nodes"]]
    assert names == ["Start", "CheckPins", "Verify"]
    kinds = {node["name"]: node["kind"] for node in doc["nodes"]}
    assert kinds == {"Start": "check", "CheckPins": "agent", "Verify": "check"}
    assert doc["edges"] == [
        {"condition": "pass", "from_node": "Start", "to_node": "CheckPins"},
        {"condition": "pass", "from_node": "CheckPins", "to_node": "Verify"},
    ]
    assert QUEUE_ID in _agent_prompt()


def test_readme_cadence() -> None:
    """README documents the monthly cadence and the import command."""
    text = README_FILE.read_text(encoding="utf-8")
    assert "0 8 1 * *" in text
    assert "canopy graph import graphs/model-watch/graph.json" in text
    assert "watched-pins.toml" in text


def test_prompt_guards() -> None:
    """The watcher prompt forbids edits, enforces one spec, stays public-only."""
    prompt = _agent_prompt()
    assert "NEVER edit" in prompt
    assert "EXACTLY ONE spec" in prompt
    assert "one spec per finding" in prompt
    assert "No credentials" in prompt
    assert "never touch watched-pins.toml" in prompt
