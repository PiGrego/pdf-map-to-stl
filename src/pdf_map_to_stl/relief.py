"""Slopes as terraces (optional, experimental): the ground rises one step at every contour.

Contour lines split the map into bands. Each band is raised ``relief.step_mm`` above
the band below it, like the "layer cake" relief of tactile and 3D maps, so a reader
feels a hill rise and a slope fall under the fingers. Everything on the ground (areas,
textures, walls, trees, water) moves up with its band.

How the bands are found, on the map as drawn:

1. **Contour lines**: strokes of the classes in ``relief.classes`` (the brown contour
   rule) at least ``relief.min_width_mm`` wide on the page, so dashed form lines are
   left out. Their pieces are joined; pieces shorter than 2 mm on the page are slope ticks.
2. **Bands**: contour lines are often interrupted where a path or a building crosses
   them. Every loose end is extended along its direction, up to ``relief.close_gaps_mm``
   on the page, until it meets another contour or the window's edge; ends near the
   window's edge are joined to it. The lines then split the window into bands.
3. **Which way is up**: a map does not print the height of each band, so it is inferred:
   the bands that hold water (lakes, canals: ``relief.low = "water"``) are the lowest,
   and the ground rises by one step at every contour crossed going away from them. A
   slope tick (a short stroke on a contour, pointing downhill) reverses that where it
   says so. This fits ground that slopes one way, with hills inside closed contours; it
   can be wrong for a valley between two hills without ticks, so check the result.

Two shapes (``relief.shape``):

* ``"steps"``: every band is flat, one step above the band below it (terraces).
* ``"smooth"``: a surface that passes through the contour lines. Each contour line has the
  height of the step it stands for (the higher band's level x ``relief.step_mm``); water
  is flat at its band's level; between two lines the ground rises evenly, like a soap
  film stretched between them (the Laplace equation on a grid, ``smooth_surface``). The
  surface is then rounded by ``relief.round_mm``, so the crease where it crosses a line
  becomes a curve. Beside water the ground leaves the water's height little by little, over
  ``relief.bank_mm``: a contour line that runs along a canal would otherwise be a cliff, and a
  cliff between two cells of the grid comes out as the teeth of a saw (14 December 2026). The top
  of a hill inside its last contour stays flat at that contour's height: the map does not say how
  much higher it goes.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import shapely
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union

from . import i18n
from .compose import MapModel
from .config import Config
from .geometry import polygons
from .scene import PT_TO_MM

MM = 1 / PT_TO_MM  # PDF points per mm on the page
TICK_MAX_MM = 2.0  # a contour piece shorter than this is a slope tick
SNAP_PT = 0.02  # contour pieces closer than this join into one line
EDGE_JOIN_MM = 0.5  # a line end this close to the window's edge is joined to it
JOIN_PAST_MM = 0.02  # every join goes this far past the line or edge it meets, so that the two always cross
MIN_BAND_MM2 = 1.0  # bands smaller than this (page mm²) are slivers between lines
MIN_WATER_MM2 = 4.0  # water smaller than this (fountains, wells) does not mark low ground
SURFACE_CELL_MM = 0.5  # smooth slopes: grid of the surface on the model (coarser on large plates)
SURFACE_MAX_CELLS = 300_000  # ...so that the grid has at most about this many cells
SHORE_CELLS = 1.5  # with a bank, the ground is as flat as the water this many cells past its edge: the edge is level


@dataclass
class Relief:
    bands: list[tuple[BaseGeometry, int]] = field(default_factory=list)  # (area in PDF points, level)
    lines: int = 0
    ticks: int = 0
    note: str = ""  # why there is no relief, if there is none
    whole: list[tuple[BaseGeometry, int]] = field(default_factory=list)  # relief.context_mm: every band of the larger area
    water: BaseGeometry = field(default_factory=Polygon)  # the water that marks low ground, PDF points
    asked_mm: float = 0.0  # relief.step_mm, where a lower step was used to stay under relief.max_height_mm (pipeline.fit_height)

    @property
    def levels(self) -> int:
        return max((lv for _, lv in self.bands), default=0)


@dataclass
class Surface:
    """Smooth slopes: how high the ground stands at each point of the map, on the model."""

    heights: np.ndarray  # mm above the flat plate, one value per cell; rows go up from y0
    x0: float  # model mm: the grid's lower-left corner
    y0: float
    cell: float  # side of a cell, mm
    area: BaseGeometry  # where the ground rises (the map), model mm
    top: float = 0.0  # the highest ground on the map, mm
    smooth: bool = False  # no cliffs in it (relief.bank_mm): read between the cells in curves
    _curves: np.ndarray | None = field(default=None, repr=False, compare=False)
    _bent: np.ndarray | None = field(default=None, repr=False, compare=False)  # where it bends (``bends``), kept
    mesh_mm: float = 0.3  # where the ground bends, the model's triangles are halved down to about this side...
    accuracy_mm: float = 0.015  # ...until the model is this near to the surface

    def at(self, x, y) -> np.ndarray:
        """The height at model points (x, y arrays), between the cell centres: in curves (cubic) where the
        ground has no cliff, so the cells are not seen on a steep bank; else in straight lines, which do not
        swing past the cliff."""
        col = (np.asarray(x, float) - self.x0) / self.cell - 0.5
        row = (np.asarray(y, float) - self.y0) / self.cell - 0.5
        at = [np.atleast_1d(row), np.atleast_1d(col)]
        if not self.smooth:
            return ndimage.map_coordinates(self.heights, at, order=1, mode="nearest")
        if self._curves is None:
            self._curves = ndimage.spline_filter(self.heights, order=3, mode="nearest")
        return np.clip(ndimage.map_coordinates(self._curves, at, order=3, mode="nearest", prefilter=False), 0.0, None)


    def bends(self, box_lo: np.ndarray, box_hi: np.ndarray, eps: float = 2e-4) -> np.ndarray:
        """For each rectangle (``box_lo``, ``box_hi``: n x 2 model points), whether the ground bends
        anywhere in it; where it does not, one flat triangle follows it exactly."""
        if self._bent is None:
            h = np.pad(self.heights, 1, mode="edge")
            bent = ((np.abs(h[2:, 1:-1] - 2 * h[1:-1, 1:-1] + h[:-2, 1:-1]) > eps)
                    | (np.abs(h[1:-1, 2:] - 2 * h[1:-1, 1:-1] + h[1:-1, :-2]) > eps)
                    | (np.abs(h[2:, 2:] - h[2:, :-2] - h[:-2, 2:] + h[:-2, :-2]) > 4 * eps))
            self._bent = np.pad(bent.astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))  # sums over rectangles
        rows, cols = self.heights.shape
        origin = np.array([self.x0, self.y0])
        lo = np.floor((box_lo - origin) / self.cell - 1.0).astype(int)
        hi = np.ceil((box_hi - origin) / self.cell + 1.0).astype(int)
        c0, c1 = np.clip(lo[:, 0], 0, cols), np.clip(hi[:, 0], 0, cols)
        r0, r1 = np.clip(lo[:, 1], 0, rows), np.clip(hi[:, 1], 0, rows)
        return self._bent[r1, c1] - self._bent[r0, c1] - self._bent[r1, c0] + self._bent[r0, c0] > 0


def low_water(m: MapModel) -> BaseGeometry:
    """Water large enough to mark low ground (lakes, ponds, canals; not fountains), in PDF points."""
    return unary_union([g for c in m.items if c.cls == "water" for g in polygons(c.prim.geom)
                        if g.area > MIN_WATER_MM2 * MM**2])


def _shifted(a: np.ndarray, dr: int, dc: int, fill) -> np.ndarray:
    """``a`` moved by one cell, so each cell sees its neighbour at (dr, dc); ``fill`` beyond the edge."""
    out = np.full_like(a, fill)
    rows, cols = a.shape
    out[max(-dr, 0):rows - max(dr, 0), max(-dc, 0):cols - max(dc, 0)] = a[max(dr, 0):rows - max(-dr, 0), max(dc, 0):cols - max(-dc, 0)]
    return out


NEIGHBOURS = ((1, 0), (-1, 0), (0, 1), (0, -1))
PULL = 1e-4  # a free patch with no fixed edge stays at its band's height (keeps the equations solvable)


def smooth_surface(bands: list[tuple[BaseGeometry, float]], area: BaseGeometry, water: BaseGeometry,
                   round_mm: float, mesh_mm: float = 0.3, show: BaseGeometry | None = None, bank_mm: float = 0.0,
                   accuracy_mm: float = 0.015) -> Surface | None:
    """The smooth ground through the contour lines (``relief.shape = "smooth"``), on the model.

    ``bands`` are the bands with the height of their level (mm), ``area`` the map, ``water``
    the lakes and canals, all in model mm. Where a band meets a lower band (a contour line)
    the ground is held at the band's height, and water is held flat at its band's height.
    Every other cell takes the mean of its four neighbours (the Laplace equation), so the
    ground rises evenly from one contour line to the next. Then the surface is rounded by a
    Gaussian blur of ``round_mm / 2`` (0 = not rounded), and water is made flat again. With
    ``bank_mm`` the ground beside water starts at the water's height and reaches its own over that
    distance, in a curve: no cliff along a canal.
    ``show`` is the part of ``area`` that the plate shows (default: all of it): the surface
    is worked out on the whole area, so a piece of a map slopes as the whole map does, then
    lowered so that the lowest ground the plate shows is at 0."""
    bands = [(g, z) for g, z in bands if not g.is_empty]
    if not bands or area.is_empty:
        return None
    x0, y0, x1, y1 = area.bounds
    cell = max(SURFACE_CELL_MM, math.sqrt((x1 - x0) * (y1 - y0) / SURFACE_MAX_CELLS))
    nx, ny = math.ceil((x1 - x0) / cell) + 1, math.ceil((y1 - y0) / cell) + 1
    gx, gy = np.meshgrid(x0 + (np.arange(nx) + 0.5) * cell, y0 + (np.arange(ny) + 0.5) * cell)
    level = np.full((ny, nx), np.nan)
    for g, z in bands:
        bx0, by0, bx1, by1 = g.bounds
        c0, c1 = max(int((bx0 - x0) / cell) - 1, 0), min(int((bx1 - x0) / cell) + 2, nx)
        r0, r1 = max(int((by0 - y0) / cell) - 1, 0), min(int((by1 - y0) / cell) + 2, ny)
        shapely.prepare(g)
        hit = shapely.contains_xy(g, gx[r0:r1, c0:c1], gy[r0:r1, c0:c1])
        level[r0:r1, c0:c1][hit] = z
    inside = shapely.contains_xy(area, gx, gy)
    known = ~np.isnan(level)
    if not (inside & known).any():
        return None
    # Cells between bands (slivers, line widths) take the height of the nearest band.
    near = ndimage.distance_transform_edt(~known, return_distances=False, return_indices=True)
    level = level[near[0], near[1]]
    wet = inside & (shapely.contains_xy(water, gx, gy) if not water.is_empty else False)

    # Fixed cells: water, and the edge of a band towards lower ground (a contour line).
    edge = np.zeros_like(inside)
    for dr, dc in NEIGHBOURS:
        edge |= _shifted(inside, dr, dc, False) & (_shifted(level, dr, dc, np.inf) < level - 1e-9)
    fixed = inside & (wet | edge)
    free = inside & ~fixed
    h = np.where(inside, level, 0.0)
    n = int(free.sum())
    if n:
        index = np.full(level.shape, -1)
        index[free] = np.arange(n)
        diag, rhs = np.full(n, PULL), PULL * level[free]
        rows, cols = [np.arange(n)], [np.arange(n)]
        for dr, dc in NEIGHBOURS:
            nb_in, nb_index, nb_h = _shifted(inside, dr, dc, False), _shifted(index, dr, dc, -1), _shifted(h, dr, dc, 0.0)
            near_free = free & nb_in
            diag += near_free[free]
            to_free = near_free & (nb_index >= 0)
            rows.append(index[to_free])
            cols.append(nb_index[to_free])
            to_fixed = near_free & (nb_index < 0)
            np.add.at(rhs, index[to_fixed], nb_h[to_fixed])
        vals = np.concatenate([diag] + [np.full(len(r), -1.0) for r in rows[1:]])
        a = coo_matrix((vals, (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)).tocsc()
        h[free] = spsolve(a, rhs)
    if round_mm > 0:
        sigma = round_mm / 2 / cell
        weight = ndimage.gaussian_filter(inside.astype(float), sigma)
        blurred = ndimage.gaussian_filter(np.where(inside, h, 0.0), sigma)
        h = np.where(inside, blurred / np.maximum(weight, 1e-9), h)
        h[wet] = level[wet]  # water stays flat
    if bank_mm > 0 and wet.any():
        away, shore = ndimage.distance_transform_edt(~wet, return_indices=True)
        share = np.clip((away - SHORE_CELLS) * cell / bank_mm, 0.0, 1.0)
        share = share * share * (3 - 2 * share)  # level at the water, level again where it joins the ground
        low = level[shore[0], shore[1]]
        h = np.where(inside, low + (h - low) * share, h)
    # Beyond the map's edge, the nearest value inside: the edge is sampled without dropping.
    near = ndimage.distance_transform_edt(~inside, return_distances=False, return_indices=True)
    h = h[near[0], near[1]]
    show = area if show is None else show
    shown = shapely.contains_xy(show, gx, gy)
    if shown.any():  # the lowest ground the plate shows is the plate itself: no wall at the map's edge for nothing
        h = h - float(h[shown].min())
    h = np.clip(h, 0.0, None)
    top = float(h[shown].max()) if shown.any() else 0.0
    return Surface(h, x0, y0, cell, show, top, mesh_mm=mesh_mm, accuracy_mm=accuracy_mm,
                   smooth=round_mm > 0 and (bank_mm > 0 or not wet.any()))


def clip_relief(r: Relief, window: BaseGeometry) -> Relief:
    """The relief of a larger area (``relief.context_mm``), cut to the plate's window: the
    bands keep the levels worked out on the whole area, and the lowest band left is level 0."""
    if not r.bands:
        return r
    bands = []
    for g, lv in r.bands:
        pieces = [p for p in polygons(g.intersection(window)) if p.area > MIN_BAND_MM2 * MM**2]
        if pieces:
            bands.append((unary_union(pieces), lv))
    if not bands:
        return Relief(lines=r.lines, ticks=r.ticks, note=i18n.t("relief.no_bands"))
    low = min(lv for _, lv in bands)
    return Relief([(g, lv - low) for g, lv in bands], r.lines, r.ticks,
                  whole=[(g, lv - low) for g, lv in r.bands], water=r.water)


def _contours(m: MapModel, cfg: Config) -> tuple[list[LineString], list[LineString]]:
    """Contour lines (joined, clipped to the window) and slope ticks."""
    r = cfg.relief
    pieces = [ln for c in m.items if c.source in r.classes and c.prim.kind == "stroke"
              and c.prim.width_mm >= r.min_width_mm for ln in c.prim.lines]
    if not pieces:
        return [], []
    merged = shapely.line_merge(shapely.set_precision(unary_union(pieces), SNAP_PT))
    joined = [g for g in getattr(merged, "geoms", [merged]) if g.geom_type == "LineString"]
    ticks = [ln for ln in joined if ln.length < TICK_MAX_MM * MM and not ln.is_closed]
    lines = []
    for ln in joined:
        if ln.length < TICK_MAX_MM * MM and not ln.is_closed:
            continue
        clipped = ln.intersection(m.scene.area)
        lines += [g for g in getattr(clipped, "geoms", [clipped]) if g.geom_type == "LineString" and g.length > 0]
    return lines, ticks


def _close_gaps(lines: list[LineString], window: BaseGeometry, limit: float) -> list[LineString]:
    """Short segments that join each loose line end to the next line or the window's edge."""
    edge = window.exterior if window.geom_type == "Polygon" else window.boundary
    network = unary_union(lines + [edge])
    out = []
    for ln in lines:
        if ln.is_closed or len(ln.coords) < 2:
            continue
        for end, prev in ((ln.coords[-1], ln.coords[-2]), (ln.coords[0], ln.coords[1])):
            p = Point(end)
            if p.distance(edge) < EDGE_JOIN_MM * MM:
                q = edge.interpolate(edge.project(p))
                d = np.subtract(q.coords[0], end) if p.distance(q) > 1e-9 else np.subtract(end, prev)
                out += _past(end, q.coords[0], d)
                continue
            d = np.subtract(end, prev)
            n = float(np.hypot(*d))
            if n == 0:
                continue
            u = d / n
            ray = LineString([tuple(np.add(end, u * 0.02 * MM)), tuple(np.add(end, u * limit))])
            hit = ray.intersection(network)
            if hit.is_empty:
                continue  # nothing within reach: the gap stays open
            points = [g for g in getattr(hit, "geoms", [hit]) if g.geom_type == "Point"] or [hit.representative_point()]
            q = min(points, key=p.distance)
            out += _past(end, q.coords[0], d)
    return out


def _past(end, q, d) -> list[LineString]:
    """A join from ``end`` to the point ``q`` of a line or of the window's edge, going ``JOIN_PAST_MM`` past it
    in the direction ``d``. A join that stops on the line can miss it by a rounding error: then the two do not
    meet, the contour does not split the window and two bands become one (the Giardini Margherita, 6 December
    2026: one step instead of three). Crossing it, they always meet; the bit past it is a loose end, left out
    of the bands like the others."""
    n = float(np.hypot(*d))
    if n == 0:
        return []
    return [LineString([end, tuple(np.add(q, np.divide(d, n) * JOIN_PAST_MM * MM))])]


def find_relief(m: MapModel, cfg: Config) -> Relief:
    """The bands between contour lines, each with its level (0 = lowest)."""
    r = cfg.relief
    window = m.scene.area
    lines, ticks = _contours(m, cfg)
    if not lines:
        return Relief(note=i18n.t("relief.no_contours"))
    joins = _close_gaps(lines, window, r.close_gaps_mm * MM)
    edge = window.exterior if window.geom_type == "Polygon" else window.boundary
    bands = [b for b in polygonize(unary_union(lines + joins + [edge]))
             if b.area > MIN_BAND_MM2 * MM**2 and window.contains(b.representative_point())]
    if len(bands) < 2:
        return Relief(lines=len(lines), ticks=len(ticks), note=i18n.t("relief.no_bands"))

    # Which bands meet along which contour line.
    tree = shapely.STRtree(bands)
    neighbours: dict[int, set[tuple[int, int]]] = {i: set() for i in range(len(bands))}
    for li, ln in enumerate(lines):
        zone = ln.buffer(0.05 * MM)
        touching = [j for j in tree.query(ln.buffer(0.3 * MM), predicate="intersects")
                    if bands[j].boundary.intersection(zone).length > 0.5 * MM]
        for a in touching:
            for b in touching:
                if a != b:
                    neighbours[a].add((b, li))

    # Slope ticks: the band a tick points into is the lower one across its contour.
    lower: set[tuple[int, int]] = set()  # (line, band) pairs
    for t in ticks:
        a, b = Point(t.coords[0]), Point(t.coords[-1])
        li = min(range(len(lines)), key=lambda i: lines[i].distance(t))
        if lines[li].distance(t) > 0.2 * MM:
            continue
        tip = b if lines[li].distance(a) < lines[li].distance(b) else a
        for j in tree.query(tip, predicate="intersects"):
            lower.add((li, j))

    # Levels: 0 where the water is, one step up for every contour crossed away from it.
    water = low_water(m)
    seeds = [i for i, b in enumerate(bands) if not water.is_empty and b.intersects(water)]
    if not seeds:
        return Relief(lines=len(lines), ticks=len(ticks),
                      note=i18n.t("relief.no_water"))
    level = {i: 0 for i in seeds}
    queue = deque(seeds)
    while queue:
        a = queue.popleft()
        for b, li in sorted(neighbours[a]):
            if b in level:
                continue
            level[b] = level[a] - 1 if (li, b) in lower else level[a] + 1
            queue.append(b)
    low = min(level.values())
    out = [(bands[i], lv - low) for i, lv in level.items()]
    return Relief(out, len(lines), len(ticks), water=water)
