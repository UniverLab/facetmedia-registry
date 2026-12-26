"""The real Bob 1.3 binary, when ``BOB_REAL_BINARY`` names a verified copy.

Skipped unless the environment variable names a file whose SHA-256 is the
pin. Then the plate example renders a 320x180 still and a 12-frame GIF and
Y4M through the runner, ``verify`` passes all three, and two runs of the
still are byte-identical.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest
from test_bob_runner import LAUNCHER, STUB_SDK

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "bob"
RUNNER = PACKAGE / "runner.py"
PIN = "fa9dfb012445d6ab010b5dea0eb769cd670c84f156440b87eafbb2426641693a"
BINARY = os.environ.get("BOB_REAL_BINARY", "")


def _pinned() -> bool:
    if not BINARY or not Path(BINARY).is_file():
        return False
    return hashlib.sha256(Path(BINARY).read_bytes()).hexdigest() == PIN


pytestmark = pytest.mark.skipif(
    not (_pinned() and platform.system() == "Linux" and platform.machine() == "x86_64"),
    reason="BOB_REAL_BINARY must name the pinned Bob 1.3 binary on Linux x86_64",
)


def _call(verb: str, root: Path, inputs: dict[str, object], assets: list[Path] | None = None):
    req = root / f"{verb}.req.json"
    res = root / f"{verb}.res.json"
    req.write_text(
        json.dumps(
            {
                "verb": verb,
                "capability": "bob.render",
                "inputs": inputs,
                "out_dir": str(root / "out"),
                "piece_dir": str(PACKAGE / "examples"),
                "assets": [str(path) for path in assets or []],
                "models": {"bob-linux-x86_64": BINARY},
            }
        ),
        encoding="utf-8",
    )
    env = {"PATH": os.environ.get("PATH", "")}
    sdk_dir = ""
    if importlib.util.find_spec("facet_runner_sdk") is None:
        sdk = root / "sdk"
        sdk.mkdir(exist_ok=True)
        (sdk / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")
        sdk_dir = str(sdk)
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            LAUNCHER,
            sdk_dir,
            str(RUNNER),
            verb,
            "--input",
            str(req),
            "--result",
            str(res),
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(res.read_text(encoding="utf-8"))


def test_real_engine_renders_verifies_and_repeats_the_still(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    out = tmp_path / "out"
    source = (PACKAGE / "examples" / "plate.pipe").read_text(encoding="utf-8")
    assert "render(size=(640,360), spp=16)" in source
    script = tmp_path / "plate.pipe"
    script.write_text(source.replace("spp=16", "spp=8"), encoding="utf-8")
    base = {"script": str(script), "name": "plate", "size": "320x180", "frames": 12}
    _call("run", tmp_path, {**base, "format": "gif"})
    still = out / "plate.png"
    first = still.read_bytes()
    gif = out / "plate.gif"
    _call("run", tmp_path, {**base, "format": "y4m"})
    y4m = out / "plate.y4m"
    assert first == still.read_bytes(), "the engine is deterministic: the still must repeat"
    verdicts = _call("verify", tmp_path, {**base, "format": "gif"}, [still, gif, y4m])
    assert [item["passed"] for item in verdicts["assets"]] == [True, True, True]
