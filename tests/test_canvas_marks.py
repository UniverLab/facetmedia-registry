"""The ``canvas.marks`` conversion: kinds, authors, boxes and units.

Pure stdlib over ``marks.py``: arrows, text, strokes and rectangles read
as marks, agent ids read as the agent, boxes come from sizes or from
offset points, and every coordinate converts with a non-trivial scale
and origin. A test that still passes with the conversion removed is
sent back, so each case pins exact converted numbers.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "canvas"

sys.path.insert(0, str(PACKAGE))

import marks  # noqa: E402

#: A non-trivial unit: 2 pixels per unit, zeroed at pixel [10, 20].
#: The last round of the two-round review the tests build.
LAST_ROUND = 2
SCALE = 2.0
ORIGIN = [10.0, 20.0]


def _element(kind: str, ident: str, **fields: Any) -> dict[str, Any]:
    """One Excalidraw element with the boilerplate the reader ignores."""
    base: dict[str, Any] = {
        "id": ident,
        "type": kind,
        "x": 0,
        "y": 0,
        "width": 0,
        "height": 0,
        "angle": 0,
        "locked": False,
    }
    base.update(fields)
    return base


def _arrow() -> dict[str, Any]:
    """The person's arrow: points [[0, 0], [120, 40]] at (40, 30)."""
    return _element(
        "arrow", "k1a2b3c4", x=40, y=30, width=120, height=40, points=[[0, 0], [120, 40]]
    )


def _agent_text() -> dict[str, Any]:
    """The agent's note: id ``ag-note-1`` at (200, 100), 80 by 25."""
    return _element("text", "ag-note-1", x=200, y=100, width=80, height=25, text="fix this")


def _stroke() -> dict[str, Any]:
    """The person's stroke: three points from (50, 150)."""
    return _element(
        "freedraw",
        "q7w8e9r0",
        x=50,
        y=150,
        width=30,
        height=10,
        points=[[0, 0], [10, 10], [30, 5]],
    )


def _rectangle() -> dict[str, Any]:
    """The person's rectangle: (180, 140), 100 by 80."""
    return _element("rectangle", "z1x2c3v4", x=180, y=140, width=100, height=80)


def _review(rounds: list[dict[str, Any]]) -> dict[str, Any]:
    """A review document holding the given rounds."""
    return {"image": "sample.svg", "rounds": rounds}


def _round(number: int, elements: list[dict[str, Any]], scale: float = SCALE) -> dict[str, Any]:
    """One round in the review shape, saved at a fixed instant."""
    return {
        "round": number,
        "saved_at": "2026-12-04T07:00:00Z",
        "unit": "cm",
        "scale": scale,
        "origin": list(ORIGIN),
        "elements": elements,
        "png": f"sample-{number}.png",
    }


def test_the_arrow_reads_from_its_offset_points() -> None:
    mark = marks.mark_of(_arrow(), SCALE, ORIGIN)
    assert mark is not None
    assert mark["kind"] == "arrow"
    assert mark["author"] == "person"
    assert mark["bbox"] == [[15.0, 5.0], [75.0, 25.0]]
    assert mark["points"] == [[15.0, 5.0], [75.0, 25.0]]


def test_the_agent_text_reads_as_the_agent_with_its_words() -> None:
    mark = marks.mark_of(_agent_text(), SCALE, ORIGIN)
    assert mark is not None
    assert mark["kind"] == "text"
    assert mark["author"] == "agent"
    assert mark["text"] == "fix this"
    assert mark["bbox"] == [[95.0, 40.0], [135.0, 52.5]]
    assert mark["points"] == []


def test_the_stroke_converts_every_point() -> None:
    mark = marks.mark_of(_stroke(), SCALE, ORIGIN)
    assert mark is not None
    assert mark["kind"] == "stroke"
    assert mark["points"] == [[20.0, 65.0], [25.0, 70.0], [35.0, 67.5]]
    assert mark["bbox"] == [[20.0, 65.0], [35.0, 70.0]]


def test_the_rectangle_is_a_shape_without_points() -> None:
    mark = marks.mark_of(_rectangle(), SCALE, ORIGIN)
    assert mark is not None
    assert mark["kind"] == "shape"
    assert mark["bbox"] == [[85.0, 60.0], [135.0, 100.0]]
    assert mark["points"] == []


def test_ellipses_read_as_shapes_and_images_are_skipped() -> None:
    assert marks.kind_of(_element("ellipse", "e1")) == "shape"
    assert marks.kind_of(_element("diamond", "d1")) == "shape"
    assert marks.kind_of(_element("line", "l1")) == "line"
    assert marks.kind_of(_element("image", "canvas-background")) is None
    assert marks.kind_of(_element("frame", "f1")) is None
    assert marks.mark_of(_element("image", "canvas-background"), 1.0, [0.0, 0.0]) is None


def test_ids_without_the_agent_prefix_are_the_person() -> None:
    assert marks.author_of(_element("text", "m-note-1")) == "person"
    assert marks.author_of(_element("text", "ag-note-1")) == "agent"
    assert marks.author_of({"type": "text"}) == "person"


def test_the_round_defaults_to_the_last() -> None:
    body = marks.round_marks(_review([_round(1, [_arrow()]), _round(2, [_rectangle()])]))
    assert body["round"] == LAST_ROUND
    assert body["unit"] == "cm"
    assert [mark["id"] for mark in body["marks"]] == ["z1x2c3v4"]


def test_a_named_round_reads_that_round() -> None:
    body = marks.round_marks(_review([_round(1, [_arrow()]), _round(2, [_rectangle()])]), 1)
    assert body["round"] == 1
    assert [mark["id"] for mark in body["marks"]] == ["k1a2b3c4"]


def test_bad_rounds_are_refused() -> None:
    with pytest.raises(ValueError, match="no rounds"):
        marks.round_marks({"image": "x.svg", "rounds": []})
    with pytest.raises(ValueError, match="no round 3"):
        marks.round_marks(_review([_round(1, [])]), 3)
    with pytest.raises(ValueError, match="scale"):
        marks.round_marks(_review([_round(1, [], scale=0.0)]))
    broken = _round(1, [])
    broken["origin"] = [0]
    with pytest.raises(ValueError, match="origin"):
        marks.round_marks(_review([broken]))


def test_a_scene_only_review_round_reads_agents_and_people() -> None:
    """A scene-only review round keeps scene ``ag-`` ids as the agent."""
    review = {
        "image": None,
        "scene": "sample.excalidraw",
        "rounds": [_round(1, [_agent_text(), _arrow()])],
    }
    body = marks.round_marks(review)
    assert [(mark["id"], mark["author"]) for mark in body["marks"]] == [
        ("ag-note-1", "agent"),
        ("k1a2b3c4", "person"),
    ]


def test_marks_file_writes_the_asset_atomically(tmp_path: Path) -> None:
    review_path = tmp_path / "sample.review.json"
    review_path.write_text(json.dumps(_review([_round(1, [_arrow(), _agent_text()])])))
    target, body = marks.marks_file(review_path, None, "sample", tmp_path)
    assert target == tmp_path / "sample.marks.json"
    assert [line for line in tmp_path.iterdir() if line.suffix == ".tmp"] == []
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written == body
    assert written["round"] == 1
    assert written["unit"] == "cm"
    assert [(mark["id"], mark["kind"]) for mark in written["marks"]] == [
        ("k1a2b3c4", "arrow"),
        ("ag-note-1", "text"),
    ]


def test_default_y_up_false_keeps_screen_down_y() -> None:
    mark = marks.mark_of(_arrow(), SCALE, ORIGIN)
    assert mark is not None
    assert mark["points"] == [[15.0, 5.0], [75.0, 25.0]]
    body = marks.round_marks(_review([_round(1, [_arrow()])]))
    assert body["y_up"] is False


def test_y_up_true_flips_a_point_above_origin_positive() -> None:
    element = _element("text", "t1", x=10, y=10, width=20, height=10, text="n")
    mark = marks.mark_of(element, SCALE, ORIGIN, y_up=True)
    assert mark is not None
    assert mark["bbox"] == [[0.0, 0.0], [10.0, 5.0]]
    assert mark["bbox"][0][1] <= mark["bbox"][1][1]
    flipped = marks.mark_of(_arrow(), SCALE, ORIGIN, y_up=True)
    assert flipped is not None
    assert flipped["points"] == [[15.0, -5.0], [75.0, -25.0]]
    assert flipped["bbox"] == [[15.0, -25.0], [75.0, -5.0]]


def test_round_marks_inherits_and_overrides_y_up() -> None:
    flat = _round(1, [_arrow()])
    flat["y_up"] = False
    up = _round(1, [_arrow()])
    up["y_up"] = True
    inherited_flat = marks.round_marks(_review([flat]))
    assert inherited_flat["y_up"] is False
    assert inherited_flat["marks"][0]["points"] == [[15.0, 5.0], [75.0, 25.0]]
    inherited_up = marks.round_marks(_review([up]))
    assert inherited_up["y_up"] is True
    assert inherited_up["marks"][0]["points"] == [[15.0, -5.0], [75.0, -25.0]]
    assert inherited_up["marks"][0]["bbox"] == [[15.0, -25.0], [75.0, -5.0]]
    forced_up = marks.round_marks(_review([flat]), y_up=True)
    assert forced_up["y_up"] is True
    assert forced_up["marks"][0]["points"] == [[15.0, -5.0], [75.0, -25.0]]
    forced_down = marks.round_marks(_review([up]), y_up=False)
    assert forced_down["y_up"] is False
    assert forced_down["marks"][0]["points"] == [[15.0, 5.0], [75.0, 25.0]]


def test_marks_file_records_y_up(tmp_path: Path) -> None:
    up = _round(1, [_arrow()])
    up["y_up"] = True
    review_path = tmp_path / "plan.review.json"
    review_path.write_text(json.dumps(_review([up])))
    target, body = marks.marks_file(review_path, None, "plan", tmp_path)
    assert body["y_up"] is True
    assert body["marks"][0]["points"] == [[15.0, -5.0], [75.0, -25.0]]
    written_up = json.loads(target.read_text(encoding="utf-8"))
    assert written_up["y_up"] is True
    assert written_up["marks"][0]["points"] == [[15.0, -5.0], [75.0, -25.0]]
    _, forced = marks.marks_file(review_path, None, "plan", tmp_path, y_up=False)
    assert forced["y_up"] is False
    assert forced["marks"][0]["points"] == [[15.0, 5.0], [75.0, 25.0]]
    written_down = json.loads(target.read_text(encoding="utf-8"))
    assert written_down["y_up"] is False
    assert written_down["marks"][0]["points"] == [[15.0, 5.0], [75.0, 25.0]]


GRID = {
    "x": [{"label": "1", "at": 0}, {"label": "2", "at": 10}],
    "y": [{"label": "A", "at": 0}, {"label": "B", "at": 10}],
    "snap": 0.5,
}


def _grid_round(number: int, elements: list[dict[str, Any]]) -> dict[str, Any]:
    """One round carrying the reference grid beside its elements."""
    entry = _round(number, elements)
    entry["grid"] = {"x": list(GRID["x"]), "y": list(GRID["y"]), "snap": GRID["snap"]}
    return entry


def _unit_rect(ident: str, cx: float, cy: float) -> dict[str, Any]:
    """A 4x4-pixel rectangle centred on the unit point (cx, cy)."""
    return _element(
        "rectangle",
        ident,
        x=ORIGIN[0] + cx * SCALE - 2,
        y=ORIGIN[1] + cy * SCALE - 2,
        width=4,
        height=4,
    )


def test_grid_overlay_elements_are_not_marks() -> None:
    line = _element("line", "ag-grid-x-1", points=[[0, 0], [0, 10]])
    label = _element("text", "ag-grid-x-1-label", text="1")
    assert marks.mark_of(line, SCALE, ORIGIN) is None
    assert marks.mark_of(label, SCALE, ORIGIN) is None
    body = marks.round_marks(_review([_grid_round(1, [_arrow(), line, label])]))
    assert [mark["id"] for mark in body["marks"]] == ["k1a2b3c4"]
    assert body["grid"] == GRID


def test_ref_names_a_mark_on_both_axes() -> None:
    body = marks.round_marks(_review([_grid_round(1, [_unit_rect("on-mark", 10, 0)])]))
    ref = body["marks"][0]["ref"]
    assert ref["x"] == {"axis": "2", "offset": 0.0, "between": None}
    assert ref["y"] == {"axis": "A", "offset": 0.0, "between": None}
    assert ref["label"] == "on axis 2, on axis A"


def test_ref_names_an_offset_mark_within_snap() -> None:
    body = marks.round_marks(_review([_grid_round(1, [_unit_rect("off-mark", 10.3, 0)])]))
    ref = body["marks"][0]["ref"]
    assert ref["x"] == {"axis": "2", "offset": 0.3, "between": None}
    assert ref["y"] == {"axis": "A", "offset": 0.0, "between": None}
    assert ref["label"] == "axis 2 + 0.30 cm, on axis A"


def test_ref_names_a_bay_mark_between_axes() -> None:
    body = marks.round_marks(_review([_grid_round(1, [_unit_rect("bay-mark", 5, 5)])]))
    ref = body["marks"][0]["ref"]
    assert ref["x"] == {"axis": "1", "offset": 5.0, "between": ["1", "2"]}
    assert ref["y"] == {"axis": "A", "offset": 5.0, "between": ["A", "B"]}
    assert ref["label"] == "bay 1-2 / A-B"


def test_ref_names_a_mark_outside_the_outer_axes() -> None:
    body = marks.round_marks(_review([_grid_round(1, [_unit_rect("out-mark", 12, 0)])]))
    ref = body["marks"][0]["ref"]
    assert ref["x"] == {"axis": "2", "offset": 2.0, "between": None}
    assert ref["label"] == "axis 2 + 2.00 cm, on axis A"


def test_rounds_without_a_grid_have_no_ref() -> None:
    body = marks.round_marks(_review([_round(1, [_arrow()])]))
    assert "ref" not in body["marks"][0]
    assert "grid" not in body


def test_ref_names_on_axis_and_between_and_negative_offset() -> None:
    mixed = _unit_rect("mixed", 10, 5)
    neg = _unit_rect("neg", 9.7, 0)
    body = marks.round_marks(_review([_grid_round(1, [mixed, neg])]))
    assert body["marks"][0]["ref"]["label"] == "on axis 2, between A and B"
    assert body["marks"][1]["ref"]["x"] == {"axis": "2", "offset": -0.3, "between": None}
    assert body["marks"][1]["ref"]["label"] == "axis 2 - 0.30 cm, on axis A"


def test_ref_handles_single_direction_grid_and_y_up() -> None:
    x_only_round = _round(1, [_unit_rect("x-only", 10, 5)])
    x_only_round["grid"] = {"x": list(GRID["x"]), "y": [], "snap": 0.5}
    x_only = marks.round_marks(_review([x_only_round]))
    assert x_only["marks"][0]["ref"] == {
        "x": {"axis": "2", "offset": 0.0, "between": None},
        "y": None,
        "label": "on axis 2",
    }
    up_rect = _element(
        "rectangle",
        "up-mark",
        x=ORIGIN[0] + 10 * SCALE - 2,
        y=ORIGIN[1] - 10 * SCALE - 2,
        width=4,
        height=4,
    )
    up_round = _grid_round(1, [up_rect])
    up_round["y_up"] = True
    up_body = marks.round_marks(_review([up_round]))
    assert up_body["marks"][0]["ref"]["label"] == "on axis 2, on axis B"


def test_ref_snap_boundary_handles_float_representation() -> None:
    entry = _round(1, [_unit_rect("snap-edge", 0.8, 0.0)])
    entry["grid"] = {
        "x": [{"label": "1", "at": 0.3}, {"label": "2", "at": 5.0}],
        "y": [],
        "snap": 0.5,
    }
    body = marks.round_marks(_review([entry]))
    assert body["marks"][0]["ref"]["x"] == {"axis": "1", "offset": 0.5, "between": None}


PLAN_GRID = {
    "x": [{"label": "1", "at": 0}, {"label": "2", "at": 8}],
    "y": [{"label": "A", "at": 0}, {"label": "B", "at": 6}],
    "snap": 0.5,
}
PLAN_EXPECTED_LABEL = "from axis 2 + 1.91 m, axis B + 1.52 m to on axis 2, on axis B"


def _unit_segment(
    kind: str,
    ident: str,
    points: list[tuple[float, float]],
    **extra: Any,
) -> dict[str, Any]:
    """An arrow or line whose points sit at the given unit coordinates."""
    sx, sy = points[0]
    px = ORIGIN[0] + sx * SCALE
    py = ORIGIN[1] + sy * SCALE
    rel = [[round((ux - sx) * SCALE, 6), round((uy - sy) * SCALE, 6)] for ux, uy in points]
    return _element(kind, ident, x=px, y=py, points=rel, **extra)


def _plan_round(elements: list[dict[str, Any]]) -> dict[str, Any]:
    """One metre-unit round carrying ``PLAN_GRID``."""
    entry = _round(1, elements)
    entry["unit"] = "m"
    entry["grid"] = {
        "x": list(PLAN_GRID["x"]),
        "y": list(PLAN_GRID["y"]),
        "snap": PLAN_GRID["snap"],
    }
    return entry


def test_arrow_ref_resolves_endpoints_and_bindings() -> None:
    arrow = _unit_segment(
        "arrow",
        "arr-1",
        [(9.914, 7.518), (8.001, 6.003)],
        startBinding={"elementId": "box-start", "focus": 0.0, "gap": 4.0},
        endBinding={"elementId": "box-end", "focus": 0.0, "gap": 4.0},
    )
    plain = _unit_segment("arrow", "arr-2", [(9.914, 7.518), (8.001, 6.003)])
    body = marks.round_marks(_review([_plan_round([arrow, plain])]))
    ref_bound = body["marks"][0]["ref"]
    assert ref_bound["start"] == {
        "x": {"axis": "2", "offset": 1.914, "between": None},
        "y": {"axis": "B", "offset": 1.518, "between": None},
        "label": "axis 2 + 1.91 m, axis B + 1.52 m",
    }
    assert ref_bound["end"] == {
        "x": {"axis": "2", "offset": 0.001, "between": None},
        "y": {"axis": "B", "offset": 0.003, "between": None},
        "label": "on axis 2, on axis B",
    }
    assert ref_bound["label"] == PLAN_EXPECTED_LABEL
    assert ref_bound["start_target"] == "box-start"
    assert ref_bound["end_target"] == "box-end"
    assert "x" not in ref_bound and "y" not in ref_bound
    ref_plain = body["marks"][1]["ref"]
    assert ref_plain["label"] == PLAN_EXPECTED_LABEL
    assert "start_target" not in ref_plain and "end_target" not in ref_plain


def test_two_point_line_resolves_endpoints_and_degenerate_line_uses_bbox() -> None:
    line = _unit_segment("line", "line-2pt", [(0.0, 0.0), (8.0, 6.0)])
    polyline_arrow = _unit_segment("arrow", "arr-3pt", [(0.0, 0.0), (4.0, 3.0), (8.0, 6.0)])
    single = _unit_segment("line", "line-1pt", [(8.0, 6.0)])
    stroke = _unit_segment("freedraw", "stroke-2pt", [(0.0, 0.0), (8.0, 6.0)])
    body = marks.round_marks(_review([_plan_round([line, polyline_arrow, single, stroke])]))
    line_ref = body["marks"][0]["ref"]
    assert line_ref["start"]["label"] == "on axis 1, on axis A"
    assert line_ref["end"]["label"] == "on axis 2, on axis B"
    assert line_ref["label"] == "from on axis 1, on axis A to on axis 2, on axis B"
    poly_ref = body["marks"][1]["ref"]
    assert poly_ref["end"]["label"] == "on axis 2, on axis B"
    single_ref = body["marks"][2]["ref"]
    assert "start" not in single_ref and "end" not in single_ref
    assert single_ref["label"] == "on axis 2, on axis B"
    stroke_ref = body["marks"][3]["ref"]
    assert "start" not in stroke_ref and "end" not in stroke_ref
    assert stroke_ref["label"] == "bay 1-2 / A-B"
