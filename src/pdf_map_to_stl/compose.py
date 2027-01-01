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
import shapely
from scipy.spatial import cKDTree
from shapely import STRtree
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .config import NOT_SHOWN, RAILWAY, TOLD, Config, estimate_size_scale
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
    fountains: list[tuple[str, BaseGeometry]] = field(default_factory=list)  # rings shown as fountains (Config.fountain)
    lines: list[tuple[str, BaseGeometry]] = field(default_factory=list)  # ground drawn as a line (generalize.no_texture_on_lines)
    outline_lines: list = field(default_factory=list)  # centrelines of the thin black outlines, PDF points: the frame of meadow and wood


def _luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def classify(scene: Scene, cfg: Config) -> list[Classified]:
    # The rules of this PDF's maker join the others ([[symbol]] maker): Config.rules_in_use.
    cfg.maker_used = scene.maker
    # Symbol sizes of this PDF relative to the map the rules were made on (recognition.size_scale).
    cfg.size_scale_used, cfg.size_scale_note = estimate_size_scale(cfg, scene.primitives)
    out = []
    for p in scene.primitives:
        source, isom = cfg.classify(p)
        if p.kind == "pattern" and source == "unclassified":
            continue  # what is painted under it shows, as if it were not there
        shown = cfg.shown_as(source)
        out.append(Classified(p, shown or source, isom, cfg.role(shown) if shown else "ignore", source))
    out = _north_pieces(_course_halos(_sheet_frames(out, scene), cfg), scene, cfg)
    out = _lone_dashes(_object_signs(_railways(out, scene, cfg), cfg), cfg)
    return _stairs(_filled_rings(_water_signs(_symbol_discs(out, cfg), cfg), cfg), cfg)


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


def _short_lines(items: list[Classified], sources, max_mm: float) -> tuple[list[int], list]:
    """The black lines drawn straight, 0.3 mm to ``max_mm`` long on the page, that the rules
    took as one of ``sources``: their places in ``items`` and their (middle, direction, length)."""
    cand, shape = [], []
    for i, c in enumerate(items):
        p = c.prim
        if c.source not in sources or max(p.rgb) > DARK or p.extent_mm > max_mm:
            continue
        s = _straight(p)
        if s is not None and 0.3 / PT_TO_MM <= s[2] <= max_mm / PT_TO_MM:
            cand.append(i)
            shape.append(s)
    return cand, shape


def _side_by_side(items: list[Classified], cand: list[int], shape: list, max_gap_mm: float, min_n: int,
                  parallel: float = PARALLEL) -> list[list[int]]:
    """Rows of at least ``min_n`` short lines side by side (places in ``cand``): each at most
    ``max_gap_mm`` from the next and parallel to it (|cos| at least ``parallel``), equally long
    and wide, ends in line."""
    if len(cand) < min_n:
        return []
    mid = np.array([s[0] for s in shape])
    parent = list(range(len(cand)))

    def root(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for a, b in cKDTree(mid).query_pairs(max_gap_mm / PT_TO_MM):
        (ma, ua, la), (mb, ub, lb) = shape[a], shape[b]
        d = mb - ma
        if (abs(ua @ ub) >= parallel and abs(la - lb) <= SAME_LENGTH * max(la, lb) and abs(d @ ua) <= ALIGNED * la
                and abs(items[cand[a]].prim.width_mm - items[cand[b]].prim.width_mm) <= SAME_WIDTH_MM):
            parent[root(a)] = root(b)
    groups: dict[int, list[int]] = defaultdict(list)
    for k in range(len(cand)):
        groups[root(k)].append(k)
    return [g for g in groups.values() if len(g) >= min_n]


def _ends_touch(items: list[Classified], cand: list[int], shape: list, rows: list[list[int]]) -> list[list[tuple[bool, bool]]]:
    """For every line of every row: does each of its two ends touch another black line (one
    that is not in a row), within SIDE_MM of its edge (a thick wall is wide)?"""
    member = {cand[k] for g in rows for k in g}
    others = [c.prim.geom for i, c in enumerate(items) if i not in member and c.prim.kind == "stroke" and max(c.prim.rgb) <= DARK]
    tree = STRtree(others) if others else None
    near = SIDE_MM / PT_TO_MM
    out = []
    for g in rows:
        ends = [[Point(shape[k][0] + sign * shape[k][2] / 2 * shape[k][1]) for sign in (-1, 1)] for k in g]
        out.append([tuple(tree is not None and len(tree.query(e, predicate="dwithin", distance=near)) > 0 for e in pair)
                    for pair in ends])
    return out


def _stairs(items: list[Classified], cfg: Config, street: BaseGeometry | None = None) -> list[Classified]:
    """The steps of a stairway (ISSprOM 532) are short black lines side by side: parallel,
    equally long and wide, ends in line, evenly spaced, each touching a side of the stairway
    (a thin line or a wall) at both ends. The rules take them as outlines (nothing on the
    model) or as walls: they take the class ``stairs``, a row of low ridges. Tags of a cliff
    are not touched at their outer end, a dashed line has no sides: neither is a stairway.
    With ``street`` (the ground one walks on, once it is known): the flights on it with one step less
    than asked, where a wall at the top or the foot is the last step."""
    tc = cfg.classes.get(STAIRS)
    rec = cfg.recognition
    if tc is None or not tc.enabled or rec.stairs_min_steps < 2:
        return items
    cand, shape = _short_lines(items, rec.stairs_from, rec.stairs_max_step_mm * cfg.enlarged)
    least = rec.stairs_min_steps if street is None else max(2, rec.stairs_min_steps - 1)
    rows = _side_by_side(items, cand, shape, rec.stairs_max_gap_mm * cfg.enlarged, least)
    if not rows:
        return items
    black = [ln for c in items if c.prim.kind == "stroke" and max(c.prim.rgb) <= DARK for ln in c.prim.lines]
    tree = STRtree(black)
    out = list(items)
    shown = cfg.shown_as(STAIRS)
    hidden = _painted_over(items, [cand[k] for g in rows for k in g])
    for row, ends in zip(rows, _ends_touch(items, cand, shape, rows)):
        g = [k for k in row if cand[k] not in hidden]
        touch = [e for k, e in zip(row, ends) if cand[k] not in hidden]
        if len(g) < least:
            continue
        u = shape[g[0]][1]
        normal = np.array([-u[1], u[0]])
        gaps = np.diff(np.sort([shape[k][0] @ normal for k in g]))
        if gaps.min() <= 0 or gaps.max() > EVEN * gaps.min():
            continue  # not evenly spaced
        if len(g) < rec.stairs_min_steps:
            under = unary_union([items[cand[k]].prim.lines[0] for k in g]).convex_hull
            if not (all(a and b for a, b in touch) and under.intersection(street).area >= 0.95 * under.area
                    and _closed([shape[k] for k in g], float(gaps.max()), black, tree)):
                continue
        if sum(a and b for a, b in touch) < SIDES * len(g):
            continue  # no sides: tags of a cliff, a dashed line, a pattern
        for k in g:
            c = items[cand[k]]
            out[cand[k]] = Classified(c.prim, shown or STAIRS, f"{c.isom}: {STAIRS_NOTE.format(n=len(g))}",
                                      cfg.role(shown) if shown else "ignore", STAIRS)
    return out


BENT_NOTE = "532 stairway: {n} steps one beside the other, bent or of different lengths"
BENT_GAP_MM = 0.7  # bent steps: this far from the next at most (page mm)...
BENT_LEAST_MM = 0.2  # ...and at least
BENT_EVEN = 1.6  # ...the widest gap between neighbouring steps at most this many times the narrowest
BENT_SAME = 0.5  # ...a step at least this share as long as the one it goes along
BENT_STEP_MM = 0.8  # ...and at least this long
FAINT_MM = 0.06  # thinner lines are not drawn to be seen


def _unfolded(ln: LineString) -> list[LineString]:
    """The line cut where it turns back on itself: on some maps the outermost and the innermost step are one line."""
    xy = np.asarray(ln.coords)
    out, start = [], 0
    for i in range(1, len(xy) - 1):
        a, b = xy[i] - xy[i - 1], xy[i + 1] - xy[i]
        if a @ b < -0.7 * np.hypot(*a) * np.hypot(*b):
            out.append(LineString(xy[start:i + 1]))
            start = i
    return [*out, LineString(xy[start:])]


def _painted_over(items: list[Classified], which: list[int]) -> set[int]:
    """Of these lines, those that cannot be seen on the map: an area, or the wide line of a path, painted after them
    covers most of them."""
    fills = [(c.prim.seqno, c.prim.geom) for c in items
             if c.prim.kind != "dots" and c.prim.blend == "Normal" and max(c.prim.rgb) > DARK]
    if not fills or not which:
        return set()
    tree, out = STRtree([g for _, g in fills]), set()
    for i in which:
        p = items[i].prim
        line = unary_union(p.lines)
        over = [fills[j][1] for j in tree.query(line, predicate="intersects") if fills[j][0] > p.seqno]
        if over and line.difference(unary_union(over)).length < 0.5 * line.length:
            out.add(i)
    return out


def _bent_steps(items: list[Classified], street: BaseGeometry, cfg: Config) -> list[Classified]:
    """Steps that are not the straight rungs of ``_stairs`` (``recognition.stairs_bent``): the steps round a church or a
    monument, or that fan out at a corner, drawn as bent lines, or as lines of different lengths, one beside the other
    (the basilica of San Petronio, the corners beside the Neptune in Bologna: "sono scomparse anche le scale", 14 December
    2026). At least ``stairs_min_steps`` thin black lines, evenly spaced, with nothing but walked-on ground between them.
    Not the lanes of a road, whose lines are dashed or have white between them, nor a pattern or the tags of a cliff,
    equal straight lines that touch no sides."""
    rec = cfg.recognition
    tc = cfg.classes.get(STAIRS)
    if tc is None or not tc.enabled or rec.stairs_min_steps < 2 or not rec.stairs_bent:
        return items
    lines, owner = [], []
    for i, c in enumerate(items):
        p = c.prim
        if (c.source in rec.stairs_from and p.kind == "stroke" and max(p.rgb) <= DARK and p.width_mm >= FAINT_MM
                and len(p.lines) == 1 and not p.lines[0].is_ring):
            for ln in _unfolded(p.lines[0]):
                if ln.length * PT_TO_MM >= BENT_STEP_MM:
                    lines.append(ln)
                    owner.append(i)
    if len(lines) < rec.stairs_min_steps:
        return items
    far = BENT_GAP_MM / PT_TO_MM
    tree, parent = STRtree(lines), list(range(len(lines)))
    gaps: dict[int, float] = {}  # the gap to the nearest neighbour

    def root(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for a, ln in enumerate(lines):
        along = shapely.line_interpolate_point(ln, np.linspace(0, ln.length, max(6, int(ln.length * PT_TO_MM / 0.2))))
        for b in tree.query(ln, predicate="dwithin", distance=far):
            other = lines[b]
            if (a == b or other.length < ln.length * 0.999 or ln.length < BENT_SAME * other.length
                    or abs(items[owner[a]].prim.width_mm - items[owner[b]].prim.width_mm) > SAME_WIDTH_MM):
                continue
            d = shapely.distance(along, other)
            gap = float(np.median(d))
            if np.quantile(d, 0.85) <= far and gap * PT_TO_MM >= BENT_LEAST_MM:
                parent[root(a)] = root(int(b))
                for k in (a, int(b)):
                    gaps[k] = min(gaps.get(k, gap), gap)
    groups: dict[int, list[int]] = defaultdict(list)
    for k in gaps:
        groups[root(k)].append(k)
    groups = {r: g for r, g in groups.items() if len(g) >= rec.stairs_min_steps}
    if not groups:
        return items
    tips = np.array([c for ln in lines for c in (ln.coords[0], ln.coords[-1])])
    near_tips = cKDTree(tips)
    black = [(i, ln) for i, c in enumerate(items) if c.prim.kind == "stroke" and max(c.prim.rgb) <= DARK for ln in c.prim.lines]
    sides = STRtree([ln for _, ln in black])

    def dashed(k: int, mine: set[int]) -> bool:
        """Another line goes on where this one stops."""
        xy = np.asarray(lines[k].coords)
        for tip, inner in ((xy[0], xy[1]), (xy[-1], xy[-2])):
            way = (tip - inner) / (np.hypot(*(tip - inner)) or 1.0)
            for t in near_tips.query_ball_point(tip, rec.dashed_gap_mm * cfg.enlarged / PT_TO_MM):
                d = tips[t] - tip
                if t // 2 not in mine and np.hypot(*d) * PT_TO_MM >= 0.05 and d @ way >= 0.9 * np.hypot(*d):
                    return True
        return False

    def touches(tip, mine: set[int]) -> bool:
        near = sides.query(Point(tip), predicate="dwithin", distance=SIDE_MM / PT_TO_MM)
        return any(black[j][0] not in mine for j in near)

    out = list(items)
    shown = cfg.shown_as(STAIRS)
    hidden = _painted_over(items, sorted({owner[k] for g in groups.values() for k in g}))
    for group in groups.values():
        g = [k for k in group if owner[k] not in hidden]
        if len(g) < rec.stairs_min_steps:
            continue
        widest = max(gaps[k] for k in g)
        if widest > BENT_EVEN * min(gaps[k] for k in g) or any(dashed(k, set(g)) for k in g):
            continue
        steps = [lines[k] for k in g]
        between = _between(steps, widest).difference(unary_union([ln.buffer(SIDE_MM / PT_TO_MM) for ln in steps]))
        if between.is_empty or between.intersection(street).area < 0.95 * between.area:
            continue
        mine = {owner[k] for k in g}
        rungs = (max(ln.length for ln in steps) <= (1 + SAME_LENGTH) * min(ln.length for ln in steps)
                 and all(Point(ln.coords[0]).distance(Point(ln.coords[-1])) >= 0.95 * ln.length for ln in steps))
        if rungs and sum(touches(ln.coords[e], mine) for ln in steps for e in (0, -1)) < SIDES * 2 * len(g):
            continue
        for i in mine:
            c = items[i]
            out[i] = Classified(replace(c.prim, lines=[lines[k] for k in g if owner[k] == i]), shown or STAIRS,
                                f"{c.isom}: {BENT_NOTE.format(n=len(g))}", cfg.role(shown) if shown else "ignore", STAIRS)
    return out


def _between(steps: list[LineString], gap: float) -> BaseGeometry:
    """The ground between lines that are at most ``gap`` from one another, and not beyond the outer ones."""
    r = 0.55 * gap
    return unary_union([ln.buffer(r) for ln in steps]).buffer(-r * 0.999)


def _closed(steps: list, gap: float, black: list[LineString], tree: STRtree) -> bool:
    """Does a black line (the wall at the top or the foot of the flight) go on as one more step: parallel to the steps
    (middle, direction, length), beside the first or the last, as far from it as they are from one another?"""
    u = steps[0][1]
    normal = np.array([-u[1], u[0]])
    at = sorted(steps, key=lambda s: s[0] @ normal)
    for (mid, _, length), way in ((at[0], -normal), (at[-1], normal)):
        ends = [mid + s * length * 0.35 * u for s in (-1, 1)]
        for j in tree.query(Point(mid + way * gap), predicate="dwithin", distance=1.5 * gap):
            hits = [black[j].intersection(LineString([e + way * 0.4 * gap, e + way * 1.8 * gap])) for e in ends]
            if all(not h.is_empty for h in hits):
                away = [Point(e).distance(h) for e, h in zip(ends, hits, strict=True)]
                if abs(away[0] - away[1]) <= 0.25 * length * 0.7:
                    return True
    return False


TAGS = "cliff_tags"
TAGS_NOTE = "tag of a cliff: {n} short lines side by side, touching a line at one end"
ONE_END = 0.6  # tags of a cliff: at least this share of them touch another line at one end only
TAGS_PARALLEL = 0.9  # ...and each is parallel to the next within this (|cos|): around a bend they fan out


def _cliff_tags(items: list[Classified], cfg: Config) -> list[Classified]:
    """The tags of a cliff (ISSprOM 201, 202) are short black lines side by side, parallel,
    equally long and wide, ends in line, each touching the line of the cliff at one end only.
    The rules take them as walls: they take the class ``cliff_tags``, which is off by default
    (only the line of the cliff stays, as a wall; on, they are as high as walls). Steps of a
    stairway touch a side at both ends, ticks across a wall and dashes of a path touch nothing
    at their ends: neither is a tag. Run after ``outlines.not_walls``: only the tags still
    taken as walls."""
    rec = cfg.recognition
    if TAGS not in cfg.classes or rec.cliff_tags_min < 2:
        return items
    cand, shape = _short_lines(items, rec.cliff_tags_from, rec.cliff_tags_max_mm)
    rows = _side_by_side(items, cand, shape, rec.cliff_tags_max_gap_mm, rec.cliff_tags_min, TAGS_PARALLEL)
    if not rows:
        return items
    out = list(items)
    shown = cfg.shown_as(TAGS)
    for g, touch in zip(rows, _ends_touch(items, cand, shape, rows)):
        if sum(a != b for a, b in touch) < ONE_END * len(g):
            continue  # not a row of tags along a line
        for k in g:
            c = items[cand[k]]
            out[cand[k]] = Classified(c.prim, shown or TAGS, f"{c.isom}: {TAGS_NOTE.format(n=len(g))}",
                                      cfg.role(shown) if shown else "ignore", TAGS)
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
                or len(p.lines) != 1 or not p.lines[0].is_ring or p.extent_mm + p.width_mm > rec.fill_rings_max_mm * cfg.enlarged):
            continue
        inside = Polygon(p.lines[0].coords)
        if not inside.is_valid or inside.area < RING_ROUND * inside.convex_hull.area:
            continue  # not a circle or a square: a small pond or a canal drawn with a line
        out[i] = replace(c, prim=replace(p, geom=unary_union([p.geom, inside])), isom=f"{c.isom}: {RING_NOTE}")
    return out


RING_ROUND = 0.95  # a ring fills at least this share of its convex hull
SIGN_MM = 1.1  # a sign of water becomes a disc this wide (page mm): the ring of a fountain, as the map programs draw it
SQUARE_MM = 3.5  # a blue square up to this large is a sign (page mm; 2.5 on OpenOrienteeringMap, 3.2 on its largest scales)...
SQUARE_WIDE = 0.12  # ...if its line is at least this share of its size: the bank of a square pool is thinner
STAR_ANGLE = 0.6  # the lines of an asterisk cross at 60 degrees: the cosine of the angle is at most this


def _water_signs(items: list[Classified], cfg: Config) -> list[Classified]:
    """Water has other signs that are always drawn in one size: a blue asterisk (ISSprOM 2019-2, 313, "prominent water feature"),
    an X on older maps (22 of them on five maps, most in the parks of Bologna), and the blue square of a
    fountain on OpenOrienteeringMap, larger than a ring can be (``fill_rings_max_mm``). Taken as drawn, an X was a ragged
    little hollow and the square a moat (31 December 2026). They become the disc of a small ring: a fountain
    (``_filled_rings``)."""
    rec = cfg.recognition
    if not rec.objects_by_shape:
        return items
    mine = [i for i, c in enumerate(items) if c.prim.kind == "stroke" and c.source in rec.fill_rings and c.role == "terrain"]
    out = list(items)

    def sign(i: int, x: float, y: float) -> None:
        c = items[i]
        out[i] = replace(c, prim=replace(c.prim, geom=Point(x, y).buffer(SIGN_MM / 2 / PT_TO_MM)), isom=f"{c.isom}: {RING_NOTE}")

    part = {}  # line -> the first line of its sign, that stands for all of it
    for i, j, x, y in _crosses(items, mine, cfg, 3, STAR_ANGLE):
        if part.setdefault(i, i) == i:
            sign(i, x, y)
        if part.setdefault(j, part[i]) != j:
            c = items[j]
            out[j] = Classified(c.prim, NOT_SHOWN, f"{c.isom}: {DISC_NOTE}", "ignore", NOT_SHOWN)
    for i in mine:
        p = items[i].prim
        size = p.extent_mm + p.width_mm
        if rec.fill_rings_max_mm * cfg.enlarged < size <= SQUARE_MM and p.width_mm >= SQUARE_WIDE * size and len(p.lines) == 1 and _square(p.lines[0]):
            sign(i, *p.lines[0].envelope.centroid.coords[0])
    return out


def _square(ring: LineString) -> bool:
    """Is it a closed line with four equal sides and square corners? It may be turned."""
    if not ring.is_ring:
        return False
    g = Polygon(ring.coords)
    frame = g.minimum_rotated_rectangle
    if frame.geom_type != "Polygon" or g.area < 0.97 * frame.area:
        return False
    a, b = (LineString(frame.exterior.coords[k:k + 2]).length for k in (0, 1))
    return min(a, b) >= 0.9 * max(a, b)


OBJECT = "man_made_object"
X_NOTE = "two short lines crossing in an X: an object, whatever their width"
O_NOTE = "a small black ring: an object, whatever its width"
X_LONG_MM = (0.7, 2.6)  # the lines of an X are so long (page mm)...
X_WIDE = (0.08, 0.3)  # ...so wide, as a share of their length: thinner ones are a drawing, thicker ones a block
X_MIDDLE = 0.1  # ...cross at their middles, within this share of their length
X_SAME = 0.12  # ...are equally long, within this
X_ANGLE = 0.35  # ...and the cosine of the angle between them is at most this (from 70 degrees up)
DASH_ON = 0.9  # a dash goes on in the next one: the cosine of the angle between them, and to the gap, is at least this
O_MM = (0.6, 1.3)  # a ring is so large (page mm)...
O_DOT_MM = 3.0  # ...or so large with a black dot in its middle: a monument
O_WIDE = (0.15, 0.4)  # ...and its line so wide, as a share of its size: the outline of a round building is thinner


def _object_signs(items: list[Classified], cfg: Config) -> list[Classified]:
    """A man-made object is a black X or a small black ring on the map (ISSprOM 540 and 539; with a dot in it, 526, a small
    monument). The rules know them by the width of their lines, and every map program draws its own: on one club map
    14 X's and 26 rings were taken for dashes of a path and lost, on OpenOrienteeringMap every bench for the frame of a
    building (31 December 2026). So what has that form is an object, whatever the rules took it for
    (``recognition.objects_by_shape``). A rule with ``kind = "x"`` says otherwise for the X's of its maker: there they are
    benches and bins, too many for a plate."""
    if not cfg.recognition.objects_by_shape or OBJECT not in cfg.classes:
        return items
    mine = [i for i, c in enumerate(items) if c.prim.kind == "stroke" and max(c.prim.rgb) <= DARK and c.isom != TOLD and c.source != OBJECT]
    found = {k: X_NOTE for i, j, *_ in _crosses(items, mine, cfg) for k in (i, j)}
    rings = [i for i in mine if not (p := items[i].prim).dashed and len(p.lines) == 1 and p.lines[0].is_ring and _circle(p.lines[0])
             and O_MM[0] <= p.extent_mm <= O_DOT_MM and O_WIDE[0] <= p.width_mm / p.extent_mm <= O_WIDE[1]]
    if rings:
        dots = [(c.prim.geom.centroid, c.prim.extent_mm) for c in items if c.prim.kind == "fill" and max(c.prim.rgb) <= DARK
                and c.prim.extent_mm <= 0.6 * O_DOT_MM and not c.prim.geom.is_empty]
        near = cKDTree([(q.x, q.y) for q, _ in dots]) if dots else None
        for i in rings:
            p = items[i].prim
            q = p.lines[0].centroid
            d, k = near.query((q.x, q.y)) if near is not None else (np.inf, 0)
            if p.extent_mm <= O_MM[1] or (d * PT_TO_MM <= DISC_OFF_MM and dots[k][1] <= 0.6 * p.extent_mm):
                found[i] = O_NOTE
    out = list(items)
    rules = [r for r in cfg.rules_in_use if r.kind == "x"]
    for i, note in found.items():
        c = items[i]
        rule = next((r for r in rules if note == X_NOTE and r.matches(replace(c.prim, kind="x"), cfg.size_scale_used)), None)
        source = rule.cls if rule else OBJECT
        shown = cfg.shown_as(source)
        out[i] = Classified(c.prim, shown or source, f"{rule.isom if rule else c.isom}: {note}", cfg.role(shown) if shown else "ignore", source)
    return out


def _crosses(items: list[Classified], mine: list[int], cfg: Config, most: int = 2, angle: float = X_ANGLE) -> list[tuple[int, int, float, float]]:
    """The pairs of short straight lines among ``mine``, equally long and wide, that cross at their middles: an X, or an asterisk
    of three. For each pair (item, item, x, y): the same item twice where the PDF holds the lines (at most ``most``) as one. Not
    two dashed paths that cross in the middle of a dash: there the lines go on, after a gap."""
    bars = []
    for i in mine:
        p = items[i].prim
        if p.dashed or not 1 <= len(p.lines) <= most or p.extent_mm > X_LONG_MM[1]:
            continue
        for ln in p.lines:
            xy = np.asarray(ln.coords)
            v, length = xy[-1] - xy[0], ln.length * PT_TO_MM
            if (X_LONG_MM[0] <= length <= X_LONG_MM[1] and X_WIDE[0] <= p.width_mm / length <= X_WIDE[1]
                    and np.hypot(*v) >= 0.99 * ln.length):
                bars.append((i, (xy[0] + xy[-1]) / 2, v / np.hypot(*v), length))
    if len(bars) < 2:
        return []
    out = []
    for a, b in sorted(cKDTree([m for _, m, *_ in bars]).query_pairs(X_MIDDLE * X_LONG_MM[1] / PT_TO_MM)):
        (i, m, u, la), (j, n, v, lb) = bars[a], bars[b]
        if (abs(la - lb) <= X_SAME * max(la, lb) and np.hypot(*(m - n)) * PT_TO_MM <= X_MIDDLE * max(la, lb) and abs(u @ v) <= angle
                and abs(items[i].prim.width_mm - items[j].prim.width_mm) <= SAME_WIDTH_MM
                and (i == j or len(items[i].prim.lines) == len(items[j].prim.lines) == 1)):
            out.append((a, b, (m + n) / 2))
    signs = {bars[k][0] for a, b, _ in out for k in (a, b)}
    ends = [(xy[k], xy[k] - xy[n], i) for i in mine if i not in signs for ln in items[i].prim.lines if not ln.is_ring
            for xy in (np.asarray(ln.coords),) for k, n in ((0, 1), (-1, -2))]
    near = cKDTree([e for e, *_ in ends]) if out and ends else None

    def goes_on(bar: int) -> bool:
        i, m, u, length = bars[bar]
        for way in (u, -u):
            tip = m + way * length / 2 / PT_TO_MM
            for k in near.query_ball_point(tip, cfg.recognition.dashed_gap_mm * cfg.enlarged / PT_TO_MM):
                end, along, other = ends[k]
                gap = end - tip
                if (abs(items[other].prim.width_mm - items[i].prim.width_mm) <= SAME_WIDTH_MM and way @ gap >= DASH_ON * np.hypot(*gap)
                        and -(way @ along) >= DASH_ON * np.hypot(*along)):
                    return True
        return False

    return [(bars[a][0], bars[b][0], *middle) for a, b, middle in out if near is None or not (goes_on(a) or goes_on(b))]


def _circle(ring: LineString) -> bool:
    """Is it a circle, or nearly? (Of a square this share is 0.79.)"""
    return 4 * np.pi * Polygon(ring.coords).area >= 0.96 * ring.length ** 2


def _lone_dashes(items: list[Classified], cfg: Config) -> list[Classified]:
    """A class drawn as a cross (``shape = "cross"``) is two short strokes crossing in an X.
    A stroke its rule matched that is not an X by itself and that no other such stroke
    crosses is a dash of a dashed line (a small path, a fence tick), as rules that go by
    width alone cannot tell on maps with other line widths: it takes the class
    ``recognition.lone_dash_class``. A small closed ring is no dash: it stays (a statue on
    OpenOrienteering Mapper maps)."""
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
        if len(own) == 1 and own[0].is_ring:
            continue  # a small ring (a statue: "sembra manchi la statua accanto alla fontanella", 8 December 2026)
        if any(j != k for j in tree.query(shapes[k], predicate="intersects")):
            continue  # the other stroke of its X
        c = items[i]
        out[i] = Classified(c.prim, shown or target, f"{c.isom}: no stroke crosses it, so a dash of a line",
                            cfg.role(shown) if shown else "ignore", target)
    return out


DISC_NOTE = "disc under a point symbol, part of it"
DISC_OFF_MM = 0.15  # a disc and its symbol have the same middle, within this (page mm)


def _symbol_discs(items: list[Classified], cfg: Config) -> list[Classified]:
    """Map programs draw a tree as a green ring on a small white disc. The disc is part of the symbol, not a
    bit of white forest: taken as ground it put a smooth step under the tree's dome (14 December 2026: "perché
    ci sono alberi con una sorta di base?"). A fill of a ground class at most ``recognition.symbol_disc_mm``
    across (page mm), with its middle on the middle of a point symbol, is not shown: what is under it is."""
    most = cfg.recognition.symbol_disc_mm * cfg.enlarged
    points = [c.prim.geom.centroid for c in items if c.role == "object" and cfg.classes[c.cls].shape and not c.prim.geom.is_empty]
    if most <= 0 or not points:
        return items
    tree = cKDTree([(p.x, p.y) for p in points])
    out = list(items)
    for i, c in enumerate(items):
        if c.role != "terrain" or c.prim.kind != "fill" or c.prim.extent_mm > most or c.prim.geom.is_empty:
            continue
        p = c.prim.geom.centroid
        if tree.query((p.x, p.y))[0] * PT_TO_MM <= DISC_OFF_MM:
            out[i] = Classified(c.prim, NOT_SHOWN, f"{c.isom}: {DISC_NOTE}", "ignore", NOT_SHOWN)
    return out


WHITE = (255, 255, 255)
HALO_COVER = 0.1  # a halo is at least this much under a course symbol


def _sheet_frames(items: list[Classified], scene: Scene) -> list[Classified]:
    """A frame round the whole sheet, in a colour that no rule knows, is decoration: nobody is asked what it is."""
    frames = {p.seqno for p in scene.frames}
    return [replace(c, cls=NOT_SHOWN, source=NOT_SHOWN, isom="frame of the sheet", role="ignore")
            if c.prim.seqno in frames and c.source == "unclassified" else c for c in items]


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


NORTH = "north_line"
NORTH_NOTE = "601 magnetic north line: a piece of one"
NORTH_PIECE_MM = 5.0  # a piece of a north line is at least so long (page mm)...
NORTH_OFF_MM = 0.5  # ...and lies where one of these lines, evenly spaced, passes, within this


def _north_pieces(items: list[Classified], scene: Scene, cfg: Config) -> list[Classified]:
    """A north line may be cut in pieces, too short for its rule where it has the blue of the water: at Casteldebole two of them
    were a straight canal, across a road too (31 December 2026). A straight line of the same colour and width as the long ones,
    on their grid, is one of them."""
    north = [p for p in scene.long_lines if cfg.classify(p)[0] == NORTH]
    north += [c.prim for c in items if c.source == NORTH and c.prim.lines and c.prim.seqno not in {p.seqno for p in north}]
    if not north:
        return items
    longest = max((ln for p in north for ln in p.lines), key=lambda ln: ln.length)
    a, b = np.array(longest.coords[0]), np.array(longest.coords[-1])
    across = np.array([a[1] - b[1], b[0] - a[0]]) / np.hypot(*(b - a))

    def places(p: Primitive) -> np.ndarray:  # of the ends of its lines, from the longest one, across it
        return np.array([(np.array(q) - a) @ across for ln in p.lines for q in (ln.coords[0], ln.coords[-1])]) * PT_TO_MM
    gaps = np.diff(np.sort(np.concatenate([places(p) for p in north])))
    step = min(gaps[gaps > 2 * NORTH_OFF_MM], default=np.inf)
    drawn = {(p.rgb, round(p.width_mm, 2)) for p in north}

    def piece(c: Classified) -> bool:
        p = c.prim
        if p.kind != "stroke" or c.source == NORTH or c.isom == TOLD or (p.rgb, round(p.width_mm, 2)) not in drawn or not p.lines:
            return False
        if not all(ln.length * PT_TO_MM >= NORTH_PIECE_MM and len(ln.simplify(NORTH_OFF_MM / PT_TO_MM).coords) == 2 for ln in p.lines):
            return False
        at = places(p)
        return bool((np.abs(at - step * np.round(at / step) if np.isfinite(step) else at) <= NORTH_OFF_MM).all())
    shown = cfg.shown_as(NORTH)
    return [Classified(c.prim, shown or NORTH, NORTH_NOTE, cfg.role(shown) if shown else "ignore", NORTH) if piece(c) else c for c in items]


TRACK_NOTE = "509 railway: a black line with white dashes along it (recognition.railway_as_wall)"
TRACK_WIDE = (0.35, 0.8)  # these dashes are so wide, as a share of the width of the black line (0.55 in the standards)...
TRACK_SHARE = (0.25, 0.75)  # ...and so long, all together, as a share of its length: a white line all along it is a road
TRACK_OFF_MM = 0.05  # ...and lie on its middle, within this (page mm)


def _railways(items: list[Classified], scene: Scene, cfg: Config) -> list[Classified]:
    """A black line with white dashes along its middle is a railway (ISOM and ISSprOM 509), whatever the rules took it for: by its
    width, a wall. It is still felt as one (``recognition.railway_as_wall``), since nobody walks across it, but whoever reads the
    plate is told: at Casteldebole two tracks were two walls side by side, and nothing said what they were (31 December 2026).
    With a symbol of its own (``class.railway``) it has that."""
    def strokes(wanted) -> list[int]:
        return [i for i, c in enumerate(items) if c.prim.kind == "stroke" and c.prim.lines and c.source != RAILWAY and c.isom != TOLD and wanted(c.prim.rgb)]
    white = strokes(lambda rgb: rgb == WHITE)
    black = strokes(lambda rgb: max(rgb) <= DARK) if white else []
    if not black or RAILWAY not in cfg.classes:
        return items
    lines = [MultiLineString(items[i].prim.lines) for i in black]
    tree, off, on = STRtree(lines), TRACK_OFF_MM / PT_TO_MM, defaultdict(list)
    for i in white:
        p = items[i].prim
        pts = shapely.points([q for ln in p.lines for q in (ln.coords[0], ln.coords[-1], ln.interpolate(0.5, normalized=True).coords[0])])
        for k in tree.query(pts[0], "dwithin", off):
            b = items[black[k]].prim
            if (b.seqno < p.seqno and TRACK_WIDE[0] * b.width_mm <= p.width_mm <= TRACK_WIDE[1] * b.width_mm
                    and (shapely.distance(lines[k], pts) <= off).all()):
                on[k].append(i)
    out = list(items)
    shown = cfg.shown_as(RAILWAY) or (cfg.shown_as("barrier") if cfg.recognition.railway_as_wall else None)
    for k, dashes in on.items():
        long = lines[k].intersection(scene.area).length
        share = sum(MultiLineString(items[i].prim.lines).intersection(scene.area).length for i in dashes) / long if long else 0.0
        if not TRACK_SHARE[0] <= share <= TRACK_SHARE[1] and not any(items[i].prim.dashed for i in dashes):
            continue
        out[black[k]] = Classified(items[black[k]].prim, shown or RAILWAY, TRACK_NOTE, cfg.role(shown) if shown else "ignore", RAILWAY)
        for i in dashes:
            out[i] = Classified(items[i].prim, NOT_SHOWN, f"{TRACK_NOTE}: one of them", "ignore", NOT_SHOWN)
    return out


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
    stairs = [c for c in items if c.source == STAIRS and c.cls == STAIRS and c.role == "object"]
    if not ground or not stairs:
        return []
    bent_note = BENT_NOTE.split("{n}")[1]
    bent = [ln for c in stairs if c.isom.endswith(bent_note) for ln in c.prim.lines]
    out = [(ground, g) for g in polygons(_between(bent, BENT_GAP_MM / PT_TO_MM).intersection(area))] if bent else []
    steps = [c.prim.lines[0] for c in stairs if not c.isom.endswith(bent_note)]
    if not steps:
        return out
    near = cfg.recognition.stairs_max_gap_mm * cfg.enlarged / PT_TO_MM / 2  # neighbouring steps of one stairway meet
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
    street = unary_union([terrain[c] for c in cfg.walked_on if c in terrain])  # the ground a stairway is on
    items = _bent_steps(_stairs(items, cfg, street), street, cfg)  # lines do not change the terrain
    items, outlines = not_walls(items, terrain, scene, cfg, classify)
    items = _cliff_tags(items, cfg)
    rings = [(c.cls, c.prim.geom.intersection(terrain.get(c.cls, Polygon()))) for c in items if c.isom.endswith(RING_NOTE)]
    symbol = cfg.fountain
    basins = bool(symbol) and cfg.classes[symbol].enabled and bool(cfg.shape(symbol))
    discs = ([] if basins else rings) + _stairs_ground(items, cfg, scene.area)
    lines = [(c.cls, c.prim.geom.intersection(terrain.get(c.cls, Polygon()))) for c in items
             if c.role == "terrain" and c.prim.kind == "stroke" and c.cls in cfg.generalize.no_texture_on_lines
             and not c.isom.endswith(RING_NOTE)]
    objects: dict[str, list[Primitive]] = defaultdict(list)
    for c in items:
        if c.role == "object":
            objects[c.cls].append(c.prim)
    return MapModel(scene, items, terrain, dict(objects), background_class,
                    [(cls, g) for cls, g in discs if not g.is_empty], outlines,
                    [(cls, g) for cls, g in rings if basins and not g.is_empty], [(cls, g) for cls, g in lines if not g.is_empty],
                    [ln for c in items if c.cls == "outline" and c.prim.kind == "stroke" for ln in c.prim.lines])
