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

With ``pieces.keys`` the pieces hold together with butterfly keys ("il top sarebbe una feature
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
from shapely.geometry import Polygon, box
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
    keys: list[Key] = field(default_factory=list)  # pieces.keys: the butterfly keys across the cuts
    keys_missing: list[dict] = field(default_factory=list)  # edges with fewer keys than keys_per_cut: {"between", "placed", "wanted"}
    key: dict = field(default_factory=dict)  # the size of a key and its pocket (key_info), with pieces.keys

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
                "keys_missing": self.keys_missing, "key": self.key}


def usable_bed(cfg: Config) -> tuple[float, float]:
    """The largest piece the printer takes: its bed less ``pieces.margin_mm`` on each side."""
    w, d = cfg.size.bed
    m = cfg.pieces.margin_mm
    return max(w - 2 * m, 1.0), max(d - 2 * m, 1.0)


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
    shapes = [p for lyr in layers if lyr.role in AVOID for p in polygons(lyr.geom)] + [p for g in whole for p in polygons(g)]
    for p in shapes:
        b = p.bounds
        out.append((b[axis] - CLEAR_MM, b[axis + 2] + CLEAR_MM))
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
    cols, rows, most_w, most_h = grid(width_mm, height_mm, usable)
    move = cfg.pieces.move_mm
    xs, mx, cx = _cuts(width_mm, cols, most_w, avoid_spans(layers, 0, whole), move, "x")
    ys, my, cy = _cuts(height_mm, rows, most_h, avoid_spans(layers, 1, whole), move, "y")
    pieces = [Piece(f"{row_name(r)}{c + 1}", (xs[c], ys[rows - 1 - r], xs[c + 1], ys[rows - r]))
              for r in range(rows) for c in range(cols)]
    p = Pieces(cfg.size.bed, usable, (width_mm, height_mm), xs, ys, pieces, mx + my, cx + cy)
    if cfg.pieces.keys and cfg.pieces.keys_per_cut > 0:
        base = cfg.base_mm if base_mm is None else base_mm
        outline = box(0, 0, width_mm, height_mm) if plate is None else plate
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


def no_keys(p: Pieces, cfg: Config, layers, base_mm: float, prefix: str = "", whole=()):
    """Where no pocket may go: under the Braille, the letters and the symbols of the margins
    (``AVOID``, ``CLEAR_MM`` around them) and under ``whole`` (the box of the information), on the
    names cut under the pieces, and where a recess from the top (the water) leaves less than
    ``MIN_FLOOR_MM`` over the pocket."""
    depth, out = key_depth(cfg), [g.buffer(CLEAR_MM) for g in whole]
    for lyr in layers:
        if lyr.role in AVOID:
            out.append(lyr.geom.buffer(CLEAR_MM))
        elif lyr.role == "terrain" and lyr.height_mm < 0:
            floor = base_mm - recess_depth(lyr.height_mm, base_mm)
            if floor - depth < MIN_FLOOR_MM - 1e-9:
                out.append(lyr.geom)
    if cfg.pieces.label:
        for piece in p.pieces:
            shape = label_shape(piece, cfg, prefix)
            if shape is not None:
                out.append(shape.buffer(KEY_CLEAR_MM))
    return unary_union(out)


def _keys(p: Pieces, cfg: Config, blocked, plate) -> tuple[list[Key], list[dict]]:
    """``keys_per_cut`` keys along each edge two pieces share, each in its own share of the
    edge, as near its middle as it can be: at least ``key_edge_mm`` from the pieces' corners,
    inside the two pieces and the plate, off ``blocked``."""
    k, n = cfg.pieces, cfg.pieces.keys_per_cut
    edge = max(k.key_edge_mm, k.key_width_mm / 2 + KEY_CLEAR_MM)  # never across the next cut
    room = (k.key_width_mm + KEY_CLEAR_MM) / 2  # each key within its share of the edge
    boxes = {q.name: box(*q.box) for q in p.pieces}
    hit = None if blocked.is_empty else prep(blocked)
    keys, missing = [], []
    for axis, at, lo, hi, between in seams(p):
        inside = prep(boxes[between[0]].union(boxes[between[1]]).intersection(plate))
        share, placed = (hi - lo) / n, 0
        for i in range(n):
            a = max(lo + i * share + room, lo + edge)
            b = min(lo + (i + 1) * share - room, hi - edge)
            if b < a - 1e-9:
                continue
            best = min(max(lo + (i + 0.5) * share, a), b)
            tries, j = [best], 1
            while best - j * KEY_STEP_MM >= a - 1e-9 or best + j * KEY_STEP_MM <= b + 1e-9:
                tries += [v for v in (best + j * KEY_STEP_MM, best - j * KEY_STEP_MM) if a - 1e-9 <= v <= b + 1e-9]
                j += 1
            for v in tries:
                x, y = (at, v) if axis == "x" else (v, at)
                shape = key_shape(cfg, x, y, axis)
                if inside.contains(shape) and (hit is None or not hit.intersects(shape)):
                    keys.append(Key(x, y, axis, between))
                    placed += 1
                    break
        if placed < n:
            missing.append({"between": list(between), "placed": placed, "wanted": n})
    return keys, missing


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
    columns = _slices(solid, p.xs[1:-1], (1.0, 0.0, 0.0))
    cells = [_slices(col, p.ys[1:-1], (0.0, 1.0, 0.0)) for col in columns]  # cells[column][row from the bottom]
    return [cells[c][p.rows - 1 - r] for r in range(p.rows) for c in range(p.columns)]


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
