"""Tests for ``lib/archdraw.py``: the architectural layer standard and helpers."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages" / "cad"
sys.path.insert(0, str(ROOT / "lib"))

import archdraw  # noqa: E402

LAYER_COUNT = 26
TUPLE_FIELDS = 4
PLAN_STATE_COUNT = 6
INSUNITS_METRES = 6
MEASUREMENT_METRIC = 1
A_MUROS_ACI = 7
A_MUROS_LINEWEIGHT = 50
MTEXT_HEIGHT = 0.2
WALL_THICKNESS = 0.2
EXPECTED_RINGS = 2
EXPECTED_DIMENSIONS = 2


def test_layers_count() -> None:
    assert len(archdraw.LAYERS) == LAYER_COUNT


def test_layer_a_muros() -> None:
    aci, lineweight, linetype, description = archdraw.LAYERS["A-MUROS"]
    assert (aci, lineweight, linetype) == (A_MUROS_ACI, A_MUROS_LINEWEIGHT, "CONTINUOUS")
    assert description == "muros en corte"


def test_all_layer_tuples_have_four_fields() -> None:
    assert all(len(value) == TUPLE_FIELDS for value in archdraw.LAYERS.values())


def test_plan_states_count() -> None:
    assert len(archdraw.PLAN_STATES) == PLAN_STATE_COUNT


def test_plan_state_lengths() -> None:
    assert {state: len(layers) for state, layers in archdraw.PLAN_STATES.items()} == {
        "site": 11,
        "architectural": 15,
        "structural": 7,
        "roof": 8,
        "plumbing": 11,
        "electrical": 10,
    }


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("site", {"C-LOTE", "C-VIAS", "A-MUROS", "S-CUBIERTA", "G-ROTULO"}),
        ("architectural", {"A-EJES", "A-MUROS", "A-COTAS", "L-VEGETACION"}),
        ("structural", {"A-EJES", "S-CIMENTACION", "S-VIGAS", "A-COTAS"}),
        ("roof", {"A-EJES", "S-CUBIERTA", "S-VIGAS", "A-NIVELES"}),
        ("plumbing", {"A-EJES", "A-MUROS", "I-HIDRAULICA", "I-SANITARIA"}),
        ("electrical", {"A-EJES", "A-MUROS", "I-ELECTRICA"}),
    ],
)
def test_plan_states_turn_on_their_layers(state: str, expected: set[str]) -> None:
    assert expected <= set(archdraw.PLAN_STATES[state])


def test_plan_states_only_name_standard_layers() -> None:
    standard = set(archdraw.LAYERS)
    for state, layers in archdraw.PLAN_STATES.items():
        assert set(layers) <= standard, state


def test_cad_manifest_uses_archdraw() -> None:
    manifest = tomllib.loads((PACKAGE / "package.toml").read_text(encoding="utf-8"))
    assert manifest["uses"] == ["archdraw"]


def test_new_drawing_units() -> None:
    doc = archdraw.new_drawing()
    assert doc.header["$INSUNITS"] == INSUNITS_METRES
    assert doc.header["$MEASUREMENT"] == MEASUREMENT_METRIC


def test_new_drawing_defines_every_layer() -> None:
    doc = archdraw.new_drawing()
    defined = {layer.dxf.name for layer in doc.layers}
    assert set(archdraw.LAYERS) <= defined


def test_new_drawing_layer_attributes() -> None:
    doc = archdraw.new_drawing()
    layer = doc.layers.get("A-MUROS")
    assert layer.dxf.color == A_MUROS_ACI
    assert layer.dxf.lineweight == A_MUROS_LINEWEIGHT
    assert layer.dxf.linetype == "CONTINUOUS"
    assert layer.description == "muros en corte"


def test_ensure_layers_adds_only_missing() -> None:
    doc = archdraw.new_drawing()
    doc.layers.remove("A-MUROS")
    doc.layers.remove("A-COTAS")
    added = archdraw.ensure_layers(doc)
    assert added == ["A-MUROS", "A-COTAS"]
    restored = doc.layers.get("A-MUROS")
    assert restored.dxf.color == A_MUROS_ACI
    assert restored.dxf.lineweight == A_MUROS_LINEWEIGHT


def test_mtext_joins_lines_with_p_break() -> None:
    doc = archdraw.new_drawing()
    entity = archdraw.mtext(
        doc.modelspace(), "A-TEXTOS", ["NIVEL", "PLANTA"], (1.0, 2.0), MTEXT_HEIGHT
    )
    assert entity.dxftype() == "MTEXT"
    assert entity.dxf.layer == "A-TEXTOS"
    assert "\\P" in entity.dxf.text
    assert entity.dxf.text == "NIVEL\\PPLANTA"
    assert entity.dxf.char_height == MTEXT_HEIGHT


def test_wall_rings_closed_rectangle_writes_two_rings() -> None:
    doc = archdraw.new_drawing()
    entities = archdraw.wall_rings(
        doc.modelspace(),
        [(0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)],
        WALL_THICKNESS,
        closed=True,
    )
    assert len(entities) == EXPECTED_RINGS
    assert all(entity.dxftype() == "LWPOLYLINE" for entity in entities)
    assert all(entity.closed for entity in entities)
    assert all(entity.dxf.layer == "A-MUROS" for entity in entities)


def test_wall_rings_opening_breaks_the_wall_in_two() -> None:
    doc = archdraw.new_drawing()
    entities = archdraw.wall_rings(
        doc.modelspace(), [(0.0, 0.0), (6.0, 0.0)], WALL_THICKNESS, openings=[(3.0, 0.8)]
    )
    assert len(entities) == EXPECTED_RINGS
    assert all(entity.dxftype() == "LWPOLYLINE" for entity in entities)
    assert all(entity.closed for entity in entities)


def test_chain_dimensions_creates_one_dimension_per_segment() -> None:
    doc = archdraw.new_drawing()
    dimensions = archdraw.chain_dimensions(
        doc.modelspace(), [(0.0, 0.0), (2.0, 0.0), (5.0, 0.0)], 0.4
    )
    assert len(dimensions) == EXPECTED_DIMENSIONS
    assert all(dimension.dxftype() == "DIMENSION" for dimension in dimensions)
    assert all(dimension.dxf.layer == "A-COTAS" for dimension in dimensions)
    assert all(dimension.dxf.dimstyle == "EZ_M_50_H25_CM" for dimension in dimensions)
