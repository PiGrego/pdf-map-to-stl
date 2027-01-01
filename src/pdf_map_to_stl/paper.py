"""The blank paper around the map is not a forest.

White is forest on an orienteering map, so the blank of the sheet around the map, under its title and its logos, was a
forest on the plate too, with walls that ran out on it. Here the map ends where its drawing ends
(``recognition.blank_outside``): beyond it the plate is flat, and a raised line follows the edge, as round a window drawn
with more than two corners (``Scene.window``).

The paper is the white that a ball as wide as ``recognition.blank_width_mm`` reaches, rolling in from outside the sheet
without touching anything drawn. White that is closed in, or that opens on the paper less than that, stays what it was.
Only the north lines, what is purple, the course and its frames, and a frame round the whole sheet in a colour that no
symbol has do not stop the ball: they run over map and paper alike. What stands alone on the paper (a title, a table, a logo) is no map either.

The edge is then made simple to follow with a finger: the white that the ball leaves behind lines that nobody feels, and in
narrow corners, is paper too, and where the map ends in white ground the edge goes almost straight.

It is read on a picture of the whole sheet, since a window does not show where its white leads; the edge itself is that
of the drawing, not of the picture.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

import numpy as np
import pymupdf
import shapely
from PIL import Image, ImageDraw
from scipy import ndimage
from shapely.geometry.base import BaseGeometry

from .compose import NORTH, Classified, MapModel
from .config import Config
from .geometry import areal, polygons
from .scene import PT_TO_MM

PX_PER_MM = 3.0  # of the picture of the sheet
MAX_PIXELS = 4e6  # of a sheet larger than A3 the picture is coarser
INK = 12  # a point darker than white by more than this, in one colour, is drawn
PURPLE = 0.35  # purple, however pale: green is the least of its colours, by this part of what it lacks to white
AROUND_MM = 12.0  # the edge is worked out on the window and this much around it
POCKET_MM = 6.0  # white that only lines nobody feels hold is paper too, if it goes no deeper than this: deeper, it is a wood
CORNER_MM = 3.0  # what white the ball leaves in a corner, narrower than this and as shallow, is paper too
HAIR_MM = 0.6  # a strip of the map narrower than this that runs out on the paper is no map: a wall, a hedge going on beyond it
FOLLOW_MM = 12.0  # the radius of a larger ball that follows the edge again, where the ground is white: the larger, the straighter...
DENT_MM = 5.0  # ...and the dents that it finds are filled if they are narrower than this...
HARD_SHARE = 0.2  # ...and if less than this much of their edge is along coloured ground, or a wall
GAP_MM = 3.0  # what the paper parts from the map by less than this is joined to it: a house or a tree off its edge
MAIN_SHARE = 0.1  # with this much of the brown, yellow and green of the largest one, what stands alone on the paper is a map too
WOOD_SHARE = 0.2  # with these colours near this much of the white, away from the largest, the sheet is a wood with no edge: all stays
FULL_SHEET = "OpenOrienteeringMap"  # its sheet is all map, up to a straight edge


def map_ends(m: MapModel, cfg: Config) -> MapModel:
    """The map without the blank paper around it: ``m`` itself where the window holds none, or where no raised line may show
    the edge (``features.window_edge``): flat ground alone would be a street."""
    asked = cfg.recognition.blank_outside and cfg.features.window_edge and FULL_SHEET not in m.scene.maker
    area = map_area(m, cfg) if asked else None
    if area is None:
        return m
    shapely.prepare(area)

    def inside(c: Classified) -> bool:
        return area.intersects(c.prim.geom)

    return replace(
        m,
        scene=replace(m.scene, window=area, blank_share=1 - (1 - m.scene.blank_share) * area.area / m.scene.area.area),
        items=[c for c in m.items if inside(c)],
        terrain={cls: g for cls, whole in m.terrain.items() if not (g := areal(whole.intersection(area))).is_empty},
        objects={cls: kept for cls, prims in m.objects.items() if (kept := [p for p in prims if area.intersects(p.geom)])},
    )


def map_area(m: MapModel, cfg: Config) -> BaseGeometry | None:
    """The part of the window where the map is, in PDF points; None if it is all of it, or if nobody can tell."""
    s, white = m.scene, m.terrain.get(m.background_class)
    found = _paper(m, cfg) if white is not None else None
    if found is None:
        return None
    paper, drawn, maps, k = found
    mm, (x0, y0, x1, y1), (ox, oy) = 1 / PT_TO_MM, s.page_rect, s.page_origin
    rows, cols = (slice(max(0, int((a - AROUND_MM * mm) * k)), int(np.ceil((b + AROUND_MM * mm) * k)))
                  for a, b in ((y0 - oy, y1 - oy), (x0 - ox, x1 - ox)))
    left, top = ox + cols.start / k, oy + rows.start / k
    paper, drawn, maps = paper[rows, cols], drawn[rows, cols], maps[rows, cols]

    def shown(g: BaseGeometry) -> bool:
        ax, ay, bx, by = (max(0, int(v)) for v in ((g.bounds - np.array((left, top, left, top))) * k))
        return drawn[ay : by + 1, ax : bx + 1].any()  # not under a title with a white ground

    def points(*shapes: BaseGeometry) -> np.ndarray:
        return _points(shapes, k, left, top, drawn.shape)
    # Where the map has something: what the plate has, a road, a wall, a tree, however thin it is drawn, and ground in a colour that is
    # forest on the plate, as pale green. Not the lines that it leaves out; but beyond the window nobody knows which they are.
    objects = [p.geom for prims in m.objects.values() for p in prims if shown(p.geom)]
    green = shapely.union_all([c.prim.geom for c in m.items if c.cls == m.background_class and c.role == "terrain" and min(c.prim.rgb) < 255 - INK])
    pale = drawn & points(green)
    felt = points(*(g for cls, g in m.terrain.items() if cls != m.background_class), shapely.union_all(objects)) | pale | drawn & ~points(s.area)
    here = _tidy(paper, felt, cfg.recognition.blank_width_mm / 2 * k * mm, k * mm)
    # From the picture to the drawing: up to the edge of what is drawn, a point and a half further. A wall or a hedge along the
    # edge is the last thing of the map: the paper begins beyond it, not in the bit that gets across it.
    reach = _outline(here, 1 / k, left, top).buffer(1.5 / k)
    green = areal(green.intersection(_outline(pale, 1 / k, left, top).buffer(0.5 / k)))
    things = [g for g in (*objects, green) if g.intersects(reach)]
    blank = _without_strips(areal(white.intersection(reach)).difference(shapely.union_all(things)), HAIR_MM * mm)
    if blank.is_empty:
        return None
    parts = list(polygons(_without_strips(s.area.difference(blank), HAIR_MM * mm)))
    whole, r = shapely.union_all(parts), GAP_MM / 2 * mm
    gaps = [g for g in polygons(whole.buffer(r).buffer(-r).difference(whole)) if sum(g.distance(p) < 0.01 * mm for p in parts) > 1]
    # What stands alone on the paper, a title or a table, is no map.
    maps = _outline(maps & ~here, 1 / k, left, top)
    area = shapely.union_all([p for p in polygons(shapely.union_all([*parts, *gaps])) if p.intersects(maps)])
    hard = [g for g in things if g.length > 2 * DENT_MM * mm] + [
        g for cls, g in m.terrain.items() if cls not in (m.background_class, "building")]
    area = areal(area.union(_dents(area, hard, mm)).intersection(s.area).simplify(0.05 * mm))
    return area if 0 < area.area < s.area.area * (1 - 1e-6) else None


def _paper(m: MapModel, cfg: Config) -> tuple[np.ndarray, np.ndarray, np.ndarray, float] | None:
    """Of the whole sheet, in rows of points, True or False: where it is blank paper that the ball reaches, where something is
    drawn, and where the map is, or the maps; and the points per PDF point. None if there is no paper, or no map with an edge."""
    s = m.scene
    with pymupdf.open(s.path) as doc:
        page = doc[s.page_number]
        k = min(PX_PER_MM * PT_TO_MM, float(np.sqrt(MAX_PIXELS / (page.rect.width * page.rect.height))))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=False, annots=False)
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).astype(np.int16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    purple = np.minimum(r, b) - g > PURPLE * (255 - g)
    img = Image.fromarray((255 - rgb.min(axis=2) > INK) & ~purple)
    for p in [p for p in s.long_lines if cfg.classify(p)[0] == NORTH] + [c.prim for c in m.items if c.source == NORTH]:
        for ln in p.lines:
            ImageDraw.Draw(img).line([((x - s.page_origin[0]) * k, (y - s.page_origin[1]) * k) for x, y in ln.coords], fill=0,
                                     width=round(p.width_mm / PT_TO_MM * k) + 2)
    frames = [p.geom.buffer(1.5 / k) for p in s.frames if cfg.classify(p)[0] == "unclassified"]
    drawn = np.asarray(img) & ~_points(frames, k, *s.page_origin, img.size[::-1])
    ball = cfg.recognition.blank_width_mm / 2 / PT_TO_MM * k
    paper = _rolled(drawn, ball)
    if not paper.any():
        return None
    # The colours that only a map has, brown, yellow and green, tell it from the titles and the tables. Many of them here and there,
    # and what looked like paper is the wood that they stand in.
    signs = ((r - b > 60) & (g > b) | (g - r > 40) & (g - b > 20)) & ~purple
    lab, n = ndimage.label(~paper)
    much = ndimage.sum(signs, lab, np.arange(n + 1)) if n else np.zeros(1)
    maps = ((much > 0) & (much >= MAIN_SHARE * much.max()))[lab]
    loose = signs & (lab != much.argmax())
    if loose.any() and (paper & (ndimage.distance_transform_edt(~loose) < ball)).sum() > WOOD_SHARE * paper.sum():
        return None
    return paper, drawn, maps, k


def _rolled(drawn: np.ndarray, radius: float, start: np.ndarray | None = None) -> np.ndarray:
    """What a ball of ``radius`` points covers, rolling in without touching what is drawn: from outside the picture, or from
    where it is all in ``start``."""
    pad = int(radius) + 2
    lab, _ = ndimage.label(ndimage.distance_transform_edt(~np.pad(drawn, pad, constant_values=start is not None)) >= radius)  # its middle
    first = [lab[0, 0]] if start is None else np.unique(lab[np.pad(ndimage.distance_transform_edt(start) >= radius, pad)])
    return (ndimage.distance_transform_edt(~np.isin(lab, first[first != 0] if start is not None else first)) < radius)[pad:-pad, pad:-pad]


def _points(shapes: Iterable[BaseGeometry], k: float, left: float, top: float, shape: tuple[int, int]) -> np.ndarray:
    """The points of a picture that one of ``shapes`` covers: ``k`` to a PDF point, the first at ``left``, ``top``."""
    covered = np.zeros(shape, bool)
    for whole in shapes:
        img = Image.new("1", shape[::-1])
        for g in sorted(polygons(whole), key=lambda g: -shapely.Polygon(g.exterior).area):  # what is in the hole of another, after it
            for ring, fill in ((g.exterior, 1), *((hole, 0) for hole in g.interiors)):
                ImageDraw.Draw(img).polygon([((x - left) * k, (y - top) * k) for x, y in ring.coords], fill=fill)
        covered |= np.asarray(img)
    return covered


def _tidy(paper: np.ndarray, felt: np.ndarray, ball: float, mm: float) -> np.ndarray:
    """``paper``, with the white beside it that is none of the map's though the ball does not get there: behind lines that nobody
    feels, an outline or a contour that runs out, and in the corners. ``felt``: where the map has something; ``ball``: its radius,
    ``mm``: one, both in points."""
    things, _ = ndimage.label(felt, np.ones((3, 3)))

    def shallow(white: np.ndarray, between: bool) -> np.ndarray:
        """The parts of ``white`` that the paper gets to the bottom of, in POCKET_MM; ``between`` two things too, or not:
        there the white joins them."""
        lab, n = ndimage.label(white)
        if not n:
            return white
        got = ndimage.binary_dilation(paper, iterations=max(1, round(POCKET_MM * mm)), mask=paper | white)
        whole = ndimage.minimum(got, lab, np.arange(n + 1)).astype(bool)
        beside = np.unique(np.stack([ndimage.grey_dilation(lab, size=3)[felt], things[felt]]), axis=1)[0]
        whole &= between | (np.bincount(beside, minlength=n + 1) <= 1)
        whole[0] = False
        return whole[lab]
    paper = paper | shallow(_rolled(felt, ball, paper) & ~paper, between=True)
    left = ~felt & ~paper
    return paper | shallow(left & ~_opened(left, CORNER_MM / 2 * mm), between=False)


def _opened(mask: np.ndarray, radius: float) -> np.ndarray:
    """``mask`` without what is narrower than twice ``radius`` points."""
    return ndimage.distance_transform_edt(ndimage.distance_transform_edt(mask) < radius) < radius


def _outline(mask: np.ndarray, size: float, x0: float, y0: float) -> BaseGeometry:
    """The points that are True, as one shape: squares of ``size``, the first at ``x0``, ``y0``."""
    runs = []
    for row in np.flatnonzero(mask.any(axis=1)):
        ends = np.flatnonzero(np.diff(np.concatenate([[0], mask[row].astype(np.int8), [0]])))
        runs += [(a, row, b, row + 1) for a, b in zip(ends[::2], ends[1::2], strict=True)]
    return shapely.union_all(shapely.box(*(np.array(runs, float).reshape(-1, 4) * size + (x0, y0, x0, y0)).T))


def _dents(area: BaseGeometry, hard: list[BaseGeometry], mm: float) -> BaseGeometry:
    """Where the map ends in white ground, the ball leaves an arc between one drawn thing and the next: a scalloped edge, that
    says nothing. The shallow dents of ``area``: filled, the edge goes almost straight. Not along what is ``hard``, coloured
    ground or a wall: there it is where the map says, and a wood would be made up beside it."""
    follow = FOLLOW_MM * mm
    dents = [d for d in polygons(area.buffer(follow).buffer(-follow).difference(area)) if d.buffer(-DENT_MM / 2 * mm).is_empty]
    around = shapely.union_all(dents).buffer(mm)
    beside, near = (shapely.union_all([g.intersection(around) for g in gs]).buffer(0.1 * mm) for gs in (hard, [area]))
    return shapely.union_all([d for d in dents if d.boundary.intersection(beside).length
                              < HARD_SHARE * d.boundary.intersection(near).length])


def _without_strips(g: BaseGeometry, width: float) -> BaseGeometry:
    """``g`` without what is narrower than ``width``."""
    g = areal(g)
    return areal(g.intersection(g.buffer(-width / 2).buffer(0.525 * width, join_style="mitre")))
