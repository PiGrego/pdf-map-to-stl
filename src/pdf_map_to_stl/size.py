"""The suggested print size: how big the tactile map must be for its details to be felt.

A tactile map can be printed at any size, from a 100 mm tile to a 1000 mm plate; what
decides the size is the map's detail. This module measures the composed map (on the PDF
page, before any generalisation) and suggests the enlargement at which most details
already meet the tactile rules:

* every **passage** between two raised parts of the same class (two buildings, two
  walls, two patches of open land) becomes at least ``tactile.min_gap_mm`` wide; for
  standard symbols (trees) the gap between the printed symbols counts;
* every **raised part** becomes at least ``tactile.min_feature_mm`` wide.

Each passage and part gives the enlargement it needs; the suggestion satisfies
``size.detail_share`` of them (90 %). The few that remain are what generalisation fixes
and the tactile check reports. Details narrower than ``size.ignore_below_mm`` on the PDF
page are drawing artefacts and are not counted.

When the map scale is known (``--map-scale``, or read from the page: "1:5000"), the
tactile scale is rounded to a round number (1:900, 1:1000); otherwise the width is
rounded up to 10 mm. The plate is kept between ``size.min_mm`` and ``size.max_mm`` on its
longer side. A plate larger than the printer's bed (``size.bed_mm``, less ``pieces.margin_mm`` on each
side) does not fit it in one piece: it comes out in pieces (pieces.py).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely
from shapely import affinity
from shapely.ops import unary_union

from .compose import MapModel
from .config import Config
from .geometry import polygons
from .pieces import fits, usable_bed
from .scene import PT_TO_MM, Scene

ROUND_SCALES = (100, 150, 200, 250, 300, 400, 500, 600, 700, 750, 800, 900, 1000,
                1250, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000)
MARGINS_MM = 60.0  # title and north symbols above and below the map (model3d layout)
INSTANCE_MM = 0.05  # drawn pieces closer than this on the page are one object (the two strokes of a cross)


@dataclass
class SizeSuggestion:
    width_mm: float  # map width on the model
    height_mm: float  # map height on the model
    plate_height_mm: float  # with the margins for the title and north symbols
    enlarge: float  # model mm per mm on the PDF page
    tactile_scale: float  # e.g. 900 for 1:900; 0 when the map scale is unknown
    needed_enlarge: float  # what the details ask for, before rounding and limits
    measures: int  # passages and parts measured
    share_ok: float  # share of them wide enough at this size
    limited: str = ""  # "max" or "min" when a size limit decided, else ""
    bed_enlarge: float = 0.0  # the largest enlargement whose plate fits the printer bed
    bed_share: float = 0.0  # share of details wide enough at that size

    def as_dict(self) -> dict:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


def _mm(g):
    return affinity.scale(g, PT_TO_MM, PT_TO_MM, origin=(0, 0))


def _nearest(geoms) -> np.ndarray:
    """Distance from each geometry to the nearest other one."""
    if len(geoms) < 2:
        return np.zeros(0)
    _, d = shapely.STRtree(geoms).query_nearest(geoms, exclusive=True, return_distance=True, all_matches=False)
    return d


def needed_enlargements(m: MapModel, cfg: Config) -> np.ndarray:
    """For every passage and raised part of the map, the enlargement it needs."""
    gap, feature, ignore = cfg.tactile.min_gap_mm, cfg.tactile.min_feature_mm, cfg.size.ignore_below_mm
    need: list[float] = []
    for cls, g in m.terrain.items():
        tc = cfg.classes.get(cls)
        if tc is None or tc.height_mm <= 0:
            continue  # flat and recessed areas: no passages to keep open
        parts = [p for p in polygons(_mm(g)) if p.area > ignore**2]
        need += [gap / d for d in _nearest(parts) if d >= ignore]
        need += [feature / w for p in parts if (w := 2 * p.area / p.length) >= ignore]
    for cls, prims in m.objects.items():
        tc = cfg.classes[cls]
        drawn = _mm(unary_union([p.geom for p in prims]).buffer(INSTANCE_MM / PT_TO_MM))
        instances = list(polygons(drawn))
        if cfg.shape(cls):  # standard symbols: the gap between symbols of size_mm
            need += [(gap + tc.size_mm) / d for d in _nearest([p.centroid for p in instances]) if d >= ignore]
        else:
            need += [gap / d for d in _nearest(instances) if d >= ignore]
    return np.asarray(need)


def suggest_size(m: MapModel, cfg: Config) -> SizeSuggestion:
    s = cfg.size
    page_w, page_h = m.scene.width_pt * PT_TO_MM, m.scene.height_pt * PT_TO_MM
    need = needed_enlargements(m, cfg)
    # A detail's own need ("higher"), not a value between two: in between, one detail too few is wide enough.
    needed = (float(np.percentile(need, 100 * s.detail_share, method="higher")) if len(need)
              else s.min_mm / max(page_w, page_h))

    # Round: to a round tactile scale if the map scale is known, else the width to 10 mm.
    if cfg.map_scale:
        exact = cfg.map_scale / needed
        scale = max([r for r in ROUND_SCALES if r <= exact], default=exact)
        k = cfg.map_scale / scale
    else:
        k = math.ceil(needed * page_w / 10) * 10 / page_w

    # Keep the plate (map plus margins) between the size limits.
    margins = MARGINS_MM if cfg.features.north_symbol else 0.0
    longest = max(page_w * k, page_h * k + margins)
    limited = ""
    if longest > s.max_mm:
        k = min(s.max_mm / page_w, (s.max_mm - margins) / page_h)
        limited = "max"
    elif longest < s.min_mm:
        k = min(s.min_mm / page_w, (s.min_mm - margins) / page_h)  # the longer side reaches min_mm
        limited = "min"
    # The largest size that fits the printer bed in one piece, as it is or turned (a round scale, if known).
    uw, ud = usable_bed(cfg)
    bed = max(min(uw / page_w, (ud - margins) / page_h), min(ud / page_w, (uw - margins) / page_h))
    if cfg.map_scale:
        bed = cfg.map_scale / min([r for r in ROUND_SCALES if r >= cfg.map_scale / bed], default=cfg.map_scale / bed)

    def share(e: float) -> float:
        return float(np.mean(need <= e * (1 + 1e-9))) if len(need) else 1.0

    if cfg.wants_box(page_w * k):  # the title and the north in a box on the map (info.box_from_mm): no margins
        margins = 0.0
    return SizeSuggestion(page_w * k, page_h * k, page_h * k + margins, k,
                          cfg.map_scale / k if cfg.map_scale else 0.0, needed, len(need), share(k), limited,
                          bed, share(bed))


def sheet_size(scene: Scene, cfg: Config) -> SizeSuggestion:
    """The size of a map that is already tactile (``recognition.tactile_drawing``): that of the sheet, as it was drawn."""
    w, h = scene.width_pt * PT_TO_MM, scene.height_pt * PT_TO_MM
    return SizeSuggestion(w, h, h, 1.0, cfg.map_scale or 0.0, 1.0, 0, 1.0)


def describe_size(sg: SizeSuggestion, cfg: Config, used_width_mm: float, source: str) -> list[str]:
    """The size decision in words, for the description and the command line."""
    from .i18n import num, t

    if cfg.recognition.tactile_drawing:
        w, h = num(sg.width_mm, ".0f"), num(sg.height_mm, ".0f")
        same = abs(used_width_mm - sg.width_mm) < 0.5
        return [t("size.drawing", w=w, h=h) if same else t("size.drawing_at", w=w, h=h, used=num(used_width_mm, ".0f"))]
    s, r = cfg.size, cfg.tactile
    scale = t("size.scale", scale=f"{sg.tactile_scale:.0f}") if sg.tactile_scale else ""
    size = t("size.suggested", w=num(sg.width_mm, ".0f"), h=num(sg.height_mm, ".0f"), scale=scale,
             plate_h=num(sg.plate_height_mm, ".0f"))
    wide = t("size.wide", gap=num(r.min_gap_mm), feature=num(r.min_feature_mm))
    lines = [size]
    ok, share = num(100 * sg.share_ok, ".0f"), num(100 * s.detail_share, ".0f")
    if sg.limited == "max":
        k = sg.needed_enlarge
        need_scale = t("size.scale", scale=f"{cfg.map_scale / k:.0f}") if cfg.map_scale else ""
        lines.append(t("size.largest", max=num(s.max_mm), share=share, w=num(sg.width_mm / sg.enlarge * k, ".0f"),
                       h=num(sg.height_mm / sg.enlarge * k, ".0f"), scale=need_scale, ok=ok, n=sg.measures, wide=wide))
    elif sg.limited == "min":
        lines.append(t("size.smallest", min=num(s.min_mm), ok=ok, n=sg.measures, wide=wide))
    else:
        lines.append(t("size.readable", ok=ok, n=sg.measures, wide=wide, share=share))
    if cfg.map_scale:
        lines.append(t("size.map_scale", scale=f"{cfg.map_scale:g}"))
    else:  # neither in the file name nor on the page: say so, the scale bar and distances need it
        lines.append(t("size.map_scale_unknown"))
    if source:
        lines.append(t("size.built_suggested") if source == "suggested"
                     else t("size.built_at", w=num(used_width_mm, ".0f"), source=source))
    plate_h = used_width_mm / sg.width_mm * sg.height_mm + (sg.plate_height_mm - sg.height_mm)
    if not fits(used_width_mm, plate_h, usable_bed(cfg)):
        page_w = sg.width_mm / sg.enlarge
        bed_w = page_w * sg.bed_enlarge
        option = f"--scale {cfg.map_scale / sg.bed_enlarge:.0f}" if cfg.map_scale else f"--width {math.floor(bed_w)}"
        bw, bd = s.bed
        lines.append(t("size.bed" if cfg.pieces.enabled else "size.bed_whole", bed=num(bw) if bw == bd else f"{num(bw)} × {num(bd)}",
                       margin=num(cfg.pieces.margin_mm), option=option, w=num(bed_w, ".0f"), share=num(100 * sg.bed_share, ".0f")))
    return lines
