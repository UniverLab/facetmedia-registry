"""The d2 pull/run/verify/preview/doctor cycle with stubbed D2 and SDK.

Exercises ``packages/d2/d2_bin.py`` and ``packages/d2/runner.py`` against a
stub ``facet_runner_sdk`` and an executable stub ``d2`` binary (both
directly and packed inside a real ``.tar.gz`` model archive). Covers
``d2.diagram`` for the four bundled fixtures (architecture, sequence, class,
ER) in SVG and PNG, plus fail-shut paths for missing binaries, render
failures, corrupt artifacts, and invalid inputs. The stub records every
invocation, so the suite proves ``--layout elk`` is passed and ``HOME`` is a
scratch directory on each render.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "d2"
RUNNER = PACKAGE / "runner.py"
FIXTURES = PACKAGE / "examples"
IMAGE_SCHEMA: dict[str, Any] = json.loads(
    (ROOT / "schemas" / "preview" / "image.schema.json").read_text("utf-8")
)
IMAGE_PREVIEW_FIELDS = set(IMAGE_SCHEMA["required"])
MODEL_ID = "d2-0.12.0-linux-amd64"
ARCHIVE_MEMBER = "d2-v0.12.0/bin/d2"
SUMMARY_MAX = 160
STUB_PNG_SIZE = (600, 400)
STUB_SVG_SIZE = (640, 480)
FIXTURE_STEMS = ("arch", "sequence", "class", "er")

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
        values = {rest[index]: rest[index + 1] for index in range(0, len(rest), 2)}
        result = self._verbs[verb](Request.from_file(values["--input"]))
        Path(values["--result"]).write_text(json.dumps(result), encoding="utf-8")
        return 0

    def main(self):
        raise SystemExit(self.run(sys.argv[1:]))
"""

STUB_D2 = """#!__PYTHON__
import json
import os
import sys
from pathlib import Path
from PIL import Image


def _record():
    log = os.environ.get("STUB_D2_LOG")
    if not log:
        return
    root = Path.cwd()
    entry = {
        "argv": sys.argv[1:],
        "cwd": os.getcwd(),
        "home": os.environ.get("HOME", ""),
        "files": sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()),
    }
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\\n")


def _render(args):
    if os.environ.get("STUB_RENDER_FAIL") == "1":
        print("error: syntax error in diagram", file=sys.stderr)
        return 1
    positional = []
    idx = 0
    while idx < len(args):
        if args[idx] == "--layout":
            idx += 2
            continue
        if args[idx].startswith("--layout="):
            idx += 1
            continue
        positional.append(args[idx])
        idx += 1
    src = Path(positional[0])
    out = Path(positional[1])
    if os.environ.get("STUB_SKIP_OUTPUT") == "1":
        return 0
    if out.suffix == ".svg":
        out.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="640pt" height="480pt">'
            '<rect x="10" y="10" width="200" height="80"/>'
            '<text x="20" y="30">alpha</text>'
            '<path d="M10 10 L200 120"/>'
            '<text x="20" y="60">beta</text></svg>\\n',
            encoding="utf-8",
        )
        return 0
    if out.suffix == ".png":
        Image.new("RGB", (600, 400), color=(32, 64, 96)).save(out)
        return 0
    return 2


def main():
    _record()
    args = sys.argv[1:]
    if args == ["--version"]:
        print("d2 0.12.0 (stub)")
        return 0
    if (args[:1] == ["--layout"]) or (args and args[0].startswith("--layout=")):
        return _render(args)
    print(f"unknown args: {args}", file=sys.stderr)
    return 2


raise SystemExit(main())
"""


@dataclass(frozen=True)
class RunContext:
    """Shared request coordinates for runner subprocess invocations."""

    tmp_path: Path
    capability: str
    piece_dir: Path
    out_dir: Path
    env: dict[str, str]
    models: dict[str, str] | None = None


def _write_stub_binary(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(STUB_D2.replace("__PYTHON__", sys.executable), encoding="utf-8")
    path.chmod(0o755)
    return path


def _make_tar_gz(archive: Path, stub_script: Path) -> Path:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(stub_script, arcname=ARCHIVE_MEMBER)
    return archive


def _setup_env(tmp_path: Path, *, with_path_bin: bool = False) -> tuple[Path, dict[str, str]]:
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir(exist_ok=True)
    (sdk_dir / "facet_runner_sdk.py").write_text(STUB_SDK, encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(sdk_dir)
    env.pop("D2_BIN", None)
    env.pop("D2_HOME", None)
    if with_path_bin:
        bin_dir = tmp_path / "bin"
        _write_stub_binary(bin_dir / "d2")
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    else:
        env["PATH"] = str(tmp_path / "empty-bin")
        (tmp_path / "empty-bin").mkdir(exist_ok=True)
    return sdk_dir, env


def _invoke(
    ctx: RunContext,
    verb: str,
    inputs: dict[str, Any],
    *,
    assets: list[Path] | None = None,
    depth: str = "quick",
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any] | None]:
    req_file = ctx.tmp_path / f"{verb}_req.json"
    res_file = ctx.tmp_path / f"{verb}_res.json"
    req_file.write_text(
        json.dumps(
            {
                "verb": verb,
                "capability": ctx.capability,
                "depth": depth,
                "inputs": inputs,
                "out_dir": str(ctx.out_dir),
                "piece_dir": str(ctx.piece_dir),
                "assets": [str(path) for path in (assets or [])],
                "models": ctx.models or {},
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(RUNNER), verb, "--input", str(req_file), "--result", str(res_file)],
        capture_output=True,
        text=True,
        env=ctx.env,
        check=False,
    )
    payload = json.loads(res_file.read_text(encoding="utf-8")) if res_file.is_file() else None
    return proc, payload


def _assert_image_preview(data: dict[str, Any]) -> None:
    assert set(data) == IMAGE_PREVIEW_FIELDS
    assert data["preview"] == 1
    assert data["kind"] == "image"
    assert isinstance(data["summary"], str) and len(data["summary"]) <= SUMMARY_MAX
    _assert_preview_name(data["name"])
    assert isinstance(data["prompt"], str) and len(data["prompt"]) >= 1
    assert isinstance(data["seed"], int) and data["seed"] >= 0
    assert isinstance(data["width"], int) and data["width"] >= 1
    assert isinstance(data["height"], int) and data["height"] >= 1


def _assert_preview_name(name: str) -> None:
    """Image-schema name pattern for preview payloads."""
    assert re.fullmatch(IMAGE_SCHEMA["properties"]["name"]["pattern"], name) is not None


def _prepare_piece(tmp_path: Path) -> Path:
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    for stem in FIXTURE_STEMS:
        (piece_dir / f"{stem}.d2").write_text(
            (FIXTURES / f"{stem}.d2").read_text(encoding="utf-8"), encoding="utf-8"
        )
    (piece_dir / "notes.txt").write_text("staged sibling\n", encoding="utf-8")
    return piece_dir


def test_diagram_svg_and_png_for_all_fixtures(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = _prepare_piece(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    log_file = tmp_path / "d2.log"
    env["STUB_D2_LOG"] = str(log_file)
    real_home = os.path.expanduser("~")

    ctx = RunContext(
        tmp_path=tmp_path,
        capability="d2.diagram",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    for stem in FIXTURE_STEMS:
        for fmt in ("svg", "png"):
            inputs = {"source": f"{stem}.d2", "name": f"{stem}-{fmt}", "format": fmt}
            proc, run_res = _invoke(ctx, "run", inputs)
            assert proc.returncode == 0, proc.stderr
            assert run_res is not None
            assert run_res["tool"] == {"name": "D2", "version": "0.12.0"}
            assert len(run_res["assets"]) == 1
            asset = run_res["assets"][0]
            assert asset["file"] == f"{stem}-{fmt}.{fmt}"
            assert asset["kind"] == "image"
            assert asset["mime"] == ("image/svg+xml" if fmt == "svg" else "image/png")
            asset_path = out_dir / asset["file"]
            assert asset_path.is_file()
            if fmt == "png":
                assert asset["properties"] == {
                    "width": STUB_PNG_SIZE[0],
                    "height": STUB_PNG_SIZE[1],
                }
            else:
                assert asset["properties"]["bytes"] > 0
                assert asset["properties"]["width"] == STUB_SVG_SIZE[0]
                assert asset["properties"]["height"] == STUB_SVG_SIZE[1]

            proc_v, ver_res = _invoke(ctx, "verify", inputs, assets=[asset_path])
            assert proc_v.returncode == 0, proc_v.stderr
            assert ver_res is not None
            verdict = ver_res["assets"][0]
            assert verdict["passed"] is True
            if fmt == "svg":
                assert verdict["metrics"]["primitives"] >= 1
                assert verdict["metrics"]["labels"] >= 1
                assert verdict["verifier"] == "d2-elk"
            else:
                assert verdict["metrics"] == {
                    "width": STUB_PNG_SIZE[0],
                    "height": STUB_PNG_SIZE[1],
                }

            proc_p, _ = _invoke(ctx, "preview", inputs, assets=[asset_path])
            assert proc_p.returncode == 0, proc_p.stderr
            preview_data = json.loads(
                (out_dir / f"{asset_path.name}.preview.json").read_text(encoding="utf-8")
            )
            _assert_image_preview(preview_data)
            assert preview_data["width"] >= 1 and preview_data["height"] >= 1

    entries = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == len(FIXTURE_STEMS) * 2
    for entry in entries:
        argv = entry["argv"]
        assert argv[0] == "--layout" and argv[1] == "elk", argv
        assert entry["home"] != real_home
        assert "d2-home-scratch-" in entry["home"]
        assert ".facet" not in entry["home"]
        assert "notes.txt" in entry["files"]


def test_d2_bin_precedence_and_fail_shut(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    override = _write_stub_binary(tmp_path / "override" / "d2")
    archive_bin = _write_stub_binary(tmp_path / "arc_bin" / "d2")
    archive = _make_tar_gz(tmp_path / "models" / "d2.tar.gz", archive_bin)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "doc.d2").write_text("a -> b: hello\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    env["D2_BIN"] = str(override)
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="d2.diagram",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
        models={MODEL_ID: str(archive)},
    )
    proc_ok, ok_res = _invoke(ctx, "doctor", {}, depth="full")
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert ok_res is not None
    assert str(override) in {c["name"]: c for c in ok_res["checks"]}["d2"]["detail"]

    env["D2_BIN"] = str(tmp_path / "missing-d2")
    proc_doc, doc_res = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_doc.returncode == 0
    assert doc_res is not None
    checks = {check["name"]: check for check in doc_res["checks"]}
    assert checks["imports"]["ok"] is True
    assert checks["d2"]["ok"] is False
    assert checks["d2"]["fix"] == "facet pull d2"

    env.pop("D2_BIN")
    proc_mod, mod_res = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_mod.returncode == 0, proc_mod.stderr
    assert mod_res is not None
    mod_detail = {c["name"]: c for c in mod_res["checks"]}["d2"]["detail"]
    assert "_d2-0.12.0-linux-amd64" in mod_detail

    marker = archive.parent / "_d2-0.12.0-linux-amd64" / ".sha256"
    marker.write_text("stale-digest\n", encoding="utf-8")
    proc_reextract, _ = _invoke(ctx, "doctor", {}, depth="quick")
    assert proc_reextract.returncode == 0
    assert marker.read_text(encoding="utf-8").strip() != "stale-digest"

    ctx_path_only = RunContext(
        tmp_path=tmp_path,
        capability="d2.diagram",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc_full, full_res = _invoke(ctx_path_only, "doctor", {}, depth="full")
    assert proc_full.returncode == 0, proc_full.stderr
    assert full_res is not None
    assert [c["name"] for c in full_res["checks"]] == ["imports", "d2", "compile"]
    assert all(c["ok"] for c in full_res["checks"])

    bare_dir = tmp_path / "bare"
    bare_dir.mkdir()
    _sdk2, bare_env = _setup_env(bare_dir, with_path_bin=False)
    bare_ctx = RunContext(
        tmp_path=bare_dir,
        capability="d2.diagram",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=bare_env,
    )
    proc_missing, _ = _invoke(bare_ctx, "run", {"source": "doc.d2", "name": "doc"})
    assert proc_missing.returncode != 0
    assert "facet pull d2" in proc_missing.stderr


def test_verify_fail_shut_for_bad_outputs(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    corrupt_svg = out_dir / "corrupt.svg"
    corrupt_svg.write_text("not <xml at all", encoding="utf-8")
    no_labels_svg = out_dir / "no-labels.svg"
    no_labels_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>',
        encoding="utf-8",
    )
    no_primitives_svg = out_dir / "no-primitives.svg"
    no_primitives_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><g><title>empty</title></g></svg>',
        encoding="utf-8",
    )
    wrong_root_svg = out_dir / "wrong.svg"
    wrong_root_svg.write_text("<g><rect width='10' height='10'/></g>", encoding="utf-8")
    corrupt_png = out_dir / "corrupt.png"
    corrupt_png.write_bytes(b"not-a-png")
    unknown_ext = out_dir / "note.txt"
    unknown_ext.write_text("hello", encoding="utf-8")

    ctx = RunContext(
        tmp_path=tmp_path,
        capability="d2.diagram",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    bad_assets = [
        corrupt_svg,
        no_labels_svg,
        no_primitives_svg,
        wrong_root_svg,
        corrupt_png,
        unknown_ext,
    ]
    proc, res = _invoke(
        ctx,
        "verify",
        {"source": "doc.d2", "name": "doc"},
        assets=bad_assets,
    )
    assert proc.returncode == 0, proc.stderr
    assert res is not None
    assert len(res["assets"]) == len(bad_assets)
    assert all(verdict["passed"] is False for verdict in res["assets"])
    by_file = {verdict["file"]: verdict for verdict in res["assets"]}
    assert by_file["no-labels.svg"]["metrics"]["primitives"] >= 1
    assert by_file["no-labels.svg"]["metrics"]["labels"] == 0

    real_png = out_dir / "real.png"
    Image.new("RGB", (8, 6)).save(real_png)
    proc_ok, res_ok = _invoke(ctx, "verify", {"source": "doc.d2", "name": "doc"}, assets=[real_png])
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert res_ok is not None and res_ok["assets"][0]["passed"] is True


def test_run_fail_shut_on_render_error_or_missing_output(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "doc.d2").write_text("a -> b: hello\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    env["STUB_RENDER_FAIL"] = "1"
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="d2.diagram",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc_fail, _ = _invoke(ctx, "run", {"source": "doc.d2", "name": "doc"})
    assert proc_fail.returncode != 0
    assert "d2 render failed" in proc_fail.stderr

    env.pop("STUB_RENDER_FAIL")
    env["STUB_SKIP_OUTPUT"] = "1"
    proc_skip, _ = _invoke(ctx, "run", {"source": "doc.d2", "name": "doc"})
    assert proc_skip.returncode != 0
    assert "wrote no doc.svg" in proc_skip.stderr


def test_invalid_inputs_rejected(tmp_path: Path) -> None:
    _sdk_dir, env = _setup_env(tmp_path, with_path_bin=True)
    piece_dir = tmp_path / "piece"
    piece_dir.mkdir()
    (piece_dir / "doc.d2").write_text("a -> b: hello\n", encoding="utf-8")
    (piece_dir / "doc.txt").write_text("not a diagram\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    ctx = RunContext(
        tmp_path=tmp_path,
        capability="d2.diagram",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    for inputs in (
        {"source": "doc.d2", "name": "Bad Name"},
        {"source": "doc.d2", "name": "doc", "format": "pdf"},
        {"source": "missing.d2", "name": "doc"},
        {"source": "doc.txt", "name": "doc"},
        {"name": "doc"},
    ):
        proc, _ = _invoke(ctx, "run", inputs)
        assert proc.returncode != 0, inputs

    other_ctx = RunContext(
        tmp_path=tmp_path,
        capability="d2.unknown",
        piece_dir=piece_dir,
        out_dir=out_dir,
        env=env,
    )
    proc_cap, _ = _invoke(other_ctx, "run", {"source": "doc.d2", "name": "doc"})
    assert proc_cap.returncode != 0
    proc_prev, _ = _invoke(other_ctx, "preview", {"source": "doc.d2", "name": "doc"})
    assert proc_prev.returncode != 0
