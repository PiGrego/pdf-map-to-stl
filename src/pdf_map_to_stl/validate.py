"""Step 5 (quality check): compare the vector class map with the PDF as rendered.

The PDF and the class map are rasterized in the same frame (PDF points times ``px_per_pt``),
so there is a single coordinate transform and nothing to calibrate. Pixels are compared
only where the PDF shows a pure terrain colour: anti-aliased edges and pixels under
objects or ignored symbols (lines, text, course) are excluded and counted separately.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pymupdf
from PIL import Image, ImageDraw
from scipy import ndimage
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .compose import DARK, MapModel
from .config import Config
from .drawing import DRAWING, raised_black
from .geometry import polygons
from .scene import PT_TO_MM

COLOUR_TOL = 6
WHITE = (255, 255, 255)


def class_colours(cfg: Config, background: str) -> dict[str, tuple[int, int, int]]:
    """Display colour per class: ``colour`` from the config, else its first rule's colour (a rule
    for every PDF before a rule of one maker, so pictures look the same whoever made the map)."""
    out: dict[str, tuple[int, int, int]] = {}
    for r in sorted(cfg.rules_in_use, key=lambda r: bool(r.maker)):
        out.setdefault(r.cls, r.rgb)
    out.setdefault(background, WHITE)
    for name, tc in cfg.classes.items():
        if tc.colour:
            out[name] = tc.colour
    return out


def rule_colours(cfg: Config) -> dict[str, set[tuple[int, int, int]]]:
    """Every PDF colour that a class on the model can come from (for comparing with the
    rendered PDF); a class switched off counts as the class it is shown as."""
    out: dict[str, set[tuple[int, int, int]]] = {}
    for r in cfg.rules_in_use:
        out.setdefault(cfg.shown_as(r.cls) or r.cls, set()).add(r.rgb)
    return out


def rasterize(g: BaseGeometry, size: tuple[int, int], s: float, origin=(0.0, 0.0)) -> np.ndarray:
    img = Image.new("L", size, 0)
    dw = ImageDraw.Draw(img)
    ox, oy = origin
    for p in sorted(polygons(g), key=lambda q: -q.area):
        dw.polygon([((x - ox) * s, (y - oy) * s) for x, y in p.exterior.coords], fill=255)
        for hole in p.interiors:
            dw.polygon([((x - ox) * s, (y - oy) * s) for x, y in hole.coords], fill=0)
    return np.asarray(img) > 0


@dataclass
class Validation:
    metrics: dict
    per_class: list[dict]
    class_image: Image.Image
    error_image: Image.Image


def _page_picture(m: MapModel, px_per_pt: float) -> np.ndarray:
    """The window of the page as the PDF itself is drawn (rows, columns, RGB)."""
    with pymupdf.open(m.scene.path) as doc:
        pix = doc[m.scene.page_number].get_pixmap(
            matrix=pymupdf.Matrix(px_per_pt, px_per_pt), clip=pymupdf.Rect(m.scene.page_rect), alpha=False
        )
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)


def validate_drawing(m: MapModel, cfg: Config, px_per_pt: float = 5.0) -> Validation:
    """A map already tactile (drawing.py): is what is black on the sheet raised, and nothing else? What is black there and
    flat on the plate, whoever reads it cannot know. ``missing_mm2``: the largest piece of it (on the sheet)."""
    page = _page_picture(m, px_per_pt)
    size, origin = (page.shape[1], page.shape[0]), m.scene.page_rect[:2]
    window = rasterize(m.scene.area, size, px_per_pt, origin)
    black, ours = (page.max(axis=2) <= DARK) & window, rasterize(raised_black(m), size, px_per_pt, origin) & window
    near = np.ones((5, 5), bool)  # two pixels, 0.14 mm: an edge falls between two, and tiles are drawn moved to whole ones
    missing, extra = black & ~ndimage.binary_dilation(ours, near), ours & ~ndimage.binary_dilation(black, near)
    pieces, n = ndimage.label(missing)
    largest = np.bincount(pieces.ravel())[1:].max() if n else 0
    accuracy = 1 - float(missing.sum() + extra.sum()) / max(1, int((black | ours).sum()))
    metrics = {"px_per_pt": px_per_pt, "image_px": list(size), "checked_share_of_window": 1.0, "accuracy": round(accuracy, 5),
               "missing_mm2": round(float(largest) * (PT_TO_MM / px_per_pt) ** 2, 3)}
    picture = np.full((*black.shape, 3), 255, np.uint8)
    picture[ours] = (120, 120, 120)
    errors = picture.copy()
    errors[missing | extra] = (230, 0, 0)
    return Validation(metrics, [{"class": DRAWING, "evaluated_px": int(black.sum()), "agreement": round(accuracy, 5)}],
                      Image.fromarray(picture), Image.fromarray(errors))


def validate(m: MapModel, cfg: Config, px_per_pt: float = 10.0) -> Validation:
    x0, y0, _, _ = m.scene.page_rect
    pdf = _page_picture(m, px_per_pt).astype(np.int16)
    size = (pdf.shape[1], pdf.shape[0])

    colours = class_colours(cfg, m.background_class)
    names = sorted(m.terrain)
    ours = np.full((size[1], size[0]), -1, np.int16)
    for k, cls in enumerate(names):
        ours[rasterize(m.terrain[cls], size, px_per_pt, (x0, y0))] = k

    # Which of our classes does each PDF pixel's colour support?
    support = np.zeros((len(names), size[1], size[0]), bool)
    pure = np.zeros((size[1], size[0]), bool)
    dot_classes = {c.cls for c in m.items if c.prim.kind == "dots"}
    sources = rule_colours(cfg)
    for c in m.items:  # colours recognised by nearness (recognition.colour_match_de) count too
        if c.role == "terrain":
            sources.setdefault(c.cls, set()).add(c.prim.rgb)
    for k, cls in enumerate(names):
        accepted = sorted(sources.get(cls, set()) | ({WHITE} if cls == m.background_class else set()))
        if cls in dot_classes:
            accepted.append(WHITE)  # paper shows between the dots
        for rgb in accepted:
            hit = np.max(np.abs(pdf - np.array(rgb, np.int16)), axis=2) <= COLOUR_TOL
            support[k] |= hit
            pure |= hit

    # A pattern (a vineyard's lines) stands on the colour of other ground, which shows between its marks: right there it is
    # that ground's colour which is expected.
    for c in m.items:
        if c.prim.kind == "pattern" and c.cls in names:
            support[names.index(c.cls)] |= pure & rasterize(c.prim.geom, size, px_per_pt, (x0, y0))

    # Exclude pixels under anything that is not terrain, grown by one pixel.
    masks = [c.prim.geom for c in m.items if c.role != "terrain"]
    covered = rasterize(unary_union(masks).buffer(1.0 / px_per_pt), size, px_per_pt, (x0, y0)) if masks else np.zeros_like(pure)

    evaluated = pure & ~covered & (ours >= 0)
    idx = np.clip(ours, 0, None)
    correct = evaluated & np.take_along_axis(support, idx[None], 0)[0]
    total = ours.size
    metrics = {
        "px_per_pt": px_per_pt,
        "image_px": list(size),
        "evaluated_share": round(float(evaluated.sum()) / total, 4),
        # of the window itself (a polygon window fills only part of its bounding box)
        "checked_share_of_window": round(float(evaluated.sum()) / max(1, int((ours >= 0).sum())), 4),
        "excluded_under_objects_share": round(float(covered.sum()) / total, 4),
        "excluded_not_pure_colour_share": round(float((~pure & ~covered).sum()) / total, 4),
        "accuracy": round(float(correct.sum()) / max(1, int(evaluated.sum())), 5),
    }
    per_class = []
    for k, cls in enumerate(names):
        mine = evaluated & (ours == k)
        per_class.append(
            {
                "class": cls,
                "evaluated_px": int(mine.sum()),
                "agreement": round(float((correct & mine).sum()) / max(1, int(mine.sum())), 5),
            }
        )

    rgb = np.zeros((size[1], size[0], 3), np.uint8)
    for k, cls in enumerate(names):
        rgb[ours == k] = colours.get(cls, WHITE)
    class_image = Image.fromarray(rgb)
    err = (rgb.astype(np.float32) * 0.35 + 165).astype(np.uint8)
    err[~evaluated] = (200, 200, 200)
    err[evaluated & ~correct] = (230, 0, 0)
    return Validation(metrics, per_class, class_image, Image.fromarray(err))
