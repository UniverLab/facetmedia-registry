"""The canvas package runner: a person marks up, the agent reads the marks.

Five verbs on the runner SDK (``facet_runner_sdk``, copied into the
environment at pull): ``run`` serves the Excalidraw review page for
``canvas.review`` (announcing the address and waiting for ``Done``) or
converts one round for ``canvas.marks``; ``verify`` checks the written
assets parse and agree; ``preview`` writes the generic preview file;
``doctor`` checks the vendored editor at ``quick`` depth and serves one
throwaway round at ``full`` depth; ``serve`` is the gallery's preview
tool, writing the review beside the asset until ``Done`` or idleness.

Heavy imports go through no third party at all: the package is stdlib
only at run time, so the runner imports its siblings directly.
"""

from __future__ import annotations

import json
import sys
import tempfile
import tomllib
import urllib.request
from http import HTTPStatus
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import marks
import review
import server
from facet_runner_sdk import Request, Runner

runner = Runner()

#: The review capability id; ``run`` dispatches on it.
REVIEW_CAPABILITY = "canvas.review"
#: The marks capability id; ``run`` dispatches on it.
MARKS_CAPABILITY = "canvas.marks"
#: The vendored editor's version, repeated in the tool record and doctor.
EDITOR_VERSION = "0.18.1"
#: The origin is an [x, y] pair, like every converted point.
ORIGIN_AXES = 2
#: The review file keeps at most the newest rounds.
MAX_ROUNDS = 20
#: The verifier name the verdicts carry.
VERIFIER = "excalidraw@0.18.1"
#: Files the editor needs under ``vendor/`` for the page to open offline.
VENDOR_NEEDED = ("editor.js", "editor.css", "BUILD.json")


def _vendor_locale(prefix: str) -> bool:
    """Whether one bundled locale chunk for ``prefix`` (``en``/``es``) ships."""
    base = Path(__file__).parent / "vendor"
    return any(path.name.startswith(f"{prefix}-") for path in base.glob("*.js"))


REVIEW_SUFFIX = ".review.json"
MARKS_SUFFIX = ".marks.json"


def _manifest() -> dict[str, Any]:
    """The parsed package.toml, for the doctor's version check."""
    return tomllib.loads((Path(__file__).parent / "package.toml").read_text(encoding="utf-8"))


def _params_review(
    params: dict[str, Any],
) -> tuple[Path | None, Path | None, str, review.ReviewOptions]:
    """The review piece's resolved inputs, defaulted as the manifest does."""
    raw_image = params.get("image")
    raw_scene = params.get("scene")
    image = Path(str(raw_image)) if raw_image is not None else None
    scene = Path(str(raw_scene)) if raw_scene is not None else None
    if image is None and scene is None:
        raise ValueError("a review needs an image, a scene, or both")
    name = str(params["name"])
    unit = str(params.get("unit") or "px")
    scale = params.get("scale", 1)
    origin = params.get("origin", [0, 0])
    number = float(scale) if isinstance(scale, int | float) else 0.0
    if not isinstance(scale, int | float) or number <= 0:
        raise ValueError(f"scale is {scale!r}: pixels per unit, above zero")
    points = _origin(origin)
    theme = str(params.get("theme") or "dark")
    if theme not in ("dark", "light"):
        raise ValueError(f"theme is {theme!r}: dark or light")
    y_up = bool(params.get("y-up", False))
    grid = _params_grid(params.get("grid-x"), params.get("grid-y"), params.get("grid-snap"))
    return image, scene, name, review.ReviewOptions(unit, number, points, theme, y_up, grid)


def _params_grid(raw_x: Any, raw_y: Any, raw_snap: Any) -> dict[str, Any] | None:
    """The review piece's grid, normalized: sorted axes, defaulted snap."""
    x_axes = _grid_axes(raw_x, "grid-x")
    y_axes = _grid_axes(raw_y, "grid-y")
    snap = _grid_snap(raw_snap)
    if not x_axes and not y_axes:
        return None
    return {"x": x_axes, "y": y_axes, "snap": snap}


def _grid_axes(raw: Any, key: str) -> list[dict[str, Any]]:
    """One grid direction's axes, sorted by position, refused when misshapen."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{key} is {raw!r}: a list of label/at axes")
    axes: list[dict[str, Any]] = []
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("label"), str)
            or isinstance(item.get("at"), bool)
            or not isinstance(item.get("at"), int | float)
        ):
            raise ValueError(f"{key} holds {item!r}: axes with a string label and a number at")
        axes.append({"label": str(item["label"]), "at": float(item["at"])})
    return sorted(axes, key=lambda axis: axis["at"])


def _grid_snap(raw: Any) -> float:
    """The grid's snap tolerance, defaulted to 0.5 and refused when negative."""
    if raw is None:
        return 0.5
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw < 0:
        raise ValueError(f"grid-snap is {raw!r}: zero or above")
    return float(raw)


def _origin(origin: Any) -> list[float]:
    """The piece's origin as two floats, refused when it is not."""
    if (
        not isinstance(origin, list)
        or len(origin) != ORIGIN_AXES
        or not all(isinstance(value, int | float) for value in origin)
    ):
        raise ValueError(f"origin is {origin!r}: the [x, y] pixel that reads as 0")
    return [float(origin[0]), float(origin[1])]


def _params_marks(params: dict[str, Any]) -> tuple[Path, int | None, str, bool | None]:
    """The marks piece's resolved inputs: review file, round, asset name."""
    review_path = Path(str(params["review"]))
    wanted = params.get("round")
    if wanted is not None and (not isinstance(wanted, int) or wanted < 1):
        raise ValueError(f"round is {wanted!r}: 1-based, the last round by default")
    raw = params.get("y-up")
    if raw is not None and not isinstance(raw, bool):
        raise ValueError(f"y-up is {raw!r}: boolean")
    return review_path, wanted, str(params["name"]), raw


@runner.verb("run")
def run(req: Request) -> dict[str, Any]:
    """Serve the review page or convert one round, by capability."""
    params = dict(req.inputs)
    if req.capability == REVIEW_CAPABILITY:
        image, scene, name, options = _params_review(params)
        tool, assets = review.run_review(image, scene, name, req.out_dir, options)
        return {"tool": tool, "assets": assets}
    if req.capability == MARKS_CAPABILITY:
        review_path, wanted, name, y_up = _params_marks(params)
        target, body = marks.marks_file(review_path, wanted, name, req.out_dir, y_up=y_up)
        return {
            "tool": {"name": "Excalidraw", "version": EDITOR_VERSION},
            "assets": [
                {
                    "file": target.name,
                    "kind": "text",
                    "mime": "application/json",
                    "name": name,
                    "seed": None,
                    "inputs": [str(review_path)],
                    "params": {"review": str(review_path), "round": body["round"], "name": name},
                    "properties": {
                        "round": body["round"],
                        "unit": body["unit"],
                        "marks": len(body["marks"]),
                    },
                }
            ],
        }
    raise ValueError(f"capability is {req.capability}: canvas.review or canvas.marks")


@runner.verb("verify")
def verify(req: Request) -> dict[str, Any]:
    """Judge the assets: the JSON parses, the rounds agree, the PNGs are PNG."""
    return {"assets": [_verify_asset(req, path) for path in req.assets]}


def _verify_asset(req: Request, path: Path) -> dict[str, Any]:
    """One asset's verdict, by suffix; unknown suffixes fail closed."""
    if path.name.endswith(REVIEW_SUFFIX):
        return _verify_review(path)
    if path.name.endswith(MARKS_SUFFIX):
        return _verify_marks(path)
    if path.suffix.lower() == ".png":
        return _verify_png(path)
    return _verdict(path.name, False, {"error": "not a canvas asset"})


def _verdict(file: str, passed: bool, metrics: dict[str, Any]) -> dict[str, Any]:
    """One verdict in the record's shape."""
    return {
        "file": file,
        "passed": passed,
        "metrics": metrics,
        "thresholds": {},
        "verifier": VERIFIER,
    }


def _verify_review(path: Path) -> dict[str, Any]:
    """The review file parses, holds at most 20 rounds, and names its PNGs."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _verdict(path.name, False, {"error": str(exc)})
    problems = _review_problems(path, data)
    if problems:
        return _verdict(path.name, False, {"error": "; ".join(problems)})
    rounds = data["rounds"]
    if not rounds:
        metrics: dict[str, Any] = {
            "rounds": 0,
            "image": data.get("image"),
            "last_round": None,
        }
        if isinstance(data.get("scene"), str) and data["scene"]:
            metrics["scene"] = data["scene"]
        return _verdict(path.name, True, metrics)
    metrics = {
        "rounds": len(rounds),
        "image": data.get("image"),
        "last_round": rounds[-1]["round"],
    }
    if isinstance(data.get("scene"), str) and data["scene"]:
        metrics["scene"] = data["scene"]
    return _verdict(path.name, True, metrics)


def _review_problems(path: Path, data: Any) -> list[str]:
    """Everything a review file must hold for the marks reader to trust it."""
    if not isinstance(data, dict):
        return ["not a JSON object"]
    image = data.get("image")
    scene = data.get("scene")
    has_image = isinstance(image, str) and bool(image)
    has_scene = isinstance(scene, str) and bool(scene)
    if not has_image and not has_scene:
        return ["no image or scene file name"]
    rounds = data.get("rounds")
    if not isinstance(rounds, list):
        return ["no rounds list"]
    if len(rounds) > MAX_ROUNDS:
        return [f"{len(rounds)} rounds, at most {MAX_ROUNDS} kept"]
    problems: list[str] = []
    for position, entry in enumerate(rounds):
        problems.extend(_round_problems(path, position, entry))
    return problems


def _round_problems(path: Path, position: int, entry: Any) -> list[str]:
    """One round's shape: number, timestamp, unit, elements and its PNG."""
    if not isinstance(entry, dict):
        return [f"rounds[{position}]: not an object"]
    problems: list[str] = []
    for key in ("round", "saved_at", "unit", "scale", "origin", "elements", "png"):
        if key not in entry:
            problems.append(f"rounds[{position}]: no {key}")
    if not isinstance(entry.get("elements"), list):
        problems.append(f"rounds[{position}]: no elements list")
    png = entry.get("png")
    if isinstance(png, str) and not (path.parent / png).is_file():
        problems.append(f"rounds[{position}]: {png} missing")
    return problems


def _verify_marks(path: Path) -> dict[str, Any]:
    """The marks file parses to a unit and a marks list."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _verdict(path.name, False, {"error": str(exc)})
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("unit"), str)
        or not isinstance(data.get("marks"), list)
    ):
        return _verdict(path.name, False, {"error": "no unit and marks list"})
    return _verdict(
        path.name,
        True,
        {"round": data.get("round"), "unit": data["unit"], "marks": len(data["marks"])},
    )


def _verify_png(path: Path) -> dict[str, Any]:
    """A round PNG starts with the PNG magic."""
    try:
        head = path.read_bytes()[:8]
    except OSError as exc:
        return _verdict(path.name, False, {"error": str(exc)})
    if head != server.PNG_MAGIC:
        return _verdict(path.name, False, {"error": "not a PNG image"})
    return _verdict(path.name, True, {"bytes": path.stat().st_size})


@runner.verb("preview")
def preview(req: Request) -> dict[str, Any]:
    """Write the generic preview beside each asset, never the timed data."""
    entries = []
    for path in req.assets:
        preview_name = f"{path.name}.preview.json"
        data = _preview_data(path)
        (req.out_dir / preview_name).write_text(
            json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
        entries.append({"file": path.name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _preview_data(path: Path) -> dict[str, Any]:
    """One generic preview; unknown assets preview as their own summary."""
    if path.name.endswith(REVIEW_SUFFIX):
        fields = _review_fields(path)
    elif path.name.endswith(MARKS_SUFFIX):
        fields = _marks_fields(path)
    else:
        fields = {"file": path.name}
    return {"preview": 1, "kind": "text", "summary": _summary(path, fields), "fields": fields}


def _review_fields(path: Path) -> dict[str, Any]:
    """The review's preview fields: image, rounds and the last round."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rounds = data.get("rounds") if isinstance(data, dict) else None
    except (OSError, ValueError):
        rounds = None
    if not isinstance(rounds, list):
        return {"file": path.name}
    last = rounds[-1] if rounds else None
    fields: dict[str, Any] = {
        "image": data.get("image"),
        "rounds": len(rounds),
        "last_round": last.get("round") if isinstance(last, dict) else None,
        "unit": last.get("unit") if isinstance(last, dict) else None,
    }
    if isinstance(data.get("scene"), str) and data["scene"]:
        fields["scene"] = data["scene"]
    return fields


def _marks_fields(path: Path) -> dict[str, Any]:
    """The marks' preview fields: round, unit and how many marks it holds."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"file": path.name}
    if not isinstance(data, dict):
        return {"file": path.name}
    return {
        "round": data.get("round"),
        "unit": data.get("unit"),
        "marks": len(data.get("marks") or []),
    }


def _summary(path: Path, fields: dict[str, Any]) -> str:
    """One line for an agent: what the asset holds, in its own terms."""
    if path.name.endswith(REVIEW_SUFFIX) and isinstance(fields.get("rounds"), int):
        basis = fields.get("image") or fields.get("scene")
        return f"{fields['rounds']} round(s) over {basis}"
    if path.name.endswith(MARKS_SUFFIX) and isinstance(fields.get("marks"), int):
        return f"{fields['marks']} mark(s) in {fields.get('unit')}"
    return path.name


@runner.verb("doctor")
def doctor(req: Request) -> dict[str, Any]:
    """Check the vendored editor (quick) and serve one round (full)."""
    checks = [_doctor_files(), _doctor_version()]
    if req.depth == "full":
        checks.append(_doctor_round())
    return {"checks": checks}


def _doctor_files() -> dict[str, Any]:
    """Every file the page needs is vendored beside the server."""
    missing = [
        name for name in VENDOR_NEEDED if not (Path(__file__).parent / "vendor" / name).is_file()
    ]
    for prefix in ("en", "es"):
        if not _vendor_locale(prefix):
            missing.append(f"{prefix} locale")
    if missing:
        return _check("vendor", False, f"missing: {', '.join(missing)}")
    return _check("vendor", True, "editor bundle and locales vendored")


def _doctor_version() -> dict[str, Any]:
    """The manifest parses with both capabilities and the gallery tool."""
    try:
        manifest = _manifest()
    except (OSError, ValueError) as exc:
        return _check("version", False, f"package.toml unreadable: {exc}")
    capabilities = manifest.get("capabilities", {})
    review_cap = capabilities.get("review", {})
    tool = review_cap.get("preview_tool", {})
    if set(capabilities) != {"review", "marks"}:
        return _check("version", False, f"capabilities are {sorted(capabilities)}")
    if tool.get("label") != "Mark up" or tool.get("accepts") != ["image"]:
        return _check("version", False, "review carries no Mark up image tool")
    version = str(manifest.get("version") or "")
    return _check("version", True, f"package {version}, editor {EDITOR_VERSION}")


def _doctor_round() -> dict[str, Any]:
    """Full depth: one throwaway round trip through a real local server."""
    try:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / "doctor.svg"
            image.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="6"></svg>',
                encoding="utf-8",
            )
            token = server.new_token()
            session = server.CanvasServer(
                image,
                server.ReviewStore(root, "doctor", image.name, "px", 1.0, [0.0, 0.0]),
                token,
                port=server.free_port(),
            )
            thread = session.start_background()
            try:
                _doctor_exercise(session, token)
            finally:
                session.finish()
                session.shutdown()
                thread.join(timeout=10)
    except Exception as exc:  # catch-all: the check reports, the verb survives
        return _check("round", False, f"round trip failed: {exc}")
    return _check("round", True, "save and done answered over 127.0.0.1")


def _doctor_exercise(session: server.CanvasServer, token: str) -> None:
    """Health, page, save and done against the throwaway server, in order."""
    base = f"http://127.0.0.1:{session.port}"
    with urllib.request.urlopen(f"{base}/health", timeout=5) as response:
        if response.status != HTTPStatus.OK:
            raise ValueError(f"health answered {response.status}")
    page = urllib.request.Request(f"{base}/?token={token}")
    with urllib.request.urlopen(page, timeout=5) as response:
        if response.status != HTTPStatus.OK:
            raise ValueError(f"page answered {response.status}")
    png = (
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADU"
        "lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
    body = json.dumps({"elements": [], "png": png}).encode("utf-8")
    save = urllib.request.Request(
        f"{base}/save",
        data=body,
        headers={"Content-Type": "application/json", "X-Facet-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(save, timeout=5) as response:
        if response.status != HTTPStatus.OK:
            raise ValueError(f"save answered {response.status}")
    done = urllib.request.Request(
        f"{base}/done", data=b"", headers={"X-Facet-Token": token}, method="POST"
    )
    with urllib.request.urlopen(done, timeout=5):
        pass


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    """One doctor check; every failure names the pull that fixes the env."""
    return {"name": name, "ok": ok, "detail": detail, "fix": "" if ok else "facet pull canvas"}


@runner.verb("serve")
def serve(req: Request) -> dict[str, Any]:
    """The gallery's preview tool: serve one asset until ``Done`` or idle."""
    params = dict(req.inputs)
    asset = Path(str(params["asset"]))
    port = int(params["port"])
    token = str(params["token"])
    reason = review.serve_asset(asset, port, token)
    return {"stopped": reason}


runner.main()
