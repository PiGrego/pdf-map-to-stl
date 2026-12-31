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
from dataclasses import asdict, dataclass, field, replace
from functools import cache
from pathlib import Path

import numpy as np
import shapely
from manifold3d import CrossSection, FillRule, JoinType, Manifold, Mesh, Mesh64, OpType
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import substring, unary_union

from . import braille, i18n, letters
from .compose import MapModel
from .config import CORNERS, GROOVES, RAILWAY, Config, PrintRules, Texture
from .drawing import DRAWING, OUTLINE_MM, raised_black
from .generalize import BLOCKS, Hedges, Way, generalize
from .geo import GeoPoint, pin, qr_link, qr_matrix
from .geometry import areal, polygons
from .relief import Relief, Surface, smooth_surface
from .scene import PT_TO_MM

MIN_PRINT_AREA_MM2 = 0.05  # polygons smaller than this are numerical dust, not features
# Writing the STL (printable_mesh): far below what a printer or a finger can resolve.
MERGE_MM = 1e-4  # edges shorter than this are collapsed
SEPARATE_MM = 0.002  # volumes that touch along an edge are moved at most this far apart there
WELD_MM = 1e-5  # vertices closer than this are one vertex for a slicer that welds nearby vertices
FIT_SCALE_STEP = 0.2  # narrow pieces: the pattern is tried this much smaller at each step
FIT_SHIFTS = 4  # narrow pieces: positions of the pattern tried per pitch, in each direction
LIFT_CUT_MM = 0.2  # slopes (relief): everything above this height moves up with its band
MAP_END = "map end"  # the layer of the raised line round a map that ends before its window does (paper.py)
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
    foot_mm: float | None = None  # a texture whose sides go down to here, through the area under it (None: to z0_mm), so
    # that a ridge stands on something where the area's own edge is rounded (class.NAME.edge_mm)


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
    border_mm: float = 0.0  # width of the raised border around the area's texture; 0 = none
    narrow_area_mm2: float = 0.0  # parts of patterned pieces too narrow for the pattern, smooth (generalize.fill_narrow_parts)
    pitches: dict = field(default_factory=dict)  # texture.NAME.pitch_wide_mm: pitch -> area (mm²) of the pieces that have it

    @property
    def usual(self) -> Texture:
        """The pattern with the pitch most of the class's area has (``pitch_wide_mm``)."""
        return replace(self.pattern, pitch_mm=max(self.pitches, key=self.pitches.get)) if self.pitches else self.pattern

    @property
    def smallest_scale(self) -> float:
        return min(self.scales, default=1.0)

    def shown(self, min_size_mm: float = 0.0) -> Texture | None:
        """The pattern a reader finds on this map: the one set if any piece has it, else
        the largest fitted one, else None (the class is smooth everywhere)."""
        if self.normal:
            return self.usual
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
    surface: Surface | None = None  # smooth slopes: the ground's height at every point
    printer: PrintRules | None = None  # [print]: domes cut flat, heights in layers (None: as before 5 December 2026)
    info_box: dict = field(default_factory=dict)  # the box of the information (info.box_from_mm): corner, x_mm, y_mm, w_mm, h_mm
    braille_texts: list[str] = field(default_factory=list)  # every text written in Braille (braille.unwritten checks them)
    railway: BaseGeometry | None = None  # where the map has a railway or a tram line, if it has no symbol of its own on the plate
    railway_text: str = ""  # which text says so: "railway" (it cannot be felt) or "railway_wall" (its tracks feel like walls)
    blank_share: float = 0.0  # the part of the window that is blank paper round the map (paper.py): flat on the plate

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
    g = affinity.scale(affinity.translate(g, -x0, -y1), scale, -scale, origin=(0, 0))
    # Rounded to its last digit, a hair-thin tip can cross itself, and the next overlay would stop the build (a whole page of
    # a club map, 26 December 2026): areal() repairs it.
    return areal(g) if isinstance(g, (Polygon, MultiPolygon)) else g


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
        if length > sb.max_length_mm + 1e-6 or sb.width_mm + length + cfg.info.gap_mm + label_w > room_mm + 1e-6:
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


def _label_width(text: str, cfg: Config) -> float:
    return braille.width_mm(text, cfg.braille) if cfg.letters.braille else letters.width_mm(text, cfg.letters)


def _bar_label_x(bar: ScaleBar, cfg: Config, x: float) -> float:
    return x + cfg.scale_bar.width_mm + bar.length_mm + cfg.info.gap_mm


def bar_letter_spec(cfg: Config) -> letters.LetterSpec:
    """The small letters of the scale bar's distance: the figure and its m close together."""
    small = cfg.letters.for_legend(cfg.printer.min_raised_mm)
    return letters.CloseWords(**asdict(small))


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
    """The bands above and below the map, in model mm: the Braille title and the compass
    rose at the top; the QR code of the position point at the bottom, or beside the rose."""

    top: float
    bottom: float
    north: bool  # a north symbol at the top right
    title_lines: list[str]
    bar: ScaleBar | None = None  # the scale bar
    bar_where: str = ""  # "beside": on the title's line; "top": under the title; "beside_qr": left of the QR code at the bottom
    bar_x: float = 0.0  # left edge of the bar's band
    bar_y: float = 0.0  # top edge of the band: down from the plate's top ("top"), up from its bottom ("bottom")
    qr: dict | None = None  # the QR code of point 1: link, matrix, place (QR_PLACES), x, block, side, down
    letter_lines: list[str] = field(default_factory=list)  # the title in raised letters...
    letter_x: float = 5.0  # ...its left edge: right of the Braille where it fits, else under it (info.pad_mm)
    letter_downs: list[float] = field(default_factory=list)  # ...and how far down each line is
    scale_letters: tuple[str, float, float] | None = None  # the scale in small letters beside its Braille: text, left edge, top
    # (down from the title's); None where it is not written, or in letter_lines (plates with no Braille)
    # where the scale bar's distance in small letters goes, right of its Braille or under it: left edge, how far under the bar's top
    bar_letters: tuple[float, float] | None = None
    north_x: float = 0.0  # the north symbol this far left of the right end of its band (over a QR code wider than it)
    cut_words: int = 0  # words of the title too long for a line (TOO_NARROW more: no room for the north and the QR code)
    line_downs: list[float] = field(default_factory=list)  # how far down each Braille line of the title is
    named: int = 0  # how many of them are the name; the other is the scale
    corner: float = 0.0  # how far the north symbol and a QR code beside it are from the right end, for the plate's cut corner


def margins(cfg: Config, w: float, title: str | None, geo: tuple[GeoPoint, ...] = (),
            region: tuple[float, float, float, float] | None = None,
            metres_per_mm: float | None = None) -> Margins:
    """Margins of a map ``w`` mm wide with this Braille title and these position points,
    and a scale bar if ``metres_per_mm`` (on the ground, per mm on the model) is known.
    Test tiles (``region``) have none. The QR code goes where the margins take least of the plate
    (14 December 2026: "cerchiamo di non sprecare spazi vuoti"): left of the
    north symbol, under it, or at the bottom right; where no word of the title is cut. A shorter scale bar, or
    one without its distance in letters, counts as a few mm of plate lost (SHORT_BAR_MM, NO_LETTERS_MM): worth
    avoiding, not at the price of 3 cm of map."""
    if not (geo and geo[0].known and region is None and cfg.position.qr):
        return _margins(cfg, w, title, geo, region, metres_per_mm, "bottom")
    tried = [_margins(cfg, w, title, geo, region, metres_per_mm, p) for p in QR_PLACES]
    longest = max(m.bar.length_mm if m.bar else 0.0 for m in tried)
    in_letters = any(m.bar_letters is not None for m in tried)

    def lost(m: Margins) -> float:
        short = 1 - (m.bar.length_mm if m.bar else 0.0) / longest if longest else 0.0
        return m.top + m.bottom + SHORT_BAR_MM * short + (NO_LETTERS_MM if in_letters and m.bar_letters is None else 0.0)
    return min(tried, key=lambda m: (m.cut_words, round(lost(m), 3)))


def _margins(cfg: Config, w: float, title: str | None, geo: tuple[GeoPoint, ...],
             region: tuple[float, float, float, float] | None, metres_per_mm: float | None, place: str) -> Margins:
    """``margins`` with the QR code in this place (one of ``QR_PLACES``)."""
    spec, let = cfg.braille, cfg.letters
    north = cfg.features.north_symbol and region is None
    north_w, north_h = north_size(cfg)
    title = "" if region is not None else (title or "")
    # The right end of the top band: the north symbol, and the QR code of point 1 (in a raised frame) beside or under it.
    qr, side_w, side_h, north_x = None, north_w if north else 0.0, north_h if north else 0.0, 0.0
    corner = min(cfg.orientation_corner_mm, w / 3)  # the plate's cut corner: they stay clear of it
    if geo and geo[0].known and region is None and cfg.position.qr:
        pr = cfg.position
        link = qr_link(geo[0], pr.qr_link, pr.decimals)
        matrix = qr_matrix(link)
        side = (len(matrix) + 2 * pr.qr_quiet_modules) * pr.qr_module_mm
        block = side + 2 * pr.qr_frame_mm
        qr = {"link": link, "matrix": matrix, "place": place, "x": w - cfg.info.pad_mm - block - (corner if place != "bottom" else 0.0), "block": block, "side": side,
              "down": 0.0}
        if place == "beside_north":
            qr["x"] -= side_w + cfg.info.pad_mm if side_w else 0.0
            qr["down"] = max(0.0, side_h - block)  # its foot on a line with that of the north symbol
            side_w, side_h = side_w + (cfg.info.pad_mm if side_w else 0.0) + block, max(side_h, block)
        elif place == "under_north":
            qr["down"] = side_h + cfg.info.pad_mm if side_h else 0.0
            north_x = max(0.0, (block - side_w) / 2)  # the north symbol over the middle of the code
            side_w, side_h = max(side_w, block), qr["down"] + block
    side_w += corner if side_w else 0.0
    low = qr if qr and place == "bottom" else None  # ...or at the bottom right
    room = w - 2 * cfg.info.pad_mm - (side_w + cfg.info.pad_mm if side_w else 0)
    free_from, full = side_h + cfg.info.gap_mm, w - 2 * cfg.info.pad_mm  # under the right end, the whole width is free

    def room_at(down: float) -> float:
        return full if not side_w or down >= free_from - 1e-6 else room
    head = _title_rows(title, cfg, room_at, free_from, full)
    lines, letter_lines, title_h = head.lines, head.letter_lines, head.height
    letter_x, beside_letters = head.letter_x, bool(head.letter_downs) and head.letter_downs[0] == 0
    first_row = beside_letters or bool(head.line_downs) and head.line_downs[0] == 0  # there is a line at the very top
    # Bottom margin: the QR code of point 1 at the right (in a raised frame); at its left, room for the scale bar.
    left_x = cfg.info.pad_mm
    # The scale bar, where the plate does not have to grow for it: under the title, beside the
    # top-right north symbol; else on the title's line, after it, or left of the QR code at the
    # bottom, when the same bar fits there; else under the title, in a taller top margin.
    band_h = max(cfg.scale_bar.tick_mm, _label_height(cfg))
    under_title = title_h + (cfg.info.gap_mm if title_h else 0.0) + band_h
    bar = scale_bar(cfg, room_at(under_title - band_h), metres_per_mm) if cfg.features.scale_bar and region is None else None
    where, beside_x, row_h = "", 0.0, 0.0
    if bar and first_row and under_title > side_h and not head.scale_letters:
        beside = bool(letter_lines) and beside_letters  # the letters on the Braille's line, or alone
        beside_x = (letter_x + letters.width_mm(letter_lines[0], let) if beside
                    else cfg.info.pad_mm + braille.width_mm(lines[0], spec)) + LETTERS_GAP_MM
        row_h = max(spec.cell_height_mm if lines else 0.0, let.height_mm if beside else 0.0)
        there = scale_bar(cfg, cfg.info.pad_mm + room - beside_x, metres_per_mm)
        where = "beside" if there is not None and there.metres == bar.metres else ""
    qr_h = low["down"] + low["block"] if low else 0.0
    low_end = low["x"] - cfg.info.gap_mm if low else w - cfg.info.pad_mm  # how far right the bar may go at the bottom

    here = room_at(under_title - band_h)  # ...and under the title: up to 3 mm from what is beside it
    top_end = cfg.info.pad_mm + here + (cfg.info.pad_mm - cfg.info.gap_mm if here < full else 0.0)

    small_h = bar_letter_spec(cfg).height_mm
    under_bar = cfg.info.gap_mm + small_h  # what the letters under the bar's Braille add to its height

    def letters_at(x: float, end: float, under: bool = False) -> tuple[float, float] | None:
        """Where the bar's distance goes in letters, for a bar from ``x`` on: after its Braille, or (``under``)
        below it where there is no room; None where it does not fit."""
        x = _bar_label_x(bar, cfg, x)
        after, wide = x + braille.width_mm(bar.label, spec) + BAR_LETTERS_GAP_MM, letters.width_mm(bar.label, bar_letter_spec(cfg))
        if after + wide <= end + 1e-6:
            return after, (band_h - small_h) / 2
        return (x, band_h + cfg.info.gap_mm) if under and x + wide <= end + 1e-6 else None
    wanted = bool(bar) and let.show == "both" and let.scale
    low_under = bool(low) and band_h + under_bar <= qr_h  # beside the code there is room for both
    if (bar and not where and under_title > side_h and low and band_h <= qr_h
            and not (wanted and letters_at(left_x, low_end, low_under) is None and letters_at(cfg.info.pad_mm, top_end) is not None)):
        there = scale_bar(cfg, low_end - left_x, metres_per_mm)
        if there is not None and there.metres == bar.metres:
            where = "beside_qr"
    if bar and not where:
        where = "top"
    bar_letters, below_bar = None, 0.0
    if wanted:
        bar_letters = letters_at({"top": cfg.info.pad_mm, "beside": beside_x}.get(where, left_x), top_end if where in ("top", "beside") else low_end,
                                 where == "top" or where == "beside_qr" and low_under)
        below_bar = under_bar if bar_letters and bar_letters[1] >= band_h else 0.0
    left_h = under_title + below_bar if where == "top" else max(title_h, band_h) if where == "beside" else title_h
    top = 2 * cfg.info.pad_mm + max(left_h, side_h) if (title_h or side_h or where) else 0.0
    bottom = 2 * cfg.info.pad_mm + qr_h if low else 0.0
    bar_x, bar_y = (cfg.info.pad_mm, under_title - band_h + cfg.info.pad_mm) if where == "top" else (left_x, bottom - cfg.info.pad_mm)
    if where == "beside":  # centred on the title's first line
        bar_x, bar_y = beside_x, cfg.info.pad_mm + max(0.0, (row_h - band_h) / 2)
    elif where == "beside_qr":  # at the foot of the code
        bar_x, bar_y = left_x, cfg.info.pad_mm + band_h + below_bar
    return Margins(top, bottom, north, lines, bar, where, bar_x, bar_y, qr, letter_lines, letter_x, head.letter_downs,
                   head.scale_letters, bar_letters, north_x, head.cut_words + (TOO_NARROW if side_w > full + 1e-6 else 0), head.line_downs, head.named, corner)


TOO_NARROW = 100  # Margins.cut_words: worse than any name cut in two
QR_PLACES = ("beside_north", "under_north", "bottom")  # where the QR code is tried: left of the north symbol, under it, bottom right
SHORT_BAR_MM = 20.0  # choosing the QR code's place: no scale bar counts as this much plate lost, a shorter one in proportion...
NO_LETTERS_MM = 10.0  # ...and one without its distance in letters as this


@dataclass
class TitleRows:
    """The title and the scale in rows, from the top left (``_title_rows``): how far down each is."""

    lines: list[str] = field(default_factory=list)  # in Braille
    line_downs: list[float] = field(default_factory=list)
    named: int = 0  # how many of them are the name; one more is the scale
    letter_lines: list[str] = field(default_factory=list)  # in raised letters
    letter_downs: list[float] = field(default_factory=list)
    letter_x: float = 5.0  # info.pad_mm (_title_rows sets it)
    scale_letters: tuple[str, float, float] | None = None
    height: float = 0.0
    cut_words: int = 0


def _flow(text: str, down: float, height: float, spacing: float, width: Callable[[str], float],
          room_at: Callable[[float], float], below: float) -> tuple[list[str], list[float], int]:
    """A text in lines from ``down`` on, each as long as the room it finds there (``room_at``), so a long name
    goes on across the whole plate once it is under the QR code and the north symbol. A word that has no room
    beside them but has it ``below`` goes there; one too long even there is cut. (lines, how far down each is,
    how many words were cut)."""
    words, lines, downs, cuts = text.split(), [], [], 0
    while words:
        room = room_at(down)
        if width(words[0]) > room + 1e-6 and down < below and width(words[0]) <= room_at(below) + 1e-6:
            down, room = below, room_at(below)
        n = 1
        while n < len(words) and width(" ".join(words[:n + 1])) <= room + 1e-6:
            n += 1
        line = " ".join(words[:n])
        if n == 1 and width(line) > room + 1e-6:
            k = next((k for k in range(len(line) - 1, 0, -1) if width(line[:k]) <= room + 1e-6), 1)
            if len(line) > 1:
                cuts += 1
                words[0], line = line[k:], line[:k]
            else:
                words = words[1:]
        else:
            words = words[n:]
        lines.append(line)
        downs.append(down)
        down += spacing
    return lines, downs, cuts


def _title_rows(title: str, cfg: Config, room_at: Callable[[float], float], below: float, full: float) -> TitleRows:
    """The title in rows, always in the same order (14 December 2026): the name in Braille, the same in letters
    under it (or beside it, where both fit on a line), then the scale in Braille and in letters. With one writing,
    or ``letters.scale`` off, the scale is written after the name."""
    spec, let, out = cfg.braille, cfg.letters, TitleRows(letter_x=cfg.info.pad_mm)
    if not title:
        return out
    found = SCALE_AT_END.search(title)
    name, both = SCALE_AT_END.sub("", title), let.show == "both"
    apart = found[0].strip() if found and both and let.scale else ""  # the scale on a row of its own

    def in_braille(t: str) -> float:
        return braille.width_mm(t, spec)

    def in_letters(t: str) -> float:
        return letters.width_mm(t, let)
    bottom = 0.0
    if let.braille:
        out.lines, out.line_downs, out.cut_words = _flow(name if apart else title, 0.0, spec.cell_height_mm, spec.line_spacing_mm,
                                                         in_braille, room_at, below)
        bottom = out.line_downs[-1] + spec.cell_height_mm
    out.named = len(out.lines)
    if let.letters:
        text = letters.to_letters(name if both else title)
        beside = max([in_braille(s) for s in out.lines] + [0.0]) + LETTERS_GAP_MM
        if out.lines and text and beside + in_letters(text) <= room_at(0.0) + 1e-6:
            out.letter_x, out.letter_lines, out.letter_downs = cfg.info.pad_mm + beside, [text], [0.0]
        elif text:
            out.letter_lines, out.letter_downs, cuts = _flow(text, bottom + cfg.info.gap_mm if out.lines else 0.0, let.height_mm,
                                                             let.line_spacing_mm, in_letters, room_at, below)
            out.cut_words += cuts
        if out.letter_downs:
            bottom = max(bottom, out.letter_downs[-1] + let.height_mm)
    if apart:
        small = let.for_legend(cfg.printer.min_raised_mm)
        cell, high, gap = spec.cell_height_mm, small.height_mm, cfg.info.gap_mm
        row, after = max(cell, high), in_braille(apart) + BAR_LETTERS_GAP_MM
        wide, down = after + letters.width_mm(apart, small), bottom + gap
        if wide > room_at(down) + 1e-6 and wide <= full + 1e-6 and down < below and below + row <= down + cell + gap + high:
            down = below  # lower, where it fits on one row
        if wide <= room_at(down) + 1e-6:
            out.line_downs.append(down + (row - cell) / 2)
            out.scale_letters, bottom = (apart, cfg.info.pad_mm + after, down + (row - high) / 2), down + row
        else:  # a narrow plate: the letters under the Braille
            if max(in_braille(apart), letters.width_mm(apart, small)) > room_at(down) + 1e-6:
                down = max(down, below)
            out.line_downs.append(down)
            out.scale_letters, bottom = (apart, cfg.info.pad_mm, down + cell + gap), down + cell + gap + high
        out.lines.append(apart)
    out.height = bottom
    return out


BOX_MIN_MM = 60.0  # info.box_width_mm = 0: the narrowest box tried...
BOX_STEP_MM = 5.0  # ...then this much wider each time, up to half the map's width


@dataclass
class InfoBox:
    """The information in a box in a corner of the map (``info.box_from_mm``; 8 December 2026: "occupasse un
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
    has them."""
    if region is not None or not cfg.wants_box(w):
        return None
    c = cfg
    if cfg.info.box_width_mm > 0:
        widths = [float(cfg.info.box_width_mm)] if cfg.info.box_width_mm <= w + 1e-6 else []
    else:
        widths = [float(v) for v in np.arange(BOX_MIN_MM, w / 2 + 1e-6, BOX_STEP_MM)]
    strip = margins(c, w, title, geo, None, metres_per_mm)
    strip_bar = strip.bar
    best, best_key = None, None
    for bw in widths:
        box_ = InfoBox(margins(c, bw, title, geo, None, metres_per_mm), bw)
        if box_.height <= 0:
            return None  # nothing to put in it: the map fills the plate
        if box_.height > h / 2 + 1e-6:
            continue
        bar = box_.margins.bar
        key = (box_.margins.cut_words, (bar.metres if bar else 0) != (strip_bar.metres if strip_bar else 0),
               strip.bar_letters is not None and box_.margins.bar_letters is None,  # its distance in letters too
               max(0, (box_.margins.named or len(box_.margins.letter_lines)) - cfg.info.box_title_lines),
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
    reach = pr.pin_mm / 2 + pr.clear_mm + cfg.window_edge_mm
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
    above and below the map; on a large plate (``info.box_from_mm``) all of it in a box in one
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
    if m.scene.is_polygon:  # a polygon window, or blank paper round the map: the map stops at its edge
        frame = frame.intersection(_to_model(m.scene.window, rect, scale))
    if region is not None:
        frame = frame.intersection(box(*region))
        if frame.is_empty:
            raise ValueError(f"region {region} lies outside the {w:.1f} x {h:.1f} mm model")
    # The plate's map part: a box cut out of it does not change it, nor does the blank paper of a window (paper.py).
    x0, y0, x1, y1 = (0.0, 0.0, w, h) if m.scene.blank_share and region is None else frame.bounds
    w, h = x1 - x0, y1 - y0
    metres_per_mm = PT_TO_MM * cfg.map_scale / scale / 1000 if cfg.map_scale else None  # ground m per model mm

    # The information in a box in a corner (info.box_from_mm): cut out of the map before anything is put on it.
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
    drawn = {cls: unary_union([_to_model(p.geom, rect, scale) for p in m.objects[cls]]) for cls in BLOCKS if m.objects.get(cls)}
    least = cfg.generalize.way_through_mm * cfg.size_scale_used * scale / PT_TO_MM if cfg.generalize.open_passages else 0.0
    rows = _bead_rows(m, cfg, rect, scale, frame)  # hedges: rows of domes, not generalised
    layers, report = _generalize(layers, cfg, drawn, least, _hedges(rows, drawn, cfg))
    stand = [g for c, geom in drawn.items() if c not in rows for g in polygons(geom)]
    stand += [g for lyr in layers if lyr.role == "terrain" and lyr.cls in BLOCKS for g in polygons(lyr.geom)]
    layers += _bead_layers(rows, cfg, stand, report.ways, least)
    if cfg.recognition.tactile_drawing:  # the black of the sheet, as drawn: not generalised either
        tc = cfg.classes[DRAWING]
        black = _to_model(raised_black(m, tc.min_width_mm / scale), rect, scale).simplify(OUTLINE_MM).intersection(frame)
        layers.append(Layer(DRAWING, "object", tc.height_mm, _drop_small(black, cfg.printer.nozzle_mm**2)))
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

    # Margins: top (title + north symbol), bottom (the QR code). Not on test tiles.
    # With a box, the same two bands one over the other in it, and no margins.
    spec = cfg.braille
    mg = margins(cfg, w, title, geo, region, metres_per_mm) if ib is None else ib.margins
    north, lines = mg.north, mg.title_lines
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
    let, raised_letters, y_title = cfg.letters, [], top_y - cfg.info.pad_mm
    for i, line in enumerate(mg.letter_lines):
        raised_letters.append(letters.shape(line, let, ox + mg.letter_x, y_title - mg.letter_downs[i]))
    small = let.for_legend(cfg.printer.min_raised_mm)
    if mg.scale_letters:
        text, x, down = mg.scale_letters
        raised_letters.append(letters.shape(text, small, ox + x, y_title - down))

    braille_texts = list(lines)

    def write_label(text: str, x: float, yc: float) -> None:  # in Braille, or in letters if there is no Braille
        if let.braille:
            dots.extend(braille.dot_centres(text, spec, x, yc + spec.cell_height_mm / 2))
            braille_texts.append(text)
        else:
            raised_letters.append(letters.shape(text, let, x, yc + let.height_mm / 2))

    for i, line in enumerate(lines):
        dots += braille.dot_centres(line, spec, ox + cfg.info.pad_mm, y_title - mg.line_downs[i])

    tracks = [c for c in m.items if c.source == RAILWAY and (c.role == "ignore" or c.cls != RAILWAY)]  # no symbol of its own
    railway = affinity.translate(_to_model(unary_union([c.prim.geom for c in tracks]), rect, scale).intersection(frame), -x0, -y0 + bottom)
    railway_text = ("railway" if any(c.role == "ignore" for c in tracks) else "railway_wall") if railway.area > 0 else ""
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
    drawn_lines = None  # the map's thin black lines, on the plate: the frame of ground that blends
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
            groove, use = place_groove(layer.geom, pattern, cfg, origin, clear, cfg.classes[layer.cls].texture_gap_mm)
            textures[layer.cls] = use
            if not groove.is_empty:
                layers.append(Layer(f"{layer.cls} texture", "groove", layer.height_mm, groove,
                                    z0_mm=round(layer.height_mm - pattern.height_mm, 6), on=layer.cls))
            continue
        levels, raised = texture_levels(layer.height_mm, pattern, cfg), layer.height_mm > 0
        border_mm, gap_mm = cfg.classes[layer.cls].border_mm, cfg.classes[layer.cls].texture_gap_mm
        clear = unary_union([keep_clear, *lined[layer.cls]]) if lined.get(layer.cls) else keep_clear
        edge = None if cfg.generalize.border_at_map_edge else affinity.translate(frame, -x0, -y0 + bottom)
        free = None
        if gap_mm > 0:
            walls = [o.geom for o in layers if o.role == "object" and not cfg.shape(o.cls) and o.height_mm > levels[1]]
            free = FreeSpace(max(gap_mm, cfg.generalize.border_gap_mm if border_mm > 0 else 0.0), pattern.pitch_mm, border_mm, edge,
                             unary_union([*walls, *lined.get(layer.cls, ())]))
        rim, together = None, None
        if border_mm > 0:
            # Ground that blends (meadow and wood): one frame round all of it, none where they meet.
            group = [o.geom for o in layers if o.role == "terrain" and layer.cls in cfg.generalize.blend_classes
                     and o.cls in cfg.generalize.blend_classes]
            if group:  # (a meadow alone too: its frame is where the map draws one)
                close = BLEND_CLOSE_MM
                together = unary_union(group).buffer(close, join_style="mitre").buffer(-close, join_style="mitre")
                if drawn_lines is None:  # along the thin black line the map draws round it (5 December 2026)
                    drawn_lines = unary_union([affinity.translate(_to_model(ln, rect, scale), -x0, -y0 + bottom)
                                               for ln in m.outline_lines])
                rim = drawn_lines.buffer(border_mm).intersection(together).intersection(layer.geom)
            else:
                rim = texture_border(layer.geom, border_mm, edge)
        tex, smooth, use = place_texture(layer.geom, pattern, cfg, origin, border_mm, clear,
                                         rim if together is not None else None, together, free)
        if (together is not None and pattern.kind in POINT_PATTERNS and not tex.is_empty
                and not cfg.generalize.texture_to_edge):  # meadow and forest: no gap
            tex = unary_union([tex, seam_dots(layer.geom, together, pattern, cfg, origin, clear, rim, tex)])
        if lined.get(layer.cls):  # drawn as a line: smooth, and full (a wall joined to the obstacles) or as deep as the class
            drawn = unary_union(lined[layer.cls]).intersection(layer.geom)
            smooth = unary_union([smooth, drawn]) if not drawn.is_empty else smooth
        textures[layer.cls] = use
        if tex.is_empty:  # no piece can hold a pattern: the class keeps its full height, smooth
            continue
        layer.height_mm, z0, top = levels
        saddles = saddle_layer(layer.cls, tex, layer.geom.difference(clear), pattern, z0, cfg)
        if saddles is not None:
            layers.append(saddles)
        if not smooth.is_empty:
            if cfg.heights_include_texture and raised:
                # smooth pieces rise to the full height of the class; not the slivers narrower than two nozzles (the
                # crescents left between the forest's domes and the edge): raised, they were points (6 December 2026)
                tex = unary_union([tex, *_printable(np.array(list(shapely.get_parts(smooth)), dtype=object),
                                                    cfg.printer.min_raised_mm)])
            elif z0 < 0:  # a recessed class is as deep as its height: narrow strips (a canal) are smooth floor,
                tex = tex.difference(smooth.buffer(1e-6))  # with no bits of pattern in them
        layers.append(Layer(f"{layer.cls} texture", "texture", top, tex, z0_mm=z0, on=layer.cls,
                            round_mm=texture_round_mm(pattern, top - z0, cfg.printer), foot_mm=texture_foot(cfg, layer.cls, z0),
                            **dome_shape(pattern)))
        if rim is not None and not rim.is_empty:  # lower than the texture (generalize.border_height); in the texture's part
            layers.append(border_layer(layer.cls, rim, z0, top, pattern, cfg, border_mm))
    inside, around = affinity.translate(frame, -x0, -y0 + bottom), None
    if m.scene.is_polygon and cfg.features.window_edge:
        # A raised line just outside a polygon window, or round the map where the sheet is blank beyond it (MAP_END),
        # so the edge of the map can be felt (outside it the plate is flat, like paved ground).
        around = areal(inside.buffer(cfg.window_edge_mm, 4).difference(inside).intersection(box(0, bottom, w, bottom + h)))
        if not around.is_empty:
            layers.append(Layer(MAP_END if m.scene.blank_share else "edge", "edge", cfg.window_edge_height_mm, around))
    if cfg.features.map_edge == "margins" and region is None and (around is None or m.scene.blank_share):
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
        if around is not None:  # only where the map gets there: elsewhere the line round it is enough
            band = areal(band.intersection(areal(inside.buffer(e, join_style="mitre").difference(around))))
        if not band.is_empty:
            layers.append(Layer("map edge", "edge", cfg.window_edge_height_mm, band))
    positions, pr = [], cfg.position
    if m.scene.blank_share and region is None:  # a point asked just off the map stands on the flat beside it
        inside = box(0, bottom, w, bottom + h)
    for p in geo[:1]:  # one point on a plate
        px, py = _to_model(Point(m.scene.page_point(p.x_mm, p.y_mm)), rect, scale).coords[0]
        px, py = px - x0, py - y0 + bottom
        if not inside.buffer(1e-6).contains(Point(px, py)):
            if region is not None:
                continue  # a test tile shows it only where it is inside
            raise i18n.Problem("pipeline.point_outside")
        # The cone: the most prominent thing on the plate, with nothing else close to it.
        layers.append(Layer("position", "pin", pr.pin_height_mm, pin(px, py, pr.pin_mm), profile="cone", tip_mm=pr.pin_tip_mm))
        for layer in layers:  # also what is not a pattern: borders, and pieces left smooth
            if layer.role == "texture" and here is not None:
                layer.geom = layer.geom.difference(here)
        positions.append({"shape": "cone", "x_mm": round(px, 1), "y_mm": round(py, 1),
                          "lat": p.lat, "lon": p.lon, "text": p.text(cfg.position.decimals)})
    layers = [lyr for lyr in layers if not lyr.geom.is_empty]
    if north and cfg.features.north_style == "guide":  # the guidebook's symbol, the n of north over it
        north_w, north_h = north_size(cfg)
        x, y_top = ox + band_w - cfg.info.pad_mm - mg.corner - mg.north_x - north_w / 2, top_y - cfg.info.pad_mm
        if let.braille:
            dots += braille.dot_centres("n", spec, x - braille.width_mm("n", spec) / 2, y_top)
            braille_texts.append("n")
        else:
            n_spec = rose_letters(cfg)
            raised_letters.append(letters.shape("N", n_spec, x - letters.width_mm("N", n_spec) / 2, y_top))
        tall = guide_north_mm(cfg)
        layers.append(Layer("north", "north", cfg.north_height_mm, guide_north(x, y_top - north_h + tall, tall, cfg.printer)))
    elif north:
        # The compass rose, with an N in letters on its north tip ("con la N sulla punta", 6 December 2026): the star
        # at one height, its dark halves hollowed out with a rim round them, as on the bronze model (14 December 2026).
        right, y_top = ox + band_w - cfg.info.pad_mm - mg.corner - mg.north_x, top_y - cfg.info.pad_mm
        x, n_spec = right - cfg.features.rose_mm / 2, rose_letters(cfg)
        raised_letters.append(letters.shape("N", n_spec, x - letters.width_mm("N", n_spec) / 2, y_top))
        star, dark = north_rose(x, y_top - cfg.features.rose_letter_mm - ROSE_LETTER_GAP_MM, cfg.features.rose_mm, cfg.printer)
        layers.append(Layer("north", "north", cfg.north_height_mm, star))
        if not dark.is_empty:
            layers.append(Layer("north hollows", "groove", cfg.north_height_mm, dark, z0_mm=min(cfg.rose_low_mm,
                                cfg.north_height_mm - cfg.printer.layer_mm), on="north"))
    qr_info = {}
    if mg.qr:
        q, pr = mg.qr, cfg.position
        if q["place"] == "bottom":
            y_top, qx = low_y - cfg.info.pad_mm - q["down"], ox + q["x"]
        else:  # beside or under the north symbol
            y_top, qx = top_y - cfg.info.pad_mm - q["down"], ox + q["x"]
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
        qr_info = {"link": q["link"], "place": q["place"], "size_mm": round(q["side"], 1), "x_mm": round(qx, 1),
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
        elif mg.bar_letters is not None:
            lx, down = mg.bar_letters
            raised_letters.append(letters.shape(mg.bar.label, bar_letter_spec(cfg), ox + lx, y_top - down))
        titled = lines or mg.letter_lines
        where = ("bottom_left" if mg.bar_where == "bottom" else "beside_title" if mg.bar_where == "beside"
                 else mg.bar_where if mg.bar_where == "beside_qr"
                 else "under_title" if titled else "top_left")  # locales: bar.*
        bar_info = {"metres": mg.bar.metres, "length_mm": round(mg.bar.length_mm, 2), "divisions": mg.bar.divisions,
                    "label": mg.bar.label, "where": where, "letters": mg.bar_letters is not None}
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
    if relief is not None and relief.bands:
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
        surface = smooth_surface(bands, area, water, cfg.relief.round_mm, cfg.relief.mesh_mm, show=window,
                                 bank_mm=cfg.relief.bank_mm, accuracy_mm=cfg.relief.accuracy_mm)

    round_edges(layers, cfg)
    return TactileModel(
        w, total_h, cfg.base_mm, scale, layers, plate, (0.0, bottom, w, bottom + h), dots, spec,
        " / ".join(lines) if let.braille else (title or ""), c, report.as_dict(), positions, terraces, bar_info, qr_info, textures,
        [*mg.letter_lines, *([mg.scale_letters[0]] if mg.scale_letters else [])], surface, cfg.printer,
        {"corner": corner, "x_mm": round(box_rect[0], 2), "y_mm": round(box_rect[1], 2), "w_mm": round(ib.width, 2),
         "h_mm": round(ib.height, 2)} if ib is not None else {},
        braille_texts, railway if railway_text else None, railway_text, m.scene.blank_share,
    )


ROSE_SHORT = 0.62  # the compass rose: its 4 short points (between the long ones), this share of a long one
ROSE_WAIST = 0.38  # where two points meet, this share of a long one from the middle...
ROSE_WAIST_DEG = 28.0  # ...and this far round from the long point: the long points wide, as on the bronze model
ROSE_LETTER_GAP_MM = 2.0  # between the N and the north tip
GUIDE_RING, GUIDE_HANDLE, GUIDE_LINE = 0.443, 0.151, 0.272  # the guidebook's north symbol, measured on a map drawn with it: the
# ring's width, the handle's and the length of the line in the ring, as shares of its height
GUIDE_N_GAP_MM = 3.0  # between the n and the ring: more than between two dots of the n
GUIDE_ROOM_MM = 2.0  # between the line in the ring and the ends of the ring
GUIDE_LEAST_MM = 12.0  # smaller, its lines would run together
ROUNDED_ROLES = ("scale_bar", "qr_frame", "north", "letters", "edge", "frame")  # signs whose top edge is rounded too
NOTCH_LAYERS = 3  # a fountain's notches are this many layers deep
BAR_LETTERS_GAP_MM = 4.0  # between the scale bar's distance in Braille and the same in letters
LETTERS_GAP_MM = 10.0  # between the title in Braille and the same in raised letters
SCALE_AT_END = re.compile(r" 1:\d+$")  # "navile 1:1000": the scale after the title


def rose_letters(cfg: Config) -> letters.LetterSpec:
    """The letters of the N on the compass rose: ``features.rose_letter_mm`` high."""
    return replace(cfg.letters, legend_height_mm=cfg.features.rose_letter_mm).for_legend(cfg.printer.min_raised_mm)


def north_size(cfg: Config) -> tuple[float, float]:
    """Width and height (mm) of what shows north, with its N: the same height for both ``features.north_style``, so the
    map keeps its size and the two can be compared by touch."""
    f, n_width = cfg.features, letters.width_mm("N", rose_letters(cfg))
    if f.north_style == "guide":
        tall = guide_north_mm(cfg)
        return max(GUIDE_RING * tall, braille.width_mm("n", cfg.braille) if cfg.letters.braille else n_width), (
            tall + GUIDE_N_GAP_MM + (cfg.braille.cell_height_mm if cfg.letters.braille else f.rose_letter_mm))
    return max(f.rose_mm, n_width), f.rose_mm + ROSE_LETTER_GAP_MM + f.rose_letter_mm


def guide_north_mm(cfg: Config) -> float:
    """How tall the guidebook's north symbol is, from the ring to the foot of the handle: what the compass rose with its
    N takes, less the n (Braille is never scaled)."""
    f = cfg.features
    n = cfg.braille.cell_height_mm if cfg.letters.braille else f.rose_letter_mm
    return max(GUIDE_LEAST_MM, f.rose_mm + ROSE_LETTER_GAP_MM + f.rose_letter_mm - n - GUIDE_N_GAP_MM)


def guide_north(cx: float, y_top: float, tall_mm: float, printer: PrintRules | None = None) -> BaseGeometry:
    """The north symbol of the draft guidebook of the Norwegian Orienteering Federation (page 4), as on the maps drawn with
    it: a ring open at the top with an upright line inside, on a hollow handle; the n in Braille over it is not here.
    Their proportions, smaller: on an A4 map it is about 5 cm tall with its n. ``y_top`` is the top of the ring."""
    pr = printer or PrintRules()
    line = pr.min_raised_mm + pr.edge_mm  # still as wide as the smallest raised part where its top edge is rounded
    r, half = (GUIDE_RING * tall_mm - line) / 2, GUIDE_HANDLE * tall_mm / 2  # to the middle of the lines
    y = y_top - line / 2 - r
    start = math.asin(half / r)  # the opening of the ring, as wide as the handle
    left = [(cx - r * math.sin(a), y + r * math.cos(a)) for a in np.linspace(start, math.pi - start, 48)]
    foot = y_top - tall_mm + line / 2
    outline = [*left, (cx - half, foot), (cx + half, foot), *((2 * cx - px, py) for px, py in reversed(left))]
    # The line inside: shorter than theirs where our wider lines would leave a finger too little room at the opening.
    room = GUIDE_ROOM_MM + line
    inside = min(GUIDE_LINE * tall_mm / 2, r * math.cos(start) - math.sqrt(max(room**2 - half**2, 0.0)))
    inside = max(inside, line / 2)
    return unary_union([LineString(p).buffer(line / 2, 8) for p in (outline, [(cx, y - inside), (cx, y + inside)])])


def north_rose(cx: float, y_top: float, size_mm: float = 24.0,
               printer: PrintRules | None = None) -> tuple[BaseGeometry, BaseGeometry]:
    """A compass rose like the one on a tested tactile city model in bronze (its photo, 14 December 2026: "la
    rosa dei venti la voglio così"): a star ``size_mm`` across with 4 long points (north, east, south, west)
    and 4 shorter ones between them, each point split along its middle into a light half (the one on its left,
    seen from the middle) and a dark one. (the star, what is hollowed out of its dark halves: each with a rim on
    its outer side, one ridge wide once the top edge is rounded).
    Its points end round, as wide as the smallest raised part. ``y_top`` is the tip of the north point."""
    pr, unit, points = printer or PrintRules(), size_mm / 2, 8
    corners = []
    for i in range(points):
        long = i % 2 == 0
        middle = math.pi / 2 - 2 * math.pi * i / points
        turn = math.radians(ROSE_WAIST_DEG if long else 45.0 - ROSE_WAIST_DEG)
        for r, angle in ((1.0 if long else ROSE_SHORT, middle), (ROSE_WAIST, middle - turn)):
            corners.append((unit * r * math.cos(angle), unit * r * math.sin(angle)))
    least, rim = pr.min_raised_mm / 2, pr.min_ridge_mm + pr.edge_mm
    star = Polygon(corners).buffer(-least, 8).buffer(least, 8)
    star = affinity.scale(star, *(2 * [unit / star.bounds[3]]), origin=(0, 0))  # the rounded tips still reach size_mm
    right = unary_union([Polygon([(0.0, 0.0), corners[i], corners[i + 1]]) for i in range(0, 2 * points, 2)])
    groove = pr.min_groove_mm / 2
    dark = right.intersection(star.buffer(-rim, join_style="mitre")).buffer(-groove, 8).buffer(groove, 8)
    return tuple(affinity.translate(g, cx, y_top - unit) for g in (star, dark))


def border_layer(cls: str, geom: BaseGeometry, z0: float, top: float, pattern: Texture, cfg: Config,
                 width_mm: float = 0.0) -> Layer:
    """The raised border of a textured area: on the area, like its texture, but only
    ``generalize.border_height`` of the texture's height (a whole number of layers), so it marks
    the edge without feeling like a wall. Same name as the texture's layer: one part for both."""
    height = min(cfg.printer.whole((top - z0) * cfg.generalize.border_height), top - z0)
    band = replace(pattern, kind="lines", size_mm=width_mm) if width_mm > 0 else pattern  # a band: rounded like a ridge
    return Layer(f"{cls} texture", "texture", z0 + height, geom, z0_mm=z0, on=cls,
                 round_mm=texture_round_mm(band, height, cfg.printer))


def saddle_layer(cls: str, dots: BaseGeometry, room: BaseGeometry, pattern: Texture, z0: float, cfg: Config) -> Layer | None:
    """The saddles of a texture of dots (``Texture.saddle_mm``): a thin ridge from the middle of each dot to the next ones
    of its piece, half as high as they are (whole layers), inside ``room``. None without them."""
    if pattern.saddle_mm <= 0 or dots.is_empty:
        return None
    ridges = []
    # The middle of the circle each one was, also where the edge cut it (to no less than half: HUMP_SHARE).
    middles = shapely.get_coordinates(shapely.centroid(shapely.minimum_bounding_circle(np.array(list(polygons(dots)), dtype=object))))
    pieces = list(polygons(room))
    owner = shapely.STRtree(pieces).query(shapely.points(middles), predicate="dwithin", distance=pattern.size_mm / 2)
    for k in np.unique(owner[1]):
        mine = middles[owner[0][owner[1] == k]]
        if len(mine) < 2:
            continue
        tree = cKDTree(mine)
        pitch = float(np.median(tree.query(mine, k=2)[0][:, 1]))  # the same over a piece (pitch_wide_mm, narrow pieces)
        ridges += [LineString(mine[[a, b]]).buffer(pattern.saddle_mm / 2, cap_style="flat").intersection(pieces[k])
                   for a, b in tree.query_pairs(1.2 * pitch)]
    net = unary_union(ridges)
    if net.is_empty:
        return None
    layer_mm = cfg.printer.layer_mm
    high = math.ceil(pattern.height_mm / 2 / layer_mm - 1e-6) * layer_mm
    band = replace(pattern, kind="lines", edge="round", size_mm=pattern.saddle_mm)
    return Layer(f"{cls} texture", "texture", round(z0 + high, 6), net, z0_mm=z0, on=cls,
                 round_mm=texture_round_mm(band, high, cfg.printer), foot_mm=texture_foot(cfg, cls, z0))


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
    width = pattern.size_mm
    if printer is not None:
        least = printer.min_raised_mm if pattern.kind == "dots" else printer.nozzle_mm
        width = max(0.0, width - least)
    return round(max(0.0, min(abs(height_mm), width / 2)), 3)


def texture_foot(cfg: Config, cls: str, z0: float) -> float | None:
    """Where the sides of a class's pattern start (``Layer.foot_mm``): on the plate where the class has a
    rounded edge (``class.NAME.edge_mm``), else on the area (None)."""
    return 0.0 if cfg.classes[cls].edge_mm > 0 and z0 > 0 else None


def texture_levels(height_mm: float, pattern: Texture, cfg: Config) -> tuple[float, float, float]:
    """(area height, texture bottom, texture top) of a class with a texture, in mm above
    the plate. With ``output.heights_include_texture`` the class height is the top of the
    texture: a raised area lies one texture height lower (never below the plate). The floor of a
    recessed one is at the class height: no deeper; and the texture of flat ground (a street: height 0)
    stands on the plate. Without it the texture stands on the area."""
    h, ph = height_mm, pattern.height_mm
    if cfg.heights_include_texture and h > 0:
        ph = min(ph, h)
        area = round(h - ph, 6)
    else:
        area = h
    z0 = area if area >= 0 else -recess_depth(area, cfg.base_mm, cfg.printer.min_floor_mm)
    return area, z0, z0 + ph


def recess_depth(height_mm: float, base_mm: float, floor_mm: float) -> float:
    """How deep a recessed class is actually cut: always leaving ``floor_mm`` of plate under it (``print.min_floor_mm``)."""
    return min(-height_mm, base_mm - floor_mm)


def _floor(t: TactileModel) -> float:
    """The plate always left under a recess (``print.min_floor_mm``)."""
    return (t.printer or PrintRules()).min_floor_mm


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


def _rungs(steps: list) -> list[list]:
    """The flights of a straight stairway, each a list of its (primitive, line) in order: equal straight lines, ends in
    line. [] if any of the steps is not one of those."""
    flights: list[list] = []
    for p, ln in steps:
        a, b = np.asarray(ln.coords[0]), np.asarray(ln.coords[-1])
        long = float(np.hypot(*(b - a)))
        if long < 0.95 * ln.length or long == 0:
            return []
        u, mid = (b - a) / long, (a + b) / 2
        for flight in flights:
            u0, mid0, long0 = flight[0][2:]
            if abs(u @ u0) >= 0.97 and abs(long - long0) <= 0.25 * max(long, long0) and abs((mid - mid0) @ u0) <= 0.25 * long0:
                flight.append((p, ln, u, mid, long))
                break
        else:
            flights.append([(p, ln, u, mid, long)])
    if any(len(flight) < 2 for flight in flights):
        return []
    return [sorted(((p, ln, float((mid - flight[0][3]) @ np.array([-flight[0][2][1], flight[0][2][0]]))) for p, ln, _, mid, _ in flight),
                   key=lambda s: s[2]) + [flight[0][2]] for flight in flights]


def _spread(row: list, pitch: float) -> list:
    """The steps of one flight (``_rungs``) as they are, or fewer, evenly from the first to the last, where they are nearer than ``pitch``."""
    *steps, u = row
    at = [t for _, _, t in steps]
    if min(np.diff(at)) >= pitch:
        return [replace(p, lines=[ln]) for p, ln, _ in steps]
    normal = np.array([-u[1], u[0]])
    n = min(len(steps), int((at[-1] - at[0]) / pitch + 1e-6) + 1)
    out = []
    for t in np.linspace(at[0], at[-1], n) if n > 1 else [(at[0] + at[-1]) / 2]:
        p, ln, mine = min(steps, key=lambda s: abs(s[2] - t))
        out.append(replace(p, lines=[affinity.translate(ln, *((t - mine) * normal))]))
    return out


def _steps_apart(prims: list, scale: float, pitch_mm: float) -> list:
    """The steps of a stairway no nearer to one another than ``pitch_mm`` on the model, so each is a ridge with a gap
    beside it: where they are nearer on the map, only as many as have room. The rungs of a straight stairway are spread
    evenly from the first to the last; bent steps are kept from the outermost inwards, and only where they have room
    (steps that meet at a corner)."""
    pitch = 0.97 * pitch_mm / scale
    lines = [(p, ln) for p in prims if p.kind == "stroke" for ln in p.lines]
    out = [p for p in prims if p.kind != "stroke" or not p.lines]
    tree, left = shapely.STRtree([ln for _, ln in lines]), set(range(len(lines)))
    while left:
        stair, todo = set(), [min(left)]
        while todo:  # one stairway: lines near one another
            k = todo.pop()
            if k in stair:
                continue
            stair.add(k)
            todo += [int(j) for j in tree.query(lines[k][1], predicate="dwithin", distance=pitch) if j in left]
        left -= stair
        steps = [lines[k] for k in sorted(stair)]
        rows = _rungs(steps)
        if rows:
            for row in rows:
                out += _spread(row, pitch)
            continue
        middle = unary_union([ln for _, ln in steps]).centroid
        longest = max(ln.length for _, ln in steps)
        first = max((ln for _, ln in steps if ln.length >= 0.99 * longest), key=lambda ln: ln.centroid.distance(middle))
        kept: list = []
        for p, ln in sorted(steps, key=lambda s: shapely.distance(shapely.points(np.asarray(s[1].segmentize(pitch).coords)), first).mean()):
            free = ln.difference(unary_union(kept)) if kept else ln
            pieces = [g for g in shapely.get_parts(shapely.line_merge(free)) if g.length >= min(pitch, 0.9 * ln.length)]
            if pieces:
                out.append(replace(p, lines=pieces))
                kept += [g.buffer(pitch, cap_style="flat", join_style="mitre") for g in pieces]
    return out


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
    """Fountains (``Config.fountain``): each small ring of water on the map
    becomes a little basin, a raised rim (the symbol's class) around a hollow of the ring's own
    class (water, recessed). Nothing else is in the hollow, and point symbols give way to the rim.
    With another shape than the basin (``feel``), that symbol on the ground around, with no water."""
    sym = cfg.fountain
    tc = cfg.classes[sym]
    rims = []
    for cls, g in fountains:
        if tc.feel != "basin":
            c, r = shapely.minimum_bounding_circle(g).centroid, shapely.minimum_bounding_radius(g) + 0.1
            symbol = standard_symbol(tc.shape, c.x, c.y, tc.size_mm, tc.min_width_mm).intersection(frame)
            _ground_instead(layers, cls, c.buffer(r, 16).intersection(frame))
            for layer in layers:
                if layer.role == "object" and cfg.shape(layer.cls):
                    layer.geom = layer.geom.difference(symbol.convex_hull)
            rims.append(symbol)
            continue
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
        cuts = unary_union([notches(g, tc) for _, g in fountains if tc.feel == "basin"]).intersection(unary_union(rims))
        if not cuts.is_empty:  # across the rim, like the ribbed edge of a basin (class.NAME.notches)
            depth = min(NOTCH_LAYERS * cfg.printer.layer_mm, tc.height_mm / 2)
            layers.append(Layer(f"{sym} notches", "groove", tc.height_mm, cuts, z0_mm=round(tc.height_mm - depth, 6), on=sym))
    return [lyr for lyr in layers if not lyr.geom.is_empty]


def _ground_instead(layers: list[Layer], cls: str, area: BaseGeometry) -> None:
    """``area`` goes from the ground class ``cls`` to the ground that is most around it."""
    ground = [lyr for lyr in layers if lyr.role == "terrain" and lyr.cls != cls]
    for layer in layers:
        if layer.role == "terrain" and layer.cls == cls:
            layer.geom = layer.geom.difference(area)
    near = area.buffer(1.0)
    around = max(ground, key=lambda lyr: lyr.geom.intersection(near).area, default=None)
    if around is not None:
        free = area.difference(unary_union([lyr.geom for lyr in ground])).buffer(0.01)
        around.geom = around.geom.union(free.difference(unary_union([lyr.geom for lyr in ground if lyr is not around])))


def notches(g: BaseGeometry, tc) -> BaseGeometry:
    """The notches across the rim of a fountain drawn as ``g``: ``tc.notches`` bars ``tc.notch_mm``
    wide from its centre outwards, evenly round it (none on the north-south line)."""
    if tc.notches <= 0:
        return Polygon()
    c, r = shapely.minimum_bounding_circle(g).centroid, max(tc.size_mm / 2, shapely.minimum_bounding_radius(g))
    bar = box(0, -tc.notch_mm / 2, r + 1.0, tc.notch_mm / 2)
    return unary_union([affinity.translate(affinity.rotate(bar, 360 * (k + 0.5) / tc.notches, origin=(0, 0)), c.x, c.y)
                        for k in range(tc.notches)])


def _generalize(layers: list[Layer], cfg: Config, drawn: dict[str, BaseGeometry], way_mm: float, hedges: Hedges | None = None):
    terrain = {lyr.cls: lyr.geom for lyr in layers if lyr.role == "terrain"}
    heights = {lyr.cls: lyr.height_mm for lyr in layers}
    objects = {lyr.cls: lyr.geom for lyr in layers if lyr.role == "object"}
    terrain, objects, report = generalize(terrain, heights, objects, cfg, drawn, way_mm, hedges)
    # Generalising can leave hairline pieces; nothing that small can be printed or felt.
    out = [Layer(c, "terrain", heights[c], _drop_small(g, cfg.generalize.min_area_mm2)) for c, g in sorted(terrain.items())]
    out += [Layer(c, "object", heights[c], _drop_small(g, cfg.generalize.min_area_mm2), profile=cfg.classes[c].profile)
            for c, g in sorted(objects.items())]
    return [lyr for lyr in out if not lyr.geom.is_empty], report


def standard_symbol(shape: str, x: float, y: float, size: float, width: float) -> BaseGeometry:
    """A point symbol drawn the same way everywhere, ``size`` across (a triangle: each side); one of ``config.SHAPES``."""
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
    if shape == "square":
        return box(x - size / 2, y - size / 2, x + size / 2, y + size / 2)
    if shape == "triangle":  # equal sides, one corner up, its middle at (x, y)
        r = size / math.sqrt(3)
        return Polygon([(x + r * math.sin(2 * math.pi * k / 3), y + r * math.cos(2 * math.pi * k / 3)) for k in range(3)])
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
        if tc.feel == "steps" and not shape:
            prims = _steps_apart(prims, scale, tc.min_width_mm + cfg.printer.min_raised_mm)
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


def _bead_rows(m: MapModel, cfg: Config, rect, scale: float, frame: BaseGeometry) -> dict[str, list[LineString]]:
    """The lines on the plate of each class with ``feel = "beads"`` (hedges): ``_bead_layers`` makes them rows of domes."""
    out = {}
    for cls, prims in sorted(m.objects.items()):
        if cfg.classes[cls].feel == "beads":
            lines = [_to_model(ln, rect, scale).intersection(frame) for p in prims if p.kind == "stroke" for ln in p.lines]
            out[cls] = [g for ln in lines for g in shapely.get_parts(ln) if g.geom_type in ("LineString", "LinearRing") and g.length > 0]
    return {cls: lines for cls, lines in out.items() if lines}


def _hedges(rows: dict[str, list[LineString]], drawn: dict[str, BaseGeometry], cfg: Config) -> Hedges | None:
    """The rows that nobody walks through (``drawn``: these classes, as wide as on the map)."""
    mine = [cls for cls in rows if cls in drawn]
    wide = [ln.buffer(cfg.classes[cls].size_mm / 2, cap_style="flat") for cls in mine for ln in rows[cls]]
    return Hedges(unary_union([drawn[cls] for cls in mine]), unary_union(wide), max(cfg.classes[cls].size_mm for cls in mine)) if mine else None


ASIDE_STEP_MM = 0.1  # a row that steps aside from a way is worked out at points this far apart
ASIDE_TIGHT = 0.8  # between two ways with little room the domes reach into them: only this share of half a dome keeps out


def _step_aside(row: BaseGeometry, ways: list[Way], half: float) -> list[BaseGeometry]:
    """``row`` (a line, or the point of a single dome), its domes ``half`` wide on each side of it, beside the ``ways`` that it was
    in: where it was the nearest to them, on its own side. In pieces, if the ways part two of its points. Where there is no room
    for it, it stays where the map has it."""
    ways = [w for w in ways if row.distance(w.line) < w.half_mm + half]
    if not ways:
        return [row]
    xy, middles = shapely.get_coordinates(shapely.segmentize(row, ASIDE_STEP_MM)), shapely.multilinestrings([w.line for w in ways])
    was = xy.copy()
    left = np.ones(len(xy), dtype=bool)
    for share in (1.0, ASIDE_TIGHT):
        taken = shapely.union_all([w.line.buffer(w.half_mm + share * half, 16) for w in ways])
        left &= shapely.contains_xy(taken, was)
        if not left.any():
            break
        to = shapely.get_coordinates(shapely.shortest_line(taken.boundary, shapely.points(was[left])))[::2]
        steps = shapely.linestrings(np.stack([was[left], to], axis=1))
        fits = (shapely.length(steps) <= max(w.half_mm for w in ways) + half) & ~shapely.intersects(steps, middles)
        at = np.flatnonzero(left)[fits]
        xy[at] = to[fits]
        left[at] = False
    apart = np.flatnonzero(np.hypot(*np.diff(xy, axis=0).T) > 10 * ASIDE_STEP_MM) + 1
    pieces = [p[np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-6]] for p in np.split(xy, apart)]
    return [LineString(p) if len(p) > 1 else Point(p[0]) for p in pieces]


def _bead_layers(rows: dict[str, list[LineString]], cfg: Config, stand: list[BaseGeometry], ways: list[Way],
                 least: float) -> list[Layer]:
    """The ``rows`` of a class with ``feel = "beads"`` (hedges): small domes ``size_mm`` across, one every ``pitch_mm`` along the
    line, so that they touch: "grainy" under the finger where a wall is smooth. Each dome is a standard symbol: the row is not
    generalised. It ends where the line ends on the map, unless something that stands (another row, ``stand``) is nearer than a
    way through (``least``): until 31 December 2026 there was a dome on each tip, half of it past the end of the hedge, and a way
    between two hedges was 1.6 mm narrower than on the map. Beside one of the ``ways`` the row steps aside, as a wall does. Not
    the rows of what can be walked through."""
    out, lines = [], [ln for lines in rows.values() for ln in lines]
    near = shapely.STRtree([*lines, *stand])
    for cls, mine in rows.items():
        tc = cfg.classes[cls]
        half, pts, blocks = tc.size_mm / 2, [], cls in BLOCKS
        for ln in mine:
            tips = [half if blocks and least > 0 and not ln.is_closed and len(near.query(Point(tip), "dwithin", least)) < 2 else 0.0
                    for tip in (ln.coords[0], ln.coords[-1])]  # one is the row itself
            length = ln.length - sum(tips)
            row = substring(ln, tips[0], tips[0] + length) if length > 0 else ln.interpolate(0.5, normalized=True)
            for part in _step_aside(row, ways if blocks else [], half):
                n = max(1, round(part.length / tc.pitch_mm))
                pts += [part.interpolate(k * part.length / n).coords[0] for k in range(n + 1)] if part.length > 0 else [part.coords[0]]
        if pts:
            geom = unary_union([Point(x, y).buffer(half, 16) for x, y in pts])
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
    it would feel like one of them. Only of the class the forest is in the legend (``legend_as``): a fountain
    shown by a dome stays."""
    if cfg.generalize.trees_in_forest:
        return layers
    wood = [lyr for lyr in layers if lyr.role == "terrain" and lyr.cls in cfg.classes and cfg.classes[lyr.cls].domes_mm > 0]
    trees = {cfg.classes[lyr.cls].legend_as or "tree" for lyr in wood}
    forest = unary_union([lyr.geom for lyr in wood])
    if forest.is_empty:
        return layers
    for lyr in layers:
        tc = cfg.classes.get(lyr.cls)
        if lyr.cls in trees and lyr.role == "object" and cfg.shape(lyr.cls) == "dot" and tc.profile == "dome":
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
                 keep_clear: BaseGeometry | None = None, gap_mm: float = 0.0) -> tuple[BaseGeometry, TextureUse]:
    """The groove of a ``maze`` texture on one class (buildings): cut into its top, clear of
    ``keep_clear``, at least the smallest raised part ([print]), or ``gap_mm`` (``class.NAME.texture_gap_mm``),
    from its edge. The pieces with no room for it stay smooth."""
    room = area if keep_clear is None or keep_clear.is_empty else area.difference(keep_clear)
    groove = maze_geometry(room, pattern, origin, max(cfg.printer.min_raised_mm, gap_mm))
    pieces = list(polygons(area))
    has = [not groove.is_empty and p.intersects(groove) for p in pieces]
    smooth = [p for p, h in zip(pieces, has) if not h]
    use = TextureUse(pattern, pieces=len(pieces), normal=sum(has), smooth=len(smooth),
                     smooth_area_mm2=round(sum(p.area for p in smooth), 1), smooth_where=_where(smooth))
    return groove, use


def round_edges(layers: list[Layer], cfg: Config) -> None:
    """The top edge of what stands up with straight sides, rounded by ``[print] edge_layers``
    layers (a class with ``edge_mm`` by that much, and it only): buildings and other smooth ground, walls and the other objects, the signs in the
    margins ("gli spigoli ad esempio degli edifici sono troppo acuminati", 5 December 2026). A
    line keeps a flat top at least a nozzle wide. Ground with a pattern on it is left as it is:
    its edge is under the pattern, and blended ground must not open a groove where it meets."""
    pr = cfg.printer
    for lyr in layers:
        if lyr.height_mm <= 0 or lyr.profile != "flat" or (pr.edge_mm <= 0 and lyr.role != "terrain"):
            continue
        width = 0.0
        if lyr.role == "terrain":
            pattern, tc = cfg.texture(lyr.cls), cfg.classes.get(lyr.cls)
            if tc is not None and tc.edge_mm > 0:  # soft, what grows (thickets: "cespugli smussati", 14 December 2026)
                lyr.round_mm = round(min(tc.edge_mm, lyr.height_mm), 4)
                continue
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


def _grid_points(inner: BaseGeometry, p: float, ox: float = 0.0, oy: float = 0.0) -> np.ndarray:
    minx, miny, maxx, maxy = inner.bounds
    xs = np.arange(math.floor((minx - ox) / p) * p + p / 2 + ox, maxx + p, p)
    ys = np.arange(math.floor((miny - oy) / p) * p + p / 2 + oy, maxy + p, p)
    gx, gy = np.meshgrid(xs, ys)
    inside = shapely.contains_xy(inner, gx.ravel(), gy.ravel())
    return np.column_stack([gx.ravel()[inside], gy.ravel()[inside]])


def _elements(tex: Texture, pts) -> BaseGeometry:
    """Dots of ``tex`` centred on ``pts``."""
    return unary_union([Point(x, y).buffer(tex.size_mm / 2, 4) for x, y in pts])


POINT_PATTERNS = ("dots",)  # patterns made of separate elements on a grid


def _reach(tex: Texture) -> float:
    """How far an element of the pattern reaches from its centre."""
    return tex.size_mm / 2


def texture_border(area: BaseGeometry, width_mm: float, edge: BaseGeometry | None = None) -> BaseGeometry:
    """The raised border of a textured area (``class.NAME.border_mm``): a band along the
    inside of its edge. The edge of the area stays where it is. ``edge`` is the map: where it
    cuts the area there is no border, which would feel like a frame around the map."""
    if width_mm <= 0:
        return Polygon()
    return area.difference(_inside(_past_the_map(area, width_mm, edge), width_mm))


def _past_the_map(area: BaseGeometry, reach_mm: float, edge: BaseGeometry | None) -> BaseGeometry:
    """``area`` as if it went on outside the map (``edge``), for what is measured up to ``reach_mm`` from its edge."""
    if edge is None:
        return area
    beyond = edge.buffer(3 * reach_mm, join_style="mitre").difference(edge)
    return unary_union([area, area.buffer(2 * reach_mm, 4).intersection(beyond).buffer(1e-6)])


def _inside(area: BaseGeometry, by_mm: float) -> BaseGeometry:
    return area.buffer(-by_mm, join_style="mitre", mitre_limit=1.5)  # no spikes at sharp notches


def _opened(area: BaseGeometry, r: float) -> BaseGeometry:
    """What of ``area`` a disc of radius ``r`` covers without leaving it: no tails or strips narrower than it."""
    return area.buffer(-r, 8).buffer(r, 8)


NET_CELLS = 3  # cells of a pattern that a finger takes for a surface: with less, one cross or two, it is a sign of its own


@dataclass(frozen=True)
class FreeSpace:
    """The space a pattern leaves along the edge of its area (``class.NAME.texture_gap_mm``), after the raised border
    if there is one, and along the ``walls`` on the area, which a finger takes for its edge ("un minimo di padding tra
    le strisce e il bordo", blind readers, 6 December 2026). None where the map (``edge``) cuts the area."""

    mm: float
    close_mm: float  # the pattern's distance on narrow pieces (texture.NAME.pitch_mm)
    border_mm: float = 0.0
    edge: BaseGeometry | None = None
    walls: BaseGeometry | None = None

    def rooms(self, piece: BaseGeometry, pitch_mm: float) -> list[tuple[BaseGeometry, float]]:
        """Where the pattern can be in ``piece``, each part with its distance: ``pitch_mm``, and ``close_mm`` in the
        strips and tails too narrow for that and the space on both sides. The pattern comes first: where not even that
        fits, or with less than ``NET_CELLS`` of it (a cross on its own is the sign of an object), the space is half as
        wide; smaller still, there is none."""
        b, r = self.border_mm, self.close_mm / 2
        ground = piece if self.walls is None else piece.difference(self.walls)
        whole = _past_the_map(ground, b + self.mm, self.edge)

        def fits(space: float, pitch: float) -> BaseGeometry:  # with the space round it
            g = _opened(_inside(whole, b + space).intersection(piece), pitch / 2)
            return (g if space == 0 else _drop_small(g, NET_CELLS * pitch**2)).buffer(b + space, 8)

        wide, strips = fits(self.mm, pitch_mm), []
        for space in (self.mm, self.mm / 2, 0.0):
            here = fits(space, self.close_mm)
            narrow = _opened(here.difference(wide), 0.9 * r)  # not the tips of the corners
            strips.append(narrow.intersection(_inside(whole, b + space)))
            wide = here
        close = unary_union(strips).intersection(piece)
        return [(_inside(whole, b + self.mm).intersection(piece).difference(close), pitch_mm), (close, self.close_mm)]

    def bare(self, piece: BaseGeometry, tex: BaseGeometry, pitch_mm: float) -> BaseGeometry:
        """What of ``piece`` its pattern ``tex`` leaves bare: the tails narrower than the pattern at its closest, up to
        the space from it, and what is farther than the space and a step (``pitch_mm``). Not a corner: nothing smaller
        than a cell."""
        ground, far = piece if self.walls is None else piece.difference(self.walls), self.mm + pitch_mm
        # The net without its cells: they are nearer than ``far`` to a ridge, and there are thousands of them.
        net = unary_union([Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area > math.pi * far**2])
                           for p in polygons(tex.intersection(piece))])
        tails = ground.difference(unary_union([_opened(ground, self.close_mm / 2), net.buffer(self.mm, 4)]))
        return unary_union([_drop_small(g, self.close_mm**2) for g in (tails, ground.difference(net.buffer(far, 4)))])


def no_stubs(tex: BaseGeometry, pattern: Texture) -> BaseGeometry:
    """Ridges in a free space, without the bits shorter than two steps of the pattern: alone there, each is a sign."""
    return tex if pattern.kind in POINT_PATTERNS else _drop_small(tex, 2 * pattern.size_mm * pattern.pitch_mm)


def _element_array(tex: Texture, pts: np.ndarray) -> np.ndarray:
    """Dots of ``tex`` centred on ``pts``, one geometry each."""
    return shapely.buffer(shapely.points(pts), tex.size_mm / 2, quad_segs=4)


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


HUMP_SHARE = 0.5  # a hump the edge cuts to less than this share of itself is left out: a thin crescent is a point
CUT_COST = 0.3  # how much less a cut hump is worth than a whole one, when a piece chooses where its humps stand


def own_grid(piece: BaseGeometry, tex: Texture, cfg: Config) -> BaseGeometry:
    """The humps of a net (``Texture.saddle_mm``) on one piece, up to its edge: in rows along the piece's longest side,
    moved to where they cover it best. On the map's own grid a thicket in a strip had them all on one side, and the
    other side was smooth (Navile, 14 December 2026)."""
    if piece.is_empty:
        return piece
    sides = np.diff(np.asarray(shapely.oriented_envelope(piece).exterior.coords), axis=0)
    along = sides[np.argmax(np.hypot(*sides.T))]
    angle = math.degrees(math.atan2(along[1], along[0]))
    c = piece.centroid
    turned = affinity.rotate(piece, -angle, origin=c)
    best, most = Polygon(), 0.0
    step = tex.pitch_mm / FIT_SHIFTS
    for i in range(FIT_SHIFTS):
        for j in range(FIT_SHIFTS):
            g = _to_edge(turned, tex, (c.x + j * step, c.y + i * step), cfg.generalize.texture_margin_mm, None,
                         cfg.printer.least(tex.kind), max(cfg.generalize.cut_dot_share, HUMP_SHARE))
            areas = shapely.area(shapely.get_parts(g))
            worth = float(areas.sum() - CUT_COST * areas[areas < 0.97 * areas.max()].sum()) if len(areas) else 0.0
            if worth > most + 1e-6:
                best, most = g, worth
    return affinity.rotate(best, angle, origin=c)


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


def _width(piece: BaseGeometry) -> float:
    """How wide a piece is where it is widest: the largest circle that fits in it, across."""
    return 2 * float(shapely.maximum_inscribed_circle(piece, tolerance=0.2).length)


SMOOTH_EXAMPLES = 5  # smooth pieces whose place is listed (the largest)


def smooth_use(pattern: Texture, area: BaseGeometry) -> TextureUse:
    """A class with no pattern on any of its pieces."""
    pieces = list(polygons(area))
    return TextureUse(pattern, pieces=len(pieces), smooth=len(pieces), smooth_area_mm2=round(area.area, 1),
                      smooth_where=_where(pieces))


def _where(pieces: list) -> list[list[float]]:
    biggest = sorted(pieces, key=lambda p: -p.area)[:SMOOTH_EXAMPLES]
    return [[round(p.centroid.x, 1), round(p.centroid.y, 1)] for p in biggest]


def place_texture(area: BaseGeometry, pattern: Texture, cfg: Config, origin: tuple[float, float] = (0.0, 0.0),
                  border_mm: float = 0.0, keep_clear: BaseGeometry | None = None,
                  rim: BaseGeometry | None = None, blend_with: BaseGeometry | None = None,
                  free: FreeSpace | None = None) -> tuple[BaseGeometry, BaseGeometry, TextureUse]:
    """The texture of one class, piece by piece: the pattern on the map's grid; on pieces
    it misses, a fitted pattern (``generalize.narrow_texture = "smaller"``). Returns the
    pattern, the pieces left smooth, and what was done (``TextureUse``). Inside a raised
    border the pattern keeps ``generalize.border_gap_mm`` clear of it: of ``rim``, the border
    itself, where it is not all round the area (meadow and wood, one frame round both).
    No pattern on ``keep_clear``. ``blend_with``: the ground this class blends with (itself
    included), across which the pattern runs on (``generalize.texture_to_edge``). ``free``: the
    space left along the edge."""
    inset = border_mm + cfg.generalize.border_gap_mm if border_mm > 0 else 0.0
    off_rim = None if rim is None else rim.buffer(cfg.generalize.border_gap_mm, join_style="mitre")

    def room(g: BaseGeometry, off_edge: bool = False) -> BaseGeometry:  # off_edge: the border is out of it already
        g = g.difference(off_rim) if off_rim is not None else g.buffer(-inset) if inset and not off_edge else g
        return g if keep_clear is None or keep_clear.is_empty else g.difference(keep_clear)

    pieces = list(polygons(area))
    use = TextureUse(pattern, pieces=len(pieces), border_mm=border_mm)
    gen = cfg.generalize
    clip = room(blend_with) if blend_with is not None and gen.texture_to_edge and free is None else None
    # Each piece with the distance for its width (texture.NAME.pitch_wide_mm); ground that blends has one grid.
    own = [pattern.on(_width(p)) if clip is None and pattern.pitch_wide_mm > pattern.pitch_mm else pattern for p in pieces]
    parts = [[(p, mine.pitch_mm)] if free is None else free.rooms(p, mine.pitch_mm) for p, mine in zip(pieces, own)]
    inside = [p if free is None else unary_union([g for g, _ in mine]) for p, mine in zip(pieces, parts)]
    groups: dict[float, list] = defaultdict(list)
    for g, pitch in (part for mine in parts for part in mine):
        groups[pitch].append(g)
    tex = unary_union([own_grid(room(g, free is not None), mine, cfg) for g, mine in zip(inside, own)]) if pattern.saddle_mm > 0 else unary_union([
        texture_geometry(room(area) if free is None and len(groups) == 1 else room(unary_union(gs), free is not None), replace(pattern, pitch_mm=pitch), origin,
                         gen.texture_margin_mm, to_edge=gen.texture_to_edge, clip=clip, min_mm=cfg.printer.least(pattern.kind),
                         min_share=gen.cut_dot_share if free is None else 1.0) for pitch, gs in groups.items()])  # whole dots, off the edge
    if free is not None:
        tex = no_stubs(tex, pattern)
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
    if pattern.pitch_wide_mm > pattern.pitch_mm:
        for p, mine, h in zip(pieces, own, has):
            if h:
                use.pitches[mine.pitch_mm] = round(use.pitches.get(mine.pitch_mm, 0.0) + p.area, 1)
    narrow = []
    if cfg.generalize.fill_narrow_parts and not tex.is_empty:
        # Where a disc as wide as the pitch does not fit (a tail, a strip, a corner) no ridge
        # or dot lands: smooth, at the height the smooth pieces get, not a hole at the floor.
        for piece, mine in ((p, m) for p, m, h in zip(pieces, own, has) if h):
            inner = room(piece)
            part = inner.difference(_opened(inner, mine.pitch_mm / 2)) if free is None else free.bare(inner, tex, mine.pitch_mm)
            if part.area > 1e-3:
                narrow.append(part)
    extra, smooth = [], []
    for piece, mine in ((p, g) for p, g, h in zip(pieces, inside, has) if not h):
        g, s = (fit_texture(room(mine, free is not None), pattern, cfg, origin) if cfg.generalize.narrow_texture == "smaller"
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


def specks(t: TactileModel) -> int:
    """How many pieces of the model's areas are smaller than ``MIN_PRINT_AREA_MM2``: left out of the STL
    (``_cross_section``), far below what the nozzle lays or a finger feels (build_notes.txt counts them)."""
    return sum(1 for layer in t.layers for p in polygons(layer.geom) if 0 < p.area < MIN_PRINT_AREA_MM2)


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
    """One Braille dot standing on height ``z``: a dome, cut flat with the printer ("la cupola attuale
    tagliata"). It fuses with the plate under it."""
    return dome(x, y, z, spec.dot_diameter_mm / 2, spec.dot_height_mm, printer)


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
        beads = Manifold.batch_boolean([dome(x, y, z0, size_mm / 2, z1 - z0, printer) for x, y in points], OpType.Add)
        return beads ^ cs.extrude(z1 - z0 + 0.1).translate((0, 0, z0 - 0.05))  # cut at the plate's edge, as the map is
    if profile != "dome":
        return texture_solid(cs, z0, z1, round_mm, round_step_mm) if round_mm > 0 else prism
    bumps = []
    for piece in polygons(geom):
        c = shapely.minimum_bounding_circle(piece).centroid
        bumps.append(dome(c.x, c.y, z0, shapely.minimum_bounding_radius(piece), z1 - z0, printer))
    return Manifold.batch_boolean(bumps, OpType.Add) ^ prism if bumps else prism


# Coarser and coarser definitions, while the model has more triangles than output.max_triangles:
# (height of each step of a rounded edge, times how near the smooth relief is followed, how far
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
        coarse = t if times == 1 or t.surface is None else replace(t, surface=replace(
            t.surface, mesh_mm=t.surface.mesh_mm * times, accuracy_mm=t.surface.accuracy_mm * times))
        last = level == len(DEFINITIONS) - 1
        flat = flat_solid(coarse, step, simplify)
        if (coarse.surface is not None and max_triangles and not last
                and flat.simplify(MERGE_MM).num_tri() > max_triangles * files):
            # Smooth slopes only add triangles, so this definition cannot fit; and draping a model this large can need
            # more memory than the computer has (the whole Giardini Margherita, 6 December 2026: 22 million triangles).
            continue
        solid, moved = printable_mesh(on_the_ground(flat, coarse))
        n = measure(solid) if measure else solid.num_tri()
        if not max_triangles or n <= max_triangles or last:
            return solid, {"level": level, "round_step_mm": step, "relief_mesh_mm": coarse.surface.mesh_mm if coarse.surface else None,
                           "pattern_outline_mm": simplify, "triangles": n, "max_triangles": max_triangles,
                           "repair_failed": moved < 0}
    raise AssertionError("unreachable")


SPLIT_LEAST_MM = 20.0  # output.split_over_max: no file holds less of the plate than this, along its longer side


def split_within(solid: Manifold, most: int, count: Callable[[Manifold], int] = Manifold.num_tri) -> list[Manifold]:
    """The solid cut in as many pieces as it takes for each to have at most ``most`` triangles (``count``), each closed:
    the one with most is cut in two across its longer side, until all fit (or are ``SPLIT_LEAST_MM`` long). From the
    left, and from the bottom up."""
    done, todo = [], [solid]
    while todo:
        one = todo.pop()
        x0, y0, _, x1, y1, _ = one.bounding_box()
        wide, deep = x1 - x0, y1 - y0
        if count(one) <= most or max(wide, deep) < 2 * SPLIT_LEAST_MM:
            done.append(one)
            continue
        normal, middle = ((1.0, 0.0, 0.0), (x0 + x1) / 2) if wide >= deep else ((0.0, 1.0, 0.0), (y0 + y1) / 2)
        todo += [p for p in one.split_by_plane(normal, middle) if not p.is_empty()]
    return sorted(done, key=lambda p: tuple(round(v, 1) for v in p.bounding_box()[:2]))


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
            foot = layer.z0_mm if layer.foot_mm is None else layer.foot_mm
            on_top.append(texture_solid(cs, t.base_mm + foot - overlap, t.base_mm + layer.height_mm, layer.round_mm,
                                        round_step_mm, layer.size_mm if layer.profile == "dome" else 0.0))
        elif layer.height_mm > 0 and layer.profile in ("dome", "beads"):
            raised.append(object_solid(layer.geom, t.base_mm - 0.01, t.base_mm + layer.height_mm, layer.profile,
                                       points=layer.points, size_mm=layer.size_mm, printer=t.printer))
        elif layer.height_mm > 0 and layer.round_mm > 0:
            raised.append(texture_solid(cs, t.base_mm - 0.01, t.base_mm + layer.height_mm, layer.round_mm, round_step_mm))
        elif layer.height_mm > 0:
            raised.append(cs.extrude(layer.height_mm).translate((0, 0, t.base_mm)))
        elif layer.height_mm < 0:  # a recess (water), a sign cut into the plate (the compass rose)
            depth = recess_depth(layer.height_mm, t.base_mm, _floor(t))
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
    """The flat solid following the ground: draped on the smooth slopes (none: as it is)."""
    solid = drape(solid, t.surface) if t.surface is not None else solid
    return _bodies(solid, MIN_PRINT_AREA_MM2 * 0.1)  # one plate with everything on it


def _bodies(solid: Manifold, least_mm3: float = 1e-4) -> Manifold:
    """The solid without its specks: bodies with no real volume, left over by a cut or a union (three in the
    Giardini Margherita of 14 December 2026; a slicer finds them as errors)."""
    parts = solid.decompose()
    kept = [p for p in parts if p.volume() > least_mm3]
    return solid if len(kept) == len(parts) else Manifold.compose(kept)


def drape(solid: Manifold, surface: Surface) -> Manifold:
    """Smooth slopes: everything above ``LIFT_CUT_MM`` on the map moves up by the height of
    the ground under it, so the ground and all that stands on it follow the surface. The
    bottom of the plate stays flat and the sides stretch, which fills the gap under the map.
    The map's part of the model is first split into smaller triangles where the ground bends, and
    only there (``follow_ground``), so a flat top can bend; it reaches ``DRAPE_OVERLAP_MM`` past the
    map's edge, so it overlaps the rest of the model instead of only touching it."""
    if solid.is_empty():
        return solid
    inner, grown = (_cross_section(a) for a in (surface.area, surface.area.buffer(DRAPE_OVERLAP_MM, join_style="mitre")))
    if inner.is_empty():
        return solid
    column = solid ^ grown.extrude(2000.0).translate((0, 0, -1000.0))
    outside = solid - inner.extrude(2000.0).translate((0, 0, -1000.0))
    pieces = [p for p in (follow_ground(column, surface), outside) if not p.is_empty()]
    return Manifold.batch_boolean(pieces, OpType.Add) if pieces else Manifold()


LIFT_FROM_MM = LIFT_CUT_MM + 0.1  # slopes: the sides of the plate are cut here, above the part that does not move
DRAPE_ROUNDS = 14  # a triangle side is halved at most this many times


def follow_ground(solid: Manifold, surface: Surface) -> Manifold:
    """``solid`` (all of it on the map) lifted by the ground under it. Every triangle side is halved
    until, lifted, it is within ``surface.accuracy_mm`` of the ground, or ``surface.mesh_mm`` long: small
    triangles where the ground bends, large ones where it is flat or rises evenly. A side belongs to
    two triangles and is halved in both, so the solid stays closed. (Until 14 December 2026 every
    triangle was as small as the smallest: a large plate had to be made coarse to fit in its file.)"""
    if solid.is_empty():
        return solid
    m = solid.to_mesh64()
    pos = np.asarray(m.vert_properties)[:, :3].astype(np.float64)
    tri = np.asarray(m.tri_verts, dtype=np.int64)
    # First a cut all round the sides, between what stays on the table and what moves up.
    below = pos[:, 2] < LIFT_FROM_MM
    sides = _sides(tri)
    cut = _pairs(sides[below[sides[:, 0]] != below[sides[:, 1]]], len(pos))
    if len(cut):
        a, b = pos[cut[:, 0]], pos[cut[:, 1]]
        at = a + (b - a) * ((LIFT_FROM_MM - a[:, 2]) / (b[:, 2] - a[:, 2]))[:, None]
        at[:, 2] = LIFT_FROM_MM
        pos, tri, _ = _split_sides(pos, tri, cut, at)
    new = np.ones(len(tri), dtype=bool)  # triangles not looked at yet
    for _ in range(DRAPE_ROUNDS):
        lifted = pos[:, 2] >= LIFT_FROM_MM - 1e-9
        bent = _bent_sides(pos, tri[new & lifted[tri].any(axis=1)], surface)  # (the underside is split only with the sides)
        if not len(bent):
            break
        pos, tri, new = _split_sides(pos, tri, bent, (pos[bent[:, 0]] + pos[bent[:, 1]]) / 2)
    up = pos[:, 2] >= LIFT_FROM_MM - 1e-9
    pos[up, 2] += surface.at(pos[up, 0], pos[up, 1])
    pos[np.abs(pos[:, 2]) < 1e-9, 2] = 0.0  # the bottom stays exactly flat
    return Manifold(Mesh64(vert_properties=pos, tri_verts=tri.astype(np.uint64)))


def _sides(tri: np.ndarray) -> np.ndarray:
    """The three sides of each triangle (0-1, 1-2, 2-0), each with its lower vertex first: 3 n x 2."""
    ends = tri[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    return np.column_stack([ends.min(axis=1), ends.max(axis=1)])


def _pairs(sides: np.ndarray, n: int) -> np.ndarray:
    """Each side once, in order (``n``: how many vertices there are)."""
    key = np.unique(sides[:, 0] * n + sides[:, 1])
    return np.column_stack([key // n, key % n])


def _bent_sides(pos: np.ndarray, tri: np.ndarray, surface: Surface) -> np.ndarray:
    """The sides (vertex pairs) to halve: those the ground leaves by more than ``accuracy_mm``, and
    the longest side of a triangle the ground leaves on another side or inside, so the pieces do not
    get thinner and thinner; none shorter than ``mesh_mm``."""
    none = np.zeros((0, 2), dtype=np.int64)
    if not len(tri):
        return none
    xy = pos[:, :2]
    corner = xy[tri]
    near = surface.bends(corner.min(axis=1), corner.max(axis=1))  # elsewhere the ground is flat: nothing to do
    tri, corner = tri[near], corner[near]
    if not len(tri):
        return none
    n, own = len(pos), _sides(tri)
    sides = _pairs(own, n)
    sides = sides[_leaves_ground(xy[sides[:, 0]], xy[sides[:, 1]], surface)]
    split = np.isin(own[:, 0] * n + own[:, 1], sides[:, 0] * n + sides[:, 1]).reshape(-1, 3).any(axis=1)
    length = np.linalg.norm(corner[:, [1, 2, 0]] - corner, axis=2)
    k, rows = length.argmax(axis=1), np.arange(len(tri))
    i, j = tri[rows, k], tri[rows, (k + 1) % 3]
    a, b, apex = xy[i], xy[j], xy[tri[rows, (k + 2) % 3]]
    twice_area = np.abs((b[:, 0] - a[:, 0]) * (apex[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (apex[:, 0] - a[:, 0]))
    # Inside: from the corner to the middle of the longest side (a thin triangle is as good as its sides).
    wide = np.nonzero(~split & (twice_area > 2 * surface.mesh_mm * length[rows, k]))[0]
    if len(wide):
        middle = (surface.at(*a[wide].T) + surface.at(*b[wide].T)) / 2
        split[wide[_leaves_ground(apex[wide], (a[wide] + b[wide]) / 2, surface, end=middle)]] = True
    split &= length[rows, k] > surface.mesh_mm
    longest = np.column_stack([np.minimum(i, j), np.maximum(i, j)])[split]
    return _pairs(np.concatenate([sides, longest]), n)


def _leaves_ground(a: np.ndarray, b: np.ndarray, surface: Surface, end: np.ndarray | None = None) -> np.ndarray:
    """Which of the straight lines from ``a`` to ``b`` (n x 2, on the plate), lifted at their ends, are
    somewhere more than ``accuracy_mm`` from the ground and longer than ``mesh_mm``. ``end``: the height
    at ``b``, where it is not the ground's."""
    length = np.linalg.norm(b - a, axis=1)
    out = np.zeros(len(a), dtype=bool)
    za = surface.at(*a.T) if len(a) else np.zeros(0)
    zb = end if end is not None else surface.at(*b.T) if len(b) else np.zeros(0)
    samples = np.clip(2 ** np.ceil(np.log2(np.maximum(length / (2 * surface.cell), 1.0))), 2, 64).astype(int)
    for n in np.unique(samples):
        i = np.nonzero((samples == n) & (length > surface.mesh_mm))[0]
        if not len(i):
            continue
        worst = np.zeros(len(i))
        for k in range(1, n):
            f = k / n
            p = a[i] + (b[i] - a[i]) * f
            np.maximum(worst, np.abs(surface.at(p[:, 0], p[:, 1]) - (za[i] + (zb[i] - za[i]) * f)), out=worst)
        out[i] = worst > surface.accuracy_mm
    return out


def _split_sides(pos: np.ndarray, tri: np.ndarray, pairs: np.ndarray, points: np.ndarray):
    """The mesh with a new vertex, ``points``, on each side of ``pairs`` (``_pairs``): a triangle becomes
    2, 3 or 4 by how many of its sides have one. (vertices, triangles, which triangles are new)."""
    if not len(pairs):
        return pos, tri, np.zeros(len(tri), dtype=bool)
    n = len(pos)
    keys, sides = pairs[:, 0] * n + pairs[:, 1], _sides(tri)
    key = sides[:, 0] * n + sides[:, 1]
    found = np.minimum(np.searchsorted(keys, key), len(keys) - 1)
    mid = np.where(keys[found] == key, n + found, -1).reshape(-1, 3)  # the new vertex of each side, or -1
    pos = np.concatenate([pos, points])
    count = (mid >= 0).sum(axis=1)
    out = [tri[count == 0]]
    kept = len(out[0])
    rows = np.nonzero(count == 1)[0]
    if len(rows):  # the side with the point turned to be the first
        k = (mid[rows] >= 0).argmax(axis=1)
        a, b, c = (tri[rows, (k + j) % 3] for j in range(3))
        p = mid[rows, k]
        out += [np.column_stack([a, p, c]), np.column_stack([p, b, c])]
    rows = np.nonzero(count == 2)[0]
    if len(rows):  # the side without a point turned to be the last, c-a: a point on a-b and one on b-c
        k = ((mid[rows] < 0).argmax(axis=1) + 1) % 3
        a, b, c = (tri[rows, (k + j) % 3] for j in range(3))
        p, q = mid[rows, k], mid[rows, (k + 1) % 3]
        out.append(np.column_stack([p, b, q]))
        one = np.linalg.norm(pos[a] - pos[q], axis=1) <= np.linalg.norm(pos[p] - pos[c], axis=1)  # the shorter diagonal
        out += [np.column_stack([a, p, q])[one], np.column_stack([a, q, c])[one],
                np.column_stack([a, p, c])[~one], np.column_stack([p, q, c])[~one]]
    rows = np.nonzero(count == 3)[0]
    if len(rows):
        (a, b, c), (p, q, r) = tri[rows].T, mid[rows].T
        out += [np.column_stack([a, p, r]), np.column_stack([p, b, q]), np.column_stack([r, q, c]), np.column_stack([p, q, r])]
    split = np.concatenate(out)
    return pos, split, np.arange(len(split)) >= kept


def recess_floors(t: TactileModel) -> list[tuple[BaseGeometry, float]]:
    """Each recessed area with the height of its floor above the table."""
    return [(lyr.geom, t.base_mm - recess_depth(lyr.height_mm, t.base_mm, _floor(t))) for lyr in t.layers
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
    vertices were moved or merged, without specks (``_bodies``). If a rebuild fails, the solid as it was, and -1."""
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
            return _bodies(s), moved
        moved += n
        rebuilt = Manifold(Mesh(vert_properties=pos.astype(np.float32), tri_verts=tri.astype(np.uint32)))
        if not str(rebuilt.status()).endswith("NoError") or rebuilt.is_empty():
            return solid, -1  # the repair failed: the solid as it was (write_stl says so, build_notes.txt too)
        s = rebuilt.simplify(MERGE_MM)
    return _bodies(s), moved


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
        "separated_vertices": max(separated, 0),
        "repair_failed": separated < 0,  # printable_mesh could not make it closed: it is written as it was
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
