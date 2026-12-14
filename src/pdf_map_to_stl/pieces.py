"""A plate larger than the printer's bed, in pieces that each fit it (7 December 2026).

"Dare la dimensione dell'area che si vuole renderizzare 3D ma allo stesso tempo l'area di
stampa (così da avere già i modelli divisi)". The plate is built whole, so the slopes, the
patterns and the lines go on from one piece to the next; then it is cut straight across
into rows and columns of equal pieces, each at most the bed less ``pieces.margin_mm`` on
every side (``usable_bed``). A cut that would cross the Braille, the raised letters, the
north symbols, the scale bar, the QR code, a position pin or the box they are in (``info.layout``)
moves up to ``pieces.move_mm`` to the nearest gap, as long as every piece still fits.

Pieces are named like the squares of a chessboard read from the top left: rows A, B, C...
from the top, columns 1, 2, 3... from the left. With ``pieces.label`` each name is cut into
the piece's underside, mirrored, so it reads when the piece is turned over.

The pieces hold together with tabs like swallows' tails (``pieces.joint = "dovetail"``; 14 December
2026: "al posto delle chiavette effetto puzzle con code di rondine o simile"): along each edge two
pieces share, ``joints_per_cut`` tabs of the left (or upper) piece go into holes of the other,
``joint_gap_mm`` larger on every side, through the whole plate and what stands on it. A tab is never
where the Braille, a symbol of the margins or the box is, nor a piece's name, and off the point
symbols (trees, fountains) where there is room. "puzzle" is the same with round heads.

With ``joint = "keys"`` the pieces hold together with butterfly keys instead ("il top sarebbe una feature
negativa tra pezzi, e poi stampo la "chiavetta" che li collega"): along each edge two pieces
share, ``keys_per_cut`` pockets shaped like a bow tie are cut into the underside,
``key_depth_mm`` deep, half in each piece; the keys, printed apart, are ``key_gap_mm``
smaller than their pockets on every side. A pocket is never under the Braille, the letters, a
symbol of the margins or the box of the information, never on a piece's name, never near a piece's corner, and never where
the plate would be left thinner than ``model3d.MIN_FLOOR_MM`` (under the water, cut 0.6 mm
from the top of the 1.8 mm base, 0.6 mm are left).
"""

from __future__ import annotations

import math
import string
from dataclasses import dataclass, field, replace

from manifold3d import Manifold
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

from . import letters
from .config import Config
from .geometry import polygons
from .model3d import MIN_FLOOR_MM, _cross_section, recess_depth

AVOID = ("braille", "letters", "north", "scale_bar", "qr", "qr_frame", "pin")  # what a cut does not cross
CLEAR_MM = 0.5  # ...and how far it keeps from them
LABEL_STROKE = 0.12  # the strokes of a piece's name, as a share of its height (at least LABEL_LEAST_MM)
LABEL_LEAST_MM = 0.8
KEY_STEP_MM = 0.5  # where a key cannot go, it is tried this much further along its cut, up and down
KEY_CLEAR_MM = 1.0  # a pocket keeps this far from a piece's name, and from the next pocket
JOINT_MARGIN_MM = 1.0  # a piece with its tabs keeps at least this much of the bed free on every side
JOINT_FLOOR_MM = 1.0  # no tab where less plate than this is left (under deep water)
BEYOND_MM = 5.0  # past the plate's own edges a piece's outline goes on this far, so it never runs along them
KEYS_APART_MM = 3.0  # the keys lie this far apart in chiavette.stl


@dataclass(frozen=True)
class Piece:
    name: str  # "A1": row A (the top one), column 1 (the left one)
    box: tuple[float, float, float, float]  # x0, y0, x1, y1: mm from the plate's bottom-left corner

    @property
    def size(self) -> tuple[float, float]:
        return self.box[2] - self.box[0], self.box[3] - self.box[1]


@dataclass(frozen=True)
class Key:
    """A butterfly key across a cut: its pocket, half in each piece, and the key that fits it."""

    x: float  # its middle, on the cut: mm from the plate's bottom-left corner
    y: float
    axis: str  # "x": on an upright cut, the key lying left to right; "y": on a cut across, lying bottom to top
    between: tuple[str, str]  # the two pieces it joins: left and right, or top and bottom

    def as_dict(self) -> dict:
        return {"x_mm": round(self.x, 2), "y_mm": round(self.y, 2), "axis": self.axis, "between": list(self.between)}


@dataclass(frozen=True)
class Joint:
    """A tab of one piece that goes into the next across a cut, and its hole."""

    x: float  # the middle of its neck, on the cut: mm from the plate's bottom-left corner
    y: float
    axis: str  # "x": on an upright cut, the tab going right; "y": on a cut across, the tab going down
    between: tuple[str, str]  # the piece that has the tab and the one that has the hole
    tab: Polygon  # from a little inside its own piece to its head
    hole: Polygon  # the same, pieces.joint_gap_mm larger

    def as_dict(self) -> dict:
        return {"x_mm": round(self.x, 2), "y_mm": round(self.y, 2), "axis": self.axis, "between": list(self.between),
                "outline_mm": [[round(a, 2), round(b, 2)] for a, b in self.tab.exterior.coords[:-1]]}


@dataclass
class Pieces:
    bed_mm: tuple[float, float]  # the printer's bed (size.bed_mm)
    usable_mm: tuple[float, float]  # the largest piece: the bed less pieces.margin_mm on each side
    plate_mm: tuple[float, float]  # the whole plate
    xs: list[float]  # the plate's left edge, the cuts from the left, its right edge
    ys: list[float]  # the plate's bottom edge, the cuts from the bottom up, its top edge
    pieces: list[Piece]  # row by row from the top, each row from the left
    moved: list[dict] = field(default_factory=list)  # cuts moved off something: {"axis", "from_mm", "to_mm"}
    crossing: list[dict] = field(default_factory=list)  # cuts that could not be moved off: {"axis", "at_mm"}
    keys: list[Key] = field(default_factory=list)  # pieces.joint = "keys": the butterfly keys across the cuts
    keys_missing: list[dict] = field(default_factory=list)  # edges with fewer keys than keys_per_cut: {"between", "placed", "wanted"}
    key: dict = field(default_factory=dict)  # the size of a key and its pocket (key_info), with the keys
    joints: list[Joint] = field(default_factory=list)  # pieces.joint = "dovetail" or "puzzle": the tabs across the cuts
    joints_missing: list[dict] = field(default_factory=list)  # edges with fewer tabs than joints_per_cut
    joint: dict = field(default_factory=dict)  # the shape and size of a tab (joint_info)

    @property
    def rows(self) -> int:
        return len(self.ys) - 1

    @property
    def columns(self) -> int:
        return len(self.xs) - 1

    def as_dict(self) -> dict:
        r = lambda v: round(v, 3)
        return {"bed_mm": list(self.bed_mm), "usable_mm": [r(v) for v in self.usable_mm],
                "plate_mm": [r(v) for v in self.plate_mm], "rows": self.rows, "columns": self.columns,
                "cuts_x_mm": [r(v) for v in self.xs[1:-1]], "cuts_y_mm": [r(v) for v in self.ys[1:-1]],
                "pieces": [{"name": p.name, "box_mm": [r(v) for v in p.box]} for p in self.pieces],
                "moved": self.moved, "crossing": self.crossing, "keys": [k.as_dict() for k in self.keys],
                "keys_missing": self.keys_missing, "key": self.key, "joints": [j.as_dict() for j in self.joints],
                "joints_missing": self.joints_missing, "joint": self.joint}


def usable_bed(cfg: Config) -> tuple[float, float]:
    """The largest piece the printer takes: its bed less ``pieces.margin_mm`` on each side."""
    w, d = cfg.size.bed
    m = cfg.pieces.margin_mm
    return max(w - 2 * m, 1.0), max(d - 2 * m, 1.0)


def has_tabs(cfg: Config) -> bool:
    return cfg.pieces.joint in ("dovetail", "puzzle") and cfg.pieces.joints_per_cut > 0


def piece_bed(cfg: Config) -> tuple[float, float]:
    """The largest piece of a plate that is cut: ``usable_bed``, and with tabs also the bed less a tab and
    ``JOINT_MARGIN_MM`` on each side (the tabs go into the margin, they do not take it all)."""
    a, b = usable_bed(cfg)
    if not has_tabs(cfg):
        return a, b
    out = cfg.pieces.joint_mm + 2 * JOINT_MARGIN_MM
    return max(min(a, cfg.size.bed[0] - out), 1.0), max(min(b, cfg.size.bed[1] - out), 1.0)


def fits(width_mm: float, height_mm: float, usable: tuple[float, float]) -> bool:
    """A plate this size fits the bed in one piece, as it is or turned by a quarter."""
    a, b = usable
    return (width_mm <= a + 1e-6 and height_mm <= b + 1e-6) or (width_mm <= b + 1e-6 and height_mm <= a + 1e-6)


def row_name(i: int) -> str:
    """A, B, ... Z, then AA, AB, ..."""
    letters_ = string.ascii_uppercase
    return letters_[i] if i < 26 else row_name(i // 26 - 1) + letters_[i % 26]


def grid(width_mm: float, height_mm: float, usable: tuple[float, float]) -> tuple[int, int, float, float]:
    """(columns, rows, the widest and the deepest a piece may be): the fewest equal pieces,
    with the bed as it is or turned by a quarter (as it is, when both give as many)."""
    best = None
    for a, b in (usable, usable[::-1]):
        cols, rows = math.ceil(width_mm / a - 1e-9), math.ceil(height_mm / b - 1e-9)
        if best is None or cols * rows < best[0] * best[1]:
            best = (cols, rows, a, b)
    return best


def avoid_spans(layers, axis: int, whole=()) -> list[tuple[float, float]]:
    """Where a cut across ``axis`` (0: a cut at some x, 1: at some y) must not fall: the extent
    of each piece of Braille, letters, north symbols, scale bar, QR code and position pins, and
    of each shape in ``whole`` (the box of the information: one piece holds all of it)."""
    out = []
    shapes = [(p, CLEAR_MM) for lyr in layers if lyr.role in AVOID for p in polygons(lyr.geom)]
    shapes += [(p, 0.0) for g in whole for p in polygons(g)]  # a cut along the very edge of the box is the best of all
    for p, clear in shapes:
        b = p.bounds
        out.append((b[axis] - clear, b[axis + 2] + clear))
    out.sort()
    merged: list[list[float]] = []
    for a, b in out:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _cuts(length: float, n: int, most: float, avoid: list[tuple[float, float]], move: float,
          axis: str) -> tuple[list[float], list[dict], list[dict]]:
    """The edges of ``n`` equal pieces along a side ``length`` long, each cut moved off
    ``avoid`` to the nearest free place within ``move`` where every piece is at most ``most``."""
    edges, moved, crossing = [0.0], [], []
    for k in range(1, n):
        even = length * k / n
        lo, hi = max(length - (n - k) * most, edges[-1]), edges[-1] + most
        at = even
        hit = next(((a, b) for a, b in avoid if a < even < b), None)
        if hit:
            free = [x for x in hit if abs(x - even) <= move + 1e-9 and lo - 1e-9 <= x <= hi + 1e-9 and 0 < x < length]
            if free:
                at = min(free, key=lambda x: abs(x - even))
                moved.append({"axis": axis, "from_mm": round(even, 3), "to_mm": round(at, 3)})
            else:
                crossing.append({"axis": axis, "at_mm": round(even, 3)})
        edges.append(at)
    return [*edges, length], moved, crossing


def plan(width_mm: float, height_mm: float, cfg: Config, layers=(), plate=None, base_mm: float | None = None,
         prefix: str = "", whole=()) -> Pieces | None:
    """How a plate this size is cut to fit the printer's bed, and where its keys go; None when it
    fits in one piece or ``pieces.enabled`` is false. ``layers`` (the model's) say where the cuts
    and the keys must not fall; ``plate`` is its outline (a rectangle if not given), ``base_mm``
    its thickness (``output.base_mm`` if not given), ``prefix`` goes before the names cut under
    the pieces (``L`` for the legend's), where no key goes either; ``whole`` are shapes (the box of the
    information) that no cut crosses and no key goes under."""
    usable = usable_bed(cfg)
    if not cfg.pieces.enabled or fits(width_mm, height_mm, usable):
        return None
    usable = piece_bed(cfg)
    cols, rows, most_w, most_h = grid(width_mm, height_mm, usable)
    move = cfg.pieces.move_mm
    xs, mx, cx = _cuts(width_mm, cols, most_w, avoid_spans(layers, 0, whole), move, "x")
    ys, my, cy = _cuts(height_mm, rows, most_h, avoid_spans(layers, 1, whole), move, "y")
    pieces = [Piece(f"{row_name(r)}{c + 1}", (xs[c], ys[rows - 1 - r], xs[c + 1], ys[rows - r]))
              for r in range(rows) for c in range(cols)]
    p = Pieces(cfg.size.bed, usable, (width_mm, height_mm), xs, ys, pieces, mx + my, cx + cy)
    base = cfg.base_mm if base_mm is None else base_mm
    outline = box(0, 0, width_mm, height_mm) if plate is None else plate
    if has_tabs(cfg):
        blocked = no_go(p, cfg, layers, base, JOINT_FLOOR_MM, prefix, whole)
        points = unary_union([lyr.geom for lyr in layers if lyr.role == "object" and cfg.shape(lyr.cls)])
        p.joints, p.joints_missing = _joints(p, cfg, blocked, points, outline)
        p.joint = joint_info(cfg)
    elif cfg.pieces.joint == "keys" and cfg.pieces.keys_per_cut > 0:
        p.keys, p.keys_missing = _keys(p, cfg, no_keys(p, cfg, layers, base, prefix, whole), outline)
        p.key = key_info(cfg)
    return p


def plan_for(t, cfg: Config, prefix: str = "") -> Pieces | None:
    """``plan`` for a tactile model (model3d.TactileModel), kept off the box of its information."""
    b = getattr(t, "info_box", None) or {}
    whole = [box(b["x_mm"], b["y_mm"], b["x_mm"] + b["w_mm"], b["y_mm"] + b["h_mm"])] if b else []
    return plan(t.width_mm, t.height_mm, cfg, t.layers, t.plate, t.base_mm, prefix, whole)


def seams(p: Pieces) -> list[tuple[str, float, float, float, tuple[str, str]]]:
    """Each edge two pieces share: (the cut's axis, where the cut is, where the edge starts and
    ends along it, the two pieces: left and right, or top and bottom), row by row from the top."""
    out, rows = [], p.rows
    for r in range(rows):  # r: rows from the top, ys: edges from the bottom
        for c in range(1, p.columns):
            out.append(("x", p.xs[c], p.ys[rows - 1 - r], p.ys[rows - r], (f"{row_name(r)}{c}", f"{row_name(r)}{c + 1}")))
        if r < rows - 1:
            for c in range(p.columns):
                out.append(("y", p.ys[rows - 1 - r], p.xs[c], p.xs[c + 1],
                            (f"{row_name(r)}{c + 1}", f"{row_name(r + 1)}{c + 1}")))
    return out


def key_shape(cfg: Config, x: float = 0.0, y: float = 0.0, axis: str = "x", gap: float = 0.0) -> Polygon:
    """A pocket: a bow tie ``key_mm`` long across the cut, ``key_width_mm`` wide at its ends and
    ``key_waist_mm`` in the middle, on the cut, at (x, y); with ``gap``, the key: that much
    smaller on every side."""
    k = cfg.pieces
    a, b, c = k.key_mm / 2, k.key_width_mm / 2, k.key_waist_mm / 2
    shape = Polygon([(-a, -b), (0, -c), (a, -b), (a, b), (0, c), (-a, b)])
    if gap > 0:
        shape = shape.buffer(-gap, join_style="mitre")
    if axis == "y":
        shape = affinity.rotate(shape, 90, origin=(0, 0))
    return affinity.translate(shape, x, y)


def key_depth(cfg: Config) -> float:
    """How deep a pocket is cut from below: ``key_depth_mm`` in whole layers."""
    return cfg.printer.whole(cfg.pieces.key_depth_mm)


def key_thickness(cfg: Config) -> float:
    """How thick a key is: its pocket less ``key_gap_mm``, in whole layers rounded down, so it
    never stands out under the plate."""
    pr, t = cfg.printer, key_depth(cfg) - cfg.pieces.key_gap_mm
    if not pr.whole_layers:
        return round(t, 6)
    return round(max(1, math.floor(t / pr.layer_mm + 1e-6)) * pr.layer_mm, 6)


def key_info(cfg: Config) -> dict:
    """The size of a key and of its pocket, for the notes and the pictures."""
    k = cfg.pieces
    return {"length_mm": k.key_mm, "width_mm": k.key_width_mm, "waist_mm": k.key_waist_mm, "depth_mm": key_depth(cfg),
            "gap_mm": k.key_gap_mm, "thick_mm": key_thickness(cfg), "per_cut": k.keys_per_cut}


def no_go(p: Pieces, cfg: Config, layers, base_mm: float, floor_mm: float, prefix: str = "", whole=()):
    """Where nothing that joins the pieces may go: under the Braille, the letters and the symbols of the
    margins (``AVOID``, ``CLEAR_MM`` around them) and under ``whole`` (the box of the information), on the
    names cut under the pieces, and where a recess from the top (the water) leaves less than ``floor_mm``."""
    out = [g.buffer(CLEAR_MM) for g in whole]
    for lyr in layers:
        if lyr.role in AVOID:
            out.append(lyr.geom.buffer(CLEAR_MM))
        elif lyr.role == "terrain" and lyr.height_mm < 0 and base_mm - recess_depth(lyr.height_mm, base_mm) < floor_mm - 1e-9:
            out.append(lyr.geom)
    if cfg.pieces.label:
        for piece in p.pieces:
            shape = label_shape(piece, cfg, prefix)
            if shape is not None:
                out.append(shape.buffer(KEY_CLEAR_MM))
    return unary_union(out)


def no_keys(p: Pieces, cfg: Config, layers, base_mm: float, prefix: str = "", whole=()):
    """``no_go`` for the pockets of the keys: ``MIN_FLOOR_MM`` stay over a pocket."""
    return no_go(p, cfg, layers, base_mm, MIN_FLOOR_MM + key_depth(cfg), prefix, whole)


def _places(p: Pieces, n: int, width: float, edge: float, plate, fits_at) -> tuple[list[tuple], list[dict]]:
    """Where ``n`` joints ``width`` wide go along each edge two pieces share, each in its own share of the
    edge (where that has no room, anywhere else along the edge, clear of the others), as near its middle as ``fits_at(x, y, axis, room)`` lets it (``room``: the two pieces, prepared), at
    least ``edge`` from the pieces' corners: (x, y, axis, the two pieces), and the edges with fewer."""
    room = (width + KEY_CLEAR_MM) / 2  # each within its share of the edge
    boxes = {q.name: box(*q.box) for q in p.pieces}
    found, missing = [], []
    for axis, at, lo, hi, between in seams(p):
        inside = prep(boxes[between[0]].union(boxes[between[1]]).intersection(plate))
        share, here = (hi - lo) / n, []

        def place(best: float, a: float, b: float, at=at, axis=axis, inside=inside, here=here) -> bool:
            """The free place nearest to ``best`` between ``a`` and ``b``, kept in ``here``."""
            if b < a - 1e-9:
                return False
            best = min(max(best, a), b)
            tries, j = [best], 1
            while best - j * KEY_STEP_MM >= a - 1e-9 or best + j * KEY_STEP_MM <= b + 1e-9:
                tries += [v for v in (best + j * KEY_STEP_MM, best - j * KEY_STEP_MM) if a - 1e-9 <= v <= b + 1e-9]
                j += 1
            for v in tries:
                x, y = (at, v) if axis == "x" else (v, at)
                if all(abs(v - o) >= 2 * room - 1e-9 for o in here) and fits_at(x, y, axis, inside):
                    here.append(v)
                    return True
            return False
        left_over = [i for i in range(n) if not place(lo + (i + 0.5) * share, max(lo + i * share + room, lo + edge),
                                                      min(lo + (i + 1) * share - room, hi - edge))]
        for i in left_over:
            place(lo + (i + 0.5) * share, lo + edge, hi - edge)
        found += [(*((at, v) if axis == "x" else (v, at)), axis, between) for v in sorted(here)]
        if len(here) < n:
            missing.append({"between": list(between), "placed": len(here), "wanted": n})
    return found, missing


def _keys(p: Pieces, cfg: Config, blocked, plate) -> tuple[list[Key], list[dict]]:
    """``keys_per_cut`` keys along each edge two pieces share (``_places``), inside the two pieces and the
    plate, off ``blocked``."""
    k = cfg.pieces
    hit = None if blocked.is_empty else prep(blocked)

    def fits_at(x: float, y: float, axis: str, inside) -> bool:
        shape = key_shape(cfg, x, y, axis)
        return inside.contains(shape) and (hit is None or not hit.intersects(shape))
    edge = max(k.key_edge_mm, k.key_width_mm / 2 + KEY_CLEAR_MM)  # never across the next cut
    found, missing = _places(p, k.keys_per_cut, k.key_width_mm, edge, plate, fits_at)
    return [Key(*f) for f in found], missing


def joint_shape(cfg: Config, x: float = 0.0, y: float = 0.0, axis: str = "x", gap: float = 0.0) -> Polygon:
    """A tab whose neck is at (x, y) on a cut, from 1 mm inside its own piece to its head ``joint_mm`` into
    the next one: to the right on an upright cut, down on a cut across. With ``gap``, its hole."""
    k, r = cfg.pieces, cfg.pieces.joint_round_mm
    n, w, length = k.joint_neck_mm / 2, k.joint_width_mm / 2, k.joint_mm
    far = 4 * (w + length)  # its own piece, as far as the rounding can see
    if k.joint == "puzzle":
        a = 0.375 * length  # a round head, three quarters of the tab
        head = affinity.translate(affinity.scale(Point(0, 0).buffer(1.0, 24), a, w), length - a, 0.0)
        shape = unary_union([head, box(-far, -n, length - a, n)])
    else:
        shape = unary_union([Polygon([(0, -n), (length, -w), (length, w), (0, n)]), box(-far, -n, 0.01, n)])
        shape = shape.buffer(-r, 16).buffer(r, 16)  # the corners of the head
    shape = unary_union([shape, box(-far, -far, 0.0, far)]).buffer(r, 16).buffer(-r, 16)  # ...and where the neck leaves the piece
    if gap > 0:
        shape = shape.buffer(gap, 16)
    shape = shape.intersection(box(-1.0, -(w + r + 1), length + 1, w + r + 1))
    if axis == "y":
        shape = affinity.rotate(shape, -90, origin=(0, 0))
    return affinity.translate(shape, x, y)


def joint_info(cfg: Config) -> dict:
    """The shape and the size of a tab as it comes out (its corners rounded), for the notes."""
    k, tab = cfg.pieces, joint_shape(cfg)
    across = [tab.intersection(LineString([(x, -99), (x, 99)])).length for x in (k.joint_mm * i / 60 for i in range(1, 60))]
    head = max(across[30:])  # (near the cut it is wide again, where its neck joins the piece)
    return {"kind": k.joint, "length_mm": k.joint_mm, "width_mm": round(head, 1), "neck_mm": round(min(across[:30]), 1),
            "gap_mm": k.joint_gap_mm, "per_cut": k.joints_per_cut}


def _joints(p: Pieces, cfg: Config, blocked, points, plate) -> tuple[list[Joint], list[dict]]:
    """``joints_per_cut`` tabs along each edge two pieces share (``_places``), off ``blocked``; off the point
    symbols too (``points``: a tree cut by a tab is hard to read), where there is such a place."""
    k = cfg.pieces
    hit, soft = (None if g.is_empty else prep(g) for g in (blocked, points))

    def free(x: float, y: float, axis: str, inside) -> bool:
        shape = joint_shape(cfg, x, y, axis, k.joint_gap_mm)
        return inside.contains(shape) and (hit is None or not hit.intersects(shape))

    def clear(x: float, y: float, axis: str, inside) -> bool:
        return free(x, y, axis, inside) and (soft is None or not soft.intersects(joint_shape(cfg, x, y, axis, k.joint_gap_mm)))
    edge = max(k.joint_edge_mm, k.joint_width_mm / 2 + k.joint_mm + KEY_CLEAR_MM)  # clear of the tabs of the next cut
    found, missing = _places(p, k.joints_per_cut, k.joint_width_mm, edge, plate, clear)
    if missing and soft is not None:
        again, missing = _places(p, k.joints_per_cut, k.joint_width_mm, edge, plate, free)
        short = {tuple(f[3]) for f in again} - {tuple(f[3]) for f in found}
        count = lambda fs, b: sum(f[3] == b for f in fs)
        found = [f for f in found if count(found, f[3]) >= count(again, f[3])] + [
            f for f in again if f[3] in short or count(again, f[3]) > count(found, f[3])]
    return [Joint(x, y, axis, between, joint_shape(cfg, x, y, axis), joint_shape(cfg, x, y, axis, k.joint_gap_mm))
            for x, y, axis, between in found], missing


def piece_outline(p: Pieces, piece: Piece) -> Polygon:
    """A piece seen from above: its rectangle with its tabs, without the holes for the tabs of its neighbours.
    Past the plate's own edges it goes on ``BEYOND_MM``."""
    x0, y0, x1, y1 = piece.box
    w, h = p.plate_mm
    whole = box(x0 - BEYOND_MM if x0 <= 1e-9 else x0, y0 - BEYOND_MM if y0 <= 1e-9 else y0,
                x1 + BEYOND_MM if x1 >= w - 1e-9 else x1, y1 + BEYOND_MM if y1 >= h - 1e-9 else y1)
    tabs = [j.tab for j in p.joints if j.between[0] == piece.name]
    holes = [j.hole for j in p.joints if j.between[1] == piece.name]
    return unary_union([whole, *tabs]).difference(unary_union(holes))


def pockets(p: Pieces, cfg: Config) -> Manifold:
    """The pockets of the keys, as one solid: from just under the plate up to ``key_depth``."""
    cs = _cross_section(unary_union([key_shape(cfg, k.x, k.y, k.axis) for k in p.keys]))
    return cs.extrude(key_depth(cfg) + 0.01).translate((0.0, 0.0, -0.01))


def carve(solid: Manifold, p: Pieces, cfg: Config, pocket: Manifold | None = None) -> Manifold:
    """The solid with the pockets of the keys cut into its underside (``pocket``: ``pockets``,
    when already made). A solid that starts above them (a part on top of the plate) stays as it is."""
    if not p.keys or solid.is_empty() or solid.bounding_box()[2] >= key_depth(cfg) - 1e-6:
        return solid
    return solid - (pocket if pocket is not None else pockets(p, cfg))


def key_solid(cfg: Config) -> Manifold:
    """One key lying flat, its middle at (0, 0): its pocket ``key_gap_mm`` smaller on every side,
    ``key_thickness`` thick."""
    return _cross_section(key_shape(cfg, gap=cfg.pieces.key_gap_mm)).extrude(key_thickness(cfg))


def keys_solid(n: int, cfg: Config) -> Manifold:
    """``n`` keys lying flat in rows, ``KEYS_APART_MM`` apart, rows as wide as the bed takes."""
    k, one = cfg.pieces, key_solid(cfg)
    dx, dy = k.key_mm + KEYS_APART_MM, k.key_width_mm + KEYS_APART_MM
    per_row = max(1, int((usable_bed(cfg)[0] + KEYS_APART_MM) // dx))
    return Manifold.compose([one.translate((k.key_mm / 2 + (i % per_row) * dx, k.key_width_mm / 2 + (i // per_row) * dy, 0.0))
                             for i in range(n)])


def _slices(solid: Manifold, cuts: list[float], normal: tuple[float, float, float]) -> list[Manifold]:
    """The solid cut at each of ``cuts`` across ``normal``, from the lowest slice up."""
    out, rest = [], solid
    for c in cuts:
        above, below = rest.split_by_plane(normal, c)
        out.append(below)
        rest = above
    return [*out, rest]


def cut(solid: Manifold, p: Pieces) -> list[Manifold]:
    """The solid in pieces, in the order of ``p.pieces`` (an empty solid where a piece holds
    nothing of it)."""
    if p.joints:
        return [_piece(solid, p, piece) for piece in p.pieces]
    columns = _slices(solid, p.xs[1:-1], (1.0, 0.0, 0.0))
    cells = [_slices(col, p.ys[1:-1], (0.0, 1.0, 0.0)) for col in columns]  # cells[column][row from the bottom]
    return [cells[c][p.rows - 1 - r] for r in range(p.rows) for c in range(p.columns)]


def _piece(solid: Manifold, p: Pieces, piece: Piece) -> Manifold:
    """What of the solid is within a piece's ``piece_outline``."""
    if solid.is_empty():
        return solid
    shape = piece_outline(p, piece)
    x0, y0, x1, y1 = shape.bounds
    for normal, at in (((1.0, 0.0, 0.0), x0 - 1), ((-1.0, 0.0, 0.0), -x1 - 1), ((0.0, 1.0, 0.0), y0 - 1), ((0.0, -1.0, 0.0), -y1 - 1)):
        solid = solid.trim_by_plane(normal, at)  # first the neighbourhood: quicker
    if solid.is_empty():
        return solid
    z0, z1 = solid.bounding_box()[2], solid.bounding_box()[5]
    return solid ^ _cross_section(shape).extrude(z1 - z0 + 2).translate((0.0, 0.0, z0 - 1))


def label_shape(piece: Piece, cfg: Config, prefix: str = ""):
    """The piece's name as it is cut into its underside: in the middle, mirrored left to right
    so it reads when the piece is turned over; None when it does not fit in the piece."""
    h = cfg.pieces.label_mm
    spec = replace(cfg.letters, height_mm=h, stroke_mm=max(LABEL_LEAST_MM, LABEL_STROKE * h), style="plain")
    text = prefix + piece.name
    w = letters.width_mm(text, spec)
    pw, ph = piece.size
    if w + 2 * h > pw or 3 * h > ph:
        return None
    cx, cy = (piece.box[0] + piece.box[2]) / 2, (piece.box[1] + piece.box[3]) / 2
    shape = letters.shape(text, spec, cx - w / 2, cy + h / 2)
    return affinity.scale(shape, -1.0, 1.0, origin=(cx, cy))


def label(solid: Manifold, piece: Piece, cfg: Config, prefix: str = "") -> Manifold:
    """The piece with its name cut into its underside (``pieces.label``)."""
    if not cfg.pieces.label or solid.is_empty():
        return solid
    shape = label_shape(piece, cfg, prefix)
    depth = cfg.printer.whole(cfg.pieces.label_depth_mm)
    if shape is None or depth <= 0:
        return solid
    cs = _cross_section(shape)
    if cs.is_empty():
        return solid
    return solid - cs.extrude(depth + 0.01).translate((0.0, 0.0, -0.01))
