"""Write ``pick.html``: the whole map page as an image, to choose the window to convert.

Drag a rectangle, or click the corners of a polygon, on the page (or type the values);
or choose "Fixed size": a plate of a given size (a printer bed) at a given scale, placed
with a click. The page shows the ``--crop`` values (mm from the page's top-left corner)
and the full ``build`` command to run. In the app (``app.py``) the same page builds the
plate itself instead of showing a command.
"""

from __future__ import annotations

import base64
import json
from dataclasses import replace
from importlib import resources
from itertools import product
from pathlib import Path

import pymupdf

from . import i18n
from .config import load_config
from .geo import GeoPoint, name_parts
from .letters import SHOW as LETTERS_SHOW
from .model3d import margins
from .pipeline import short_name
from .scene import PT_TO_MM, image_only, read_map_scale

PREVIEW_LONG_SIDE_PX = 2400
MARGIN_WIDTH_MM = 170.0  # the plate the app starts with
A_POINT = (GeoPoint(0.0, 0.0, 44.0, 11.0),)


def _margins_by_details() -> dict[str, dict[str, list[float]]]:
    """The usual top and bottom margins (mm) of the detailed and of the simple plate, for
    each choice of what is on it besides the map: key "TNBPQ" with 1 or 0 for the
    title, the north symbols, the scale bar, a position point and its QR code. With raised
    letters, the same under "simple both", "simple letters"... The page uses them to size a
    fixed plate's window."""
    lang = i18n.language()  # chosen by the caller (--lang); loading the config would reset it
    out = {}
    for preset, settings in (("detailed", ()), ("simple", ("simple",))):
        cfg = load_config(settings=settings)
        for show in LETTERS_SHOW:
            by = out[preset if show == "braille" else f"{preset} {show}"] = {}
            for title, north, bar, point, qr in product((1, 0), repeat=5):
                c = replace(cfg, features=replace(cfg.features, north_symbol=bool(north), scale_bar=bool(bar)),
                            position=replace(cfg.position, qr=bool(qr)), letters=replace(cfg.letters, show=show))
                m = margins(c, MARGIN_WIDTH_MM, "title" if title else "", A_POINT if point else (), metres_per_mm=1.0)
                by[f"{title}{north}{bar}{point}{qr}"] = [round(m.top, 2), round(m.bottom, 2)]
    i18n.set_language(lang)
    return out


def picker_data(pdf: Path, page_number: int = 0) -> dict:
    """What the page needs to know about the map page (``PAGE`` in the template)."""
    with pymupdf.open(pdf) as doc:
        page = doc[page_number]
        r = page.rect
        zoom = PREVIEW_LONG_SIDE_PX / max(r.width, r.height)
        png = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
        pages = len(doc)
    by_details = _margins_by_details()
    lang = i18n.language()
    cfg = load_config()
    i18n.set_language(lang)
    return {
        "pdf": str(pdf),
        "name": short_name(pdf.stem, cfg.title_skip),  # the Braille title, if none is typed
        "page": page_number,
        "pages": pages,
        "width_mm": round(r.width * PT_TO_MM, 2),
        "height_mm": round(r.height * PT_TO_MM, 2),
        "map_scale": (cfg.scale_from_name and name_parts(pdf.stem)[1]) or read_map_scale(pdf, page_number) or None,
        # for "Fixed size": from the file name ("1-4000"), else printed on the page, else typed
        "image_only": image_only(pdf, page_number),  # a picture of a map: the page says so at once
        "relief_step_mm": cfg.relief.step_mm,  # slopes: the height at each contour line the page starts from
        "bed_mm": list(cfg.size.bed),  # the printer's bed: a larger plate comes out in pieces (pieces.py)
        "pieces": cfg.pieces.enabled,
        "pieces_margin_mm": cfg.pieces.margin_mm,
        "margins_mm": by_details["detailed"]["11100"],  # one line of title, north symbols, scale bar
        "margins_by_details": by_details,
        # the title, north... in a box on the map, no margins, from this plate width up (info.layout); None: never
        "box_from_mm": (None if cfg.info.layout == "strip" or not cfg.wants_box(float("inf"))
                        else 0.0 if cfg.info.layout == "box" else cfg.info.box_from_mm),
        "lang": i18n.language(),  # the page's language; the command it writes asks for the chosen one (--lang)
        "languages": {code: i18n.catalogue(code)["meta.name"] for code in i18n.languages()},
        "text": {k.removeprefix("pick."): v for k, v in i18n.catalogue(i18n.language()).items() if k.startswith("pick.")},
        "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
    }


def picker_html(data: dict, app: dict | None = None) -> str:
    """The page, with its data; ``app`` turns it into the first page of the app."""
    template = resources.files(__package__).joinpath("pick_template.html").read_text(encoding="utf-8")
    html = template.replace("/*__PAGE_DATA__*/null", json.dumps(data))
    return html.replace("/*__APP_DATA__*/null", json.dumps(app)) if app is not None else html


def write_picker(pdf: Path, out_html: Path, page_number: int = 0) -> None:
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(picker_html(picker_data(pdf, page_number)), encoding="utf-8")
