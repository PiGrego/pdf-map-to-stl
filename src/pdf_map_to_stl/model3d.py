"""Step 4: tactile layers at print scale, the watertight 3D solid, and the STL file.

Each terrain class and object class becomes a *layer*: its 2D shape in millimetres
plus a height. Some classes also get a *texture* layer (raised dots or ridges on top),
so classes at the same height can still be told apart by touch (``features.textures``
switches all textures off). Line objects (walls) are redrawn along their centre line at
least ``min_width_mm`` wide, with the ends and corners set in ``[smoothing]``; point
objects (trees) become standard symbols (``shape``, ``features.standard_symbols``).
The model also carries what a blind reader needs to use it without help:

* **north symbols** at the top-right and bottom-left corners (``features.north_symbol``),
  and optionally a cut top-right corner (``output.orientation_corner_mm``);
* a **Braille title** (and scale) at the top left, at standard Braille size (never scaled);
* a **scale bar** under the title: as long as a round distance on the ground, with ticks
  and the distance in Braille (``features.scale_bar``, ``[scale_bar]``).

The solid is the base plate, plus every raised layer extruded on top of it, minus every
recessed layer cut into it, plus the Braille dots, merged by ``manifold3d`` so the result
is always one closed (printable) mesh.

Coordinates: millimetres on the printed model, origin at the bottom-left, y up.
"""

from __future__ import annotations

import math
import re
import struct
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path

import numpy as np
import shapely
from manifold3d import CrossSection, FillRule, JoinType, Manifold, Mesh, OpType
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from . import braille, i18n, letters
from .compose import MapModel
from .config import CORNERS, GROOVES, Config, PrintRules, Texture
from .generalize import generalize
from .geo import GeoPoint, pins, qr_link, qr_matrix
from .geometry import areal, polygons
from .relief import Relief, Surface, smooth_surface
from .scene import PT_TO_MM

MIN_FLOOR_MM = 0.4  # a recess always leaves at least this much plate under it
EDGE_PAD_MM = 5.0  # margin around Braille text
BAR_GAP_MM = 3.0  # scale bar: space between the title and the bar, and between the bar and its label
MIN_PRINT_AREA_MM2 = 0.05  # polygons smaller than this are numerical dust, not features
# Writing the STL (printable_mesh): far below what a printer or a finger can resolve.
MERGE_MM = 1e-4  # edges shorter than this are collapsed
SEPARATE_MM = 0.002  # volumes that touch along an edge are moved at most this far apart there
WELD_MM = 1e-5  # vertices closer than this are one vertex for a slicer that welds nearby vertices
FIT_SCALE_STEP = 0.2  # narrow pieces: the pattern is tried this much smaller at each step
FIT_SHIFTS = 4  # narrow pieces: positions of the pattern tried per pitch, in each direction
LIFT_CUT_MM = 0.2  # slopes (relief): everything above this height moves up with its band
DRAPE_OVERLAP_MM = 0.01  # slopes: pieces overlap this much instead of only touching (one closed body)


@dataclass
class Layer:
    cls: str
    role: str  # "terrain" | "object" | "texture" | "braille" | "groove" (cut into what is under it) | "domes" (on a forest)
    height_mm: float  # top above the base plate (negative = recessed)
    geom: BaseGeometry  # model mm
    z0_mm: float = 0.0  # bottom above the base plate (textures sit on their class)
    on: str = ""  # for textures: the class they belong to
    profile: str = "flat"  # objects: "flat" or "dome" (rounded, see object_solid); pins also "cone"
    top_mm: float = 0.0  # a cone's flat top, mm across
    round_mm: float = 0.0  # the top edge rounded with this radius: each dot or ridge of a texture (Texture.edge),
    # what stands up with straight sides ([print] edge_layers)
    points: tuple = ()  # profile "beads": the centre of each dome
    size_mm: float = 0.0  # profile "beads": the width of each dome
    tip_mm: float = 0.0  # profile "cone": a round tip this wide (0 = a flat top top_mm across)


@dataclass
class TextureUse:
    """What the texture of one class became on the model, piece by piece
    (``generalize.narrow_texture``). The legend, the description and the tactile check
    use this, not the texture as set: they describe what the reader will feel."""

    pattern: Texture  # the texture as set for the class
    pieces: int = 0  # separate pieces of the class on the model
    normal: int = 0  # pieces with the pattern as set
    fitted: int = 0  # narrow pieces with the pattern moved or made smaller to fit
    smooth: int = 0  # pieces with no pattern
    smooth_area_mm2: float = 0.0
    smooth_where: list = field(default_factory=list)  # [x, y] mm of the largest smooth pieces
    scales: list = field(default_factory=list)  # size of each fitted pattern, as a share of the one set
    smooth_at: str = ""  # smooth pieces: "full" (at the height of the class) or "lowered" (under it)
    border_mm: float = 0.0  # width of the raised border around the area's texture; 0 = none
    narrow_area_mm2: float = 0.0  # parts of patterned pieces too narrow for the pattern, smooth (generalize.fill_narrow_parts)
    flat: bool = False  # a flat class whose height includes its texture: no room for the texture

    @property
    def smallest_scale(self) -> float:
        return min(self.scales, default=1.0)

    def shown(self, min_size_mm: float = 0.0) -> Texture | None:
        """The pattern a reader finds on this map: the one set if any piece has it, else
        the largest fitted one, else None (the class is smooth everywhere)."""
        if self.normal:
            return self.pattern
        if self.fitted:
            return scaled_texture(self.pattern, max(self.scales), min_size_mm)
        return None


@dataclass
class TactileModel:
    width_mm: float
    height_mm: float
    base_mm: float
    scale: float  # model mm per PDF pt
    layers: list[Layer]
    plate: BaseGeometry  # outline of the base plate (with the optional cut corner)
    map_box: tuple[float, float, float, float]  # where the map sits on the plate
    braille_dots: list[tuple[float, float]] = field(default_factory=list)
    braille_spec: braille.BrailleSpec = field(default_factory=braille.BrailleSpec)
    title: str = ""
    corner_mm: float = 0.0
    generalized: dict = field(default_factory=dict)  # what generalize.py changed
    positions: list[dict] = field(default_factory=list)  # position points: where they are on the plate
    relief: list[tuple[BaseGeometry, float]] = field(default_factory=list)  # slopes: (area, lift in mm)
    scale_bar: dict = field(default_factory=dict)  # the scale bar: metres, length_mm, divisions, label, where
    qr: dict = field(default_factory=dict)  # the QR code of position point 1: link, x_mm, y_mm, size_mm
    textures: dict = field(default_factory=dict)  # class -> TextureUse: what each texture became
    letters: list[str] = field(default_factory=list)  # what is also, or only, written in raised letters
    surface: Surface | None = None  # smooth slopes (relief.shape = "smooth"): the ground's height at every point
    printer: PrintRules | None = None  # [print]: domes cut flat, heights in layers (None: as before 5 December 2026)
    info_box: dict = field(default_factory=dict)  # the box of the information (info.layout): corner, x_mm, y_mm, w_mm, h_mm

    def tactile_layers(self) -> list[Layer]:
        """Terrain and object layers (the map's content, without textures and Braille)."""
        return [lyr for lyr in self.layers if lyr.role in ("terrain", "object")]

    @property
    def title_lines(self) -> list[str]:
        """The Braille title, one string per line on the plate (``title`` joins them with " / ")."""
        return self.title.split(" / ") if self.title else []

    @property
    def plain_title(self) -> str:
        """The title as one line of text, for headings that are read aloud (no "/")."""
        return " ".join(self.title_lines)


# ----------------------------------------------------------------------------- layers


def _to_model(g: BaseGeometry, page_rect, scale: float) -> BaseGeometry:
    x0, _, _, y1 = page_rect
    g = affinity.translate(g, -x0, -y1)
    return affinity.scale(g, scale, -scale, origin=(0, 0))


def _drop_small(g: BaseGeometry, min_area: float) -> BaseGeometry:
    keep = [p for p in polygons(g) if p.area >= min_area]
    return unary_union(keep) if keep else Polygon()


@dataclass(frozen=True)
class ScaleBar:
    metres: float  # distance on the ground between the end ticks
    length_mm: float  # the same on the model
    divisions: int  # spaces between ticks (1 = ticks at the ends only)
    label: str  # the distance in words, also in Braille right of the bar


def scale_bar(cfg: Config, room_mm: float, metres_per_mm: float | None) -> ScaleBar | None:
    """The longest bar of ``scale_bar.parts`` equal parts of a round distance (1, 2, 2.5 or 5 times
    1, 10, 100... m) at most ``scale_bar.max_length_mm`` long that fits in ``room_mm`` with its
    Braille label; None if the scale is unknown or not even ``min_length_mm`` fits. With
    ``parts = 0``, the longest round distance (1, 2 or 5 times 1, 10, 100... m): a bar of 1 or 5
    units has 5 divisions (50 m: a tick every 10 m), one of 2 has 4, if the ticks are far enough apart."""
    sb = cfg.scale_bar
    if not metres_per_mm or metres_per_mm <= 0:
        return None
    if sb.parts:
        units = sorted((d * 10.0**k for k in range(-1, 6) for d in (1, 2, 2.5, 5)), reverse=True)
        candidates = [(round(u * sb.parts, 6), sb.parts) for u in units]
    else:
        candidates = [(m, 4 if str(m).startswith("2") else 5)
                      for m in sorted((d * 10**k for k in range(6) for d in (1, 2, 5)), reverse=True)]
    for metres, divisions in candidates:
        length = metres / metres_per_mm
        label = f"{metres / 1000:g} km" if metres >= 1000 else f"{metres:g} m"
        label_w = (len(braille.to_cells(label)) * cfg.braille.cell_spacing_mm if cfg.letters.braille
                   else letters.width_mm(label, cfg.letters))
        if length > sb.max_length_mm + 1e-6 or sb.width_mm + length + BAR_GAP_MM + label_w > room_mm + 1e-6:
            continue
        if length < sb.min_length_mm:
            return None
        if length / divisions < sb.min_tick_spacing_mm:
            divisions = 2 if sb.parts and length / 2 >= sb.min_tick_spacing_mm else 1
        return ScaleBar(metres, length, divisions, label)
    return None


def _label_height(cfg: Config) -> float:
    """Height of a short label (the scale bar's, the QR code's, north's n). They have room
    for one writing: raised letters only where the plate has no Braille."""
    return cfg.braille.cell_height_mm if cfg.letters.braille else cfg.letters.height_mm


QR_LETTERS_GAP_MM = 3.0  # between "qr" in Braille and "QR" in letters under it


def _qr_letters(cfg: Config, block_mm: float) -> bool:
    """"QR" in raised letters under its Braille: asked, the plate has Braille (else the label is in
    letters already), and both fit beside a code ``block_mm`` high (frame included)."""
    return (cfg.position.qr_letters and cfg.letters.braille
            and cfg.braille.cell_height_mm + QR_LETTERS_GAP_MM + cfg.letters.height_mm <= block_mm + 1e-6)


def _label_width(text: str, cfg: Config) -> float:
    return braille.width_mm(text, cfg.braille) if cfg.letters.braille else letters.width_mm(text, cfg.letters)


def _bar_label_x(bar: ScaleBar, cfg: Config, x: float) -> float:
    return x + cfg.scale_bar.width_mm + bar.length_mm + BAR_GAP_MM


def scale_bar_shapes(bar: ScaleBar, cfg: Config, x: float, y_top: float) -> tuple[BaseGeometry, list[tuple[float, float]]]:
    """The raised bar with its ticks, and the Braille dots of its label at its right (none
    where the plate has no Braille), in a band whose top-left corner is (x, y_top). The
    distance runs between the centres of the end ticks."""
    sb, spec = cfg.scale_bar, cfg.braille
    yc = y_top - max(sb.tick_mm, _label_height(cfg)) / 2
    half = sb.width_mm / 2
    x0 = x + half
    shapes = [box(x0, yc - half, x0 + bar.length_mm, yc + half)]
    for k in range(bar.divisions + 1):
        tx = x0 + bar.length_mm * k / bar.divisions
        long = k in (0, bar.divisions) or (sb.parts > 0 and bar.divisions % 2 == 0 and 2 * k == bar.divisions)
        reach = sb.tick_mm / 2 if long else sb.tick_mm * 0.3
        shapes.append(box(tx - half, yc - reach, tx + half, yc + reach))
    dots = braille.dot_centres(bar.label, spec, _bar_label_x(bar, cfg, x), yc + spec.cell_height_mm / 2)
    return unary_union(shapes), dots if cfg.letters.braille else []


@dataclass
class Margins:
    """The bands above and below the map, in model mm: the Braille title and a north
    symbol at the top; a north symbol and the position points' coordinates at the bottom."""

    top: float
    bottom: float
    north: bool  # a north symbol at the top right
    title_lines: list[str]
    geo_lines: list[str]
    geo_x: float  # where the coordinates start, right of the bottom north symbol
    bar: ScaleBar | None = None  # the scale bar
    bar_where: str = ""  # "beside": on the title's line; "top": under the title; "bottom": beside the bottom-left
    # north symbol; "under_coordinates": under the coordinates, at the bottom left
    bar_x: float = 0.0  # left edge of the bar's band
    bar_y: float = 0.0  # top edge of the band: down from the plate's top ("top"), up from its bottom ("bottom")
    qr: dict | None = None  # the QR code of point 1, bottom right: link, matrix, x, block, side, label_x, down
    geo_point_lines: list[int] = field(default_factory=list)  # Braille lines of each point's coordinates
    second_north: bool = False  # and one at the bottom left
    line_h: float = 0.0  # room of the north line, above the title
    letter_lines: list[str] = field(default_factory=list)  # the title in raised letters...
    letter_x: float = EDGE_PAD_MM  # ...its left edge: right of the Braille where it fits, else under it
    letter_down: float = 0.0  # ...and its top, down from that of the Braille
    geo_letters: list[str] = field(default_factory=list)  # the coordinates in raised letters


def margins(cfg: Config, w: float, title: str | None, geo: tuple[GeoPoint, ...] = (),
            region: tuple[float, float, float, float] | None = None,
            metres_per_mm: float | None = None) -> Margins:
    """Margins of a map ``w`` mm wide with this Braille title and these position points,
    and a scale bar if ``metres_per_mm`` (on the ground, per mm on the model) is known.
    Test tiles (``region``) have none."""
    spec, let = cfg.braille, cfg.letters
    north = cfg.features.north_symbol and region is None
    style = cfg.features.north_style
    second = north and style == "symbol" and cfg.features.second_north_symbol
    north_w = {"symbol": NORTH_W_MM, "line": 0.0, "arrow": ARROW_W_MM + _arrow_label_room(cfg),
               "rose": max(ROSE_MM, letters.width_mm("N", rose_letters(cfg)))}[style]
    north_h = {"symbol": NORTH_H_MM, "line": 0.0, "arrow": ARROW_H_MM,
               "rose": ROSE_MM + ROSE_LETTER_GAP_MM + cfg.features.rose_letter_mm}[style]
    line_h = NORTH_LINE_MM + NORTH_LINE_GAP_MM if north and style == "line" else 0.0  # above the title
    title = "" if region is not None else (title or "")
    room = w - 2 * EDGE_PAD_MM - (north_w + EDGE_PAD_MM if north and north_w else 0)
    lines = braille.wrap(title, _cells_that_fit(room, spec)) if title and let.braille else []
    title_h = (len(lines) - 1) * spec.line_spacing_mm + spec.cell_height_mm if lines else 0.0
    letter_lines, letter_x, letter_down = [], EDGE_PAD_MM, 0.0
    if title and let.letters:
        # With Braille, the name only (its scale is in the Braille): beside it, or under it.
        letter_lines = letters.wrap(SCALE_AT_END.sub("", title) if lines else title, room, let)
        braille_w = max([braille.width_mm(s, spec) for s in lines] + [0.0])
        if len(lines) and len(letter_lines) == 1 and braille_w + LETTERS_GAP_MM + letters.width_mm(letter_lines[0], let) <= room:
            letter_x = EDGE_PAD_MM + braille_w + LETTERS_GAP_MM
        elif lines:
            letter_down = title_h + BAR_GAP_MM
        title_h = max(title_h, letter_down + let.block_height_mm(len(letter_lines)))
    # Bottom margin: north symbol at the left, then the position points' coordinates, and at
    # the right the QR code of point 1 (in a raised frame, "qr" in Braille beside it).
    geo_x = EDGE_PAD_MM + (NORTH_W_MM + EDGE_PAD_MM if second else 0.0)
    qr = None
    if geo and region is None and cfg.position.qr:
        pr = cfg.position
        link = qr_link(geo[0], pr.qr_link, pr.decimals)
        matrix = qr_matrix(link)
        side = (len(matrix) + 2 * pr.qr_quiet_modules) * pr.qr_module_mm
        block = side + 2 * pr.qr_frame_mm
        label = i18n.t("position.qr_label")
        label_w = _label_width(label, cfg)
        in_letters = _qr_letters(cfg, block)
        if in_letters:  # "QR" in letters too, under its Braille
            label_w = max(label_w, letters.width_mm(label, cfg.letters))
        x = w - EDGE_PAD_MM - block
        qr = {"link": link, "matrix": matrix, "x": x, "block": block, "side": side, "label": label, "letters": in_letters,
              "label_x": x - BAR_GAP_MM - label_w, "room": block + 2 * BAR_GAP_MM + label_w}
    texts = [] if region is not None else [p.text(cfg.position.decimals) for p in geo]
    geo_cells = _cells_that_fit(w - geo_x - EDGE_PAD_MM - (qr["room"] if qr else 0.0), spec)
    full_cells = _cells_that_fit(w - geo_x - EDGE_PAD_MM, spec)
    # Each point's coordinates on as few lines as possible: if they need fewer lines across
    # the whole margin than beside the QR code, the code goes below them
    # (position.coordinates_full_width).
    per_point = [coordinate_lines(i, s, geo_cells) for i, s in enumerate(texts, 1)]
    wide = [coordinate_lines(i, s, full_cells) for i, s in enumerate(texts, 1)]
    below = bool(qr and cfg.position.coordinates_full_width and texts
                 and max(map(len, wide)) < max(map(len, per_point)))
    if below:
        per_point = wide
    geo_lines, geo_letters = [line for point in per_point for line in point], []
    geo_h = (len(geo_lines) - 1) * spec.line_spacing_mm + spec.cell_height_mm if geo_lines else 0.0
    if not let.braille:  # in raised letters, beside the code
        room_beside = w - geo_x - EDGE_PAD_MM - (qr["room"] if qr else 0.0)
        per_point = [letter_coordinates(s, i if len(texts) > 1 else 0, room_beside, let) for i, s in enumerate(texts, 1)]
        geo_lines, geo_letters, below = [], [line for point in per_point for line in point], False
        geo_h = let.block_height_mm(len(geo_letters))
    if qr:
        qr["down"] = geo_h + BAR_GAP_MM if below and geo_lines else 0.0  # from the top of the bottom margin
    # The scale bar, where the plate does not have to grow for it: under the title, beside the
    # top-right north symbol; else on the title's line, after it, or under the coordinates, at
    # the bottom left, when the same bar fits there; under a long title, beside the bottom-left
    # north symbol (if no coordinates are there); else under the title, in a taller top margin.
    bar = scale_bar(cfg, room, metres_per_mm) if cfg.features.scale_bar and region is None else None
    band_h = max(cfg.scale_bar.tick_mm, _label_height(cfg))
    under_title = title_h + (BAR_GAP_MM if title_h else 0.0) + band_h
    where, beside_x, row_h = "", 0.0, 0.0
    if bar and (lines or letter_lines) and under_title > (north_h if north else 0.0):
        beside = bool(letter_lines) and not letter_down  # the letters on the Braille's line, or alone
        beside_x = (letter_x + letters.width_mm(letter_lines[0], let) if beside
                    else EDGE_PAD_MM + braille.width_mm(lines[0], spec)) + LETTERS_GAP_MM
        row_h = max(spec.cell_height_mm if lines else 0.0, let.height_mm if beside else 0.0)
        there = scale_bar(cfg, EDGE_PAD_MM + room - beside_x, metres_per_mm)
        where = "beside" if there is not None and there.metres == bar.metres else ""
    qr_h = qr["down"] + qr["block"] if qr else 0.0
    under_geo = geo_h + BAR_GAP_MM + band_h if geo_h else 0.0
    if bar and not where and under_title > (north_h if north else 0.0) and geo_h and not below             and under_geo <= max(NORTH_H_MM if second else 0.0, qr_h):
        there = scale_bar(cfg, (qr["label_x"] - BAR_GAP_MM if qr else w - EDGE_PAD_MM) - geo_x, metres_per_mm)
        where = "under_coordinates" if there is not None and there.metres == bar.metres else ""
    if bar and not where:
        where = "bottom" if second and not geo_h and under_title > NORTH_H_MM else "top"
    left_h = under_title if where == "top" else max(title_h, band_h) if where == "beside" else title_h
    top = 2 * EDGE_PAD_MM + line_h + max(left_h, north_h if north else 0.0) if (title_h or north or where) else 0.0
    bottom = 2 * EDGE_PAD_MM + max(NORTH_H_MM if second else 0.0, geo_h, qr_h) if (second or geo_h or qr) else 0.0
    bar_x, bar_y = (EDGE_PAD_MM, under_title - band_h + EDGE_PAD_MM + line_h) if where == "top" else (geo_x, bottom - EDGE_PAD_MM)
    if where == "beside":  # centred on the title's first line
        bar_x, bar_y = beside_x, EDGE_PAD_MM + line_h + max(0.0, (row_h - band_h) / 2)
    elif where == "under_coordinates":
        bar_x, bar_y = geo_x, bottom - EDGE_PAD_MM - geo_h - BAR_GAP_MM
    return Margins(top, bottom, north, lines, geo_lines, geo_x, bar, where, bar_x, bar_y, qr,
                   [len(point) for point in per_point], second, line_h, letter_lines, letter_x, letter_down, geo_letters)


def coordinate_lines(point: int, text: str, cells: int) -> list[str]:
    """A point's number and coordinates in Braille lines of at most ``cells`` cells: one
    line if they fit; else latitude and longitude on two lines, the second indented under
    the first, so the number still starts each point."""
    def n(s: str) -> int:
        return len(braille.to_cells(s))

    head = f"{point}: "
    line = head + text
    words = text.split()
    if n(line) <= cells or len(words) < 2:
        return braille.wrap(line, cells)
    k = min(range(1, len(words)), key=lambda k: max(n(" ".join(words[:k])), n(" ".join(words[k:]))))
    first, second = head + " ".join(words[:k]), " " * n(head) + " ".join(words[k:])
    return [first, second] if max(n(first), n(second)) <= cells else braille.wrap(line, cells)


def letter_coordinates(text: str, point: int, room_mm: float, spec: letters.LetterSpec) -> list[str]:
    """A point's coordinates in raised letters: latitude and longitude, each on its line (or
    both on one, where they fit). With two points each starts with its number."""
    head = f"{point}: " if point else ""
    if letters.width_mm(head + text, spec) <= room_mm:
        return [head + text]
    words = text.split()
    return [line for part in (head + " ".join(words[:2]), " ".join(words[2:])) for line in letters.wrap(part, room_mm, spec)]


BOX_MIN_MM = 60.0  # info.box_width_mm = 0: the narrowest box tried...
BOX_STEP_MM = 5.0  # ...then this much wider each time, up to half the map's width


@dataclass
class InfoBox:
    """The information in a box in a corner of the map (``info.layout``; 8 December 2026: "occupasse un
    riquadro, perchè sennò nelle mappe grandi sprechiamo un sacco di spazio"): the two bands of
    ``margins``, laid out ``width`` mm wide, the top one (title, north, scale bar) over the bottom one
    (coordinates, QR code)."""

    margins: Margins
    width: float

    @property
    def height(self) -> float:
        return self.margins.top + self.margins.bottom


def info_box(cfg: Config, w: float, h: float, title: str | None, geo: tuple[GeoPoint, ...] = (),
             region: tuple[float, float, float, float] | None = None,
             metres_per_mm: float | None = None) -> InfoBox | None:
    """The box of a map ``w`` by ``h`` mm, or None: the information goes in strips above and below the
    map (``margins``), as on test tiles. A box where ``Config.wants_box`` asks for one, something goes
    in it and it is at most half the map high. Its width (``info.box_width_mm = 0``): of the widths up
    to half the map's, the one whose box has the same scale bar as the strip would, the title on at
    most ``info.box_title_lines`` lines, and the least area; the first two give way only where no width
    has them. One north symbol only: the box is one place."""
    if region is not None or not cfg.wants_box(w):
        return None
    c = replace(cfg, features=replace(cfg.features, second_north_symbol=False))
    if cfg.info.box_width_mm > 0:
        widths = [float(cfg.info.box_width_mm)] if cfg.info.box_width_mm <= w + 1e-6 else []
    else:
        widths = [float(v) for v in np.arange(BOX_MIN_MM, w / 2 + 1e-6, BOX_STEP_MM)]
    strip_bar = margins(c, w, title, geo, None, metres_per_mm).bar
    best, best_key = None, None
    for bw in widths:
        box_ = InfoBox(margins(c, bw, title, geo, None, metres_per_mm), bw)
        if box_.height <= 0:
            return None  # nothing to put in it: the map fills the plate
        if box_.height > h / 2 + 1e-6:
            continue
        bar = box_.margins.bar
        key = ((bar.metres if bar else 0) != (strip_bar.metres if strip_bar else 0),
               max(0, len(box_.margins.title_lines or box_.margins.letter_lines) - cfg.info.box_title_lines),
               round(box_.width * box_.height, 6))
        if best_key is None or key < best_key:
            best, best_key = box_, key
    return best


def box_corner(cfg: Config, w: float, h: float, ib: InfoBox,
               points: list[tuple[float, float]] = ()) -> tuple[str, tuple[float, float, float, float]] | None:
    """Where the box goes on a map ``w`` by ``h`` mm (mm from its bottom-left corner): in ``info.corner``,
    else in the next corner where no position point (``points``, with their pins, the room kept round
    them and the line of the box) would be under it; None if every corner has one."""
    pr = cfg.position
    reach = max(pr.pin_mm, 2 * pr.second_pin_mm) / 2 + pr.clear_mm + cfg.window_edge_mm
    first = CORNERS.index(cfg.info.corner)
    for corner in CORNERS[first:] + CORNERS[:first]:
        x0 = 0.0 if corner.endswith("left") else w - ib.width
        y0 = h - ib.height if corner.startswith("top") else 0.0
        rect = (x0, y0, x0 + ib.width, y0 + ib.height)
        if not any(box(*rect).intersects(Point(p).buffer(reach, 8)) for p in points):
            return corner, rect
    return None


def build_layers(
    m: MapModel,
    cfg: Config,
    region: tuple[float, float, float, float] | None = None,
    title: str | None = None,
    geo: tuple[GeoPoint, ...] = (),
    relief: Relief | None = None,
) -> TactileModel:
    """Tactile layers at print scale.

    Layout, following the tactile orienteering guidebook: the Braille title (and scale)
    at the top left, north symbols at the top-right and bottom-left corners, in margins
    above and below the map; on a large plate (``info.layout``) all of it in a box in one
    corner of the map instead, with one north symbol (``info_box``). ``region`` (x0, y0, x1, y1 in map mm, origin bottom-left)
    keeps only that rectangle, for a small test tile (no margins). ``title`` is the
    Braille title text ("" = none). ``geo`` are position points: pins on the map, and
    their coordinates in Braille in the bottom margin (geo.py).
    """
    if cfg.width_mm <= 0:
        raise ValueError("no print width: set output.width_mm, or let pipeline.build use the suggested size")
    rect = m.scene.page_rect
    scale = cfg.width_mm / m.scene.width_pt
    w, h = cfg.width_mm, m.scene.height_pt * scale
    frame = box(0, 0, w, h)
    if m.scene.is_polygon:  # a polygon window: the map stops at its edge
        frame = frame.intersection(_to_model(m.scene.window, rect, scale))
    if region is not None:
        frame = frame.intersection(box(*region))
        if frame.is_empty:
            raise ValueError(f"region {region} lies outside the {w:.1f} x {h:.1f} mm model")
    x0, y0, x1, y1 = frame.bounds  # the plate's map part (a box cut out of it does not change it)
    w, h = x1 - x0, y1 - y0
    metres_per_mm = PT_TO_MM * cfg.map_scale / scale / 1000 if cfg.map_scale else None  # ground m per model mm

    # The information in a box in a corner (info.layout): cut out of the map before anything is put on it.
    ib, corner, box_rect = info_box(cfg, w, h, title, geo, region, metres_per_mm), "", None
    if ib is not None:
        points = [_to_model(Point(m.scene.page_point(p.x_mm, p.y_mm)), rect, scale).coords[0] for p in geo]
        where = box_corner(cfg, w, h, ib, [(px - x0, py - y0) for px, py in points])
        if where is None:  # a point in every corner: strips
            ib = None
        else:
            corner, box_rect = where
            frame = frame.difference(affinity.translate(box(*box_rect), x0, y0))

    layers = _map_layers(m, cfg, rect, scale, frame)
    layers, report = _generalize(layers, cfg)
    layers += _bead_layers(m, cfg, rect, scale, frame)  # hedges: rows of domes, not generalised
    discs = [(cls, _to_model(g, rect, scale).intersection(frame)) for cls, g in m.discs]
    layers = _keep_discs(layers, [(cls, g) for cls, g in discs if not g.is_empty], cfg)
    fountains = [(cls, _to_model(g, rect, scale)) for cls, g in m.fountains]
    if fountains:
        layers = _basins(layers, [(cls, g) for cls, g in fountains if g.intersects(frame)], frame, cfg)
    joined_lines = defaultdict(list)  # lines (walls) joined to ground drawn smooth where drawn as a line
    for lyr in layers:
        tc = cfg.classes.get(lyr.cls)
        if (lyr.role == "object" and tc is not None and tc.same_as in cfg.generalize.no_texture_on_lines
                and cfg.classes[tc.same_as].role == "terrain"):
            joined_lines[tc.same_as].append(lyr.geom)
    layers = _steps_stop_at_walls(join_small(join_layers(layers, cfg), cfg), cfg)
    for layer in layers:
        _shift(layer, -x0, -y0)

    # Margins: top (title + north symbol), bottom (north symbol, coordinates). Not on test tiles.
    # With a box, the same two bands one over the other in it, and no margins.
    spec = cfg.braille
    mg = margins(cfg, w, title, geo, region, metres_per_mm) if ib is None else ib.margins
    north, lines, geo_lines, geo_x = mg.north, mg.title_lines, mg.geo_lines, mg.geo_x
    top, bottom = (mg.top, mg.bottom) if ib is None else (0.0, 0.0)
    for layer in layers:
        _shift(layer, 0, bottom)
    total_h = bottom + h + top
    # Where the bands are drawn: ox, the left edge of both; band_w, their width; top_y, the top edge of the
    # top one; low_y, the top edge of the bottom one, whose bottom edge is low_y - mg.bottom.
    if ib is None:
        ox, band_w, top_y, low_y = 0.0, w, total_h, bottom
    else:
        ox, band_w, top_y, low_y = box_rect[0], ib.width, box_rect[3], box_rect[1] + mg.bottom
    dots: list[tuple[float, float]] = []
    let, raised_letters, y_title = cfg.letters, [], top_y - EDGE_PAD_MM - mg.line_h
    for i, line in enumerate(mg.letter_lines):
        raised_letters.append(letters.shape(line, let, ox + mg.letter_x, y_title - mg.letter_down - i * let.line_spacing_mm))
    for i, line in enumerate(mg.geo_letters):
        raised_letters.append(letters.shape(line, let, ox + geo_x, low_y - EDGE_PAD_MM - i * let.line_spacing_mm))

    def write_label(text: str, x: float, yc: float) -> None:  # in Braille, or in letters if there is no Braille
        if let.braille:
            dots.extend(braille.dot_centres(text, spec, x, yc + spec.cell_height_mm / 2))
        else:
            raised_letters.append(letters.shape(text, let, x, yc + let.height_mm / 2))

    for i, line in enumerate(lines):
        dots += braille.dot_centres(line, spec, ox + EDGE_PAD_MM, y_title - i * spec.line_spacing_mm)
    for i, line in enumerate(geo_lines):
        dots += braille.dot_centres(line, spec, ox + geo_x, low_y - EDGE_PAD_MM - i * spec.line_spacing_mm)

    plate = box(0, 0, w, total_h)
    c = min(cfg.orientation_corner_mm, w / 3, total_h / 3)
    if c > 0:
        plate = plate.difference(Polygon([(w - c, total_h), (w + 1, total_h + 1), (w, total_h - c)]))
    layers = [_clip_layer(lyr, plate) for lyr in layers]
    layers = [lyr for lyr in layers if not lyr.geom.is_empty]

    # Textures on top of the classes that have one (on the floor of recessed ones). The
    # pattern grid is anchored to the map's own origin, so test tiles line up with each other.
    origin = (-x0, -y0 + bottom)
    textures: dict[str, TextureUse] = {}
    # Points are lost among dots and ridges: the patterns keep clear of trees and of the cone of point 1.
    here = None
    if geo:
        px, py = _to_model(Point(m.scene.page_point(geo[0].x_mm, geo[0].y_mm)), rect, scale).coords[0]
        here = Point(px - x0, py - y0 + bottom).buffer(cfg.position.pin_mm / 2 + cfg.position.clear_mm, 16)
    if cfg.features.textures:
        layers = _trees_out_of_forest(layers, cfg)
    symbols = unary_union([Polygon(p.exterior) for lyr in layers if lyr.role == "object" and cfg.shape(lyr.cls)
                           for p in polygons(lyr.geom)])  # with what a ring holds: the hollow of a fountain
    if cfg.features.textures:  # domes like trees on the forest, clear of the other symbols and of the cone of point 1
        domes = _domes(layers, cfg, origin, unary_union([g for g in (symbols, here) if g is not None]))
        layers += domes
        symbols = unary_union([symbols, *(d.geom for d in domes)])
    keep_clear = unary_union([g for g in (here, symbols.buffer(cfg.generalize.object_clear_mm, 8) if cfg.generalize.object_clear_mm > 0
                                          else None) if g is not None])
    # Ground drawn on the map as a line has no pattern: a stream (the line only says it is there),
    # a thin wall joined to the obstacles (smooth and full: 5 December 2026).
    drawn_lines = None  # the map's thin black lines, on the plate (generalize.blend_frame = "lines")
    lined = defaultdict(list)
    for cls, g in m.lines:
        lined[cls].append(affinity.translate(_to_model(g, rect, scale), -x0, -y0 + bottom))
    for cls, gs in joined_lines.items():
        lined[cls].extend(affinity.translate(g, -x0, -y0 + bottom) for g in gs)
    objects_area = unary_union([lyr.geom for lyr in layers if lyr.role == "object"])
    for layer in list(layers):
        pattern = cfg.texture(layer.cls)
        if pattern is None:
            continue
        if pattern.kind in GROOVES:  # cut into the top of the area (buildings), clear of walls and symbols on it
            clear = unary_union([keep_clear, objects_area.buffer(cfg.printer.min_raised_mm)])
            groove, use = place_groove(layer.geom, pattern, cfg, origin, clear)
            textures[layer.cls] = use
            if not groove.is_empty:
                layers.append(Layer(f"{layer.cls} texture", "groove", layer.height_mm, groove,
                                    z0_mm=round(layer.height_mm - pattern.height_mm, 6), on=layer.cls))
            continue
        levels = texture_levels(layer.height_mm, pattern, cfg)
        if levels is None:  # a flat class whose height includes its texture: no room for it
            textures[layer.cls] = smooth_use(pattern, layer.geom, flat=True)
            continue
        border_mm = cfg.classes[layer.cls].border_mm
        clear = unary_union([keep_clear, *lined[layer.cls]]) if lined.get(layer.cls) else keep_clear
        rim, together = None, None
        if border_mm > 0:
            edge = None if cfg.generalize.border_at_map_edge else affinity.translate(frame, -x0, -y0 + bottom)
            # Ground that blends (meadow and wood): one frame round all of it, none where they meet.
            group = [o.geom for o in layers if o.role == "terrain" and layer.cls in cfg.generalize.blend_classes
                     and o.cls in cfg.generalize.blend_classes]
            if group:  # (a meadow alone too: its frame is where the map draws one)
                close = BLEND_CLOSE_MM
                together = unary_union(group).buffer(close, join_style="mitre").buffer(-close, join_style="mitre")
                if cfg.generalize.blend_frame == "lines":  # along the thin black line the map draws round it
                    if drawn_lines is None:
                        drawn_lines = unary_union([affinity.translate(_to_model(ln, rect, scale), -x0, -y0 + bottom)
                                                   for ln in m.outline_lines])
                    rim = drawn_lines.buffer(border_mm).intersection(together).intersection(layer.geom)
                else:
                    rim = texture_border(together, border_mm, edge).intersection(layer.geom)
            else:
                rim = texture_border(layer.geom, border_mm, edge)
        tex, smooth, use = place_texture(layer.geom, pattern, cfg, origin, border_mm, clear,
                                         rim if together is not None else None, together)
        if (together is not None and pattern.kind in POINT_PATTERNS and not tex.is_empty
                and not cfg.generalize.texture_to_edge):  # meadow and forest: no gap
            tex = unary_union([tex, seam_dots(layer.geom, together, pattern, cfg, origin, clear, rim, tex)])
        if lined.get(layer.cls):  # drawn as a line: smooth, and full (a wall joined to the obstacles) or as deep as the class
            drawn = unary_union(lined[layer.cls]).intersection(layer.geom)
            smooth = unary_union([smooth, drawn]) if not drawn.is_empty else smooth
        textures[layer.cls] = use
        if tex.is_empty:  # no piece can hold a pattern: the class keeps its full height, smooth
            use.smooth_at = "full"
            continue
        layer.height_mm, z0, top = levels
        if not smooth.is_empty:
            if cfg.generalize.narrow_texture == "lowered" and cfg.heights_include_texture:
                use.smooth_at = "lowered"
            else:
                use.smooth_at = "full"
                if cfg.heights_include_texture and z0 >= 0:
                    # smooth pieces rise to the full height of the class; not the slivers narrower than two nozzles (the
                    # crescents left between the forest's domes and the edge): raised, they were points (6 December 2026)
                    tex = unary_union([tex, *_printable(np.array(list(shapely.get_parts(smooth)), dtype=object),
                                                        cfg.printer.min_raised_mm)])
                elif z0 < 0:  # a recessed class is as deep as its height: narrow strips (a canal) are smooth floor,
                    tex = tex.difference(smooth.buffer(1e-6))  # with no bits of pattern in them
        layers.append(Layer(f"{layer.cls} texture", "texture", top, tex, z0_mm=z0, on=layer.cls,
                            round_mm=texture_round_mm(pattern, top - z0, cfg.printer), **dome_shape(pattern)))
        if rim is not None and not rim.is_empty:  # lower than the texture (generalize.border_height); in the texture's part
            layers.append(border_layer(layer.cls, rim, z0, top, pattern, cfg, border_mm))
    if m.scene.is_polygon and cfg.features.window_edge:
        # A raised line just outside a polygon window, so the edge of the map can be felt
        # (outside it the plate is flat, like paved ground).
        inside = affinity.translate(frame, -x0, -y0 + bottom)
        band = inside.buffer(cfg.window_edge_mm, 4).difference(inside).intersection(box(0, bottom, w, bottom + h))
        if not band.is_empty:
            layers.append(Layer("edge", "edge", cfg.window_edge_height_mm, band))
    elif cfg.features.map_edge == "margins" and region is None:
        # A low line in the margin, along the map's edge where a margin (the title, the coordinates)
        # meets it, so the margin is not taken for a street (blind readers, 5 December 2026).
        # It reaches DRAPE_OVERLAP_MM into the map: the patterns the map's edge cuts would only touch
        # it, and a slicer that welds near points would find the file open there.
        # With a box: along its sides that face the map, inside it.
        e, o = cfg.window_edge_mm, DRAPE_OVERLAP_MM
        if ib is None:
            band = unary_union([b for b, on in ((box(0, bottom + h - o, w, bottom + h + e), mg.top > e),
                                                 (box(0, bottom - e, w, bottom + o), mg.bottom > e)) if on]).intersection(plate)
        else:
            bx0, by0, bx1, by1 = box_rect
            inner = box(bx0 - 1 if bx0 <= 1e-6 else bx0 + e, by0 - 1 if by0 <= 1e-6 else by0 + e,
                        bx1 + 1 if bx1 >= w - 1e-6 else bx1 - e, by1 + 1 if by1 >= total_h - 1e-6 else by1 - e)
            band = box(bx0 - o, by0 - o, bx1 + o, by1 + o).difference(inner).intersection(plate)
        if not band.is_empty:
            layers.append(Layer("map edge", "edge", cfg.window_edge_height_mm, band))
    positions, pr = [], cfg.position
    inside = affinity.translate(frame, -x0, -y0 + bottom)
    for i, p in enumerate(geo, 1):
        px, py = _to_model(Point(m.scene.page_point(p.x_mm, p.y_mm)), rect, scale).coords[0]
        px, py = px - x0, py - y0 + bottom
        if not inside.buffer(1e-6).contains(Point(px, py)):
            if region is not None:
                continue  # a test tile shows only the points inside it
            raise ValueError(f"position point {i} ({p.x_mm:g}, {p.y_mm:g} mm on the page) lies outside the window")
        if i == 1:  # the cone of point 1: the most prominent thing on the plate, with nothing else close to it
            shape = pins(1, px, py, pr.pin_mm)
            layers.append(Layer("position", "pin", pr.pin_height_mm, shape, profile="cone" if pr.pin_shape == "cone" else "flat",
                                top_mm=pr.pin_top_mm, tip_mm=pr.pin_tip_mm))
            for layer in layers:  # also what is not a pattern: borders, and pieces left smooth
                if layer.role == "texture" and here is not None:
                    layer.geom = layer.geom.difference(here)
        else:
            layers.append(Layer(f"position {i}", "pin", pr.second_pin_height_mm, pins(i, px, py, pr.second_pin_mm)))
        positions.append({"point": i, "pins": i, "shape": pr.pin_shape if i == 1 else "pin", "x_mm": round(px, 1), "y_mm": round(py, 1),
                          "lat": p.lat, "lon": p.lon, "text": p.text(cfg.position.decimals),
                          "braille_lines": mg.geo_point_lines[i - 1] if mg.geo_point_lines else 0})
    layers = [lyr for lyr in layers if not lyr.geom.is_empty]
    if north:
        # the right edge of the top band, short of the cut corner where it reaches the plate's top-right corner
        corner_cut = c if ox + band_w >= w - 1e-6 and top_y >= total_h - 1e-6 else 0.0
        style, right, y_top = cfg.features.north_style, ox + band_w - EDGE_PAD_MM - corner_cut, top_y - EDGE_PAD_MM
        if style == "line":
            glyphs = [box(ox + EDGE_PAD_MM, y_top - NORTH_LINE_MM, right, y_top)]
        elif style == "arrow":
            x = right - _arrow_label_room(cfg) - ARROW_W_MM / 2
            glyphs = [north_arrow(x, y_top)]
            write_label(i18n.t("position.north_letter"), x + ARROW_W_MM / 2 + BAR_GAP_MM, y_top - ARROW_H_MM / 2)
        elif style == "rose":  # an N in letters on the north tip ("con la N sulla punta", 6 December 2026)
            x, n_spec = right - ROSE_MM / 2, rose_letters(cfg)
            raised_letters.append(letters.shape("N", n_spec, x - letters.width_mm("N", n_spec) / 2, y_top))
            star, light = north_rose(x, y_top - cfg.features.rose_letter_mm - ROSE_LETTER_GAP_MM,
                                     cfg.features.rose_points, cfg.printer.min_raised_mm, cfg.printer.min_ridge_mm)
            layers.append(Layer("north low", "north", cfg.features.rose_low_mm, star))  # the dark halves, lower
            glyphs = [light]
        else:
            glyphs = [north_symbol(right - NORTH_W_MM / 2, y_top)]
        if mg.second_north:
            glyphs.append(north_symbol(ox + EDGE_PAD_MM + NORTH_W_MM / 2, low_y - EDGE_PAD_MM))
        layers.append(Layer("north", "north", cfg.north_height_mm, unary_union(glyphs)))
    qr_info = {}
    if mg.qr:
        q, pr = mg.qr, cfg.position
        y_top, qx = low_y - EDGE_PAD_MM - q["down"], ox + q["x"]
        outer = box(qx, y_top - q["block"], qx + q["block"], y_top)
        layers.append(Layer("qr frame", "qr_frame", pr.qr_frame_height_mm, outer.difference(outer.buffer(-pr.qr_frame_mm))))
        # (names of their own: x0, y0 and m are the map's, used again below for the slopes)
        mod = pr.qr_module_mm
        qx0 = qx + pr.qr_frame_mm + pr.qr_quiet_modules * mod
        qy0 = y_top - pr.qr_frame_mm - pr.qr_quiet_modules * mod
        dark = [box(qx0 + col * mod, qy0 - (r + 1) * mod, qx0 + (col + 1) * mod, qy0 - r * mod)
                for r, row in enumerate(q["matrix"]) for col, v in enumerate(row) if v]
        n = len(q["matrix"])
        finders = [box(qx0 + c0 * mod, qy0 - (r0 + 7) * mod, qx0 + (c0 + 7) * mod, qy0 - r0 * mod)
                   for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0))]
        corners = unary_union(dark).intersection(unary_union(finders))
        if pr.qr_corner_height_mm > pr.qr_height_mm and not corners.is_empty:  # the three corner squares higher
            layers.append(Layer("qr", "qr", pr.qr_height_mm, unary_union(dark).difference(corners)))
            layers.append(Layer("qr corners", "qr", pr.qr_corner_height_mm, corners))
        else:
            layers.append(Layer("qr", "qr", pr.qr_height_mm, unary_union(dark)))
        write_label(q["label"], ox + q["label_x"], y_top - _label_height(cfg) / 2)
        if q["letters"]:
            raised_letters.append(letters.shape(q["label"], let, ox + q["label_x"], y_top - _label_height(cfg) - QR_LETTERS_GAP_MM))
        qr_info = {"link": q["link"], "size_mm": round(q["side"], 1), "x_mm": round(qx, 1), "letters": q["letters"],
                   "corners_higher": pr.qr_corner_height_mm > pr.qr_height_mm,
                   "y_mm": round(y_top - q["block"], 1), "modules": len(q["matrix"])}
    bar_info = {}
    if mg.bar:
        y_top = top_y - mg.bar_y if mg.bar_where in ("top", "beside") else low_y - mg.bottom + mg.bar_y
        shape, label_dots = scale_bar_shapes(mg.bar, cfg, ox + mg.bar_x, y_top)
        layers.append(Layer("scale bar", "scale_bar", cfg.scale_bar.height_mm, shape))
        dots += label_dots
        if not let.braille:
            write_label(mg.bar.label, _bar_label_x(mg.bar, cfg, ox + mg.bar_x), y_top - max(cfg.scale_bar.tick_mm, _label_height(cfg)) / 2)
        titled = lines or mg.letter_lines
        where = ("bottom_left" if mg.bar_where == "bottom" else "beside_title" if mg.bar_where == "beside"
                 else "under_coordinates" if mg.bar_where == "under_coordinates"
                 else "under_title" if titled else "top_left")  # locales: bar.*
        bar_info = {"metres": mg.bar.metres, "length_mm": round(mg.bar.length_mm, 2), "divisions": mg.bar.divisions,
                    "label": mg.bar.label, "where": where}
    if dots:
        r = spec.dot_diameter_mm / 2
        layers.append(Layer("braille", "braille", spec.dot_height_mm, unary_union([Point(p).buffer(r, 8) for p in dots])))
    if raised_letters:
        layers.append(Layer("letters", "letters", let.relief_mm, unary_union(raised_letters)))

    terraces = []
    if relief is not None:
        by_level: dict[int, list] = {}
        for g, lv in relief.bands:
            if lv > 0:
                by_level.setdefault(lv, []).append(g)
        for lv, gs in sorted(by_level.items()):
            g = _to_model(unary_union(gs), rect, scale).intersection(frame)
            g = affinity.translate(g, -x0, -y0 + bottom).intersection(plate)
            if not g.is_empty:
                terraces.append((g, lv * cfg.relief.step_mm))
    surface = None
    if relief is not None and relief.bands and cfg.relief.shape == "smooth":
        window = affinity.translate(frame, -x0, -y0 + bottom).intersection(plate)

        def on_plate(g: BaseGeometry) -> BaseGeometry:  # PDF points -> plate mm
            return affinity.translate(_to_model(g, rect, scale), -x0, -y0 + bottom)

        if relief.whole:  # relief.context_mm: worked out on the larger area, shown in the window
            bands = [(on_plate(g), lv * cfg.relief.step_mm) for g, lv in relief.whole]
            area = unary_union([g for g, _ in bands])
            water = on_plate(relief.water)
        else:
            bands = [(on_plate(g).intersection(window), lv * cfg.relief.step_mm) for g, lv in relief.bands]
            area, water = window, on_plate(relief.water).intersection(window)
        surface = smooth_surface(bands, area, water, cfg.relief.round_mm, cfg.relief.mesh_mm, show=window)

    round_edges(layers, cfg)
    return TactileModel(
        w, total_h, cfg.base_mm, scale, layers, plate, (0.0, bottom, w, bottom + h), dots, spec,
        " / ".join(lines) if let.braille else (title or ""), c, report.as_dict(), positions, terraces, bar_info, qr_info, textures,
        [*mg.letter_lines, *mg.geo_letters], surface, cfg.printer,
        {"corner": corner, "x_mm": round(box_rect[0], 2), "y_mm": round(box_rect[1], 2), "w_mm": round(ib.width, 2),
         "h_mm": round(ib.height, 2)} if ib is not None else {},
    )


NORTH_W_MM = 7.0
NORTH_H_MM = 20.0
NORTH_LINE_MM = 1.8  # a wider line is felt as two (docs/FONTI.md)
NORTH_LINE_GAP_MM = 4.0  # between it and the title
ARROW_W_MM, ARROW_H_MM = 8.0, 12.0
ROSE_MM = 20.0  # the compass rose: a star this wide and high (a north arrow's shaft: 20 mm, docs/FONTI.md)
ROSE_SHORT = 0.65  # its 4 short points (between the long ones), this share of a long one
ROSE_WAIST = 0.28  # where two points meet, this share of a long one from the middle
ROSE_LETTER_GAP_MM = 2.0  # between the N and the north tip
ROUNDED_ROLES = ("scale_bar", "qr_frame", "north", "letters", "edge", "frame")  # signs whose top edge is rounded too
NOTCH_LAYERS = 3  # a fountain's notches are this many layers deep
LETTERS_GAP_MM = 10.0  # between the title in Braille and the same in raised letters
SCALE_AT_END = re.compile(r" 1:\d+$")  # "navile 1:1000": the scale after the title


def north_symbol(cx: float, y_top: float) -> BaseGeometry:
    """The tactile north symbol: two dots, then a ring with a stem below it; the ring end
    points north. About 7 x 20 mm, ``y_top`` is its top edge."""
    dots = [Point(cx, y_top - 0.75).buffer(0.75, 8), Point(cx, y_top - 3.25).buffer(0.75, 8)]
    ring_c = (cx, y_top - 5.5 - 3.5)
    ring = Point(ring_c).buffer(3.5, 24).difference(Point(ring_c).buffer(1.8, 24))
    stem = box(cx - 1.0, y_top - NORTH_H_MM, cx + 1.0, ring_c[1] - 3.3)
    return unary_union(dots + [ring, stem])


def rose_letters(cfg: Config) -> letters.LetterSpec:
    """The letters of the N on the compass rose: ``features.rose_letter_mm`` high."""
    return replace(cfg.letters, legend_height_mm=cfg.features.rose_letter_mm).for_legend(cfg.printer.min_raised_mm)


def north_rose(cx: float, y_top: float, points: int = 8, least_mm: float = 0.8,
               ridge_mm: float = 0.45) -> tuple[BaseGeometry, BaseGeometry]:
    """A compass rose like the one on a tested tactile city model in bronze (6 December 2026:
    "deve essere come qui in foto, la parte nera scavata e la parte bianca in rilievo"): a star
    ``ROSE_MM`` across with 4 long points (north, east, south, west) and, with ``points`` = 8, 4
    shorter ones between them; each point split along its middle into a light half (the one on its
    left, seen from the middle) and a dark one. (the star, its light halves): the star stands lower
    (``features.rose_low_mm``), the light halves higher. Its points end round, as wide as the
    smallest raised part ``least_mm``; a light half at least ``ridge_mm`` wide. ``y_top`` is the tip
    of the north point."""
    corners = []
    for i in range(2 * points):
        angle = math.pi / 2 - i * math.pi / points
        r = (1.0 if points == 4 or i % 4 == 0 else ROSE_SHORT) if i % 2 == 0 else ROSE_WAIST
        corners.append((r * math.cos(angle), r * math.sin(angle)))
    unit = ROSE_MM / 2
    star = Polygon(corners).buffer(-least_mm / 2 / unit, 8).buffer(least_mm / 2 / unit, 8)
    halves = [Polygon([(0.0, 0.0), corners[i], corners[i - 1]]) for i in range(0, 2 * points, 2)]
    light = unary_union(halves).intersection(star).buffer(-ridge_mm / 2 / unit, 8).buffer(ridge_mm / 2 / unit, 8)
    _, _, _, top = star.bounds
    k = unit / top  # the rounded tips touch the edge of the ROSE_MM square

    def place(g: BaseGeometry) -> BaseGeometry:
        return affinity.translate(affinity.scale(g, k, k, origin=(0, 0)), cx, y_top - unit)
    return place(star), place(light)


def north_arrow(cx: float, y_top: float) -> BaseGeometry:
    """An arrow pointing up: a filled head and a stem. ``y_top`` is its tip."""
    w, h = ARROW_W_MM, ARROW_H_MM
    head = Polygon([(cx, y_top), (cx - w / 2, y_top - h / 2), (cx + w / 2, y_top - h / 2)])
    return unary_union([head, box(cx - NORTH_LINE_MM / 2, y_top - h, cx + NORTH_LINE_MM / 2, y_top - h / 2 + 0.1)])


def _arrow_label_room(cfg: Config) -> float:
    """The room of the n beside the arrow."""
    return BAR_GAP_MM + _label_width(i18n.t("position.north_letter"), cfg)


def border_layer(cls: str, geom: BaseGeometry, z0: float, top: float, pattern: Texture, cfg: Config,
                 width_mm: float = 0.0) -> Layer:
    """The raised border of a textured area: on the area, like its texture, but only
    ``generalize.border_height`` of the texture's height (a whole number of layers), so it marks
    the edge without feeling like a wall. Same name as the texture's layer: one part for both."""
    height = min(cfg.printer.whole((top - z0) * cfg.generalize.border_height), top - z0)
    band = replace(pattern, kind="lines", size_mm=width_mm) if width_mm > 0 else pattern  # a band: rounded like a ridge
    return Layer(f"{cls} texture", "texture", z0 + height, geom, z0_mm=z0, on=cls,
                 round_mm=texture_round_mm(band, height, cfg.printer))


def dome_shape(pattern: Texture) -> dict:
    """The Layer fields of a texture whose dots are domes (``edge = "dome"``); none for the others."""
    return {"profile": "dome", "size_mm": pattern.size_mm} if pattern.edge == "dome" and pattern.kind == "dots" else {}


def texture_round_mm(pattern: Texture, height_mm: float, printer: PrintRules | None = None) -> float:
    """How round the top edge of a texture is: none for ``edge = "sharp"``; for "round", half
    the width of a dot or ridge (the wall of a ring), at most the texture's height. With the
    printer, a dot keeps a flat top as wide as the smallest raised part, and a ridge one a nozzle
    wide: a smaller last layer would be a point ("le spike sono la cosa peggiore"). For "dome" dots: how
    far the top of each dot is drawn in from its foot (see ``texture_solid``)."""
    if pattern.edge == "dome" and pattern.kind == "dots":  # how far the top of each dome is drawn in from its foot
        least = printer.min_raised_mm if printer is not None else pattern.size_mm / 3
        return round(max(0.0, (pattern.size_mm - least) / 2), 3)
    if pattern.edge not in ("round", "dome"):
        return 0.0
    width = pattern.line_mm if pattern.kind == "rings" else pattern.size_mm
    if printer is not None:
        least = printer.min_raised_mm if pattern.kind in ("dots", "squares") else printer.nozzle_mm
        width = max(0.0, width - least)
    return round(max(0.0, min(abs(height_mm), width / 2)), 3)


def texture_levels(height_mm: float, pattern: Texture, cfg: Config) -> tuple[float, float, float] | None:
    """(area height, texture bottom, texture top) of a class with a texture, in mm above
    the plate. With ``output.heights_include_texture`` the class height is the top of the
    texture: a raised area lies one texture height lower (never below the plate). The
    floor of a recessed one is at the class height: no deeper. Otherwise the texture stands on the area. None when no
    texture is left: a flat class whose height includes it."""
    h, ph = height_mm, pattern.height_mm
    if cfg.heights_include_texture and h >= 0:
        ph = min(ph, h)
        area = round(h - ph, 6)
    else:
        area = h
    if ph <= 0:
        return None
    z0 = area if area >= 0 else -recess_depth(area, cfg.base_mm)
    return area, z0, z0 + ph


def recess_depth(height_mm: float, base_mm: float) -> float:
    """How deep a recessed class is actually cut (always leaving a floor)."""
    return min(-height_mm, base_mm - MIN_FLOOR_MM)


def join_layers(layers: list[Layer], cfg: Config) -> list[Layer]:
    """"Unisci a…" (``class.X.same_as = "Y"``): layer X becomes part of layer Y, with Y's
    role, height and texture, in Y's STL part and Y's legend entry. Ground stays in
    one piece per place: what joins a ground class is taken out of the other ground
    classes (a wall joined to private areas no longer stands on paved ground). A class
    joined to one that is off is not shown either."""
    joined = {lyr.cls: cfg.classes[lyr.cls].same_as for lyr in layers
              if lyr.cls in cfg.classes and cfg.classes[lyr.cls].same_as}
    if not joined:
        return layers
    keep = [lyr for lyr in layers if lyr.cls not in joined]
    by_class = {lyr.cls: lyr for lyr in keep}
    for target in sorted(set(joined.values())):
        tc = cfg.classes[target]
        if not tc.enabled:
            continue
        add = unary_union([lyr.geom for lyr in layers if joined.get(lyr.cls) == target])
        layer = by_class.get(target)
        if layer is None:
            layer = Layer(target, tc.role, tc.height_mm, Polygon(), profile=tc.profile)
            keep.append(layer)
            by_class[target] = layer
        layer.geom = unary_union([layer.geom, add])
        if tc.role == "terrain":
            # What lay between the two (a drawn edge, a hairline) is no edge any more.
            close = cfg.generalize.join_gap_mm / 2
            cracks = layer.geom.buffer(close, join_style="mitre").buffer(-close, join_style="mitre").difference(layer.geom)
            higher = unary_union([lyr.geom for lyr in keep if lyr.role == "terrain" and lyr is not layer
                                  and lyr.height_mm > layer.height_mm])
            add = unary_union([add, cracks.difference(higher)])
            layer.geom = unary_union([layer.geom, add])
            for other in keep:
                if other.role == "terrain" and other is not layer:
                    other.geom = other.geom.difference(add)
    return [lyr for lyr in keep if not lyr.geom.is_empty]
def join_small(layers: list[Layer], cfg: Config) -> list[Layer]:
    """Pieces of soft ground too small to be recognised (``generalize.join_small_mm``) join the
    area around them they share most edge with: other ground first, a building or an obstacle
    only if there is nothing else. Buildings, obstacles and water are never joined."""
    gen = cfg.generalize
    ground = [lyr for lyr in layers if lyr.role == "terrain"]
    soft = {"paved", *gen.join_small_classes}
    for layer in ground:
        if not gen.join_small_mm or layer.cls not in gen.join_small_classes:
            continue
        for piece in [p for p in polygons(layer.geom) if p.area < gen.join_small_mm**2]:
            around = piece.buffer(0.1)
            shares = [(o.cls in soft, o.geom.intersection(around).area, o) for o in ground if o is not layer]
            shares = [s for s in shares if s[1] > 1e-4]
            if not shares:
                continue
            to = max(shares, key=lambda s: s[:2])[2]
            layer.geom = layer.geom.difference(piece.buffer(1e-6))
            to.geom = unary_union([to.geom, piece.buffer(0.01).difference(unary_union([o.geom for o in ground if o is not to]))])
    for layer in ground:  # no dust from the cuts
        layer.geom = unary_union([p for p in polygons(layer.geom) if p.area > 1e-6])
    return [lyr for lyr in layers if not lyr.geom.is_empty]


def _steps_stop_at_walls(layers: list[Layer], cfg: Config) -> list[Layer]:
    """Steps (a class with ``feel = "steps"``) are low ridges on the ground. Where one runs into
    higher ground, the wall at the side of a stairway, it stops there, as on the map: no part of
    it is lost inside the wall, and a piece too small to feel is left out."""
    step, least = cfg.tactile.min_height_step_mm, cfg.tactile.min_feature_mm ** 2
    for obj in layers:
        tc = cfg.classes.get(obj.cls)
        if obj.role != "object" or tc is None or tc.feel != "steps":
            continue
        higher = unary_union([lyr.geom for lyr in layers if lyr.role == "terrain" and lyr.height_mm > obj.height_mm - step])
        if not higher.is_empty:
            obj.geom = unary_union([p for p in polygons(obj.geom.difference(higher)) if p.area >= least])
    return [lyr for lyr in layers if not lyr.geom.is_empty]


def _keep_discs(layers: list[Layer], discs: list[tuple[str, BaseGeometry]], cfg: Config) -> list[Layer]:
    """Filled rings (fountains, ``recognition.fill_rings``) keep their full shape: the
    generalisation does not let the ground around grow into them, and the standard symbols
    of point objects (a tree next to one, drawn larger than on the map) give way. Walls and
    other lines that cross a fountain on the map still do."""
    for cls, g in discs:
        for layer in layers:
            if layer.role == "terrain":
                layer.geom = layer.geom.union(g) if layer.cls == cls else layer.geom.difference(g)
            elif layer.role == "object" and cfg.shape(layer.cls):
                layer.geom = layer.geom.difference(g)
    return [lyr for lyr in layers if not lyr.geom.is_empty]


def basin(g: BaseGeometry, size_mm: float, rim_mm: float) -> tuple[BaseGeometry, BaseGeometry]:
    """(rim, hollow) of a fountain drawn as ``g`` on the map: a ring ``size_mm`` across, or as
    large as ``g`` if that is larger, with a rim ``rim_mm`` wide around the hollow."""
    c, r = shapely.minimum_bounding_circle(g).centroid, max(size_mm / 2, shapely.minimum_bounding_radius(g))
    outer, hollow = c.buffer(r, 16), c.buffer(r - rim_mm, 16)
    return outer.difference(hollow), hollow


def _basins(layers: list[Layer], fountains: list[tuple[str, BaseGeometry]], frame: BaseGeometry, cfg: Config) -> list[Layer]:
    """Fountains (``recognition.fill_rings_symbol``): each small ring of water on the map
    becomes a little basin, a raised rim (the symbol's class) around a hollow of the ring's own
    class (water, recessed). Nothing else is in the hollow, and point symbols give way to the rim."""
    sym = cfg.recognition.fill_rings_symbol
    tc = cfg.classes[sym]
    rims = []
    for cls, g in fountains:
        rim, hollow = (part.intersection(frame) for part in basin(g, tc.size_mm, tc.min_width_mm))
        outer = unary_union([rim, hollow])
        for layer in layers:
            if layer.role == "terrain":  # the ring as drawn makes way for the hollow; under the rim, the ground around
                layer.geom = (layer.geom.difference(unary_union([g, outer]).buffer(0.1)).union(hollow) if layer.cls == cls
                              else layer.geom.difference(hollow))
            elif layer.role == "object" and cfg.shape(layer.cls):
                layer.geom = layer.geom.difference(outer)
        rims.append(rim)
    rims = [r for r in rims if not r.is_empty]
    if rims:
        mine = next((lyr for lyr in layers if lyr.cls == sym and lyr.role == "object"), None)
        if mine is None:
            layers.append(Layer(sym, "object", tc.height_mm, unary_union(rims), profile=tc.profile))
        else:
            mine.geom = unary_union([mine.geom, *rims])
        cuts = unary_union([notches(g, tc) for _, g in fountains]).intersection(unary_union(rims))
        if not cuts.is_empty:  # across the rim, like the ribbed edge of a basin (class.NAME.notches)
            depth = min(NOTCH_LAYERS * cfg.printer.layer_mm, tc.height_mm / 2)
            layers.append(Layer(f"{sym} notches", "groove", tc.height_mm, cuts, z0_mm=round(tc.height_mm - depth, 6), on=sym))
    return [lyr for lyr in layers if not lyr.geom.is_empty]


def notches(g: BaseGeometry, tc) -> BaseGeometry:
    """The notches across the rim of a fountain drawn as ``g``: ``tc.notches`` bars ``tc.notch_mm``
    wide from its centre outwards, evenly round it (none on the north-south line)."""
    if tc.notches <= 0:
        return Polygon()
    c, r = shapely.minimum_bounding_circle(g).centroid, max(tc.size_mm / 2, shapely.minimum_bounding_radius(g))
    bar = box(0, -tc.notch_mm / 2, r + 1.0, tc.notch_mm / 2)
    return unary_union([affinity.translate(affinity.rotate(bar, 360 * (k + 0.5) / tc.notches, origin=(0, 0)), c.x, c.y)
                        for k in range(tc.notches)])


def _generalize(layers: list[Layer], cfg: Config):
    terrain = {lyr.cls: lyr.geom for lyr in layers if lyr.role == "terrain"}
    heights = {lyr.cls: lyr.height_mm for lyr in layers}
    objects = {lyr.cls: lyr.geom for lyr in layers if lyr.role == "object"}
    terrain, objects, report = generalize(terrain, heights, objects, cfg)
    # Generalising can leave hairline pieces; nothing that small can be printed or felt.
    out = [Layer(c, "terrain", heights[c], _drop_small(g, cfg.generalize.min_area_mm2)) for c, g in sorted(terrain.items())]
    out += [Layer(c, "object", heights[c], _drop_small(g, cfg.generalize.min_area_mm2), profile=cfg.classes[c].profile)
            for c, g in sorted(objects.items())]
    return [lyr for lyr in out if not lyr.geom.is_empty], report


def standard_symbol(shape: str, x: float, y: float, size: float, width: float) -> BaseGeometry:
    """A point symbol drawn the same way everywhere: ``dot``, ``ring`` or ``cross``."""
    if shape == "dot":
        return Point(x, y).buffer(size / 2, 16)
    if shape == "ring":
        return Point(x, y).buffer(size / 2, 16).difference(Point(x, y).buffer(max(size / 2 - width, 0.3), 16))
    if shape == "cross":
        bar = box(-size / 2, -width / 2, size / 2, width / 2)
        cross = unary_union([affinity.rotate(bar, 45, (0, 0)), affinity.rotate(bar, -45, (0, 0))])
        return affinity.translate(cross, x, y)
    if shape == "pentagon":  # a stone (5 December 2026: "il masso farei un poligono")
        return Polygon([(x + size / 2 * math.sin(2 * math.pi * k / 5), y + size / 2 * math.cos(2 * math.pi * k / 5)) for k in range(5)])
    raise ValueError(f"unknown shape {shape!r}")


def _map_layers(m: MapModel, cfg: Config, rect, scale: float, frame: BaseGeometry) -> list[Layer]:
    layers: list[Layer] = []
    for cls, g in sorted(m.terrain.items()):
        tc = cfg.classes.get(cls)
        if tc is None or tc.role != "terrain":
            continue
        mg = _drop_small(_to_model(g, rect, scale).intersection(frame), cfg.generalize.min_area_mm2)
        if not mg.is_empty:
            layers.append(Layer(cls, "terrain", tc.height_mm, mg))
    sm, widen = cfg.smoothing, cfg.generalize.widen_objects
    for cls, prims in sorted(m.objects.items()):
        tc = cfg.classes[cls]
        shape = cfg.shape(cls)
        parts = []
        for p in prims:
            if tc.feel == "beads" and p.kind == "stroke" and p.lines:
                continue  # a row of domes (_bead_layers)
            if shape:
                # A standard tactile symbol at the centre of each drawn instance.
                src = unary_union(p.lines) if p.kind == "stroke" and p.lines else p.geom
                c = _to_model(src.centroid, rect, scale)
                parts.append(standard_symbol(shape, c.x, c.y, tc.size_mm, tc.min_width_mm))
            elif p.kind == "stroke" and p.lines:
                # Redraw the line along its centre, at a width that can be felt and printed.
                width = p.width_mm / PT_TO_MM * scale
                if widen:
                    width = max(width, tc.min_width_mm)
                lines = [_to_model(ln, rect, scale) for ln in p.lines]
                parts.extend(ln.buffer(width / 2, quad_segs=sm.arc_segments, cap_style=sm.line_cap,
                                       join_style=sm.line_join) for ln in lines)
            else:
                g = _to_model(p.geom, rect, scale)
                minx, miny, maxx, maxy = g.bounds
                short = min(maxx - minx, maxy - miny)
                if widen and short < tc.min_width_mm:
                    g = g.buffer((tc.min_width_mm - short) / 2, quad_segs=sm.arc_segments)
                parts.append(g)
        mg = unary_union(parts).intersection(frame) if parts else Polygon()
        if not mg.is_empty:
            layers.append(Layer(cls, "object", tc.height_mm, mg))
    return layers


def _bead_layers(m: MapModel, cfg: Config, rect, scale: float, frame: BaseGeometry) -> list[Layer]:
    """Lines of a class with ``feel = "beads"`` (hedges): a row of small domes ``size_mm`` across,
    one every ``pitch_mm`` along the line, so that they touch: "grainy" under the finger where a
    wall is smooth. Each dome is a standard symbol: the row is not generalised."""
    out = []
    for cls, prims in sorted(m.objects.items()):
        tc = cfg.classes[cls]
        if tc.feel != "beads":
            continue
        pts = []
        for p in prims:
            if p.kind != "stroke" or not p.lines:
                continue
            for ln in p.lines:
                for piece in shapely.get_parts(_to_model(ln, rect, scale).intersection(frame)):
                    if piece.geom_type not in ("LineString", "LinearRing") or piece.length <= 0:
                        continue
                    n = max(1, round(piece.length / tc.pitch_mm))
                    pts += [piece.interpolate(k * piece.length / n).coords[0] for k in range(n + 1)]
        if pts:
            geom = unary_union([Point(x, y).buffer(tc.size_mm / 2, 16) for x, y in pts])
            out.append(Layer(cls, "object", tc.height_mm, geom, profile="beads", points=tuple(pts), size_mm=tc.size_mm))
    return out


def seam_dots(area: BaseGeometry, together: BaseGeometry, pattern: Texture, cfg: Config, origin: tuple[float, float],
              keep_clear: BaseGeometry | None = None, rim: BaseGeometry | None = None,
              existing: BaseGeometry | None = None) -> BaseGeometry:
    """Dots along the edge where ground that blends meets the rest of its group (meadow and
    forest with the same dots): the grid goes on across it, each dot to the class its centre is
    on, instead of a row missing on each side ("così siamo sicuri tutto è coperto")."""
    reach, margin = _reach(pattern), cfg.generalize.texture_margin_mm
    seam = area.intersection(together.difference(area).buffer(reach + margin + 0.01))
    if seam.is_empty:
        return Polygon()
    room = together.buffer(-(reach + margin))
    if rim is not None and not rim.is_empty:
        room = room.difference(rim.buffer(cfg.generalize.border_gap_mm + reach))
    if keep_clear is not None and not keep_clear.is_empty:
        room = room.difference(keep_clear.buffer(reach))
    pts = _grid_points(seam, pattern.pitch_mm, *origin)
    ok = shapely.contains_xy(room, pts[:, 0], pts[:, 1]) if len(pts) else np.zeros(0, dtype=bool)
    if ok.any() and existing is not None and not existing.is_empty:  # as far from the dots already there as on the grid
        ok &= shapely.distance(existing, shapely.points(pts)) >= pattern.pitch_mm - reach - 1e-3
    return _elements(pattern, pts[ok]) if ok.any() else Polygon()


def _shift(layer: Layer, dx: float, dy: float) -> None:
    layer.geom = affinity.translate(layer.geom, dx, dy)
    if layer.points:
        layer.points = tuple((x + dx, y + dy) for x, y in layer.points)


def _trees_out_of_forest(layers: list[Layer], cfg: Config) -> list[Layer]:
    """No tree symbol inside a forest that has domes like trees (``generalize.trees_in_forest``):
    it would feel like one of them."""
    if cfg.generalize.trees_in_forest:
        return layers
    forest = unary_union([lyr.geom for lyr in layers if lyr.role == "terrain" and lyr.cls in cfg.classes
                          and cfg.classes[lyr.cls].domes_mm > 0])
    if forest.is_empty:
        return layers
    for lyr in layers:
        tc = cfg.classes.get(lyr.cls)
        if lyr.role == "object" and tc is not None and cfg.shape(lyr.cls) == "dot" and tc.profile == "dome":
            keep = [p for p in polygons(lyr.geom) if not forest.contains(p.centroid)]
            lyr.geom = unary_union(keep) if keep else Polygon()
    return [lyr for lyr in layers if not lyr.geom.is_empty]


def stagger_points(inner: BaseGeometry, d: float, origin: tuple[float, float] = (0.0, 0.0)) -> list[tuple[float, float]]:
    """Points ``d`` apart in rows shifted by half, the rows ``d`` times sqrt(3)/2 apart (each
    point ``d`` from its six neighbours), anchored to ``origin``, inside ``inner``."""
    ox, oy = origin
    minx, miny, maxx, maxy = inner.bounds
    dy = d * math.sqrt(3) / 2
    pts = []
    for j in range(math.floor((miny - oy) / dy), math.ceil((maxy - oy) / dy) + 1):
        shift = d / 2 if j % 2 else 0.0
        xs = ox + shift + d * np.arange(math.floor((minx - ox - shift) / d), math.ceil((maxx - ox - shift) / d) + 1)
        ys = np.full(len(xs), oy + j * dy)
        inside = shapely.contains_xy(inner, xs, ys)
        pts += list(zip(xs[inside].tolist(), ys[inside].tolist()))
    return pts


def _domes(layers: list[Layer], cfg: Config, origin: tuple[float, float], avoid: BaseGeometry) -> list[Layer]:
    """Domes like trees on ground with ``domes_mm`` (the forest): one every ``domes_mm``, in rows
    shifted by half, inside its low border, clear of ``avoid`` (other symbols, the cone of point 1). A
    piece too small for the grid gets one in its middle, if one fits."""
    out = []
    for layer in [lyr for lyr in layers if lyr.role == "terrain"]:
        tc = cfg.classes.get(layer.cls)
        if tc is None or tc.domes_mm <= 0:
            continue
        r = tc.dome_size_mm / 2
        inset = r + max(tc.border_mm + cfg.generalize.border_gap_mm if tc.border_mm else 0.0, cfg.generalize.texture_margin_mm)
        keep_off = avoid.buffer(r + cfg.generalize.object_clear_mm) if avoid is not None and not avoid.is_empty else None
        pts = []
        for piece in polygons(layer.geom):
            inner = piece.buffer(-inset)
            if keep_off is not None:
                inner = inner.difference(keep_off)
            if inner.is_empty:
                continue
            found = stagger_points(inner, tc.domes_mm, origin)
            if not found:
                c = inner.representative_point()
                found = [(c.x, c.y)]
            pts += found
        if pts:
            geom = unary_union([Point(x, y).buffer(r, 16) for x, y in pts])
            out.append(Layer(f"{layer.cls} domes", "domes", tc.dome_height_mm, geom, profile="dome", on=layer.cls))
    return out


@cache
def hilbert(order: int) -> np.ndarray:
    """The cells of a Hilbert curve of this order, in the order it visits them: one line that
    winds through a square of 2**order cells a side, never crossing itself."""
    n = 1 << order
    pts = np.empty((n * n, 2))
    for d in range(n * n):
        x = y = 0
        t, s = d, 1
        while s < n:
            rx = 1 & (t // 2)
            ry = 1 & (t ^ rx)
            if ry == 0:
                if rx == 1:
                    x, y = s - 1 - x, s - 1 - y
                x, y = y, x
            x, y = x + s * rx, y + s * ry
            t //= 4
            s *= 2
        pts[d] = (x, y)
    return pts


def maze_geometry(area: BaseGeometry, tex: Texture, origin: tuple[float, float] = (0.0, 0.0),
                  land_mm: float = 0.8) -> BaseGeometry:
    """The groove of a ``maze`` texture: one line winding through each piece of ``area`` like a
    Hilbert curve, a turn every ``pitch_mm``, ``size_mm`` wide, at least ``land_mm`` from the
    piece's edge. Bits of it shorter than a pitch (where a piece is narrow) are left out."""
    p, out = tex.pitch_mm, []
    for piece in polygons(area):
        inner = piece.buffer(-(land_mm + tex.size_mm / 2))
        if inner.is_empty:
            continue
        minx, miny, maxx, maxy = inner.bounds
        i0, j0 = math.floor((minx - origin[0]) / p), math.floor((miny - origin[1]) / p)
        span = max(maxx - origin[0] - i0 * p, maxy - origin[1] - j0 * p) / p
        order = max(1, math.ceil(math.log2(max(span, 2.0))))
        cells = (hilbert(order) + (i0, j0) + 0.5) * p + origin
        path = LineString(cells).intersection(inner)
        keep = [ln for ln in shapely.get_parts(path) if ln.geom_type == "LineString" and ln.length >= p - 1e-6]
        if keep:
            out.append(unary_union([ln.buffer(tex.size_mm / 2, cap_style="flat", join_style="mitre") for ln in keep]))
    return unary_union(out) if out else Polygon()


def place_groove(area: BaseGeometry, pattern: Texture, cfg: Config, origin: tuple[float, float],
                 keep_clear: BaseGeometry | None = None) -> tuple[BaseGeometry, TextureUse]:
    """The groove of a ``maze`` texture on one class (buildings): cut into its top, clear of
    ``keep_clear``, at least the smallest raised part ([print]) from its edge. The pieces with no
    room for it stay smooth."""
    room = area if keep_clear is None or keep_clear.is_empty else area.difference(keep_clear)
    groove = maze_geometry(room, pattern, origin, cfg.printer.min_raised_mm)
    pieces = list(polygons(area))
    has = [not groove.is_empty and p.intersects(groove) for p in pieces]
    smooth = [p for p, h in zip(pieces, has) if not h]
    use = TextureUse(pattern, pieces=len(pieces), normal=sum(has), smooth=len(smooth),
                     smooth_area_mm2=round(sum(p.area for p in smooth), 1), smooth_where=_where(smooth), smooth_at="full")
    return groove, use


def round_edges(layers: list[Layer], cfg: Config) -> None:
    """The top edge of what stands up with straight sides, rounded by ``[print] edge_layers``
    layers: buildings and other smooth ground, walls and the other objects, the signs in the
    margins ("gli spigoli ad esempio degli edifici sono troppo acuminati", 5 December 2026). A
    line keeps a flat top at least a nozzle wide. Ground with a pattern on it is left as it is:
    its edge is under the pattern, and blended ground must not open a groove where it meets."""
    pr = cfg.printer
    if pr.edge_mm <= 0:
        return
    for lyr in layers:
        if lyr.height_mm <= 0 or lyr.profile != "flat":
            continue
        width = 0.0
        if lyr.role == "terrain":
            pattern = cfg.texture(lyr.cls)
            if pattern is not None and pattern.kind not in GROOVES:
                continue
        elif lyr.role == "object":
            tc = cfg.classes.get(lyr.cls)
            width = tc.min_width_mm if tc is not None else 0.0
        elif lyr.role not in ROUNDED_ROLES:
            continue
        r = min(pr.edge_mm, lyr.height_mm)
        if lyr.role == "letters":  # "un layer sarebbe abbastanza" (blind readers, 6 December 2026)
            r = min(pr.layer_mm * cfg.letters.edge_layers, lyr.height_mm)
        if width > 0:
            r = min(r, max(0.0, (width - pr.nozzle_mm) / 2))
        lyr.round_mm = round(r, 4)


def _clip_layer(layer: Layer, plate: BaseGeometry) -> Layer:
    """The layer cut to the plate. Only areas stay: a piece that touches the plate's edge
    from outside would leave a line, which has no height and no place on the plate."""
    layer.geom = areal(layer.geom.intersection(plate))
    if layer.points:
        layer.points = tuple(pt for pt in layer.points if plate.contains(Point(pt)))
    return layer


def _cells_that_fit(width: float, spec: braille.BrailleSpec) -> int:
    return max(1, int((width - spec.dot_spacing_mm - spec.dot_diameter_mm) // spec.cell_spacing_mm) + 1)


def _grid_points(inner: BaseGeometry, p: float, ox: float = 0.0, oy: float = 0.0) -> np.ndarray:
    minx, miny, maxx, maxy = inner.bounds
    xs = np.arange(math.floor((minx - ox) / p) * p + p / 2 + ox, maxx + p, p)
    ys = np.arange(math.floor((miny - oy) / p) * p + p / 2 + oy, maxy + p, p)
    gx, gy = np.meshgrid(xs, ys)
    inside = shapely.contains_xy(inner, gx.ravel(), gy.ravel())
    return np.column_stack([gx.ravel()[inside], gy.ravel()[inside]])


def _elements(tex: Texture, pts) -> BaseGeometry:
    """Dots, rings or squares of ``tex`` centred on ``pts``."""
    r = tex.size_mm / 2
    if tex.kind == "squares":
        return unary_union([box(x - r, y - r, x + r, y + r) for x, y in pts])
    if tex.kind == "dots":
        return unary_union([Point(x, y).buffer(r, 4) for x, y in pts])
    hole = max(r - tex.line_mm, 0.2)
    return unary_union([Point(x, y).buffer(r, 8).difference(Point(x, y).buffer(hole, 8)) for x, y in pts])


POINT_PATTERNS = ("dots", "rings", "squares")  # patterns made of separate elements on a grid


def _reach(tex: Texture) -> float:
    """How far an element of the pattern reaches from its centre."""
    return tex.size_mm / 2 * (math.sqrt(2) if tex.kind == "squares" else 1.0)


def texture_border(area: BaseGeometry, width_mm: float, edge: BaseGeometry | None = None) -> BaseGeometry:
    """The raised border of a textured area (``class.NAME.border_mm``): a band along the
    inside of its edge. The edge of the area stays where it is. ``edge`` is the map: where it
    cuts the area there is no border, which would feel like a frame around the map."""
    if width_mm <= 0:
        return Polygon()
    whole = area
    if edge is not None:  # as if the area went on outside the map
        beyond = edge.buffer(3 * width_mm, join_style="mitre").difference(edge)
        whole = unary_union([whole, area.buffer(2 * width_mm, join_style="mitre", cap_style="flat").intersection(beyond).buffer(1e-6)])
    return area.difference(whole.buffer(-width_mm, join_style="mitre", mitre_limit=1.5))  # no spikes at sharp notches


def _element_array(tex: Texture, pts: np.ndarray) -> np.ndarray:
    """Dots, rings or squares of ``tex`` centred on ``pts``, one geometry each."""
    r, centres = tex.size_mm / 2, shapely.points(pts)
    if tex.kind == "squares":
        return shapely.box(pts[:, 0] - r, pts[:, 1] - r, pts[:, 0] + r, pts[:, 1] + r)
    if tex.kind == "dots":
        return shapely.buffer(centres, r, quad_segs=4)
    return shapely.difference(shapely.buffer(centres, r, quad_segs=8), shapely.buffer(centres, max(r - tex.line_mm, 0.2), quad_segs=8))


def _printable(parts: np.ndarray, min_mm: float) -> list[BaseGeometry]:
    """What is left of pattern elements cut by an edge, without the bits narrower than ``min_mm``
    (they would not print, or print as a point)."""
    if not len(parts):
        return []
    r = max(min_mm / 2 - 1e-3, 0.0)
    if r > 0:
        parts = shapely.buffer(shapely.buffer(parts, -r, quad_segs=4), r, quad_segs=4)
    return [g for g in parts if g is not None and not g.is_empty and g.area > MIN_PRINT_AREA_MM2]


def _to_edge(area: BaseGeometry, tex: Texture, origin: tuple[float, float], margin_mm: float,
             clip: BaseGeometry | None, min_mm: float, min_share: float = 0.0) -> BaseGeometry:
    """The pattern up to the edge of ``area`` (``generalize.texture_to_edge``): the elements the
    edge cuts are cut, and what is left narrower than ``min_mm`` is left out. With ``clip`` (ground
    that blends: meadow and forest together) a dot belongs to the class its centre is on, and runs
    on across the line between the two: the grid has no gap there. A dot cut to less than ``min_share``
    of itself is left out (``generalize.cut_dot_share``): a thin crescent is a point under the finger."""
    region = area if clip is None else clip
    if margin_mm > 0:
        region = region.buffer(-margin_mm)
    if region.is_empty:
        return Polygon()
    shapely.prepare(region)
    if tex.kind in POINT_PATTERNS:
        reach = _reach(tex)
        centres = area.buffer(reach) if clip is None else area.union(area.buffer(reach).difference(clip))
        pts = _grid_points(centres, tex.pitch_mm, *origin)
        if not len(pts):
            return Polygon()
        elements = _element_array(tex, pts)
        whole = shapely.within(elements, region)
        cut = shapely.intersection(elements[~whole], region)
        bits = _printable(np.array([g for g in shapely.get_parts(cut) if g.geom_type == "Polygon"], dtype=object), min_mm)
        if min_share > 0 and bits:
            least = min_share * float(shapely.area(elements).max())
            bits = [g for g in bits if g.area >= least]
        keep = [*elements[whole], *bits]
        return unary_union(keep) if keep else Polygon()
    if tex.kind == "crosshatch":
        one, other = (replace(tex, kind="lines", angle_deg=tex.angle_deg + a) for a in (0, 90))
        a, b = _to_edge(area, one, origin, margin_mm, None, min_mm), _to_edge(area, other, origin, margin_mm, None, min_mm)
        return unary_union([a, b, _cross_nodes(tex, origin, a, b, region)])
    if tex.kind == "concentric":  # the first ridge along the very edge
        g = texture_geometry(area.buffer(tex.size_mm / 2 - _reach(tex)), tex, origin, margin_mm)
    else:  # straight or wavy ridges: drawn past the edge, then cut by it
        g = texture_geometry(area.buffer(_reach(tex) + tex.pitch_mm), tex, origin, 0.0).intersection(region)
    return unary_union(_printable(np.array(list(shapely.get_parts(g)), dtype=object), min_mm)) if not g.is_empty else g


def _cross_nodes(tex: Texture, origin: tuple[float, float], one: BaseGeometry, other: BaseGeometry,
                 region: BaseGeometry) -> BaseGeometry:
    """Round nodes ``tex.node_mm`` wide where the ridges of a crosshatch cross (``one`` along
    ``angle_deg``, ``other`` across it), inside ``region``: thin ridges hold better there (5 December
    2026: "rafforziamo solo dove si incrociano le linee, aggiungendo un nodo"). Only where both
    ridges are really there: none where the edge or a symbol cut one of them."""
    if tex.node_mm <= 0 or one.is_empty or other.is_empty or region.is_empty:
        return Polygon()
    p, s, (ox, oy) = tex.pitch_mm, tex.size_mm, origin
    # In the frame turned by -angle_deg the ridges of ``one`` lie along y = oy + k p + s/2,
    # those of ``other`` along x = ox - s/2 - k p (they are turned by 90 more).
    minx, miny, maxx, maxy = affinity.rotate(box(*one.bounds), -tex.angle_deg, origin=(ox, oy)).bounds
    xs = ox - s / 2 + p * np.arange(math.floor((minx - ox + s / 2) / p) - 1, math.ceil((maxx - ox + s / 2) / p) + 2)
    ys = oy + s / 2 + p * np.arange(math.floor((miny - oy - s / 2) / p) - 1, math.ceil((maxy - oy - s / 2) / p) + 2)
    gx, gy = np.meshgrid(xs, ys)
    a = math.radians(tex.angle_deg)
    dx, dy = gx.ravel() - ox, gy.ravel() - oy
    px, py = ox + dx * math.cos(a) - dy * math.sin(a), oy + dx * math.sin(a) + dy * math.cos(a)
    shapely.prepare(one)
    shapely.prepare(other)
    on = shapely.contains_xy(one, px, py) & shapely.contains_xy(other, px, py)
    if not on.any():
        return Polygon()
    nodes = shapely.buffer(shapely.points(px[on], py[on]), tex.node_mm / 2, quad_segs=4)
    return unary_union(nodes).intersection(region)


def texture_geometry(area: BaseGeometry, tex: Texture, origin: tuple[float, float] = (0.0, 0.0),
                     margin_mm: float = 0.15, *, to_edge: bool = False, clip: BaseGeometry | None = None,
                     min_mm: float = 0.0, min_share: float = 0.0) -> BaseGeometry:
    """Raised pattern inside ``area``, kept ``margin_mm`` clear of its edges so the edge
    stays crisp (``generalize.texture_margin_mm``). The pattern grid is anchored to
    ``origin``: the map's own origin on the plate, so neighbouring pieces and test tiles of
    the same map line up. Concentric ridges follow the edge instead, and need no grid. With
    ``to_edge`` the pattern goes on up to the edge, cut by it (``_to_edge``)."""
    if to_edge:
        return _to_edge(area, tex, origin, margin_mm, clip, min_mm, min_share)
    inner = area.buffer(-(_reach(tex) + margin_mm))
    if inner.is_empty:
        return Polygon()
    p = tex.pitch_mm
    ox, oy = origin
    if tex.kind == "crosshatch":
        one, other = (replace(tex, kind="lines", angle_deg=tex.angle_deg + a) for a in (0, 90))
        a, b = texture_geometry(area, one, origin, margin_mm), texture_geometry(area, other, origin, margin_mm)
        return unary_union([a, b, _cross_nodes(tex, origin, a, b, area.buffer(-margin_mm))])
    if tex.kind == "concentric":  # one ridge along the edge, then one every pitch going inwards
        ridges, d = [], 0.0
        while True:
            ring = inner if d == 0 else inner.buffer(-d)
            if ring.is_empty:
                break
            ridges.append(ring.boundary.buffer(tex.size_mm / 2, 4))
            d += p
        return _drop_small(unary_union(ridges).intersection(area), 2 * tex.size_mm**2)
    if tex.kind in POINT_PATTERNS:
        pts = _grid_points(inner, p, ox, oy)
        return _elements(tex, pts) if len(pts) else Polygon()
    if tex.kind in ("lines", "waves"):
        rot = affinity.rotate(inner, -tex.angle_deg, origin=(ox, oy))
        rminx, rminy, rmaxx, rmaxy = rot.bounds
        ys = np.arange(math.floor((rminy - oy) / p) * p + oy, rmaxy + p, p)
        if tex.kind == "lines":
            ridges = unary_union([box(rminx - 1, y, rmaxx + 1, y + tex.size_mm) for y in ys])
        else:
            xs = np.arange(rminx - 1, rmaxx + 1.25, 0.25)
            amp, wavelength = p / 4, 2 * p
            ridges = unary_union([
                LineString(np.column_stack([xs, y + amp * np.sin(2 * np.pi * (xs - ox) / wavelength)]))
                .buffer(tex.size_mm / 2, 4)
                for y in ys
            ])
        ridges = affinity.rotate(rot.intersection(ridges), tex.angle_deg, origin=(ox, oy))
        return _drop_small(ridges, 2 * tex.size_mm**2)  # no stubs too short to feel
    raise ValueError(f"unknown texture kind {tex.kind!r}")


def scaled_texture(tex: Texture, s: float, min_size_mm: float = 0.0) -> Texture:
    """The same pattern ``s`` times smaller (pitch and size), at the same height: the
    height still tells the class. Dots, rings and ridges, and the gaps between them, stay
    at least ``min_size_mm`` wide (unless the pattern as set is already finer)."""
    if s >= 1:
        return tex
    size = max(tex.size_mm * s, min(min_size_mm, tex.size_mm))
    gap = min(min_size_mm, tex.pitch_mm - tex.size_mm)
    pitch = max(tex.pitch_mm * s, size + gap)
    return replace(tex, pitch_mm=round(pitch, 4), size_mm=round(size, 4))


def _fit_scales(min_scale: float) -> list[float]:
    scales, s = [1.0], 1.0
    while s - FIT_SCALE_STEP > min_scale + 1e-9:
        s = round(s - FIT_SCALE_STEP, 6)
        scales.append(s)
    if min_scale < 1:
        scales.append(min_scale)
    return scales


def _enough(g: BaseGeometry, tex: Texture, cfg: Config) -> bool:
    """Whether a piece got enough of its pattern to be recognised
    (``generalize.min_texture_elements``). Crossed ridges are one shape, and ridges along the
    edge are the pattern even if there is room for one: any will do."""
    least = 1 if tex.kind in ("crosshatch", "concentric") else cfg.generalize.min_texture_elements
    return sum(1 for e in polygons(g) if e.area > 1e-3) >= least


def fit_texture(piece: BaseGeometry, pattern: Texture, cfg: Config,
                origin: tuple[float, float] = (0.0, 0.0)) -> tuple[BaseGeometry, float]:
    """A pattern for a piece too narrow to get one on the map's grid: first the same
    pattern moved, then smaller ones down to ``generalize.narrow_texture_min_scale``; a
    single dot or ring when only one fits. (pattern, its size as a share of the one set),
    or an empty geometry when nothing fits."""
    gen = cfg.generalize
    scales = _fit_scales(gen.narrow_texture_min_scale)
    for s in scales:
        tex = scaled_texture(pattern, s, gen.narrow_texture_min_size_mm)
        step = tex.pitch_mm / FIT_SHIFTS
        best = Polygon()
        for i in range(FIT_SHIFTS):
            for j in range(FIT_SHIFTS if tex.kind in (*POINT_PATTERNS, "crosshatch") else 1):
                g = texture_geometry(piece, tex, (origin[0] + j * step, origin[1] + i * step), gen.texture_margin_mm)
                if g.area > best.area and _enough(g, tex, cfg):
                    best = g
        if not best.is_empty:
            return best, s
    tex = scaled_texture(pattern, scales[-1], gen.narrow_texture_min_size_mm)
    if tex.kind in POINT_PATTERNS and gen.min_texture_elements <= 1:  # room for one element, but no grid position hits it
        inner = piece.buffer(-(_reach(tex) + gen.texture_margin_mm))
        if not inner.is_empty:
            c = inner.representative_point()
            return _elements(tex, [(c.x, c.y)]), scales[-1]
    return Polygon(), 1.0


SMOOTH_EXAMPLES = 5  # smooth pieces whose place is listed (the largest)


def smooth_use(pattern: Texture, area: BaseGeometry, flat: bool = False) -> TextureUse:
    """A class with no pattern on any of its pieces."""
    pieces = list(polygons(area))
    return TextureUse(pattern, pieces=len(pieces), smooth=len(pieces), smooth_area_mm2=round(area.area, 1),
                      smooth_where=_where(pieces), smooth_at="full", flat=flat)


def _where(pieces: list) -> list[list[float]]:
    biggest = sorted(pieces, key=lambda p: -p.area)[:SMOOTH_EXAMPLES]
    return [[round(p.centroid.x, 1), round(p.centroid.y, 1)] for p in biggest]


def place_texture(area: BaseGeometry, pattern: Texture, cfg: Config, origin: tuple[float, float] = (0.0, 0.0),
                  border_mm: float = 0.0, keep_clear: BaseGeometry | None = None,
                  rim: BaseGeometry | None = None, blend_with: BaseGeometry | None = None) -> tuple[BaseGeometry, BaseGeometry, TextureUse]:
    """The texture of one class, piece by piece: the pattern on the map's grid; on pieces
    it misses, a fitted pattern (``generalize.narrow_texture = "smaller"``). Returns the
    pattern, the pieces left smooth, and what was done (``TextureUse``). Inside a raised
    border the pattern keeps ``generalize.border_gap_mm`` clear of it: of ``rim``, the border
    itself, where it is not all round the area (meadow and wood, one frame round both).
    No pattern on ``keep_clear``. ``blend_with``: the ground this class blends with (itself
    included), across which the pattern runs on (``generalize.texture_to_edge``)."""
    inset = border_mm + cfg.generalize.border_gap_mm if border_mm > 0 else 0.0
    off_rim = None if rim is None else rim.buffer(cfg.generalize.border_gap_mm, join_style="mitre")

    def room(g: BaseGeometry) -> BaseGeometry:
        g = g.difference(off_rim) if off_rim is not None else g.buffer(-inset) if inset else g
        return g if keep_clear is None or keep_clear.is_empty else g.difference(keep_clear)

    pieces = list(polygons(area))
    use = TextureUse(pattern, pieces=len(pieces), border_mm=border_mm)
    gen = cfg.generalize
    clip = room(blend_with) if blend_with is not None and gen.texture_to_edge else None
    tex = texture_geometry(room(area), pattern, origin, gen.texture_margin_mm, to_edge=gen.texture_to_edge, clip=clip,
                           min_mm=cfg.printer.least(pattern.kind), min_share=gen.cut_dot_share)
    if tex.is_empty or not pieces:
        has = np.zeros(len(pieces), dtype=bool)
    else:
        shapely.prepare(tex)
        has = shapely.intersects(np.array(pieces, dtype=object), tex)
        few = np.array([h and not _enough(tex.intersection(p), pattern, cfg) for p, h in zip(pieces, has)], dtype=bool)
        if few.any():  # one or two lines, or a lone dot, feel like a sign of their own
            tex = tex.difference(unary_union([p for p, f in zip(pieces, few) if f]).buffer(1e-6))
            has = has & ~few
    use.normal = int(has.sum())
    narrow = []
    if cfg.generalize.fill_narrow_parts and not tex.is_empty:
        # Where a disc as wide as the pitch does not fit (a tail, a strip, a corner) no ridge
        # or dot lands: smooth, at the height the smooth pieces get, not a hole at the floor.
        r = pattern.pitch_mm / 2
        for piece in (p for p, h in zip(pieces, has) if h):
            inner = room(piece)
            part = inner.difference(inner.buffer(-r, 8).buffer(r, 8))
            if part.area > 1e-3:
                narrow.append(part)
    extra, smooth = [], []
    for piece in (p for p, h in zip(pieces, has) if not h):
        g, s = (fit_texture(room(piece), pattern, cfg, origin) if cfg.generalize.narrow_texture == "smaller"
                else (Polygon(), 1.0))
        if g.is_empty:
            smooth.append(piece)
        else:
            extra.append(g)
            use.scales.append(s)
    use.fitted = len(extra)
    use.smooth = len(smooth)
    use.smooth_area_mm2 = round(sum(p.area for p in smooth), 1)
    use.smooth_where = _where(smooth)
    if extra:
        tex = unary_union([tex, *extra])
    use.narrow_area_mm2 = round(sum(p.area for p in narrow), 1)
    flat = smooth + narrow
    return tex, unary_union(flat) if flat else Polygon(), use


# ----------------------------------------------------------------------------- solid


def _cross_section(g: BaseGeometry) -> CrossSection:
    contours = []
    for p in polygons(g):
        if p.area < MIN_PRINT_AREA_MM2:
            continue
        for ring in (p.exterior, *p.interiors):
            pts = np.asarray(ring.coords)[:-1]
            if len(pts) >= 3:
                contours.append(pts)
    return CrossSection(contours, FillRule.EvenOdd) if contours else CrossSection()


DOME_SEGMENTS = 24  # facets around a dome (Braille dots, trees)


def dome(x: float, y: float, z: float, radius: float, height: float, printer: PrintRules | None = None) -> Manifold:
    """A rounded bump: half an ellipsoid ``radius`` wide at its foot and ``height`` tall,
    standing on height ``z``. It starts slightly below ``z`` so it fuses with what is under
    it. With the printer (``cut_domes``) it is cut flat where it is as wide as the smallest
    raised part: its last printed layer would otherwise be a point."""
    solid = (Manifold.sphere(1.0, DOME_SEGMENTS).scale((radius, radius, height + 0.05))
             .translate((x, y, z - 0.05)).trim_by_plane((0, 0, 1), z - 0.05))
    cut = printer.dome_cut(radius, height) if printer is not None else height
    return solid.trim_by_plane((0, 0, -1), -(z + cut)) if cut < height - 1e-9 else solid


def braille_dot(x: float, y: float, z: float, spec: braille.BrailleSpec, printer: PrintRules | None = None) -> Manifold:
    """One Braille dot standing on height ``z``: a dome (``braille.dot_shape = "dome"``, cut flat
    with the printer: "la cupola attuale tagliata") or a cut cone ("cone"). It fuses with the plate under it."""
    r = spec.dot_diameter_mm / 2
    if spec.dot_shape == "dome":
        return dome(x, y, z, r, spec.dot_height_mm, printer)
    return Manifold.cylinder(spec.dot_height_mm + 0.05, r, r * 0.55, 16).translate((x, y, z - 0.05))


BLEND_CLOSE_MM = 0.1  # ground that blends: hairline cracks between its pieces are closed before its frame is drawn
ROUND_STEP_MM = 0.08  # height of each step of a rounded edge: about one printed layer


def texture_solid(cs: CrossSection, z0: float, z1: float, round_mm: float = 0.0, step_mm: float = ROUND_STEP_MM,
                  dome_mm: float = 0.0) -> Manifold:
    """A texture from ``z0`` up to ``z1``: straight sides, or with ``round_mm`` the top edge of
    every dot and ridge rounded (a quarter circle of that radius, in steps about ``step_mm``
    high, at least 3 at full definition: each step is the outline drawn in by the circle at its height).
    With ``dome_mm`` (dots that wide at their foot) every dot is a dome over its whole height,
    drawn in by ``round_mm`` at its flat top: a ball's outline, as the domes of Braille."""
    if round_mm <= 0 or z1 <= z0:
        return cs.extrude(z1 - z0).translate((0, 0, z0))
    if dome_mm > 0:
        return _dome_steps(cs, z0, z1, dome_mm / 2, round_mm, step_mm)
    r = min(round_mm, z1 - z0)
    foot = z1 - r
    n = max(3 if step_mm <= ROUND_STEP_MM + 1e-9 else 1, math.ceil(r / step_mm - 1e-9))
    parts = [cs.extrude(foot - z0).translate((0, 0, z0))] if foot - z0 > 1e-6 else []
    for k in range(1, n + 1):
        mid = r * (k - 0.5) / n  # above the foot of the curve
        inset = r - math.sqrt(max(r * r - mid * mid, 0.0))
        step = cs.offset(-inset, JoinType.Round) if inset > 1e-4 else cs
        if step.is_empty():
            break
        parts.append(step.extrude(foot + r * k / n - z0).translate((0, 0, z0)))
    return Manifold.batch_boolean(parts, OpType.Add) if parts else Manifold()


def _dome_steps(cs: CrossSection, z0: float, z1: float, foot: float, inset: float, step_mm: float) -> Manifold:
    """Dots ``foot`` in radius, each a dome: the outline of a ball (an ellipsoid) through their
    foot, cut flat at ``z1`` where it is drawn in by ``inset``. In steps about ``step_mm`` high, at
    least 3 at full definition."""
    h, top = z1 - z0, max(foot - min(inset, foot), 0.0)
    tall = h / math.sqrt(1 - (top / foot) ** 2) if top < foot else h  # the ellipsoid's height, above the cut
    n = max(3 if step_mm <= ROUND_STEP_MM + 1e-9 else 1, math.ceil(h / step_mm - 1e-9))
    parts = []
    for k in range(1, n + 1):
        mid = h * (k - 0.5) / n
        drawn = foot - foot * math.sqrt(max(1 - (mid / tall) ** 2, 0.0))
        step = cs.offset(-drawn, JoinType.Round) if drawn > 1e-4 else cs
        if step.is_empty():
            break
        parts.append(step.extrude(h * k / n).translate((0, 0, z0)))
    return Manifold.batch_boolean(parts, OpType.Add) if parts else Manifold()


def object_solid(geom: BaseGeometry, z0: float, z1: float, profile: str = "flat", top_mm: float = 0.0, *,
                 tip_mm: float = 0.0, points: tuple = (), size_mm: float = 0.0, round_mm: float = 0.0,
                 printer: PrintRules | None = None, round_step_mm: float = ROUND_STEP_MM) -> Manifold:
    """An object from height ``z0`` up to ``z1``: straight sides and a flat top (its top edge
    rounded by ``round_mm``), or for ``profile = "dome"`` a rounded bump on each piece (over its
    smallest enclosing circle, cut to the piece where the map's edge cuts it), for "beads" a dome
    ``size_mm`` across on each of ``points``, for "cone" a cone with a round tip ``tip_mm`` across
    (or a flat top ``top_mm`` across). Domes are cut flat with the printer."""
    cs = _cross_section(geom)
    if cs.is_empty() or z1 <= z0:
        return Manifold()
    prism = cs.extrude(z1 - z0).translate((0, 0, z0))
    if profile == "cone":  # a cone on each piece
        cones = []
        for piece in polygons(geom):
            c, r = piece.centroid, shapely.minimum_bounding_radius(piece)
            if tip_mm > 0:  # the cone tangent to a ball at its top: a round tip
                s = min(tip_mm / 2, r * 0.9, (z1 - z0) / 2)
                foot = Manifold.cylinder(0.01, r, r, 64).translate((c.x, c.y, z0))
                cones.append(Manifold.batch_hull([foot, Manifold.sphere(s, 48).translate((c.x, c.y, z1 - s))]))
            else:
                cones.append(Manifold.cylinder(z1 - z0, r, min(top_mm / 2, r), 64).translate((c.x, c.y, z0)))
        return Manifold.batch_boolean(cones, OpType.Add) if cones else prism
    if profile == "beads" and points:
        return Manifold.batch_boolean([dome(x, y, z0, size_mm / 2, z1 - z0, printer) for x, y in points], OpType.Add)
    if profile != "dome":
        return texture_solid(cs, z0, z1, round_mm, round_step_mm) if round_mm > 0 else prism
    bumps = []
    for piece in polygons(geom):
        c = shapely.minimum_bounding_circle(piece).centroid
        bumps.append(dome(c.x, c.y, z0, shapely.minimum_bounding_radius(piece), z1 - z0, printer))
    return Manifold.batch_boolean(bumps, OpType.Add) ^ prism if bumps else prism


# Coarser and coarser definitions, while the model has more triangles than output.max_triangles:
# (height of each step of a rounded edge, times the smooth relief's longest triangle side, how far
# the outline of a dot or ridge may move when it is drawn with fewer corners). A 0.4 mm dot printed
# in 0.2 mm layers has two steps whatever the file says, and a 0.4 mm nozzle draws no 0.03 mm detail.
DEFINITIONS = ((ROUND_STEP_MM, 1.0, 0.0), (0.2, 1.0, 0.0), (0.2, 1.0, 0.03), (0.2, 2.0, 0.06), (0.5, 3.0, 0.06))


def solid_within(t: TactileModel, max_triangles: int, measure: Callable[[Manifold], int] | None = None,
                 files: int = 1) -> tuple[Manifold, dict]:
    """The model's solid with at most ``max_triangles`` triangles where it can be done (0 = no
    limit): as defined, then with the rounded edges of the patterns in fewer, taller steps
    (about one printed layer of 0.2 mm, then fewer) and a coarser smooth relief
    (``DEFINITIONS``). Counted as written: ready to print (``printable_mesh``). A plate written
    in ``files`` pieces (pieces.py) counts its largest piece (``measure``). The solid, and
    which definition it got."""
    for level, (step, times, simplify) in enumerate(DEFINITIONS):
        coarse = t if times == 1 or t.surface is None else replace(t, surface=replace(t.surface, mesh_mm=t.surface.mesh_mm * times))
        last = level == len(DEFINITIONS) - 1
        flat = flat_solid(coarse, step, simplify)
        if (coarse.surface is not None and max_triangles and not last
                and flat.simplify(MERGE_MM).num_tri() > max_triangles * files):
            # Smooth slopes only add triangles, so this definition cannot fit; and draping a model this large can need
            # more memory than the computer has (the whole Giardini Margherita, 6 December 2026: 22 million triangles).
            continue
        solid = printable_mesh(on_the_ground(flat, coarse))[0]
        n = measure(solid) if measure else solid.num_tri()
        if not max_triangles or n <= max_triangles or last:
            return solid, {"level": level, "round_step_mm": step, "relief_mesh_mm": coarse.surface.mesh_mm if coarse.surface else None,
                           "pattern_outline_mm": simplify, "triangles": n, "max_triangles": max_triangles}
    raise AssertionError("unreachable")


def split_in_two(solid: Manifold) -> list[Manifold]:
    """The solid cut in two halves across its longer side, each closed."""
    x0, y0, _, x1, y1, _ = solid.bounding_box()
    if x1 - x0 >= y1 - y0:
        normal, middle = (1.0, 0.0, 0.0), (x0 + x1) / 2
    else:
        normal, middle = (0.0, 1.0, 0.0), (y0 + y1) / 2
    first, second = solid.split_by_plane(normal, middle)
    return [p for p in (second, first) if not p.is_empty()]  # left (or bottom) half first


def build_solid(t: TactileModel, round_step_mm: float = ROUND_STEP_MM, simplify_mm: float = 0.0) -> Manifold:
    """Plate + raised layers - recesses, then textures, north symbols and Braille on top.
    Textures come after the recesses, so a texture on a recess floor (water waves) stays.
    Where a raised layer (a wall along a lake) crosses a recess, it stands on the recess
    floor, like the position pins: no tunnel under it. Then the slopes, if any."""
    return on_the_ground(flat_solid(t, round_step_mm, simplify_mm), t)


def flat_solid(t: TactileModel, round_step_mm: float = ROUND_STEP_MM, simplify_mm: float = 0.0) -> Manifold:
    """The solid of ``build_solid`` before the slopes: on a flat plate."""
    raised = [_cross_section(t.plate).extrude(t.base_mm)]
    recessed, on_top, grooves = [], _recess_fills(t), []
    for layer in t.layers:
        if layer.role == "braille":
            continue  # built from braille_dots as domed dots below
        if layer.role == "groove":  # cut into the top of what is under it (a building, a fountain's rim)
            cs = _cross_section(layer.geom)
            if not cs.is_empty():
                grooves.append(cs.extrude(layer.height_mm - layer.z0_mm + 0.05).translate((0, 0, t.base_mm + layer.z0_mm)))
            continue
        if layer.role == "pin":  # from the bottom of the plate, so a pin in a recess stands on its floor
            on_top.append(_cross_section(layer.geom).extrude(t.base_mm) if layer.profile == "cone"
                          else _cross_section(layer.geom).extrude(t.base_mm + layer.height_mm))
            if layer.profile == "cone":
                on_top.append(object_solid(layer.geom, t.base_mm - 0.01, t.base_mm + layer.height_mm, "cone", layer.top_mm,
                                           tip_mm=layer.tip_mm))
            continue
        cs = _cross_section(layer.geom.simplify(simplify_mm) if simplify_mm and layer.role == "texture" else layer.geom)
        if cs.is_empty():
            continue
        if layer.role == "texture":
            overlap = 0.01  # fuse with the surface below
            on_top.append(texture_solid(cs, t.base_mm + layer.z0_mm - overlap, t.base_mm + layer.height_mm, layer.round_mm,
                                        round_step_mm, layer.size_mm if layer.profile == "dome" else 0.0))
        elif layer.height_mm > 0 and layer.profile in ("dome", "beads"):
            raised.append(object_solid(layer.geom, t.base_mm - 0.01, t.base_mm + layer.height_mm, layer.profile,
                                       points=layer.points, size_mm=layer.size_mm, printer=t.printer))
        elif layer.height_mm > 0 and layer.round_mm > 0:
            raised.append(texture_solid(cs, t.base_mm - 0.01, t.base_mm + layer.height_mm, layer.round_mm, round_step_mm))
        elif layer.height_mm > 0:
            raised.append(cs.extrude(layer.height_mm).translate((0, 0, t.base_mm)))
        elif layer.height_mm < 0:
            depth = recess_depth(layer.height_mm, t.base_mm)
            recessed.append(cs.extrude(depth + 0.01).translate((0, 0, t.base_mm - depth)))
    solid = Manifold.batch_boolean(raised, OpType.Add)
    if recessed:
        solid = solid - Manifold.batch_boolean(recessed, OpType.Add)
    if grooves:
        solid = solid - Manifold.batch_boolean(grooves, OpType.Add)
    on_top += [braille_dot(x, y, t.base_mm, t.braille_spec, t.printer) for x, y in t.braille_dots]
    if on_top:
        solid = Manifold.batch_boolean([solid, *on_top], OpType.Add)
    return solid


def on_the_ground(solid: Manifold, t: TactileModel) -> Manifold:
    """The flat solid following the ground: draped on the smooth slopes or lifted on the terraces (none: as it is)."""
    solid = drape(solid, t.surface) if t.surface is not None else lift(solid, t.relief, fill=True)
    # Safety net: keep only bodies with real volume (one plate with everything on it).
    parts = solid.decompose()
    if len(parts) > 1:
        solid = Manifold.compose([p for p in parts if p.volume() > MIN_PRINT_AREA_MM2 * 0.1])
    return solid


def lift(solid: Manifold, terraces: list[tuple[BaseGeometry, float]], fill: bool) -> Manifold:
    """Slopes: everything above ``LIFT_CUT_MM`` inside each terrace area moves up by its
    lift, so the ground and all that stands on it rise together. With ``fill`` (the plate,
    or the whole model), the gap opened under it is filled."""
    if not terraces or solid.is_empty():
        return solid
    upper = solid.split_by_plane((0, 0, 1), LIFT_CUT_MM)[0]
    # The pieces overlap by DRAPE_OVERLAP_MM instead of only touching: faces that only
    # touch can leave the bottom of the plate a separate body.
    below = solid.trim_by_plane((0, 0, -1), -(LIFT_CUT_MM + DRAPE_OVERLAP_MM))
    pieces, prisms = [below], []
    for area, dz in terraces:
        cs = _cross_section(area)
        if cs.is_empty():
            continue
        prism = cs.extrude(1000.0).translate((0, 0, LIFT_CUT_MM))
        prisms.append(prism)
        pieces.append((upper ^ prism).translate((0, 0, dz)))
        if fill:
            pieces.append(cs.extrude(dz + 2 * DRAPE_OVERLAP_MM).translate((0, 0, LIFT_CUT_MM - DRAPE_OVERLAP_MM)))
    if prisms:
        pieces.append(upper - Manifold.batch_boolean(prisms, OpType.Add))
    return Manifold.batch_boolean([p for p in pieces if not p.is_empty()], OpType.Add)


def drape(solid: Manifold, surface: Surface) -> Manifold:
    """Smooth slopes: everything above ``LIFT_CUT_MM`` on the map moves up by the height of
    the ground under it, so the ground and all that stands on it follow the surface. The
    bottom of the plate stays flat and the sides stretch, which fills the gap under the map.
    The map's part of the model is first split into triangles no longer than
    ``surface.mesh_mm``, so a flat top can bend; it reaches ``DRAPE_OVERLAP_MM`` past the
    map's edge, so it overlaps the rest of the model instead of only touching it."""
    if solid.is_empty():
        return solid
    inner, grown = (_cross_section(a) for a in (surface.area, surface.area.buffer(DRAPE_OVERLAP_MM, join_style="mitre")))
    if inner.is_empty():
        return solid
    column = solid ^ grown.extrude(2000.0).translate((0, 0, -1000.0))
    outside = solid - inner.extrude(2000.0).translate((0, 0, -1000.0))

    def follow(v: np.ndarray) -> np.ndarray:
        out = np.array(v, dtype=float)
        up = out[:, 2] > LIFT_CUT_MM
        out[up, 2] += surface.at(out[up, 0], out[up, 1])
        out[np.abs(out[:, 2]) < 1e-9, 2] = 0.0  # the bottom stays exactly flat
        return out

    pieces = [p for p in (column.refine_to_length(surface.mesh_mm).warp_batch(follow), outside) if not p.is_empty()]
    return Manifold.batch_boolean(pieces, OpType.Add)


def recess_floors(t: TactileModel) -> list[tuple[BaseGeometry, float]]:
    """Each recessed area with the height of its floor above the table."""
    return [(lyr.geom, t.base_mm - recess_depth(lyr.height_mm, t.base_mm)) for lyr in t.layers
            if lyr.role == "terrain" and lyr.height_mm < 0]


def _recess_fills(t: TactileModel) -> list[Manifold]:
    """Columns that fill a recess under the raised layers crossing it, from just below its
    floor to just above the plate (overlapping both, so they fuse)."""
    fills = []
    for geom, floor in recess_floors(t):
        for layer in t.layers:
            if layer.height_mm <= 0 or layer.role not in ("object", "terrain", "north", "edge", "scale_bar"):
                continue
            cs = _cross_section(layer.geom.intersection(geom))
            if not cs.is_empty():
                fills.append(cs.extrude(t.base_mm - floor + 0.03).translate((0, 0, floor - 0.01)))
    return fills


def _near_pairs(pos: np.ndarray, tol: float) -> np.ndarray:
    """Pairs of vertex indices closer than ``tol`` (same position included)."""
    if len(pos) < 2:
        return np.zeros((0, 2), dtype=np.int64)
    return cKDTree(pos).query_pairs(tol, output_type="ndarray")


def _separate_touching(pos: np.ndarray, tri: np.ndarray, step: float) -> tuple[np.ndarray, int]:
    """Move every vertex that shares its float32 position with another vertex, or lies
    closer than ``WELD_MM`` to one, a little toward the middle of its own triangles.
    manifold3d keeps volumes that touch along an edge (two areas meeting at one corner)
    apart with such duplicate vertices; an STL reader merges them by position (a slicer
    may also weld nearby ones), and the edge would then belong to 4 faces."""
    used = np.unique(tri)
    shared = np.zeros(len(pos), dtype=bool)
    shared[used[_near_pairs(pos[used].astype(np.float32).astype(np.float64), WELD_MM).ravel()]] = True
    if not shared.any():
        return pos, 0
    near = tri[shared[tri].any(axis=1)]  # triangles around the shared vertices
    corner = pos[near]
    centre = corner.mean(axis=1)
    pull = np.zeros_like(pos)
    shortest = np.full(len(pos), np.inf)
    for k in range(3):
        np.add.at(pull, near[:, k], centre - corner[:, k])
        edge = np.linalg.norm(corner[:, (k + 1) % 3] - corner[:, k], axis=1)
        np.minimum.at(shortest, near[:, k], edge)
        np.minimum.at(shortest, near[:, (k + 1) % 3], edge)
    v = np.nonzero(shared)[0]
    length = np.linalg.norm(pull[v], axis=1)
    v, length = v[length > 0], length[length > 0]
    out = pos.copy()
    out[v] += pull[v] / length[:, None] * np.minimum(step, 0.1 * shortest[v])[:, None]
    return out, len(v)


def _collapse_short_edges(pos: np.ndarray, tri: np.ndarray, tol: float) -> tuple[np.ndarray, int]:
    """Merge the two ends of every edge shorter than ``tol`` (in float32), as a slicer that
    welds nearby vertices would, and drop the triangles that become slivers. Such edges
    can survive ``simplify`` along sharp features. Returns the triangles and how many
    edges were collapsed."""
    p32 = pos.astype(np.float32).astype(np.float64)
    e = np.unique(np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1), axis=0)
    short = e[np.linalg.norm(p32[e[:, 0]] - p32[e[:, 1]], axis=1) < tol]
    if not len(short):
        return tri, 0
    n = len(pos)
    graph = coo_matrix((np.ones(len(short)), (short[:, 0], short[:, 1])), shape=(n, n))
    _, group = connected_components(graph, directed=False)
    first = np.full(group.max() + 1, n)
    np.minimum.at(first, group, np.arange(n))
    t = first[group][tri]
    keep = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])
    return t[keep], len(short)


def printable_mesh(solid: Manifold, rounds: int = 3) -> tuple[Manifold, int]:
    """The solid as it can be written to STL (float32) and read back closed by any program.

    Collapses edges shorter than ``MERGE_MM`` (and, in float32, shorter than ``WELD_MM``),
    moves apart the duplicate vertices where two volumes touch along an edge
    (``SEPARATE_MM``), and rebuilds the solid from the float32 coordinates, until no two
    vertices share a position or lie closer than ``WELD_MM``. Returns the solid and how many
    vertices were moved or merged. If a rebuild fails, the solid is returned as it was."""
    moved = 0
    s = solid.simplify(MERGE_MM)
    for _ in range(rounds):
        m = s.to_mesh64()
        pos = np.asarray(m.vert_properties)[:, :3].astype(np.float64)
        tri = np.asarray(m.tri_verts, dtype=np.int64)
        tri, collapsed = _collapse_short_edges(pos, tri, WELD_MM)
        pos, n = _separate_touching(pos, tri, SEPARATE_MM)
        n += collapsed
        if n == 0:
            return s, moved
        moved += n
        rebuilt = Manifold(Mesh(vert_properties=pos.astype(np.float32), tri_verts=tri.astype(np.uint32)))
        if not str(rebuilt.status()).endswith("NoError") or rebuilt.is_empty():
            return solid, 0
        s = rebuilt.simplify(MERGE_MM)
    return s, moved


def open_edges(tri_xyz: np.ndarray) -> int:
    """Edges not shared by exactly two triangles, after merging vertices by position as an
    STL reader does, and welding those closer than ``WELD_MM`` as some slicers do
    (0 = closed, watertight)."""
    uniq, inv = np.unique(tri_xyz.reshape(-1, 3), axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    pairs = _near_pairs(uniq, WELD_MM)
    if len(pairs):
        n = len(uniq)
        graph = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
        _, group = connected_components(graph, directed=False)
        inv = group[inv]
    f = inv.reshape(-1, 3)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]  # welded to a sliver: gone
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, n = np.unique(e, axis=0, return_counts=True)
    return int((n != 2).sum())


def write_stl(solid: Manifold, path: str | Path, printable: bool = False) -> dict:
    """The solid as a binary STL; ``printable``: it is already ready to print (``printable_mesh``)."""
    solid, separated = (solid, 0) if printable else printable_mesh(solid)
    mesh = solid.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3].astype(np.float32)
    f = np.asarray(mesh.tri_verts, dtype=np.int64)
    tri = v[f]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    norm = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, norm, out=np.zeros_like(n), where=norm > 0).astype(np.float32)
    rec = np.zeros(len(f), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, tri
    path = Path(path)
    with path.open("wb") as fh:
        fh.write(b"pdf-map-to-stl".ljust(80, b" "))
        fh.write(struct.pack("<I", len(f)))
        fh.write(rec.tobytes())
    return {
        "triangles": len(f),
        "vertices": len(v),
        "volume_mm3": round(float(solid.volume()), 3),
        "genus": int(solid.genus()),
        "status": str(solid.status()),
        "open_edges": open_edges(tri),  # in the file as written: 0 = watertight
        "separated_vertices": separated,
        "bounds_mm": [round(float(x), 3) for x in np.concatenate([v.min(0), v.max(0)])],
    }


def layer_summary(t: TactileModel) -> list[dict]:
    return [
        {
            "class": layer.cls,
            "role": layer.role,
            "height_mm": layer.height_mm,
            "area_mm2": round(layer.geom.area, 3),
            "parts": sum(1 for _ in polygons(layer.geom)),
            "valid": bool(layer.geom.is_valid),
        }
        for layer in t.layers
    ]
