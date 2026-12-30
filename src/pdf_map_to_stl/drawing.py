"""A map that is already tactile (``recognition.tactile_drawing``): made for swell paper, where what is
black rises and the colours stay flat. Whoever drew it has chosen the symbols, their size and what to
leave out, so no symbol is recognised and nothing is simplified: the black of the sheet becomes the
relief, all at one height (``class.drawing``), at the size of the sheet unless another is asked.
"""

from __future__ import annotations

import shapely
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from .compose import DARK, Classified, MapModel
from .geometry import areal
from .scene import PT_TO_MM, Primitive, Scene

DRAWING = "drawing"  # the class of the black
GROUND = "paved"  # everything else: the flat plate
OUTLINE_MM = 0.01  # its outlines may move this much on the plate: a tenth of the points, and no nozzle draws the difference


def is_black(p: Primitive) -> bool:
    """What rises. (An area filled with a tile is one shape, not its marks: it would rise whole.)"""
    return max(p.rgb) <= DARK and p.kind != "pattern"


def drawing_map(scene: Scene) -> MapModel:
    """The sheet as a map of one flat ground and of the black on it, in paint order: what is painted
    over the black later (the white around a tree) hides it."""
    items = [Classified(p, DRAWING, "black: raised", "object", DRAWING) if is_black(p)
             else Classified(p, GROUND, "colour: flat", "terrain", GROUND) for p in scene.primitives if p.kind != "pattern"]
    return MapModel(scene, items, {GROUND: scene.area}, {}, GROUND)


def raised_black(m: MapModel, min_width_pt: float = 0.0) -> BaseGeometry:
    """The black that shows, in PDF points. Lines thinner than ``min_width_pt`` are drawn that wide."""
    out: BaseGeometry = Polygon()
    run: list[BaseGeometry] = []
    black = True

    def paint() -> None:
        nonlocal out
        if run:
            out = out.union(shapely.union_all(run)) if black else out.difference(shapely.union_all(run))
            run.clear()

    for c in m.items:
        p = c.prim
        if (c.cls == DRAWING) != black:
            paint()
            black = not black
        thin = min_width_pt - p.width_mm / PT_TO_MM if black and p.kind == "stroke" else 0.0
        run.append(p.geom.buffer(thin / 2, quad_segs=4) if thin > 1e-9 else p.geom)
    paint()
    return areal(out.intersection(m.scene.area))
