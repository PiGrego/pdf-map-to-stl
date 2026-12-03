"""Step 3: classify every primitive, then compute the visible terrain map: which
terrain class is on top at every point of the working area.

Pure vector painter's algorithm, run top-down: the visible part of a primitive is its
painted area minus everything painted later that covers it. Objects (walls, hedges,
trees) and ignored symbols (course, contours) do not take part, so they never cut
holes in the terrain underneath them.

Classes switched off in the settings are resolved here: a terrain class that is off
takes part as the class it merges into (canopy -> paved), an object class that is off
is ignored. ``Classified.source`` keeps the class the symbol rules gave.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from itertools import combinations

import numpy as np
from scipy.spatial import cKDTree
from shapely import STRtree
from shapely.geometry import MultiLineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .config import Config, estimate_size_scale
from .geometry import polygons
from .outlines import not_walls
from .scene import PT_TO_MM, Primitive, Scene


@dataclass
class Classified:
    prim: Primitive
    cls: str  # the class it is shown as on the model (``source`` unless switched off)
    isom: str
    role: str  # terrain | object | ignore, on the model
    source: str = ""  # the class the symbol rules gave


@dataclass
class MapModel:
    scene: Scene
    items: list[Classified]
    terrain: dict[str, BaseGeometry]  # visible terrain per class, PDF points
    objects: dict[str, list[Primitive]]  # object primitives per class
    background_class: str
    discs: list[tuple[str, BaseGeometry]] = field(default_factory=list)  # filled rings: (class, shape in PDF points)
    outlines: dict = field(default_factory=dict)  # thin lines that are not walls (outlines.py)


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def classify(scene: Scene, cfg: Config) -> list[Classified]:
    # Symbol sizes of this PDF relative to the map the rules were made on (recognition.size_scale).
    cfg.size_scale_used, cfg.size_scale_note = estimate_size_scale(cfg, scene.primitives)
    out = []
    for p in scene.primitives:
        source, isom = cfg.classify(p)
        shown = cfg.shown_as(source)
        out.append(Classified(p, shown or source, isom, cfg.role(shown) if shown else "ignore", source))
    return _stairs(_filled_rings(_lone_dashes(_course_halos(out, cfg), cfg), cfg), cfg)


RING_NOTE = "small closed ring, filled"
STAIRS = "stairs"
STAIRS_NOTE = "532 stairway: {n} steps side by side, between its sides"
DARK = 80  # black lines: no channel brighter than this
PARALLEL = 0.97  # steps: |cos| of the angle between two of them at least this
SAME_LENGTH = 0.25  # ...lengths within this share of each other
ALIGNED = 0.25  # ...ends in line: shifted along the step by at most this share of its length
SAME_WIDTH_MM = 0.02  # ...drawn equally wide, within this (page mm)
EVEN = 2.0  # ...the widest gap between neighbouring steps at most this many times the narrowest
SIDE_MM = 0.12  # an end of a step touches a side of the stairway (a line or a wall) within this (page mm)
SIDES = 0.75  # ...at least this share of the steps touch a side at both ends


def _straight(p: Primitive) -> tuple[np.ndarray, np.ndarray, float] | None:
    """(middle, direction, length) of a stroke drawn as one straight line, else None."""
    if p.kind != "stroke" or len(p.lines) != 1:
        return None
    a = np.asarray(p.lines[0].coords)
    v = a[-1] - a[0]
    length = float(np.hypot(*v))
    if length <= 0 or length < 0.95 * p.lines[0].length:
        return None
    return (a[0] + a[-1]) / 2, v / length, length


def _stairs(items: list[Classified], cfg: Config) -> list[Classified]:
    """The steps of a stairway (ISSprOM 532) are short black lines side by side: parallel,
    equally long and wide, ends in line, evenly spaced, each touching a side of the stairway
    (a thin line or a wall) at both ends. The rules take them as outlines (nothing on the
    model) or as walls: they take the class ``stairs``, a row of low ridges. Tags of a cliff
    are not touched at their outer end, a dashed line has no sides: neither is a stairway."""
    tc = cfg.classes.get(STAIRS)
    rec = cfg.recognition
    if tc is None or not tc.enabled or rec.stairs_min_steps < 2:
        return items
    max_len, max_gap = rec.stairs_max_step_mm / PT_TO_MM, rec.stairs_max_gap_mm / PT_TO_MM
    cand, shape = [], []
    for i, c in enumerate(items):
        p = c.prim
        if c.source not in rec.stairs_from or max(p.rgb) > DARK or p.extent_mm > rec.stairs_max_step_mm:
            continue
        s = _straight(p)
        if s is not None and 0.3 / PT_TO_MM <= s[2] <= max_len:
            cand.append(i)
            shape.append(s)
    if len(cand) < rec.stairs_min_steps:
        return items
    mid = np.array([s[0] for s in shape])
    parent = list(range(len(cand)))

    def root(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for a, b in cKDTree(mid).query_pairs(max_gap):
        (ma, ua, la), (mb, ub, lb) = shape[a], shape[b]
        d = mb - ma
        if (abs(ua @ ub) >= PARALLEL and abs(la - lb) <= SAME_LENGTH * max(la, lb) and abs(d @ ua) <= ALIGNED * la
                and abs(items[cand[a]].prim.width_mm - items[cand[b]].prim.width_mm) <= SAME_WIDTH_MM):
            parent[root(a)] = root(b)
    groups: dict[int, list[int]] = defaultdict(list)
    for k in range(len(cand)):
        groups[root(k)].append(k)
    groups = {r: g for r, g in groups.items() if len(g) >= rec.stairs_min_steps}
    if not groups:
        return items
    # The sides: every other black line (the outline of the stairway, a wall beside it).
    member = {cand[k] for g in groups.values() for k in g}
    sides = [ln for i, c in enumerate(items) if i not in member and c.prim.kind == "stroke" and max(c.prim.rgb) <= DARK
             for ln in c.prim.lines]
    tree = STRtree(sides) if sides else None
    near = SIDE_MM / PT_TO_MM
    out = list(items)
    shown = cfg.shown_as(STAIRS)
    for g in groups.values():
        u = shape[g[0]][1]
        normal = np.array([-u[1], u[0]])
        gaps = np.diff(np.sort([shape[k][0] @ normal for k in g]))
        if gaps.min() <= 0 or gaps.max() > EVEN * gaps.min():
            continue  # not evenly spaced
        if tree is None:
            continue
        ends = [Point(shape[k][0] + sign * shape[k][2] / 2 * shape[k][1]) for k in g for sign in (-1, 1)]
        touched = [len(tree.query(e, predicate="dwithin", distance=near)) > 0 for e in ends]
        both = sum(touched[2 * j] and touched[2 * j + 1] for j in range(len(g)))
        if both < SIDES * len(g):
            continue  # no sides: tags of a cliff, a dashed line, a pattern
        for k in g:
            c = items[cand[k]]
            out[cand[k]] = Classified(c.prim, shown or STAIRS, f"{c.isom}: {STAIRS_NOTE.format(n=len(g))}",
                                      cfg.role(shown) if shown else "ignore", STAIRS)
    return out


def _filled_rings(items: list[Classified], cfg: Config) -> list[Classified]:
    """A small closed ring of a ground class (``recognition.fill_rings``, at most
    ``fill_rings_max_mm`` across) is a point symbol: a fountain or a well, drawn as a blue
    circle or square. Taken as drawn it is a moat around whatever is painted under it (white
    forest, higher than the ground), so it is shown as a full disc."""
    rec = cfg.recognition
    out = list(items)
    for i, c in enumerate(items):
        p = c.prim
        if (p.kind != "stroke" or c.source not in rec.fill_rings or c.role != "terrain"
                or len(p.lines) != 1 or not p.lines[0].is_ring or p.extent_mm + p.width_mm > rec.fill_rings_max_mm):
            continue
        inside = Polygon(p.lines[0].coords)
        if not inside.is_valid or inside.area < RING_ROUND * inside.convex_hull.area:
            continue  # not a circle or a square: a small pond or a canal drawn with a line
        out[i] = replace(c, prim=replace(p, geom=unary_union([p.geom, inside])), isom=f"{c.isom}: {RING_NOTE}")
    return out


RING_ROUND = 0.95  # a ring fills at least this share of its convex hull


def _lone_dashes(items: list[Classified], cfg: Config) -> list[Classified]:
    """A class drawn as a cross (``shape = "cross"``) is two short strokes crossing in an X.
    A stroke its rule matched that is not an X by itself and that no other such stroke
    crosses is a dash of a dashed line (a small path, a fence tick), as rules that go by
    width alone cannot tell on maps with other line widths: it takes the class
    ``recognition.lone_dash_class``."""
    target = cfg.recognition.lone_dash_class
    if target not in cfg.classes:
        raise ValueError(f"recognition.lone_dash_class names an undefined class: {target!r}")
    cand = [i for i, c in enumerate(items) if c.prim.kind == "stroke" and c.prim.lines
            and c.source in cfg.classes and cfg.classes[c.source].shape == "cross"]
    if not cand:
        return items
    shapes = [MultiLineString([list(ln.coords) for ln in items[i].prim.lines]) for i in cand]
    tree = STRtree(shapes)
    shown = cfg.shown_as(target)
    out = list(items)
    for k, i in enumerate(cand):
        own = items[i].prim.lines
        if any(a.intersects(b) for a, b in combinations(own, 2)):
            continue  # an X drawn as one path
        if any(j != k for j in tree.query(shapes[k], predicate="intersects")):
            continue  # the other stroke of its X
        c = items[i]
        out[i] = Classified(c.prim, shown or target, f"{c.isom}: no stroke crosses it, so a dash of a line",
                            cfg.role(shown) if shown else "ignore", target)
    return out


WHITE = (255, 255, 255)
HALO_COVER = 0.1  # a halo is at least this much under a course symbol


def _course_halos(items: list[Classified], cfg: Config) -> list[Classified]:
    """White shapes painted after the whole map, under a course overprint that covers them
    in part, are halos of the overprint (around control numbers and lines), not white
    forest. Map programs draw the course on top of the map; a white area that some maps
    paint late, with no course symbol on it, stays what it is."""
    course = [c for c in items if c.source == "course"]
    others = [c.prim.seqno for c in items if c.source != "course" and c.prim.rgb != WHITE]
    if not course or not others or min(c.prim.seqno for c in course) < max(others):
        return items
    last_map = max(others)
    overprint = unary_union([c.prim.geom for c in course])
    shown = cfg.shown_as("course")

    def halo(c: Classified) -> bool:
        g = c.prim.geom
        return (c.prim.rgb == WHITE and c.prim.seqno > last_map and g.area > 0
                and g.intersection(overprint).area >= HALO_COVER * g.area)

    return [Classified(c.prim, shown or "course", "white halo of the course overprint (painted after the map)",
                       cfg.role(shown) if shown else "ignore", "course") if halo(c) else c for c in items]


def visible_terrain(items: list[Classified], page: BaseGeometry, background: str) -> dict[str, BaseGeometry]:
    terr = [c for c in items if c.role == "terrain"]
    geoms = [c.prim.geom for c in terr]
    bounds = np.array([g.bounds for g in geoms]) if geoms else np.zeros((0, 4))
    pieces: dict[str, list[BaseGeometry]] = defaultdict(list)
    for i in range(len(terr) - 1, -1, -1):
        g = geoms[i]
        later = np.arange(i + 1, len(terr))
        if later.size:
            b = bounds[later]
            x0, y0, x1, y1 = bounds[i]
            hit = later[(b[:, 0] <= x1) & (b[:, 2] >= x0) & (b[:, 1] <= y1) & (b[:, 3] >= y0)]
            occluders = [
                geoms[j]
                for j in hit
                # Darken blending only hides what is lighter than the new paint.
                if terr[j].prim.blend != "Darken" or _luminance(terr[j].prim.rgb) <= _luminance(terr[i].prim.rgb)
            ]
            if occluders:
                g = g.difference(unary_union(occluders))
        if not g.is_empty and g.area > 0:
            pieces[terr[i].cls].append(g)
    covered = unary_union(geoms) if geoms else Polygon()
    rest = page.difference(covered)
    if not rest.is_empty:
        pieces[background].append(rest)
    return {cls: unary_union(gs) for cls, gs in pieces.items()}


def _stairs_ground(items: list[Classified], cfg: Config, area: BaseGeometry) -> list[tuple[str, BaseGeometry]]:
    """The ground under a stairway, from its first step to its last, is the class
    ``recognition.stairs_ground`` (street): the steps are low ridges, and on the white of the
    stairway (forest on the map) or on green they would sink into the ground around them."""
    ground = cfg.recognition.stairs_ground
    steps = [c.prim.lines[0] for c in items if c.source == STAIRS and c.cls == STAIRS and c.role == "object"]
    if not ground or not steps:
        return []
    near = cfg.recognition.stairs_max_gap_mm / PT_TO_MM / 2  # neighbouring steps of one stairway meet
    out = []
    for piece in polygons(unary_union([ln.buffer(near) for ln in steps])):
        mine = [list(ln.coords) for ln in steps if ln.intersects(piece)]
        g = MultiLineString(mine).minimum_rotated_rectangle.intersection(area)
        if g.area > 0:
            out.append((ground, g))
    return out


def build_map(scene: Scene, cfg: Config, background_class: str = "forest") -> MapModel:
    """Classify the scene and compose the visible terrain. Unpainted paper counts as
    ``background_class`` (white = forest in ISOM)."""
    items = classify(scene, cfg)
    items = [replace(c, prim=replace(c.prim, geom=c.prim.geom.intersection(scene.area)))
             if c.isom.endswith(RING_NOTE) else c for c in items]
    terrain = visible_terrain(items, scene.area, background_class)
    items, outlines = not_walls(items, terrain, scene, cfg, classify)  # lines do not change the terrain
    discs = [(c.cls, c.prim.geom.intersection(terrain.get(c.cls, Polygon()))) for c in items if c.isom.endswith(RING_NOTE)]
    discs += _stairs_ground(items, cfg, scene.area)
    objects: dict[str, list[Primitive]] = defaultdict(list)
    for c in items:
        if c.role == "object":
            objects[c.cls].append(c.prim)
    return MapModel(scene, items, terrain, dict(objects), background_class,
                    [(cls, g) for cls, g in discs if not g.is_empty], outlines)
