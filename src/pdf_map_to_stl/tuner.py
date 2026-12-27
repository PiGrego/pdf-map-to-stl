"""Write ``tuner.html``: choose heights, textures and which features the model shows.

The page has a 3D view for sighted users and, for everyone, a fully labelled form: per
class a switch (show it or not), its height, its texture (areas) or symbol shape
(objects); global switches for textures and standard symbols; the base thickness; a
summary table and the tactile-check results; and fields to type a test-tile rectangle.
Everything works with the keyboard and a screen reader.

Heights and switching objects off show at once in the 3D view (only meshes move in the
browser). Texture, shape and area switches need a new build, and the page says so.
When the values are right, the page downloads ``settings.toml``; the build command it
shows applies it with ``--settings``.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

from . import i18n
from .config import Config
from .geometry import polygons
from .model3d import TactileModel
from .preview import GROOVE_SHADE, HOLLOW
from .tactile_check import summary_lines
from .unknown import class_options, symbol_words

SIMPLIFY_MM = 0.03  # display only; the STL uses the full geometry


def _rings(g) -> list[list[list[list[float]]]]:
    out = []
    for p in polygons(g.simplify(SIMPLIFY_MM, preserve_topology=True)):
        rings = [p.exterior, *p.interiors]
        out.append([[[round(x, 3), round(y, 3)] for x, y in r.coords[:-1]] for r in rings])
    return out


def _hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(int(v) for v in rgb))


def _pattern(tex) -> dict:
    """The numbers of a texture that the page can change."""
    return {"kind": tex.kind, "pitch_mm": tex.pitch_mm, "size_mm": tex.size_mm, "height_mm": tex.height_mm,
            "angle_deg": tex.angle_deg, "edge": tex.edge, "node_mm": tex.node_mm, "saddle_mm": tex.saddle_mm,
            "pitch_wide_mm": tex.pitch_wide_mm, "wide_from_mm": tex.wide_from_mm, "wide_to_mm": tex.wide_to_mm}


def _class_row(cls: str, cfg: Config, colours: dict, areas: dict) -> dict:
    tc = cfg.classes[cls]
    texture = (tc.texture.name or "custom") if tc.texture else "none"
    return {
        "class": cls,
        "role": tc.role,
        "label": tc.legend_label,
        "colour": _hex(colours.get(cls, (255, 255, 255))),
        "enabled": tc.enabled,
        "merge_into": tc.merge_into,
        "merge_label": cfg.classes[tc.merge_into].legend_label if tc.merge_into else "",
        "same_as": tc.same_as,
        "group": tc.group or ("objects" if tc.role == "object" else "ground"),
        "border_mm": tc.border_mm,
        "texture_def": _pattern(tc.texture) if tc.texture else None,
        "height_mm": tc.height_mm,
        "texture": texture,
        "texture_text": tc.texture.describe() if tc.texture else i18n.t("tuner.smooth"),
        "choices": list(tc.choices),  # the recommended ones (class.NAME.choices), first in the menu of the whole library
        "shape": tc.shape or "as_drawn",
        "profile": tc.profile,
        "feel": tc.feel,
        # a tree, a fountain: any symbol, also after it was "as on the map"; a wall, a hedge: a line of some kind
        "point_symbol": tc.role == "object" and tc.group != "lines" and (bool(tc.shape) or tc.size_mm > 0),
        "size_mm": tc.size_mm,
        "pitch_mm": tc.pitch_mm,
        "min_width_mm": tc.min_width_mm,
        "area_mm2": round(areas.get(cls, 0.0), 1),
        "on_model": cls in areas,
    }


def _words(cfg: Config, check: dict, symbols: list[dict]) -> dict:
    """The page's words that depend on the language, in the current one: its texts, the names of
    the layers (those of the legend), the textures in words, the tactile check, what each symbol to
    ask about looks like."""
    cat = i18n.catalogue(i18n.language())
    return {
        "text": {k.removeprefix("tuner."): v for k, v in cat.items() if k.startswith("tuner.")},
        "labels": {n: tc.legend_label for n, tc in cfg.classes.items()},
        "textures": {n: tc.texture.describe() if tc.texture else i18n.t("tuner.smooth") for n, tc in cfg.classes.items()},
        "library": {n: tex.describe() for n, tex in cfg.textures.items()},
        "check_lines": summary_lines(check),
        "config": i18n.t("describe.then").join(cfg.sources),
        "options": {o["class"]: o["label"] for o in class_options(cfg)},
        "symbols": [symbol_words(s["key"], tuple(int(s["colour"][i:i + 2], 16) for i in (1, 3, 5))) for s in symbols],
    }


def words_by_language(cfg: Config, check: dict, symbols: list[dict]) -> dict[str, dict]:
    """``_words`` in every language: in the app, page "Adjust" speaks the interface's language
    ("Interface language" at the top), while the plate keeps its own (``output.language``)."""
    plate = i18n.language()
    try:
        out = {}
        for code in i18n.languages():
            i18n.set_language(code)
            out[code] = _words(cfg, check, symbols)
        return out
    finally:
        i18n.set_language(plate)


def tuner_data(t: TactileModel, colours: dict, pdf_name: str, cfg: Config, check: dict,
               switchable: list[str], command: str = "", symbols: list[dict] | None = None) -> dict:
    layers = []
    for layer in t.layers:
        if layer.role == "texture":
            colour = _hex([c * 0.8 for c in colours.get(layer.on, (255, 255, 255))])
        elif layer.role == "groove":  # as in the first page's picture: darker than what it is cut into, lighter in the black rose
            colour = _hex(HOLLOW if layer.on == "north" else [c * GROOVE_SHADE for c in colours.get(layer.on, (255, 255, 255))])
        elif layer.role in ("braille", "letters", "north", "frame", "edge", "pin", "scale_bar", "qr", "qr_frame"):
            colour = "#282828"
        else:
            colour = _hex(colours.get(layer.cls, (255, 255, 255)))
        layers.append({
            "class": layer.cls,
            "role": layer.role,
            "on": layer.on,
            "height_mm": layer.height_mm,
            "z0_mm": layer.z0_mm,
            "colour": colour,
            "polygons": _rings(layer.geom),
        })
    areas = {lyr.cls: lyr.geom.area for lyr in t.tactile_layers()}
    names = sorted(set(switchable) | set(areas))
    return {
        "pdf": pdf_name,
        "config": i18n.t("describe.then").join(cfg.sources),
        "lang": i18n.language(),
        "text": {k.removeprefix("tuner."): v for k, v in i18n.catalogue(i18n.language()).items() if k.startswith("tuner.")},
        "heights_include_texture": cfg.heights_include_texture,
        "command": command or f"pdf-map-to-stl build {pdf_name} --settings settings.toml",
        "width_mm": round(t.width_mm, 3),
        "height_mm": round(t.height_mm, 3),
        "base_mm": t.base_mm,
        "map_box": [round(v, 3) for v in t.map_box],
        "plate": _rings(t.plate)[0],
        "title": t.title,
        "corner_mm": round(t.corner_mm, 1),
        "min_step_mm": cfg.tactile.min_height_step_mm,
        "join_small_mm": cfg.generalize.join_small_mm,
        "printer": {"nozzle_mm": cfg.printer.nozzle_mm, "layer_mm": cfg.printer.layer_mm},  # [print]: "Nozzle", "Layer"
        "check_lines": summary_lines(check),
        "check_ok": check["ok"],
        "features": {"textures": cfg.features.textures, "standard_symbols": cfg.features.standard_symbols},
        "beads": next(({"size_mm": tc.size_mm, "pitch_mm": tc.pitch_mm} for tc in cfg.classes.values() if tc.feel == "beads"),
                      {"size_mm": 1.6, "pitch_mm": 1.2}),  # for a wall made of domes like the hedge
        "fountain": cfg.fountain,  # the only one that can be a basin: its water is on the map
        "texture_library": [{"name": n, "text": tex.describe(), "def": _pattern(tex)} for n, tex in cfg.textures.items()],
        "classes": [_class_row(c, cfg, colours, areas) for c in names],
        "layers": layers,
        "symbols": symbols or [],  # kinds of symbols to ask about (unknown.py)
        "known": [k.as_dict() for k in cfg.recognition.known],
        "class_options": class_options(cfg),
        "first_symbols": cfg.app.first_symbols,
        "words": words_by_language(cfg, check, symbols or []),  # the words above, in every language
    }


def write_tuner(t: TactileModel, colours: dict, path: Path, pdf_name: str, cfg: Config, check: dict,
                switchable: list[str], command: str = "", symbols: list[dict] | None = None) -> None:
    template = resources.files(__package__).joinpath("tuner_template.html").read_text(encoding="utf-8")
    data = json.dumps(tuner_data(t, colours, pdf_name, cfg, check, switchable, command, symbols), separators=(",", ":"))
    path.write_text(template.replace("/*__MODEL_DATA__*/null", data), encoding="utf-8")
