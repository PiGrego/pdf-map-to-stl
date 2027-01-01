"""Which thin black lines are not walls: the outlines of areas and the edges of paths.

The rules tell a wall from an outline by its width, measured on one map. On a map drawn or
printed larger the outlines are as wide as the thinnest walls of that map, and the two edges
of a path become two walls: by touch, an obstacle where one can walk. What is the same on
every map is that the lines around the buildings all have one width. So that width is
measured on the map itself, and

* a wall as thin as the lines around buildings is an outline;
* a short wall, a little wider, with paved ground beside it, is a dash of the edge of a path;
* short walls one after the other in a row, with gaps, are a dashed line: a path. Two are enough
  when they are as the map standards draw the shortest path, and so is a line that the PDF
  itself holds in pieces.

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
BANK_NOTE = "along the water, as thin as its bank, so not a wall"
ROW_NOTE = "one of a row of dashes, so a path and not a wall"
BESIDE_MM = 0.06  # how far from a line's edge its two sides are looked at
STEP_MM = 0.3  # ...and how often along it
AROUND = 0.8  # a line with a building on one side along this much of it goes around it
MIN_LENGTH_MM = 60.0  # this much of such lines says how wide they are; a window with less asks the whole page
BANK_MM = 0.19  # the black edge of a river or a lake is 0.18 wide (ISOM and ISSprOM 301); walls are wider
BANK_SHARE = 0.8  # ...and has the water on one side for at least this much of its length: two such walls closed a canal between them
ROW_DASH_MM = 2.5  # the dashes of a path are at most so long
ROW_MIN = 3  # a dashed line has at least so many dashes in a row, its two ends too
ROW_SPAN_MM = 3.0  # ...and is at least so long
PAIR_GAP = (0.15, 0.35)  # shorter ones ("minimum length: two dashes", ISOM and ISSprOM 506): the gap this share of a dash
PAIR_EVEN = 0.06  # ...and every dash as long as the longest, or half of it, to this share
ROW_ENDS = ("dotted_line", "footpath")  # what the rules take the half dashes at the two ends for; more of them in a row are dots
ROW_BENT = 0.95  # a dash whose ends are nearer than this times its length, and that turns more than
ROW_TURN = 0.5  # ...this (the cosine), goes around a corner: a ruin, not a path
ROW_MAX_WIDTH_MM = 0.38  # no wider, on a map drawn at the size of the standards: the pieces of a wall between its gates are 0.4
DOT_MM = 1.0  # a black dot up to so wide on a line makes it a low wall (513.1), also in pieces: the parapet of a portico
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


def _dash(ln, longest_mm: float = ROW_DASH_MM) -> list[tuple[np.ndarray, np.ndarray]] | None:
    """The two ends of a line that can be a dash, each with the way it points; None if it is too long or turns a corner."""
    if not 0 < np.ptp(ln.coords, axis=0).max() * PT_TO_MM <= longest_mm:
        return None
    a, near_a, near_b, b = shapely.get_coordinates(shapely.line_interpolate_point(ln, (0.0, 0.1, 0.9, 1.0), normalized=True))
    ends = [(end, (end - inner) / (np.hypot(*(end - inner)) or 1.0)) for end, inner in ((a, near_a), (b, near_b))]
    return ends if -(ends[0][1] @ ends[1][1]) >= ROW_TURN or np.hypot(*(b - a)) >= ROW_BENT * ln.length else None


def _standard_dashes(lengths: list[float], gaps: list[float]) -> bool:
    """Whether these few dashes are as the map standards draw them: equally long (half as long at the ends), the gaps about
    a quarter as long."""
    full = max(lengths)
    whole = [abs(v - full) <= PAIR_EVEN * full for v in lengths]
    return ((sum(whole) >= 2 or len(lengths) >= ROW_MIN) and all(PAIR_GAP[0] * full <= g <= PAIR_GAP[1] * full for g in gaps)
            and all(w or abs(v - full / 2) <= PAIR_EVEN * full for w, v in zip(whole, lengths, strict=True)))


def _dots(items, widest_mm: float = DOT_MM) -> shapely.STRtree:
    """The middles of the black dots."""
    return shapely.STRtree([c.prim.geom.centroid for c in items if c.prim.kind == "fill" and max(c.prim.rgb) < BLACK
                            and np.ptp(np.reshape(c.prim.geom.bounds, (2, 2)), axis=0).max() * PT_TO_MM <= widest_mm])


def dash_rows(items, walls: list[int], cfg: Config) -> set[int]:
    """The walls that are dashes of a dashed line: short, of one width, each going on where the
    one before it stopped, after a gap. One dash is one line of the PDF, or one piece of it: some programs
    write a whole dashed path as one line (the map of a park, 27 December 2026)."""
    rec, mine, widest = cfg.recognition, set(walls), ROW_MAX_WIDTH_MM * cfg.size_scale_used
    ends, owner, way, dashes = [], [], [], []  # each end of a dash, its dash, which way it points; the dashes: (item, length)
    for i, c in enumerate(items):
        p = c.prim
        if i not in mine and not (c.source in ROW_ENDS and p.kind == "stroke" and p.lines and max(p.rgb) < BLACK):
            continue
        found = [_dash(ln, ROW_DASH_MM * cfg.enlarged) for ln in p.lines]
        if p.width_mm > widest or None in found:
            continue
        for ln, two in zip(p.lines, found, strict=True):
            for end, points in two:
                ends.append(end)
                owner.append(len(dashes))
                way.append(points)
            dashes.append((i, ln.length * PT_TO_MM))
    if not ends or not rec.dashed_gap_mm:
        return set()
    row = list(range(len(dashes)))

    def first(i):
        while row[i] != i:
            row[i] = row[row[i]]
            i = row[i]
        return i

    links, next_to = [], set()
    pairs = cKDTree(np.array(ends)).query_pairs(rec.dashed_gap_mm * cfg.enlarged / PT_TO_MM)
    for d, a, b in sorted((float(np.hypot(*(ends[b] - ends[a]))), a, b) for a, b in pairs):
        i, j = owner[a], owner[b]
        gap = ends[b] - ends[a]
        if (i == j or d * PT_TO_MM < ROW_TOUCH_MM * cfg.enlarged
                or abs(items[dashes[i][0]].prim.width_mm - items[dashes[j][0]].prim.width_mm) > 0.02):
            continue
        if way[a] @ gap > ROW_STRAIGHT * d and -(way[b] @ gap) > ROW_STRAIGHT * d:
            row[first(i)] = first(j)
            if not next_to & {a, b}:  # the nearest first: past a short dash, the one after it is near too
                links.append((i, d * PT_TO_MM))
                next_to |= {a, b}
    rows, gaps = defaultdict(list), defaultdict(list)
    for i in range(len(dashes)):
        rows[first(i)].append(i)
    for i, d in links:
        gaps[first(i)].append(d)
    at, dots, paths = np.array(ends).reshape(len(dashes), 4), _dots(items, DOT_MM * cfg.enlarged), set()
    for k, members in rows.items():
        if len(members) < 2:
            continue
        xy = at[members].reshape(-1, 2)
        long = np.hypot(*(xy.max(axis=0) - xy.min(axis=0))) * PT_TO_MM >= ROW_SPAN_MM * cfg.enlarged
        if sum(items[dashes[i][0]].source == "dotted_line" for i in members) > max(2, len(members) / 2):
            continue  # an underpass, and the wall at its mouth
        own = sorted({dashes[i][0] for i in members})
        if 2 * len(set(dots.query([items[i].prim.geom for i in own], predicate="intersects")[0])) >= len(own):
            continue  # a low wall in pieces
        if (len(members) >= ROW_MIN and long or len(own) == 1
                or _standard_dashes([dashes[i][1] for i in members], gaps[k])):
            paths.update(members)
    whole = defaultdict(list)
    for i, (item, _) in enumerate(dashes):
        whole[item].append(i in paths)
    return {item for item, in_a_row in whole.items() if item in mine and all(in_a_row)}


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
    rec, paved, water, out = cfg.recognition, terrain.get("paved"), terrain.get("water"), list(items)
    for area in (paved, water):
        if area is not None:
            shapely.prepare(area)
    for i in walls:
        c = items[i]
        p = c.prim
        if p.width_mm <= width * rec.outline_margin:
            kind, note, cls = "outlines", NOTE, "outline"
        elif water is not None and p.width_mm <= BANK_MM * cfg.size_scale_used and beside(p, water)[0] >= BANK_SHARE:
            kind, note, cls = "outlines", BANK_NOTE, "outline"
        elif (paved is not None and p.width_mm <= width * rec.path_dash_width and p.extent_mm <= rec.path_dash_mm * cfg.enlarged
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
