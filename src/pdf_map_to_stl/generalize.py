"""Tactile generalisation: adjust the layers so the map can be read by touch.

A printed map can show details the finger cannot: hairline strips, passages narrower
than a fingertip, walls so close they feel like one. Tactile cartographers simplify and
exaggerate by hand; this module does the common, safe cases automatically. Terrain
classes keep tiling the map exactly: area is only ever moved from one class to another.

Steps, in order. Each is a setting in ``[generalize]`` or ``[smoothing]`` of the config.

0. ``smoothing.simplify_mm`` (off by default): remove outline detail smaller than this.
1. ``clean_slivers``: terrain strips narrower than ``sliver_mm`` are drawing artefacts
   (fills that do not quite meet). They go to the neighbour they share most edge with.
2. ``open_passages``: where two parts of a raised terrain class (e.g. two buildings)
   are closer than ``tactile.min_gap_mm``, the passage between them is widened to that
   gap by trimming the raised class, so a finger can follow it. The ways between walls: step 4.
3. ``widen_thin``: raised terrain parts narrower than ``tactile.min_feature_mm`` grow
   into the lower terrain around them until they are about that wide.
4. ``merge_close_objects``: objects of the same class closer than ``merge_gap_mm``
   (double walls, the dashes of a path) merge into one, except classes with
   ``merge_gaps = false`` (trees, which must stay separate). This also fills in the
   inside corners of walls: the most visible rounding the tool does. A way through, where the
   map leaves at least ``way_through_mm`` between two walls (a gate, a stairway, an alley), stays
   open, with ``open_passages``: as wide as ``tactile.min_gap_mm``, or a little less where a wall
   between two of them needs the room, and the walls step aside. Where there is no room for all of
   them, those that a street or a path takes come first; their floor is street from wall to wall.
   The same for a way between two hedges, or a hedge and a wall: the hedges, rows of domes, step
   aside when they are made (``model3d._bead_layers``).
5. ``smoothing.round_corners_mm`` (off by default): sharp corners of areas and objects
   are rounded with this radius; a terrain corner goes to the area next to it.

Rounded shapes use ``smoothing.arc_segments`` segments per quarter circle.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import substring

from .config import Config
from .geometry import areal, polygons

BLOCKS = {"building", "forbidden", "forbidden_plants", "barrier", "hedge"}  # what nobody walks through
TINY_MM2 = 0.02  # pieces smaller than this are ignored (numerical dust)
CORNER_AREA = 3.0  # round_corners: removed pieces up to this x radius^2 are corners, not thin parts
WAY_SHARES = (1.0, 0.85, 0.7)  # a way between walls is as wide as the narrowest gap that is felt, or this share of it
LONG_WALL = 2  # gaps: for a wall this long, between two flights of one way, the way is narrower
GRID = 1e-4  # mm; overlay results are snapped to this grid, which makes them robust


# Overlay helpers: snapped to GRID, and keeping only the area part of the result (snapping
# can leave stray lines or points, which the next overlay would reject).
def _diff(a: BaseGeometry, b: BaseGeometry) -> BaseGeometry:
    return areal(shapely.difference(areal(a), areal(b), grid_size=GRID))


def _union(a: BaseGeometry, b: BaseGeometry) -> BaseGeometry:
    return areal(shapely.union(areal(a), areal(b), grid_size=GRID))


def _inter(a: BaseGeometry, b: BaseGeometry) -> BaseGeometry:
    return areal(shapely.intersection(areal(a), areal(b), grid_size=GRID))


@dataclass
class Way:
    """A way through that is open on the plate."""

    line: LineString  # its middle, from one end to the other
    half_mm: float  # how far it goes on each side


@dataclass
class GeneralizeReport:
    simplified_mm2: float = 0.0  # area that changed class through simplification
    slivers_moved: int = 0
    passages_opened: int = 0
    thin_parts_widened: int = 0
    objects_merged: dict[str, int] = field(default_factory=dict)
    corners_rounded: int = 0
    ways: list[Way] = field(default_factory=list)  # those opened between walls and hedges

    def as_dict(self) -> dict:
        return {
            "simplified_mm2": round(self.simplified_mm2, 2),
            "slivers_moved": self.slivers_moved,
            "passages_opened": self.passages_opened,
            "thin_parts_widened": self.thin_parts_widened,
            "objects_merged": self.objects_merged,
            "corners_rounded": self.corners_rounded,
        }


class _Terrain:
    """Terrain geometries per class, edited so they always tile the same area."""

    def __init__(self, geoms: dict[str, BaseGeometry], heights: dict[str, float], quad: int):
        self.g = {c: areal(g) for c, g in geoms.items()}
        self.h = heights
        self.quad = quad

    def move(self, piece: BaseGeometry, to: str) -> None:
        if piece.is_empty or piece.area < TINY_MM2:
            return
        for cls in self.g:
            if cls != to and self.g[cls].intersects(piece):
                self.g[cls] = _diff(self.g[cls], piece)
        self.g[to] = _union(self.g[to], piece)

    def give_to_neighbours(self, pieces: list[Polygon], exclude: str) -> int:
        """Move each piece to the class around it most; returns how many were moved."""
        moved = 0
        for piece, shares in zip(pieces, self.neighbour_shares(pieces, exclude)):
            if shares:
                self.move(piece, max(shares, key=shares.get))
                moved += 1
        return moved

    def give_to(self, pieces: list[Polygon], among: set[str]) -> None:
        """Give each piece to that class of ``among`` that it shares most edge with; to none if it touches none."""
        given: dict[str, list[Polygon]] = defaultdict(list)
        for piece, shares in zip(pieces, self.neighbour_shares(pieces, "")):
            beside = {c: share for c, share in shares.items() if c in among}
            if beside:
                given[max(beside, key=beside.get)].append(piece)
        for cls, theirs in given.items():
            self.move(shapely.union_all(theirs), cls)

    def neighbour_shares(self, pieces: list[Polygon], exclude: str) -> list[dict[str, float]]:
        """For each piece, how much of its surroundings each other class covers."""
        parts, owner = [], []
        for cls, g in self.g.items():
            if cls == exclude:
                continue
            for p in polygons(g):
                parts.append(p)
                owner.append(cls)
        tree = STRtree(parts)
        out = []
        for piece in pieces:
            ring = _diff(piece.buffer(0.1, self.quad), piece)
            shares: dict[str, float] = defaultdict(float)
            for i in tree.query(ring):
                shares[owner[i]] += _inter(ring, parts[i]).area
            out.append(shares)
        return out


def _thin_parts(g: BaseGeometry, width: float, min_area: float, quad: int) -> list[Polygon]:
    opened = g.buffer(-0.45 * width, quad).buffer(0.45 * width, quad)
    return [p for p in polygons(_diff(g, opened.buffer(0.01))) if p.area >= min_area]


def _gaps(g: BaseGeometry, gap: float, min_area: float, quad: int) -> list[Polygon]:
    closed = g.buffer(0.45 * gap, quad).buffer(-0.45 * gap, quad)
    return [p for p in polygons(_diff(closed, g.buffer(0.01))) if p.area >= min_area]


def _corners(g: BaseGeometry, radius: float, quad: int) -> list[Polygon]:
    """Sharp corners of ``g``: what an opening with ``radius`` removes, keeping only small
    pieces (corners), not whole parts narrower than the radius."""
    opened = g.buffer(-radius, quad).buffer(radius, quad)
    return [p for p in polygons(_diff(g, opened)) if TINY_MM2 < p.area <= CORNER_AREA * radius**2]


def _widest(ground: BaseGeometry, walls: BaseGeometry, mouths: list[Polygon], left: set[int], least: float, gap: float) -> tuple[float, Polygon] | None:
    """The strip of ``ground`` that joins two of ``mouths``, one of them still ``left``, as far from the ``walls`` as it goes: how
    far, from half ``least`` to half a ``gap``, and the strip. None if nothing joins them."""
    def strip(off: float) -> Polygon | None:
        for k in polygons(shapely.difference(ground, walls.buffer(off, 8))):
            ends = {i for i, m in enumerate(mouths) if k.distance(m) < 0.03}
            if len(ends) > 1 and ends & left:
                return k
        return None
    lo, hi, best = least / 2, gap / 2, strip(least / 2)
    if best is None:
        return None
    for n in range(8):  # the whole gap at once if it goes, then by halves
        off = hi if n == 0 else (lo + hi) / 2
        k = strip(off)
        lo, hi, best = (lo, off, best) if k is None else (off, hi, k)
        if hi - lo < 0.01:
            break
    return lo, best


def _line(strip: Polygon, mouths: list[Polygon], left: set[int]) -> tuple[LineString, int, int] | None:
    """The shortest stretch of the edge of ``strip`` from one of ``mouths`` to another, one of the two still ``left``; and which two."""
    for hole in strip.interiors:  # open ground in the middle: a cut, for the edge to go there
        if any(hole.distance(m) < 0.03 for m in mouths):
            strip = max(polygons(shapely.difference(strip, shapely.shortest_line(hole, strip.exterior).buffer(0.005))), key=lambda p: p.area)
    xy = shapely.get_coordinates(shapely.segmentize(strip.exterior, 0.2))[:-1]
    far = np.array([shapely.distance(m, shapely.points(xy)) for m in mouths])
    mouth = np.where(far.min(axis=0) < 0.03, far.argmin(axis=0), -1)
    at, found = np.flatnonzero(mouth >= 0), []
    for a, b in zip(at, np.roll(at, -1)):
        if mouth[a] != mouth[b] and {mouth[a], mouth[b]} & left:
            found.append((LineString(xy[np.arange(a, b + 1 + (len(xy) if b <= a else 0)) % len(xy)]), int(mouth[a]), int(mouth[b])))
    return min(found, key=lambda f: f[0].length, default=None)


def _near(g: BaseGeometry):
    """A quick way to ask for the pieces of ``g`` near a shape: a whole page has thousands."""
    pieces = np.array(list(polygons(g)), dtype=object)
    tree = STRtree(pieces)
    return lambda shape: shapely.multipolygons(pieces[tree.query(shape)])


def _ways(drawn: BaseGeometry, walls: BaseGeometry, shut: BaseGeometry, blocked: BaseGeometry, street: BaseGeometry, least: float,
          gap: float, width: float) -> list[list[tuple[float, LineString, LineString | None]]]:
    """The ways that the map leaves between the walls ``drawn``, at least ``least`` wide, and that ``shut``, the ``walls`` as wide as
    on the plate and joined, closes. Each is a line from open ground to open ground, or to another way, as far from the walls on its
    two sides as it goes up to half a ``gap``, not across ``blocked`` ground; along a ``street`` if there is one. With each, how wide the
    way is, and its last step if it ends on another way; those that meet are together, in the order in which they can be opened."""
    out = []
    # What a wall drawn thin gains on its outer side, to be felt on the plate, is no way: only what is filled, or between two walls.
    inside = _union(_diff(shut, walls).buffer(0.05), _joined(drawn, 2 * gap, 8))
    clear = _diff(shut, shapely.union(drawn.buffer(least / 2, 8), blocked))
    street = street.buffer(-0.1).buffer(0.15)
    drawn, clear, shut, blocked = _near(drawn), _near(clear), _near(shut), _near(blocked)
    for c in polygons(_inter(clear(inside), inside)):
        past, free = c, clear(c)  # out to the open ground past the ends of the walls, wider on the plate; in steps, not through a wall
        for _ in range(4):
            past = shapely.intersection(past.buffer(0.14 * width, 4), free)
        around = past.buffer(0.02)
        open_ground = shapely.difference(shapely.difference(around, shut(around)), blocked(around))
        mouths = [m for m in polygons(_union(shapely.difference(past, c), open_ground)) if shapely.intersection(m, open_ground).area > 1e-5]
        if len(mouths) < 2:
            continue
        near, left, group, ends_there = drawn(c.buffer(gap + width)), set(range(len(mouths))), [], len(mouths)
        paved = areal(shapely.intersection(c, street))
        while left:
            found = _widest(paved, near, mouths, left, least, gap) or _widest(c, near, mouths, left, least, gap)
            line, *ends = (_line(found[1], mouths, left) if found else None) or (None,)
            if line is None:
                break
            left -= set(ends)
            if ends[0] >= ends_there:  # it ends on another way, not beside it
                line, ends = line.reverse(), ends[::-1]
            meets = shapely.shortest_line(Point(line.coords[-1]), group[ends[1] - ends_there][1]) if ends[1] >= ends_there else None
            mouths.append(line.buffer(found[0]))
            group.append((2 * found[0], LineString([*line.coords, *meets.coords[1:]]) if meets else line, meets))
            c, paved = shapely.difference(c, mouths[-1]), shapely.difference(paved, mouths[-1])
        out += [group] if group else []
    return out


def _aside(walls: BaseGeometry, line: LineString, meets: bool, way: Polygon, half: float, width: float) -> BaseGeometry:
    """Where ``way``, ``half`` wide on each side of ``line``, is cut along a wall and not across it: the wall again, ``width`` wide,
    just beside the way; straight on to the end of the wall, not round the end of the way, unless there it ``meets`` another."""
    cut = _inter(walls, way)
    if cut.is_empty:
        return Polygon()
    pts = shapely.points(shapely.get_coordinates(shapely.segmentize(cut, 0.1)))
    back = min(0.5, line.length / 2)
    ends = np.array([line.coords[0], line.coords[-1]])
    on = ends - np.array([line.interpolate(back).coords[0], line.interpolate(-back).coords[0]])
    ends += 3 * half * on / np.maximum(np.hypot(*on.T), 1e-9)[:, None]
    longer = LineString([ends[0], *line.coords, *([] if meets else [ends[1]])]).buffer(half, 8)
    rings = [longer.exterior, *longer.interiors]
    far = np.array([shapely.distance(r, pts) for r in rings])
    nearest = np.where(far.min(axis=0) < half, far.argmin(axis=0), -1)  # not to the other side of the way
    strips = []
    for i, ring in enumerate(rings):
        at = np.sort(shapely.line_locate_point(ring, pts[nearest == i]))
        if len(at) == 0:
            continue
        start = at[(np.argmax(np.diff(at, append=at[0] + ring.length)) + 1) % len(at)]  # a ring starts anywhere: not in the middle of a wall
        ring = LineString([*substring(ring, start, ring.length).coords, *substring(ring, 0, start).coords])
        at = np.sort((at - start) % ring.length)
        for run in np.split(at, np.flatnonzero(np.diff(at) > 0.3) + 1):
            if run[-1] - run[0] > 0.1:
                strips.append(substring(ring, run[0], run[-1]).buffer(width, cap_style="flat"))
    return _diff(shapely.union_all(strips), way) if strips else Polygon()


def _long_wall_lost(walls: BaseGeometry, drawn: BaseGeometry, way: Polygon, beside: BaseGeometry, gap: float, width: float) -> bool:
    """Whether ``way`` takes the place of a long wall, and leaves none near it."""
    left = _diff(_union(shapely.intersection(walls, way.buffer(gap)), beside), way).buffer(-0.35 * width).buffer(0.35 * width + 0.5 * gap)
    return any(p.length / 2 > LONG_WALL * gap for p in polygons(_diff(_inter(drawn, way), left)))


def _joined(g: BaseGeometry, gap: float, quad: int) -> BaseGeometry:
    """``g`` with its gaps narrower than ``gap`` filled."""
    return _union(g, g.buffer(0.5 * gap, quad).buffer(-0.5 * gap, quad))


def _with_ways(walls: BaseGeometry, joined: BaseGeometry, drawn: BaseGeometry, blocked: BaseGeometry, street: BaseGeometry,
               land: BaseGeometry, least: float, width: float, cfg: Config, hedges: Hedges | None = None,
               ) -> tuple[BaseGeometry, list[Way], BaseGeometry]:
    """``walls`` joined where they are close (``joined``), but with the ways that the map leaves between them open, as wide as a
    finger needs to feel them; these ways; and those of them along a ``street``, together. The walls beside a way step aside,
    ``width`` wide. The ways along a street are the first to be opened, then the wide ones: beside a footbridge there may be room
    for one way only. With ``hedges``, the ways between them and beside them too, where there is room for the hedges."""
    gap, quad = cfg.tactile.min_gap_mm, max(1, cfg.smoothing.arc_segments)
    ways, beside, along, aside, opened = [], [], [], [], []
    all_drawn, stand, shut = drawn, walls, joined
    if hedges:
        all_drawn, stand = _union(drawn, hedges.drawn), _union(walls, hedges.wide)
        shut = _joined(stand, gap, quad)

    def paved(line: LineString) -> bool:
        return shapely.intersection(line, street).length > 0.5 * line.length

    def cuts(way: BaseGeometry, wall: BaseGeometry) -> bool:  # more than a corner of it, or than a fifth of its width all along
        return way.intersects(wall) and _inter(way, wall).buffer(-0.1 * width).area > 0.3 * width**2
    shapely.prepare(street)
    found = _ways(all_drawn, stand, shut, blocked, street, least, gap, width)
    for wide, line, meets in (w for g in sorted(found, key=lambda g: min((not paved(line), -wide) for wide, line, _ in g)) for w in g):
        if meets and not any(w.intersects(Point(meets.coords[-1])) for w in ways):
            continue  # it would lead nowhere
        there, room = meets.buffer(gap + width) if meets else Polygon(), None
        for share in WAY_SHARES:  # narrower where a wall between two ways needs the room
            way = line.buffer(0.5 * share * gap, max(quad, 8))
            strip = _aside(walls, line, bool(meets), way, 0.5 * share * gap, width)
            green = _aside(hedges.wide, line, bool(meets), way, 0.5 * share * gap, hedges.width) if hedges else Polygon()
            strip, green = (strip, green) if land.is_empty else (_inter(strip, land), _inter(green, land))  # not past the edge of the map
            mine, its = _diff(way, there), _diff(_union(strip, green) if hedges else strip, there)
            if not (any(cuts(mine, b) for b in beside) or any(cuts(w, its) for w in ways)):
                room = way, strip, _union(strip, green) if hedges else strip, Way(line, 0.5 * share * gap)
                if not _long_wall_lost(walls, drawn, way, strip, gap, width):  # or between two flights of this one
                    break
        if room:
            ways.append(room[0])
            aside.append(room[1])
            beside.append(room[2])
            opened.append(room[3])
            along += [room[0]] if paved(line) else []
    if not ways:
        return joined, opened, Polygon()
    clear = shapely.union_all(ways, grid_size=GRID)
    walls = _diff(_union(walls, shapely.union_all(aside, grid_size=GRID)), clear)
    filled = _inter(_joined(walls, cfg.generalize.merge_gap_mm, quad), _union(joined, walls))  # what was open ground stays open
    # Not the crumbs that two ways cut off between them: on no wall of the map, and shorter than a way is wide.
    kept = [p for p in polygons(_diff(filled, clear)) if p.area >= gap * width or p.intersects(drawn)]
    return areal(shapely.union_all(kept)), opened, areal(shapely.union_all(along, grid_size=GRID))


def _simplify_terrain(t: _Terrain, tol: float) -> float:
    """Simplify every terrain class, then make them tile again: overlaps go to the higher
    class, gaps to the class around them. Returns the area that changed class."""
    before = dict(t.g)
    total = areal(shapely.union_all(list(before.values()), grid_size=GRID))
    placed: BaseGeometry = Polygon()
    out = {}
    for cls in sorted(before, key=lambda c: -t.h[c]):
        g = _diff(_inter(before[cls].simplify(tol, preserve_topology=True), total), placed)
        out[cls] = g
        placed = _union(placed, g)
    t.g = out
    t.give_to_neighbours([p for p in polygons(_diff(total, placed)) if p.area > TINY_MM2 / 10], exclude="")
    return sum(_diff(before[c], t.g.get(c, Polygon())).area for c in before)


@dataclass
class Hedges:
    """What is a row of domes on the plate. The rows are made later: here they say where the ways are, and need room beside them."""

    drawn: BaseGeometry  # as wide as on the map
    wide: BaseGeometry  # as wide as on the plate
    width: float  # that is how wide


def generalize(terrain: dict[str, BaseGeometry], heights: dict[str, float], objects: dict[str, BaseGeometry],
               cfg: Config, drawn: dict[str, BaseGeometry] | None = None, way_mm: float = 0.0, hedges: Hedges | None = None,
               ) -> tuple[dict[str, BaseGeometry], dict[str, BaseGeometry], GeneralizeReport]:
    """``drawn``: the walls as wide as on the map; ``way_mm``: how far apart two of them, or a wall and one of the ``hedges``,
    leave a way through, on the plate."""
    s, r, sm = cfg.generalize, cfg.tactile, cfg.smoothing
    quad = max(1, sm.arc_segments)
    rep = GeneralizeReport()
    t = _Terrain(terrain, heights, quad)

    if sm.simplify_mm > 0:
        rep.simplified_mm2 = _simplify_terrain(t, sm.simplify_mm)
        objects = {c: g if cfg.shape(c) else areal(g.simplify(sm.simplify_mm, preserve_topology=True))
                   for c, g in objects.items()}

    if s.clean_slivers:
        for cls in sorted(t.g, key=lambda c: t.h[c]):
            rep.slivers_moved += t.give_to_neighbours(_thin_parts(t.g[cls], s.sliver_mm, TINY_MM2, quad), cls)

    if s.open_passages:
        for cls in sorted((c for c in t.g if t.h[c] > 0), key=lambda c: -t.h[c]):
            for piece in _gaps(t.g[cls], r.min_gap_mm, 0.1 * r.min_gap_mm**2, quad):
                inside = {c: _inter(piece, t.g[c]).area for c in t.g if c != cls}
                fill = max(inside, key=inside.get) if any(inside.values()) else None
                if fill is None or t.h[fill] >= t.h[cls]:
                    continue  # not a passage through lower ground
                gaps = [(fill, piece)]
                if t.h[fill] < 0:  # a stream met by a street is one gap with it: each is widened by itself, streets first,
                    lower = [c for c in inside if inside[c] > TINY_MM2 and t.h[c] < t.h[cls]]  # or there is water beside the street
                    lower.sort(key=lambda c: (c not in cfg.walked_on, -inside[c]))
                    gaps = [(c, p) for c in lower for p in polygons(_inter(piece, t.g[c])) if p.area > TINY_MM2] if len(lower) > 1 else gaps
                opened = False
                for to, gap in gaps:
                    width = 2 * gap.area / max(gap.length, 1e-6)  # strip width ~ 2 * area / perimeter
                    pad = max(0.0, (r.min_gap_mm - width) / 2)
                    carve = _inter(gap.buffer(pad, quad), t.g[cls])
                    if not carve.is_empty and carve.area > TINY_MM2:
                        t.move(carve, to)
                        opened = True
                rep.passages_opened += opened

    if s.widen_thin:
        for cls in sorted((c for c in t.g if t.h[c] > 0), key=lambda c: -t.h[c]):
            thin = _thin_parts(t.g[cls], r.min_feature_mm, 0.1 * r.min_feature_mm**2, quad)
            if not thin:
                continue
            lower = areal(shapely.union_all([areal(g) for c, g in t.g.items() if t.h[c] < t.h[cls]], grid_size=GRID))
            for piece in thin:
                grow = _inter(piece.buffer(r.min_feature_mm / 2, quad), lower)
                if not grow.is_empty and grow.area > TINY_MM2:
                    t.move(grow, cls)
                    rep.thin_parts_widened += 1

    def with_ways(walls: BaseGeometry, joined: BaseGeometry, lines: BaseGeometry, width: float, beside: Hedges | None) -> BaseGeometry:
        def ground(which) -> BaseGeometry:
            return shapely.union_all([areal(p) for c, p in t.g.items() if which(c)], grid_size=GRID)
        land = ground(lambda c: True)
        g, ways, along = _with_ways(walls, joined, lines, ground(lambda c: c in BLOCKS or t.h[c] < 0),
                                    ground(cfg.walked_on.__contains__), land, way_mm, max(width, r.min_feature_mm), cfg, beside)
        rep.passages_opened += len(ways)
        rep.ways += ways
        # What the walls that stepped aside leave bare, a strip of meadow or of canal, would narrow the way again.
        bare = _diff(_inter(along, land), ground(lambda c: c in BLOCKS or c in cfg.walked_on))
        t.give_to([p for p in polygons(bare) if p.area > TINY_MM2], cfg.walked_on)
        return g

    merged = {}
    for cls, g in objects.items():
        tc = cfg.classes.get(cls)
        if s.merge_close_objects and s.merge_gap_mm > 0 and tc is not None and tc.merge_gaps:
            before = sum(1 for _ in polygons(g))
            walls, g = g, _joined(g, s.merge_gap_mm, quad)
            if s.open_passages and way_mm > 0 and cls in (drawn or {}):
                g, hedges = with_ways(walls, g, drawn[cls], tc.min_width_mm, hedges), None
            after = sum(1 for _ in polygons(g))
            if after < before:
                rep.objects_merged[cls] = before - after
        merged[cls] = g
    if hedges and s.open_passages and way_mm > 0:  # no walls on this map
        with_ways(Polygon(), Polygon(), Polygon(), 0.0, hedges)

    if sm.round_corners_mm > 0:
        for cls in sorted(t.g, key=lambda c: -t.h[c]):
            rep.corners_rounded += t.give_to_neighbours(_corners(t.g[cls], sm.round_corners_mm, quad), cls)
        for cls, g in merged.items():
            if cfg.shape(cls):
                continue  # standard symbols keep their designed shape
            corners = _corners(g, sm.round_corners_mm, quad)
            if corners:
                merged[cls] = _diff(g, shapely.union_all(corners))
                rep.corners_rounded += len(corners)

    cleaned = {c: g for c, g in t.g.items() if not g.is_empty and g.area > TINY_MM2}
    return cleaned, merged, rep
