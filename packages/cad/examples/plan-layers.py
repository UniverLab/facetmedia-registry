# /// script
# requires-python = ">=3.12"
# dependencies = ["ezdxf==1.4.4", "shapely==2.1.0"]
# ///
"""Small architectural plan on the facet layer standard.

A 5 x 4 m room whose walls are closed rings on ``A-MUROS``, a door opening on
``A-PUERTAS`` and a window opening on ``A-VENTANAS``, plus an MTEXT label and
a chained dimension along the south side. Run by ``cad.drawing`` as
``<env python> -I plan-layers.py <out_dir>/<name>`` and by ``cad.extrude``.
"""

import sys
from pathlib import Path

from facet_lib import archdraw

doc = archdraw.new_drawing()
msp = doc.modelspace()

archdraw.wall_rings(
    msp,
    [(0.0, 0.0), (5.0, 0.0), (5.0, 4.0), (0.0, 4.0)],
    0.15,
    closed=True,
)


def opening(layer: str, x0: float, y0: float, x1: float, y1: float) -> None:
    """One closed opening rectangle on a standard layer."""
    msp.add_lwpolyline(
        [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
        close=True,
        dxfattribs={"layer": layer},
    )


opening("A-PUERTAS", 1.55, -0.075, 2.45, 0.075)
opening("A-VENTANAS", 2.0, 3.925, 3.0, 4.075)
archdraw.mtext(msp, "A-TEXTOS", ["PLAN", "ESTUDIO"], (2.1, 1.8), 0.18)
archdraw.chain_dimensions(msp, [(0.0, 0.0), (2.5, 0.0), (5.0, 0.0)], -0.4)

out = Path(sys.argv[1])
doc.saveas(out.with_suffix(".dxf"))
