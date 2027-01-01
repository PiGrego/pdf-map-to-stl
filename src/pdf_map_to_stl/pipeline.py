"""The whole conversion, step by step. Start reading the project here.

    PDF ──scene──▶ primitives ──config rules──▶ classes ──compose──▶ visible terrain + objects
        ──size─────▶ suggested print size (from the map's details and scale)
        ──model3d──▶ tactile layers (mm): generalised, textures, Braille title, north symbols
        ──▶ model.stl (one body) + parts/*.stl (one per layer, for the slicer); in pieces that fit
            the printer's bed if it is larger (pieces.py): model_A1.stl... + parts/A1/*.stl...
        ──legend───▶ legend.stl + legend_parts/*.stl
        ──tactile_check──▶ can it be read by touch? ──▶ description.txt, build_notes.txt, tactile_check.png
        ──▶ tuner.html, previews, report

``build`` makes a tactile map; ``build_legend_sample`` makes a stand-alone legend with
every tactile symbol found in a map. Each step lives in its own module; this file only
calls them in order and writes outputs.
"""

from __future__ import annotations

import math
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from shapely.geometry import Point, Polygon, box
from shapely.ops import nearest_points

from . import i18n, pieces
from .compose import build_map, classify
from .config import Config, load_config, settings_dict, to_toml
from .describe import describe, tactile_scale, write_description
from .drawing import drawing_map
from .geo import GeoPoint, name_parts, on_earth
from .legend import DEFAULT_TITLE, build_legend, classes_in_map, classes_in_model, legend_text
from .model3d import (
    TactileModel,
    build_layers,
    info_box,
    layer_summary,
    margins,
    solid_within,
    specks,
    split_within,
    write_stl,
)
from .paper import map_ends
from .parts import build_parts, write_parts
from .preview import check_image, crop_image, plate_pieces_image, relief_image, terraces_image
from .relief import clip_relief, find_relief
from .report import symbol_inventory, write_csv, write_json, write_layers_svg
from .scene import (
    PT_TO_MM,
    Scene,
    Window,
    check_window,
    load_scene,
    page_size_mm,
    past_page,
    read_map_scale,
)
from .size import SizeSuggestion, describe_size, sheet_size, suggest_size
from .tactile_check import check_model
from .tuner import write_tuner
from .unknown import unknown_share, unknown_symbols
from .validate import class_colours, validate, validate_drawing

Rect = tuple[float, float, float, float]
MIN_PLATE_MAP_MM = 10.0  # a fixed plate (--plate) must leave at least this much height for the map
CROP_FILES = ("crop.png", "ritaglio.png")  # the crop picture in each language (pipeline.crop_file)
OLD_FILES = ("keys.stl", "chiavette.stl")  # written by version 0.7 and before: not left beside a new build

OUTPUT_FILES = ("model", "parts", "legend", "description", "crop", "notes", "settings", "tuner", "symbols", "previews",
                "check", "report")


def output_files(stl: dict | None = None, legend: bool = True) -> list[str]:
    """The files a build writes, in words (the FILES list of build_notes.txt). ``stl`` (what
    write_model wrote) says whether the plate is one file, one with a simpler surface, more than one
    (output.split_over_max) or pieces that fit the printer's bed."""
    cut = bool(stl and stl.get("pieces"))  # ``legend`` false: a map already tactile has none
    return [model_file_line(stl) if f == "model" and stl else
            i18n.t(f"pipeline.file_{f}_pieces" if cut and f in ("parts", "crop") else f"pipeline.file_{f}") for f in OUTPUT_FILES if legend or f != "legend"]


def model_file_line(stl: dict) -> str:
    """The plate's STL in words: one body, one body with a simpler surface (output.max_triangles),
    cut in more files (output.split_over_max) and why, or pieces that fit the printer's bed."""
    d, files = stl.get("definition") or {}, stl.get("files") or []
    if stl.get("pieces"):
        return i18n.t("pipeline.file_model_pieces", first=files[0], last=files[-1], n=len(files))
    most = i18n.whole(d.get("max_triangles") or 0)
    if len(files) > 1:
        return i18n.t("pipeline.file_model_split", first=files[0], last=files[-1], files=len(files),
                      n=i18n.whole(d.get("triangles") or stl["triangles"]), max=most)
    if d.get("level"):
        return i18n.t("pipeline.file_model_coarser", max=most)
    return i18n.t("pipeline.file_model")


@dataclass
class BuildOptions:
    pdf: Path
    out: Path
    config: Path | None = None  # symbol rules + classes; default config/default.toml
    heights: Path | None = None  # heights.toml from the tuner (same as a settings file)
    page: int = 0
    crop_mm: Window | None = None  # window on the PDF page (rectangle or polygon), mm from its top-left
    width_mm: float | None = None  # printed map width; overrides the config and the suggested size
    region_mm: Rect | None = None  # test tile on the map, mm from its bottom-left corner
    title: str | None = None  # Braille title; None = from config ("auto" = file name)
    map_scale: float | None = None  # scale of the printed map, e.g. 5000 for 1:5000
    scale: float | None = None  # wanted scale of the tactile map, e.g. 1000 (needs map_scale)
    validate: bool = True
    settings: tuple = ()  # settings files or profile names, applied in order after the config
    overrides: tuple = ()  # "section.key=value" strings, applied last
    geo: tuple[GeoPoint, ...] = ()  # the position point, at most one (geo.py); none = at the middle (position.auto)
    plate_mm: tuple[float, float] | None = None  # fixed plate size (--plate): the window is made to fill it
    map_centre: tuple[float, float] | None = None  # latitude and longitude of the middle of the page; None = from the file name


def describe_window(crop_mm) -> str:
    """The window in words, for the description."""
    v = [f"{x:g}" for x in crop_mm]
    if len(v) == 4:
        return i18n.t("pipeline.window_rect", x0=i18n.num(crop_mm[0]), x1=i18n.num(crop_mm[2]),
                      y0=i18n.num(crop_mm[1]), y1=i18n.num(crop_mm[3]))
    return i18n.t("pipeline.window_polygon", n=len(v) // 2, points=",".join(v))


def short_name(stem: str, skip: tuple = ()) -> str:
    """A file name as a title: its words, without those in ``skip``, without years, and without
    the scale and the coordinate of the middle of the map that it may carry (geo.name_parts)."""
    words = name_parts(stem)[0].replace("_", " ").replace("-", " ").split()
    kept = [w for w in words if w.lower() not in skip and not (w.isdigit() and len(w) >= 4)]
    return " ".join(kept or words)


def resolve_title(option: str | None, config_title: str, pdf: Path, skip: tuple = ()) -> str:
    title = config_title if option is None else option
    return short_name(pdf.stem, skip) if title == "auto" else title


def plate_title(o: BuildOptions, cfg: Config, scale: float) -> str:
    """The Braille title, followed by the plate's scale if it is known (``output.title_scale``)."""
    title = resolve_title(o.title, cfg.title, o.pdf, cfg.title_skip)
    return f"{title} 1:{scale:.0f}" if title and scale and cfg.title_scale else title


def set_map_scale(cfg: Config, map_scale: float | None, pdf: Path, page: int) -> str:
    """The printed map's scale: --map-scale, else the config, else the file name ("1-4000"),
    else read from the page."""
    if map_scale is not None:
        cfg.map_scale = map_scale
        return "--map-scale"
    if cfg.map_scale:
        return "settings"
    if cfg.scale_from_name and (named := name_parts(pdf.stem)[1]):
        cfg.map_scale = named
        return "the file name"
    if cfg.read_map_scale:
        cfg.map_scale = read_map_scale(pdf, page)
        return "read from the page" if cfg.map_scale else "unknown"
    return "unknown"


def strips(o: BuildOptions, cfg: Config, w: float, h: float, scale: float) -> tuple[float, float]:
    """The strips (mm) that the title, the north, the coordinates... take above and below a map ``w`` mm wide at this
    tactile scale, as build() writes them; none where they go in a box in a corner of the map (``info.box_from_mm``).
    ``h``: the height of the plate if it is fixed, else of the map."""
    scale = scale or cfg.map_scale or 0.0  # none asked: a map already tactile, as large as on the sheet
    title, metres_per_mm = plate_title(o, cfg, scale), scale / 1000 or None  # 1:1000 = 1 m on the ground per mm
    if info_box(cfg, w, h, title, o.geo, o.region_mm, metres_per_mm) is not None:
        return 0.0, 0.0
    mg = margins(cfg, w, title, o.geo, o.region_mm, metres_per_mm)
    return mg.top, mg.bottom


def plate_window(o: BuildOptions, cfg: Config) -> Rect:
    """--plate: the window, in mm on the page, that fills a plate of exactly ``o.plate_mm``
    at the tactile scale ``o.scale``. It is centred where the picked window (--crop) is,
    or on the page, and moved inside the page if it would stick out; a plate larger than the page
    holds all of it, and is flat beyond (Scene.blank_share). Its height leaves
    room for the margins (Braille title, north symbols, coordinates) on the plate, unless
    they go in a box in a corner of the map (``info.box_from_mm``): then the map fills the plate."""
    w, h = o.plate_mm
    drawing = cfg.recognition.tactile_drawing and not o.scale  # already tactile: as large as on the sheet, with no scale to choose
    if not o.scale and not drawing:
        raise ValueError("--plate needs --scale, the scale of the tactile map (for example --scale 1000)")
    if o.width_mm:
        raise ValueError("--plate already sets the width of the map: leave out --width")
    if not cfg.map_scale and not drawing:
        raise ValueError("--plate needs the scale of the printed map: add --map-scale (for example 5000)")
    if o.crop_mm is not None and len(o.crop_mm) != 4:
        raise ValueError("--plate needs a rectangle window (--crop with 4 numbers), not a polygon")
    page_w, page_h = page_size_mm(o.pdf, o.page)
    if o.crop_mm is None:
        cx, cy = page_w / 2, page_h / 2
    else:
        x0, y0, x1, y1 = o.crop_mm
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    map_h = h - sum(strips(o, cfg, w, h, o.scale))
    if h < lowest(o, cfg):
        name = o.title != "" and h >= lowest(replace(o, title="Giardini"), cfg)  # with a short name it would do
        raise i18n.Problem("pipeline.plate_long_name" if name else "pipeline.plate_no_room", least=least_height(o, cfg))
    enlarge = 1.0 if drawing else cfg.map_scale / o.scale  # mm on the plate per mm on the page
    ww, wh = w / enlarge, map_h / enlarge
    if o.crop_mm is None and wh > page_h and map_h == h:  # a box with the title: the room past the page is for it
        cy = page_h - wh / 2 if cfg.info.corner.startswith("top") else wh / 2
    if page_share(ww, wh, page_w, page_h) < cfg.size.min_map_share:
        if drawing:
            raise i18n.Problem("pipeline.plate_past_sheet", w=math.floor(page_w + 0.05), h=math.floor(page_h + h - map_h + 0.05))
        raise i18n.Problem("pipeline.plate_past_page", most=largest_scale(o, cfg, page_w, page_h))
    x0, y0 = (min(max(c - size / 2, min(0.0, page - size)), max(0.0, page - size)) for c, size, page in ((cx, ww, page_w), (cy, wh, page_h)))
    # Rounded as the description and the rebuild command write it, so a rebuild is identical.
    return (round(x0, 3), round(y0, 3), round(x0 + ww, 3), round(y0 + wh, 3))


def page_share(ww: float, wh: float, page_w: float, page_h: float) -> float:
    """How much of a window ``ww`` by ``wh`` the page fills, at most."""
    return min(1.0, page_w / ww) * min(1.0, page_h / wh)


def lowest(o: BuildOptions, cfg: Config) -> float:
    """How tall this plate must be (mm) for its writing to leave the map ``size.min_map_share`` of it, 10 mm at least. A long
    name on a small plate leaves a strip of map: who sees finds out on the page, a blind person with the plate in hand."""
    taken = sum(strips(o, cfg, *o.plate_mm, o.scale))
    return max(taken / (1 - cfg.size.min_map_share), taken + MIN_PLATE_MAP_MM) - 1e-6


def least_height(o: BuildOptions, cfg: Config) -> int:
    """The lowest plate as wide as this one, in whole mm, that is tall enough (``lowest``): the number ``plate_window`` gives
    to whoever asked for a lower one."""
    w, h = o.plate_mm
    for _ in range(20):  # the strips can change with the height: until they hold
        need = math.ceil(lowest(replace(o, plate_mm=(w, h)), cfg))
        if need <= h:
            break
        h = need
    return math.ceil(h)


def largest_scale(o: BuildOptions, cfg: Config, page_w: float, page_h: float) -> int:
    """The largest scale number, in two figures as one types it, at which the page still fills enough of this plate
    (``size.min_map_share``): the number ``plate_window`` gives to whoever asked for a larger one."""
    w, h = o.plate_mm

    def fills(scale: float) -> bool:
        map_h, k = max(h - sum(strips(o, cfg, w, h, scale)), 1e-6), scale / cfg.map_scale
        return page_share(w * k, map_h * k, page_w, page_h) >= cfg.size.min_map_share

    low, high = 1.0, float(o.scale)
    while high / low > 1.001:
        middle = math.sqrt(low * high)
        low, high = (middle, high) if fills(middle) else (low, middle)
    step = 10 ** max(math.floor(math.log10(high)) - 1, 0)
    n = math.floor(high / step) * step
    while n > step and not fills(n):
        n -= step
    return int(n)


def point_on_map(o: BuildOptions) -> None:
    """Stops where the point asked is not on the part of the map that goes on the plate."""
    if not o.geo:
        return
    page_w, page_h = page_size_mm(o.pdf, o.page)
    v = o.crop_mm or (0.0, 0.0, page_w, page_h)
    window = box(*v) if len(v) == 4 else Polygon(list(zip(v[::2], v[1::2], strict=True)))
    if not window.buffer(1e-3).covers(Point(o.geo[0].x_mm, o.geo[0].y_mm)):
        raise i18n.Problem("pipeline.point_outside")


def map_centre(o: BuildOptions, cfg: Config) -> tuple[float, float] | None:
    """The coordinate of the middle of the map's page: given, else at the end of the file name."""
    if o.map_centre:
        return o.map_centre
    text = name_parts(o.pdf.stem)[2] if cfg.app.centre_from_name else None
    if not text:
        return None
    lat, lon = (float(v) for v in text.split(","))
    return lat, lon


def located(o: BuildOptions, cfg: Config) -> BuildOptions:
    """The point asked, with its coordinates: as given, else worked out from that of the middle of the map. Where
    neither is known the plate has the cone alone: no QR code, no coordinates."""
    if len(o.geo) > 1:
        raise ValueError("one position point on a plate (--geo): the cone, with its QR code")
    if not o.geo or o.geo[0].known:
        return o
    p, centre = o.geo[0], map_centre(o, cfg)
    if centre and cfg.map_scale:
        page_w, page_h = page_size_mm(o.pdf, o.page)
        there = on_earth(centre, p.x_mm - page_w / 2, p.y_mm - page_h / 2, cfg.map_scale, cfg.position.north_deg)
        return replace(o, geo=(GeoPoint(p.x_mm, p.y_mm, *there),))
    cfg.position = replace(cfg.position, qr=False)
    return o


def pointed(o: BuildOptions, cfg: Config) -> tuple[BuildOptions, bool, tuple[float, float] | None, bool]:
    """The options with the point asked (``located``); whether the build puts one by itself (``wants_auto_point``), the
    coordinate of the middle of the map for it, and whether its QR code has room on the plate. Where it has none, or
    nobody knows where the map is, the code goes off (``cfg.position.qr``)."""
    o = located(o, cfg)
    auto = wants_auto_point(o, cfg)
    centre = map_centre(o, cfg) if auto and cfg.map_scale else None
    coded = not (centre and o.plate_mm) or auto_code_fits(o, cfg, centre)
    if (auto and not centre) or not coded:
        cfg.position = replace(cfg.position, qr=False)
    return o, auto, centre, coded


def with_code(o: BuildOptions, centre: tuple[float, float] | None) -> BuildOptions:
    """The options with the point of ``position.auto``, for the room its QR code takes: its place comes later."""
    return replace(o, geo=(GeoPoint(0.0, 0.0, *centre),)) if centre else o


def plate_ahead(o: BuildOptions) -> dict:
    """What page 1 of the app asks at every change, before a build: ``strips``, the ones of the plate as it will be built (its
    name, its writing, the settings saved with the map: all counts), where its size is known; and ``problem``, what
    would stop it."""
    cfg = load_config(o.config, o.heights, o.settings, o.overrides)
    set_map_scale(cfg, o.map_scale, o.pdf, o.page)
    o, _, centre, _ = pointed(o, cfg)
    whole, out = with_code(o, centre), {}
    if o.plate_mm and not (o.scale and cfg.map_scale) and not cfg.recognition.tactile_drawing:
        return out
    try:
        if o.plate_mm:
            out["strips"] = strips(whole, cfg, *o.plate_mm, o.scale)
            o = replace(o, crop_mm=plate_window(whole, cfg))
        elif o.crop_mm:
            check_window(o.pdf, o.page, o.crop_mm)
            xs, ys = o.crop_mm[::2], o.crop_mm[1::2]
            page_w, page_h = max(xs) - min(xs), max(ys) - min(ys)
            width = o.width_mm or (page_w if cfg.recognition.tactile_drawing else None)  # already tactile: as large as the sheet
            if width:
                out["strips"] = strips(whole, cfg, width, page_h * width / page_w, (cfg.map_scale or 0) * page_w / width)
        point_on_map(o)
    except i18n.Problem as e:
        out["problem"] = e
    return out


def wants_auto_point(o: BuildOptions, cfg: Config) -> bool:
    """Whether the build puts the cone at the middle of the plate by itself (``position.auto``): no point asked, not a
    test tile. Its QR code too, where the map's scale and the coordinate of its middle are known."""
    return cfg.position.auto == "middle" and not o.geo and o.region_mm is None


def auto_code_fits(o: BuildOptions, cfg: Config, centre: tuple[float, float]) -> bool:
    """Whether the QR code of ``position.auto`` goes on a plate of fixed size: not where the map would have less than
    ``position.auto_map_share`` of its height, and more without the code. Nobody asked for it: the map comes first."""
    w, h = o.plate_mm
    if not (cfg.position.qr and cfg.map_scale and o.scale):
        return True
    title, metres_per_mm, there = plate_title(o, cfg, o.scale), o.scale / 1000, (GeoPoint(0.0, 0.0, *centre),)
    if info_box(cfg, w, h, title, there, None, metres_per_mm) is not None:
        return True
    plain = replace(cfg, position=replace(cfg.position, qr=False))
    coded, bare = (m.top + m.bottom for m in (margins(c, w, title, there, None, metres_per_mm) for c in (cfg, plain)))
    return h - coded >= cfg.position.auto_map_share * h or bare >= coded


def auto_point(o: BuildOptions, cfg: Config, scene: Scene, title: str, centre: tuple[float, float] | None) -> GeoPoint:
    """The point of ``position.auto``: the middle of the window (of a polygon, a place inside it), moved off
    the cuts of a plate in pieces, where the cone would be cut in two; if blank paper is there, the map's nearest place."""
    k = cfg.width_mm / (scene.width_pt * PT_TO_MM)  # plate mm per page mm
    x0, y0 = scene.page_rect[:2]
    w, h = cfg.width_mm, scene.height_pt * PT_TO_MM * k
    x, y = w / 2, h / 2  # on the map's part of the plate, from its top-left corner
    if scene.is_polygon and not scene.blank_share:
        p = scene.window.centroid if scene.window.contains(scene.window.centroid) else scene.window.representative_point()
        x, y = (p.x - x0) * PT_TO_MM * k, (p.y - y0) * PT_TO_MM * k
    else:
        there = (GeoPoint(0.0, 0.0, *centre),) if centre else ()
        metres_per_mm = cfg.map_scale / k / 1000 if cfg.map_scale else None
        mg = None if info_box(cfg, w, h, title, there, None, metres_per_mm) else margins(cfg, w, title, there, None, metres_per_mm)
        top, total = (mg.top, mg.top + h + mg.bottom) if mg else (0.0, h)
        reach = cfg.position.pin_mm / 2 + cfg.position.clear_mm
        plan = pieces.plan(w, total, cfg)
        if plan is not None:
            x = _off(x, plan.xs[1:-1], reach, w)
            y = _off(y, [total - c - top for c in plan.ys[1:-1]], reach, h)
        if scene.blank_share:
            room = scene.window.buffer(-reach / k / PT_TO_MM)
            p = nearest_points(scene.window if room.is_empty else room, Point(x0 + x / k / PT_TO_MM, y0 + y / k / PT_TO_MM))[0]
            x, y = (p.x - x0) * PT_TO_MM * k, (p.y - y0) * PT_TO_MM * k
    px, py = round(x0 * PT_TO_MM + x / k, 3), round(y0 * PT_TO_MM + y / k, 3)  # page mm, as --geo writes it
    if not centre:  # the cone alone: nobody knows where it is
        return GeoPoint(px, py)
    page_w, page_h = page_size_mm(o.pdf, o.page)
    return GeoPoint(px, py, *on_earth(centre, px - page_w / 2, py - page_h / 2, cfg.map_scale, cfg.position.north_deg))


def _off(v: float, cuts: list[float], reach: float, length: float) -> float:
    """``v``, or the nearest place to it at least ``reach`` from every cut and from the two ends."""
    tries = [v, *(c + s * reach for c in cuts for s in (1, -1))]
    free = [t for t in tries if reach <= t <= length - reach and all(abs(t - c) >= reach - 1e-9 for c in cuts)]
    return min(free, key=lambda t: abs(t - v)) if free else v


def fit_height(relief, cfg: Config) -> None:
    """``relief.max_height_mm``: where the contour lines of the map would make slopes higher than that, a lower step for
    every one of them, in whole layers, so that the whole hill is there (``relief.asked_mm``: the step asked)."""
    step, levels = cfg.relief.step_mm, relief.levels
    if not levels or levels * step <= cfg.relief.max_height_mm + 1e-6:
        return
    layer = cfg.printer.layer_mm
    relief.asked_mm = step
    cfg.relief = replace(cfg.relief, step_mm=round(max(1, int(cfg.relief.max_height_mm / levels / layer + 1e-6)) * layer, 6))


def _set_size(cfg: Config, o: BuildOptions, scene_width_pt: float, sg: SizeSuggestion) -> str:
    """Set the printed map width; returns where it came from."""
    if o.plate_mm:
        cfg.width_mm = float(o.plate_mm[0])
        return "--plate"
    if o.width_mm:
        cfg.width_mm = o.width_mm
        return "--width"
    if o.scale:
        if not cfg.map_scale:
            raise ValueError("--scale needs the scale of the printed map: add --map-scale (e.g. 5000)")
        # Rounded as settings_used.toml writes it, so a rebuild from that file is identical.
        cfg.width_mm = round(scene_width_pt * PT_TO_MM * cfg.map_scale / o.scale, 3)
        return "--scale"
    if cfg.width_mm:
        return "output.width_mm"
    cfg.width_mm = round(sg.width_mm, 3)  # of a map already tactile: that of the sheet
    return "suggested"


def write_model(t: TactileModel, out: Path, name: str, cfg: Config, prefix: str = "") -> dict:
    """The plate's STL, at most ``output.max_triangles`` triangles where it can be done: a coarser
    definition, then (``output.split_over_max``) as many files as it takes, ``NAME_1.stl``, ``NAME_2.stl``...
    A plate larger than the printer's bed is written in pieces instead (pieces.py),
    ``NAME_A1.stl``, ``NAME_A2.stl``..., each within ``output.max_triangles``, more than the bed asks if needed; ``prefix`` goes
    before the name cut under each piece (``L`` for the legend's)."""
    for old in out.glob(f"{name}_*.stl"):
        old.unlink()
    plan = pieces.plan_for(t, cfg, prefix)
    if plan is not None:
        return _write_pieces(t, out, name, cfg, plan, prefix)
    solid, definition = solid_within(t, cfg.max_triangles)
    if not cfg.max_triangles or definition["triangles"] <= cfg.max_triangles or not cfg.split_over_max:
        return {**write_stl(solid, out / f"{name}.stl", printable=True), "definition": definition, "files": [f"{name}.stl"]}
    (out / f"{name}.stl").unlink(missing_ok=True)
    cut = [write_stl(one, out / f"{name}_{i}.stl") for i, one in enumerate(split_within(solid, cfg.max_triangles), 1)]
    return {"triangles": sum(h["triangles"] for h in cut), "open_edges": sum(h["open_edges"] for h in cut),
            "genus": max(h["genus"] for h in cut), "volume_mm3": round(sum(h["volume_mm3"] for h in cut), 3),
            "status": "; ".join(sorted({h["status"] for h in cut})), "definition": definition,
            "files": [f"{name}_{i}.stl" for i in range(1, len(cut) + 1)], "split": cut,
            "bounds_mm": [min(h["bounds_mm"][k] for h in cut) for k in range(3)] + [max(h["bounds_mm"][k] for h in cut) for k in range(3, 6)]}


def _write_pieces(t: TactileModel, out: Path, name: str, cfg: Config, plan: pieces.Pieces, prefix: str) -> dict:
    """The plate in pieces that fit the printer's bed, one STL each (``write_model``). Where a piece still has more than
    ``output.max_triangles`` (``output.split_over_max``), the plate is cut in more pieces than the bed asks."""
    kept: dict = {}

    def largest(solid) -> int:  # the definition is chosen on the largest piece, as it will be written
        kept["whole"], kept["solids"] = solid, pieces.cut(solid, plan)
        return max(s.num_tri() for s in kept["solids"])

    (out / f"{name}.stl").unlink(missing_ok=True)
    _, definition = solid_within(t, cfg.max_triangles, largest, len(plan.pieces))
    asked = len(plan.pieces)
    while cfg.split_over_max and cfg.max_triangles and definition["triangles"] > cfg.max_triangles:
        more = pieces.one_more(plan)
        if more is None:  # smaller pieces would be hard to put together
            break
        plan = pieces.plan_for(t, cfg, prefix, more)
        definition["triangles"] = largest(kept["whole"])
    rows = []
    for piece, solid in zip(plan.pieces, kept["solids"]):
        if solid.is_empty():
            continue
        file = f"{name}_{piece.name}.stl"
        rows.append({**write_stl(pieces.label(solid, piece, cfg, prefix), out / file), "name": piece.name, "file": file,
                     "size_mm": [round(v, 1) for v in piece.size]})
    return {"triangles": sum(r["triangles"] for r in rows), "open_edges": sum(r["open_edges"] for r in rows),
            "genus": max(r["genus"] for r in rows), "volume_mm3": round(sum(r["volume_mm3"] for r in rows), 3),
            "status": "; ".join(sorted({r["status"] for r in rows})), "definition": definition,
            "files": [r["file"] for r in rows], "pieces": {**plan.as_dict(), "files": rows, "label": cfg.pieces.label,
                                                           "move_mm": cfg.pieces.move_mm, "prefix": prefix,
                                                           "bed_asks": asked, "max_triangles": cfg.max_triangles},
            "bounds_mm": [min(r["bounds_mm"][k] for r in rows) for k in range(3)]
            + [max(r["bounds_mm"][k] for r in rows) for k in range(3, 6)]}


def _write_model(t: TactileModel, out: Path, name: str, parts_dir: str, cfg: Config,
                 prefix: str = "") -> tuple[dict, list[dict]]:
    stl = write_model(t, out, name, cfg, prefix)
    colours = class_colours(cfg, "forest")
    title = t.plain_title or name
    every = build_parts(t, cfg.top_skin_mm, colours)
    shutil.rmtree(out / parts_dir, ignore_errors=True)  # no part of an earlier build stays beside these
    plan = stl.get("pieces")
    if not plan:
        return stl, write_parts(every, out / parts_dir, title)
    # One folder of parts for each piece (parts/A1, parts/A2...), cut where the plate is cut.
    p = pieces.plan_for(t, cfg, prefix, (plan["columns"], plan["rows"]))
    cut = [pieces.cut(part.solid, p) for part in every]
    rows = []
    for i, piece in enumerate(p.pieces):
        mine = [replace(part, solid=pieces.label(cut[k][i], piece, cfg, prefix) if part.kind == "base" else cut[k][i])
                for k, part in enumerate(every) if not cut[k][i].is_empty()]
        if mine:
            rows += [{**r, "file": f"{piece.name}/{r['file']}", "piece": piece.name}
                     for r in write_parts(mine, out / parts_dir / piece.name, f"{title}, {piece.name}")]
    return stl, rows


def write_settings(cfg: Config, path: Path, pdf_name: str) -> None:
    header = (i18n.t("pipeline.settings_header", pdf=pdf_name) + "\n"
              + "\n".join(f"  {s}" for s in cfg.sources)
              + "\n" + i18n.t("pipeline.settings_again") + "\n" + i18n.t("pipeline.settings_rules"))
    path.write_text(to_toml(settings_dict(cfg), header), encoding="utf-8")


def switchable_classes(items, cfg: Config) -> list[str]:
    """Classes found in the map that can be shown: on, or switched off (for the tuner)."""
    found = {c.source or c.cls for c in items}
    return sorted(c for c in found if c in cfg.classes and cfg.classes[c].role != "ignore")


def _arg(v) -> str:
    v = str(v)
    return f'"{v}"' if " " in v else v


def rebuild_command(o: BuildOptions) -> str:
    """The command that builds this model again with the tuner's settings.toml on top:
    the same PDF, area and config, and this build's settings_used.toml."""
    cmd = ["pdf-map-to-stl", "build", _arg(o.pdf)]
    if o.page:
        cmd += ["--page", str(o.page)]
    if o.crop_mm:
        cmd.append("--crop=" + ",".join(f"{v:g}" for v in o.crop_mm))  # "=": the first number can be below 0
    if o.plate_mm and o.crop_mm and past_page(o.crop_mm, *page_size_mm(o.pdf, o.page)):  # a window alone is cut to the page
        cmd += ["--plate", ",".join(f"{v:g}" for v in o.plate_mm)]
        for flag, v in (("--scale", o.scale), ("--map-scale", o.map_scale)):
            cmd += [flag, f"{v:g}"] if v else []
    if o.config:
        cmd += ["-c", _arg(o.config)]
    if o.title is not None:
        cmd += ["--title", f'"{o.title}"']
    for p in o.geo:
        cmd += ["--geo", f"{p.x_mm:g},{p.y_mm:g}" + (f",{p.lat:.7f},{p.lon:.7f}" if p.known else "")]
    cmd += ["--settings", _arg(o.out / "settings_used.toml"), "--settings", "settings.toml", "-o", _arg(o.out)]
    return " ".join(cmd)


def _stl_files(stl: dict) -> list[dict]:
    """What write_model wrote, one entry per file when the plate is in pieces."""
    return stl["pieces"]["files"] if stl.get("pieces") else [stl]


def input_warnings(validation: dict, cfg: Config, stls: list[dict], inventory: list[dict] = (), unknown: float = 0.0,
                   no_driveways: bool = False, railway: str = "") -> list[str]:
    """Signs that the input, not the map, is the problem: a model that disagrees with the
    PDF, a window that could hardly be checked, an STL that is not closed, symbols known
    only by their nearest colour, symbol sizes that differ from the rules, a mesh repair that failed."""
    out = []
    nearest = [r for r in inventory if "[nearest colour" in r["isom"]]
    def pct(x: float, spec: str) -> str:
        return format(x, spec).replace(".", i18n.t("number.decimal_mark"))

    if unknown > cfg.recognition.max_unknown_share:
        out.append(i18n.t("pipeline.warn_unknown", pct=pct(unknown, ".0%")))
    if nearest:
        out.append(i18n.t("pipeline.warn_nearest_one") if len(nearest) == 1 else i18n.t("pipeline.warn_nearest", n=len(nearest)))
    if cfg.size_scale_used != 1.0:
        out.append(i18n.t("pipeline.warn_size_scale", factor=i18n.num(cfg.size_scale_used), note=cfg.size_scale_note))
    v = validation.get("metrics") if validation else None
    if v and v.get("missing_mm2", 0.0) >= cfg.printer.min_raised_mm ** 2:  # a map already tactile: what is lost could be felt
        out.append(i18n.t("pipeline.warn_missing_black"))
    elif v and v["accuracy"] < cfg.validate.min_agreement:
        out.append(i18n.t("pipeline.warn_agreement", pct=pct(v["accuracy"], ".1%"),
                          min=pct(cfg.validate.min_agreement, ".0%")))
    share = v.get("checked_share_of_window") if v else None
    if share is not None and share < cfg.validate.min_checked_share:
        out.append(i18n.t("pipeline.warn_checked", pct=pct(share, ".0%"), min=pct(cfg.validate.min_checked_share, ".0%")))
    if no_driveways:
        out.append(i18n.t("pipeline.warn_no_driveways"))
    if railway:
        out.append(i18n.t(f"pipeline.warn_{railway}"))
    if any(s.get("repair_failed") or (s.get("definition") or {}).get("repair_failed") for s in stls):
        out.append(i18n.t("pipeline.warn_repair_failed"))
    for s in stls:
        if s.get("open_edges"):
            out.append(i18n.t("pipeline.warn_open_edges_file", file=s["file"], n=s["open_edges"]) if "file" in s
                       else i18n.t("pipeline.warn_open_edges", n=s["open_edges"]))
    return out


PROGRESS_STEPS = ("settings", "page", "symbols", "size", "model", "legend", "check", "files", "validate")


def step_line(n: int, total: int, name: str, code: str | None = None) -> str:
    """The line of a step of ``build`` ("Passo 2 di 9: …"), in the language ``code`` (the current one if not given)."""
    code = code or i18n.language()
    return i18n.text_in(code, "progress.step", n=n, total=total, what=i18n.text_in(code, f"progress.{name}"))


def build(o: BuildOptions, progress: Callable[[int, int, str], None] | None = None) -> dict:
    """Build the tactile model and every file of it in ``o.out``. ``progress``, if given, is called at each step with
    its number, how many there are and its name (one of ``PROGRESS_STEPS``): ``step_line`` puts it in words."""
    t0 = time.perf_counter()
    o.out.mkdir(parents=True, exist_ok=True)
    # Until the last file is written, a note says the build is not finished: a build stopped half
    # way (an error, the computer out of memory) leaves STL files that look like a result.
    unfinished = o.out / i18n.t("pipeline.unfinished_file")
    unfinished.write_text(i18n.t("pipeline.unfinished_text") + "\n", encoding="utf-8")

    def step(name: str) -> None:
        if progress:
            progress(steps.index(name) + 1, len(steps), name)

    # 1. Configuration: symbol rules, tactile classes and every setting (+ settings files).
    cfg = load_config(o.config, o.heights, o.settings, o.overrides)
    drawing = cfg.recognition.tactile_drawing  # a map already tactile: its black, no legend, no slopes
    if drawing:
        cfg.relief = replace(cfg.relief, enabled=False)
    steps = [s for s in PROGRESS_STEPS if not (s == "validate" and not o.validate or s == "legend" and drawing)]
    step("settings")

    # 2. Scene: every paint operation of the page (or crop) as a clipped polygon. A fixed
    #    plate (--plate) first sets the window that fills it.
    map_scale_source = set_map_scale(cfg, o.map_scale, o.pdf, o.page)
    o, auto, centre, coded = pointed(o, cfg)  # auto: position.auto puts a point at the middle, once the window is known
    if o.plate_mm:
        o = replace(o, crop_mm=plate_window(with_code(o, centre), cfg))
    point_on_map(o)
    step("page")
    scene = load_scene(o.pdf, o.page, o.crop_mm, cfg.smoothing.curve_step_mm, screens=not drawing, whole=bool(o.plate_mm))

    # 3. Classify and compose: which terrain is visible where; which objects sit on top.
    step("symbols")
    m = drawing_map(scene) if drawing else map_ends(build_map(scene, cfg), cfg)
    scene = m.scene  # where the map ends before the window does, its edge is the window (paper.py)

    # 4. Size: suggested from the map's details; --width, --scale or the settings override it.
    step("size")
    suggestion = sheet_size(scene, cfg) if drawing else suggest_size(m, cfg)
    size_source = _set_size(cfg, o, scene.width_pt, suggestion)
    size_lines = describe_size(suggestion, cfg, cfg.width_mm, size_source)
    if o.plate_mm and o.scale:
        x0, y0, x1, y1 = o.crop_mm
        filled = abs((y1 - y0) * cfg.map_scale / o.scale - o.plate_mm[1]) < 0.05  # the information in a box on the map
        size_lines.append(i18n.t("size.plate_fixed_box" if filled else "size.plate_fixed", w=i18n.num(o.plate_mm[0]),
                                 h=i18n.num(o.plate_mm[1]), scale=f"{o.scale:g}", ww=i18n.num(x1 - x0, ".1f"),
                                 wh=i18n.num(y1 - y0, ".1f")))
        if not coded:
            size_lines.append(i18n.t("size.no_code"))
    write_settings(cfg, o.out / "settings_used.toml", o.pdf.name)

    # 5. Tactile model and legend at print scale; one body and one part per layer each.
    title = plate_title(o, cfg, cfg.map_scale * scene.width_pt * PT_TO_MM / cfg.width_mm)
    if auto:
        o = replace(o, geo=(auto_point(o, cfg, scene, title, centre),))
    relief = None
    if cfg.relief.enabled and cfg.relief.context_mm:  # read the contours on a larger area, then cut to the window
        whole = build_map(load_scene(o.pdf, o.page, cfg.relief.context_mm, cfg.smoothing.curve_step_mm), cfg)
        relief = clip_relief(find_relief(whole, cfg), m.scene.area)
    elif cfg.relief.enabled:
        relief = find_relief(m, cfg)
    if relief is not None:
        fit_height(relief, cfg)
    step("model")
    t = build_layers(m, cfg, o.region_mm, title, o.geo, relief)
    stl, parts = _write_model(t, o.out, "model", "parts", cfg)
    legend, legend_stl, legend_parts = None, {}, []
    if drawing:  # whoever drew the map has made its legend: none of an earlier build stays here
        shutil.rmtree(o.out / "legend_parts", ignore_errors=True)
        for old in [*o.out.glob("legend*.stl"), o.out / "legend_preview.png"]:
            old.unlink(missing_ok=True)
    else:
        step("legend")
        legend = build_legend(classes_in_model(t, cfg), cfg, textures=t.textures, you=bool(t.positions), code=bool(t.qr))  # as the textures came out on the map
        legend_stl, legend_parts = _write_model(legend, o.out, "legend", "legend_parts", cfg, prefix="L")
    for old in OLD_FILES:
        (o.out / old).unlink(missing_ok=True)

    # 6. Can it be read by touch?
    step("check")
    check = check_model(t, cfg)
    step("files")

    # 7. Things to read and look at.
    colours = class_colours(cfg, m.background_class)
    source = i18n.t("pipeline.source", pdf=o.pdf.name, page=o.page + 1) + (
        f", {describe_window(o.crop_mm)}" if o.crop_mm else "")
    cut = stl.get("pieces")  # the plate in pieces that fit the printer's bed (pieces.py), or None
    reader, notes = describe(t, cfg, check.summary, source, output_files(stl, legend is not None), m.items, size_lines, relief, cut,
                             legend_stl.get("pieces"), legend.braille_texts if legend else None)
    write_description(reader, o.out / "description.txt")  # for whoever reads the plate
    write_description(notes, o.out / "build_notes.txt")  # for whoever makes and prints it
    for old in o.out.glob("*.png"):  # the crop picture's name depends on the language
        if old.name in CROP_FILES:
            old.unlink()
    crop_file = i18n.t("pipeline.crop_file")
    crop_image(scene, t, cut if o.region_mm is None else None).save(o.out / crop_file)
    if t.relief:
        terraces_image(t, colours).save(o.out / "relief_levels.png")
    plate = relief_image(t, colours)
    (plate_pieces_image(plate, t, cut) if cut else plate).save(o.out / "relief_preview.png")
    if legend:
        relief_image(legend, colours).save(o.out / "legend_preview.png")
    check_image(t, check.problems).save(o.out / "tactile_check.png")
    write_layers_svg(t, colours, o.out / "layers.svg")
    symbols, unknown = unknown_symbols(m, cfg, o.pdf, o.page), unknown_share(m)
    write_tuner(t, colours, o.out / "tuner.html", o.pdf.name, cfg, check.summary, switchable_classes(m.items, cfg),
                rebuild_command(o), symbols)
    inventory = symbol_inventory(m)
    write_csv(inventory, o.out / "symbols.csv")
    validation = {}
    if o.validate:
        step("validate")
        v = validate_drawing(m, cfg) if drawing else validate(m, cfg)
        v.class_image.save(o.out / "classes.png")
        v.error_image.save(o.out / "validation_errors.png")
        validation = {"metrics": v.metrics, "per_class": v.per_class}

    report = {
        "pdf": str(o.pdf),
        "page": o.page,
        "crop_mm": o.crop_mm,
        "region_mm": o.region_mm,
        "scene": scene.stats,
        "model": {
            "width_mm": round(t.width_mm, 3),
            "height_mm": round(t.height_mm, 3),
            "base_mm": t.base_mm,
            "map_box_mm": [round(v, 3) for v in t.map_box],
            "scale_model_mm_per_pdf_mm": round(t.scale * 72 / 25.4, 4),
            "tactile_scale": round(tactile_scale(cfg, t)),
            "map_scale": cfg.map_scale,
            "map_scale_source": map_scale_source,
            "braille_title": t.title,
            "writing": cfg.letters.show,
            "letters": t.letters,
        },
        "size": {**suggestion.as_dict(), "used_width_mm": round(cfg.width_mm, 3), "source": size_source,
                 "plate_mm": list(o.plate_mm) if o.plate_mm else None, "window_mm": list(o.crop_mm or ()),
                 "lines": size_lines},
        "positions": t.positions,
        "scale_bar": t.scale_bar,
        "qr": t.qr,
        "relief": None if relief is None else {
            "levels": relief.levels, "lines": relief.lines, "ticks": relief.ticks, "note": relief.note,
            "lift_mm": [round(dz, 3) for _, dz in t.relief],
            "top_mm": round(t.surface.top if t.surface is not None else max((dz for _, dz in t.relief), default=0.0), 3)},
        "layers": layer_summary(t),
        "textures": {cls: asdict(use) for cls, use in sorted(t.textures.items())},
        "stl": stl,
        "pieces": cut,
        "crop_image": crop_file,
        "parts": parts,
        "legend_stl": legend_stl,
        "legend_parts": legend_parts,
        "tactile_check": check.summary,
        "generalized": t.generalized,
        "settings": cfg.sources,
        "validation": validation,
        "unclassified": [r for r in inventory if r["class"] == "unclassified"],
        "unknown_symbols": sum(s["state"] == "unknown" for s in symbols),
        "outlines": m.outlines,
        "unknown_share": round(unknown, 4),
        "no_driveways": m.scene.no_driveways,
        "railway": t.railway_text,
        "blank_share": round(m.scene.blank_share, 4),
        "readable": unknown <= cfg.recognition.max_unknown_share,
        "warnings": input_warnings(validation, cfg, [*_stl_files(stl), *(_stl_files(legend_stl) if legend_stl else []), *parts, *legend_parts],
                                   inventory, unknown, m.scene.no_driveways, t.railway_text),
        # Pieces too small to print, left out of the STL: crumbs of the geometry (cut ends of the water's waves,
        # 0.0001 mm2 and less, the largest 0.15 x 0.44 mm on the Giardini Margherita): here, not in build_notes.txt,
        # where 139 of them would only alarm the operator.
        "specks_left_out": specks(t),
        "recognition": {"size_scale": cfg.size_scale_used, "note": cfg.size_scale_note, "maker": cfg.maker_used,
                        "maker_rules": sum(1 for r in cfg.rules_in_use if r.maker)},
        "seconds": round(time.perf_counter() - t0, 2),
    }
    write_json(report, o.out / "report.json")
    for code in i18n.languages():  # finished: the note goes, in whichever language an earlier build left it
        (o.out / i18n.text_in(code, "pipeline.unfinished_file")).unlink(missing_ok=True)
    return report


def suggest(pdf: Path, page: int = 0, crop_mm: Window | None = None, config: Path | None = None,
            settings: tuple = (), overrides: tuple = (), map_scale: float | None = None) -> tuple[SizeSuggestion, list[str]]:
    """Only the suggested size of a map (or part of it), without building: quick."""
    cfg = load_config(config, None, settings, overrides)
    set_map_scale(cfg, map_scale, pdf, page)
    drawing = cfg.recognition.tactile_drawing
    scene = load_scene(pdf, page, crop_mm, cfg.smoothing.curve_step_mm, screens=not drawing)
    sg = sheet_size(scene, cfg) if drawing else suggest_size(map_ends(build_map(scene, cfg), cfg), cfg)
    return sg, describe_size(sg, cfg, sg.width_mm, "")


@dataclass
class LegendOptions:
    pdf: Path
    out: Path
    config: Path | None = None
    heights: Path | None = None
    page: int = 0
    crop_mm: Window | None = None
    title: str = DEFAULT_TITLE
    settings: tuple = ()
    overrides: tuple = ()


def build_legend_sample(o: LegendOptions) -> dict:
    """A stand-alone tactile legend with every tactile symbol found in a map (or crop)."""
    o.out.mkdir(parents=True, exist_ok=True)
    cfg = load_config(o.config, o.heights, o.settings, o.overrides)
    scene = load_scene(o.pdf, o.page, o.crop_mm, cfg.smoothing.curve_step_mm)
    write_settings(cfg, o.out / "settings_used.toml", o.pdf.name)
    classes, sources = classes_in_map(classify(scene, cfg), cfg)
    legend = build_legend(classes, cfg, o.title)
    stl, parts = _write_model(legend, o.out, "legend", "parts", cfg)
    (o.out / "legend.txt").write_text(
        legend_text(classes, cfg, legend, sources) + "\n" + i18n.t("legend_sample.made_from", pdf=o.pdf.name) + "\n"
        + i18n.t("legend_sample.files") + "\n",
        encoding="utf-8",
    )
    relief_image(legend, class_colours(cfg, "forest")).save(o.out / "legend_preview.png")
    report = {"pdf": str(o.pdf), "classes": classes, "sources": {k: sorted(v) for k, v in sources.items()},
              "legend_stl": stl, "parts": parts,
              "size_mm": [round(legend.width_mm, 1), round(legend.height_mm, 1)]}
    write_json(report, o.out / "legend_report.json")
    return report
