"""Named cameras over a model, through the fake Blender host.

No real Blender runs here. A stub ``bpy`` executes the one script
``blender.views`` builds: it parses the OBJ the test writes (or the GLB
layers the test names), records the import axes, the materials, the lamps,
the sun, the world and each view's camera, answers the obstruction ray from
``STUB_RAY_HIT``, and writes a two-tone PNG (or a stub blend) where the
render would land. ``FACET_MODELS`` points at a scratch tree, so the Poly
Haven root the script sees is a test path too.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
import tomllib
from pathlib import Path

import PIL.Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "blender"
RUNNER = PACKAGE / "runner.py"
EXAMPLE = PACKAGE / "examples" / "views"
MANIFEST = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
#: The pavilion's box: the frame every camera test measures against.
BOX = {"low": (-3.0, -2.5, 0.0), "high": (3.0, 2.5, 3.0), "layer": "A-MUROS"}
#: The scene size the piece tests pin, facet's own output settings.
WIDTH = 1920
HEIGHT = 1080
#: The documented camera defaults the framing and lamp tests pin.
LENS = 28.0
KITCHEN_LENS = 35.0
AZIMUTH = 35.0
AXO_AZIMUTH = 45.0
EYE_HEIGHT = 1.6
WATTS = 60.0
SMALL_WIDTH = 800
SMALL_HEIGHT = 600

STUB_BPY = r'''
"""A stub bpy: OBJ/GLB imports, materials, cameras, lamps and a test ray."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

TRAIL = {"imports": [], "renders": [], "blend": None, "rays": []}


class Input:
    def __init__(self, value=None):
        self.default_value = value


class Node:
    def __init__(self, name, inputs):
        self.name = name
        self.inputs = {key: Input(value) for key, value in inputs.items()}


class NodeTree:
    def __init__(self):
        self.nodes = {
            "Principled BSDF": Node(
                "Principled BSDF",
                {
                    "Base Color": (0.8, 0.8, 0.8, 1.0),
                    "Roughness": 0.5,
                    "Metallic": 0.0,
                    "Alpha": 1.0,
                },
            ),
            "Background": Node("Background", {"Color": (0.5, 0.5, 0.5, 1.0), "Strength": 1.0}),
        }


class Material:
    def __init__(self, name):
        self.name = name
        self.use_nodes = False
        self.node_tree = NodeTree()


class MeshData:
    def __init__(self, name):
        self.name = name
        self.materials = []


class Matrix:
    def __init__(self):
        self.rows = [[1.0 if row == col else 0.0 for col in range(4)] for row in range(4)]

    def __matmul__(self, values):
        point = list(values)
        return tuple(
            sum(self.rows[row][col] * point[col] for col in range(3)) + self.rows[row][3]
            for row in range(3)
        )


class Object:
    def __init__(self, name, kind="MESH", data=None):
        self.name = name
        self.type = kind
        self.facet_layer = None
        self.data = data if data is not None else MeshData(name)
        self.location = [0.0, 0.0, 0.0]
        self.rotation_euler = (0.0, 0.0, 0.0)
        self.matrix_world = Matrix()
        self.bound_box = [
            (-0.5, -0.5, -0.5), (0.5, -0.5, -0.5), (0.5, 0.5, -0.5), (-0.5, 0.5, -0.5),
            (-0.5, -0.5, 0.5), (0.5, -0.5, 0.5), (0.5, 0.5, 0.5), (-0.5, 0.5, 0.5),
        ]


class Camera:
    def __init__(self, name):
        self.name = name
        self.type = "PERSP"
        self.ortho_scale = 6.0
        self.lens = 50.0
        self.clip_start = 0.1
        self.clip_end = 1000.0


class Light:
    def __init__(self, name, kind="POINT"):
        self.name = name
        self.type = kind
        self.energy = 0.0
        self.color = (1.0, 1.0, 1.0)


class WorldLighting52:
    __slots__ = ()


class World:
    def __init__(self, name):
        self.name = name
        self.use_nodes = False
        self.node_tree = NodeTree()
        if os.environ.get("STUB_WORLD_52") == "1":
            self.light_settings = WorldLighting52()
        else:
            self.light_settings = SimpleNamespace(use_ambient_occlusion=False, ao_factor=0.0)


class Image:
    def __init__(self, pixels, size=(0, 0)):
        self.pixels = pixels
        self.size = size


class DataImages:
    def load(self, filepath):
        import PIL.Image

        with PIL.Image.open(filepath) as handle:
            size = handle.size
            raw = handle.convert("RGB").tobytes()
            flat = []
            for offset in range(0, len(raw), 3):
                flat.extend(
                    (raw[offset] / 255.0, raw[offset + 1] / 255.0, raw[offset + 2] / 255.0, 1.0)
                )
        return Image(flat, size)

    def remove(self, image):
        return None


class Blocks(list):
    def get(self, name):
        for item in self:
            if item.name == name:
                return item
        return None


class Materials(Blocks):
    def new(self, name):
        material = Material(name)
        self.append(material)
        return material


class Worlds(Blocks):
    def new(self, name):
        world = World(name)
        self.append(world)
        return world


class Cameras:
    def new(self, name):
        return Camera(name)


class Lights:
    def new(self, name, kind="POINT"):
        return Light(name, kind)


class Objects(list):
    def new(self, name, data):
        if isinstance(data, Camera):
            obj = Object(name, "CAMERA", data)
        elif isinstance(data, Light):
            obj = Object(name, "LIGHT", data)
        else:
            obj = Object(name, "MESH", data)
        self.append(obj)
        return obj


class DataBlocks:
    def __init__(self):
        self.materials = Materials()
        self.worlds = Worlds()
        self.cameras = Cameras()
        self.lights = Lights()
        self.images = DataImages()
        self.objects = Objects()


class SceneObjects:
    def __init__(self, scene):
        self.scene = scene

    def link(self, obj):
        if obj not in self.scene.objects:
            self.scene.objects.append(obj)


class Collection:
    def __init__(self, scene):
        self.objects = SceneObjects(scene)


class ImageSettings:
    def __init__(self):
        self.media_type = "IMAGE"
        self.file_format = "PNG"


class FfmpegSettings:
    def __init__(self):
        self.format = ""
        self.codec = ""
        self.constant_rate_factor = ""


class RenderSettings:
    def __init__(self):
        self.resolution_x = 1920
        self.resolution_y = 1080
        self.resolution_percentage = 100
        self.filepath = ""
        self.engine = ""
        self.fps = 24
        self.use_file_extension = True
        self.image_settings = ImageSettings()
        self.ffmpeg = FfmpegSettings()


class ViewSettings:
    def __init__(self):
        self.exposure = 0.0
        self.look = "None"


class CyclesSettings:
    def __init__(self):
        self.device = "CPU"
        self.samples = 1
        self.use_denoising = False
        self.seed = 0


class EeveeSettings:
    def __init__(self):
        self.taa_render_samples = 64
        self.use_gtao = False


def _obj_layer(obj):
    if obj.facet_layer is not None:
        return obj.facet_layer
    slots = getattr(obj.data, "materials", [])
    if len(slots) and slots[0] is not None:
        return slots[0].name
    return obj.name


def _ground_ray_hit(objects, start, distance):
    spec = os.environ.get("STUB_GROUND_HIT", "")
    best = None
    for chunk in spec.split(","):
        layer, _, height = chunk.partition(":")
        layer = layer.strip()
        if not layer or not height.strip():
            continue
        try:
            hz = float(height)
        except ValueError:
            continue
        if not hz < start[2]:
            continue
        if distance is not None and (start[2] - hz) > float(distance):
            continue
        for obj in objects:
            if obj.type != "MESH":
                continue
            if _obj_layer(obj) != layer:
                continue
            if best is None or hz > best[1][2]:
                best = (True, [start[0], start[1], hz], (0.0, 0.0, 1.0), 0, obj, None)
    if best is None:
        return (False, None, None, None, None, None)
    return best


class Scene:
    def __init__(self):
        self.objects = []
        self.collection = Collection(self)
        self.render = RenderSettings()
        self.view_settings = ViewSettings()
        self.cycles = CyclesSettings()
        self.eevee = EeveeSettings()
        self.camera = None
        self.world = None
        self.frame_start = 1
        self.frame_end = 250

    def ray_cast(self, depsgraph, origin, direction, distance=None):
        start, going = list(origin), list(direction)
        TRAIL["rays"].append({"origin": start, "direction": going, "distance": distance})
        if going == [0.0, 0.0, -1.0]:
            return _ground_ray_hit(self.objects, start, distance)
        spec = os.environ.get("STUB_RAY_HIT", "")
        layer, _, gap = spec.partition(":")
        if not layer or not gap:
            return (False, None, None, None, None, None)
        for obj in self.objects:
            if obj.type != "MESH":
                continue
            if _obj_layer(obj) != layer:
                continue
            stop = [start[axis] + going[axis] * float(gap) for axis in range(3)]
            return (True, stop, (0.0, 0.0, 1.0), 0, obj, None)
        return (False, None, None, None, None, None)


class Device:
    def __init__(self, name, kind):
        self.name = name
        self.type = kind
        self.use = False


class CyclesPrefs:
    def __init__(self):
        self.compute_device_type = "NONE"
        self.devices = [Device("CPU", "CPU")]

    def get_devices(self):
        self.devices = [Device("NVIDIA GeForce RTX 4060", "OPTIX"), Device("CPU", "CPU")]


class Addon:
    def __init__(self):
        self.preferences = CyclesPrefs()


class Preferences:
    def __init__(self):
        self.addons = {"cycles": Addon()}


class ViewLayer:
    def update(self):
        return None


class Context:
    def __init__(self):
        self.scene = Scene()
        self.preferences = Preferences()
        self.active_object = None
        self.view_layer = ViewLayer()

    def evaluated_depsgraph_get(self):
        return SimpleNamespace()


class App:
    version_string = "5.2.2 LTS"


def _import_obj(filepath):
    obj_name, current, groups = Path(filepath).stem, None, []
    with open(filepath, encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "o" and len(parts) > 1:
                obj_name = parts[1]
            elif parts[0] == "usemtl" and len(parts) > 1:
                current = [obj_name, parts[1], []]
                groups.append(current)
            elif parts[0] == "v" and len(parts) >= 4:
                if current is None:
                    current = [obj_name, obj_name, []]
                    groups.append(current)
                current[2].append((float(parts[1]), float(parts[2]), float(parts[3])))
    for name, mat, verts in groups:
        same = [entry for entry in groups if entry[0] == name]
        label = name if len(same) == 1 else "%s#%s" % (name, mat)
        mesh = MeshData(label)
        material = data.materials.get(mat)
        if material is None:
            material = data.materials.new(mat)
        mesh.materials.append(material)
        obj = Object(label, "MESH", mesh)
        obj.facet_layer = mat
        if verts:
            low = [min(point[axis] for point in verts) for axis in range(3)]
            high = [max(point[axis] for point in verts) for axis in range(3)]
            obj.bound_box = [
                (x, y, z)
                for x in (low[0], high[0])
                for y in (low[1], high[1])
                for z in (low[2], high[2])
            ]
        data.objects.append(obj)
        context.scene.objects.append(obj)


def _import_gltf(filepath):
    table = json.loads(os.environ.get("STUB_GLB_LAYERS", "{}"))
    fallback = [{"object": Path(filepath).stem, "material": None, "box": [[-0.5] * 3, [0.5] * 3]}]
    for entry in table.get(Path(filepath).name, fallback):
        mesh = MeshData(entry["object"])
        if entry.get("material"):
            material = data.materials.get(entry["material"])
            if material is None:
                material = data.materials.new(entry["material"])
            mesh.materials.append(material)
        obj = Object(entry["object"], "MESH", mesh)
        obj.facet_layer = entry.get("material") or entry["object"]
        low, high = entry.get("box", [[-0.5] * 3, [0.5] * 3])
        obj.bound_box = [
            (x, y, z)
            for x in (low[0], high[0])
            for y in (low[1], high[1])
            for z in (low[2], high[2])
        ]
        data.objects.append(obj)
        context.scene.objects.append(obj)


class WmOps:
    def read_factory_settings(self, use_empty=False):
        global data
        context.scene = Scene()
        data = DataBlocks()

    def obj_import(self, filepath="", forward_axis="NEGATIVE_Z", up_axis="Y"):
        TRAIL["imports"].append(
            {"op": "obj", "filepath": filepath, "forward_axis": forward_axis, "up_axis": up_axis}
        )
        _import_obj(filepath)

    def save_as_mainfile(self, filepath=""):
        TRAIL["blend"] = filepath
        Path(filepath).write_bytes(b"stub-blend")
        _write_trail()


class ImportSceneOps:
    def gltf(self, filepath=""):
        TRAIL["imports"].append({"op": "gltf", "filepath": filepath})
        _import_gltf(filepath)


def _finish(material):
    inputs = material.node_tree.nodes["Principled BSDF"].inputs
    return {
        "base": list(inputs["Base Color"].default_value),
        "roughness": inputs["Roughness"].default_value,
        "metallic": inputs["Metallic"].default_value,
        "alpha": inputs["Alpha"].default_value,
        "blended": getattr(material, "surface_render_method", None),
    }


def _backdrop(scene):
    inputs = scene.world.node_tree.nodes["Background"].inputs
    return {
        "background": list(inputs["Color"].default_value),
        "strength": inputs["Strength"].default_value,
        "ao": getattr(scene.world.light_settings, "use_ambient_occlusion", False),
        "gtao": scene.eevee.use_gtao,
    }


class RenderOps:
    def render(self, animation=False, write_still=False):
        scene = context.scene
        camera = scene.camera
        shot = None
        if camera is not None:
            shot = {
                "name": camera.name,
                "type": camera.data.type,
                "lens": camera.data.lens,
                "ortho_scale": camera.data.ortho_scale,
                "location": list(camera.location),
                "rotation": list(camera.rotation_euler),
                "clip": [camera.data.clip_start, camera.data.clip_end],
            }
        TRAIL["renders"].append(
            {
                "resolution": [scene.render.resolution_x, scene.render.resolution_y],
                "filepath": scene.render.filepath,
                "engine": scene.render.engine,
                "camera": shot,
                "objects": [
                    (obj.name, [slot.name for slot in obj.data.materials])
                    for obj in scene.objects
                    if obj.type == "MESH"
                ],
                "materials": {
                    material.name: _finish(material) for material in data.materials
                },
                "lamps": [
                    (obj.name, obj.data.type, obj.data.energy, list(obj.data.color))
                    for obj in scene.objects
                    if obj.type == "LIGHT"
                ],
                "sun": [
                    (obj.name, obj.data.energy)
                    for obj in scene.objects
                    if obj.type == "LIGHT" and obj.data.type == "SUN"
                ],
                "world": _backdrop(scene) if scene.world is not None else None,
            }
        )
        if scene.render.filepath:
            _write_png(scene)
        _write_trail()


def _write_png(scene):
    import PIL.Image

    width, height = scene.render.resolution_x, scene.render.resolution_y
    image = PIL.Image.new("RGB", (width, height), (0, 0, 0))
    white = PIL.Image.new("RGB", (width - width // 2, height), (255, 255, 255))
    image.paste(white, (width // 2, 0))
    image.save(scene.render.filepath)


def _write_trail():
    target = os.environ.get("STUB_TRAIL", "")
    if target:
        Path(target).write_text(json.dumps(TRAIL, default=list))


class Ops:
    def __init__(self):
        self.wm = WmOps()
        self.import_scene = ImportSceneOps()
        self.render = RenderOps()


context = Context()
app = App()
data = DataBlocks()
ops = Ops()
'''


def _load_runner():
    sys.modules.pop("blender_runner", None)
    spec = importlib.util.spec_from_file_location("blender_runner", RUNNER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def runner():
    return _load_runner()


@pytest.fixture
def views_module(runner):
    return sys.modules["views"]


def _stub_bpy() -> None:
    """Load the stub once per test: ``bpy`` is imported by name in the runner."""
    sys.modules.pop("bpy", None)
    module = type(sys)("bpy")
    exec(STUB_BPY, module.__dict__)
    sys.modules["bpy"] = module


def _write_box(
    path: Path,
    layer: str = BOX["layer"],
    low: tuple[float, float, float] = BOX["low"],
    high: tuple[float, float, float] = BOX["high"],
) -> Path:
    """One Z-up box OBJ: the layer the script must dress and frame."""
    corners = [
        (low[0], low[1], low[2]),
        (high[0], low[1], low[2]),
        (high[0], high[1], low[2]),
        (low[0], high[1], low[2]),
        (low[0], low[1], high[2]),
        (high[0], low[1], high[2]),
        (high[0], high[1], high[2]),
        (low[0], high[1], high[2]),
    ]
    lines = [f"o {layer}", f"usemtl {layer}"]
    lines.extend(f"v {x:.1f} {y:.1f} {z:.1f}" for x, y, z in corners)
    lines.extend(["f 4 3 2 1", "f 5 6 7 8", "f 1 2 6 5", "f 3 4 8 7", "f 1 5 8 4", "f 2 3 7 6"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _request(tmp_path: Path, verb: str, assets: list[str] | None = None, **inputs) -> dict:
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return {
        "protocol": 1,
        "verb": verb,
        "capability": "blender.views",
        "inputs": inputs,
        "out_dir": str(out),
        "piece_dir": str(tmp_path),
        "models": {},
        "assets": [str(item) for item in assets or ()],
    }


def _call(runner, tmp_path: Path, verb: str, request: dict, monkeypatch) -> dict:
    monkeypatch.setenv("FACET_MODELS", str(tmp_path / "models" / "direct"))
    monkeypatch.setenv("STUB_TRAIL", str(tmp_path / "trail.json"))
    _stub_bpy()
    input_path = tmp_path / f"{verb}-request.json"
    result_path = tmp_path / f"{verb}-result.json"
    input_path.write_text(json.dumps(request), encoding="utf-8")
    try:
        runner.main([verb, "--input", str(input_path), "--result", str(result_path)])
    finally:
        sys.modules.pop("bpy", None)
    return json.loads(result_path.read_text(encoding="utf-8"))


def _trail(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "trail.json").read_text(encoding="utf-8"))


def _forward(rotation: list[float]) -> tuple[float, float, float]:
    """The camera forward from an XYZ euler, through explicit matrices."""
    x, y, z = (float(part) for part in rotation)
    cx, sx, cy, sy, cz, sz = (
        math.cos(x),
        math.sin(x),
        math.cos(y),
        math.sin(y),
        math.cos(z),
        math.sin(z),
    )
    rows = [
        (cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
        (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
        (-sy, cy * sx, cy * cx),
    ]
    return (-rows[0][2], -rows[1][2], -rows[2][2])


def _unit(values: list[float]) -> list[float]:
    length = math.sqrt(sum(part * part for part in values)) or 1.0
    return [part / length for part in values]


def _centre() -> list[float]:
    low, high = BOX["low"], BOX["high"]
    return [(low[axis] + high[axis]) / 2.0 for axis in range(3)]


def _radius() -> float:
    low, high = BOX["low"], BOX["high"]
    size = [high[axis] - low[axis] for axis in range(3)]
    return math.sqrt(sum(side * side for side in size)) / 2.0


def _four_views() -> list[dict]:
    return [
        {"name": "aerial", "type": "aerial"},
        {"name": "street", "type": "pedestrian"},
        {"name": "iso", "type": "axo"},
        {
            "name": "kitchen",
            "type": "camera",
            "position": [10.0, -8.0, 5.0],
            "target": [0.0, 0.0, 1.0],
            "lens": KITCHEN_LENS,
        },
    ]


def test_plan_applies_the_documented_defaults(views_module) -> None:
    """Omitted angles, heights, lenses, sizes and lists fall back as documented."""
    drawing = views_module.plan(
        {"name": "casa", "model": "casa.obj", "views": [{"name": "up", "type": "aerial"}]}
    )
    assert (drawing.width, drawing.height) == (WIDTH, HEIGHT)
    assert drawing.mode == "clay"
    assert drawing.materials == [] and drawing.lights == [] and drawing.terrain is None
    (view,) = drawing.views
    assert (view["azimuth"], view["elevation"], view["eye_height"], view["lens"]) == (
        AZIMUTH,
        AZIMUTH,
        EYE_HEIGHT,
        LENS,
    )
    axo = views_module.plan(
        {"name": "casa", "model": "casa.obj", "views": [{"name": "iso", "type": "axo"}]}
    ).views[0]
    assert axo["azimuth"] == AXO_AZIMUTH


def test_each_camera_type_renders_from_its_own_geometry(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """Aerial, pedestrian, axo and camera each aim, frame and lens as specified."""
    model = _write_box(tmp_path / "model.obj")
    request = _request(tmp_path, "run", model=model.name, name="casa", views=_four_views())
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    assert [asset["file"] for asset in result["assets"]] == [
        "casa-aerial.png",
        "casa-street.png",
        "casa-iso.png",
        "casa-kitchen.png",
        "casa.blend",
        "casa.views.json",
    ]
    trail = _trail(tmp_path)
    assert len(trail["renders"]) == len(_four_views())
    assert [shot["camera"]["name"] for shot in trail["renders"]] == [
        "FacetCamera_aerial",
        "FacetCamera_street",
        "FacetCamera_iso",
        "FacetCamera_kitchen",
    ]
    centre, radius = _centre(), _radius()
    half = min(math.atan(18.0 / 28.0), math.atan(12.0 / 28.0))
    expected_aerial = 1.1 * radius / math.sin(half)

    aerial = trail["renders"][0]["camera"]
    assert aerial["type"] == "PERSP" and aerial["lens"] == LENS
    going = [aerial["location"][axis] - centre[axis] for axis in range(3)]
    distance = math.sqrt(sum(part * part for part in going))
    assert distance == pytest.approx(expected_aerial)
    assert math.degrees(math.asin(going[2] / distance)) == pytest.approx(AZIMUTH)
    assert math.degrees(math.atan2(going[1], going[0])) == pytest.approx(AZIMUTH)

    street = trail["renders"][1]["camera"]
    assert street["lens"] == LENS
    assert street["location"][2] == pytest.approx(EYE_HEIGHT)
    flat = math.sqrt(sum((street["location"][axis] - centre[axis]) ** 2 for axis in range(2)))
    assert flat == pytest.approx(2.0 * 6.0)
    street_azimuth = math.degrees(
        math.atan2(street["location"][1] - centre[1], street["location"][0] - centre[0])
    )
    assert street_azimuth == pytest.approx(AZIMUTH)

    iso = trail["renders"][2]["camera"]
    assert iso["type"] == "ORTHO" and iso["lens"] == LENS
    assert iso["ortho_scale"] == pytest.approx(2.2 * radius * (WIDTH / HEIGHT))
    rise = [iso["location"][axis] - centre[axis] for axis in range(3)]
    span = math.sqrt(sum(part * part for part in rise))
    assert math.degrees(math.asin(rise[2] / span)) == pytest.approx(35.264)

    kitchen = trail["renders"][3]["camera"]
    assert kitchen["type"] == "PERSP" and kitchen["lens"] == KITCHEN_LENS
    assert kitchen["location"] == pytest.approx([10.0, -8.0, 5.0])
    for index, shot in enumerate(trail["renders"]):
        target = result["assets"][index]["properties"]["camera"]["target"]
        forward = _forward(shot["camera"]["rotation"])
        want = _unit([target[axis] - shot["camera"]["location"][axis] for axis in range(3)])
        assert math.dist(forward, want) == pytest.approx(0.0, abs=1e-6)


def test_axo_ortho_scale_scales_by_aspect_ratio(tmp_path: Path, runner, monkeypatch) -> None:
    """Landscape and portrait axo renders fit the short side to 2.2 radii."""
    model = _write_box(tmp_path / "model.obj")
    radius = _radius()
    for width, height in ((1280, 800), (800, 1280)):
        request = _request(
            tmp_path,
            "run",
            model=model.name,
            name="casa",
            views=[{"name": "iso", "type": "axo"}],
            width=width,
            height=height,
        )
        _call(runner, tmp_path, "run", request, monkeypatch)
        (shot,) = _trail(tmp_path)["renders"]
        assert shot["camera"]["type"] == "ORTHO"
        assert shot["camera"]["ortho_scale"] == pytest.approx(2.2 * radius * (1280.0 / 800.0))


def test_import_keeps_z_up_axes_and_frames_the_model_centre(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """The OBJ import preserves the model's Z-up coordinates; the target is its centre."""
    model = _write_box(tmp_path / "model.obj")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        views=[{"name": "aerial", "type": "aerial"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    (entry,) = _trail(tmp_path)["imports"]
    assert entry["op"] == "obj"
    assert (entry["forward_axis"], entry["up_axis"]) == ("Y", "Z")
    assert result["assets"][0]["properties"]["camera"]["target"] == pytest.approx(_centre())


def test_clay_is_grey_with_sun_and_occlusion_and_ignores_materials(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """Clay dresses every object light grey under a sun, and colour entries wait."""
    model = _write_box(tmp_path / "model.obj")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        materials=[{"layer": "A-MUROS", "colour": "#ff0000", "kind": "metal"}],
        views=[{"name": "aerial", "type": "aerial"}],
    )
    _call(runner, tmp_path, "run", request, monkeypatch)
    (shot,) = _trail(tmp_path)["renders"]
    assert shot["objects"] == [["A-MUROS", ["FacetClay"]]]
    clay = shot["materials"]["FacetClay"]
    assert clay["base"] == pytest.approx([0.8, 0.8, 0.8, 1.0])
    assert (clay["roughness"], clay["metallic"], clay["blended"]) == (0.9, 0.0, None)
    assert "Facet_A-MUROS" not in shot["materials"]
    assert shot["sun"] == [["FacetSun", 3.0]]
    assert shot["world"] is not None
    assert shot["world"]["ao"] is True or shot["world"]["gtao"] is True


def test_colour_dresses_each_layer_by_kind_with_a_grey_fallback(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """Matte, glass and metal read from their entries; an undressed layer is mid grey."""
    _write_box(tmp_path / "model.obj")
    second = tmp_path / "second.obj"
    _write_box(second, layer="A-TECHO")
    model = tmp_path / "model.obj"
    both = tmp_path / "both.obj"
    both.write_text(
        model.read_text(encoding="utf-8") + second.read_text(encoding="utf-8"), encoding="utf-8"
    )
    request = _request(
        tmp_path,
        "run",
        model=both.name,
        name="casa",
        mode="colour",
        materials=[
            {"layer": "A-MUROS", "colour": "#ff0000", "kind": "matte"},
            {"layer": "A-TECHO", "colour": "#00ff00", "kind": "glass"},
        ],
        views=[{"name": "aerial", "type": "aerial"}],
    )
    _call(runner, tmp_path, "run", request, monkeypatch)
    (shot,) = _trail(tmp_path)["renders"]
    dressed = dict(shot["objects"])
    assert dressed == {"A-MUROS": ["Facet_A-MUROS"], "A-TECHO": ["Facet_A-TECHO"]}
    matte = shot["materials"]["Facet_A-MUROS"]
    assert matte["base"] == pytest.approx([1.0, 0.0, 0.0, 1.0])
    assert (matte["roughness"], matte["metallic"]) == (0.8, 0.0)
    glass = shot["materials"]["Facet_A-TECHO"]
    assert glass["alpha"] == pytest.approx(0.35)
    assert glass["blended"] == "BLENDED"
    request["inputs"]["materials"] = [request["inputs"]["materials"][0]]
    _call(runner, tmp_path, "run", request, monkeypatch)
    (rerun,) = _trail(tmp_path)["renders"]
    assert dict(rerun["objects"])["A-TECHO"] == ["FacetMidGrey"]
    assert rerun["materials"]["FacetMidGrey"]["base"] == pytest.approx([0.5, 0.5, 0.5, 1.0])


def test_metal_reads_as_metal_and_lamps_light_both_modes(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """Metal is fully metallic; the piece's point lamps stand in clay and colour."""
    model = _write_box(tmp_path / "model.obj")
    gizmo = tmp_path / "gizmo.glb"
    gizmo.write_bytes(b"stub-glb")
    monkeypatch.setenv(
        "STUB_GLB_LAYERS",
        json.dumps(
            {
                "gizmo.glb": [
                    {
                        "object": "Gizmo",
                        "material": "Vidrio",
                        "box": [[4.0, 4.0, 0.0], [5.0, 5.0, 1.0]],
                    }
                ]
            }
        ),
    )
    lamps = [{"position": [2.0, 3.0, 4.0], "watts": WATTS, "colour": "#ffeecc"}]
    for mode in ("clay", "colour"):
        request = _request(
            tmp_path,
            "run",
            model=model.name,
            name=f"casa-{mode}",
            mode=mode,
            extra=[{"model": gizmo.name}],
            materials=[{"layer": "A-MUROS", "colour": "#888899", "kind": "metal"}],
            lights=lamps,
            views=[{"name": "aerial", "type": "aerial"}],
        )
        _call(runner, tmp_path, "run", request, monkeypatch)
        (shot,) = _trail(tmp_path)["renders"]
        seen = {name: (kind, watts, colour) for name, kind, watts, colour in shot["lamps"]}
        assert seen["FacetLamp0"][0] == "POINT"
        assert seen["FacetLamp0"][1] == WATTS
        assert seen["FacetLamp0"][2] == pytest.approx([1.0, 0xEE / 255.0, 0xCC / 255.0])
        if mode == "clay":
            assert dict(shot["objects"])["Gizmo"] == ["FacetClay"]
        else:
            metal = shot["materials"]["Facet_A-MUROS"]
            assert (metal["metallic"], metal["roughness"]) == (1.0, 0.3)
            assert dict(shot["objects"])["Gizmo"] == ["FacetMidGrey"]
    imports = [entry["op"] for entry in _trail(tmp_path)["imports"]]
    assert "gltf" in imports


def test_terrain_is_darker_and_does_not_move_the_frame(tmp_path: Path, runner, monkeypatch) -> None:
    """The ground renders darker clay; the framing still answers to the model."""
    model = _write_box(tmp_path / "model.obj")
    ground = _write_box(
        tmp_path / "ground.obj",
        layer="TERRENO",
        low=(-50.0, -50.0, -0.5),
        high=(50.0, 50.0, 0.0),
    )
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        terrain=ground.name,
        name="casa",
        views=[{"name": "aerial", "type": "aerial"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    (shot,) = _trail(tmp_path)["renders"]
    dressed = dict(shot["objects"])
    assert dressed["TERRENO"] == ["FacetClayGround"]
    assert shot["materials"]["FacetClayGround"]["base"] == pytest.approx([0.45, 0.45, 0.45, 1.0])
    assert result["assets"][0]["properties"]["camera"]["target"] == pytest.approx(_centre())


def test_extra_models_are_included_in_camera_framing(tmp_path: Path, runner, monkeypatch) -> None:
    """Rendered extras extend the framed subject while terrain stays excluded."""
    model = _write_box(tmp_path / "model.obj")
    extra = tmp_path / "extra.glb"
    extra.write_bytes(b"stub-glb")
    monkeypatch.setenv(
        "STUB_GLB_LAYERS",
        json.dumps({"extra.glb": [{"object": "Extra", "box": [[8, 8, 0], [10, 10, 2]]}]}),
    )
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        extra=[{"model": extra.name}],
        name="casa",
        views=[{"name": "aerial", "type": "aerial"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    target = result["assets"][0]["properties"]["camera"]["target"]
    assert target == pytest.approx([3.5, 3.75, 1.5])


def test_obstruction_warning_names_the_layer_but_still_renders(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """A wall before the target warns with its layer and distance; the PNG lands."""
    model = _write_box(tmp_path / "model.obj")
    ground = _write_box(
        tmp_path / "ground.obj",
        layer="TERRENO",
        low=(-50.0, -50.0, -0.5),
        high=(50.0, 50.0, 0.0),
    )
    monkeypatch.setenv("STUB_RAY_HIT", "TERRENO:0.8")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        terrain=ground.name,
        name="casa",
        views=[{"name": "street", "type": "pedestrian"}, {"name": "aerial", "type": "aerial"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    images = [asset for asset in result["assets"] if asset["kind"] == "image"]
    warnings = [asset["properties"]["warnings"] for asset in images]
    assert warnings[0] == ['view "street": layer TERRENO is 0.8 m in front of the camera']
    assert warnings[1] == []
    trail = _trail(tmp_path)
    # 1 downward _ground_z ray for the terrain + 1 _obstruction ray.
    expected_rays = 2
    assert len(trail["rays"]) == expected_rays
    out = tmp_path / "out"
    assert (out / "casa-street.png").is_file()
    receipt = json.loads((out / "casa.views.json").read_text(encoding="utf-8"))
    assert receipt["views"][0]["warnings"] == warnings[0]
    assert receipt["views"][1]["warnings"] == []
    assert receipt["warnings"] == warnings[0]
    assert result["assets"][-1]["properties"]["warnings"] == warnings[0]


def test_subject_model_hit_emits_no_obstruction_warning(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """A ray ending on the subject model itself warns about nothing."""
    model = _write_box(tmp_path / "model.obj")
    monkeypatch.setenv("STUB_RAY_HIT", "A-MUROS:11.6")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        views=[{"name": "peatonal", "type": "pedestrian"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    assert len(_trail(tmp_path)["rays"]) == 1
    images = [asset for asset in result["assets"] if asset["kind"] == "image"]
    assert images[0]["properties"]["warnings"] == []
    out = tmp_path / "out"
    receipt = json.loads((out / "casa.views.json").read_text(encoding="utf-8"))
    assert receipt["views"][0]["warnings"] == []
    assert receipt["warnings"] == []
    assert result["assets"][-1]["properties"]["warnings"] == []


def test_pedestrian_elevates_over_sloped_terrain(tmp_path: Path, runner, monkeypatch) -> None:
    """The pedestrian eye stands on the terrain height, not at absolute z."""
    model = _write_box(tmp_path / "model.obj")
    ground = _write_box(
        tmp_path / "ground.obj",
        layer="TERRENO",
        low=(-50.0, -50.0, 0.0),
        high=(50.0, 50.0, 4.0),
    )
    monkeypatch.setenv("STUB_GROUND_HIT", "TERRENO:2.0")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        terrain=ground.name,
        name="casa",
        views=[{"name": "street", "type": "pedestrian"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    camera = result["assets"][0]["properties"]["camera"]
    assert camera["position"][2] == pytest.approx(2.0 + EYE_HEIGHT)
    assert camera["target"] == pytest.approx(_centre())
    trail = _trail(tmp_path)
    assert trail["rays"][0]["direction"] == [0.0, 0.0, -1.0]
    assert trail["rays"][0]["origin"][2] == pytest.approx(104.0)


def test_pedestrian_steps_past_non_ground_hit(tmp_path: Path, runner, monkeypatch) -> None:
    """A wall above the terrain does not stop the downward ground ray."""
    model = _write_box(tmp_path / "model.obj")
    ground = _write_box(
        tmp_path / "ground.obj",
        layer="TERRENO",
        low=(-50.0, -50.0, 0.0),
        high=(50.0, 50.0, 4.0),
    )
    monkeypatch.setenv("STUB_GROUND_HIT", "A-MUROS:3.5,TERRENO:2.0")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        terrain=ground.name,
        name="casa",
        views=[{"name": "street", "type": "pedestrian"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    camera = result["assets"][0]["properties"]["camera"]
    assert camera["position"][2] == pytest.approx(2.0 + EYE_HEIGHT)
    assert _trail(tmp_path)["rays"][1]["origin"][2] == pytest.approx(3.49)


def test_pedestrian_falls_back_to_zero_when_ground_ray_misses(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """With a terrain mesh present, a ground ray miss falls back to z = 0."""
    model = _write_box(tmp_path / "model.obj")
    ground = _write_box(
        tmp_path / "ground.obj",
        layer="TERRENO",
        low=(-50.0, -50.0, 0.0),
        high=(50.0, 50.0, 4.0),
    )
    monkeypatch.delenv("STUB_GROUND_HIT", raising=False)
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        terrain=ground.name,
        name="casa",
        views=[{"name": "street", "type": "pedestrian"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    camera = result["assets"][0]["properties"]["camera"]
    assert camera["position"][2] == pytest.approx(EYE_HEIGHT)
    assert _trail(tmp_path)["rays"][0]["direction"] == [0.0, 0.0, -1.0]


def test_pedestrian_without_terrain(tmp_path: Path, runner, monkeypatch) -> None:
    """With no terrain mesh the pedestrian eye stays at absolute eye height."""
    model = _write_box(tmp_path / "model.obj")
    monkeypatch.setenv("STUB_GROUND_HIT", "TERRENO:2.0")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        views=[{"name": "street", "type": "pedestrian"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    camera = result["assets"][0]["properties"]["camera"]
    assert camera["position"][2] == pytest.approx(EYE_HEIGHT)
    assert len(_trail(tmp_path)["rays"]) == 1


def test_outputs_cover_every_view_plus_blend_and_receipt(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """Each view writes its PNG; the last scene is saved and the receipt lists all."""
    model = _write_box(tmp_path / "model.obj")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        views=_four_views(),
        width=SMALL_WIDTH,
        height=SMALL_HEIGHT,
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    out = tmp_path / "out"
    for view in ("aerial", "street", "iso", "kitchen"):
        path = out / f"casa-{view}.png"
        assert path.is_file()
        with PIL.Image.open(path) as handle:
            assert handle.size == (SMALL_WIDTH, SMALL_HEIGHT)
    assert (out / "casa.blend").is_file()
    assert _trail(tmp_path)["blend"] == str(out / "casa.blend")
    receipt = json.loads((out / "casa.views.json").read_text(encoding="utf-8"))
    assert receipt["name"] == "casa" and receipt["mode"] == "clay"
    assert [entry["name"] for entry in receipt["views"]] == ["aerial", "street", "iso", "kitchen"]
    images = [asset for asset in result["assets"] if asset["kind"] == "image"]
    for entry, asset in zip(receipt["views"], images, strict=True):
        camera = asset["properties"]["camera"]
        assert entry["position"] == pytest.approx(camera["position"])
        assert entry["target"] == pytest.approx(camera["target"])
        assert entry["lens"] == camera["lens"] == pytest.approx(entry["lens"])
        assert entry["file"] == asset["file"]
        assert (entry["width"], entry["height"]) == (SMALL_WIDTH, SMALL_HEIGHT)
        assert asset["properties"]["width"] == SMALL_WIDTH
    view_names = ["aerial", "street", "iso", "kitchen"]
    blend, recorded = result["assets"][-2], result["assets"][-1]
    assert blend["file"] == "casa.blend" and blend["kind"] == "cad"
    assert blend["mime"] == "application/x-blender" and blend["name"] == "casa"
    assert blend["properties"]["views"] == view_names
    assert blend["properties"]["mode"] == "clay" and blend["properties"]["script_sha256"]
    assert blend["seed"] == 0 and blend["inputs"] == [model.name]
    assert blend["params"]["name"] == "casa"
    assert recorded["file"] == "casa.views.json" and recorded["kind"] == "text"
    assert recorded["mime"] == "application/json" and recorded["name"] == "casa"
    assert recorded["properties"]["views"] == view_names
    assert recorded["properties"]["warnings"] == receipt["warnings"]
    assert recorded["properties"]["mode"] == "clay" and recorded["properties"]["script_sha256"]
    assert recorded["seed"] == 0 and recorded["inputs"] == [model.name]
    assert recorded["params"]["name"] == "casa"
    assert result["tool"]["name"] == "blender"
    assert result["assets"][0]["properties"]["script_sha256"]
    assert result["assets"][0]["inputs"] == [model.name]


def test_verify_passes_then_catches_size_and_missing_view(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """The PNG headers and the receipt's view list are each measured, then broken."""
    model = _write_box(tmp_path / "model.obj")
    run_request = _request(
        tmp_path, "run", model=model.name, name="casa", views=_four_views(), width=320, height=200
    )
    run_result = _call(runner, tmp_path, "run", run_request, monkeypatch)
    assets = [str(tmp_path / "out" / asset["file"]) for asset in run_result["assets"]]
    verify_request = _request(
        tmp_path,
        "verify",
        assets,
        model=model.name,
        name="casa",
        views=_four_views(),
        width=320,
        height=200,
    )
    done = _call(runner, tmp_path, "verify", verify_request, monkeypatch)
    assert all(entry["passed"] for entry in done["assets"])
    assert len(done["assets"]) == len(_four_views()) + 2
    assert [entry["verifier"] for entry in done["assets"]] == ["png"] * 4 + [
        "blend",
        "views-json",
    ]
    png_only = _request(
        tmp_path,
        "verify",
        assets[:4],
        model=model.name,
        name="casa",
        views=_four_views(),
        width=320,
        height=200,
    )
    fallback = _call(runner, tmp_path, "verify", png_only, monkeypatch)
    assert [entry["verifier"] for entry in fallback["assets"]] == ["png"] * 4 + ["views-json"]
    assert all(entry["passed"] for entry in fallback["assets"])

    blend_path = tmp_path / "out" / "casa.blend"
    blend_path.write_bytes(b"")
    empty = _call(runner, tmp_path, "verify", verify_request, monkeypatch)
    assert empty["assets"][4]["passed"] is False
    assert empty["assets"][4]["verifier"] == "blend"
    blend_path.unlink()
    gone_blend = _call(runner, tmp_path, "verify", verify_request, monkeypatch)
    assert gone_blend["assets"][4]["passed"] is False
    blend_path.write_bytes(b"stub-blend")

    small = PIL.Image.new("RGB", (64, 64), (0, 0, 0))
    small.save(assets[0])
    broken = _call(runner, tmp_path, "verify", verify_request, monkeypatch)
    assert broken["assets"][0]["passed"] is False
    assert broken["assets"][1]["passed"] is True

    receipt_path = tmp_path / "out" / "casa.views.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["views"] = receipt["views"][:-1]
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    missing = _call(runner, tmp_path, "verify", verify_request, monkeypatch)
    assert missing["assets"][-1]["passed"] is False
    assert "kitchen" in missing["assets"][-1]["metrics"]["error"]

    receipt_path.unlink()
    gone = _call(runner, tmp_path, "verify", verify_request, monkeypatch)
    assert gone["assets"][-1]["passed"] is False


def test_preview_writes_the_image_kind_beside_each_view(
    tmp_path: Path, runner, monkeypatch
) -> None:
    """Each PNG gets an image preview carrying the view's name and size."""
    model = _write_box(tmp_path / "model.obj")
    run_request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        views=[{"name": "aerial", "type": "aerial"}],
        width=320,
        height=200,
    )
    run_result = _call(runner, tmp_path, "run", run_request, monkeypatch)
    assets = [str(tmp_path / "out" / asset["file"]) for asset in run_result["assets"]]
    preview_request = _request(
        tmp_path,
        "preview",
        assets,
        model=model.name,
        name="casa",
        views=[{"name": "aerial", "type": "aerial"}],
        width=320,
        height=200,
    )
    done = _call(runner, tmp_path, "preview", preview_request, monkeypatch)
    assert done["assets"] == [
        {"file": "casa-aerial.png", "preview": "casa-aerial.png.preview.json", "images": []},
        {"file": "casa.blend", "preview": "casa.blend.preview.json", "images": []},
        {
            "file": "casa.views.json",
            "preview": "casa.views.json.preview.json",
            "images": [],
        },
    ]
    previews = {
        entry["file"]: json.loads((tmp_path / "out" / entry["preview"]).read_text(encoding="utf-8"))
        for entry in done["assets"]
    }
    assert {name: item["kind"] for name, item in previews.items()} == {
        "casa-aerial.png": "image",
        "casa.blend": "cad",
        "casa.views.json": "text",
    }
    preview = previews["casa-aerial.png"]
    assert preview["kind"] == "image" and preview["seed"] == 0
    assert preview["name"] == "casa-aerial"
    assert (preview["width"], preview["height"]) == (320, 200)

    cad_schema = json.loads((ROOT / "schemas" / "preview" / "cad.schema.json").read_text())
    cad_preview = previews["casa.blend"]
    assert set(cad_schema["required"]) <= set(cad_preview)
    assert set(cad_preview) <= set(cad_schema["properties"])
    assert "casa.blend" in cad_preview["summary"] and "clay" in cad_preview["summary"]
    assert cad_preview["views"] == [{"file": "casa-aerial.png", "label": "aerial"}]

    generic_schema = json.loads((ROOT / "schemas" / "preview" / "generic.schema.json").read_text())
    text_preview = previews["casa.views.json"]
    assert set(generic_schema["required"]) <= set(text_preview)
    assert set(text_preview) <= set(generic_schema["properties"])
    assert "casa.views.json" in text_preview["summary"] and "1 views" in text_preview["summary"]
    assert text_preview["fields"] == {"mode": "clay", "count": 1, "views": "aerial"}


@pytest.mark.parametrize(
    "inputs",
    [
        {"model": "gone.obj", "name": "casa", "views": [{"name": "up", "type": "aerial"}]},
        {"model": "casa.stl", "name": "casa", "views": [{"name": "up", "type": "aerial"}]},
        {"name": "casa", "views": [{"name": "up", "type": "aerial"}]},
        {"model": "casa.obj", "name": "casa", "views": []},
        {"model": "casa.obj", "name": "casa", "views": [{"name": "up", "type": "orbit"}]},
        {
            "model": "casa.obj",
            "name": "casa",
            "views": [{"name": "up", "type": "aerial"}, {"name": "up", "type": "axo"}],
        },
        {
            "model": "casa.obj",
            "name": "casa",
            "views": [{"name": "frente", "type": "camera", "position": [1.0, 2.0, 3.0]}],
        },
        {
            "model": "casa.obj",
            "name": "casa",
            "views": [{"name": "frente", "type": "camera", "target": [0.0, 0.0, 1.0]}],
        },
    ],
)
def test_refusals_are_invalid_input(tmp_path: Path, runner, monkeypatch, inputs: dict) -> None:
    """Missing and foreign models, nameless pieces and bad cameras fail before rendering."""
    if inputs.get("model") == "casa.obj":
        _write_box(tmp_path / "casa.obj")
    if inputs.get("model") == "casa.stl":
        (tmp_path / "casa.stl").write_bytes(b"stub-stl")
    request = _request(tmp_path, "run", **inputs)
    with pytest.raises(ValueError):
        _call(runner, tmp_path, "run", request, monkeypatch)


def test_an_unreadable_model_is_refused(tmp_path: Path, runner, monkeypatch) -> None:
    """A model the process cannot open is invalid input, like a missing one."""
    if os.geteuid() == 0:
        pytest.skip("root reads through file modes")
    model = _write_box(tmp_path / "casa.obj")
    model.chmod(0o000)
    try:
        request = _request(
            tmp_path, "run", model=model.name, name="casa", views=[{"name": "up", "type": "aerial"}]
        )
        with pytest.raises(ValueError, match="cannot be read"):
            _call(runner, tmp_path, "run", request, monkeypatch)
    finally:
        model.chmod(0o644)


def test_an_unknown_material_layer_warns_only(tmp_path: Path, runner, monkeypatch) -> None:
    """A materials entry no object carries lands in the receipt and still renders."""
    model = _write_box(tmp_path / "model.obj")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        mode="colour",
        materials=[{"layer": "A-FANTASMA", "colour": "#123456", "kind": "matte"}],
        views=[{"name": "aerial", "type": "aerial"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    assert result["assets"][0]["file"] == "casa-aerial.png"
    receipt = json.loads((tmp_path / "out" / "casa.views.json").read_text(encoding="utf-8"))
    assert receipt["warnings"] == ["materials: layer 'A-FANTASMA' matches no object in the model"]
    assert receipt["views"][0]["warnings"] == []


def test_doctor_reports_bpy(tmp_path: Path, runner, monkeypatch) -> None:
    """The host check names the running Blender, like the scripted capabilities."""
    done = _call(runner, tmp_path, "doctor", _request(tmp_path, "doctor"), monkeypatch)
    assert done["checks"] == [
        {"name": "bpy", "ok": True, "detail": "bpy 5.2.2 LTS imports", "fix": ""}
    ]


def test_the_views_example_validates_and_shows_two_layers() -> None:
    """The shipped piece stays inside the manifest over a Z-up model with layers."""
    data = tomllib.loads((EXAMPLE / "views.toml").read_text(encoding="utf-8"))
    inputs = data["inputs"]
    declared = MANIFEST["capabilities"]["views"]["inputs"]
    assert set(inputs) <= set(declared)
    required = {key for key, field in declared.items() if field.get("required")}
    assert required <= set(inputs)
    assert data["capability"] == "blender.views"
    assert [(view["name"], view["type"]) for view in inputs["views"]] == [
        ("aerial", "aerial"),
        ("street", "pedestrian"),
    ]
    layers, objects, heights = set(), set(), []
    for line in (EXAMPLE / "model.obj").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "o":
            objects.add(parts[1])
        elif parts[0] == "usemtl":
            layers.add(parts[1])
        elif parts[0] == "v":
            heights.append(float(parts[3]))
    assert objects == layers == {"A-PISO", "A-MUROS", "A-TECHO"}
    assert min(heights) >= 0.0 and max(heights) == pytest.approx(3.0)


def test_clay_succeeds_without_world_light_settings_ao(tmp_path: Path, runner, monkeypatch) -> None:
    """Blender 5.2 removed WorldLighting AO knobs; clay still renders cleanly."""
    monkeypatch.setenv("STUB_WORLD_52", "1")
    model = _write_box(tmp_path / "model.obj")
    request = _request(
        tmp_path,
        "run",
        model=model.name,
        name="casa",
        mode="clay",
        views=[{"name": "aerial", "type": "aerial"}],
    )
    result = _call(runner, tmp_path, "run", request, monkeypatch)
    assert result["assets"][0]["file"] == "casa-aerial.png"
    assert (tmp_path / "out" / "casa-aerial.png").is_file()
    (shot,) = _trail(tmp_path)["renders"]
    assert shot["world"]["ao"] is False
    assert shot["world"]["gtao"] is True
