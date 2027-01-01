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
import math
from dataclasses import replace
from importlib import resources
from itertools import product
from pathlib import Path

import pymupdf

from . import i18n
from .config import load_config
from .drawing import DRAWING
from .geo import GeoPoint, name_parts
from .letters import SHOW as LETTERS_SHOW
from .model3d import margins
from .pieces import JOINT_MARGIN_MM, has_tabs
from .pipeline import short_name
from .scene import PT_TO_MM, image_only, read_map_scale

PREVIEW_LONG_SIDE_PX = 2400
MARGIN_WIDTH_MM = 170.0  # the plate the app starts with
MARGIN_WIDTHS_MM = (100.0, 120.0, 140.0, MARGIN_WIDTH_MM, 200.0, 230.0)  # a narrow plate stacks more of its head: the page takes the nearest
A_POINT = (GeoPoint(0.0, 0.0, 44.0, 11.0),)


def _margins_by_details(width_mm: float = MARGIN_WIDTH_MM) -> dict[str, dict[str, list[float]]]:
    """The usual top and bottom margins (mm) of the detailed and of the simple plate, this wide, for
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
                m = margins(c, width_mm, "title 1:1000" if title else "", A_POINT if point else (), metres_per_mm=1.0)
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
        # a map already tactile: how much its black rises, how wide its thin lines become, and the least the printer makes
        "black_height_mm": cfg.classes[DRAWING].height_mm, "black_width_mm": cfg.classes[DRAWING].min_width_mm,
        "layer_mm": cfg.printer.layer_mm, "nozzle_mm": cfg.printer.nozzle_mm,
        "bed_mm": list(cfg.size.bed),  # the printer's bed: a larger plate comes out in pieces (pieces.py)
        "pieces": cfg.pieces.enabled,
        "pieces_margin_mm": cfg.pieces.margin_mm,
        "pieces_tab_mm": cfg.pieces.joint_mm + 2 * JOINT_MARGIN_MM if has_tabs(cfg) else 0,  # what a tab takes of the bed
        # how much larger than a tab its hole is, and the most the page takes: well before the tab slips out (config._pieces)
        "joint_gap_mm": cfg.pieces.joint_gap_mm,
        "joint_gap_max_mm": max(cfg.pieces.joint_gap_mm, min(1.0, math.floor(4 * (cfg.pieces.joint_width_mm - cfg.pieces.joint_neck_mm)) / 10)),
        "north_style": cfg.features.north_style,  # the compass rose or the guidebook's symbol: they take the same height
        "margins_mm": by_details["detailed"]["11100"],  # one line of title, north symbols, scale bar
        "margins_by_details": by_details,
        "margins_by_width": {f"{w:g}": by_details if w == MARGIN_WIDTH_MM else _margins_by_details(w) for w in MARGIN_WIDTHS_MM},
        # the title, north... in a box on the map, no margins, from this plate width up (info.box_from_mm)
        "box_from_mm": cfg.info.box_from_mm,
        "box_at_top": cfg.info.corner.startswith("top"),
        "min_map_share": cfg.size.min_map_share,  # a fixed plate must leave its map this part of its height
        # with no point put by hand, one at the middle of the plate (position.auto), where the middle of the map is known
        "auto_point": cfg.position.auto == "middle",
        "auto_map_share": cfg.position.auto_map_share,  # ...without its code where the map would have less than this
        "map_centre": name_parts(pdf.stem)[2] if cfg.app.centre_from_name else None,
        "north_deg": cfg.position.north_deg,  # for the coordinates of a point chosen on the page (geo.on_earth)
        "lang": i18n.language(),  # the page's language; the command it writes asks for the chosen one (--lang)
        "languages": {code: i18n.catalogue(code)["meta.name"] for code in i18n.languages()},
        "text": {k.removeprefix("pick."): v for k, v in i18n.catalogue(i18n.language()).items()
                 if k.startswith("pick.") or k == "pipeline.point_outside"},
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
