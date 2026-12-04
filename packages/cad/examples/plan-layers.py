# /// script
# requires-python = ">=3.12"
# dependencies = ["ezdxf==1.4.4", "shapely==2.1.0"]
# ///
"""Small architectural plan on the facet layer standard.

A 5 x 4 m room with a door opening in the south wall, an MTEXT label and a
chained dimension along the south side. Run by ``cad.drawing`` as
``<env python> -I plan-layers.py <out_dir>/<name>``.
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
    openings=[(2.0, 0.9)],
)
archdraw.mtext(msp, "A-TEXTOS", ["PLAN", "ESTUDIO"], (2.1, 1.8), 0.18)
archdraw.chain_dimensions(msp, [(0.0, 0.0), (2.5, 0.0), (5.0, 0.0)], -0.4)

out = Path(sys.argv[1])
doc.saveas(out.with_suffix(".dxf"))
