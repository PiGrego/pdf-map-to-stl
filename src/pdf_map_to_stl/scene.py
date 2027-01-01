"""Step 1: read a vector map PDF into an ordered list of painted primitives.

A *primitive* is what one PDF paint operation leaves on the page: a polygon (in PDF
points), already cut by the clip paths it is drawn inside and by the working area
(the page, or a crop of it), plus its colour and stroke width.

One special case matters for orienteering maps: area patterns such as ISOM 402
("open land with scattered trees") are exported as a regular grid of small dots,
trimmed by a clip path that is exactly the area's outline. Such a *dot screen*
becomes a single ``dots`` primitive whose polygon is that clip outline. Some exports
put dots inside a clip as large as the whole map: rows of dots (rows of trees, dotted
lines) or scattered dots. When the dots cover clearly less than their clip outline,
they are not a screen: each dot is a fill of its own, as if it had no clip
(``DOT_REACH``, ``DOT_COVER_SHARE``).

Coordinates: PDF points (1/72 inch) in PyMuPDF's page frame, origin at the top-left
of the page, y pointing down. This is the same frame PyMuPDF renders in, so no
calibration between vectors and pixels is ever needed.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path

import numpy as np
import pymupdf
import shapely
from scipy.spatial import cKDTree
from shapely import affinity, make_valid
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry

from . import i18n
from .geometry import CURVE_STEP_PT, areal, centerlines, fill_geometry, stroke_geometry

PT_TO_MM = 25.4 / 72.0

# A clip path counts as a dot screen when everything drawn inside it is at least this
# many fills of one colour and (within this relative spread) one size.
MIN_SCREEN_DOTS = 16
SCREEN_SIZE_TOLERANCE = 0.05
# The area a dot pattern covers: within this many dot distances of a dot. Dots that cover
# less than this share of their clip outline are a row of dots (or a scattered set), not
# an area filled to its outline: each dot is then a fill of its own.
DOT_REACH = 0.75
DOT_COVER_SHARE = 0.9
MARK_MM = 2.0  # a mark on a line (the mast of a power line) is at most so long
FRAME_SHARE = 0.9  # a line that goes round this much of the sheet, both ways, is a frame (Scene.frames)
PAST_MM = 0.01  # a window past the page by less than this is on it: its numbers are rounded
LONG_LINE_MM = 40.0  # straight lines at least so long are kept apart for the whole page (Scene.long_lines): north lines are

Rect = tuple[float, float, float, float]
# A window on the page, in mm from its top-left corner: 4 numbers are a rectangle (two
# opposite corners), 6 or more are a polygon (x, y of each corner, in order).
Window = tuple[float, ...]


@dataclass
class Primitive:
    seqno: float  # paint order; later paints cover earlier ones
    kind: str  # "fill" | "stroke" | "dots" | "pattern" (an area filled with a repeated tile)
    rgb: tuple[int, int, int]
    geom: BaseGeometry  # painted area, clipped, in PDF points
    extent_mm: float  # longest side of the source path's bounding box
    width_mm: float = 0.0  # stroke width (strokes only)
    dot_mm: float = 0.0  # dot diameter (dot screens only)
    pitch_mm: float = 0.0  # distance between dots (dot screens only)
    blend: str = "Normal"  # PDF blend mode of the enclosing group
    lines: list[LineString] = field(default_factory=list)  # stroke centrelines, unclipped
    dashed: bool = False  # a stroke drawn in dashes by the PDF itself (``geom`` and ``lines`` are the whole line)
    marks_mm: float = 0.0  # a line that has marks on it (the masts of a power line): their width; 0 = none (``_marks``)


@dataclass
class Scene:
    path: Path
    page_number: int
    page_rect: Rect  # working area in PDF points: the page, or the bounding box of the window
    primitives: list[Primitive]  # sorted by paint order
    stats: dict
    window: BaseGeometry | None = None  # the window itself (rectangle or polygon), PDF points
    page_origin: tuple[float, float] = (0.0, 0.0)  # top-left corner of the page, PDF points
    maker: str = ""  # the program that made the PDF: its Creator and Producer (symbol rules with a maker)
    no_driveways: bool = False  # the sheet says the ways to the houses were left out (OpenOrienteeringMap, "Show driveways" off)
    long_lines: list[Primitive] = field(default_factory=list)  # the long straight lines of the whole page, whatever the window
    frames: list[Primitive] = field(default_factory=list)  # the lines that go round the whole sheet, whatever the window
    blank_share: float = 0.0  # the part of the window that is blank paper round the map (paper.py), or past the page: then ``window`` is the map's edge

    def page_point(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        """A point given in mm from the page's top-left corner (like --crop), in PDF points."""
        return self.page_origin[0] + x_mm / PT_TO_MM, self.page_origin[1] + y_mm / PT_TO_MM

    @property
    def area(self) -> BaseGeometry:
        """The part of the page that is converted."""
        return self.window if self.window is not None else box(*self.page_rect)

    @property
    def is_polygon(self) -> bool:
        return self.window is not None and self.window.area < box(*self.page_rect).area * (1 - 1e-9)

    @property
    def width_pt(self) -> float:
        return self.page_rect[2] - self.page_rect[0]

    @property
    def height_pt(self) -> float:
        return self.page_rect[3] - self.page_rect[1]


# ----------------------------------------------------------------------------- public


# "1:5000", "1 : 4 000", "1:10.000" printed on the page (title block, legend)
_SCALE_TEXT = re.compile(r"(?<![\d.,])1\s*:\s*(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+|\d{3,6})(?!,?\d)")


def read_map_scale(pdf_path: str | Path, page_number: int = 0) -> float:
    """The map scale printed on the page ("Scala 1: 5000" gives 5000), or 0 if the page
    states none, or more than one."""
    with pymupdf.open(pdf_path) as doc:
        text = doc[page_number].get_text()
    found = {int(re.sub(r"\D", "", m)) for m in _SCALE_TEXT.findall(text)}
    found = {v for v in found if 500 <= v <= 100_000}
    return float(found.pop()) if len(found) == 1 else 0.0


# A page whose images cover at least this share of it is a picture when only a few shapes are
# drawn in colour on it (a frame, a title): a vector map draws thousands (16 December 2026: the
# fewest on nine club maps were 2278; a printed raster of Granaglione had one white rectangle).
PICTURE_SHARE = 0.5
PICTURE_FEW_SHAPES = 200


def check_pdf(pdf: str | Path | bytes, page_number: int = 0, name: str = "") -> None:
    """A clear message, in the user's language, when the file cannot be read as a map: not a
    PDF, locked with a password, or without that page (``page_number`` counts from 0).
    ``pdf``: its path, or its content (an upload, named ``name``)."""
    name = name or ("" if isinstance(pdf, bytes) else Path(pdf).name)
    try:
        doc = pymupdf.open(stream=pdf, filetype="pdf") if isinstance(pdf, bytes) else pymupdf.open(pdf)
    except Exception as e:  # PyMuPDF raises several kinds for a damaged or foreign file
        raise i18n.Problem("pipeline.not_a_pdf", name=name) from e
    with doc:
        if doc.needs_pass:
            raise i18n.Problem("pipeline.locked", name=name)
        if not 0 <= page_number < doc.page_count:
            raise i18n.Problem("pipeline.no_page", page=page_number, count=doc.page_count, last=doc.page_count - 1)


def image_only(pdf_path: str | Path, page_number: int = 0) -> bool:
    """True when the page is only a picture (a scan, a map exported as an image, or printed
    to PDF as one): it holds images and nothing, or almost nothing, drawn in colour, so there
    is nothing to convert."""
    with pymupdf.open(pdf_path) as doc:
        return _is_picture(doc[page_number])


def _is_picture(page: pymupdf.Page, drawings: list | None = None) -> bool:
    """``drawings``: the page's drawings, when they are already read (they take a second on a
    large map)."""
    info = page.get_image_info()
    if not info:
        return False
    covered = sum((pymupdf.Rect(i["bbox"]) & page.rect).get_area() for i in info)
    large = covered >= PICTURE_SHARE * page.rect.width * page.rect.height
    allowed = PICTURE_FEW_SHAPES if large else 1  # a small image (a logo): the page is a picture only if nothing is coloured
    coloured = 0
    for d in page.get_cdrawings() if drawings is None else drawings:
        if not (_white_or_none(d.get("fill")) and _white_or_none(d.get("color"))):
            coloured += 1
            if coloured >= allowed:
                return False
    return True


def _white_or_none(colour) -> bool:
    """No colour, or white: grey 1, RGB (1, 1, 1), CMYK (0, 0, 0, 0)."""
    if not colour:
        return True
    return max(colour) < 0.05 if len(colour) == 4 else min(colour) > 0.95


def page_size_mm(pdf_path: str | Path, page_number: int = 0) -> tuple[float, float]:
    """Width and height of the page as it is shown (rotation applied), in mm."""
    with pymupdf.open(pdf_path) as doc:
        r = doc[page_number].rect
    return r.width * PT_TO_MM, r.height * PT_TO_MM


def window_pt(page_rect, crop_mm: Window | None) -> BaseGeometry:
    """The window in PDF points, clipped to the page: the whole page, a rectangle
    (4 numbers) or a polygon (6 or more), in mm from the page's top-left corner."""
    page = box(*page_rect)
    if crop_mm is None:
        return page
    v = [float(x) / PT_TO_MM for x in crop_mm]
    px0, py0 = page_rect[0], page_rect[1]
    if len(v) == 4:
        g = box(px0 + min(v[0], v[2]), py0 + min(v[1], v[3]), px0 + max(v[0], v[2]), py0 + max(v[1], v[3]))
    elif len(v) >= 6 and len(v) % 2 == 0:
        g = areal(make_valid(Polygon([(px0 + x, py0 + y) for x, y in zip(v[::2], v[1::2])])))
    else:
        raise ValueError(f"a window is 4 numbers (two corners) or 3 or more x,y points, not {len(v)} numbers")
    if g.area <= 0:
        raise i18n.Problem("pipeline.window_flat")
    g = areal(g.intersection(page))
    if g.is_empty or g.area <= 0:
        x0, y0, x1, y1 = page.bounds
        raise i18n.Problem("pipeline.window_outside", window=",".join(f"{float(v):g}" for v in crop_mm),
                           w=f"{(x1 - x0) * PT_TO_MM:.0f}", h=f"{(y1 - y0) * PT_TO_MM:.0f}")
    return g


def check_window(pdf_path: str | Path, page_number: int, crop_mm: Window) -> None:
    """Says what is wrong with a window before the page is read: nothing inside it, or off the page."""
    with pymupdf.open(pdf_path) as doc:
        window_pt(doc[page_number].rect, crop_mm)


def whole_window_pt(page_rect, crop_mm: Window) -> Rect:
    """A rectangle window in PDF points, also where it goes past the page (a fixed plate larger than the sheet)."""
    x, y = (sorted(v / PT_TO_MM for v in side) for side in (crop_mm[::2], crop_mm[1::2]))
    px, py = page_rect[0], page_rect[1]
    return px + x[0], py + y[0], px + x[1], py + y[1]


def past_page(crop_mm: Window, page_w: float, page_h: float) -> bool:
    """Whether a rectangle window goes past the page (mm)."""
    x0, y0, x1, y1 = crop_mm
    return min(x0, y0, page_w - x1, page_h - y1) < -PAST_MM


def page_picture(scene: Scene, k: float) -> np.ndarray:
    """The window as the PDF itself is drawn, ``k`` pixels per point (rows, columns, RGB): white where it goes past the page."""
    with pymupdf.open(scene.path) as doc:
        page = doc[scene.page_number]
        m, want = pymupdf.Matrix(k, k), pymupdf.Rect(scene.page_rect)
        pix = page.get_pixmap(matrix=m, clip=want, alpha=False)
        got = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
        if page.rect.contains(want):
            return got
        whole = (want * m).irect
    out = np.full((whole.height, whole.width, 3), 255, np.uint8)
    y, x = max(pix.y - whole.y0, 0), max(pix.x - whole.x0, 0)
    got = got[: whole.height - y, : whole.width - x]
    out[y : y + got.shape[0], x : x + got.shape[1]] = got
    return out


def crop_rect_pt(page_rect, crop_mm: Window | None) -> Rect:
    """Bounding box of the window, in PDF points."""
    return tuple(window_pt(page_rect, crop_mm).bounds)


def load_scene(pdf_path: str | Path, page_number: int = 0, crop_mm: Window | None = None,
               curve_step_mm: float | None = None, screens: bool = True, whole: bool = False) -> Scene:
    """Read one page (optionally only the window ``crop_mm`` of it: a rectangle or a
    polygon) into a Scene. Curves are drawn with chords of ``curve_step_mm`` (on the PDF
    page; default 0.035 mm). ``screens`` false: a dot screen is not read as one area, each dot
    is a fill of its own, and what a repeated tile draws too (a map already tactile: that is what one feels).
    ``whole``: a rectangle larger than the page keeps its size, blank where there is no page; else it is cut to the page."""
    step = curve_step_mm / PT_TO_MM if curve_step_mm else CURVE_STEP_PT
    pdf_path = Path(pdf_path)
    with pymupdf.open(pdf_path) as doc:
        page = doc[page_number]
        meta = doc.metadata or {}
        names = [str(meta.get(k) or "").strip() for k in ("creator", "producer")]
        maker = "; ".join(dict.fromkeys(n for n in names if n))  # each name once
        asked = page.get_text() if "OpenOrienteeringMap" in maker else ""  # the sheet carries the address it was made with
        no_driveways = "drives=no" in asked
        if "style=streeto" in asked:
            maker += "; OpenOrienteeringMap StreetO"  # its styles give one colour different meanings; the sheet says which
        window = window_pt(page.rect, crop_mm)
        area, blank = tuple(window.bounds), 0.0
        if whole and crop_mm and len(crop_mm) == 4 and past_page(crop_mm, page.rect.width * PT_TO_MM, page.rect.height * PT_TO_MM):
            area = whole_window_pt(page.rect, crop_mm)
            blank = 1 - window.area / box(*area).area
        origin = (float(page.rect.x0), float(page.rect.y0))
        drawings = page.get_drawings(extended=True)
        if _is_picture(page, drawings):  # say so, rather than make a plate of its white background
            raise i18n.Problem("pick.image_only")
        if page.rotation:
            # PyMuPDF gives drawings in the unrotated page; the window is picked on the page
            # as it is shown (pick.html), and the PDF check renders it as shown too.
            drawings = _rotate_drawings(drawings, page.rotation_matrix)
        long_lines = [p for d in drawings if _is_long_line(d) for p in _paint_primitives(d, box(*(d["rect"] + (-9, -9, 9, 9))), "Normal", step)]
        frames = [p for d in drawings if _goes_round(d, page.rect) for p in _paint_primitives(d, box(*(d["rect"] + (-9, -9, 9, 9))), "Normal", step)]
        images = len(page.get_images())
        cells = [] if screens else _tile_cells(doc, page)

    paints, clips = _attach_clip_stacks(drawings)
    clip_region = _ClipRegions(clips, window, step)
    dot_screens = _find_dot_screens(paints) if screens else {}
    marks = _marks(paints, step)

    prims: list[Primitive] = []
    seen_screens: set[int] = set()
    tiles: dict[tuple[int, ...], list[_Paint]] = {}
    if not screens:  # what a tile draws, wherever it is repeated, not one area
        paints, prims = _repeat_tiles(paints, clips, cells, clip_region, step)
    for paint in paints:
        if _in_tile(paint, clips):
            tiles.setdefault(paint.clips, []).append(paint)
    seen_tiles: set[tuple[int, ...]] = set()
    rows: set[int] = set()  # clips whose dots do not fill them: rows of dots, each dot on its own
    for paint in paints:
        if _in_tile(paint, clips):  # an area filled with a tile: one primitive, emitted at the first paint of the tile
            if paint.clips not in seen_tiles:
                seen_tiles.add(paint.clips)
                prims.extend(_pattern_primitive(tiles[paint.clips], clip_region(paint.clips[:-1])))
            continue
        screen = paint.clips[-1] if paint.clips and paint.clips[-1] in dot_screens else None
        if screen is not None and screen not in rows:
            # All dots of a screen become one primitive, emitted at the first dot.
            if screen in seen_screens:
                continue
            seen_screens.add(screen)
            region = clip_region(paint.clips)
            if _fills(dot_screens[screen], region):
                prims.extend(_dot_screen_primitive(dot_screens[screen], region, paint.blend))
                continue
            rows.add(screen)  # not a screen: this dot and the others go on as ordinary fills
        if not _may_reach(paint.d, area) or _invisible(paint.d):
            continue
        region = clip_region(paint.clips)
        if not region.is_empty:
            prims.extend(_paint_primitives(paint.d, region, paint.blend, step, marks.get(paint.d["seqno"], 0.0)))
    prims.sort(key=lambda p: p.seqno)
    if not prims:  # a picture of a map (a scan, an image export), or a part of the page with nothing drawn
        raise i18n.Problem("pick.image_only" if images and not paints else "pipeline.nothing_drawn")

    stats = {
        "drawings": len(drawings),
        "paint_ops": dict(Counter(p.d["type"] for p in paints)),
        "clips": len(clips),
        "dot_screens": len(dot_screens),
        "dot_screens_in_area": sum(p.kind == "dots" for p in prims),
        "primitives_in_area": len(prims),
        "area_pt": [round(v, 4) for v in area],
        "window_points": 0 if crop_mm is None else len(crop_mm) // 2,
    }
    return Scene(pdf_path, page_number, area, prims, stats, window if crop_mm is not None else None, origin, maker,
                 no_driveways, long_lines, frames, blank)


# ----------------------------------------------------------------------------- steps


def _is_long_line(d: dict) -> bool:
    return d["type"] == "s" and bool(d["items"]) and all(
        it[0] == "l" and abs(it[2] - it[1]) * PT_TO_MM >= LONG_LINE_MM for it in d["items"])


def _goes_round(d: dict, page) -> bool:
    return d["type"] == "s" and d["rect"].width >= FRAME_SHARE * page.width and d["rect"].height >= FRAME_SHARE * page.height


def _rotate_drawings(drawings: list[dict], m: pymupdf.Matrix) -> list[dict]:
    """The drawings with every coordinate mapped by ``m`` (the page's rotation matrix).
    Rectangles become quads, which keep the corner order (and so the winding)."""
    out = []
    for d in drawings:
        d = dict(d)
        if d.get("items"):
            items = []
            for it in d["items"]:
                if it[0] == "re":
                    items.append(("qu", pymupdf.Rect(it[1]).quad * m))
                elif it[0] == "qu":
                    items.append(("qu", it[1] * m))
                else:
                    items.append((it[0], *(pymupdf.Point(p) * m for p in it[1:])))
            d["items"] = items
        if d.get("rect") is not None:
            d["rect"] = pymupdf.Rect(d["rect"]) * m
        out.append(d)
    return out


@dataclass
class _Paint:
    d: dict  # the PyMuPDF drawing
    clips: tuple[int, ...]  # indices of the clip drawings it is nested in, outermost first
    blend: str


def _attach_clip_stacks(drawings: list[dict]) -> tuple[list[_Paint], dict[int, dict]]:
    """PyMuPDF lists clips and groups inline, with a nesting ``level``; turn that into an
    explicit clip stack and blend mode for every fill or stroke."""
    clips: dict[int, dict] = {}
    stack: list[tuple[int, str, int]] = []  # (level, "clip" | "group", drawing index)
    paints: list[_Paint] = []
    for i, d in enumerate(drawings):
        level = d.get("level", 0)
        while stack and stack[-1][0] >= level:
            stack.pop()
        if d["type"] in ("clip", "group"):
            if d["type"] == "clip":
                clips[i] = d
            stack.append((level, d["type"], i))
            continue
        chain = tuple(idx for _, kind, idx in stack if kind == "clip")
        groups = [idx for _, kind, idx in stack if kind == "group"]
        blend = drawings[groups[-1]].get("blendmode", "Normal") if groups else "Normal"
        paints.append(_Paint(d, chain, blend))
    return paints, clips


class _ClipRegions:
    """Area left visible by a clip stack (intersection of its clip paths and the working
    area), computed once per distinct stack."""

    def __init__(self, clips: dict[int, dict], area: BaseGeometry, step: float = CURVE_STEP_PT):
        self.clips = clips
        self.step = step
        self.cache: dict[tuple[int, ...], BaseGeometry] = {(): area}

    def __call__(self, chain: tuple[int, ...]) -> BaseGeometry:
        if chain not in self.cache:
            parent = self(chain[:-1])
            c = self.clips[chain[-1]]
            own = fill_geometry(c["items"], c.get("even_odd"), self.step)
            self.cache[chain] = parent if parent.is_empty else parent.intersection(own)
        return self.cache[chain]


def _in_tile(paint: _Paint, clips: dict[int, dict]) -> bool:
    """Is it part of a tile (a PDF tiling pattern)? PyMuPDF gives the tile once, where the pattern starts, clipped to the
    tile inside the clip of the area it fills. A tile that lies outside the area makes a clip turned inside out, which
    nothing else does: that is how it is known. (One that falls inside the area is read as what it draws.)"""
    if len(paint.clips) < 2:
        return False
    r = clips[paint.clips[-1]].get("scissor")
    return r is not None and (r.x1 <= r.x0 or r.y1 <= r.y0)


def _tile_cells(doc, page) -> list[np.ndarray]:
    """The tiles of the PDF's tiling patterns on the page, where each pattern starts: an origin and the two steps at which
    it is repeated (rows of a 3 x 2 array, in points of the page as shown)."""
    to_page = page.transformation_matrix * page.rotation_matrix if page.rotation else page.transformation_matrix
    out = {}
    for xref in range(1, doc.xref_length()):
        if doc.xref_get_key(xref, "PatternType")[1] != "1":
            continue
        def numbers(key, xref=xref):
            return [float(v) for v in re.findall(r"[-+]?\d*\.?\d+", doc.xref_get_key(xref, key)[1])]
        bbox, sx, sy, m = numbers("BBox"), numbers("XStep"), numbers("YStep"), numbers("Matrix") or [1, 0, 0, 1, 0, 0]
        if len(bbox) != 4 or len(m) != 6 or not (sx and sy and sx[0] and sy[0]):
            continue
        m = pymupdf.Matrix(*m) * to_page
        o, a, b = (pymupdf.Point(bbox[0] + x, bbox[1] + y) * m for x, y in ((0, 0), (sx[0], 0), (0, sy[0])))
        cell = np.array([[o.x, o.y], [a.x - o.x, a.y - o.y], [b.x - o.x, b.y - o.y]])
        out[tuple(np.round(cell, 3).ravel())] = cell
    return list(out.values())


TILE_OVERHANG = 0.25  # what a tile draws may stand out of it by this part of its size, or fall short of it by twice as much


def _cell_of(ds: list[dict], cells: list[np.ndarray]) -> np.ndarray | None:
    """The tile these paints are, drawn where its pattern starts: the one whose place and size are nearest to theirs."""
    r = [min(d["rect"].x0 for d in ds), min(d["rect"].y0 for d in ds), max(d["rect"].x1 for d in ds), max(d["rect"].y1 for d in ds)]
    best = None
    for cell in cells:
        o, a, b = cell
        corners = np.array([o, o + a, o + b, o + a + b])
        lo, hi = corners.min(axis=0), corners.max(axis=0)
        out = np.concatenate([lo - r[:2], r[2:] - hi]) / np.tile(hi - lo, 2)  # above 0: it stands out on that side
        off = float(np.abs(out).max())
        if out.max() <= TILE_OVERHANG and out.min() >= -2 * TILE_OVERHANG and (best is None or off < best[0]):
            best = (off, cell)
    return best and best[1]


def _repeat_tiles(paints: list[_Paint], clips: dict[int, dict], cells: list[np.ndarray], clip_region: _ClipRegions,
                  step: float) -> tuple[list[_Paint], list[Primitive]]:
    """(the paints that are not of a tile, what the tiles draw over the whole area they fill). MuPDF repeats a tile only
    where it takes few of them; else PyMuPDF gives it once, where the pattern starts, often off the page: a meadow of a
    tactile map lost all its dots so. Its steps are written in the PDF."""
    if not cells:
        return paints, []
    groups: dict[tuple[int, ...], list[_Paint]] = {}
    for p in paints:
        if p.clips:
            groups.setdefault(p.clips, []).append(p)
    out: list[Primitive] = []
    repeated = set()
    for chain, group in groups.items():
        cell = _cell_of([p.d for p in group], cells)
        if cell is None:
            continue
        repeated.add(chain)
        region = clip_region(chain[:-1] if _in_tile(group[0], clips) else chain)
        if region.is_empty:
            continue
        drawn = [q for p in group if not _invisible(p.d)
                 for q in _paint_primitives(p.d, shapely.box(*(p.d["rect"] + (-99, -99, 99, 99))), p.blend, step)]
        if not drawn:
            continue
        x0, y0, x1, y1 = shapely.total_bounds([q.geom for q in drawn])
        rx0, ry0, rx1, ry1 = region.bounds
        # How many steps either way bring some of the tile over the region: from the corners of where it can go.
        far = np.array([(rx0 - x1, ry0 - y1), (rx1 - x0, ry0 - y1), (rx0 - x1, ry1 - y0), (rx1 - x0, ry1 - y0)])
        ij = np.linalg.solve(cell[1:].T, far.T)
        (i0, j0), (i1, j1) = np.floor(ij.min(axis=1)).astype(int), np.ceil(ij.max(axis=1)).astype(int)
        shapely.prepare(region)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                dx, dy = i * cell[1] + j * cell[2]
                if not shapely.box(x0 + dx, y0 + dy, x1 + dx, y1 + dy).intersects(region):
                    continue
                for q in drawn:
                    g = _clip(affinity.translate(q.geom, dx, dy), region)
                    if g is not None:
                        out.append(replace(q, geom=g, lines=[]))
    return [p for p in paints if p.clips not in repeated], out


def _pattern_primitive(tile: list[_Paint], region: BaseGeometry) -> list[Primitive]:
    """The area a tile fills, in the colour of what is drawn last on the tile (the lines or dots, not their ground);
    ``width_mm`` is the width of that line, 0 for dots and other shapes."""
    if region.is_empty or region.area <= 0:
        return []
    top = tile[-1].d
    x0, y0, x1, y1 = region.bounds
    return [Primitive(min(p.d["seqno"] for p in tile), "pattern", _rgb(top["fill"] if top["type"] == "f" else top["color"]),
                      region, max(x1 - x0, y1 - y0) * PT_TO_MM,
                      width_mm=0.0 if top["type"] == "f" else (top.get("width") or 0) * PT_TO_MM, blend=tile[-1].blend)]


def _find_dot_screens(paints: list[_Paint]) -> dict[int, list[dict]]:
    """Clip index -> its dots, for every clip whose content is a dot screen."""
    children: dict[int, list[dict]] = {}
    for p in paints:
        if p.clips:
            children.setdefault(p.clips[-1], []).append(p.d)
    return {ci: ds for ci, ds in children.items() if _is_dot_screen(ds)}


def _is_dot_screen(children: list[dict]) -> bool:
    if len(children) < MIN_SCREEN_DOTS or any(c["type"] != "f" for c in children):
        return False
    if len({_rgb(c["fill"]) for c in children}) != 1:
        return False
    sizes = np.array([max(c["rect"].width, c["rect"].height) for c in children])
    return float(sizes.std()) <= SCREEN_SIZE_TOLERANCE * float(sizes.mean())


def _centres(dots: list[dict]) -> np.ndarray:
    return np.array([((d["rect"].x0 + d["rect"].x1) / 2, (d["rect"].y0 + d["rect"].y1) / 2) for d in dots])


def _fills(dots: list[dict], region: BaseGeometry) -> bool:
    """Do the dots fill their clip outline, as a dot screen does? A row of dots (a row of
    trees, a dotted line) in a clip as large as the map does not."""
    if region.is_empty or region.area <= 0:
        return True  # nothing of it in the window either way
    centres = _centres(dots)
    nearest, _ = cKDTree(centres).query(centres, k=2)
    reach = DOT_REACH * float(np.median(nearest[:, 1]))
    cover = shapely.union_all(shapely.box(centres[:, 0] - reach, centres[:, 1] - reach,
                                          centres[:, 0] + reach, centres[:, 1] + reach))
    return region.intersection(cover).area >= DOT_COVER_SHARE * region.area


def _dot_screen_primitive(dots: list[dict], region: BaseGeometry, blend: str) -> list[Primitive]:
    if region.is_empty or region.area <= 0:
        return []
    centres = _centres(dots)
    nearest, _ = cKDTree(centres).query(centres, k=2)
    x0, y0, x1, y1 = region.bounds
    return [
        Primitive(
            seqno=min(d["seqno"] for d in dots),
            kind="dots",
            rgb=_rgb(dots[0]["fill"]),
            geom=region,
            extent_mm=max(x1 - x0, y1 - y0) * PT_TO_MM,
            dot_mm=float(np.median([max(d["rect"].width, d["rect"].height) for d in dots])) * PT_TO_MM,
            pitch_mm=float(np.median(nearest[:, 1])) * PT_TO_MM,
            blend=blend,
        )
    ]


def _invisible(d: dict) -> bool:
    """Painted wholly transparent: OpenOrienteeringMap lays a black sheet nobody sees over the whole map."""
    return all(d.get(k) == 0 for t, k in (("f", "fill_opacity"), ("s", "stroke_opacity")) if t in d["type"])


def _may_reach(d: dict, area: Rect) -> bool:
    """Cheap bounding-box test; strokes reach half their width beyond the path."""
    r, pad = d["rect"], (d.get("width") or 0) / 2
    return not (r.x1 + pad < area[0] or r.x0 - pad > area[2] or r.y1 + pad < area[1] or r.y0 - pad > area[3])


def _marks(paints: list[_Paint], step: float = CURVE_STEP_PT) -> dict[int, float]:
    """The lines that have marks on them, by ``seqno``, with the width of the marks in mm: short strokes of the colour of the
    line, painted just before it, their middle on it. OpenOrienteeringMap draws a power line so, and as wide as a wall. Looked
    for on the whole page: a window can hold a piece of the line between two marks."""
    out = {}
    for before, after in pairwise(paints):
        a, b = before.d, after.d
        if not (a["type"] == b["type"] == "s" and a.get("width") and b.get("width") and a["color"] == b["color"]
                and abs(a["width"] - b["width"]) * PT_TO_MM > 0.02 and max(a["rect"].width, a["rect"].height) * PT_TO_MM <= MARK_MM):
            continue
        middle = Point((a["rect"].x0 + a["rect"].x1) / 2, (a["rect"].y0 + a["rect"].y1) / 2)
        if any(middle.distance(ln) <= b["width"] / 2 for ln in centerlines(b["items"], bool(b.get("closePath")), step)):
            out[b["seqno"]] = a["width"] * PT_TO_MM
    return out


def _paint_primitives(d: dict, region: BaseGeometry, blend: str, step: float = CURVE_STEP_PT, marks_mm: float = 0.0) -> list[Primitive]:
    """A fill, a stroke, or both (``fs``: the stroke is painted over the fill)."""
    out = []
    extent = max(d["rect"].width, d["rect"].height) * PT_TO_MM
    if d["type"] in ("f", "fs"):
        g = _clip(fill_geometry(d["items"], d.get("even_odd"), step), region)
        if g is not None:
            out.append(Primitive(d["seqno"], "fill", _rgb(d["fill"]), g, extent, blend=blend))
    if d["type"] in ("s", "fs"):
        cap = d.get("lineCap") or (0,)
        cap = int(cap[0]) if isinstance(cap, (tuple, list)) else int(cap)
        close = bool(d.get("closePath"))
        g = _clip(stroke_geometry(d["items"], d.get("width") or 0, cap, int(d.get("lineJoin") or 0), close, step=step), region)
        if g is not None:
            out.append(
                Primitive(
                    d["seqno"] + 0.5,
                    "stroke",
                    _rgb(d["color"]),
                    g,
                    extent,
                    width_mm=(d.get("width") or 0) * PT_TO_MM,
                    blend=blend,
                    lines=centerlines(d["items"], close, step),
                    dashed=not str(d.get("dashes") or "[]").startswith("[]"),
                    marks_mm=marks_mm,
                )
            )
    return out


def _clip(g: BaseGeometry, region: BaseGeometry) -> BaseGeometry | None:
    if g.is_empty:
        return None
    g = g.intersection(region)
    return g if not g.is_empty and g.area > 0 else None


def _rgb(v) -> tuple[int, int, int]:
    return tuple(round(x * 255) for x in v) if v else (0, 0, 0)
