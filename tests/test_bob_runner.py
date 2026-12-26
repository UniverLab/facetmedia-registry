"""The bob runner against a stub engine that writes real PNG, GIF and Y4M files.

``tests/bob_engine_stub.py`` stands in for the pinned Bob 1.3 binary: the
runner copies it as ``bob``, checks ``--version``, reads the one JSON line
and verifies the containers the stub writes. The tests assert what a real
run must do: refusals before the engine starts, named errors, unit factors
in millimetres, frame counts, the working directory, the environment, the
private executable copy, and a verify that fails on a wrong frame count.
"""

from __future__ import annotations

import importlib.util
import json
import platform
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "bob"
RUNNER = PACKAGE / "runner.py"
STUB = ROOT / "tests" / "bob_engine_stub.py"
#: facet runs a runner with ``python -I``, which ignores PYTHONPATH. The launcher puts
#: the SDK folder given as argv[1] (empty when none is needed) first on sys.path.
LAUNCHER = (
    "import runpy, sys; sys.path[:0] = [p for p in sys.argv[1].split(':') if p]; "
    "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')"
)
MODEL_ID = "bob-linux-x86_64"
PLATE = "plate = box(4.0, 2.0, 0.4)\n"
#: The facts the stub engine and the frame counts are built around.
FRAMES = 12
FACES = 753
FRAMES_Y4M = 3
LINUX_X86 = platform.system() == "Linux" and platform.machine() == "x86_64"
pytestmark = pytest.mark.skipif(not LINUX_X86, reason="bob is Linux x86_64 only")

STUB_SDK = """
import json
import sys
from pathlib import Path


class Request:
    def __init__(self, data):
        self.verb = str(data.get("verb", ""))
        self.capability = str(data.get("capability", ""))
        self.depth = str(data.get("depth", "quick"))
        self.inputs = dict(data.get("inputs") or {})
        self.out_dir = Path(str(data.get("out_dir", "")))
        self.piece_dir = Path(str(data.get("piece_dir", "")))
        self.assets = [Path(str(item)) for item in data.get("assets") or []]
        self._models = {str(k): Path(str(v)) for k, v in (data.get("models") or {}).items()}

    @classmethod
    def from_file(cls, path):
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def model_path(self, model_id):
        return self._models[model_id]


class Runner:
    def __init__(self):
        self._verbs = {}

    def verb(self, name):
        def register(function):
            self._verbs[name] = function
            return function

        return register

    def run(self, argv):
        verb, *rest = argv
        values = {rest[i]: rest[i + 1] for i in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result), encoding="utf-8")
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""


def _load_module(name: str, path: Path) -> types.ModuleType:
    """Import a package module by file path, for in-process unit checks."""
    sys.path.insert(0, str(PACKAGE))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MEASURE = _load_module("bob_measure_under_test", PACKAGE / "bob_measure.py")
VERIFY = _load_module("bob_verify_under_test", PACKAGE / "bob_verify.py")
STUB_MODULE = _load_module("bob_engine_stub_under_test", STUB)


class World:
    """One piece, one model copy of the stub and one output folder."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.piece = root / "piece"
        self.piece.mkdir()
        self.out = root / "out"
        self.out.mkdir()
        self.model = root / "models" / "bob-1.3-linux-x86_64"
        self.model.parent.mkdir()
        self.model.write_bytes(STUB.read_bytes())
        self.log = root / "calls.jsonl"
        self.sdk = root / "sdk"
        self.sdk.mkdir()
        (self.sdk / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")

    def configure(self, **settings: Any) -> None:
        """Write the stub's settings into the model copy the runner stages."""
        text = STUB.read_text(encoding="utf-8").replace("SETTINGS = {}", f"SETTINGS = {settings!r}")
        self.model.write_text(text, encoding="utf-8")
        self.model.chmod(0o755)

    def script(self, text: str = PLATE, name: str = "plate.pipe") -> Path:
        path = self.piece / name
        path.write_text(text, encoding="utf-8")
        return path

    def invoke(
        self,
        verb: str,
        inputs: dict[str, Any],
        *,
        assets: list[Path] | None = None,
        env: dict[str, str] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
        req = self.root / f"{verb}_req.json"
        res = self.root / f"{verb}_res.json"
        req.write_text(
            json.dumps(
                {
                    "verb": verb,
                    "capability": "bob.render",
                    "depth": "quick",
                    "inputs": inputs,
                    "out_dir": str(self.out),
                    "piece_dir": str(self.piece),
                    "assets": [str(path) for path in assets or []],
                    "models": {MODEL_ID: str(self.model)},
                }
            ),
            encoding="utf-8",
        )
        run_env = {"PATH": "/usr/bin:/bin"}
        run_env.update(env or {})
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                LAUNCHER,
                str(self.sdk),
                str(RUNNER),
                verb,
                "--input",
                str(req),
                "--result",
                str(res),
            ],
            capture_output=True,
            text=True,
            env=run_env,
            check=False,
        )
        payload = json.loads(res.read_text(encoding="utf-8")) if res.is_file() else None
        return proc, payload

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.is_file():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]


def _inputs(script: Path, **extra: Any) -> dict[str, Any]:
    return {"script": str(script), "name": "plate", **extra}


@pytest.fixture()
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def _run(world: World, **extra: Any) -> dict[str, Any]:
    proc, payload = world.invoke("run", _inputs(world.script(), **extra))
    assert proc.returncode == 0, proc.stderr
    assert payload is not None
    return payload


def test_run_writes_a_still_and_a_gif_with_the_record(world: World) -> None:
    payload = _run(world, frames=FRAMES)
    assets = {asset["file"]: asset for asset in payload["assets"]}
    assert set(assets) == {"plate.png", "plate.gif"}
    assert payload["tool"] == {"name": "bob", "version": "1.3"}
    gif = (world.out / "plate.gif").read_bytes()
    assert VERIFY.gif_frames(gif) == FRAMES
    props = assets["plate.gif"]["properties"]
    assert props["frames"] == FRAMES and props["format"] == "gif"
    assert props["size"] == [8, 4] and props["faces"] == FACES and props["solids"] == 1
    assert props["volume_mm3"] == pytest.approx(2.541e9)  # no units(): metres
    assert props["bbox_mm"] == pytest.approx([4000.0, 2000.0, 400.0])
    assert assets["plate.png"]["mime"] == "image/png"
    assert assets["plate.gif"]["kind"] == "cad"


def test_run_y4m_passes_size_and_fps_to_the_engine(world: World) -> None:
    script = world.script('units("mm")\n' + PLATE)
    world.configure(log=str(world.log))
    proc, payload = world.invoke(
        "run", _inputs(script, format="y4m", frames=3, fps=12, size="320x180")
    )
    assert proc.returncode == 0, proc.stderr
    assert payload is not None
    anim = next(asset for asset in payload["assets"] if asset["file"] == "plate.y4m")
    assert anim["properties"]["size"] == [320, 180]
    args = [call["argv"] for call in world.calls()]
    assert any("--fps" in argv and "12" in argv and "320x180" in argv for argv in args)
    assert VERIFY.y4m_frames((world.out / "plate.y4m").read_bytes()) == FRAMES_Y4M


def test_engine_error_is_named_with_its_text(world: World) -> None:
    proc, payload = world.invoke("run", _inputs(world.script("__BOGUS__ = 1\n")))
    assert proc.returncode != 0 and payload is None
    assert "bob: line 1 col 14: unknown function 'bogus'" in proc.stderr


def test_a_script_with_no_part_is_refused(world: World) -> None:
    proc, _ = world.invoke("run", _inputs(world.script("__NOPART__\n")))
    assert proc.returncode != 0
    assert "bob: nothing to render" in proc.stderr


def test_missing_json_quotes_the_stderr_tail(world: World) -> None:
    world.configure(mode="garbage")
    proc, _ = world.invoke("run", _inputs(world.script()))
    assert proc.returncode != 0
    assert "bob: no JSON answer (exit 2): boom" in proc.stderr


def test_a_leaking_part_refuses_the_run_and_names_it(world: World) -> None:
    proc, _ = world.invoke("run", _inputs(world.script("__LEAK__ plate\n")))
    assert proc.returncode != 0
    assert "bob: part plate is not watertight" in proc.stderr
    assert not (world.out / "plate.gif").exists()


def test_unsupported_units_refuse_before_the_engine_starts(world: World) -> None:
    script = world.script('units("ft")\n' + PLATE)
    world.configure(log=str(world.log))
    proc, _ = world.invoke("run", _inputs(script))
    assert proc.returncode != 0
    assert 'units("ft") is not supported by this package (use mm, cm, m or in)' in proc.stderr
    assert world.calls() == []


def test_a_wrong_engine_version_refuses_the_run(world: World) -> None:
    world.configure(version="bob 1.2")
    proc, _ = world.invoke("run", _inputs(world.script()))
    assert proc.returncode != 0
    assert "bob: wrong engine version" in proc.stderr and "bob 1.3" in proc.stderr


def test_the_engine_runs_in_the_script_folder_with_only_path_and_home(world: World) -> None:
    world.configure(log=str(world.log))
    proc, _ = world.invoke("run", _inputs(world.script()))
    assert proc.returncode == 0, proc.stderr
    evals = [call for call in world.calls() if call["argv"][:2] == ["eval", "--json"]]
    assert evals, "the engine was never called"
    versions = [call for call in world.calls() if call["argv"] == ["--version"]]
    assert versions, "the --version check was never called"
    for call in versions:
        assert Path(call["cwd"]).resolve() == world.piece.resolve()
    for call in evals:
        assert Path(call["cwd"]).resolve() == world.piece.resolve()
        # Python's own C-locale coercion may add LC_CTYPE; nothing else reaches the engine.
        assert [key for key in call["env"] if key != "LC_CTYPE"] == ["HOME", "PATH"]
        assert call["argv"][-1] == str(world.piece / "plate.pipe")


def test_the_engine_is_a_private_copy_removed_after_the_verb(world: World) -> None:
    world.configure(log=str(world.log))
    proc, _ = world.invoke("run", _inputs(world.script()))
    assert proc.returncode == 0, proc.stderr
    exe = Path(world.calls()[0]["exe"])
    assert exe.name == "bob"
    assert exe != world.model
    assert not exe.exists() and not exe.parent.exists()


def test_the_still_is_rendered_with_one_frame(world: World) -> None:
    world.configure(log=str(world.log))
    proc, payload = world.invoke("run", _inputs(world.script(), frames=5))
    assert proc.returncode == 0 and payload is not None
    still = next(call["argv"] for call in world.calls() if "plate.png" in " ".join(call["argv"]))
    assert still[still.index("--frames") + 1] == "1"
    anim = next(call["argv"] for call in world.calls() if "plate.gif" in " ".join(call["argv"]))
    assert anim[anim.index("--frames") + 1] == "5"


def test_verify_passes_every_shipped_file(world: World) -> None:
    payload = _run(world, format="y4m", frames=3, size="16x12")
    files = [world.out / asset["file"] for asset in payload["assets"]]
    proc, result = world.invoke(
        "verify", _inputs(world.script(), format="y4m", frames=3, size="16x12"), assets=files
    )
    assert proc.returncode == 0, proc.stderr
    assert result is not None
    assert [item["passed"] for item in result["assets"]] == [True, True]


def test_verify_fails_a_gif_whose_frame_count_differs(world: World) -> None:
    _run(world, frames=12)
    gif = world.out / "plate.gif"
    gif.write_bytes(STUB_MODULE._gif(11, 8, 4))
    proc, result = world.invoke("verify", _inputs(world.script(), frames=FRAMES), assets=[gif])
    assert proc.returncode == 0, proc.stderr
    assert result is not None
    verdict = result["assets"][0]
    assert verdict["passed"] is False
    assert "holds 11 frames, the record says 12" in verdict["metrics"]["error"]


def test_verify_fails_a_y4m_whose_frame_count_differs(world: World) -> None:
    _run(world, format="y4m", frames=3)
    y4m = world.out / "plate.y4m"
    y4m.write_bytes(STUB_MODULE._y4m(2, 8, 4, 24))
    inputs = _inputs(world.script(), format="y4m", frames=FRAMES_Y4M)
    proc, result = world.invoke("verify", inputs, assets=[y4m])
    assert result is not None
    assert result["assets"][0]["passed"] is False
    assert "holds 2 frames" in result["assets"][0]["metrics"]["error"]


def test_verify_fails_a_still_of_the_wrong_size(world: World) -> None:
    _run(world)
    still = world.out / "plate.png"
    still.write_bytes(STUB_MODULE._png(4, 4))
    proc, result = world.invoke("verify", _inputs(world.script()), assets=[still])
    assert result is not None
    assert result["assets"][0]["passed"] is False
    assert "differs from a fresh render" in result["assets"][0]["metrics"]["error"]


def test_preview_writes_the_still_in_millimetres(world: World) -> None:
    _run(world)
    still = world.out / "plate.png"
    proc, result = world.invoke("preview", _inputs(world.script()), assets=[still])
    assert proc.returncode == 0, proc.stderr
    data = json.loads((world.out / "plate.png.preview.json").read_text(encoding="utf-8"))
    assert data["summary"] == "plate · path-traced · 2 541 000 000 mm³ · 753 faces"
    assert data["solid"]["valid"] is True and data["solid"]["holes"] == []
    assert data["solid"]["bbox_mm"] == pytest.approx([4000.0, 2000.0, 400.0])
    assert result is not None


def test_doctor_names_the_fix_when_the_pin_does_not_match(world: World) -> None:
    proc, result = world.invoke("doctor", {})
    assert proc.returncode == 0, proc.stderr
    assert result is not None
    checks = {check["name"]: check for check in result["checks"]}
    assert checks["binary"]["ok"] is False
    assert "differs from the pin" in checks["binary"]["detail"]
    assert checks["binary"]["fix"].startswith("facet pull bob")


@pytest.mark.parametrize(
    ("unit", "volume", "bbox"),
    [
        ("mm", 2.541, [4.0, 2.0, 0.4]),
        ("cm", 2541.0, [40.0, 20.0, 4.0]),
        ("m", 2.541e9, [4000.0, 2000.0, 400.0]),
        ("in", 2.541 * 25.4**3, [4.0 * 25.4, 2.0 * 25.4, 0.4 * 25.4]),
    ],
)
def test_unit_factors_scale_volume_and_box_to_millimetres(
    unit: str, volume: float, bbox: list[float]
) -> None:
    text = f'units("{unit}")\n' if unit != "m" else ""
    factor = MEASURE.script_factor(text or "")
    part = {
        "faces": 753,
        "watertight": True,
        "volume": 2.541,
        "bbox_min": [-2, -1, -0.2],
        "bbox_max": [2, 1, 0.2],
    }
    measured = MEASURE.measure({"ok": True, "parts": {"plate": part}}, factor)
    assert measured["volume_mm3"] == pytest.approx(volume, rel=1e-9)
    assert measured["bbox_mm"] == pytest.approx(bbox, rel=1e-9)
    assert measured["faces"] == FACES and measured["solids"] == 1


def test_sizes_above_the_limit_are_refused_before_the_engine() -> None:
    assert MEASURE.parse_size("640x360") == (640, 360)
    with pytest.raises(ValueError, match="is above the 8192x4096 pixels in all"):
        MEASURE.parse_size("8192x4097")
    with pytest.raises(ValueError, match="is above the 8192x4096 pixels in all"):
        MEASURE.parse_size("9000x100")
