"""The tactile legend: a separate plate that explains the map's symbols by touch.

One entry per class: a sample (its height and texture, or the standard shape of an
object) followed by its name, in raised letters and in Braille, one above the other
(``letters.legend_first``), or in one of the two. The plate starts with its title ("key"
by default) at the top left; entries follow in Braille reading order, left to right
and top to bottom, wrapping into columns so the plate fits a printer bed.

Flat classes (e.g. paved) get a low raised frame around their sample, as the guidebook
draws "paved area" as an outlined box, so the sample can be found by touch.

The legend can be built from a tactile model (the classes on that map) or, with
``classes_in_map``, from every class found in a whole map: a stand-alone legend sample.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from . import braille, letters
from .compose import Classified
from .config import GROOVES, Config, Texture
from .geo import pin
from .geometry import polygons
from .i18n import num, t
from .model3d import (
    Layer,
    TactileModel,
    border_layer,
    dome_shape,
    maze_geometry,
    no_stubs,
    notches,
    own_grid,
    recess_depth,
    round_edges,
    saddle_layer,
    standard_symbol,
    texture_border,
    texture_foot,
    texture_geometry,
    texture_levels,
    texture_round_mm,
)
from .pieces import usable_bed

SWATCH_W_MM = 16.0
SWATCH_H_MM = 10.0
STEP_XS_MM = (3.5, 6.5, 9.5, 12.5)  # the steps of the stairs sample, from its left edge
LABEL_GAP_MM = 6.0
COLUMN_GAP_MM = 8.0
STACK_GAP_MM = 3.0  # between a name in raised letters and the same name in Braille, one above the other
FRAME_MM = 0.8  # width of the frame around flat samples
COLUMN_LINE_HEIGHT_MM = 0.6  # the line between two columns
DEFAULT_TITLE = None  # the word for "legend" in the build's language (locales: legend.title)


def order_classes(classes, cfg: Config) -> list[str]:
    """Reading order: ground from low to high, then objects from low to high."""
    present = [c for c in set(classes) if c in cfg.classes and cfg.classes[c].role in ("terrain", "object")]
    return sorted(present, key=lambda c: (cfg.classes[c].role == "object", cfg.classes[c].height_mm, c))


def legend_classes(classes, cfg: Config) -> list[str]:
    """The entries of the tactile legend: a class with ``legend_as`` is that other class's entry (the
    forest, its trees: "Albero e bosco alla fine sono la stessa cosa", 6 December 2026), as long as they feel the same:
    a forest with domes is not explained by trees drawn as triangles, nor one with no domes by a dome."""
    def entry(c: str) -> str:
        tc = cfg.classes.get(c)
        if tc is None or not tc.legend_as:
            return c
        other = cfg.classes[tc.legend_as]
        dome = cfg.shape(other.name) == "dot" and other.profile == "dome"
        return c if tc.role == "terrain" and other.role == "object" and not (dome and tc.domes_mm > 0) else tc.legend_as
    return order_classes([entry(c) for c in classes], cfg)


def classes_in_model(t: TactileModel, cfg: Config) -> list[str]:
    """The classes on a plate. Water that is only the hollows of fountains is not water of its own."""
    layers = t.tactile_layers()
    sym = cfg.fountain
    hollow_cls = basin_hollow(cfg, sym) if sym in cfg.classes else ""
    if hollow_cls:
        rims = [p for lyr in layers if lyr.cls == sym and lyr.role == "object" for p in polygons(lyr.geom)]
        hollows = unary_union([Polygon(ring) for p in rims for ring in p.interiors]).buffer(0.05)
        layers = [lyr for lyr in layers if lyr.cls != hollow_cls or lyr.role != "terrain"
                  or lyr.geom.difference(hollows).area >= cfg.generalize.min_area_mm2]
    if cfg.legend_min_area_mm2 > 0:  # only what can be found: "non mettere mai nella legenda cose che non sono presenti"
        layers = [lyr for lyr in layers if lyr.role != "terrain"
                  or max((p.area for p in polygons(lyr.geom)), default=0.0) >= cfg.legend_min_area_mm2]
    return order_classes([lyr.cls for lyr in layers], cfg)


def classes_in_map(items: list[Classified], cfg: Config) -> tuple[list[str], dict[str, set[str]]]:
    """Classes found in a classified map, and which source symbols (``isom``) led to each."""
    sources: dict[str, set[str]] = defaultdict(set)
    for c in items:
        if c.role in ("terrain", "object"):
            sources[c.cls].add(c.isom)
    return order_classes(sources, cfg), dict(sources)


def _sample(cls: str, cfg: Config, x0: float, cy: float, swatch_h: float = SWATCH_H_MM):
    """(geometry, extra frame) of one class sample, left edge x0, centred on cy; a ground sample ``swatch_h`` high."""
    tc = cfg.classes[cls]
    if tc.role == "terrain":
        swatch = box(x0, cy - swatch_h / 2, x0 + SWATCH_W_MM, cy + swatch_h / 2)
        frame = None
        if tc.height_mm == 0 and cfg.features.legend_frames:
            frame = swatch.buffer(FRAME_MM, join_style="mitre").difference(swatch)
        return swatch, frame
    if tc.feel == "steps":  # a few short ridges side by side, like the steps of a stairway
        w = max(tc.min_width_mm, 1.0)
        return unary_union([box(x0 + x - w / 2, cy - 3.0, x0 + x + w / 2, cy + 3.0) for x in STEP_XS_MM]), None
    if tc.feel == "beads":  # a short row of domes, like a hedge
        return unary_union([Point(p).buffer(tc.size_mm / 2, 16) for p in bead_row(tc, x0, cy)]), None
    if tc.shape:
        # A point symbol; drawn as a plain dot when standard symbols are switched off.
        shape = cfg.shape(cls) or "dot"
        return standard_symbol(shape, x0 + SWATCH_W_MM / 2, cy, tc.size_mm, tc.min_width_mm), None
    width = max(tc.min_width_mm, 1.0)
    return box(x0, cy - width / 2, x0 + SWATCH_W_MM, cy + width / 2), None


def bead_row(tc, x0: float, cy: float) -> list[tuple[float, float]]:
    """The domes of a ``beads`` sample: a row across the swatch, one every ``pitch_mm``."""
    r, n = tc.size_mm / 2, max(1, int((SWATCH_W_MM - tc.size_mm) // tc.pitch_mm))
    return [(x0 + r + k * tc.pitch_mm, cy) for k in range(n + 1)]


def basin_hollow(cfg: Config, cls: str) -> str:
    """The class of the hollow inside a fountain (``feel = "basin"``, the symbol of the small rings
    of ``recognition.fill_rings``): the class of those rings, water. "" for any other class."""
    tc = cfg.classes[cls]
    if tc.feel != "basin" or not cfg.shape(cls):
        return ""
    return next((c for c in cfg.recognition.fill_rings if c in cfg.classes and cfg.classes[c].role == "terrain"), "")


def shown_pattern(cfg: Config, cls: str, textures: dict | None = None) -> Texture | None:
    """The pattern a class has: as it came out on the map when ``textures`` (the model's
    ``TextureUse`` per class) knows it, otherwise as set."""
    use = textures.get(cls) if textures else None
    return use.shown(cfg.generalize.narrow_texture_min_size_mm) if use is not None else cfg.texture(cls)


def build_legend(classes: list[str], cfg: Config, title: str | None = DEFAULT_TITLE,
                 textures: dict | None = None, you: bool = False, code: bool = True) -> TactileModel:
    """The tactile legend. With ``textures`` (from the map's model) each sample has the
    texture the reader finds on that map: none if no piece of the class has one there."""
    if title is None:
        title = t("legend.title")
    classes = legend_classes(classes, cfg)
    spec, let = cfg.braille, cfg.letters.for_legend(cfg.printer.min_raised_mm)
    labels = [cfg.classes[c].legend_label for c in classes]
    if you:  # the cone of point 1 (coordinates and QR code) is the first thing of the legend (docs/FONTI.md)
        labels = [t("legend.you" if code else "legend.you_alone"), *labels]
    lay = _layout(labels, cfg, title)
    w, h = lay.width, lay.height

    dots: list[tuple[float, float]] = []
    raised = []
    for i, line in enumerate(lay.title_lines if let.braille else []):
        dots += braille.dot_centres(line, spec, cfg.info.pad_mm, h - cfg.info.pad_mm - lay.title_braille_down - i * spec.line_spacing_mm)
    for i, line in enumerate(lay.title_letters):
        raised.append(letters.shape(line, let, lay.title_letters_x, h - cfg.info.pad_mm - lay.title_letters_down - i * let.line_spacing_mm))

    samples: dict[str, list] = defaultdict(list)
    beads: dict[str, list] = defaultdict(list)  # the domes of a hedge sample
    domes: dict[str, list] = defaultdict(list)  # domes like trees on a forest sample
    cuts: dict[str, list] = defaultdict(list)  # the notches across a fountain's rim
    hollows: dict[str, list] = defaultdict(list)  # the hollow inside a fountain, of its own class
    frames = []
    for i, (cls, label) in enumerate(zip([None, *classes] if you else classes, labels)):
        row, col = divmod(i, lay.cols)  # reading order: left to right, then the next row
        x0 = lay.col_x[col]
        cy = h - cfg.info.pad_mm - lay.title_h - (row + 0.5) * lay.row_h
        x_label = x0 + SWATCH_W_MM + LABEL_GAP_MM
        braille_top, letters_top = _tops(cy, lay.stack_h, spec.cell_height_mm, let)
        if let.braille:
            dots += braille.dot_centres(label, spec, x_label, braille_top)
        if let.letters:
            raised.append(letters.shape(label, let, x_label, letters_top))
        if cls is None:
            here = (x0 + SWATCH_W_MM / 2, cy)
            continue
        geom, frame = _sample(cls, cfg, x0, cy, max(SWATCH_H_MM, lay.stack_h))
        samples[cls].append(geom)
        tc = cfg.classes[cls]
        if tc.feel == "beads":
            beads[cls] += bead_row(tc, x0, cy)
        if tc.domes_mm > 0 and cfg.features.textures:  # two domes on the swatch, as on the forest
            domes[cls] += [Point(x0 + SWATCH_W_MM * f, cy).buffer(tc.dome_size_mm / 2, 16) for f in (0.3, 0.7)]
        if basin_hollow(cfg, cls):
            hollows[basin_hollow(cfg, cls)].append(Point(x0 + SWATCH_W_MM / 2, cy).buffer(tc.size_mm / 2 - tc.min_width_mm, 16))
            cuts[cls].append(notches(Point(x0 + SWATCH_W_MM / 2, cy).buffer(tc.size_mm / 2, 16), tc))
        if frame is not None:
            frames.append(frame)

    layers: list[Layer] = []
    for cls in classes:
        tc = cfg.classes[cls]
        geom = unary_union(samples[cls])
        area = Layer(cls, tc.role, tc.height_mm, geom, profile="beads" if beads[cls] else tc.profile,
                     points=tuple(beads[cls]), size_mm=tc.size_mm if beads[cls] else 0.0)
        layers.append(area)
        if domes[cls]:
            layers.append(Layer(f"{cls} domes", "domes", tc.dome_height_mm, unary_union(domes[cls]), profile="dome", on=cls))
        notched = unary_union(cuts[cls]).intersection(geom) if cuts[cls] else Polygon()
        if not notched.is_empty:
            depth = min(3 * cfg.printer.layer_mm, tc.height_mm / 2)
            layers.append(Layer(f"{cls} notches", "groove", tc.height_mm, notched, z0_mm=round(tc.height_mm - depth, 6), on=cls))
        pattern = shown_pattern(cfg, cls, textures)
        if pattern is not None and pattern.kind in GROOVES:  # cut into the sample's top, as on the map
            groove = maze_geometry(geom, pattern, land_mm=max(cfg.printer.min_raised_mm, tc.texture_gap_mm))
            if not groove.is_empty:
                layers.append(Layer(f"{cls} texture", "groove", tc.height_mm, groove,
                                    z0_mm=round(tc.height_mm - pattern.height_mm, 6), on=cls))
        elif pattern is not None:
            border = tc.border_mm
            inset = border + max(cfg.generalize.border_gap_mm if border > 0 else 0.0, tc.texture_gap_mm)
            room = geom.buffer(-inset) if inset > 0 else geom
            if domes[cls]:
                room = room.difference(unary_union(domes[cls]).buffer(cfg.generalize.object_clear_mm))
            tex = own_grid(room, pattern, cfg) if pattern.saddle_mm > 0 else texture_geometry(
                room, pattern, margin_mm=cfg.generalize.texture_margin_mm, to_edge=cfg.generalize.texture_to_edge,
                min_mm=cfg.printer.least(pattern.kind), min_share=1.0 if tc.texture_gap_mm > 0 else cfg.generalize.cut_dot_share)
            tex = no_stubs(tex, pattern) if tc.texture_gap_mm > 0 else tex
            levels = None if tex.is_empty else texture_levels(tc.height_mm, pattern, cfg)
            if levels is not None:
                area.height_mm, z0, top = levels
                layers.append(Layer(f"{cls} texture", "texture", top, tex, z0_mm=z0, on=cls,
                                    round_mm=texture_round_mm(pattern, top - z0, cfg.printer),
                                    foot_mm=texture_foot(cfg, cls, z0), **dome_shape(pattern)))
                saddles = saddle_layer(cls, tex, room, pattern, z0, cfg)
                if saddles is not None:
                    layers.append(saddles)
                if border > 0:  # the sample has the border the map has, as low as on the map
                    layers.append(border_layer(cls, texture_border(geom, border), z0, top, pattern, cfg, border))
    for cls, gs in hollows.items():
        mine = next((lyr for lyr in layers if lyr.cls == cls and lyr.role == "terrain"), None)
        if mine is None:
            layers.append(Layer(cls, "terrain", cfg.classes[cls].height_mm, unary_union(gs)))
        else:  # beside the class's own sample: no pattern in the hollow
            mine.geom = unary_union([mine.geom, *gs])
    if you:
        pr = cfg.position
        layers.append(Layer("position", "pin", pr.pin_height_mm, pin(*here, pr.pin_mm), profile="cone", tip_mm=pr.pin_tip_mm))
    if cfg.features.legend_column_line:  # a low line between two columns ("al massimo puoi usare una riga per separarle")
        y0, y1 = cfg.info.pad_mm, h - cfg.info.pad_mm - lay.title_h
        lines = [box(x - FRAME_MM / 2, y0, x + FRAME_MM / 2, y1) for x in (c - COLUMN_GAP_MM / 2 for c in lay.col_x[1:])]
        if lines:
            layers.append(Layer("column line", "frame", COLUMN_LINE_HEIGHT_MM, unary_union(lines)))
    if frames:
        layers.append(Layer("frame", "frame", cfg.printer.whole(cfg.features.legend_frame_mm), unary_union(frames)))
    r = spec.dot_diameter_mm / 2
    if dots:
        layers.append(Layer("braille", "braille", spec.dot_height_mm, unary_union([Point(p).buffer(r, 8) for p in dots])))
    if raised:
        layers.append(Layer("letters", "letters", let.relief_mm, unary_union(raised)))
    plate = box(0, 0, w, h)
    round_edges(layers, cfg)
    return TactileModel(w, h, cfg.base_mm, 1.0, layers, plate, (0.0, 0.0, w, h), dots, spec, " / ".join(lay.title_lines), 0.0,
                        letters=[*lay.title_letters, *map(letters.to_letters, labels)] if let.letters else [],
                        printer=cfg.printer, braille_texts=[*lay.title_lines, *labels] if let.braille else [])


@dataclass
class Layout:
    """Where the parts of the legend plate are, in mm."""

    title_lines: list[str]  # as text, and in Braille
    title_letters: list[str]  # in raised letters
    title_letters_x: float
    title_letters_down: float  # from the top of the title
    title_braille_down: float
    title_h: float  # with the space under it
    cols: int
    rows: int
    row_h: float
    entry_w: float  # of the widest entry
    stack_h: float  # letters and Braille one above the other; 0 = only one of them
    width: float
    height: float
    col_x: list[float] = field(default_factory=list)  # the left edge of each column: each as wide as its widest entry


def legend_max_height(cfg: Config) -> float:
    """How tall the legend may be before it wraps into more columns: ``output.legend_max_height_mm``,
    and never taller than the printer's bed takes (pieces.usable_bed), so it is not cut in pieces
    (7 December 2026: on the A1 mini it came out in two)."""
    if not cfg.pieces.enabled:
        return cfg.legend_max_height_mm
    return min(cfg.legend_max_height_mm, max(usable_bed(cfg)))


def _tops(cy: float, stack_h: float, cell_h: float, let: letters.LetterSpec) -> tuple[float, float]:
    """The tops of a name's Braille and of its letters, on a line whose middle is ``cy``: one above the other
    (``stack_h``), the one of ``letters.legend_first`` above, or each alone on the line."""
    if not stack_h:
        return cy + cell_h / 2, cy + let.height_mm / 2
    top, foot = cy + stack_h / 2, cy - stack_h / 2
    return (top, foot + let.height_mm) if let.legend_first == "braille" else (foot + cell_h, top)


def _layout(labels: list[str], cfg: Config, title: str) -> Layout:
    """The legend of these names. With both writings, a name's letters and its Braille are one above the other
    ("la prima riga in nero, la seconda braille", ``letters.legend_first``), beside a sample as tall as both
    (blind readers, 6 December 2026)."""
    spec, let = cfg.braille, cfg.letters.for_legend(cfg.printer.min_raised_mm)
    title_lines = braille.wrap(title, 40) if title else []
    braille_w = max([braille.width_mm(s, spec) for s in labels] + [0.0]) if let.braille else 0.0
    letters_w = max([letters.width_mm(s, let) for s in labels] + [0.0]) if let.letters else 0.0
    stacked = let.braille and let.letters
    stack_h = spec.cell_height_mm + STACK_GAP_MM + let.height_mm if stacked else 0.0
    entry_w = SWATCH_W_MM + LABEL_GAP_MM + max(braille_w, letters_w)
    row_h = max(SWATCH_H_MM, spec.cell_height_mm, let.height_mm if let.letters else 0.0, stack_h) + 5.0

    title_w = title_h = 0.0
    if title_lines and let.braille:
        title_w = max(braille.width_mm(s, spec) for s in title_lines)
        title_h = (len(title_lines) - 1) * spec.line_spacing_mm + spec.cell_height_mm
    title_letters, x, down, braille_down = [], cfg.info.pad_mm, 0.0, 0.0
    if title and let.letters:
        title_letters = letters.wrap(title, let.legend_max_width_mm - cfg.info.pad_mm - x, let)
        block = let.block_height_mm(len(title_letters))
        if title_h and let.legend_first == "braille":
            down = title_h + STACK_GAP_MM
        elif title_h:
            braille_down = block + STACK_GAP_MM
        title_h = max(down + block, braille_down + title_h)
        title_w = max([title_w, *(x - cfg.info.pad_mm + letters.width_mm(s, let) for s in title_letters)])
    title_h += 5.0 if title_h else 0.0

    fit_rows = max(1, int((legend_max_height(cfg) - 2 * cfg.info.pad_mm - title_h) // row_h))
    cols = max(1, math.ceil(len(labels) / fit_rows))
    rows = math.ceil(len(labels) / cols) if labels else 0
    def entry(s: str) -> float:  # one entry: its sample and its name
        return SWATCH_W_MM + LABEL_GAP_MM + max(braille.width_mm(s, spec) if let.braille else 0.0,
                                                 letters.width_mm(s, let) if let.letters else 0.0)
    col_w = [max([entry(s) for s in labels[c::cols]] + [0.0]) for c in range(cols)]
    col_x = [cfg.info.pad_mm + sum(col_w[:c]) + c * COLUMN_GAP_MM for c in range(cols)]
    width = 2 * cfg.info.pad_mm + max(sum(col_w) + (cols - 1) * COLUMN_GAP_MM, title_w)
    height = 2 * cfg.info.pad_mm + title_h + rows * row_h
    return Layout(title_lines, title_letters, x, down, braille_down, title_h, cols, rows, row_h, entry_w, stack_h, width, height,
                  col_x)


def feel(cfg: Config, cls: str, textures: dict | None = None) -> str:
    """How a class feels, in words (with ``textures``: as it came out on the map)."""
    tc = cfg.classes[cls]
    pattern = shown_pattern(cfg, cls, textures)
    tex = t("legend.with", pattern=pattern.describe()) if pattern else t("legend.smooth")
    if pattern and tc.domes_mm > 0 and cfg.features.textures:
        tex += t("legend.domes", every=num(tc.domes_mm), size=num(tc.dome_size_mm), height=num(tc.dome_height_mm))
    if pattern and tc.border_mm > 0:
        tex += t("legend.border", mm=num(tc.border_mm))
    if tc.role == "object":
        if tc.feel == "steps":
            return t("legend.steps", width=num(max(tc.min_width_mm, 1.0)), height=num(tc.height_mm))
        if tc.feel == "beads":
            return t("legend.beads", size=num(tc.size_mm), height=num(tc.height_mm))
        hollow = basin_hollow(cfg, cls)
        if hollow:
            depth = recess_depth(cfg.classes[hollow].height_mm, cfg.base_mm, cfg.printer.min_floor_mm) if cfg.classes[hollow].height_mm < 0 else 0.0
            notched = t("legend.notched", n=tc.notches) if tc.notches else ""
            return t("legend.basin", size=num(tc.size_mm), height=num(tc.height_mm), depth=num(depth)) + notched
        shape = cfg.shape(cls)
        if tc.shape and not shape:
            return t("legend.as_drawn", width=num(tc.min_width_mm), height=num(tc.height_mm))
        kind = "dome" if shape == "dot" and tc.profile == "dome" else shape or "ridge"
        size = t("legend.across", size=num(tc.size_mm)) if shape else t("legend.min_wide", width=num(tc.min_width_mm))
        return t("legend.object", name=t(f"legend.{kind}"), size=size, height=num(tc.height_mm))
    if tc.height_mm < 0:
        levels = texture_levels(tc.height_mm, pattern, cfg) if pattern else None
        if levels:  # the floor is cut deeper than the class height when the height is the pattern's top
            _, floor, top = levels
            return t("legend.recessed_texture", depth=num(-floor), texture=tex, top=num(-top))
        return t("legend.recessed", depth=num(recess_depth(tc.height_mm, cfg.base_mm, cfg.printer.min_floor_mm)), texture=tex)
    if tc.height_mm == 0:
        framed = t("legend.framed") if cfg.features.legend_frames else ""
        return t("legend.flat", texture=tex, framed=framed)
    return t("legend.raised", height=num(tc.height_mm), texture=tex)


def legend_text(classes: list[str], cfg: Config, tm: TactileModel, sources: dict[str, set[str]] | None = None) -> str:
    classes = legend_classes(classes, cfg)
    n_cols = _layout([cfg.classes[c].legend_label for c in classes], cfg, tm.title).cols
    lines = [
        t("legend.heading", title=tm.plain_title or t("describe.untitled")),
        "",
        t("legend.plate", w=num(tm.width_mm, ".0f"), h=num(tm.height_mm, ".0f"), base=num(tm.base_mm)),
        t("legend.reading", order=t("legend.order_rows") if n_cols > 1 else t("legend.order_column"),
          script=t(f"describe.in_{cfg.letters.show}")),
        "",
        t("legend.entries"),
    ]
    for cls in classes:
        tc = cfg.classes[cls]
        line = t("legend.entry_letters" if cfg.letters.letters else "legend.entry", label=tc.legend_label, feel=feel(cfg, cls))
        if sources and sources.get(cls):
            line += t("legend.sources", list="; ".join(sorted(sources[cls])))
        lines.append(line)
    return "\n".join(lines) + "\n"

