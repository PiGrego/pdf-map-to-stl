"""The model explained in plain text, in the build's language, in two files:

* ``description.txt``, for whoever reads the plate: its size and scale, how to hold it,
  the legend, an overview of what is where, and where it is on Earth. One sentence per
  line, no setting names, file names or links, numbers a listener can follow.
* ``build_notes.txt``, for whoever makes and prints it: the window, the size, every change
  the tool made on its own (and the setting that controls it), the tactile check, links
  and the files.

Both are written for screen readers and for sighted helpers alike: short lines, lists
rather than tables, no colours. The texts are in ``locales/``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from shapely.geometry import box

from .compose import RING_NOTE, Classified
from .config import Config
from .i18n import num, t, version_text
from .legend import classes_in_model, feel, shown_pattern
from .model3d import TactileModel
from .outlines import DASH_NOTE, NOTE, ROW_NOTE
from .scene import PT_TO_MM
from .tactile_check import summary_lines


def tactile_scale(cfg: Config, tm: TactileModel) -> float:
    """Scale of the model (e.g. 1000 for 1:1000), or 0 if the map scale is unknown."""
    return cfg.map_scale / (tm.scale / PT_TO_MM) if cfg.map_scale else 0.0


def _name(cfg: Config, cls: str) -> str:
    tc = cfg.classes.get(cls)
    return tc.legend_label if tc else cls.replace("_", " ")


def automatic_changes(cfg: Config, tm: TactileModel, items: list[Classified]) -> list[str]:
    """Every decision the tool took on its own, in words, with the setting behind it."""
    sm, gen, f = cfg.smoothing, cfg.generalize, cfg.features
    lines = [t("describe.settings_used", sources=t("describe.then").join(cfg.sources))]

    # Which map symbols became which tactile class, and which were left out.
    symbols: dict[str, set[str]] = defaultdict(set)
    merged: dict[str, set[str]] = defaultdict(set)
    hidden: Counter = Counter()
    for c in items:
        if c.role == "ignore":
            hidden[c.source or c.cls] += 1
        else:
            symbols[c.cls].add(c.isom)
            if c.source and c.source != c.cls:
                merged[c.cls].add(c.source)
    shown = {lyr.cls for lyr in tm.tactile_layers()}
    joined = {c: tc.same_as for c, tc in cfg.classes.items() if tc.same_as and c in symbols}
    for c, target in joined.items():  # "Unisci a…": its symbols are shown as the other class
        symbols[target] |= symbols.pop(c)
    if cfg.size_scale_used != 1.0:
        lines.append(t("describe.size_scale", factor=num(cfg.size_scale_used), note=cfg.size_scale_note))
    makers = sorted({r.maker for r in cfg.rules_in_use if r.maker})
    if makers:  # rules of the program that made the PDF ([[symbol]] maker)
        lines.append(t("describe.maker", maker=", ".join(makers), n=sum(1 for r in cfg.rules_in_use if r.maker)))
    nearest = sorted({c.isom for c in items if "[nearest colour" in c.isom})
    if nearest:
        lines.append(t("describe.nearest_one") if len(nearest) == 1 else t("describe.nearest", n=len(nearest)))
    if joined:
        lines.append(t("describe.joined", list=", ".join(
            t("describe.joined_item", off=_name(cfg, c), shown=_name(cfg, target)) for c, target in sorted(joined.items()))))
    edges = sum(1 for c in items if c.isom.endswith((NOTE, DASH_NOTE, ROW_NOTE)))
    if edges:
        lines.append(t("describe.not_walls", n=edges))
    rings = sum(1 for c in items if c.isom.endswith(RING_NOTE))
    if rings:
        basins = any(lyr.cls == cfg.recognition.fill_rings_symbol for lyr in tm.layers)
        lines.append(t("describe.basins" if basins else "describe.rings", n=rings, mm=num(cfg.recognition.fill_rings_max_mm)))
    lines.append(t("describe.grouped"))
    for cls in sorted(symbols, key=lambda c: (cfg.classes[c].role, c)):
        if cls not in shown:
            continue
        extra = "".join(t("describe.merged", off=_name(cfg, s), shown=_name(cfg, cls), cls=s) for s in sorted(merged[cls]))
        lines.append(f"- {_name(cfg, cls)}: " + "; ".join(sorted(symbols[cls])) + extra + ".")
    if hidden:
        off = [t("describe.switched_off", name=_name(cfg, s)) if s in cfg.classes and cfg.classes[s].role != "ignore"
               else _name(cfg, s) for s in sorted(hidden)]
        lines.append(t("describe.not_shown", names=", ".join(off)))

    # Textures (as they came out on the map) and symbols.
    patterns = {c: shown_pattern(cfg, c, tm.textures) for c in sorted(shown)}
    textured = [f"{_name(cfg, c)}: {p.describe()}" for c, p in patterns.items() if p]
    if not f.textures:
        lines.append(t("describe.textures_off"))
    elif textured:
        lines.append(t("describe.textures", list="; ".join(textured)))
    lines += narrow_texture_lines(cfg, tm)
    counts = Counter(c.cls for c in items if c.role == "object")
    standard = [t("describe.standard_item", name=_name(cfg, c), size=num(cfg.classes[c].size_mm),
                  shape=t(f"shape.{cfg.shape(c)}"), count=counts[c])
                for c in sorted(shown) if cfg.shape(c)]
    if standard:
        lines.append(t("describe.standard", list="; ".join(standard)))
    elif not f.standard_symbols:
        lines.append(t("describe.as_drawn_points"))

    # Line objects and smoothing.
    drawn = [c for c in sorted(shown) if cfg.classes[c].role == "object" and not cfg.shape(c)]
    if drawn:
        widths = "; ".join(t("describe.width_item", name=_name(cfg, c), width=num(cfg.classes[c].min_width_mm))
                           for c in drawn)
        how = t("describe.widened", widths=widths) if gen.widen_objects else t("describe.not_widened")
        lines.append(t("describe.lines", how=how, cap=t(f"describe.cap.{sm.line_cap}"), cap_value=sm.line_cap,
                       join=t(f"describe.join.{sm.line_join}"), join_value=sm.line_join))
    lines.append(t("describe.curves", step=num(sm.curve_step_mm), segments=sm.arc_segments))
    outline = t("describe.simplified", mm=num(sm.simplify_mm)) if sm.simplify_mm else t("describe.exact")
    corners = t("describe.rounded", mm=num(sm.round_corners_mm)) if sm.round_corners_mm else t("describe.as_drawn")
    lines.append(t("describe.outlines", outline=outline, corners=corners))

    # Generalisation, with what it did on this map.
    g = tm.generalized or {}
    steps = []
    if gen.clean_slivers:
        steps.append(t("describe.slivers", n=g.get("slivers_moved", 0), mm=num(gen.sliver_mm)))
    if gen.open_passages:
        steps.append(t("describe.passages", n=g.get("passages_opened", 0), mm=num(cfg.tactile.min_gap_mm)))
    if gen.widen_thin:
        steps.append(t("describe.widen_thin", n=g.get("thin_parts_widened", 0), mm=num(cfg.tactile.min_feature_mm)))
    if gen.merge_close_objects:
        merges = ", ".join(f"{_name(cfg, c)} {n}" for c, n in sorted(g.get("objects_merged", {}).items()))
        steps.append(t("describe.merges", mm=num(gen.merge_gap_mm), merges=merges or t("describe.none")))
    if g.get("corners_rounded"):
        steps.append(t("describe.corners_rounded", n=g["corners_rounded"]))
    steps.append(t("describe.min_area", mm2=num(gen.min_area_mm2)))
    lines.append(t("describe.generalisation", steps="; ".join(steps)))
    return lines


def _points(pts: list) -> str:
    return "; ".join(t("describe.xy", x=num(x), y=num(y)) for x, y in pts)


def narrow_texture_lines(cfg: Config, tm: TactileModel) -> list[str]:
    """For the operator: which textured areas have pieces with a fitted pattern or none,
    and the setting behind it (``generalize.narrow_texture``)."""
    gen, lines, items = cfg.generalize, [], []
    flat = [_name(cfg, c) for c, u in sorted(tm.textures.items()) if u.flat]
    if flat:
        lines.append(t("describe.flat_texture", names=", ".join(flat)))
    for cls, u in sorted(tm.textures.items()):
        if u.flat or not (u.fitted or u.smooth):
            continue
        parts = []
        if u.fitted and u.smallest_scale < 1:
            parts.append(t("describe.narrow_fitted", n=u.fitted, pct=num(100 * u.smallest_scale, ".0f")))
        elif u.fitted:
            parts.append(t("describe.narrow_moved", n=u.fitted))
        if u.smooth:
            parts.append(t("describe.narrow_smooth", n=u.smooth, where=t(f"describe.smooth_{u.smooth_at or 'full'}"),
                           area=num(u.smooth_area_mm2, ".0f"), points=_points(u.smooth_where[:3])))
        items.append(t("describe.narrow_item", name=_name(cfg, cls), n=u.pieces, parts=", ".join(parts)))
    if items:
        lines.append(t("describe.narrow", mode=gen.narrow_texture, list="; ".join(items)))
    return lines


def narrow_note(cfg: Config, tm: TactileModel, cls: str) -> str:
    """For the reader, after a legend line: pieces whose texture differs from the legend."""
    u = tm.textures.get(cls)
    if u is None or u.flat or not (u.normal or u.fitted):
        return ""  # one feel everywhere (the legend line already says it)
    out = ""
    if u.fitted and u.normal and u.smallest_scale < 1:  # a moved pattern feels the same: nothing to say
        out += t("describe.note_fitted", n=u.fitted)
    if u.smooth:
        out += t("describe.note_smooth_lowered" if u.smooth_at == "lowered" else "describe.note_smooth_full",
                 n=u.smooth, mm=num(u.pattern.height_mm))
    return out


def _script(cfg: Config) -> str:
    """How the short labels are written: "in Braille", or "in raised letters" if there is no Braille."""
    return t("describe.in_braille" if cfg.letters.braille else "describe.in_letters")


def position_lines(tm: TactileModel, cfg: Config) -> list[str]:
    """For the reader: where the position points are, on the plate and on Earth."""
    lines = []
    for p in tm.positions:
        pins = t("describe.n_pins", n=p["pins"]) if p["pins"] > 1 else t(f"describe.one_{p['shape']}")
        lines.append(t("describe.point", point=p["point"], pins=pins, x=num(p["x_mm"]), y=num(p["y_mm"]), text=p["text"]))
    if lines:
        split = any(p.get("braille_lines", 1) > 1 for p in tm.positions)
        lines.append(t("describe.coordinates"))
        lines.append(t("describe.coordinates_in_letters" if not cfg.letters.braille else
                       "describe.coordinates_split" if split else "describe.coordinates_in_braille"))
    if tm.qr:
        lines.append(t("describe.qr", script=_script(cfg)))
        if tm.qr.get("corners_higher"):
            lines.append(t("describe.qr_corners"))
        if tm.qr.get("letters"):
            lines.append(t("describe.qr_letters"))
    return lines


def position_notes(tm: TactileModel, geo_check: list[str]) -> list[str]:
    """For the operator: the points on a web map, what the QR code holds, and the check
    of the two points' distance."""
    lines = [t("describe.point_link", point=p["point"],
               url=f"https://www.openstreetmap.org/?mlat={p['lat']:.6f}&mlon={p['lon']:.6f}&zoom=18")
             for p in tm.positions]
    if tm.qr:
        lines.append(t("describe.qr_link", link=tm.qr["link"]))
    return lines + geo_check


PLACES = ("top_left", "top", "top_right", "left", "centre", "right", "bottom_left", "bottom", "bottom_right")
BANDS = {  # three thirds in a row or a column are said as one band (locales: overview.band_*)
    frozenset(PLACES[0:3]): "band_top", frozenset(PLACES[3:6]): "band_row", frozenset(PLACES[6:9]): "band_bottom",
    frozenset(PLACES[0::3]): "band_left", frozenset(PLACES[1::3]): "band_column", frozenset(PLACES[2::3]): "band_right",
}


def where_on_map(g, map_box: tuple[float, float, float, float], cfg: Config) -> str:
    """Where a shape mostly is on the map, in words. The map is split into thirds across
    and down; the parts named are those holding nearly as much of the shape as the
    largest (``description.overview_near``), and more until they hold
    ``overview_cover`` of it. Too many parts, or none standing out, is "all over the map"."""
    x0, y0, x1, y1 = map_box
    dx, dy = (x1 - x0) / 3, (y1 - y0) / 3
    total = g.area
    share = []
    for i, place in enumerate(PLACES):
        row, col = divmod(i, 3)  # row 0 at the top (model y points up)
        cell = box(x0 + col * dx, y1 - (row + 1) * dy, x0 + (col + 1) * dx, y1 - row * dy)
        share.append((g.intersection(cell).area / total, place))
    share.sort(reverse=True)
    rules = cfg.description
    top = share[0][0]
    places = [p for s, p in share if s >= rules.overview_near * top]
    held = sum(s for s, p in share if p in places)
    for s, p in share[len(places):]:
        if held >= rules.overview_cover:
            break
        places.append(p)
        held += s
    if len(places) > rules.overview_max_places or top <= rules.overview_spread / 9:
        return t("overview.everywhere")
    band = BANDS.get(frozenset(places))
    names = [t(f"overview.{band}")] if band else [t(f"overview.{p}") for p in places]
    words = names[0] if len(names) == 1 else ", ".join(names[:-1]) + t("overview.and") + names[-1]
    return t("overview.only" if held >= rules.overview_only else "overview.mostly", places=words)


def overview_lines(cfg: Config, tm: TactileModel, classes: list[str]) -> list[str]:
    """For the reader: where each item of the legend is, the largest areas first."""
    layers = {lyr.cls: lyr.geom for lyr in tm.tactile_layers()}
    shown = [c for c in classes if c in layers and layers[c].area > 0]
    shown.sort(key=lambda c: (cfg.classes[c].role != "terrain", -layers[c].area))
    lines = [t("overview.line", label=cfg.classes[c].legend_label, where=where_on_map(layers[c], tm.map_box, cfg))
             for c in shown]
    return [t("overview.intro")] + lines if lines else []


def relief_lines(relief, cfg: Config, tm: TactileModel) -> list[str]:
    """The slopes (relief.py) in words."""
    if relief is None:
        return []
    if not tm.relief:
        return [t("relief.not_shown", note=relief.note or t("relief.flat"))]
    if tm.surface is not None:
        first = t("relief.smooth", step=num(cfg.relief.step_mm), levels=relief.levels, top=num(tm.surface.top))
    else:
        first = t("relief.steps", step=num(cfg.relief.step_mm), levels=relief.levels, top=num(max(dz for _, dz in tm.relief)))
    return [first, t("relief.direction", ticks=relief.ticks)]


def _share(cfg: Config, tm: TactileModel, cls: str, area: float) -> str:
    """How much of the map a terrain class covers, as a listener can take it in."""
    if cfg.classes[cls].role != "terrain":
        return ""
    map_area = (tm.map_box[2] - tm.map_box[0]) * (tm.map_box[3] - tm.map_box[1])
    pct = 100 * area / map_area
    return t("describe.share_small") if pct < 1 else t("describe.share", pct=num(pct, ".0f"))


def _hold_lines(cfg: Config, tm: TactileModel) -> list[str]:
    """How to hold the plate and what is in its margins, one sentence per line."""
    hold = [t("describe.north_up")]
    for edge in sorted({lyr.cls for lyr in tm.layers if lyr.role == "edge"}):
        hold.append(t("describe.edge" if edge == "edge" else "describe.edge_margins"))
    if any(lyr.role == "north" for lyr in tm.layers):
        style = cfg.features.north_style
        hold.append(t(f"describe.north_{style}", script=_script(cfg)) if style != "symbol" else
                    t("describe.north_symbols" if cfg.features.second_north_symbol else "describe.north_symbol_one"))
    if tm.corner_mm:
        hold.append(t("describe.corner"))
    if tm.title:
        lines = tm.title_lines
        title = lines[0] if len(lines) == 1 else t("describe.then").join(f'"{s}"' for s in lines)
        hold.append(t("describe.title", title=title, n=len(lines), script=_script(cfg)))
        if cfg.letters.show == "both":
            hold.append(t("describe.title_letters"))
    if tm.scale_bar:
        b = tm.scale_bar
        where = t(f"bar.{b['where']}")
        ticks = t("describe.bar_ticks", metres=num(b["metres"] / b["divisions"])) if b["divisions"] > 1 else ""
        hold.append(t("describe.bar", where=where[0].upper() + where[1:], label=b["label"], ticks=ticks, script=_script(cfg)))
    elif cfg.features.scale_bar and not cfg.map_scale:
        hold.append(t("describe.no_bar"))
    return hold


def describe(tm: TactileModel, cfg: Config, check: dict, source: str, files: list[str],
             items: list[Classified] | None = None, size_lines: list[str] | None = None,
             geo_check: list[str] | None = None, relief=None) -> tuple[str, str]:
    """The two texts: (description.txt for the reader, build_notes.txt for the operator)."""
    return reader_text(tm, cfg, check, relief), notes_text(tm, cfg, check, source, files, items, size_lines,
                                                           geo_check or [])


def reader_text(tm: TactileModel, cfg: Config, check: dict, relief=None) -> str:
    """description.txt: what whoever reads the plate needs, and nothing else."""
    if cfg.description.style == "short":
        return short_text(tm, cfg)
    lines = [t("describe.heading", title=tm.plain_title or t("describe.untitled")), "",
             t("describe.reader_plate", w=num(tm.width_mm, ".0f"), h=num(tm.height_mm, ".0f"),
               top=num(check["total_height_mm"]))]
    if cfg.map_scale:
        ts = tactile_scale(cfg, tm)
        lines.append(t("describe.reader_scale", scale=f"{ts:.0f}", metres=num(ts / 100, ".0f")))
    else:
        lines.append(t("describe.reader_scale_unknown"))

    lines += ["", t("describe.hold_heading")] + _hold_lines(cfg, tm)

    lines += ["", t("describe.legend_heading")]
    classes = classes_in_model(tm, cfg)
    areas = {lyr.cls: lyr.geom.area for lyr in tm.tactile_layers()}
    for cls in classes:
        parts = [_name(cfg, c) for c, tc in sorted(cfg.classes.items()) if tc.same_as == cls]
        narrow = narrow_note(cfg, tm, cls) + (t("describe.legend_joined", list=", ".join(parts)) if parts else "")
        lines.append(t("describe.legend_line", label=cfg.classes[cls].legend_label, feel=feel(cfg, cls, tm.textures),
                       share=_share(cfg, tm, cls, areas[cls]), narrow=narrow))

    if cfg.description.overview:
        overview = overview_lines(cfg, tm, classes)
        if overview:
            lines += ["", t("overview.heading")] + overview
    if tm.positions:
        lines += ["", t("describe.where_heading")] + position_lines(tm, cfg)
    if relief is not None:
        lines += ["", t("describe.slopes_heading")] + relief_lines(relief, cfg, tm)
    return "\n".join(lines) + "\n"


def short_text(tm: TactileModel, cfg: Config) -> str:
    """The shortest useful text (``description.style = "short"``): how to hold the plate, who
    the pin is, and what each thing feels like, compared with the others instead of measured."""
    name = tm.plain_title
    lines = [t("short.name", title=name[0].upper() + name[1:])] if name else []
    if cfg.map_scale:
        lines.append(t("short.scale", metres=num(tactile_scale(cfg, tm) / 100, ".0f")))
    north = any(lyr.role == "north" for lyr in tm.layers)
    lines.append(t(f"short.hold_{cfg.features.north_style}" if north else "short.hold"))
    if tm.positions:
        lines.append(t("short.you", what=t(f"short.{cfg.position.pin_shape}")))
        if len(tm.positions) > 1:
            lines.append(t("short.second_point"))
        lines.append(t("short.coordinates_qr" if tm.qr else "short.coordinates"))
    for edge in sorted({lyr.cls for lyr in tm.layers if lyr.role == "edge"}):
        lines.append(t("describe.edge" if edge == "edge" else "describe.edge_margins"))
    return "\n".join([*lines, "", *short_legend(tm, cfg)]) + "\n"


BLOCKS = {"building", "forbidden", "forbidden_plants", "barrier", "hedge"}  # what nobody walks through
LARGE_DOT_MM = 1.6  # dots at least this wide are "large" in the short text (big_dots 2.2; the meadow's domes, 1.2 at the foot, are not)


def on_the_street(cfg: Config, cls: str, pattern) -> bool:
    """Ground whose pattern stands on the street (the portici: low ridges on flat ground). Its
    level is the street's: it is told apart by its pattern, not by its height."""
    tc = cfg.classes[cls]
    return (tc.role == "terrain" and tc.height_mm > 0 and pattern is not None and cfg.heights_include_texture
            and tc.height_mm <= pattern.height_mm)


def short_legend(tm: TactileModel, cfg: Config) -> list[str]:
    """One line for each thing on the plate: how high it is next to the others, in a word, and
    how it feels. From the lowest to the highest; then lines and points, then hollows. Then,
    when everything above some level is something nobody walks through, a line that says so."""
    flat, raised, rest = [], [], []
    classes = classes_in_model(tm, cfg)
    patterns = {c: shown_pattern(cfg, c, tm.textures) for c in classes}
    ground = [c for c in classes if cfg.classes[c].role == "terrain" and cfg.classes[c].height_mm > 0
              and not on_the_street(cfg, c, patterns[c])]
    heights = sorted({cfg.classes[c].height_mm for c in ground})
    names = {1: ["raised"], 2: ["low", "high"]}.get(len(heights), ["low", *["middle"] * (len(heights) - 2), "high"])
    level = dict(zip(heights, names))
    for cls in classes:
        tc, pattern = cfg.classes[cls], patterns[cls]
        slanted = "_slanted" if pattern and pattern.kind == "lines" and pattern.angle_deg % 90 else ""
        large = "_large" if pattern and pattern.kind == "dots" and pattern.size_mm >= LARGE_DOT_MM else ""
        surface = t(f"short.{pattern.kind}{slanted}{large}") if pattern else t("short.smooth")
        if pattern and tc.domes_mm > 0 and cfg.features.textures:  # the forest: the meadow's dots, and domes like trees
            surface = t("short.dots_domes")
        elif pattern and pattern.kind == "crosshatch" and pattern.edge == "round":  # what grows and cannot be crossed
            surface = t("short.crosshatch_round")
        if tc.role == "object" and tc.feel:
            rest.append((t("short.basin_notched" if tc.feel == "basin" and tc.notches else f"short.{tc.feel}"), cls))
        elif tc.role == "object":
            shape = cfg.shape(cls) or ("dot" if tc.shape else "ridge")
            rest.append((t("short.dome" if shape == "dot" and tc.profile == "dome" else f"short.{shape}"), cls))
        elif tc.height_mm < 0:
            rest.append((t("short.level", level=t("short.hollow"), surface=surface) if pattern else t("short.hollow"), cls))
        elif tc.height_mm == 0 or cls not in ground:
            flat.append((t("short.level", level=t("short.flat"), surface=surface) if pattern else t("short.flat"), cls))
        else:
            raised.append((tc.height_mm, t("short.level", level=t(f"short.{level[tc.height_mm]}"), surface=surface), cls))
    raised.sort(key=lambda r: r[0])
    lines = [t("short.line", feel=feel_, label=cfg.classes[c].legend_label) for feel_, c in
             [*flat, *((f, c) for _, f, c in raised), *rest]]
    at = {h: {c for c in ground if cfg.classes[c].height_mm == h} for h in heights}
    if len(heights) >= 2 and at[heights[-1]] <= BLOCKS:
        between = set().union(*(at[h] for h in heights[1:-1]))
        lines.append(t("short.middle_high_blocks" if between and between <= BLOCKS else "short.high_blocks"))
    return lines


def notes_text(tm: TactileModel, cfg: Config, check: dict, source: str, files: list[str],
               items: list[Classified] | None, size_lines: list[str] | None, geo_check: list[str]) -> str:
    """build_notes.txt: how the plate was made, every automatic change, the tactile check."""
    enlarge = tm.scale / PT_TO_MM  # model mm per PDF mm
    lines = [
        t("describe.notes_heading", title=tm.plain_title or t("describe.untitled")),
        "",
        t("describe.reader_file"),
        t("describe.made_from", source=source),
        version_text(),
        t("describe.plate", w=num(tm.width_mm, ".0f"), h=num(tm.height_mm, ".0f"), base=num(tm.base_mm),
          top=num(check["total_height_mm"])),
    ]
    if cfg.map_scale:
        ts = tactile_scale(cfg, tm)
        lines.append(t("describe.scale", scale=f"{ts:.0f}", map_scale=f"{cfg.map_scale:g}", enlarge=num(enlarge, ".2f"),
                       metres=num(ts / 100, ".0f")))
    else:
        lines.append(t("describe.scale_unknown", enlarge=num(enlarge, ".2f")))
    lines.append(t("describe.printer", nozzle=num(cfg.printer.nozzle_mm), layer=num(cfg.printer.layer_mm)))
    if cfg.printer_notes:  # what was widened or rounded to whole layers (config.fit_to_printer)
        lines += [t("describe.printer_changes")] + [f"- {n}" for n in cfg.printer_notes]
    if size_lines:
        lines += ["", t("describe.size_heading")] + size_lines
    position = position_notes(tm, geo_check)
    if position:
        lines += ["", t("describe.position_heading")] + position

    if items is not None:
        lines += ["", t("describe.changes_heading")]
        lines += automatic_changes(cfg, tm, items)

    lines += ["", t("describe.check_heading")]
    if check["ok"]:
        lines.append(t("describe.all_passed"))
    lines += summary_lines(check)
    examples = [(k, check[k]["examples_mm"]) for k in ("thin_parts", "narrow_gaps", "narrow_passages", "hidden_objects",
                                                      "smooth_textures")
                if check.get(k, {}).get("count")]
    if examples:
        lines.append(t("describe.examples"))
        for k, pts in examples:
            lines.append(f"- {t(f'check.{k}')}: " + _points(pts))
    if not check["ok"]:
        lines.append(t("describe.to_fix"))

    lines += ["", t("describe.files_heading")] + [f"- {f}" for f in files]
    return "\n".join(lines) + "\n"


def write_description(text: str, path: Path) -> None:
    path.write_text(text, encoding="utf-8")
