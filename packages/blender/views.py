"""Named cameras over a model, in clay or colour, with no script to write.

``blender.views`` renders a 3D model such as the one ``cad.extrude`` writes
from a list of named cameras: ``aerial`` looks from compass and height angles,
``pedestrian`` from eye height at twice the largest horizontal extent,
``axo`` is orthographic at 35.264 degrees of elevation, and ``camera`` stands
at an explicit position looking at an explicit target. The aerial, pedestrian
and axo views frame the whole model with a 10 percent margin.

The runner builds one Blender script from the piece and runs it once per view
through the same path ``scene`` uses for an agent's script: a factory-empty
scene, ``scene_script._execute`` with the host conversion, facet's own output
settings over whatever the script sets, and the render. The script imports the
model, the terrain and the extra models, keeps the OBJ axes Z-up as in the
model's own coordinates, and dresses each object by the layer name it carries
(the OBJ ``usemtl`` names or the GLB material names). Clay is matte light grey
with a darker terrain, a sun lamp and ambient occlusion; colour dresses each
layer from ``materials`` and leaves an undressed layer matte mid grey. Before
each ``camera`` or ``pedestrian`` render the script casts a ray at the target
and records the layer it hits first, without stopping the render.

Each view writes ``<name>-<view>.png``; the last view's scene is saved as
``<name>.blend`` and every view is listed with its camera, warnings and pixel
size in ``<name>.views.json``. ``verify`` measures each PNG header against the
piece's ``width`` and ``height`` and checks the json lists every view.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import posixpath
import re
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import scene_script

#: The one capability this module serves, with the kind it writes.
CAPABILITIES = {"blender.views": "image"}
#: The preview's one-line summary cap, from the image schema.
SUMMARY_MAX = 160
#: Asset and view names, shared with the other capabilities.
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: A ``#rrggbb`` colour, as the manifest declares it.
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
#: The model inputs this capability opens: an OBJ or a GLB.
MODEL_SUFFIXES = (".obj", ".glb")
#: The four view types the piece may ask for.
VIEW_TYPES = ("aerial", "pedestrian", "axo", "camera")
#: The render size facet owns, exactly as for ``scene``.
WIDTH = 1920
HEIGHT = 1080
PIXEL_MIN = 64
PIXEL_MAX = 4096
#: The lens the framing views share with an explicit camera's default.
LENS = 28.0
LENS_MIN = 8.0
LENS_MAX = 200.0
#: True isometric elevation, ``atan(1/sqrt(2))`` in degrees.
AXO_ELEVATION = 35.264
#: The compass and height the framing views assume when the piece is silent.
AERIAL_AZIMUTH = 35.0
AERIAL_ELEVATION = 35.0
AXO_AZIMUTH = 45.0
EYE_HEIGHT = 1.6
#: A pedestrian stands back twice the largest horizontal extent.
PEDESTRIAN_FACTOR = 2.0
#: Every framing view leaves a 10 percent margin around the model.
MARGIN = 1.1
#: A ``[x, y, z]`` triple everywhere a position or target is asked for.
TRIPLET_SIZE = 3
#: Aerial heights below a rooftop or above a near-nadir view frame nothing.
ELEVATION_MIN = 5.0
ELEVATION_MAX = 85.0


@dataclass(frozen=True)
class Plan:
    """One run's named cameras: the model, its dressing and every view."""

    name: str
    model: str
    terrain: str | None
    extra: list[str]
    mode: str
    materials: list[dict[str, Any]]
    lights: list[dict[str, Any]]
    width: int
    height: int
    views: list[dict[str, Any]]


def plan(params: dict[str, Any]) -> Plan:
    """The piece's named cameras, validated and defaulted; files unchecked."""
    name = str(params.get("name") or "")
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"name {name!r}: must match {NAME_RE.pattern}")
    mode = str(params.get("mode") or "clay")
    if mode not in ("clay", "colour"):
        raise ValueError(f"mode {mode!r}: must be clay or colour")
    terrain = params.get("terrain")
    return Plan(
        name=name,
        model=str(params.get("model") or ""),
        terrain=str(terrain) if terrain else None,
        extra=[str(entry.get("model") or "") for entry in _entries(params, "extra")],
        mode=mode,
        materials=_materials(params.get("materials") or []),
        lights=_lights(params.get("lights") or []),
        width=_pixels(params.get("width", WIDTH), "width"),
        height=_pixels(params.get("height", HEIGHT), "height"),
        views=_views(params.get("views")),
    )


def _entries(params: dict[str, Any], field: str) -> list[dict[str, Any]]:
    """The object list of one array input; anything else is refused."""
    raw = params.get(field)
    if raw is None:
        return []
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError(f"{field}: must be a list of objects")
    return [dict(item) for item in raw]


def _pixels(value: Any, field: str) -> int:
    """One render size inside the scene's own limits."""
    try:
        size = int(str(value) if isinstance(value, bool) else value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"{field} {value!r}: must be an integer") from None
    if isinstance(value, bool) or not PIXEL_MIN <= size <= PIXEL_MAX:
        raise ValueError(f"{field} {value!r}: must be {PIXEL_MIN}..{PIXEL_MAX}")
    return size


def _materials(raw: Any) -> list[dict[str, Any]]:
    """The colour entries, each with its layer, colour and finish."""
    entries = raw if isinstance(raw, list) else None
    if entries is None or any(not isinstance(item, dict) for item in entries):
        raise ValueError("materials: must be a list of objects")
    dressed = []
    for index, item in enumerate(entries):
        layer = str(item.get("layer") or "")
        if not layer:
            raise ValueError(f"materials[{index}]: a layer is required")
        kind = str(item.get("kind") or "matte")
        if kind not in ("matte", "glass", "metal"):
            raise ValueError(f"materials[{index}]: kind {kind!r} must be matte, glass or metal")
        dressed.append({"layer": layer, "colour": _colour(item.get("colour"), index), "kind": kind})
    return dressed


def _colour(value: Any, index: int) -> str:
    """One ``#rrggbb`` layer colour."""
    text = str(value or "")
    if not COLOUR_RE.fullmatch(text):
        raise ValueError(f"materials[{index}]: colour {value!r} must be #rrggbb")
    return text


def _lights(raw: Any) -> list[dict[str, Any]]:
    """The point lamps, each with a position, watts and colour."""
    entries = raw if isinstance(raw, list) else None
    if entries is None or any(not isinstance(item, dict) for item in entries):
        raise ValueError("lights: must be a list of objects")
    lamps = []
    for index, item in enumerate(entries):
        try:
            watts = float(item.get("watts"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValueError(
                f"lights[{index}]: watts {item.get('watts')!r} must be a number"
            ) from None
        if not math.isfinite(watts):
            raise ValueError(f"lights[{index}]: watts must be finite")
        colour = str(item.get("colour") or "#ffffff")
        if not COLOUR_RE.fullmatch(colour):
            raise ValueError(f"lights[{index}]: colour {colour!r} must be #rrggbb")
        lamps.append(
            {
                "position": _triplet(item.get("position"), f"lights[{index}].position"),
                "watts": watts,
                "colour": colour,
            }
        )
    return lamps


def _triplet(value: Any, field: str) -> list[float]:
    """Three finite metres ``[x, y, z]``."""
    if not isinstance(value, (list, tuple)) or len(value) != TRIPLET_SIZE:
        raise ValueError(f"{field}: must be three numbers [x, y, z]")
    try:
        point = [float(part) for part in value]  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"{field}: must be three numbers [x, y, z]") from None
    if any(isinstance(part, bool) for part in value):
        raise ValueError(f"{field}: must be three finite numbers [x, y, z]")
    if any(not math.isfinite(number) for number in point):
        raise ValueError(f"{field}: must be three finite numbers [x, y, z]")
    return point


def _views(raw: Any) -> list[dict[str, Any]]:
    """At least one named view with a unique name and its type's fields."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("views: at least one view is required")
    if any(not isinstance(item, dict) for item in raw):
        raise ValueError("views: every view must be an object")
    seen: set[str] = set()
    views = []
    for index, item in enumerate(raw):
        view = _view(dict(item), index)
        if view["name"] in seen:
            raise ValueError(f"views[{index}]: view {view['name']!r} is repeated")
        seen.add(view["name"])
        views.append(view)
    return views


def _view(item: dict[str, Any], index: int) -> dict[str, Any]:
    """One view with every default applied: angles, eye height and lens."""
    name = str(item.get("name") or "")
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"views[{index}]: name {name!r} must match {NAME_RE.pattern}")
    kind = str(item.get("type") or "")
    if kind not in VIEW_TYPES:
        raise ValueError(f"views[{index}]: type {kind!r} must be one of {', '.join(VIEW_TYPES)}")
    view: dict[str, Any] = {
        "name": name,
        "type": kind,
        "azimuth": _angle(
            item.get("azimuth"), AXO_AZIMUTH if kind == "axo" else AERIAL_AZIMUTH, index, "azimuth"
        ),
        "elevation": _angle(item.get("elevation"), AERIAL_ELEVATION, index, "elevation"),
        "eye_height": _height(item.get("eye-height", item.get("eye_height"))),
        "position": None,
        "target": None,
        "lens": _lens(item.get("lens"), index),
    }
    if not ELEVATION_MIN <= view["elevation"] <= ELEVATION_MAX:
        raise ValueError(f"views[{index}]: elevation must be {ELEVATION_MIN}..{ELEVATION_MAX}")
    if kind == "camera":
        if item.get("position") is None or item.get("target") is None:
            raise ValueError(f"views[{index}]: a camera view needs a position and a target")
        view["position"] = _triplet(item.get("position"), f"views[{index}].position")
        view["target"] = _triplet(item.get("target"), f"views[{index}].target")
    return view


def _angle(value: Any, default: float, index: int, field: str) -> float:
    """One compass angle in degrees, defaulted when the piece is silent."""
    if value is None:
        return default
    try:
        angle = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"views[{index}]: {field} {value!r} must be a number") from None
    if isinstance(value, bool) or not math.isfinite(angle):
        raise ValueError(f"views[{index}]: {field} must be a finite number")
    return angle


def _height(value: Any) -> float:
    """The pedestrian eye height in metres, 1.6 when omitted."""
    if value is None:
        return EYE_HEIGHT
    try:
        height = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"eye-height {value!r}: must be a number") from None
    if isinstance(value, bool) or not math.isfinite(height) or height <= 0:
        raise ValueError(f"eye-height {value!r}: must be a positive number")
    return height


def _lens(value: Any, index: int) -> float:
    """The camera lens in millimetres, 28 when omitted."""
    if value is None:
        return LENS
    try:
        lens = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ValueError(f"views[{index}]: lens {value!r} must be a number") from None
    if isinstance(value, bool) or not LENS_MIN <= lens <= LENS_MAX:
        raise ValueError(f"views[{index}]: lens must be {LENS_MIN:g}..{LENS_MAX:g}")
    return lens


def verbs(capability: str, host: scene_script.Host) -> dict[str, Any]:
    """The verb table of the named-camera capability the request names."""
    if capability not in CAPABILITIES:
        raise ValueError(f"capability {capability!r}: this module serves {sorted(CAPABILITIES)}")

    def run(bpy: Any, request: dict[str, Any]) -> dict[str, Any]:
        return _run(bpy, request, host)

    def verify(bpy: Any, request: dict[str, Any]) -> dict[str, Any]:
        return _verify(bpy, request, host)

    def preview(bpy: Any, request: dict[str, Any]) -> dict[str, Any]:
        return _preview(bpy, request, host)

    def doctor(bpy: Any, request: dict[str, Any]) -> dict[str, Any]:
        return _doctor(bpy, request)

    return {"run": run, "verify": verify, "preview": preview, "doctor": doctor}


def _run(bpy: Any, request: dict[str, Any], host: scene_script.Host) -> dict[str, Any]:
    """Build one script from the piece and render every view through it."""
    params = dict(request.get("inputs") or {})
    drawing = plan(params)
    piece_dir = str(request.get("piece_dir") or "")
    out_dir = str(request.get("out_dir") or "")
    spec = _spec(drawing, piece_dir, host)
    script_path = _write_script(spec)
    saved = {key: os.environ.get(key) for key in ("FACET_VIEW", "FACET_VIEWS_WARN")}
    sidecars: list[dict[str, Any]] = []
    frames: list[dict[str, Any]] = []
    try:
        for view in spec["views"]:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            handle, warn_path = tempfile.mkstemp(prefix="facet-views-", suffix=".json")
            os.close(handle)
            os.environ["FACET_VIEW"] = view["name"]
            os.environ["FACET_VIEWS_WARN"] = warn_path
            try:
                scene_script._execute(host, script_path)
            finally:
                _restore_env(saved)
            scene = bpy.context.scene
            if scene.camera is None:
                raise RuntimeError(f"view {view['name']!r}: the script left no camera")
            stem = f"{drawing.name}-{view['name']}"
            destination = f"{out_dir.rstrip('/')}/{stem}.png"
            owned = scene_script.plan(
                "image",
                {
                    "name": stem,
                    "script": f"{drawing.name}.views.py",
                    "width": drawing.width,
                    "height": drawing.height,
                },
            )
            scene_script._settings(bpy, scene, owned, host.path(destination), host)
            bpy.ops.render.render(write_still=True)
            mean, stddev = scene_script._guard(bpy, destination, host)
            sidecar = json.loads(Path(warn_path).read_text(encoding="utf-8"))
            with suppress(OSError):
                os.remove(warn_path)
            sidecars.append(sidecar)
            frames.append({"sidecar": sidecar, "mean": mean, "stddev": stddev})
        blend = f"{out_dir.rstrip('/')}/{drawing.name}.blend"
        bpy.ops.wm.save_as_mainfile(filepath=host.path(blend))
        receipt = _receipt(drawing, spec, sidecars)
        Path(host.path(receipt_path(out_dir, drawing.name))).write_text(
            json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
        )
    finally:
        with suppress(OSError):
            os.remove(script_path)
    digest = _digest(spec)
    return {
        "tool": {"name": "blender", "version": scene_script._version(bpy)},
        "assets": [
            _asset(drawing, params, spec, view, frame, digest)
            for view, frame in zip(spec["views"], frames, strict=True)
        ],
    }


def _restore_env(saved: dict[str, str | None]) -> None:
    """Bring back the environment the per-view globals replaced."""
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def _spec(drawing: Plan, piece_dir: str, host: scene_script.Host) -> dict[str, Any]:
    """The script's embedded inputs: resolved paths, dressing and views."""
    model = _check_file(scene_script._resolve(drawing.model, piece_dir), "model", MODEL_SUFFIXES)
    terrain = drawing.terrain
    resolved_terrain = (
        _check_file(scene_script._resolve(terrain, piece_dir), "terrain", (".obj",))
        if terrain
        else None
    )
    extra = [
        _check_file(scene_script._resolve(path, piece_dir), "extra", MODEL_SUFFIXES)
        for path in drawing.extra
    ]
    return {
        "model": host.path(model),
        "terrain": host.path(resolved_terrain) if resolved_terrain else None,
        "extra": [{"model": host.path(path)} for path in extra],
        "mode": drawing.mode,
        "materials": drawing.materials,
        "lights": drawing.lights,
        "views": drawing.views,
        "width": drawing.width,
        "height": drawing.height,
    }


def _check_file(path: str, field: str, suffixes: tuple[str, ...]) -> str:
    """One model file, refused as invalid input when missing or unreadable."""
    suffix = posixpath.splitext(path)[1].lower()
    if suffix not in suffixes:
        raise ValueError(f"{field} {path}: must be {' or '.join(suffixes)}")
    if not os.path.isfile(path):
        raise ValueError(f"{field} {path}: no such file")
    try:
        with open(path, "rb") as handle:
            if not handle.read(1):
                raise ValueError(f"{field} {path}: the file is empty")
    except OSError as exc:
        raise ValueError(f"{field} {path}: cannot be read: {exc}") from None
    return path


def _write_script(spec: dict[str, Any]) -> str:
    """The one Blender script, with the piece's inputs embedded as JSON."""
    payload = json.dumps(spec, ensure_ascii=False, sort_keys=True)
    payload = payload.replace("\\", "\\\\").replace("'", "\\'")
    handle, path = tempfile.mkstemp(prefix="facet-views-", suffix=".py")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(SCRIPT_TEMPLATE.replace("__SPEC__", payload))
    return path


def _digest(spec: dict[str, Any]) -> str:
    """The built script's sha256, recorded on every asset like scene's own."""
    payload = json.dumps(spec, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(SCRIPT_TEMPLATE.replace("__SPEC__", payload).encode("utf-8")).hexdigest()


def receipt_path(out_dir: str, name: str) -> str:
    """The receipt beside the renders: ``<name>.views.json``."""
    folder = out_dir.rstrip("/")
    return f"{folder}/{name}.views.json" if folder else f"{name}.views.json"


def _receipt(
    drawing: Plan,
    spec: dict[str, Any],
    sidecars: list[dict[str, Any]],
) -> dict[str, Any]:
    """Every view with its camera, warnings and pixel size, plus the unknowns."""
    layers: set[str] = set()
    for sidecar in sidecars:
        layers.update(str(layer) for layer in sidecar.get("layers") or [])
    unknown = sorted(entry["layer"] for entry in spec["materials"] if entry["layer"] not in layers)
    warnings = [f"materials: layer {layer!r} matches no object in the model" for layer in unknown]
    return {
        "name": drawing.name,
        "mode": drawing.mode,
        "width": drawing.width,
        "height": drawing.height,
        "views": [
            {
                "name": view["name"],
                "type": view["type"],
                "position": sidecar["position"],
                "target": sidecar["target"],
                "lens": sidecar["lens"],
                "warnings": list(sidecar.get("warnings") or []),
                "file": f"{drawing.name}-{view['name']}.png",
                "width": drawing.width,
                "height": drawing.height,
            }
            for view, sidecar in zip(spec["views"], sidecars, strict=True)
        ],
        "warnings": warnings,
    }


def _asset(
    drawing: Plan,
    params: dict[str, Any],
    spec: dict[str, Any],
    view: dict[str, Any],
    frame: dict[str, Any],
    digest: str,
) -> dict[str, Any]:
    """One view's asset: the PNG, its camera and its warnings."""
    sidecar = frame["sidecar"]
    stem = f"{drawing.name}-{view['name']}"
    inputs = [drawing.model]
    if drawing.terrain:
        inputs.append(drawing.terrain)
    inputs.extend(drawing.extra)
    return {
        "file": f"{stem}.png",
        "name": stem,
        "kind": "image",
        "mime": "image/png",
        "properties": {
            "width": drawing.width,
            "height": drawing.height,
            "view": view["name"],
            "type": view["type"],
            "camera": {
                "position": sidecar["position"],
                "target": sidecar["target"],
                "lens": sidecar["lens"],
            },
            "warnings": list(sidecar.get("warnings") or []),
            "mean": frame["mean"],
            "stddev": frame["stddev"],
            "engine": "cycles",
            "samples": 128,
            "exposure": 0.0,
            "seed": 0,
            "script_sha256": digest,
        },
        "params": dict(params),
        "seed": 0,
        "inputs": inputs,
    }


def _verify(bpy: Any, request: dict[str, Any], host: scene_script.Host) -> dict[str, Any]:
    """Each PNG's header against the piece's size, and every view in the json."""
    drawing = plan(dict(request.get("inputs") or {}))
    paths = [str(item) for item in request.get("assets") or []]
    verdicts = [_png_verdict(path, drawing, host) for path in paths]
    folder = posixpath.dirname(paths[0]) if paths else str(request.get("out_dir") or "")
    target = f"{folder}/{drawing.name}.views.json" if folder else receipt_path("", drawing.name)
    verdicts.append(_json_verdict(target, drawing))
    return {"assets": verdicts}


def _png_verdict(path: str, drawing: Plan, host: scene_script.Host) -> dict[str, Any]:
    """One PNG's size against the piece's own recipe, as scene measures it."""
    try:
        width, height = host.png_size(path)
    except (OSError, ValueError) as exc:
        return _verdict(path, False, {"error": str(exc)})
    passed = width == drawing.width and height == drawing.height
    return _verdict(path, passed, {"width": width, "height": height})


def _json_verdict(path: str, drawing: Plan) -> dict[str, Any]:
    """The receipt names every view the piece asked for."""
    expected = sorted(view["name"] for view in drawing.views)
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        found = sorted(str(entry.get("name") or "") for entry in document.get("views") or [])
    except (OSError, ValueError, AttributeError) as exc:
        return _verdict(path, False, {"error": str(exc)}, expected)
    missing = sorted(set(expected) - set(found))
    metrics: dict[str, Any] = {"views": found}
    if missing:
        metrics["error"] = f"missing views: {', '.join(missing)}"
    return _verdict(path, not missing, metrics, expected)


def _verdict(
    path: str,
    passed: bool,
    metrics: dict[str, Any],
    expected: list[str] | None = None,
) -> dict[str, Any]:
    thresholds: dict[str, Any] = {"views": expected} if expected is not None else {}
    return {
        "file": posixpath.basename(path),
        "passed": passed,
        "metrics": metrics,
        "thresholds": thresholds,
        "verifier": "views-json" if expected is not None else "png",
    }


def _preview(bpy: Any, request: dict[str, Any], host: scene_script.Host) -> dict[str, Any]:
    """The image kind's preview file beside each rendered view."""
    drawing = plan(dict(request.get("inputs") or {}))
    entries = []
    for item in request.get("assets") or []:
        path = str(item)
        file_name = posixpath.basename(path)
        width, height = host.png_size(path)
        stem = file_name[:-4] if file_name.lower().endswith(".png") else file_name
        if not NAME_RE.fullmatch(stem):
            stem = drawing.name
        data = {
            "preview": 1,
            "kind": "image",
            "summary": f"{stem} · {width}×{height} · {drawing.mode}"[:SUMMARY_MAX],
            "name": stem,
            "prompt": f"{stem} · {drawing.mode} view over {posixpath.basename(drawing.model)}",
            "seed": 0,
            "width": width,
            "height": height,
        }
        preview_name = f"{file_name}.preview.json"
        preview_path = host.path(f"{posixpath.dirname(path)}/{preview_name}")
        with open(preview_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
        entries.append({"file": file_name, "preview": preview_name, "images": []})
    return {"assets": entries}


def _doctor(bpy: Any, request: dict[str, Any]) -> dict[str, Any]:
    """The Blender-side module a named-camera render needs: bpy itself."""
    try:
        detail = f"bpy {bpy.app.version_string} imports"
    except AttributeError as exc:
        return {"checks": [{"name": "bpy", "ok": False, "detail": str(exc), "fix": ""}]}
    return {"checks": [{"name": "bpy", "ok": True, "detail": detail, "fix": ""}]}


#: The one Blender script, run once per view with ``FACET_VIEW`` naming it.
#: OBJ imports keep the model's own Z-up axes; a GLB arrives the way Blender
#: converts Y-up glTF. Objects are dressed by the layer each carries: the OBJ
#: ``usemtl`` names, or the GLB material names.
SCRIPT_TEMPLATE = '''"""Built by blender.views: the model, one named camera, its warnings."""

import json
import math
import os

import bpy

SPEC = json.loads('__SPEC__')
VIEW_NAME = os.environ.get("FACET_VIEW", "")
WARN_PATH = os.environ.get("FACET_VIEWS_WARN", "")

#: Every framing view leaves this margin around the model's bounding sphere.
MARGIN = 1.1
#: True isometric elevation in degrees.
AXO_ELEVATION = 35.264
#: The 36x24 mm full-frame sensor the framing views assume.
SENSOR_HALF_W = 18.0
SENSOR_HALF_H = 12.0


def _vec(values):
    """A Blender vector inside Blender, a plain list under plain Python."""
    try:
        from mathutils import Vector

        return Vector(values)
    except ImportError:
        return list(values)


def _hex(text):
    """One ``#rrggbb`` colour as Blender RGB floats."""
    text = text.lstrip("#")
    return tuple(int(text[part : part + 2], 16) / 255.0 for part in (0, 2, 4))


def _import_many(paths):
    """Every mesh object the given files add, in import order."""
    names = {item.name for item in bpy.data.objects}
    for path in paths:
        if path.lower().endswith(".obj"):
            bpy.ops.wm.obj_import(filepath=path, forward_axis="NEGATIVE_Y", up_axis="Z")
        else:
            bpy.ops.import_scene.gltf(filepath=path)
    return [item for item in bpy.data.objects if item.type == "MESH" and item.name not in names]


def _layer(item):
    """The layer an object carries: its first material, else its own name."""
    slots = getattr(item.data, "materials", [])
    if len(slots) and slots[0] is not None:
        return slots[0].name
    return item.name


def _principled(name, colour, roughness, metallic, alpha=None):
    """Get or create one shared finish: colour, roughness, metal, glass."""
    material = bpy.data.materials.get(name)
    if material is None:
        material = bpy.data.materials.new(name)
    material.use_nodes = True
    nodes = material.node_tree.nodes["Principled BSDF"]
    nodes.inputs["Base Color"].default_value = (colour[0], colour[1], colour[2], 1.0)
    nodes.inputs["Roughness"].default_value = roughness
    nodes.inputs["Metallic"].default_value = metallic
    if alpha is not None:
        nodes.inputs["Alpha"].default_value = alpha
        material.surface_render_method = "BLENDED"
    return material


def _assign(item, material):
    """Dress every slot of one object with the shared finish."""
    slots = item.data.materials
    if len(slots):
        for index in range(len(slots)):
            slots[index] = material
    else:
        slots.append(material)


def _finish(name, entry):
    """One colour entry's finish: matte, see-through glass or metal."""
    colour = _hex(entry["colour"])
    if entry.get("kind") == "glass":
        return _principled(name, colour, 0.05, 0.0, alpha=0.35)
    if entry.get("kind") == "metal":
        return _principled(name, colour, 0.3, 1.0)
    return _principled(name, colour, 0.8, 0.0)


def _dress(meshes, grounds, spec):
    """Clay greys everything; colour dresses each layer from its entry."""
    if spec["mode"] == "clay":
        clay = _principled("FacetClay", (0.8, 0.8, 0.8), 0.9, 0.0)
        ground = _principled("FacetClayGround", (0.45, 0.45, 0.45), 0.95, 0.0)
        for item in meshes:
            _assign(item, clay)
        for item in grounds:
            _assign(item, ground)
        return
    table = {entry["layer"]: entry for entry in spec["materials"]}
    grey = _principled("FacetMidGrey", (0.5, 0.5, 0.5), 0.8, 0.0)
    for item in meshes + grounds:
        entry = table.get(_layer(item))
        if entry is None:
            _assign(item, grey)
        else:
            _assign(item, _finish("Facet_" + entry["layer"], entry))


def _sun():
    """The clay sun: a fixed pleasant angle at a scale-free energy."""
    data = bpy.data.lights.new("FacetSun", "SUN")
    data.energy = 3.0
    lamp = bpy.data.objects.new("FacetSun", data)
    lamp.rotation_euler = (math.radians(45.0), 0.0, math.radians(210.0))
    bpy.context.scene.collection.objects.link(lamp)


def _world():
    """A mid-grey background with every ambient-occlusion switch the host offers."""
    world = bpy.data.worlds.get("FacetWorld")
    if world is None:
        world = bpy.data.worlds.new("FacetWorld")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.5, 0.5, 0.5, 1.0)
    background.inputs["Strength"].default_value = 0.8
    scene = bpy.context.scene
    scene.world = world
    settings = getattr(world, "light_settings", None)
    if settings is not None:
        if hasattr(settings, "use_ambient_occlusion"):
            settings.use_ambient_occlusion = True
        if hasattr(settings, "ao_factor"):
            settings.ao_factor = 0.5
    eevee = getattr(scene, "eevee", None)
    if eevee is not None and hasattr(eevee, "use_gtao"):
        eevee.use_gtao = True


def _lamps(spec):
    """The piece's point lamps at their positions, in both modes."""
    for index, entry in enumerate(spec["lights"]):
        data = bpy.data.lights.new("FacetLamp%d" % index, "POINT")
        data.energy = float(entry["watts"])
        data.color = _hex(entry["colour"])
        lamp = bpy.data.objects.new(data.name, data)
        lamp.location = list(entry["position"])
        bpy.context.scene.collection.objects.link(lamp)


def _bounds(items):
    """The world-space ``(low, high)`` corners over every subject."""
    low = [math.inf, math.inf, math.inf]
    high = [-math.inf, -math.inf, -math.inf]
    for item in items:
        matrix = item.matrix_world
        for corner in item.bound_box:
            point = tuple(matrix @ _vec(corner))
            for axis in range(3):
                low[axis] = min(low[axis], point[axis])
                high[axis] = max(high[axis], point[axis])
    return low, high


def _fit_distance(lens):
    """The distance that fits a unit sphere at the lens, margin included."""
    half = min(math.atan(SENSOR_HALF_W / lens), math.atan(SENSOR_HALF_H / lens))
    return MARGIN / math.sin(half)


def _frame(view, low, high):
    """One view's ``(position, target, lens, orthographic)`` from the bounds."""
    centre = [(low[axis] + high[axis]) / 2.0 for axis in range(3)]
    size = [high[axis] - low[axis] for axis in range(3)]
    radius = math.sqrt(sum(side * side for side in size)) / 2.0
    lens = float(view["lens"])
    kind = view["type"]
    if kind == "camera":
        return list(view["position"]), list(view["target"]), lens, False
    if kind == "pedestrian":
        azimuth = math.radians(float(view["azimuth"]))
        distance = 2.0 * max(size[0], size[1])
        position = [
            centre[0] + distance * math.cos(azimuth),
            centre[1] + distance * math.sin(azimuth),
            float(view["eye_height"]),
        ]
        return position, centre, lens, False
    if kind == "axo":
        azimuth = math.radians(float(view["azimuth"]))
        elevation = math.radians(AXO_ELEVATION)
        distance = 4.0 * radius
    else:
        azimuth = math.radians(float(view["azimuth"]))
        elevation = math.radians(float(view["elevation"]))
        distance = radius * _fit_distance(lens)
    direction = (
        math.cos(elevation) * math.cos(azimuth),
        math.cos(elevation) * math.sin(azimuth),
        math.sin(elevation),
    )
    position = [centre[axis] + distance * direction[axis] for axis in range(3)]
    return position, centre, lens, kind == "axo"


def _look_at(position, target):
    """The XYZ euler that points a camera from its position at its target."""
    delta = [target[axis] - position[axis] for axis in range(3)]
    length = math.sqrt(sum(part * part for part in delta)) or 1.0
    direction = [part / length for part in delta]
    pitch = math.acos(max(-1.0, min(1.0, -direction[2])))
    yaw = math.atan2(-direction[0], direction[1])
    return (pitch, 0.0, yaw)


def _camera(name, position, target, lens, orthographic, radius):
    """Create the view's camera, aim it and make it the scene's own."""
    data = bpy.data.cameras.new("FacetCamera_" + name)
    data.lens = lens
    if orthographic:
        data.type = "ORTHO"
        data.ortho_scale = 2.2 * radius
    camera = bpy.data.objects.new("FacetCamera_" + name, data)
    camera.location = list(position)
    camera.rotation_euler = _look_at(position, target)
    gap = math.sqrt(sum((target[axis] - position[axis]) ** 2 for axis in range(3)))
    data.clip_start = max(0.01, gap - 5.0 * radius)
    data.clip_end = gap + 10.0 * radius
    bpy.context.scene.collection.objects.link(camera)
    bpy.context.scene.camera = camera


def _obstruction(view_name, position, target, layers):
    """The first layer the ray to the target hits, if it stops before it."""
    going = [target[axis] - position[axis] for axis in range(3)]
    full = math.sqrt(sum(part * part for part in going))
    if full <= 0.0:
        return []
    origin = _vec(position)
    direction = _vec([part / full for part in going])
    depsgraph = bpy.context.evaluated_depsgraph_get()
    hit = bpy.context.scene.ray_cast(depsgraph, origin, direction, distance=full)
    if not hit[0]:
        return []
    stop = tuple(hit[1])
    gap = math.sqrt(sum((stop[axis] - position[axis]) ** 2 for axis in range(3)))
    if hit[4] is None:
        layer = "unknown"
    else:
        layer = layers.get(hit[4].name, "unknown")
    return ['view "%s": layer %s is %.1f m in front of the camera' % (view_name, layer, gap)]


def main():
    """Import, dress, light, frame the named view and record its warnings."""
    spec = SPEC
    view = None
    for item in spec["views"]:
        if item["name"] == VIEW_NAME:
            view = item
    if view is None:
        raise RuntimeError("unknown view %r" % VIEW_NAME)
    subjects = _import_many([spec["model"]])
    grounds = _import_many([spec["terrain"]] if spec.get("terrain") else [])
    others = _import_many([entry["model"] for entry in spec["extra"]])
    if not subjects:
        raise RuntimeError("model %s imported no meshes" % spec["model"])
    carried = {item.name: _layer(item) for item in subjects + grounds + others}
    _dress(subjects + others, grounds, spec)
    _sun()
    _world()
    _lamps(spec)
    bpy.context.view_layer.update()
    # Extras are part of the rendered subject, so framing must include them.
    low, high = _bounds(subjects + others)
    size = [high[axis] - low[axis] for axis in range(3)]
    radius = math.sqrt(sum(side * side for side in size)) / 2.0
    position, target, lens, orthographic = _frame(view, low, high)
    _camera(view["name"], position, target, lens, orthographic, radius)
    if view["type"] in ("camera", "pedestrian"):
        warnings = _obstruction(view["name"], position, target, carried)
    else:
        warnings = []
    layers = sorted(set(carried.values()))
    sidecar = {
        "position": list(position),
        "target": list(target),
        "lens": lens,
        "orthographic": orthographic,
        "layers": layers,
        "warnings": warnings,
    }
    with open(WARN_PATH, "w", encoding="utf-8") as handle:
        json.dump(sidecar, handle, ensure_ascii=False, sort_keys=True)
        handle.write("\\n")


main()
'''
