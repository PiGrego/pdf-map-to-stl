"""Which thin black lines are not walls: the outlines of areas and the edges of paths.

The rules tell a wall from an outline by its width, measured on one map. On a map drawn or
printed larger the outlines are as wide as the thinnest walls of that map, and the two edges
of a path become two walls: by touch, an obstacle where one can walk. What is the same on
every map is that the lines around the buildings all have one width. So that width is
measured on the map itself, and

* a wall as thin as the lines around buildings is an outline;
* a short wall, a little wider, with paved ground beside it, is a dash of the edge of a path;
* short walls one after the other in a row, with gaps, are a dashed line: a path.

Settings: ``recognition.outline_width_mm`` and the four after it.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import numpy as np
import shapely
from scipy.spatial import cKDTree
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .config import TOLD, Config
from .scene import PT_TO_MM, Primitive, Scene, load_scene

NOTE = "as thin as the lines around buildings, so not a wall"
DASH_NOTE = "a dash along the edge of paved ground, so not a wall"
ROW_NOTE = "one of a row of dashes, so a path and not a wall"
BESIDE_MM = 0.06  # how far from a line's edge its two sides are looked at
STEP_MM = 0.3  # ...and how often along it
AROUND = 0.8  # a line with a building on one side along this much of it goes around it
MIN_LENGTH_MM = 60.0  # this much of such lines says how wide they are; a window with less asks the whole page
ROW_DASH_MM = 2.5  # the dashes of a path are at most so long
ROW_MIN = 3  # a dashed line has at least so many dashes in a row
ROW_SPAN_MM = 3.0  # ...and is at least so long
ROW_BENT = 0.95  # a dash whose ends are nearer than this times its length goes around a corner: a ruin, not a path
ROW_MAX_WIDTH_MM = 0.45  # ...and no wider: wider dashes are not paths
ROW_TOUCH_MM = 0.12  # closer ends touch: a corner, not a gap
ROW_STRAIGHT = 0.94  # the cosine of how much a dashed line may turn from one dash to the next
BLACK = 60  # every part of the colour is below this

_pages: dict[tuple, tuple[float, float]] = {}  # the whole page is read once


def beside(p: Primitive, area: BaseGeometry) -> tuple[float, float]:
    """Along how much of a line (0 to 1) there is ``area`` on exactly one of its two sides, and on
    at least one."""
    off = (p.width_mm / 2 + BESIDE_MM) / PT_TO_MM
    one = some = total = 0
    for line in p.lines:
        length = line.length
        t = np.linspace(0, length, max(1, int(length / (STEP_MM / PT_TO_MM))) + 2)[1:-1]
        at, a, b = (shapely.get_coordinates(shapely.line_interpolate_point(line, np.clip(t + d, 0, length)))
                    for d in (0.0, -0.1, 0.1))
        v = b - a
        n = np.column_stack([-v[:, 1], v[:, 0]]) / np.maximum(np.hypot(v[:, 0], v[:, 1]), 1e-9)[:, None] * off
        left, right = shapely.contains_xy(area, at + n), shapely.contains_xy(area, at - n)
        one, some = one + int((left != right).sum()), some + int((left | right).sum())
        total += len(t)
    return (one / total, some / total) if total else (0.0, 0.0)


def _black_lines(items) -> list:
    return [c for c in items if c.prim.kind == "stroke" and c.prim.lines and max(c.prim.rgb) < BLACK
            and c.source in ("barrier", "outline", "footpath") and c.isom != TOLD]


def _measure(items) -> tuple[float, float]:
    """(width of the lines around buildings, how much of them there is), both in mm on the page."""
    buildings = unary_union([c.prim.geom for c in items if c.source == "building" and c.prim.kind == "fill"])
    if buildings.is_empty:
        return 0.0, 0.0
    shapely.prepare(buildings)
    x0, y0, x1, y1 = buildings.bounds
    found: Counter = Counter()
    for c in _black_lines(items):
        a0, b0, a1, b1 = c.prim.geom.bounds if not c.prim.geom.is_empty else (x1 + 1, 0, 0, 0)
        if a0 <= x1 and a1 >= x0 and b0 <= y1 and b1 >= y0 and beside(c.prim, buildings)[0] >= AROUND:
            found[round(c.prim.width_mm, 2)] += sum(line.length for line in c.prim.lines) * PT_TO_MM
    return (found.most_common(1)[0][0], sum(found.values())) if found else (0.0, 0.0)


def outline_width(items, scene: Scene, cfg: Config, classify) -> float:
    """The width of the lines around this map's buildings, in mm on the page; 0 if unknown."""
    w = cfg.recognition.outline_width_mm
    if w != "auto":
        return float(w)
    width, length = _measure(items)
    if length >= MIN_LENGTH_MM or scene.window is None:
        return width if length >= MIN_LENGTH_MM else 0.0
    path = Path(scene.path)
    key = (str(path), path.stat().st_mtime, scene.page_number, tuple(cfg.sources))
    if key not in _pages:  # a park has few buildings: ask the whole page
        kept = cfg.size_scale_used, cfg.size_scale_note
        try:
            page = load_scene(scene.path, scene.page_number, None, cfg.smoothing.curve_step_mm)
            _pages[key] = _measure(classify(page, cfg))
        finally:
            cfg.size_scale_used, cfg.size_scale_note = kept
    width, length = _pages[key]
    return width if length >= MIN_LENGTH_MM else 0.0


def dash_rows(items, walls: list[int], cfg: Config) -> set[int]:
    """The walls that are dashes of a dashed line: short, of one width, each going on where the
    one before it stopped, after a gap."""
    rec = cfg.recognition
    ends, owner, way = [], [], []
    for i in walls:
        p = items[i].prim
        xy = np.array(p.lines[0].coords)
        if (len(p.lines) != 1 or p.extent_mm > ROW_DASH_MM or p.width_mm > ROW_MAX_WIDTH_MM or len(xy) < 2
                or np.hypot(*(xy[-1] - xy[0])) < ROW_BENT * p.lines[0].length):
            continue
        for end, inner in ((xy[0], xy[1]), (xy[-1], xy[-2])):
            ends.append(end)
            owner.append(i)
            way.append((end - inner) / (np.hypot(*(end - inner)) or 1.0))
    if not ends or not rec.dashed_gap_mm:
        return set()
    row = {i: i for i in owner}

    def first(i):
        while row[i] != i:
            row[i] = row[row[i]]
            i = row[i]
        return i

    for a, b in cKDTree(np.array(ends)).query_pairs(rec.dashed_gap_mm / PT_TO_MM):
        i, j = owner[a], owner[b]
        gap = ends[b] - ends[a]
        d = float(np.hypot(*gap))
        if i == j or d * PT_TO_MM < ROW_TOUCH_MM or abs(items[i].prim.width_mm - items[j].prim.width_mm) > 0.02:
            continue
        if way[a] @ gap > ROW_STRAIGHT * d and -(way[b] @ gap) > ROW_STRAIGHT * d:
            row[first(i)] = first(j)
    rows = defaultdict(list)
    for i in row:
        rows[first(i)].append(i)
    found = set()
    for members in rows.values():
        x0, y0, x1, y1 = shapely.total_bounds([ln for i in members for ln in items[i].prim.lines])
        if len(members) >= ROW_MIN and np.hypot(x1 - x0, y1 - y0) * PT_TO_MM >= ROW_SPAN_MM:
            found.update(members)
    return found


def not_walls(items, terrain: dict[str, BaseGeometry], scene: Scene, cfg: Config, classify) -> tuple[list, dict]:
    """The items, with the walls that are outlines or edges of paths as outlines; and what was
    found: the width of the outlines, and how many lines of each kind."""
    info = {"width_mm": 0.0, "outlines": 0, "dashes": 0, "rows": 0}
    walls = [i for i, c in enumerate(items) if c.source == "barrier" and c.prim.kind == "stroke" and c.prim.lines
             and max(c.prim.rgb) < BLACK and c.isom != TOLD]
    if not walls:
        return items, info
    width = info["width_mm"] = outline_width(items, scene, cfg, classify)
    rows = dash_rows(items, walls, cfg)
    rec, paved, out = cfg.recognition, terrain.get("paved"), list(items)
    if paved is not None:
        shapely.prepare(paved)
    for i in walls:
        c = items[i]
        p = c.prim
        if p.width_mm <= width * rec.outline_margin:
            kind, note, cls = "outlines", NOTE, "outline"
        elif (paved is not None and p.width_mm <= width * rec.path_dash_width and p.extent_mm <= rec.path_dash_mm
              and beside(p, paved)[1] >= 0.9):  # on both sides where it crosses another path
            kind, note, cls = "dashes", DASH_NOTE, "outline"
        elif i in rows:
            kind, note, cls = "rows", ROW_NOTE, rec.lone_dash_class
        else:
            continue
        shown = cfg.shown_as(cls)
        out[i] = replace(c, cls=shown or cls, isom=f"{c.isom}: {note}", role=cfg.role(shown) if shown else "ignore", source=cls)
        info[kind] += 1
    return out, info
