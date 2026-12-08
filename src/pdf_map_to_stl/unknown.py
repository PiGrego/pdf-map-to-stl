"""The symbols of a map to ask about: those no rule recognises, those recognised only by the
nearest colour, and those already told by hand. Page 2 shows each with a picture from the
map and asks what it is; the answers are ``recognition.known`` in that map's settings, so
a new map needs no rule file.
"""

from __future__ import annotations

import base64
import io
from dataclasses import replace
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from . import i18n
from .compose import MapModel, visible_terrain
from .config import NOT_SHOWN, TOLD, Config, colour_distance, hex_rgb
from .geometry import polygons
from .scene import PT_TO_MM

PICTURE_PX = 132
PICTURE_MM = (3.0, 14.0)  # the picture shows at least and at most this much of the page
COLOURS = {  # names for the ear: the nearest one is said
    "white": (255, 255, 255), "black": (30, 28, 29), "grey": (145, 147, 150), "light_grey": (208, 210, 212),
    "red": (228, 26, 28), "orange": (246, 145, 30), "yellow": (255, 222, 0), "light_yellow": (255, 224, 163),
    "green": (50, 165, 75), "light_green": (180, 220, 165), "dark_green": (10, 105, 50), "olive": (165, 170, 50),
    "blue": (0, 125, 205), "light_blue": (150, 205, 240), "purple": (160, 40, 140), "pink": (220, 150, 195),
    "brown": (190, 105, 35), "light_brown": (245, 220, 196),
}


def colour_name(rgb: tuple[int, int, int]) -> str:
    return i18n.t("colour." + min(COLOURS, key=lambda n: colour_distance(rgb, COLOURS[n])))


def symbol_key(p) -> dict:
    """What tells one kind of symbol from another on a map (an entry of ``recognition.known``)."""
    key = {"kind": p.kind, "rgb": hex_rgb(p.rgb)}
    if p.kind == "stroke":
        key["width_mm"] = round(p.width_mm, 3)
    if p.kind == "dots":
        key.update(dot_mm=round(p.dot_mm, 3), pitch_mm=round(p.pitch_mm, 3))
    return key


def symbol_words(key: dict, rgb: tuple[int, int, int]) -> str:
    """What a kind of symbol looks like, in the current language: "area, colour green"."""
    n = i18n.num
    what = {"fill": lambda: i18n.t("unknown.fill"), "stroke": lambda: i18n.t("unknown.stroke", w=n(key["width_mm"])),
            "dots": lambda: i18n.t("unknown.dots", d=n(key["dot_mm"]), p=n(key["pitch_mm"]))}[key["kind"]]()
    return i18n.t("unknown.words", what=what, colour=colour_name(rgb))


def _picture(page, geom) -> str:
    """The symbol on the map, outlined, with a little of what is around it (PNG, base64)."""
    biggest = max(polygons(geom), key=lambda g: g.area, default=None)
    if biggest is None:
        return ""
    x0, y0, x1, y1 = biggest.bounds
    size = min(max(1.6 * max(x1 - x0, y1 - y0) * PT_TO_MM, PICTURE_MM[0]), PICTURE_MM[1]) / PT_TO_MM
    c = biggest.representative_point() if size * PT_TO_MM >= PICTURE_MM[1] else biggest.envelope.centroid
    clip = pymupdf.Rect(c.x - size / 2, c.y - size / 2, c.x + size / 2, c.y + size / 2) & page.rect
    if clip.is_empty:
        return ""
    k = PICTURE_PX / size
    pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k), clip=clip, alpha=False)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    draw = ImageDraw.Draw(im)
    for ring in (biggest.exterior, *biggest.interiors):
        draw.line([((x - clip.x0) * k, (y - clip.y0) * k) for x, y in ring.coords], fill=(255, 0, 200), width=2)
    out = io.BytesIO()
    im.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def unknown_symbols(m: MapModel, cfg: Config, pdf: Path, page_number: int = 0) -> list[dict]:
    """One entry per kind of symbol to ask about, those that cover most first."""
    groups: dict[tuple, list] = {}
    for c in m.items:
        state = ("told" if c.isom == TOLD else "guessed" if "[nearest colour" in c.isom
                 else "unknown" if c.source == "unclassified" else "")
        if state and not c.prim.geom.is_empty:
            groups.setdefault((state, tuple(symbol_key(c.prim).items())), []).append(c)
    out = []
    if not groups:
        return out
    with pymupdf.open(pdf) as doc:
        page = doc[page_number]
        for (state, key), items in groups.items():
            sizes = sorted(items, key=lambda c: c.prim.geom.area)
            example = sizes[len(sizes) // 2].prim  # a usual one, neither the smallest nor the largest
            area = sum(c.prim.geom.area for c in items) * PT_TO_MM**2
            label = cfg.classes[items[0].source].legend_label
            out.append({"key": dict(key), "state": state, "class": items[0].source, "label": label, "count": len(items),
                        "area_mm2": round(area, 1), "words": symbol_words(dict(key), example.rgb), "colour": hex_rgb(example.rgb),
                        "image": _picture(page, example.geom)})
    return sorted(out, key=lambda s: -s["area_mm2"])


def unknown_share(m: MapModel) -> float:
    """How much of the window (0 to 1) is painted, where it can be seen, with areas of colours
    the rules do not know. The plate shows there what lies under them, so above
    ``recognition.max_unknown_share`` it is a plate of something else."""
    items = [replace(c, role="terrain", cls="unknown") if c.source == "unclassified" else replace(c, cls="known")
             for c in m.items if c.role == "terrain" or (c.source == "unclassified" and c.prim.kind == "fill")]
    if not any(c.cls == "unknown" for c in items) or not m.scene.area.area:
        return 0.0
    seen = visible_terrain(items, m.scene.area, "known").get("unknown")
    return 0.0 if seen is None else min(1.0, seen.area / m.scene.area.area)


def class_options(cfg: Config) -> list[dict]:
    """What a symbol can be: every class that can be on the model, then "not to show"."""
    shown = [{"class": n, "label": tc.legend_label + ("" if tc.enabled else f" ({i18n.t('unknown.off')})")}
             for n, tc in cfg.classes.items() if tc.role != "ignore"]
    return [*shown, {"class": NOT_SHOWN, "label": cfg.classes[NOT_SHOWN].legend_label}]
