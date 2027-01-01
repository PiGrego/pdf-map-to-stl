"""Step 2: configuration and settings.

A **config file** (``config/default.toml``) holds everything map-specific: the symbol
rules (how to recognise a PDF paint operation) and the tactile classes (what each
recognised class becomes in 3D), plus every setting with its default.

**Settings files** change some of those values without copying the whole config: a
profile (``config/profiles/<name>.toml``, e.g. ``no_textures``), the ``settings.toml``
saved from the tuner, or ``settings_used.toml`` from an earlier build.
``--set section.key=value`` changes a single value. They are applied in that order,
each overriding the one before::

    config file  <-  settings files (in order)  <-  --set values

Every key is checked: a misspelt setting is an error, not silently ignored. Each build
writes ``settings_used.toml`` (``settings_dict``), the complete list of values it used;
pass it back with ``--settings`` to build the same model again.
"""

from __future__ import annotations

import math
import re
import statistics
import tomllib
from dataclasses import asdict, dataclass, field, fields, replace
from functools import cache
from pathlib import Path

from shapely.geometry import LineString, Point

from . import i18n
from .braille import BrailleSpec
from .letters import LEGEND_FIRST, LetterSpec
from .letters import SHOW as LETTERS_SHOW
from .scene import PT_TO_MM, Primitive

DOT_TOLERANCE = 0.15
SCALE_KEEP = 0.1  # an estimated size scale within 10 % of 1 is noise: the rules' own tolerances cover it
# A normal install (pip install ., a wheel) has its copy of config/ inside the package (pyproject.toml:
# pdf_map_to_stl.defaults); else config/ at the top of the repository, where it is edited (the program
# run from its folder, or installed with pip install -e ., as Installa.cmd does). src/ has no defaults/.
_HERE = Path(__file__).resolve().parent
CONFIG_DIR = _HERE / "defaults" if (_HERE / "defaults" / "default.toml").is_file() else _HERE.parents[1] / "config"
DEFAULT_CONFIG = CONFIG_DIR / "default.toml"
PROFILE_DIR = CONFIG_DIR / "profiles"

ROLES = ("terrain", "object", "ignore")
SHAPES = ("dot", "ring", "cross", "pentagon", "square", "triangle")  # standard symbols; "" or "as_drawn" = as on the map
TEXTURE_KINDS = ("dots", "lines", "crosshatch", "waves", "concentric", "maze")
GROOVES = ("maze",)  # patterns cut into the top of an area instead of standing on it
RIDGES = ("lines", "crosshatch", "waves", "concentric")  # patterns of ridges: a line prints well thinner than a dot
EDGES = ("sharp", "round", "dome")  # the top edge of a texture's dots and ridges; "dome": dots only, each a small dome
CLASS_GROUPS = ("ground", "objects", "lines")  # headings of the tuner
JOINS = ("round", "mitre", "bevel")
CAPS = ("round", "flat", "square")
NARROW_TEXTURE = ("smaller", "full_height")
# The few values some settings take: checked here, and offered as a list in the app ("All settings", allsettings.py).
MAP_EDGES = ("margins", "none")
NORTH_STYLES = ("rose", "guide")  # the compass rose; the north symbol of the Norwegian guidebook
OLD_NORTH_STYLES = ("symbol", "line", "arrow")  # until 16 December 2026: a file that has them gets the rose, as since then
JOINT_LEAST_MM = 3.0  # the shortest tab: its neck is two 0.4 mm lines more than a wall
JOINTS = ("dovetail", "puzzle", "none")  # how the pieces of a plate hold together
CORNERS = ("top_left", "top_right", "bottom_left", "bottom_right")
AUTO_POINTS = ("middle", "none")
DESCRIPTION_STYLES = ("full", "short")
START_SHAPES = ("fixed", "rect", "poly")
START_PRESETS = ("simple", "detailed")
SETTINGS_LEVELS = ("basic", "advanced")  # which settings the window "All settings" shows
FOUNTAIN = "fountain"  # the class small rings of water become (recognition.fill_rings): a little basin


@dataclass(frozen=True)
class SymbolRule:
    cls: str
    isom: str
    kind: str
    rgb: tuple[int, int, int]
    rgb_tol: int = 3
    min_width_mm: float | None = None
    max_width_mm: float | None = None
    min_extent_mm: float | None = None
    max_extent_mm: float | None = None
    dot_mm: float | None = None
    pitch_mm: float | None = None
    vertical: bool = False  # only straight lines standing upright on the page (north lines): see upright_line
    dashed: bool | None = None  # strokes: only those the PDF draws in dashes (true), only whole ones (false)
    marks_mm: float | None = None  # strokes: only lines with marks this wide on them (Primitive.marks_mm): a power line
    maker: str = ""  # only on PDFs made by this program (in their Creator or Producer, case ignored); "" = every PDF

    def for_maker(self, maker: str) -> bool:
        """Whether the rule is used on a PDF made by ``maker`` (``Scene.maker``)."""
        return not self.maker or self.maker.casefold() in maker.casefold()

    def colour_matches(self, rgb: tuple[int, int, int]) -> bool:
        return max(abs(a - b) for a, b in zip(self.rgb, rgb)) <= self.rgb_tol

    def matches(self, p: Primitive, scale: float = 1.0) -> bool:
        """``scale`` multiplies every size in the rule (the map printed larger or smaller)."""
        if self.kind != p.kind and (self.kind != "any" or p.kind == "pattern"):  # a pattern needs a rule of its own
            return False
        if self.dashed is not None and self.dashed != p.dashed:
            return False
        if not self.colour_matches(p.rgb):
            return False
        if self.min_width_mm is not None and p.width_mm < self.min_width_mm * scale:
            return False
        if self.max_width_mm is not None and p.width_mm > self.max_width_mm * scale:
            return False
        if self.min_extent_mm is not None and p.extent_mm < self.min_extent_mm * scale:
            return False
        if self.max_extent_mm is not None and p.extent_mm > self.max_extent_mm * scale:
            return False
        for want, got in ((self.dot_mm, p.dot_mm), (self.pitch_mm, p.pitch_mm), (self.marks_mm, p.marks_mm)):
            if want is not None and abs(got - want * scale) > DOT_TOLERANCE * want * scale:
                return False
        return not self.vertical or upright_line(p)


SYMBOL_KEYS = {"class", "isom", "kind", "rgb", "rgb_tol", "min_width_mm", "max_width_mm", "min_extent_mm",
               "max_extent_mm", "dot_mm", "pitch_mm", "vertical", "dashed", "marks_mm", "maker"}  # the keys of a [[symbol]] rule
NOT_SHOWN = "not_shown"  # the class of a symbol told not to be on the model (every config has it)
RAILWAY = "railway"  # the class of railways and tram lines: no symbol of its own on the plate, so whoever reads it must be told that there is one
TOLD = "told by hand (recognition.known)"  # what symbols.csv says of a symbol recognised that way
RULE_KINDS = ("any", "fill", "stroke", "dots", "pattern", "x")  # what a [[symbol]] rule can be about; "x" = compose._object_signs
KNOWN_WIDTH_MM = 0.02  # a told stroke matches widths at most this different
KNOWN_COLOUR = 1  # ...and a told colour values at most this different
KNOWN_DOTS = 0.05  # ...and told dots sizes at most this share different


@dataclass(frozen=True)
class KnownSymbol:
    """"This is a …": a kind of symbol of one map whose class the user told. Its sizes are
    those of that map, so ``size_scale`` does not apply."""

    kind: str
    rgb: tuple[int, int, int]
    cls: str
    width_mm: float = 0.0
    dot_mm: float = 0.0
    pitch_mm: float = 0.0

    def matches(self, p: Primitive) -> bool:
        if p.kind != self.kind or max(abs(a - b) for a, b in zip(self.rgb, p.rgb)) > KNOWN_COLOUR:
            return False
        if self.kind == "stroke":
            return abs(p.width_mm - self.width_mm) <= KNOWN_WIDTH_MM
        if self.kind == "dots":
            return all(abs(a - b) <= KNOWN_DOTS * b for a, b in ((p.dot_mm, self.dot_mm), (p.pitch_mm, self.pitch_mm)))
        return True

    def as_dict(self) -> dict:
        sizes = {"stroke": ("width_mm",), "dots": ("dot_mm", "pitch_mm")}.get(self.kind, ())
        return {"kind": self.kind, "rgb": hex_rgb(self.rgb), **{k: getattr(self, k) for k in sizes}, "class": self.cls}


def _known(d: dict, classes: dict) -> KnownSymbol:
    where = f"recognition.known {d!r}"
    unknown = set(d) - {"kind", "rgb", "class", "width_mm", "dot_mm", "pitch_mm"}
    need = {"kind", "rgb", "class"} | {"stroke": {"width_mm"}, "dots": {"dot_mm", "pitch_mm"}}.get(d.get("kind"), set())
    if unknown or not need <= set(d) or d["kind"] not in ("fill", "stroke", "dots"):
        raise ValueError(f"{where}: needs kind (fill, stroke with width_mm, or dots with dot_mm and pitch_mm), rgb "
                         "and class, and nothing else")
    if d["class"] not in classes:
        raise ValueError(f"{where}: unknown class {d['class']!r}")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(d["rgb"])):
        raise ValueError(f"{where}: rgb is written #rrggbb")
    rgb = tuple(int(d["rgb"][i:i + 2], 16) for i in (1, 3, 5))
    return KnownSymbol(d["kind"], rgb, d["class"], *(float(d.get(k, 0)) for k in ("width_mm", "dot_mm", "pitch_mm")))


VERTICAL_TOLERANCE_DEG = 3.0  # rules with vertical = true: lines at most this far from the page's vertical...
STRAIGHT_TOLERANCE_MM = 0.1  # ...with no point farther than this from the straight line between their ends


def upright_line(p: Primitive) -> bool:
    """A stroke whose every line is straight and upright on the page, as north lines are
    (maps are printed with north up); a stream or a canal bends or runs at an angle."""
    if p.kind != "stroke" or not p.lines:
        return False
    for line in p.lines:
        (x0, y0), (x1, y1) = line.coords[0][:2], line.coords[-1][:2]
        if math.degrees(math.atan2(abs(x1 - x0), abs(y1 - y0))) > VERTICAL_TOLERANCE_DEG:
            return False
        chord = LineString([(x0, y0), (x1, y1)])
        if max(Point(c).distance(chord) for c in line.coords) * PT_TO_MM > STRAIGHT_TOLERANCE_MM:
            return False
    return True


def lab(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    """CIE L*a*b* (D65) of an sRGB colour, for perceptual colour distances."""
    c = [v / 255 for v in rgb]
    c = [((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92 for v in c]
    x = (0.4124 * c[0] + 0.3576 * c[1] + 0.1805 * c[2]) / 0.95047
    y = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    z = (0.0193 * c[0] + 0.1192 * c[1] + 0.9505 * c[2]) / 1.08883
    f = [t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116 for t in (x, y, z)]
    return 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])


def colour_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """Perceptual distance (CIE76 delta E): about 2 is just noticeable."""
    return sum((p - q) ** 2 for p, q in zip(lab(a), lab(b))) ** 0.5


def hex_rgb(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


# The white or pale green dots of 402, 404 and 408 (dot, pitch: mm on the sheet) where the symbols have their usual size. They differ
# too much from map to map (0.70 to 1.0 mm apart on ten of them) for a small difference to say anything: only a sheet that is
# printed enlarged, this many times or more, is known by them. 1 January 2027, the map of a small park: a 1:4000 map at 1:2000, twice as large.
USUAL_DOTS = ((0.659, 0.75), (0.6, 0.75))
ENLARGED = 1.6


def _enlarged(prims: list[Primitive]) -> list[float]:
    """How many times larger than usual each dot screen of a clearly enlarged sheet is; nothing if one of them is not."""
    found = []
    for p in prims:
        if p.kind == "dots" and min(p.rgb) > 120:
            near = [(p.dot_mm / d + p.pitch_mm / q) / 2 for d, q in USUAL_DOTS if abs(p.dot_mm / d / (p.pitch_mm / q) - 1) <= 0.05]
            if not near or near[0] < ENLARGED:
                return []
            found.append(near[0])
    return found


def estimate_size_scale(cfg: Config, prims: list[Primitive]) -> tuple[float, str]:
    """How much larger the symbols are drawn in this PDF than in the map the rules were
    made on: the same map printed at another scale has proportionally thicker or thinner
    lines and dots. Measured on the dot screens (402 open land with scattered trees...):
    their dot size and spacing must both differ by the same factor."""
    s = cfg.recognition.size_scale
    if s != "auto":
        return float(s), "set"
    ratios = []
    for p in prims:
        if p.kind != "dots":
            continue
        near = cfg.nearest_rule_colour(p.rgb)
        rgb = near[0] if near else p.rgb
        for r in cfg.rules_in_use:
            if r.kind != "dots" or not r.dot_mm or not r.pitch_mm or not r.colour_matches(rgb):
                continue
            a, b = p.dot_mm / r.dot_mm, p.pitch_mm / r.pitch_mm
            if 0.5 <= a <= 2.0 and abs(a / b - 1) <= 0.05:
                ratios.append((a + b) / 2)
    ratios = ratios or _enlarged(prims)
    if not ratios:
        return 1.0, ""
    k = statistics.median(ratios)
    if abs(k - 1) < SCALE_KEEP:
        return 1.0, ""
    return round(k, 3), f"estimated from {len(ratios)} dot screen(s)"


@dataclass(frozen=True)
class Texture:
    """A raised pattern on top of an area: ``dots`` (a grid of small bumps), ``rings``
    (a grid of small rings), ``squares`` (a grid of small square bumps), ``lines``
    (straight parallel ridges at ``angle_deg``), ``crosshatch`` (the same ridges, crossed
    at right angles), ``waves`` (wavy parallel ridges) or ``concentric`` (ridges that follow
    the edge of the area, one inside the other: they feel the same whatever the direction).
    ``maze`` is a groove cut into the top of the area, one line that winds through it like a
    labyrinth (a Hilbert curve): ``size_mm`` is the groove's width, ``height_mm`` its depth.
    Crossed ridges can have a round node where they cross (``node_mm``): ridges one line wide
    hold better there (5 December 2026: "rafforziamo solo dove si incrociano le linee,
    aggiungendo un nodo"). ``name`` is its name in the texture library."""

    kind: str  # "dots" | "lines" | "crosshatch" | "waves" | "concentric" | "maze"
    pitch_mm: float = 3.0
    size_mm: float = 1.2  # dot or ring diameter, side of a square, or ridge width
    height_mm: float = 0.5
    angle_deg: float = 45.0
    edge: str = "sharp"  # "sharp": straight sides, a crisp top edge; "round": the top edge rounded; "dome" (dots):
    # each dot a small dome, wide at its foot and cut flat on top ("puntini sferici non cilindrici", 6 December 2026)
    node_mm: float = 0.0  # crosshatch: a round node this wide where two ridges cross, so thin ridges hold; 0 = none
    saddle_mm: float = 0.0  # dots: each joined to the next by a ridge this wide, half as high (a saddle between two humps): a
    # net with no way through ("collegale con delle selle sottili, così rimane l'idea di impenetrabilità", 14 December 2026); 0 = none
    # A wide area is felt from inside, and a close pattern there is one rough surface; a small one is felt with its
    # edge, and an open pattern there is lost (14 December 2026). So the distance grows with the area:
    pitch_wide_mm: float = 0.0  # the pitch on wide pieces; 0 (or less than pitch_mm) = pitch_mm everywhere
    wide_from_mm: float = 8.0  # a piece that holds a circle no wider than this has pitch_mm...
    wide_to_mm: float = 20.0  # ...one that holds a circle this wide or wider pitch_wide_mm, between the two in proportion
    name: str = ""

    def on(self, width_mm: float) -> Texture:
        """The pattern on a piece that holds a circle ``width_mm`` wide (``pitch_wide_mm``)."""
        if self.pitch_wide_mm <= self.pitch_mm:
            return self
        span = self.wide_to_mm - self.wide_from_mm
        share = min(max((width_mm - self.wide_from_mm) / span, 0.0), 1.0) if span > 0 else float(width_mm >= self.wide_to_mm)
        return replace(self, pitch_mm=round(self.pitch_mm + share * (self.pitch_wide_mm - self.pitch_mm), 1))

    def describe(self) -> str:
        """The pattern in words, in the current language."""
        return i18n.t("texture.dots_joined" if self.saddle_mm > 0 else f"texture.{self.kind}", pitch=i18n.num(self.pitch_mm))


@dataclass(frozen=True)
class TactileClass:
    name: str
    role: str  # terrain | object | ignore
    height_mm: float = 0.0
    min_width_mm: float = 0.0
    label: str = ""  # Braille label in the legend, any language (defaults to the class name)
    texture: Texture | None = None  # raised pattern on top, to tell same-height classes apart
    merge_gaps: bool = True  # objects: merge parts closer than the merge gap (not for trees)
    shape: str = ""  # objects: one of SHAPES = standard symbol; "" = as drawn
    size_mm: float = 0.0  # size of the standard symbol
    colour: tuple[int, int, int] | None = None  # display colour, suggested filament colour
    enabled: bool = True  # false: not shown (terrain: its area becomes ``merge_into``)
    merge_into: str = ""  # terrain class that takes the area of this class when it is off
    profile: str = "flat"  # objects: "flat" (straight sides, flat top) or "dome" (rounded, like a bump)
    labels: tuple = ()  # (language, label) pairs: the label in each language (label = { it = "...", en = "..." })
    group: str = ""  # heading in the tuner: "ground" | "objects" | "lines"; "" = by role
    border_mm: float = 0.0  # width of a raised border along the edge of a textured area; 0 = none
    same_as: str = ""  # "Unisci a…": shown as this other class (its height, texture, STL part and legend entry)
    feel: str = ""  # objects: how the legend and the description tell it; "steps" = a row of short ridges (stairs),
    # "basin" = a ring of size_mm with a rim min_width_mm wide around a hollow (fountains: recognition.fill_rings),
    # "beads" = a row of small domes size_mm across, one every pitch_mm along the line (hedges)
    pitch_mm: float = 0.0  # "beads": distance between two domes along the line
    notches: int = 0  # "basin": notches cut across the rim, evenly round it; 0 = a smooth rim
    notch_mm: float = 0.8  # ...each this wide, as deep as a texture (print.layer_mm times 3)
    domes_mm: float = 0.0  # ground: domes like trees on it, one every this many mm (forest); 0 = none
    dome_size_mm: float = 2.5  # ...each this wide at the foot
    dome_height_mm: float = 1.2  # ...and its top this high above the plate
    choices: tuple = ()  # the textures recommended for it: first in the menu of the Adjust page, which has all of them
    edge_mm: float = 0.0  # ground: its top edge rounded with this radius, under its pattern too (thickets: soft); 0 = [print] edge_layers
    legend_as: str = ""  # in the tactile legend this class is that other class's entry (the forest: its trees); "" = its own
    texture_gap_mm: float = 0.0  # ground: free space between its edge (or a wall on it) and its pattern; 0 = the pattern reaches the edge

    @property
    def legend_label(self) -> str:
        """The Braille label in the legend, in the current language if the class has one."""
        by_language = dict(self.labels)
        return (by_language.get(i18n.language()) or by_language.get(i18n.FALLBACK) or self.label
                or next(iter(by_language.values()), "") or self.name.replace("_", " "))


@dataclass(frozen=True)
class Features:
    """What the model contains besides the map's own areas and objects."""

    textures: bool = True  # raised patterns on areas; false = every area smooth
    standard_symbols: bool = True  # trees, boulders, crosses as standard symbols; false = as drawn
    north_symbol: bool = True  # where north is, at the top right. The compass rose: a star of 8 points, all at one height, one
    # half of each point hollowed out with a rim round it, as on a bronze city model (the photo of 14 December 2026), and an N
    north_style: str = "rose"  # "guide": the symbol of the Norwegian guidebook, an open ring on a handle under a Braille n
    rose_mm: float = 24.0  # the star, from the tip of one long point to the other; the guidebook's symbol takes the same height
    scale_bar: bool = True  # a raised scale bar under the Braille title, with its distance in Braille
    legend_frames: bool = True  # raised frame around flat samples on the legend
    legend_frame_mm: float = 1.2  # ...this high: higher than the ridges of the portici, not to be taken for them
    legend_column_line: bool = True  # a low line between two columns of the legend
    window_edge: bool = True  # polygon windows: a raised line along the edge of the map
    map_edge: str = "margins"  # "margins": a raised line where the map meets the margins (title, coordinates); "none"

    @property
    def rose_letter_mm(self) -> float:
        """The N in letters on the north tip of the rose: 7 mm high on a rose of 24."""
        return round(self.rose_mm * 7 / 24, 3)


@dataclass(frozen=True)
class Smoothing:
    """How outlines are drawn. Sizes in mm on the model, except ``curve_step_mm``."""

    line_join: str = "round"  # corners of redrawn lines (walls, fences): round | mitre | bevel
    line_cap: str = "round"  # ends of redrawn lines: round | flat | square
    arc_segments: int = 4  # segments per quarter circle wherever the tool rounds a shape
    curve_step_mm: float = 0.035  # chord length when reading curves from the PDF (mm on the PDF)
    simplify_mm: float = 0.0  # remove outline detail smaller than this; 0 = exact outlines
    round_corners_mm: float = 0.0  # round sharp corners of areas and objects; 0 = as drawn


@dataclass(frozen=True)
class Generalize:
    """Automatic changes that make the map readable by touch (generalize.py)."""

    clean_slivers: bool = True  # give strips narrower than sliver_mm to their neighbour
    sliver_mm: float = 0.4
    open_passages: bool = True  # widen passages between raised areas, and the ways between walls, to tactile.min_gap_mm
    way_through_mm: float = 0.25  # two walls this far apart on the map (page mm) leave a way through; nearer ones join; 0 = off
    widen_thin: bool = True  # widen raised areas narrower than tactile.min_feature_mm
    merge_close_objects: bool = True  # merge objects closer than merge_gap_mm (double walls)
    merge_gap_mm: float = 3.0
    widen_objects: bool = True  # widen lines and small objects to their class min_width_mm
    border_at_map_edge: bool = False  # true = the border of an area also where the map's edge cuts it (it feels like a frame)
    join_small_mm: float = 0.0  # pieces of soft ground smaller than a square with this side join the area around them; 0 = off
    join_small_classes: tuple = ("open_land", "forest", "canopy", "vineyard")  # soft ground: never buildings, obstacles or water
    trees_in_forest: bool = False  # false: no tree symbol inside a forest that has domes (class.forest.domes_mm)
    object_clear_mm: float = 1.0  # no texture this near to a point symbol: a point is lost among dots and ridges
    # ground of these classes drawn on the map as a line (a stream: the line says it is there,
    # not how wide it is) gets no texture; drawn as an area (a lake), it has its pattern
    no_texture_on_lines: tuple = ("water", "forbidden")
    blend_classes: tuple = ("open_land", "forest", "vineyard")  # ground of these classes meets with no raised border between them
    min_area_mm2: float = 0.4  # drop pieces smaller than this (cannot be felt or printed)
    # A piece of a textured area too narrow for its texture: "smaller" (a smaller pattern,
    # moved to fit; if even that does not fit, as "full_height") or "full_height" (smooth, at
    # the full height of its class).
    narrow_texture: str = "smaller"
    narrow_texture_min_scale: float = 0.6  # the smallest pattern: this share of its pitch and size
    min_texture_elements: int = 1  # a piece with fewer dots or lines than this is smooth (a lone line confuses)
    join_gap_mm: float = 1.0  # joined ground layers also take the lower cracks between them, up to this wide
    border_gap_mm: float = 0.0  # between a raised border (class.NAME.border_mm) and the texture inside it
    border_height: float = 0.5  # a raised border stands this share of its texture's height (1 = as high as the texture)
    texture_margin_mm: float = 0.0  # a pattern keeps this clear of the edge of its area (0.15 until 5 December 2026)
    texture_to_edge: bool = True  # the pattern goes on up to the edge, cut by it; false = only whole dots and ridges, inside
    cut_dot_share: float = 0.0  # a dot cut to less than this share of itself is left out; 0 = every printable bit
    narrow_texture_min_size_mm: float = 0.8  # dots, rings and ridges of a smaller pattern stay this wide
    # A part of a patterned piece narrower than the pattern's pitch (a tail, a strip along a
    # wall, a corner) has room for no pattern: true = smooth at the full height of the class,
    # as a narrow piece; false = it stays at the floor of the pattern, lower (before 2 December 2026).
    fill_narrow_parts: bool = True


@dataclass(frozen=True)
class TactileRules:
    """Thresholds of the tactile check, and the targets of generalisation. Starting values
    from common tactile-graphics practice; confirm them with the people who read the maps."""

    min_feature_mm: float = 1.0  # narrower raised parts are hard to feel and to print
    min_gap_mm: float = 3.0  # raised parts closer than this feel like one
    min_height_step_mm: float = 0.5  # smaller height differences are hard to notice
    min_symbol_area_mm2: float = 9.0  # smaller isolated areas are hard to identify


@dataclass(frozen=True)
class SizeRules:
    """How the suggested print size is chosen (size.py)."""

    min_mm: float = 100.0  # the plate's longer side is at least this
    max_mm: float = 1000.0  # ...and at most this
    detail_share: float = 0.9  # share of passages and parts that must meet the tactile rules
    ignore_below_mm: float = 0.15  # narrower details on the PDF page are drawing artefacts
    bed_mm: float | tuple = 256.0  # the printer's bed: one number (square) or (width, depth); larger plates come out in pieces
    min_map_share: float = 0.25  # a plate of fixed size leaves its map at least this part of its height, or it is not built

    @property
    def bed(self) -> tuple[float, float]:
        """The printer's bed, width and depth in mm."""
        if isinstance(self.bed_mm, (int, float)):
            return float(self.bed_mm), float(self.bed_mm)
        return float(self.bed_mm[0]), float(self.bed_mm[1])


@dataclass(frozen=True)
class InfoRules:
    """Where the title, the north, the scale bar, the coordinates and the QR code go (model3d.info_box;
    8 December 2026: "vorrei che la tavoletta delle informazioni nella mappa, che adesso occupa un'intera
    striscia, occupasse un riquadro, perchè sennò nelle mappe grandi sprechiamo un sacco di spazio")."""

    box_from_mm: float = 250.0  # a box in a corner of the map from this plate width up; on narrower plates strips as
    # wide as the plate, above and below the map (0 = always a box where it fits; wider than any plate = always strips)
    corner: str = "top_left"  # the corner tried first; if a position point is there, the next free one
    box_width_mm: float = 0.0  # 0 = the box that takes least room, at most half the plate wide
    pad_mm: float = 5.0  # free round the title, the north, the coordinates and the QR code, and round the legend
    gap_mm: float = 3.0  # between the things in the margins: the title and the scale bar, the bar and its distance...
    box_title_lines = 2  # box_width_mm = 0: the title on at most this many lines, where some width allows it (not a setting)


@dataclass(frozen=True)
class PieceRules:
    """A plate larger than the printer's bed comes out in pieces that each fit it (pieces.py;
    7 December 2026: "così da avere già i modelli divisi")."""

    enabled: bool = True  # false: one file, however big the plate
    margin_mm: float = 5.0  # kept free on each side of the bed: a piece is at most the bed minus twice this
    move_mm: float = 15.0  # a cut that would cross Braille, letters or a symbol of the margins moves up to this far
    label: bool = True  # each piece's name (A1, A2, ...) cut into its underside, mirrored, to put the pieces together
    # How the pieces hold together: "dovetail", tabs of one piece that fit the next, as thick as the plate (14 December
    # 2026: "chiavette troppo larghe, troppo sottili, al posto delle chiavette effetto puzzle con code di rondine");
    # "puzzle", the same with round heads; "none", only put side by side. (Until 14 December also butterfly keys printed
    # apart: "facciamo solo dovetail o puzzle o none e riduciamo il numero di opzioni a quelle che servono".)
    joint: str = "dovetail"
    joints_per_cut: int = 3  # tabs along each edge two pieces share
    joint_mm: float = 6.0  # how far a tab goes into the next piece: its other measures follow from this one
    joint_gap_mm: float = 0.1  # the hole is this much larger than the tab on every side

    label_mm = 8.0  # height of the letters of a piece's name (not a setting)
    label_depth_mm = 0.36  # how deep they are cut (3 layers of 0.12; not a setting)

    @property
    def joint_width_mm(self) -> float:
        """A tab's width at its head, before its corners are rounded: 9 mm for a tab of 6."""
        return 1.5 * self.joint_mm

    @property
    def joint_neck_mm(self) -> float:
        """...and at the cut: 4 mm. Narrower, so it holds."""
        return self.joint_mm * 2 / 3

    @property
    def joint_round_mm(self) -> float:
        """Every corner of a tab and of its hole is rounded with this radius: 1.2 mm ("smussata ... che non abbia spigoli")."""
        return 0.2 * self.joint_mm

    @property
    def joint_edge_mm(self) -> float:
        """No tab's middle nearer than this to the corner of a piece: 12 mm."""
        return 2.0 * self.joint_mm


@dataclass(frozen=True)
class Recognition:
    """How symbol recognition copes with other exports of a map (Config.classify)."""

    tactile_drawing: bool = False  # the map is already tactile (for swell paper): its black rises as drawn, no symbol is recognised (drawing.py)
    size_scale: float | str = "auto"  # sizes in the rules times this; "auto" = from the dot screens found
    colour_match_de: float = 10.0  # an unknown colour takes the nearest rule colour within this distance; 0 = off
    colour_margin_de: float = 3.0  # ...only if every other rule colour is at least this much farther
    objects_by_shape: bool = True  # a black X or small ring is an object (class man_made_object), a blue X or asterisk a fountain, however wide the lines
    blank_outside: bool = True  # the blank paper round the map is outside it, not forest: the map ends there, with a raised line (paper.py)
    blank_width_mm: float = 8.0  # ...where a ball so wide (page mm) gets, rolling in from the edge of the sheet
    railway_as_wall: bool = True  # a railway, a black line with white dashes along it, is felt as a wall; False = not on the plate
    lone_dash_class: str = "footpath"  # a stroke of a cross class that no stroke crosses (a path dash) gets this
    known: tuple = ()  # kinds of symbols of this map told by hand ("this is a ..."), tried before the rules
    outline_width_mm: float | str = "auto"  # lines up to this wide (page mm) are outlines, not walls; "auto" = as around buildings; 0 = off
    outline_margin: float = 1.06  # ...times this
    path_dash_width: float = 1.2  # ...and up to this many times as wide, if a dash along the edge of paved ground
    path_dash_mm: float = 4.0  # ...at most this long (page mm)
    dashed_gap_mm: float = 1.2  # short walls in a row with gaps up to this (page mm) are a dashed path (lone_dash_class); 0 = off
    max_unknown_share: float = 0.1  # where more of the window than this is of unknown colours, the app gives no plate; 1 = always
    symbol_disc_mm: float = 2.0  # a small disc of ground up to this wide (page mm) under a tree or another point symbol is part of it; 0 = off
    fill_rings: tuple = ("water",)  # ground classes whose small closed rings are symbols: fountains (class.fountain; off: full discs)
    fill_rings_max_mm: float = 2.0  # ...up to this size on the PDF page; larger rings stay as drawn (a moat)
    stairs_min_steps: int = 3  # a stairway (class "stairs") has at least this many steps side by side
    stairs_max_step_mm: float = 3.0  # ...each at most this long (page mm)
    stairs_max_gap_mm: float = 1.2  # ...and at most this far from the next (page mm)
    stairs_bent: bool = True  # ...and steps drawn as bent lines, or of different lengths, one beside the other (round a church)
    stairs_ground: str = "paved"  # ...with this ground class under it, from the first step to the last; "" = as drawn
    stairs_from: tuple = ("outline",)  # ...taken by the rules as one of these (thin lines; walls would take the tags of cliffs too)
    cliff_tags_min: int = 3  # tags of a cliff (class "cliff_tags"): at least this many short lines side by side, at one end on a line
    cliff_tags_max_mm: float = 2.0  # ...each at most this long (page mm)
    cliff_tags_max_gap_mm: float = 2.0  # ...and at most this far from the next (page mm)
    cliff_tags_from: tuple = ("barrier",)  # ...still taken as one of these after the outlines are found


@dataclass(frozen=True)
class CheckRules:
    """When the comparison with the PDF (validate.py) gives a warning."""

    min_agreement: float = 0.99  # warn when the model agrees with the PDF on less of the checked area
    min_checked_share: float = 0.3  # warn when less of the window could be checked (unknown colours, a scan)


@dataclass(frozen=True)
class ScaleBarRules:
    """The scale bar under the Braille title (model3d.scale_bar); on with features.scale_bar."""

    max_length_mm: float = 80.0  # the bar shows the longest round distance (10, 20, 50, 100 m...) up to this long
    height_mm: float = 1.0  # how high the bar and its ticks stand above the plate
    width_mm: float = 1.5  # width of the bar and of the ticks
    parts: int = 4  # the bar is this many equal parts of a round distance (a short tick between, a long one in the middle);
    # 0 = the longest round distance, with a tick every 1/5 or 1/4 of it

    min_length_mm = 10.0  # no bar if not even this much fits beside the north symbol (not a setting)
    min_tick_spacing_mm = 6.0  # ticks between the ends only if they are at least this far apart (not a setting)

    @property
    def tick_mm(self) -> float:
        """Length of the long ticks (the ends, and the middle): 5 mm on a bar 1.5 wide; the short ones are 3/5 as long."""
        return round(self.width_mm * 10 / 3, 3)


@dataclass(frozen=True)
class ReliefRules:
    """Slopes (relief.py), a smooth surface through the contour lines: off by default, experimental."""

    enabled: bool = False  # true = the ground rises step_mm at every contour line
    step_mm: float = 4.8  # height of one contour step on the model (0.4 until 6 December 2026)
    max_height_mm: float = 60.0  # the slopes are at most this high: where the map has more contour lines than fit, every step
    # is lower, so the whole hill is there (until 14 December 2026 max_levels = 12: above, the hill was cut flat)
    classes: tuple = ("contour",)  # classes whose lines are contours
    min_width_mm: float = 0.2  # thinner lines (dashed form lines) are left out (mm on the page)
    close_gaps_mm: float = 10.0  # contours interrupted by paths are joined across gaps up to this (page mm)
    round_mm: float = 4.0  # the bend where the surface crosses a contour line is rounded over about this (model mm)
    bank_mm: float = 6.0  # beside water the ground rises from the water's height over this (model mm); 0 = at once, a cliff
    accuracy_mm: float = 0.015  # how near the model follows the surface (smaller = smoother, larger file)
    context_mm: tuple = ()  # page mm (x0,y0,x1,y1 or a polygon) where contours are read to tell up from down; () = the window

    @property
    def mesh_mm(self) -> float:
        """No triangle smaller than about this where the ground bends, 0.3 mm for the accuracy of 0.015."""
        return round(20 * self.accuracy_mm, 4)


@dataclass(frozen=True)
class PositionRules:
    """The position point (geo.py): the cone on the map and the QR code of its coordinates. One on a plate, at the
    middle by itself or where it is asked (14 December 2026: "userei solo una coordinata/cono/QR nella mappa")."""

    auto: str = "middle"  # with no point asked: "middle", the cone and its QR code at the middle of the
    # plate, worked out from the coordinate of the middle of the map (its file name, or typed in the app); "none"
    auto_map_share: float = 0.5  # ...without its QR code where it would leave the map less of a fixed plate's height than this; 0 = always
    pin_mm: float = 6.0  # its diameter at the foot: under 4.7 mm a symbol is not read reliably (docs/FONTI.md)
    pin_height_mm: float = 3.6  # above the plate: 1.8 mm above the buildings, the most prominent thing there is
    decimals: int = 5  # decimals of the degrees (5 = about 1 m)
    qr: bool = True  # a QR code of the point, which opens it in a map app on a phone; its coordinates are in it and in
    # description.txt, not on the plate (14 December 2026). Where the margins, or the box, take least of the plate
    qr_module_mm: float = 0.7  # side of one QR square: the size of the whole code
    qr_height_mm: float = 0.6  # how high the dark squares stand (print them in a dark colour); the frame and the corners twice
    qr_link: str = "https://maps.google.com/?q={lat},{lon}"  # what the QR code holds; {lat}, {lon} in degrees
    blank_share: float = 0.5  # "Where I am" is off the map where this much of the plate would be blank paper; 1 = never
    north_deg: float = 2.0  # how far east of true north the map's north is ("With coordinates" in the app)

    qr_quiet_modules = 2  # flat border around the code, in squares: phones need some (not a setting)
    qr_frame_mm = 1.0  # width of the raised frame around the code, to find it by touch (not a setting)

    @property
    def pin_tip_mm(self) -> float:
        """The cone ends in a round tip this wide, a third of its foot: 2 mm ("sarebbe meglio più smussato", 5 December 2026)."""
        return round(self.pin_mm / 3, 3)

    @property
    def clear_mm(self) -> float:
        """No texture or border this near to the cone: half its foot, 3 mm."""
        return self.pin_mm / 2

    @property
    def qr_corner_height_mm(self) -> float:
        """The code's three corner squares stand twice as high as the rest, to tell by touch that it is a QR code ("si
        riconosce già se i tre quadrati di riconoscimento sono più in rilievo", 14 December 2026)."""
        return round(2 * self.qr_height_mm, 6)

    @property
    def qr_frame_height_mm(self) -> float:
        """...and the frame as high as they are."""
        return self.qr_corner_height_mm


@dataclass(frozen=True)
class AppRules:
    """The app (app.py): the program in the browser, started with ``pdf-map-to-stl app``."""

    start_preset: str = "detailed"  # the plate already chosen on a map not built before: detailed | simple
    start_shape: str = "fixed"  # the shape already chosen on a map not built before: fixed | rect | poly
    map_folders: tuple = ("maps", "samples")  # where the list of maps comes from; a dropped PDF goes in the first
    max_pages: int = 2  # PDFs with more pages (guides, symbol sets) are not listed as maps
    work_dir: str = "outputs/app"  # the builds while you work (they can be deleted)
    memory_dir: str = "maps/.app"  # what each map remembers: the area, the details and the settings
    first_symbols: int = 8  # symbols to recognise shown at once in page 2; the others are in a closed list
    keep_builds: int = 5  # builds kept in work_dir for each map; older ones are deleted
    validate: bool = True  # compare each build with the PDF (a few seconds more; warns about odd maps)
    open_folder: bool = True  # after Export, open the folder in the file explorer
    announce_every_s: int = 30  # during a build, the step it is at is read aloud (role=status) at most this often; 0 = never
    centre_from_name: bool = True  # a coordinate at the end of the PDF's name fills in "Middle of the map"
    # The language of the app's pages and messages until one is chosen at the top of a page ("Interface
    # language", remembered for the whole app); "" = the language the app starts in (--lang, else
    # output.language). Never the plate's: that is "Language of the plate" on page 1 (output.language).
    interface_language: str = ""
    settings_level: str = "basic"  # "All settings" opens with the "basic" ones or with all of them ("advanced"), until one is
    # chosen at its top (remembered for the whole app; 14 December 2026: "come negli slicer")
    explanations: bool = False  # true: what each choice does is written under it, not only in a bubble; until "Show the
    # explanations", at the top of a page, is pressed (remembered for the whole app)


@dataclass(frozen=True)
class DescriptionRules:
    """description.txt (describe.py): the overview of what is where on the map."""

    style: str = "full"  # "short": how to hold the plate and what each thing feels like, a few lines
    overview: bool = True  # a few lines on where each item of the legend is, the map split into thirds

    # How the overview is worked out (describe.where_on_map): not settings.
    overview_near = 0.5  # name every third holding at least this share of what the largest one holds
    overview_cover = 0.6  # ...and more thirds, until they together hold this share of an item
    overview_max_places = 3  # an item that needs more thirds than this is "all over the map"
    overview_spread = 2.0  # ...as is one that no third holds more than this many times its even share of
    overview_only = 0.9  # thirds holding this share of an item or more are "almost only" where it is


@dataclass(frozen=True)
class Output:
    width_mm: float | str = "auto"  # printed map width; "auto" = the suggested size
    base_mm: float = 2.2  # base plate thickness
    heights_include_texture: bool = True  # a class height is the top of its texture, not of the area under it
    language: str = "it"  # language of the Braille, the legend, description.txt and the messages (i18n)
    top_skin_mm: float = 0.6  # parts export: each area owns this much of the plate under it
    north_height_mm: float = 1.0
    window_edge_mm: float = 1.5  # width of the line along a polygon window's edge
    window_edge_height_mm: float = 1.0
    orientation_corner_mm: float = 0.0  # cut at the top-right corner; 0 = none
    title: str = ""  # Braille title at the top left ("" = none, "auto" = file name)
    title_scale: bool = True  # the scale after the title ("navile 1:1000")
    title_skip: tuple = ("orienteering", "orientamento", "map", "mappa", "carta", "cartina", "sample", "esempio", "pdf", "stampa", "print", "scan", "a2", "a3", "a4", "a5")  # "auto": words left out
    map_scale: float = 0.0  # e.g. 5000 for 1:5000; 0 = unknown (read it from the page if allowed)
    read_map_scale: bool = True  # look for "1:5000" printed on the page when map_scale is 0
    scale_from_name: bool = True  # ...but first in the file name: "1-5000" ("Navile 1-5000.pdf")
    legend_max_height_mm: float = 200.0
    max_triangles: int = 1_000_000  # the plate's STL has at most this many triangles: above, a coarser definition; 0 = no limit
    split_over_max: bool = True  # ...and if even the coarsest has more, the plate is cut in as many files as it takes (model_1.stl...)
    legend_min_area_mm2: float = 9.0  # a ground class is in the legend only if a piece of it this large is on the plate


@dataclass(frozen=True)
class PrintRules:
    """The printer the plate is made for (5 December 2026: "questo dovrebbe essere parametrico").
    Every size and height follows the nozzle and the layer height: raised parts and the gaps
    between them at least ``min_raised_nozzles`` nozzles wide, grooves ``min_groove_nozzles``,
    heights a whole number of layers, every dome cut flat where it is as wide as the smallest
    raised part (its last layer would otherwise be a point), edges rounded by ``edge_layers``."""

    nozzle_mm: float = 0.4
    layer_mm: float = 0.12
    min_raised_nozzles: float = 2.0  # dots, borders, and the gaps around them
    min_ridge_nozzles: float = 1.125  # ridges one line wide (0.45 with a 0.4 nozzle): "per il vietato va bene scendere a 0.45" (5 December 2026)
    min_groove_nozzles: float = 1.0  # grooves cut into a surface can be narrower: "è negativo, non positivo"
    whole_layers: bool = True  # every height a whole number of layers
    cut_domes: bool = True  # domes (Braille, trees, dots) cut flat where they are min_raised wide
    edge_layers: float = 2.0  # the top edge of buildings, walls, obstacles... rounded by this many layers; 0 = sharp
    min_floor_mm: float = 0.4  # a recess (water) always leaves at least this much plate under it

    @property
    def min_raised_mm(self) -> float:
        return round(self.nozzle_mm * self.min_raised_nozzles, 6)

    @property
    def min_ridge_mm(self) -> float:
        return round(self.nozzle_mm * self.min_ridge_nozzles, 6)

    def least(self, kind: str) -> float:
        """The narrowest a pattern of this kind may be, and the gap between two of its elements."""
        return self.min_groove_mm if kind in GROOVES else self.min_ridge_mm if kind in RIDGES else self.min_raised_mm

    @property
    def min_groove_mm(self) -> float:
        return round(self.nozzle_mm * self.min_groove_nozzles, 6)

    @property
    def edge_mm(self) -> float:
        return round(self.layer_mm * self.edge_layers, 6)

    def whole(self, height_mm: float) -> float:
        """``height_mm`` as a whole number of layers (at least one), when ``whole_layers``."""
        if not self.whole_layers or height_mm == 0:
            return height_mm
        n = max(1, math.floor(abs(height_mm) / self.layer_mm + 0.5))
        return math.copysign(round(n * self.layer_mm, 6), height_mm)

    def dome_cut(self, radius_mm: float, height_mm: float) -> float:
        """Where a dome ``radius_mm`` wide at its foot and ``height_mm`` tall is cut (``cut_domes``):
        at the last whole layer where it is still at least ``min_raised_mm`` wide; its full height
        when it is not cut, or too small to be cut."""
        top = self.min_raised_mm / 2
        if not self.cut_domes or top >= radius_mm or height_mm <= 0:
            return height_mm
        z = height_mm * math.sqrt(1 - (top / radius_mm) ** 2)
        if self.whole_layers:
            z = max(self.layer_mm, math.floor(z / self.layer_mm + 1e-6) * self.layer_mm)
        return round(min(z, height_mm), 6)


@dataclass
class Config:
    width_mm: float  # printed map width; 0 = the suggested size
    base_mm: float
    classes: dict[str, TactileClass]
    heights_include_texture: bool = True
    language: str = "it"
    rules: list[SymbolRule] = field(default_factory=list)
    tactile: TactileRules = field(default_factory=TactileRules)
    braille: BrailleSpec = field(default_factory=BrailleSpec)
    letters: LetterSpec = field(default_factory=LetterSpec)
    features: Features = field(default_factory=Features)
    smoothing: Smoothing = field(default_factory=Smoothing)
    generalize: Generalize = field(default_factory=Generalize)
    size: SizeRules = field(default_factory=SizeRules)
    pieces: PieceRules = field(default_factory=PieceRules)
    info: InfoRules = field(default_factory=InfoRules)
    position: PositionRules = field(default_factory=PositionRules)
    relief: ReliefRules = field(default_factory=ReliefRules)
    scale_bar: ScaleBarRules = field(default_factory=ScaleBarRules)
    validate: CheckRules = field(default_factory=CheckRules)
    recognition: Recognition = field(default_factory=Recognition)
    description: DescriptionRules = field(default_factory=DescriptionRules)
    app: AppRules = field(default_factory=AppRules)
    size_scale_used: float = 1.0  # set per map by estimate_size_scale (compose.classify)
    size_scale_note: str = ""
    maker_used: str = ""  # the program that made this map's PDF (Scene.maker), set per map by compose.classify
    textures: dict[str, Texture] = field(default_factory=dict)  # the texture library
    orientation_corner_mm: float = 0.0
    title: str = ""
    title_scale: bool = True
    title_skip: tuple = ()
    map_scale: float = 0.0
    read_map_scale: bool = True
    scale_from_name: bool = True
    north_height_mm: float = 1.0
    window_edge_mm: float = 1.5
    window_edge_height_mm: float = 1.0
    top_skin_mm: float = 0.6
    legend_max_height_mm: float = 200.0
    max_triangles: int = 1_000_000
    split_over_max: bool = True
    legend_min_area_mm2: float = 9.0
    printer: PrintRules = field(default_factory=PrintRules)  # [print]
    printer_notes: list[str] = field(default_factory=list)  # what was changed to fit the printer (build_notes.txt)
    sources: list[str] = field(default_factory=list)  # config and settings files, in order

    @property
    def rules_in_use(self) -> list[SymbolRule]:
        """The symbol rules of this map: every rule without a maker, and those whose maker made
        its PDF (``maker_used``). The rules of other programs do not exist for it, not even as
        nearest colours."""
        key = (self.maker_used, id(self.rules), len(self.rules))
        kept = self.__dict__.get("_rules_in_use")
        if kept is None or kept[0] != key:
            kept = (key, [r for r in self.rules if r.for_maker(self.maker_used)])
            self.__dict__["_rules_in_use"] = kept
        return kept[1]

    @property
    def enlarged(self) -> float:
        """How many times larger than usual the map is printed (1 if it is not): the sizes of ``recognition`` in page mm
        that tell one symbol from another go with it."""
        return max(1.0, self.size_scale_used)

    def classify(self, p: Primitive) -> tuple[str, str]:
        """(class, isom code) the symbol rules give a primitive; ``unclassified`` if none.
        Sizes in the rules are scaled by ``size_scale_used``. A colour that no rule knows
        is tried again as the nearest rule colour, when that one is unambiguous; the isom
        text then says so (symbols.csv, description.txt)."""
        for k in self.recognition.known:
            if k.matches(p):
                return k.cls, TOLD
        rules = self.rules_in_use
        for r in rules:
            if r.matches(p, self.size_scale_used):
                return r.cls, r.isom
        near = self.nearest_rule_colour(p.rgb)
        if near is not None:
            q = replace(p, rgb=near[0])
            for r in rules:
                if r.matches(q, self.size_scale_used):
                    return r.cls, f"{r.isom} [nearest colour {hex_rgb(near[0])}, distance {near[1]:.0f}]"
        return "unclassified", "?"

    def nearest_rule_colour(self, rgb: tuple[int, int, int]) -> tuple[tuple[int, int, int], float] | None:
        """The rule colour nearest to ``rgb`` and its distance, if within
        ``recognition.colour_match_de`` and clearly nearer than any other rule colour."""
        rec, rules = self.recognition, self.rules_in_use
        if rec.colour_match_de <= 0 or not rules:
            return None
        if any(r.colour_matches(rgb) for r in rules):
            return None  # a known colour: the rules decided already
        dist = sorted((colour_distance(rgb, c), c) for c in {r.rgb for r in rules})
        best, colour = dist[0]
        if best > rec.colour_match_de:
            return None

        def classes(c):
            return {r.cls for r in rules if r.rgb == c}

        # A close second colour makes the guess unclear only if it means something else
        # (two shades of paved light brown agree).
        if any(d - best < rec.colour_margin_de and classes(c) != classes(colour) for d, c in dist[1:]):
            return None
        return colour, best

    def shown_as(self, cls: str) -> str | None:
        """The class a source class is shown as on the model, or None if it is not shown.
        A terrain class that is switched off shows as its ``merge_into`` class (or, without
        one, is transparent: what is painted under it shows instead)."""
        seen = set()
        while cls in self.classes and cls not in seen:
            seen.add(cls)
            tc = self.classes[cls]
            if tc.role == "ignore":
                return None
            if tc.enabled:
                return cls
            if tc.role == "object" or not tc.merge_into:
                return None
            cls = tc.merge_into
        return None

    def wants_box(self, width_mm: float) -> bool:
        """``info.box_from_mm``: whether the title, north, scale bar and QR code go in a box
        on a map this wide (``model3d.info_box`` checks that it fits), or in strips."""
        return width_mm >= self.info.box_from_mm - 1e-6

    def role(self, cls: str) -> str:
        """Role of a class on the model: ``ignore`` when it is not shown."""
        return self.classes[cls].role if self.shown_as(cls) == cls else "ignore"

    def texture(self, cls: str) -> Texture | None:
        """The texture a class gets on the model (None when textures are switched off)."""
        tc = self.classes.get(cls)
        return tc.texture if tc is not None and self.features.textures else None

    @property
    def rose_low_mm(self) -> float:
        """How high the floor of the hollowed halves of the compass rose is: half the star, in whole layers."""
        return self.printer.whole(self.north_height_mm / 2)

    @property
    def walked_on(self) -> set[str]:
        """The ground made to walk on: street, and what becomes street when it is off (portici)."""
        street = self.recognition.stairs_ground or "paved"
        return {street} | {name for name, tc in self.classes.items() if tc.merge_into == street}

    @property
    def fountain(self) -> str:
        """The point symbol small rings of water become (``recognition.fill_rings``): the class "fountain", a little
        basin; "" where the rules have no such symbol (the rings are then full discs, as when it is switched off)."""
        tc = self.classes.get(FOUNTAIN)
        return FOUNTAIN if tc is not None and tc.role == "object" and tc.shape else ""

    def shape(self, cls: str) -> str:
        """The standard symbol of an object class ("" = drawn as on the map)."""
        tc = self.classes.get(cls)
        return tc.shape if tc is not None and self.features.standard_symbols else ""


# ----------------------------------------------------------------------------- loading


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _shown(p: Path) -> str:
    """A path as the user would type it: relative to the current folder when inside it."""
    try:
        return str(p.resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(p)


def resolve_settings(name: str | Path) -> Path:
    """A settings file path, or the name of a profile in ``config/profiles``."""
    p = Path(name)
    if p.suffix == "" and not p.exists():
        p = PROFILE_DIR / f"{p.name}.toml"
    if not p.exists():
        profiles = sorted(q.stem for q in PROFILE_DIR.glob("*.toml"))
        raise ValueError(f"settings file {name!s} not found (profiles: {', '.join(profiles)})")
    return p


def parse_override(text: str) -> tuple[list[str], object]:
    """``section.key=value`` (e.g. ``class.canopy.enabled=true``) -> (path, value). The
    value is read as TOML (numbers, true/false, [lists]); anything else is a string."""
    key, sep, raw = text.partition("=")
    path = [k.strip() for k in key.split(".")]
    if not sep or len(path) < 2 or not all(path):
        raise ValueError(f"--set expects section.key=value, got {text!r}")
    try:
        value = tomllib.loads(f"v = {raw.strip()}")["v"]
    except tomllib.TOMLDecodeError:
        value = raw.strip()
    return path, value


def _nested(path: list[str], value) -> dict:
    over: dict = {}
    node = over
    for k in path[:-1]:
        node = node.setdefault(k, {})
    node[path[-1]] = value
    return over


def _check_overlay(over: dict, data: dict, source: str) -> None:
    if "symbol" in over:
        raise ValueError(f"{source}: symbol rules belong in the config file (-c), not in a settings file")
    unknown = set(over.get("class", {})) - set(data.get("class", {}))
    if unknown:
        raise ValueError(f"{source} names unknown classes: {sorted(unknown)}")


# Settings of earlier versions that are gone: files that still have them (a map's saved settings, settings_used.toml)
# load as before, without them. What each one follows from now, for who writes it with --set.
_JOINT, _QR, _FIXED = "pieces.joint_mm (the other measures of a tab follow from it)", "position.qr_module_mm and qr_height_mm", "nothing: it is fixed now"
RETIRED = {
    **{f"pieces.{k}": "pieces.joint (\"dovetail\", \"puzzle\" or \"none\"): no butterfly keys any more" for k in (
        "keys", "keys_per_cut", "key_mm", "key_width_mm", "key_waist_mm", "key_depth_mm", "key_gap_mm", "key_edge_mm")},
    **{f"pieces.{k}": _JOINT for k in ("joint_width_mm", "joint_neck_mm", "joint_round_mm", "joint_edge_mm")},
    **{f"pieces.{k}": _FIXED for k in ("label_mm", "label_depth_mm")},
    **{f"position.{k}": "position.pin_mm and pin_height_mm: one point on a plate" for k in (
        "pin_top_mm", "pin_tip_mm", "clear_mm", "second_pin_mm", "second_pin_height_mm")},
    **{f"position.{k}": _QR for k in ("qr_quiet_modules", "qr_frame_mm", "qr_frame_height_mm", "qr_corner_height_mm")},
    **{f"position.{k}": _FIXED for k in ("qr_label", "qr_letters", "coordinates_full_width")},
    "features.rose_low_mm": "output.north_height_mm (half of it)", "features.rose_letter_mm": "features.rose_mm",
    **{f"features.{k}": "nothing: one north symbol, and the compass rose has 8 points, hollowed (16 December 2026)" for k in (
        "second_north_symbol", "rose_points", "rose_style")},
    "info.box_title_lines": _FIXED,
    "scale_bar.min_length_mm": _FIXED, "scale_bar.min_tick_spacing_mm": _FIXED, "scale_bar.tick_mm": "scale_bar.width_mm",
    "relief.max_levels": "relief.max_height_mm", "relief.low": _FIXED, "relief.mesh_mm": "relief.accuracy_mm",
    "letters.stem_gap_mm": "letters.gap_mm", "letters.space_mm": "letters.gap_mm", "letters.line_spacing_mm": "letters.height_mm",
    **{f"description.{k}": "description.overview (on or off)" for k in (
        "overview_near", "overview_cover", "overview_max_places", "overview_spread", "overview_only")},
    # Choices a later decision replaced (17 December 2026: "togli qualsiasi cosa obsoleta")
    "braille.dot_shape": "nothing: Braille dots are domes", "letters.style": "nothing: the letters have no serifs",
    "letters.legend_layout": "letters.legend_first: in the legend the two writings are one above the other",
    "position.pin_shape": "nothing: the point is a cone",
    "position.coordinates": "nothing: the coordinates are in the QR code and in description.txt, not on the plate",
    "position.qr_place": "nothing: the QR code goes where it takes least of the plate",
    "relief.shape": "nothing: the slopes are smooth",
    "info.layout": "info.box_from_mm (0 = always a box; wider than any plate = always strips)",
    "generalize.blend_frame": "nothing: the frame of meadow and wood follows the thin black lines of the map",
    "recognition.fill_rings_symbol": "class.fountain (switched off: the rings are full discs)",
}
RETIRED_TEXTURES = ("big_dots", "rings", "squares", "stripes")  # textures no class used any more (17 December 2026)
RETIRED_KINDS = ("rings", "squares")
STRIPS_MM = 10000.0  # info.box_from_mm for info.layout = "strip" in an older file: always strips


def _old_texture(v) -> bool:
    return v in RETIRED_TEXTURES or isinstance(v, dict) and v.get("kind") in RETIRED_KINDS


def without_retired(data: dict) -> dict:
    """Settings without those of earlier versions that are gone (``RETIRED``)."""
    out = {s: {k: v for k, v in body.items() if f"{s}.{k}" not in RETIRED} if isinstance(body, dict) else body
           for s, body in data.items()}
    if isinstance(out.get("pieces"), dict) and out["pieces"].get("joint") == "keys":
        del out["pieces"]["joint"]
    if isinstance(out.get("features"), dict) and out["features"].get("north_style") in OLD_NORTH_STYLES:
        del out["features"]["north_style"]
    layout = data["info"].get("layout") if isinstance(data.get("info"), dict) else None
    if layout in ("box", "strip"):  # info.layout of an older file: the same plate
        out["info"]["box_from_mm"] = 0.0 if layout == "box" else STRIPS_MM
    if isinstance(out.get("texture"), dict):
        out["texture"] = {n: {k: v for k, v in tx.items() if k != "line_mm"} if isinstance(tx, dict) else tx
                          for n, tx in out["texture"].items() if not (n in RETIRED_TEXTURES or _old_texture(tx))}
    for c in out.get("class", {}).values() if isinstance(out.get("class"), dict) else ():
        if isinstance(c, dict) and _old_texture(c.get("texture")):
            del c["texture"]  # the class's own texture
        if isinstance(c, dict) and "choices" in c:
            c["choices"] = [x for x in c["choices"] if x not in RETIRED_TEXTURES]
    return out


class SettingError(ValueError):
    """A setting that cannot be used: its message says which one and why."""


def load_config(
    path: str | Path | None = None,
    heights: str | Path | None = None,
    settings: list[str | Path | dict] | tuple = (),
    overrides: list[str] | tuple = (),
) -> Config:
    """Load a config file, then apply settings files (or what they say, already read) and ``--set`` overrides in order.
    ``heights`` (the tuner's file) is applied as the first settings file."""
    try:
        cfg = _load(Path(path or DEFAULT_CONFIG), ([heights] if heights else []) + list(settings), overrides)
    except (ValueError, TypeError) as e:
        raise SettingError(str(e)) from e
    i18n.set_language(cfg.language)  # every text from here on (Braille, legend, description) in this language
    return cfg


def _load(path: Path, settings: list, overrides: list[str] | tuple) -> Config:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    sources = [_shown(path)]
    for s in settings:
        if isinstance(s, dict):  # already read: the settings the app keeps with a map
            over, shown = s, "saved settings"
        else:
            p = resolve_settings(s)
            over, shown = tomllib.loads(p.read_text(encoding="utf-8")), _shown(p)
        over = without_retired(over)  # an older file: what it asked, where it still can
        _check_overlay(over, data, shown)
        data = _merge(data, over)
        sources.append(shown)
    for text in overrides:
        path_, value = parse_override(text)
        if ".".join(path_) in RETIRED:
            raise ValueError(f"--set {text}: there is no such setting any more. It follows from {RETIRED['.'.join(path_)]}"
                             if RETIRED[".".join(path_)] != _FIXED else f"--set {text}: no longer a setting, it is fixed now")
        if (path_, value) == (["pieces", "joint"], "keys"):
            raise ValueError(f"--set {text}: there are no butterfly keys any more: pieces.joint is one of {JOINTS}")
        if path_ == ["features", "north_style"] and value in OLD_NORTH_STYLES:
            raise ValueError(f"--set {text}: there is no such north any more: features.north_style is one of {NORTH_STYLES}")
        over = _nested(path_, value)
        _check_overlay(over, data, f"--set {text}")
        data = _merge(data, over)
        sources.append(f"--set {text}")
    return from_dict(data, sources)


def _section(kind, d: dict, name: str):
    known = {f.name for f in fields(kind)} - {"name"}
    unknown = set(d) - known
    if unknown:
        raise ValueError(f"unknown setting(s) in [{name}]: {', '.join(sorted(unknown))}. "
                         f"Known: {', '.join(sorted(known))}")
    return kind(**d)


TOP_SECTIONS = ("output", "size", "pieces", "info", "position", "scale_bar", "relief", "features", "smoothing", "generalize", "tactile", "validate",
                "recognition", "braille", "letters", "description", "app", "print", "texture", "class", "symbol")


def from_dict(data: dict, sources: list[str] | None = None) -> Config:
    data = without_retired(data)
    unknown = set(data) - set(TOP_SECTIONS)
    if unknown:
        raise ValueError(f"unknown section(s): {', '.join(sorted(unknown))}. Known: {', '.join(TOP_SECTIONS)}")
    out = _section(Output, data.get("output", {}), "output")
    library = {name: _texture(t, f"texture.{name}", name) for name, t in data.get("texture", {}).items()}
    classes = {name: _tactile_class(name, c, library) for name, c in data.get("class", {}).items()}
    classes.setdefault(NOT_SHOWN, TactileClass(NOT_SHOWN, "ignore", labels=(("en", "not to show"), ("it", "da non mostrare"))))
    for tc in classes.values():
        if tc.merge_into and (tc.merge_into not in classes or classes[tc.merge_into].role != "terrain"):
            raise ValueError(f"class {tc.name}: merge_into must name a terrain class, not {tc.merge_into!r}")
        if tc.same_as:
            target = classes.get(tc.same_as)
            if target is None or target.role == "ignore" or tc.role == "ignore" or tc.same_as == tc.name:
                raise ValueError(f"class {tc.name}: same_as must name another class shown on the model, "
                                 f"not {tc.same_as!r}")
            if target.same_as:
                raise ValueError(f"class {tc.name}: same_as names {tc.same_as}, which is itself joined to "
                                 f"{target.same_as}; join {tc.name} to {target.same_as} instead")
        if tc.legend_as and (tc.legend_as not in classes or classes[tc.legend_as].role not in ("terrain", "object")
                             or tc.legend_as == tc.name):
            raise ValueError(f"class {tc.name}: legend_as must name another class shown on the model, not {tc.legend_as!r}")
    rules = []
    for s in data.get("symbol", []):
        if set(s) - SYMBOL_KEYS:
            raise ValueError(f"symbol rule {s.get('isom', s)!r}: unknown key(s) {sorted(set(s) - SYMBOL_KEYS)}. "
                             f"Known: {', '.join(sorted(SYMBOL_KEYS))}")
        if s["class"] not in classes:
            raise ValueError(f"symbol rule uses undefined class {s['class']!r}")
        if s.get("kind", "any") not in RULE_KINDS:
            raise ValueError(f"symbol rule {s.get('isom', '?')!r}: kind must be one of {RULE_KINDS}, not {s['kind']!r}")
        rules.append(
            SymbolRule(
                cls=s["class"],
                isom=str(s.get("isom", "?")),
                kind=s.get("kind", "any"),
                rgb=tuple(s["rgb"]),
                rgb_tol=int(s.get("rgb_tol", 3)),
                min_width_mm=s.get("min_width_mm"),
                max_width_mm=s.get("max_width_mm"),
                min_extent_mm=s.get("min_extent_mm"),
                max_extent_mm=s.get("max_extent_mm"),
                dot_mm=s.get("dot_mm"),
                pitch_mm=s.get("pitch_mm"),
                vertical=bool(s.get("vertical", False)),
                dashed=None if s.get("dashed") is None else bool(s["dashed"]),
                marks_mm=s.get("marks_mm"),
                maker=str(s.get("maker", "")).strip(),
            )
        )
    smoothing = _section(Smoothing, data.get("smoothing", {}), "smoothing")
    if smoothing.line_join not in JOINS or smoothing.line_cap not in CAPS:
        raise ValueError(f"smoothing: line_join is one of {JOINS}, line_cap one of {CAPS}")
    if isinstance(out.max_triangles, bool) or not isinstance(out.max_triangles, int) or out.max_triangles < 0:
        raise ValueError(f"output.max_triangles is a whole number, 0 for no limit, not {out.max_triangles!r}")
    if out.width_mm != "auto" and not isinstance(out.width_mm, (int, float)):
        raise ValueError(f"output.width_mm is a number of mm or \"auto\", not {out.width_mm!r}")
    generalize_rules = _section(Generalize, data.get("generalize", {}), "generalize")
    if generalize_rules.narrow_texture not in NARROW_TEXTURE:
        raise ValueError(f"generalize.narrow_texture must be one of {NARROW_TEXTURE}, "
                         f"not {generalize_rules.narrow_texture!r}")
    if not 0 <= generalize_rules.cut_dot_share < 1:
        raise ValueError(f"generalize.cut_dot_share is a share from 0 to below 1, not {generalize_rules.cut_dot_share}")
    if not 0 < generalize_rules.narrow_texture_min_scale <= 1:
        raise ValueError("generalize.narrow_texture_min_scale is a share between 0 and 1, "
                         f"not {generalize_rules.narrow_texture_min_scale!r}")
    if not 0 < generalize_rules.border_height <= 1:
        raise ValueError("generalize.border_height is a share of the texture's height, above 0 and at most 1, "
                         f"not {generalize_rules.border_height!r}")
    cfg = Config(
        width_mm=0.0 if out.width_mm == "auto" else float(out.width_mm),
        base_mm=float(out.base_mm),
        classes=classes,
        heights_include_texture=bool(out.heights_include_texture),
        language=_language(out.language),
        rules=rules,
        tactile=_section(TactileRules, data.get("tactile", {}), "tactile"),
        braille=_braille(data.get("braille", {})),
        letters=_letters(data.get("letters", {})),
        features=_features(data.get("features", {})),
        smoothing=smoothing,
        generalize=generalize_rules,
        size=_size(data.get("size", {})),
        pieces=_pieces(data.get("pieces", {})),
        info=_info(data.get("info", {})),
        position=_position(data.get("position", {})),
        relief=_relief(data.get("relief", {})),
        scale_bar=_scale_bar(data.get("scale_bar", {})),
        validate=_section(CheckRules, data.get("validate", {}), "validate"),
        recognition=_recognition(data.get("recognition", {}), classes),
        description=_description(data.get("description", {})),
        app=_app(data.get("app", {})),
        textures=library,
        orientation_corner_mm=float(out.orientation_corner_mm),
        title=str(out.title),
        title_scale=bool(out.title_scale),
        title_skip=tuple(str(w).lower() for w in out.title_skip),
        map_scale=float(out.map_scale),
        read_map_scale=bool(out.read_map_scale),
        scale_from_name=bool(out.scale_from_name),
        north_height_mm=float(out.north_height_mm),
        window_edge_mm=float(out.window_edge_mm),
        window_edge_height_mm=float(out.window_edge_height_mm),
        top_skin_mm=float(out.top_skin_mm),
        legend_max_height_mm=float(out.legend_max_height_mm),
        max_triangles=int(out.max_triangles),
        split_over_max=bool(out.split_over_max),
        legend_min_area_mm2=float(out.legend_min_area_mm2),
        printer=_print(data.get("print", {})),
        sources=list(sources or []),
    )
    return fit_to_printer(cfg)


def _print(d: dict) -> PrintRules:
    pr = _section(PrintRules, d, "print")
    if min(pr.nozzle_mm, pr.layer_mm, pr.min_raised_nozzles, pr.min_groove_nozzles, pr.min_floor_mm) <= 0 or pr.edge_layers < 0:
        raise ValueError("print: nozzle_mm, layer_mm, min_raised_nozzles, min_groove_nozzles and min_floor_mm are above 0, "
                         "edge_layers is not negative")
    return pr


def fit_to_printer(cfg: Config) -> Config:
    """The settings made printable with ``[print]``: dots, ridges and the gaps between them
    at least ``min_raised_mm`` wide, grooves ``min_groove_mm``, every height a whole number of
    layers. What changed is listed in ``cfg.printer_notes``."""
    pr, notes = cfg.printer, []

    def h(v: float, what: str) -> float:
        out = pr.whole(v)
        if abs(out - v) > 1e-6:
            notes.append(f"{what}: {v:g} -> {out:g} mm")
        return out

    def tex(t: Texture | None, what: str) -> Texture | None:
        if t is None:
            return None
        least = pr.least(t.kind)
        size = round(max(t.size_mm, least), 6)
        if t.edge == "dome":  # domes: their flat tops min_raised_mm wide and that far apart, a groove between their feet
            pitch = round(max(t.pitch_mm, size + pr.min_groove_mm, 2 * pr.min_raised_mm), 6)
        else:
            pitch = round(max(t.pitch_mm, size + (least if t.kind in RIDGES else pr.min_raised_mm)), 6)
        node = round(max(t.node_mm, pr.min_raised_mm), 6) if t.node_mm > 0 else 0.0  # a node is a dot
        wide = max(t.pitch_wide_mm, pitch) if t.pitch_wide_mm > 0 else 0.0
        saddle = round(max(t.saddle_mm, pr.min_ridge_mm), 6) if t.saddle_mm > 0 else 0.0
        new = replace(t, size_mm=size, pitch_mm=pitch, node_mm=node, saddle_mm=saddle, height_mm=pr.whole(t.height_mm), pitch_wide_mm=wide)
        if new != t:
            notes.append(f"{what}: " + ", ".join(f"{k} {getattr(t, k):g} -> {getattr(new, k):g} mm"
                                                 for k in ("size_mm", "pitch_mm", "pitch_wide_mm", "node_mm", "saddle_mm", "height_mm")
                                                 if getattr(t, k) != getattr(new, k)))
        return new

    library = {name: tex(t, f"texture.{name}") for name, t in cfg.textures.items()}
    classes = {}
    for name, tc in cfg.classes.items():
        named = tc.texture is not None and tc.texture.name in library
        texture = library[tc.texture.name] if named else tex(tc.texture, f"class.{name}.texture")
        classes[name] = replace(tc, height_mm=h(tc.height_mm, f"class.{name}.height_mm"), texture=texture,
                                dome_height_mm=h(tc.dome_height_mm, f"class.{name}.dome_height_mm") if tc.domes_mm else tc.dome_height_mm)
    pos = cfg.position
    cfg.position = replace(pos, pin_height_mm=h(pos.pin_height_mm, "position.pin_height_mm"),
                           qr_height_mm=h(pos.qr_height_mm, "position.qr_height_mm"))
    cfg.scale_bar = replace(cfg.scale_bar, height_mm=h(cfg.scale_bar.height_mm, "scale_bar.height_mm"))
    cfg.letters = replace(cfg.letters, relief_mm=h(cfg.letters.relief_mm, "letters.relief_mm"))
    if not pr.cut_domes:
        cfg.braille = replace(cfg.braille, dot_height_mm=h(cfg.braille.dot_height_mm, "braille.dot_height_mm"))
    cfg.north_height_mm = h(cfg.north_height_mm, "output.north_height_mm")
    cfg.window_edge_height_mm = h(cfg.window_edge_height_mm, "output.window_edge_height_mm")
    cfg.textures, cfg.classes, cfg.printer_notes = library, classes, notes
    return cfg


def _scale_bar(d: dict) -> ScaleBarRules:
    b = _section(ScaleBarRules, d, "scale_bar")
    if min(b.max_length_mm, b.height_mm, b.width_mm) <= 0:
        raise ValueError("every size in [scale_bar] must be above 0")
    if b.min_length_mm > b.max_length_mm:
        raise ValueError(f"scale_bar.max_length_mm is at least {b.min_length_mm:g} mm, not {b.max_length_mm:g}")
    if isinstance(b.parts, bool) or not isinstance(b.parts, int) or b.parts < 0:
        raise ValueError(f"scale_bar.parts is a whole number, 0 for a round distance with its own ticks, not {b.parts!r}")
    return b


def _size(d: dict) -> SizeRules:
    s = _section(SizeRules, d, "size")
    bed = s.bed_mm
    if isinstance(bed, (list, tuple)) and len(bed) == 1:
        bed = bed[0]
    if isinstance(bed, bool) or not (isinstance(bed, (int, float)) or (
            isinstance(bed, (list, tuple)) and len(bed) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in bed))):
        raise ValueError(f"size.bed_mm is the printer's bed in mm: one number, or [width, depth], not {s.bed_mm!r}")
    bed = float(bed) if isinstance(bed, (int, float)) else (float(bed[0]), float(bed[1]))
    if min(bed if isinstance(bed, tuple) else (bed,)) <= 0:
        raise ValueError(f"size.bed_mm must be above 0, not {s.bed_mm!r}")
    if not 0 <= s.min_map_share < 1:
        raise ValueError(f"size.min_map_share is 0 or more and less than 1, not {s.min_map_share:g}")
    return replace(s, bed_mm=bed)


def _pieces(d: dict) -> PieceRules:
    r = _section(PieceRules, d, "pieces")
    if r.joint not in JOINTS:
        raise ValueError(f"pieces.joint is one of {', '.join(JOINTS)}, not {r.joint!r}")
    if isinstance(r.joints_per_cut, bool) or not isinstance(r.joints_per_cut, int) or r.joints_per_cut < 0:
        raise ValueError(f"pieces.joints_per_cut is a whole number, 0 or more, not {r.joints_per_cut!r}")
    if r.joint_mm < JOINT_LEAST_MM or r.joint_gap_mm < 0:
        raise ValueError(f"pieces.joint_mm is at least {JOINT_LEAST_MM:g} mm (a smaller tab breaks), joint_gap_mm 0 or more")
    if r.joint_width_mm - r.joint_neck_mm <= 2 * r.joint_gap_mm:
        raise ValueError(f"pieces.joint_gap_mm is less than {(r.joint_width_mm - r.joint_neck_mm) / 2:g} mm for tabs of "
                         f"{r.joint_mm:g} mm: with more play the tab slips out")
    if min(r.margin_mm, r.move_mm) < 0:
        raise ValueError("pieces: margin_mm and move_mm are 0 or more")
    return r


def _info(d: dict) -> InfoRules:
    r = _section(InfoRules, d, "info")
    if r.corner not in CORNERS:
        raise ValueError(f"info.corner is \"top_left\", \"top_right\", \"bottom_left\" or \"bottom_right\", not {r.corner!r}")
    if r.box_from_mm < 0 or r.box_width_mm < 0 or r.gap_mm < 0:
        raise ValueError("info.box_from_mm, box_width_mm and gap_mm are 0 or more")
    if r.pad_mm <= 0:
        raise ValueError("info.pad_mm is above 0")
    return r


def _relief(d: dict) -> ReliefRules:
    r = _section(ReliefRules, d, "relief")
    if r.step_mm <= 0 or r.max_height_mm < r.step_mm:
        raise ValueError("relief.step_mm must be above 0 and relief.max_height_mm at least as much")
    if min(r.round_mm, r.bank_mm) < 0 or r.accuracy_mm <= 0:
        raise ValueError("relief.round_mm and relief.bank_mm must be 0 or more, relief.accuracy_mm above 0")
    context = tuple(float(v) for v in r.context_mm)
    if len(context) not in (0, 4) and (len(context) < 6 or len(context) % 2):
        raise ValueError("relief.context_mm is a rectangle (x0, y0, x1, y1), a polygon (x, y pairs) or [] (the window)")
    return ReliefRules(**{**asdict(r), "classes": tuple(r.classes), "context_mm": context})


def _features(d: dict) -> Features:
    f = _section(Features, d, "features")
    if min(f.rose_mm, f.legend_frame_mm) <= 0:
        raise ValueError("features.rose_mm and legend_frame_mm are above 0")
    if f.map_edge not in MAP_EDGES:
        raise ValueError(f"features.map_edge is \"margins\" or \"none\", not {f.map_edge!r}")
    if f.north_style not in NORTH_STYLES:
        raise ValueError(f"features.north_style is one of {NORTH_STYLES}, not {f.north_style!r}")
    return f


def _position(d: dict) -> PositionRules:
    pr = _section(PositionRules, d, "position")
    if pr.auto not in AUTO_POINTS:
        raise ValueError(f"position.auto is \"middle\" or \"none\", not {pr.auto!r}")
    if not 0 <= pr.auto_map_share < 1:
        raise ValueError(f"position.auto_map_share is 0 or more and less than 1, not {pr.auto_map_share:g}")
    if min(pr.pin_mm, pr.pin_height_mm) <= 0:
        raise ValueError("position.pin_mm and pin_height_mm (the cone) are above 0")
    if not 0 < pr.blank_share <= 1:
        raise ValueError(f"position.blank_share is above 0 and at most 1, not {pr.blank_share:g}")
    if abs(pr.north_deg) > 45:
        raise ValueError(f"position.north_deg is between -45 and 45, not {pr.north_deg:g}")
    if "{lat}" not in pr.qr_link or "{lon}" not in pr.qr_link:
        raise ValueError("position.qr_link must contain {lat} and {lon}")
    if min(pr.qr_module_mm, pr.qr_height_mm) <= 0:
        raise ValueError("position.qr_module_mm and qr_height_mm (the QR code) are above 0")
    return pr


def _description(d: dict) -> DescriptionRules:
    r = _section(DescriptionRules, d, "description")
    if r.style not in DESCRIPTION_STYLES:
        raise ValueError(f"description.style is \"full\" or \"short\", not {r.style!r}")
    return r


def _app(d: dict) -> AppRules:
    r = _section(AppRules, d, "app")
    if r.start_shape not in START_SHAPES:
        raise ValueError(f"app.start_shape is fixed, rect or poly, not {r.start_shape!r}")
    if r.settings_level not in SETTINGS_LEVELS:
        raise ValueError(f"app.settings_level is basic or advanced, not {r.settings_level!r}")
    if r.start_preset not in START_PRESETS:
        raise ValueError(f"app.start_preset is simple or detailed, not {r.start_preset!r}")
    if not r.map_folders or min(r.keep_builds, r.max_pages, r.first_symbols) < 1:
        raise ValueError("app.map_folders needs at least one folder; app.keep_builds, app.max_pages and app.first_symbols are at least 1")
    if r.announce_every_s < 0:
        raise ValueError(f"app.announce_every_s is 0 (never) or more seconds, not {r.announce_every_s}")
    if r.interface_language and r.interface_language not in i18n.languages():
        raise ValueError(f"app.interface_language is empty or one of {', '.join(i18n.languages())}, not {r.interface_language!r}")
    return replace(r, map_folders=tuple(r.map_folders))


def _language(code) -> str:
    if str(code) not in i18n.languages():
        raise ValueError(f"output.language is one of {', '.join(i18n.languages())}, not {code!r}")
    return str(code)


def _braille(d: dict) -> BrailleSpec:
    return _section(BrailleSpec, d, "braille")


def _letters(d: dict) -> LetterSpec:
    spec = _section(LetterSpec, d, "letters")
    if spec.show not in LETTERS_SHOW:
        raise ValueError(f"letters.show must be one of {LETTERS_SHOW}, not {spec.show!r}")
    if spec.legend_first not in LEGEND_FIRST:
        raise ValueError(f"letters.legend_first must be one of {LEGEND_FIRST}, not {spec.legend_first!r}")
    if not 0 < spec.stroke_mm <= spec.height_mm / 4 or spec.relief_mm <= 0:
        raise ValueError("letters: stroke_mm is above 0 and at most a quarter of height_mm, relief_mm is above 0")
    if spec.gap_mm < 0:
        raise ValueError("letters.gap_mm is not negative")
    if spec.legend_height_mm <= 0 or spec.edge_layers < 0:
        raise ValueError("letters: legend_height_mm is above 0, edge_layers is not negative")
    return spec


def _recognition(d: dict, classes: dict) -> Recognition:
    rec = _section(Recognition, d, "recognition")
    s = rec.size_scale
    if s != "auto" and (isinstance(s, bool) or not isinstance(s, (int, float)) or s <= 0):
        raise ValueError(f"recognition.size_scale is a positive number or \"auto\", not {s!r}")
    w = rec.outline_width_mm
    if w != "auto" and (isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0):
        raise ValueError(f"recognition.outline_width_mm is 0, a positive number or \"auto\", not {w!r}")
    if rec.outline_margin < 1 or min(rec.path_dash_width, rec.path_dash_mm, rec.dashed_gap_mm) < 0:
        raise ValueError("recognition: outline_margin is at least 1, path_dash_width, path_dash_mm and dashed_gap_mm are not negative")
    if not 0 < rec.max_unknown_share <= 1:
        raise ValueError(f"recognition.max_unknown_share is above 0 and at most 1, not {rec.max_unknown_share:g}")
    if min(rec.fill_rings_max_mm, rec.symbol_disc_mm) < 0:
        raise ValueError("recognition.fill_rings_max_mm and recognition.symbol_disc_mm must be 0 or more")
    if rec.blank_width_mm <= 0:
        raise ValueError(f"recognition.blank_width_mm is above 0, not {rec.blank_width_mm:g}")
    if rec.stairs_min_steps < 2 or min(rec.stairs_max_step_mm, rec.stairs_max_gap_mm) <= 0:
        raise ValueError("recognition: stairs_min_steps is at least 2, stairs_max_step_mm and stairs_max_gap_mm above 0")
    if rec.cliff_tags_min < 2 or min(rec.cliff_tags_max_mm, rec.cliff_tags_max_gap_mm) <= 0:
        raise ValueError("recognition: cliff_tags_min is at least 2, cliff_tags_max_mm and cliff_tags_max_gap_mm above 0")
    sym = classes.get(FOUNTAIN)
    if sym is not None and sym.role == "object" and sym.shape and sym.size_mm <= (2 * sym.min_width_mm if sym.feel == "basin" else 0):
        raise ValueError("class.fountain: size_mm is above 0 (with feel = \"basin\", larger than twice min_width_mm, its rim)")
    if rec.stairs_ground and (rec.stairs_ground not in classes or classes[rec.stairs_ground].role != "terrain"):
        raise ValueError(f"recognition.stairs_ground is a ground class or \"\", not {rec.stairs_ground!r}")
    return Recognition(**{**asdict(rec), "fill_rings": tuple(rec.fill_rings), "stairs_from": tuple(rec.stairs_from),
                          "cliff_tags_from": tuple(rec.cliff_tags_from),
                          "known": tuple(_known(k, classes) for k in d.get("known", ()))})


def _texture(t: dict, where: str, name: str = "") -> Texture:
    tex = _section(Texture, t, where)
    if tex.kind not in TEXTURE_KINDS:
        raise ValueError(f"{where}: kind must be one of {TEXTURE_KINDS}, not {tex.kind!r}")
    if tex.edge not in EDGES:
        raise ValueError(f"{where}: edge must be one of {EDGES}, not {tex.edge!r}")
    if tex.edge == "dome" and tex.kind != "dots":
        raise ValueError(f"{where}: edge = \"dome\" is for dots (kind = \"dots\"), not {tex.kind!r}")
    if tex.node_mm < 0 or (tex.node_mm and tex.kind != "crosshatch"):
        raise ValueError(f"{where}: node_mm is for crossed ridges (kind = \"crosshatch\"), 0 or more, not {tex.node_mm:g}")
    if tex.saddle_mm < 0 or (tex.saddle_mm and tex.kind != "dots"):
        raise ValueError(f"{where}: saddle_mm joins dots (kind = \"dots\"), 0 or more, not {tex.saddle_mm:g}")
    if min(tex.pitch_mm, tex.size_mm, tex.height_mm) <= 0 or tex.pitch_mm <= tex.size_mm:
        raise ValueError(f"{where}: pitch_mm, size_mm and height_mm must be above 0, and pitch_mm larger than "
                         f"size_mm (pitch {tex.pitch_mm:g}, size {tex.size_mm:g}, height {tex.height_mm:g})")
    if tex.pitch_wide_mm < 0 or not 0 <= tex.wide_from_mm <= tex.wide_to_mm:
        raise ValueError(f"{where}: pitch_wide_mm is 0 or more, wide_from_mm 0 or more and at most wide_to_mm")
    return Texture(**{**asdict(tex), "name": name})


CLASS_KEYS = {"role", "enabled", "merge_into", "height_mm", "min_width_mm", "label", "texture", "merge_gaps",
              "shape", "size_mm", "colour", "profile", "same_as", "group", "border_mm", "feel", "pitch_mm", "notches",
              "notch_mm", "domes_mm", "dome_size_mm", "dome_height_mm", "choices", "legend_as", "edge_mm", "texture_gap_mm"}
PROFILES = ("flat", "dome")
FEELS = ("", "steps", "basin", "beads")


def _tactile_class(name: str, c: dict, library: dict[str, Texture]) -> TactileClass:
    unknown = set(c) - CLASS_KEYS
    if unknown:
        raise ValueError(f"unknown setting(s) in [class.{name}]: {', '.join(sorted(unknown))}. "
                         f"Known: {', '.join(sorted(CLASS_KEYS))}")
    role = c.get("role", "ignore")
    if role not in ROLES:
        raise ValueError(f"class {name}: role must be one of {ROLES}, not {role!r}")
    tex = c.get("texture")
    if isinstance(tex, dict):
        texture = _texture(tex, f"class.{name}.texture")
    elif tex in (None, "", "none"):
        texture = None
    elif tex in library:
        texture = library[tex]
    else:
        raise ValueError(f"class {name}: unknown texture {tex!r} "
                         f"(library: {', '.join(sorted(library)) or 'empty'}; or none)")
    shape = str(c.get("shape", ""))
    shape = "" if shape == "as_drawn" else shape
    if shape and shape not in SHAPES:
        raise ValueError(f"class {name}: shape must be one of {SHAPES} or as_drawn, not {shape!r}")
    profile = str(c.get("profile", "flat"))
    if profile not in PROFILES:
        raise ValueError(f"class {name}: profile must be one of {PROFILES}, not {profile!r}")
    group = str(c.get("group", ""))
    if group and group not in CLASS_GROUPS:
        raise ValueError(f"class {name}: group must be one of {CLASS_GROUPS}, not {group!r}")
    feel = str(c.get("feel", ""))
    if feel not in FEELS:
        raise ValueError(f"class {name}: feel must be one of {FEELS[1:]} or empty, not {feel!r}")
    border = float(c.get("border_mm", 0.0))
    if border < 0:
        raise ValueError(f"class {name}: border_mm must be 0 (no border) or more, not {border:g}")
    for key in ("edge_mm", "texture_gap_mm"):
        if float(c.get(key, 0.0)) < 0:
            raise ValueError(f"class {name}: {key} is 0 or more, not {float(c[key]):g}")
    if feel == "beads" and not 0 < float(c.get("pitch_mm", 0.0)) <= float(c.get("size_mm", 0.0)):
        raise ValueError(f"class {name}: feel = \"beads\" needs size_mm (each dome) and pitch_mm above 0 and at most size_mm, "
                         "so that the domes touch")
    if float(c.get("domes_mm", 0.0)) < 0 or int(c.get("notches", 0)) < 0:
        raise ValueError(f"class {name}: domes_mm and notches are 0 (none) or more")
    choices = tuple(str(x) for x in c.get("choices", ()))
    label = c.get("label", "")
    if isinstance(label, dict):
        labels, label = tuple(sorted((str(k), str(v)) for k, v in label.items())), ""
    else:
        labels, label = (), str(label)
    return TactileClass(
        name,
        role,
        float(c.get("height_mm", 0.0)),
        float(c.get("min_width_mm", 0.0)),
        label,
        texture,
        bool(c.get("merge_gaps", True)),
        shape,
        float(c.get("size_mm", 0.0)),
        tuple(c["colour"]) if "colour" in c else None,
        bool(c.get("enabled", True)),
        str(c.get("merge_into", "")),
        profile,
        labels,
        group,
        border,
        str(c.get("same_as", "")),
        feel,
        float(c.get("pitch_mm", 0.0)),
        int(c.get("notches", 0)),
        float(c.get("notch_mm", 0.8)),
        float(c.get("domes_mm", 0.0)),
        float(c.get("dome_size_mm", 2.5)),
        float(c.get("dome_height_mm", 1.2)),
        choices,
        float(c.get("edge_mm", 0.0)),
        str(c.get("legend_as", "")),
        float(c.get("texture_gap_mm", 0.0)),
    )


# ----------------------------------------------------------------------------- writing


def _texture_dict(t: Texture) -> dict:
    d = asdict(t)
    d.pop("name")
    return d


# What settings_dict leaves out of a class when it is empty...
EMPTY = {"merge_into": "", "same_as": "", "group": "", "border_mm": 0.0, "edge_mm": 0.0, "feel": "", "domes_mm": 0.0,
         "legend_as": "", "choices": []}


@cache
def _default_classes() -> dict:
    return tomllib.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))["class"]


def settings_dict(cfg: Config) -> dict:
    """Every setting a build used, in the settings-file layout (without symbol rules)."""
    classes = {}
    for name, tc in cfg.classes.items():
        if name == NOT_SHOWN:
            continue  # every config has it
        if tc.role == "ignore":
            classes[name] = {"role": "ignore"}
            continue
        d = {"role": tc.role, "enabled": tc.enabled, "height_mm": tc.height_mm}
        if tc.merge_into:
            d["merge_into"] = tc.merge_into
        if tc.same_as:
            d["same_as"] = tc.same_as
        if tc.group:
            d["group"] = tc.group
        if tc.border_mm:
            d["border_mm"] = tc.border_mm
        if tc.edge_mm:
            d["edge_mm"] = tc.edge_mm
        if tc.role == "terrain":  # 0 too: a file is read over config/default.toml, where it may be more
            d["texture_gap_mm"] = tc.texture_gap_mm
        if tc.role == "terrain" or tc.texture:
            d["texture"] = (tc.texture.name or _texture_dict(tc.texture)) if tc.texture else "none"
        if tc.role == "object":
            d.update(shape=tc.shape or "as_drawn", size_mm=tc.size_mm, min_width_mm=tc.min_width_mm,
                     merge_gaps=tc.merge_gaps, profile=tc.profile)
            if tc.feel:
                d["feel"] = tc.feel
            if tc.feel == "beads":
                d["pitch_mm"] = tc.pitch_mm
            if tc.feel == "basin":
                d.update(notches=tc.notches, notch_mm=tc.notch_mm)
        if tc.domes_mm:
            d.update(domes_mm=tc.domes_mm, dome_size_mm=tc.dome_size_mm, dome_height_mm=tc.dome_height_mm)
        if tc.choices:
            d["choices"] = list(tc.choices)
        if tc.legend_as:
            d["legend_as"] = tc.legend_as
        d["label"] = dict(tc.labels) if tc.labels else tc.legend_label
        if tc.colour:
            d["colour"] = list(tc.colour)
        # ...but not where config/default.toml has something there: the file is read over it, and would bring it back.
        there = _default_classes().get(name, {})
        d.update({k: v for k, v in EMPTY.items() if k not in d and there.get(k, v) != v})
        classes[name] = d
    return {
        "output": {
            "width_mm": round(cfg.width_mm, 3) if cfg.width_mm else "auto", "base_mm": cfg.base_mm,
            "heights_include_texture": cfg.heights_include_texture, "language": cfg.language,
            "top_skin_mm": cfg.top_skin_mm, "north_height_mm": cfg.north_height_mm,
            "window_edge_mm": cfg.window_edge_mm, "window_edge_height_mm": cfg.window_edge_height_mm,
            "orientation_corner_mm": cfg.orientation_corner_mm, "title": cfg.title, "title_scale": cfg.title_scale,
            "title_skip": list(cfg.title_skip),
            "map_scale": cfg.map_scale,
            "read_map_scale": cfg.read_map_scale, "scale_from_name": cfg.scale_from_name,
            "legend_max_height_mm": cfg.legend_max_height_mm,
            "max_triangles": cfg.max_triangles, "split_over_max": cfg.split_over_max,
            "legend_min_area_mm2": cfg.legend_min_area_mm2,
        },
        "size": {**asdict(cfg.size), "bed_mm": list(cfg.size.bed_mm) if isinstance(cfg.size.bed_mm, tuple) else cfg.size.bed_mm},
        "pieces": asdict(cfg.pieces),
        "info": asdict(cfg.info),
        "position": asdict(cfg.position),
        "relief": {**asdict(cfg.relief), "classes": list(cfg.relief.classes), "context_mm": list(cfg.relief.context_mm)},
        "scale_bar": asdict(cfg.scale_bar),
        "features": asdict(cfg.features),
        "smoothing": asdict(cfg.smoothing),
        "generalize": {**asdict(cfg.generalize), "no_texture_on_lines": list(cfg.generalize.no_texture_on_lines),
                       "blend_classes": list(cfg.generalize.blend_classes),
                       "join_small_classes": list(cfg.generalize.join_small_classes)},
        "tactile": asdict(cfg.tactile),
        "validate": asdict(cfg.validate),
        "recognition": {**asdict(cfg.recognition), "fill_rings": list(cfg.recognition.fill_rings),
                        "stairs_from": list(cfg.recognition.stairs_from),
                        "cliff_tags_from": list(cfg.recognition.cliff_tags_from),
                        "known": [k.as_dict() for k in cfg.recognition.known]},
        "braille": asdict(cfg.braille),
        "letters": asdict(cfg.letters),
        "description": asdict(cfg.description),
        "app": {**asdict(cfg.app), "map_folders": list(cfg.app.map_folders)},
        "print": asdict(cfg.printer),
        "texture": {name: _texture_dict(t) for name, t in cfg.textures.items()},
        "class": classes,
    }


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"cannot write {v!r} as TOML")


def to_toml(data: dict, header: str = "") -> str:
    """Write a settings dict (sections of scalars; ``texture`` and ``class`` hold one
    section per name) as TOML."""
    lines = [f"# {h}" if h else "#" for h in header.splitlines()]
    for section, body in data.items():
        nested = section in ("texture", "class")
        for name, values in (body.items() if nested else [(None, body)]):
            lines += ["", f"[{section}.{name}]" if nested else f"[{section}]"]
            lines += [f"{k} = {_toml_value(v)}" for k, v in values.items()]
    return "\n".join(lines).lstrip("\n") + "\n"
