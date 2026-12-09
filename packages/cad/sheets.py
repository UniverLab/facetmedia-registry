"""Plan-sheet generation, verification and preview for ``cad.sheets``.

Turns one layered DXF into a multi-page PDF and one 150 dpi PNG per sheet:
each sheet selects a layer state from ``archdraw.PLAN_STATES`` or an explicit
layer list, switches every other layer off before framing and rendering, enforces
the asked scale (or fits inside the standard series when ``fit = true``), greys
only ``dim-layers``, and draws a clean Latin-font title block at the bottom.
"""

from __future__ import annotations

import importlib
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: ISO 216 paper sizes in millimetres as (short_side, long_side).
PAPER_MM: dict[str, tuple[float, float]] = {
    "A0": (841.0, 1189.0),
    "A1": (594.0, 841.0),
    "A2": (420.0, 594.0),
    "A3": (297.0, 420.0),
    "A4": (210.0, 297.0),
}
#: DXF $INSUNITS codes accepted by cad.sheets -> millimetres per drawing unit.
INSUNITS_MM: dict[int, float] = {
    1: 25.4,
    2: 304.8,
    4: 1.0,
    5: 10.0,
    6: 1000.0,
}
INSUNITS_NAMES: dict[int, str] = {
    1: "in",
    2: "ft",
    4: "mm",
    5: "cm",
    6: "m",
}
#: Standard architectural/engineering scale denominators, largest scale first.
FIT_SERIES: tuple[int, ...] = (
    1,
    2,
    5,
    10,
    20,
    25,
    50,
    75,
    100,
    125,
    150,
    200,
    250,
    500,
    1000,
    2000,
)
MARGIN_MM = 10.0
TITLE_STRIP_MM = 20.0
MM_PER_INCH = 25.4
POINTS_PER_INCH = 72.0
SHEET_DPI = 150
DIM_GREY = "#808080"
MONO_BLACK = "#000000"
VALID_COLORS = ("mono", "grey", "colour")
PDF_SIZE_TOL_MM = 0.5
PNG_SIZE_TOL_PX = 2
FIT_EPS = 1e-6
WINDOW_COORDS = 4
MIN_SHEETS = 1
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SHEET_PNG_RE = re.compile(r"-(\d+)\.png\Z")


@dataclass(frozen=True)
class EntityBox:
    """Bounding box of one visible DXF entity, with its layer and handle."""

    layer: str
    handle: str
    xmin: float
    ymin: float
    xmax: float
    ymax: float


@dataclass(frozen=True)
class _ScaleContext:
    """Sheet layout and units context for scale selection and overflow messages."""

    index: int
    title: str
    paper: str
    printable_w_mm: float
    printable_h_mm: float
    mm_per_unit: float


@dataclass(frozen=True)
class SheetSpec:
    """Validated parameters and resolved scale/framing for one sheet."""

    index: int
    title: str
    code: str | None
    paper: str
    orientation: str
    paper_w_mm: float
    paper_h_mm: float
    printable_w_mm: float
    printable_h_mm: float
    layers: list[str]
    dim_layers: set[str]
    asked_scale: int
    used_scale: int
    frame: tuple[float, float, float, float]
    color: str = "mono"


def _archdraw() -> Any:
    """Import archdraw from facet_lib when pulled, or repo lib/ in tests."""
    try:
        return importlib.import_module("facet_lib.archdraw")
    except ImportError:
        lib_dir = Path(__file__).resolve().parents[2] / "lib"
        if str(lib_dir) not in sys.path:
            sys.path.insert(0, str(lib_dir))
        return importlib.import_module("archdraw")


def paper_dimensions_mm(paper: str, orientation: str) -> tuple[float, float]:
    """Return ``(width_mm, height_mm)`` for an ISO paper size and orientation."""
    if paper not in PAPER_MM:
        raise ValueError(f"unknown paper size: {paper!r}")
    short_mm, long_mm = PAPER_MM[paper]
    if orientation == "landscape":
        return long_mm, short_mm
    if orientation == "portrait":
        return short_mm, long_mm
    raise ValueError(f"unknown orientation: {orientation!r}")


def printable_dimensions_mm(paper: str, orientation: str) -> tuple[float, float]:
    """Return ``(printable_w_mm, printable_h_mm)`` inside 10 mm margins and 20 mm title strip."""
    w_mm, h_mm = paper_dimensions_mm(paper, orientation)
    return w_mm - 2.0 * MARGIN_MM, h_mm - 2.0 * MARGIN_MM - TITLE_STRIP_MM


def drawing_mm_per_unit(doc: Any) -> float:
    """Return millimetres per drawing unit from ``$INSUNITS`` or refuse unknown units."""
    raw = doc.header.get("$INSUNITS", 0)
    insunits = int(raw) if raw is not None else 0
    if insunits not in INSUNITS_MM:
        raise ValueError(
            f"unknown DXF $INSUNITS ({insunits}): expected one of {sorted(INSUNITS_MM)}"
        )
    return INSUNITS_MM[insunits]


def resolve_layers(sheet: Mapping[str, Any], plan_states: Mapping[str, Sequence[str]]) -> list[str]:
    """Resolve the visible layer list from ``state`` XOR ``layers``."""
    state = sheet.get("state")
    layers = sheet.get("layers")
    has_state = state is not None
    has_layers = layers is not None
    if has_state == has_layers:
        raise ValueError("each sheet must specify exactly one of 'state' or 'layers'")
    if has_state:
        key = str(state)
        if key not in plan_states:
            raise ValueError(f"unknown plan state: {key!r}")
        return list(plan_states[key])
    if not isinstance(layers, Sequence) or isinstance(layers, str) or not layers:
        raise ValueError("sheet 'layers' must be a non-empty list of layer names")
    return [str(name) for name in layers]


def apply_layer_visibility(doc: Any, visible_layers: Sequence[str]) -> set[str]:
    """Turn on ``visible_layers`` and switch every other layer off in ``doc``."""
    wanted = {name.casefold() for name in visible_layers}
    for layer in doc.layers:
        if layer.dxf.name.casefold() in wanted:
            layer.on()
        else:
            layer.off()
    return wanted


def _parse_window(raw: Any) -> tuple[float, float, float, float] | None:
    """Validate optional ``[x0, y0, x1, y1]`` framing window."""
    if raw is None:
        return None
    if not isinstance(raw, Sequence) or isinstance(raw, str) or len(raw) != WINDOW_COORDS:
        raise ValueError("window must be [x0, y0, x1, y1]")
    x0, y0, x1, y1 = (float(value) for value in raw)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"window must have x1 > x0 and y1 > y0, got {[x0, y0, x1, y1]}")
    return (x0, y0, x1, y1)


def _entity_boxes(doc: Any, active_layers: set[str]) -> list[EntityBox]:
    """Compute per-entity bounding boxes for entities on ``active_layers`` only."""
    bbox = importlib.import_module("ezdxf.bbox")
    cache = bbox.Cache()
    boxes: list[EntityBox] = []
    for entity in doc.modelspace():
        layer = str(entity.dxf.get("layer", "0"))
        if layer.casefold() not in active_layers:
            continue
        ext = bbox.extents([entity], cache=cache)
        if not ext.has_data:
            continue
        boxes.append(
            EntityBox(
                layer=layer,
                handle=str(entity.dxf.get("handle", "")),
                xmin=float(ext.extmin.x),
                ymin=float(ext.extmin.y),
                xmax=float(ext.extmax.x),
                ymax=float(ext.extmax.y),
            )
        )
    return boxes


def _combined_box(boxes: Sequence[EntityBox]) -> tuple[float, float, float, float]:
    """Return ``(xmin, ymin, xmax, ymax)`` over ``boxes``."""
    return (
        min(box.xmin for box in boxes),
        min(box.ymin for box in boxes),
        max(box.xmax for box in boxes),
        max(box.ymax for box in boxes),
    )


def _second_extrema(boxes: Sequence[EntityBox]) -> tuple[float, float, float, float]:
    """Return second-tightest ``(xmin, ymin, xmax, ymax)`` across ``boxes``."""
    xs_min = sorted(box.xmin for box in boxes)
    ys_min = sorted(box.ymin for box in boxes)
    xs_max = sorted((box.xmax for box in boxes), reverse=True)
    ys_max = sorted((box.ymax for box in boxes), reverse=True)
    return xs_min[1], ys_min[1], xs_max[1], ys_max[1]


def _box_without(
    box: EntityBox,
    total: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    """Return bounding box of all entities except ``box``."""
    xmin, ymin, xmax, ymax = total
    s_xmin, s_ymin, s_xmax, s_ymax = second
    return (
        s_xmin if box.xmin == xmin else xmin,
        s_ymin if box.ymin == ymin else ymin,
        s_xmax if box.xmax == xmax else xmax,
        s_ymax if box.ymax == ymax else ymax,
    )


def _most_extending_entity(
    boxes: Sequence[EntityBox],
    printable_w_units: float,
    printable_h_units: float,
    frame: tuple[float, float, float, float],
) -> tuple[str, str]:
    """Return ``(layer, handle)`` of the entity extending the frame the most."""
    if not boxes:
        return ("window", "none")
    if len(boxes) == 1:
        return (boxes[0].layer, boxes[0].handle)
    total = _combined_box(boxes)
    second = _second_extrema(boxes)
    total_w = total[2] - total[0]
    total_h = total[3] - total[1]
    base_over = max(0.0, total_w / printable_w_units - 1.0) + max(
        0.0, total_h / printable_h_units - 1.0
    )
    frame_w = frame[2] - frame[0]
    frame_h = frame[3] - frame[1]

    def score(item: EntityBox) -> tuple[float, float]:
        x0, y0, x1, y1 = _box_without(item, total, second)
        wo_over = max(0.0, (x1 - x0) / printable_w_units - 1.0) + max(
            0.0, (y1 - y0) / printable_h_units - 1.0
        )
        own_x = (item.xmax - item.xmin) / printable_w_units if frame_w > printable_w_units else 0.0
        own_y = (item.ymax - item.ymin) / printable_h_units if frame_h > printable_h_units else 0.0
        return (base_over - wo_over, own_x + own_y)

    worst = max(boxes, key=score)
    return (worst.layer, worst.handle)


def _fits_at_scale(
    frame: tuple[float, float, float, float],
    mm_per_unit: float,
    scale: int,
    printable_w_mm: float,
    printable_h_mm: float,
) -> bool:
    """Whether ``frame`` fits inside the printable area at ``1:scale``."""
    need_w = (frame[2] - frame[0]) * mm_per_unit / scale
    need_h = (frame[3] - frame[1]) * mm_per_unit / scale
    return need_w <= printable_w_mm + FIT_EPS and need_h <= printable_h_mm + FIT_EPS


def _select_scale(
    ctx: _ScaleContext,
    asked_scale: int,
    fit: bool,
    frame: tuple[float, float, float, float],
    boxes: Sequence[EntityBox],
) -> int:
    """Validate ``asked_scale`` or pick the largest fitting scale when ``fit = true``."""
    if _fits_at_scale(frame, ctx.mm_per_unit, asked_scale, ctx.printable_w_mm, ctx.printable_h_mm):
        return asked_scale
    largest_fit = next(
        (
            candidate
            for candidate in FIT_SERIES
            if _fits_at_scale(
                frame, ctx.mm_per_unit, candidate, ctx.printable_w_mm, ctx.printable_h_mm
            )
        ),
        None,
    )
    if fit and largest_fit is not None:
        return largest_fit
    need_w_mm = (frame[2] - frame[0]) * ctx.mm_per_unit / asked_scale
    need_h_mm = (frame[3] - frame[1]) * ctx.mm_per_unit / asked_scale
    layer, handle = _most_extending_entity(
        boxes,
        ctx.printable_w_mm / ctx.mm_per_unit * asked_scale,
        ctx.printable_h_mm / ctx.mm_per_unit * asked_scale,
        frame,
    )
    fit_note = (
        f"largest fitting scale 1:{largest_fit}"
        if largest_fit is not None
        else "no scale in 1:1..1:2000 fits"
    )
    raise ValueError(
        f"sheet {ctx.index} ({ctx.title!r}) at 1:{asked_scale} on {ctx.paper} "
        f"({ctx.printable_w_mm:.1f} x {ctx.printable_h_mm:.1f} mm printable) does not fit: "
        f"needs {need_w_mm:.1f} x {need_h_mm:.1f} mm; "
        f"layer {layer} handle {handle} extends the box the most; {fit_note}"
    )


def _build_sheet_spec(
    index: int,
    raw: Mapping[str, Any],
    doc: Any,
    mm_per_unit: float,
    plan_states: Mapping[str, Sequence[str]],
    default_color: str = "mono",
) -> SheetSpec:
    """Resolve and validate one sheet entry against ``doc``."""
    title = str(raw.get("title") or "").strip()
    if not title:
        raise ValueError(f"sheet {index}: title is required")
    code_raw = raw.get("code")
    code = str(code_raw).strip() if isinstance(code_raw, str) and code_raw.strip() else None
    raw_scale = raw.get("scale", 0)
    if isinstance(raw_scale, bool):
        raise ValueError(f"sheet {index} ({title!r}): scale must be an integer >= 1")
    asked_scale = int(raw_scale)
    if asked_scale < 1:
        raise ValueError(f"sheet {index} ({title!r}): scale must be >= 1")
    paper = str(raw.get("paper", "A2"))
    orientation = str(raw.get("orientation", "landscape"))
    paper_w_mm, paper_h_mm = paper_dimensions_mm(paper, orientation)
    printable_w_mm, printable_h_mm = printable_dimensions_mm(paper, orientation)
    visible_layers = resolve_layers(raw, plan_states)
    active = apply_layer_visibility(doc, visible_layers)
    boxes = _entity_boxes(doc, active)
    window = _parse_window(raw.get("window"))
    if window is not None:
        frame = window
    elif boxes:
        frame = _combined_box(boxes)
    else:
        raise ValueError(f"sheet {index} ({title!r}): no geometry on layers {visible_layers}")
    fit = bool(raw.get("fit", False))
    scale_ctx = _ScaleContext(
        index=index,
        title=title,
        paper=paper,
        printable_w_mm=printable_w_mm,
        printable_h_mm=printable_h_mm,
        mm_per_unit=mm_per_unit,
    )
    used_scale = _select_scale(scale_ctx, asked_scale, fit, frame, boxes)
    dim_raw = raw.get("dim-layers") or []
    dim_layers = {str(name).casefold() for name in dim_raw}
    color = str(raw.get("color") or default_color)
    if color not in VALID_COLORS:
        raise ValueError(f"sheet {index} ({title!r}): unknown color {color!r}")
    return SheetSpec(
        index=index,
        title=title,
        code=code,
        paper=paper,
        orientation=orientation,
        paper_w_mm=paper_w_mm,
        paper_h_mm=paper_h_mm,
        printable_w_mm=printable_w_mm,
        printable_h_mm=printable_h_mm,
        layers=visible_layers,
        dim_layers=dim_layers,
        asked_scale=asked_scale,
        used_scale=used_scale,
        frame=frame,
        color=color,
    )


def _sheet_frontend(
    drawing_mod: Any,
    ctx: Any,
    backend: Any,
    cfg: Any,
    dim_layers: set[str],
    color_mode: str = "mono",
) -> Any:
    """Build an ezdxf Frontend that forces ``DIM_GREY`` on ``dim_layers`` only."""

    class _DimFrontend(drawing_mod.Frontend):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__(ctx, backend, config=cfg)
            self._dim_depth = 0

        def draw_entity(self, entity: Any, properties: Any) -> None:
            in_dim = properties.layer.casefold() in dim_layers
            if in_dim:
                self._dim_depth += 1
            try:
                super().draw_entity(entity, properties)
            finally:
                if in_dim:
                    self._dim_depth -= 1

        def override_properties(self, _entity: Any, properties: Any) -> None:
            if self._dim_depth > 0 or properties.layer.casefold() in dim_layers:
                properties.color = DIM_GREY
            elif color_mode == "mono":
                properties.color = MONO_BLACK

    return _DimFrontend()


def _draw_title_block(fig: Any, patches_mod: Any, spec: SheetSpec, project: str) -> None:
    """Draw the sheet border and bottom 20 mm title block in Matplotlib's Latin font."""
    total_h_mm = spec.paper_h_mm - 2.0 * MARGIN_MM
    ax = fig.add_axes(
        [
            MARGIN_MM / spec.paper_w_mm,
            MARGIN_MM / spec.paper_h_mm,
            spec.printable_w_mm / spec.paper_w_mm,
            total_h_mm / spec.paper_h_mm,
        ],
        zorder=10,
    )
    ax.set_xlim(0.0, spec.printable_w_mm)
    ax.set_ylim(0.0, total_h_mm)
    ax.set_axis_off()
    ax.patch.set_alpha(0.0)
    w = spec.printable_w_mm
    strip = patches_mod.Rectangle(
        (0.0, 0.0), w, TITLE_STRIP_MM, facecolor="white", edgecolor="#222222", linewidth=0.8
    )
    outer = patches_mod.Rectangle(
        (0.0, 0.0), w, total_h_mm, facecolor="none", edgecolor="#222222", linewidth=0.8
    )
    ax.add_patch(strip)
    ax.add_patch(outer)
    font = "DejaVu Sans"
    ax.text(4.0, 14.0, project, fontsize=8.5, color="#555555", fontfamily=font, va="center")
    ax.text(
        4.0,
        6.5,
        spec.title,
        fontsize=11.0,
        fontweight="bold",
        color="#111111",
        fontfamily=font,
        va="center",
    )
    if spec.code:
        x_code = w * 0.62
        x_scale = w * 0.80
        ax.plot([x_code, x_code], [0.0, TITLE_STRIP_MM], color="#222222", linewidth=0.6)
        ax.text(
            (x_code + x_scale) / 2.0,
            10.0,
            spec.code,
            fontsize=10.5,
            fontweight="bold",
            color="#111111",
            fontfamily=font,
            ha="center",
            va="center",
        )
    else:
        x_scale = w * 0.78
    ax.plot([x_scale, x_scale], [0.0, TITLE_STRIP_MM], color="#222222", linewidth=0.6)
    ax.text(
        x_scale + 4.0, 14.0, spec.paper, fontsize=8.5, color="#555555", fontfamily=font, va="center"
    )
    ax.text(
        x_scale + 4.0,
        6.5,
        f"1:{spec.used_scale}",
        fontsize=10.5,
        fontweight="bold",
        color="#111111",
        fontfamily=font,
        va="center",
    )


def render_sheet_figure(
    doc: Any,
    spec: SheetSpec,
    project: str,
    mm_per_unit: float,
) -> Any:
    """Render one ``SheetSpec`` onto a Matplotlib figure sized to ``spec.paper``."""
    matplotlib = importlib.import_module("matplotlib")
    matplotlib.use("Agg", force=True)
    pyplot = importlib.import_module("matplotlib.pyplot")
    patches = importlib.import_module("matplotlib.patches")
    drawing = importlib.import_module("ezdxf.addons.drawing")
    config = importlib.import_module("ezdxf.addons.drawing.config")
    draw_mpl = importlib.import_module("ezdxf.addons.drawing.matplotlib")

    active = apply_layer_visibility(doc, spec.layers)
    fig = pyplot.figure(
        figsize=(spec.paper_w_mm / MM_PER_INCH, spec.paper_h_mm / MM_PER_INCH),
        dpi=SHEET_DPI,
    )
    fig.patch.set_facecolor("white")
    ax = fig.add_axes(
        [
            MARGIN_MM / spec.paper_w_mm,
            (MARGIN_MM + TITLE_STRIP_MM) / spec.paper_h_mm,
            spec.printable_w_mm / spec.paper_w_mm,
            spec.printable_h_mm / spec.paper_h_mm,
        ]
    )
    ax.set_facecolor("white")
    if spec.color == "grey":
        color_policy = config.ColorPolicy.MONOCHROME_LIGHT_BG
    else:
        color_policy = config.ColorPolicy.COLOR
    cfg = config.Configuration(
        background_policy=config.BackgroundPolicy.WHITE,
        color_policy=color_policy,
        lineweight_policy=config.LineweightPolicy.ABSOLUTE,
    )
    ctx = drawing.RenderContext(doc)
    backend = draw_mpl.MatplotlibBackend(ax, adjust_figure=False)
    frontend = _sheet_frontend(drawing, ctx, backend, cfg, spec.dim_layers, spec.color)
    frontend.draw_layout(
        doc.modelspace(),
        finalize=True,
        filter_func=lambda entity: str(entity.dxf.get("layer", "0")).casefold() in active,
    )

    span_x = spec.printable_w_mm / mm_per_unit * spec.used_scale
    span_y = spec.printable_h_mm / mm_per_unit * spec.used_scale
    cx = (spec.frame[0] + spec.frame[2]) / 2.0
    cy = (spec.frame[1] + spec.frame[3]) / 2.0
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(cx - span_x / 2.0, cx + span_x / 2.0)
    ax.set_ylim(cy - span_y / 2.0, cy + span_y / 2.0)

    _draw_title_block(fig, patches, spec, project)
    return fig


def _checked_name(params: Mapping[str, Any]) -> str:
    """Validate the asset base name."""
    name = str(params.get("name") or "")
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"name {name!r} must match {NAME_RE.pattern}")
    return name


def _resolve_dxf(raw: object, piece_dir: Path) -> Path:
    """Resolve the DXF path relative to ``piece_dir`` when relative."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("dxf: required")
    path = Path(raw)
    resolved = path if path.is_absolute() else (piece_dir / path)
    if not resolved.is_file():
        raise ValueError(f"dxf: {resolved} does not exist")
    return resolved


def _sheet_summary_record(spec: SheetSpec) -> dict[str, Any]:
    """Receipt metadata for one rendered sheet."""
    entry: dict[str, Any] = {
        "page": spec.index,
        "title": spec.title,
        "paper": spec.paper,
        "orientation": spec.orientation,
        "paper_mm": [spec.paper_w_mm, spec.paper_h_mm],
        "scale_asked": spec.asked_scale,
        "scale_used": spec.used_scale,
        "layers": list(spec.layers),
        "dim_layers": sorted(spec.dim_layers),
        "color": spec.color,
    }
    if spec.code is not None:
        entry["code"] = spec.code
    return entry


def run_sheets(
    params: Mapping[str, Any],
    out_dir: Path,
    piece_dir: Path,
    tool: Mapping[str, str],
) -> dict[str, Any]:
    """Execute ``cad.sheets``: frame, validate, and render PDF + 150 dpi PNGs."""
    ezdxf = importlib.import_module("ezdxf")
    matplotlib = importlib.import_module("matplotlib")
    matplotlib.use("Agg", force=True)
    pyplot = importlib.import_module("matplotlib.pyplot")
    pdf_mod = importlib.import_module("matplotlib.backends.backend_pdf")

    name = _checked_name(params)
    project = str(params.get("project") or "").strip()
    if not project:
        raise ValueError("project: required")
    raw_sheets = params.get("sheets")
    if not isinstance(raw_sheets, list) or len(raw_sheets) < MIN_SHEETS:
        raise ValueError("sheets: at least one sheet is required")
    dxf_path = _resolve_dxf(params.get("dxf"), piece_dir)
    doc = ezdxf.readfile(dxf_path)
    mm_per_unit = drawing_mm_per_unit(doc)
    plan_states = _archdraw().PLAN_STATES
    default_color = str(params.get("color", "mono"))
    if default_color not in VALID_COLORS:
        raise ValueError(f"unknown color {default_color!r}")

    specs = [
        _build_sheet_spec(index, item, doc, mm_per_unit, plan_states, default_color)
        for index, item in enumerate(raw_sheets, start=1)
    ]

    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / f"{name}.pdf"
    png_paths: list[Path] = []
    with pdf_mod.PdfPages(pdf_path) as pdf:
        for spec in specs:
            sheet_doc = ezdxf.readfile(dxf_path)
            fig = render_sheet_figure(sheet_doc, spec, project, mm_per_unit)
            try:
                png_path = out_dir / f"{name}-{spec.index}.png"
                fig.savefig(png_path, dpi=SHEET_DPI, facecolor="white")
                pdf.savefig(fig, facecolor="white")
                png_paths.append(png_path)
            finally:
                pyplot.close(fig)

    sheet_records = [_sheet_summary_record(spec) for spec in specs]
    common_params = dict(params)
    inputs = [str(dxf_path)]
    assets: list[dict[str, Any]] = [
        {
            "file": pdf_path.name,
            "name": name,
            "kind": "document",
            "mime": "application/pdf",
            "properties": {"page_count": len(specs), "sheets": sheet_records},
            "params": common_params,
            "seed": None,
            "inputs": inputs,
        }
    ]
    for spec, png_path in zip(specs, png_paths, strict=True):
        assets.append(
            {
                "file": png_path.name,
                "name": png_path.stem,
                "kind": "image",
                "mime": "image/png",
                "properties": {
                    **_sheet_summary_record(spec),
                    "dpi": SHEET_DPI,
                    "expected_width_px": round(spec.paper_w_mm / MM_PER_INCH * SHEET_DPI),
                    "expected_height_px": round(spec.paper_h_mm / MM_PER_INCH * SHEET_DPI),
                },
                "params": common_params,
                "seed": None,
                "inputs": inputs,
            }
        )
    return {"tool": dict(tool), "assets": assets}


def verify_pdf(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """Reopen ``path`` with ``pypdf`` and check page count and per-page mm dimensions."""
    pypdf = importlib.import_module("pypdf")
    raw_sheets = params.get("sheets") or []
    try:
        reader = pypdf.PdfReader(str(path))
        actual_pages = [
            [
                round(float(page.mediabox.width) * MM_PER_INCH / POINTS_PER_INCH, 2),
                round(float(page.mediabox.height) * MM_PER_INCH / POINTS_PER_INCH, 2),
            ]
            for page in reader.pages
        ]
    except Exception as exc:  # catch-all: unreadable PDF is a failed verdict
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": {"size_tol_mm": PDF_SIZE_TOL_MM},
            "verifier": "pypdf",
        }
    expected_pages = [
        list(
            paper_dimensions_mm(
                str(sheet.get("paper", "A2")), str(sheet.get("orientation", "landscape"))
            )
        )
        for sheet in raw_sheets
    ]
    count_ok = len(actual_pages) == len(expected_pages) and len(actual_pages) > 0
    sizes_ok = count_ok and all(
        abs(actual[0] - expected[0]) <= PDF_SIZE_TOL_MM
        and abs(actual[1] - expected[1]) <= PDF_SIZE_TOL_MM
        for actual, expected in zip(actual_pages, expected_pages, strict=True)
    )
    metrics: dict[str, Any] = {
        "page_count": len(actual_pages),
        "expected_page_count": len(expected_pages),
        "pages_mm": actual_pages,
        "expected_pages_mm": expected_pages,
    }
    if not count_ok:
        metrics["error"] = f"expected {len(expected_pages)} page(s), found {len(actual_pages)}"
    elif not sizes_ok:
        metrics["error"] = f"page size mismatch: found {actual_pages}, expected {expected_pages}"
    return {
        "file": path.name,
        "passed": sizes_ok,
        "metrics": metrics,
        "thresholds": {"size_tol_mm": PDF_SIZE_TOL_MM},
        "verifier": "pypdf",
    }


def verify_sheet_png(params: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """Check one sheet PNG's pixel dimensions against its paper size at 150 dpi."""
    image = importlib.import_module("matplotlib.image")
    match = SHEET_PNG_RE.search(path.name)
    raw_sheets = params.get("sheets") or []
    if match is None:
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": f"{path.name}: missing -<n>.png suffix"},
            "thresholds": {"dpi": SHEET_DPI, "pixel_tol": PNG_SIZE_TOL_PX},
            "verifier": "cad-sheets",
        }
    page_num = int(match.group(1))
    if page_num < 1 or page_num > len(raw_sheets):
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": f"sheet index {page_num} out of range 1..{len(raw_sheets)}"},
            "thresholds": {"dpi": SHEET_DPI, "pixel_tol": PNG_SIZE_TOL_PX},
            "verifier": "cad-sheets",
        }
    sheet = raw_sheets[page_num - 1]
    w_mm, h_mm = paper_dimensions_mm(
        str(sheet.get("paper", "A2")), str(sheet.get("orientation", "landscape"))
    )
    exp_w = round(w_mm / MM_PER_INCH * SHEET_DPI)
    exp_h = round(h_mm / MM_PER_INCH * SHEET_DPI)
    try:
        pixels = image.imread(path)
        actual_h, actual_w = int(pixels.shape[0]), int(pixels.shape[1])
    except Exception as exc:  # catch-all: unreadable PNG is a failed verdict
        return {
            "file": path.name,
            "passed": False,
            "metrics": {"error": str(exc)},
            "thresholds": {"dpi": SHEET_DPI, "pixel_tol": PNG_SIZE_TOL_PX},
            "verifier": "cad-sheets",
        }
    ok = abs(actual_w - exp_w) <= PNG_SIZE_TOL_PX and abs(actual_h - exp_h) <= PNG_SIZE_TOL_PX
    metrics: dict[str, Any] = {
        "page": page_num,
        "width_px": actual_w,
        "height_px": actual_h,
        "expected_width_px": exp_w,
        "expected_height_px": exp_h,
        "dpi": SHEET_DPI,
    }
    if not ok:
        metrics["error"] = (
            f"PNG size {actual_w}x{actual_h} px differs from {exp_w}x{exp_h} px at {SHEET_DPI} dpi"
        )
    return {
        "file": path.name,
        "passed": ok,
        "metrics": metrics,
        "thresholds": {"dpi": SHEET_DPI, "pixel_tol": PNG_SIZE_TOL_PX},
        "verifier": "cad-sheets",
    }


def preview_pdf(path: Path) -> tuple[dict[str, Any], list[str]]:
    """Build the document preview JSON for a rendered ``cad.sheets`` PDF."""
    pypdf = importlib.import_module("pypdf")
    reader = pypdf.PdfReader(str(path))
    count = len(reader.pages)
    if count < 1:
        raise RuntimeError(f"{path.name}: PDF has no pages to preview")
    pages: list[str] = []
    for index in range(1, count + 1):
        png_name = f"{path.stem}-{index}.png"
        if not (path.parent / png_name).is_file():
            raise RuntimeError(f"{path.name}: missing sheet image {png_name}")
        pages.append(png_name)
    plural = "" if count == 1 else "s"
    data = {
        "preview": 1,
        "kind": "document",
        "summary": f"{path.name} · {count} page{plural}",
        "page_count": count,
        "pages": pages,
    }
    return data, []


def preview_png(path: Path) -> tuple[dict[str, Any], list[str]]:
    """Build an image preview JSON for one rendered sheet PNG."""
    image = importlib.import_module("matplotlib.image")
    pixels = image.imread(path)
    height, width = int(pixels.shape[0]), int(pixels.shape[1])
    clean = re.sub(r"[^a-z0-9-]+", "-", path.stem.lower()).strip("-") or "sheet"
    data = {
        "preview": 1,
        "kind": "image",
        "summary": f"{path.name} · {width}x{height}",
        "name": clean,
        "prompt": f"cad.sheets {path.name}",
        "seed": 0,
        "width": width,
        "height": height,
    }
    return data, []
