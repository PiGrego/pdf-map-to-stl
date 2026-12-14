"""The window "All settings" of the app (``/regolazioni``): every setting of ``config/default.toml``,
with its starting value and what it does, to change any of them for one map and one plate.

* **Built from the config itself**: the keys and their starting values come from the file (with the
  profile of the simple plate) and from ``config.settings_dict`` (also what a section has without
  writing it), so a setting added there shows up here by itself: a yes/no switch, a number, a short
  list (``choices``) or a text.
* **What it does**: ``locales/settings/<language>.toml``, for each key a short title, always shown, and an
  explanation, shown when the pointer or the focus is on it, as in slicers (14 December 2026: "comparire solo
  quando si fa hoovering sopra la voce ... accanto al nome del setting ... solo un breve titolo"); the same for every
  class and every texture (``help_key``), and the names of the choices of a list (``option_name``). Tests check
  every language has them for every key.
* **Basic or advanced** (``BASIC``, "uno switch ... come negli slicer"): the window shows the most used settings, or
  all of them; the app remembers which. The search always looks in all.
* **Not here**: the ``[[symbol]]`` rules and ``recognition.known`` (lists of their own: "Symbols" in
  page 2 tells them). Settings page 1 chooses at each build (``PAGE_ONE``) and settings of the whole
  app (``WHOLE_APP``, read when it starts) are shown, but cannot be changed here.
* **Saved key by key**: the changes join the settings this map already has for this plate
  (``settings_of`` in app.py, which page 2 writes too): neither page takes away what the other
  changed (``apply_changes``, ``merge_settings``).
"""

from __future__ import annotations

import json
import re
import tomllib
from functools import cache
from importlib import resources

from . import i18n
from .config import (
    AUTO_POINTS,
    BLEND_FRAMES,
    CAPS,
    CLASS_GROUPS,
    CORNERS,
    DEFAULT_CONFIG,
    DESCRIPTION_STYLES,
    DOT_SHAPES,
    EDGES,
    FEELS,
    INFO_LAYOUTS,
    JOINS,
    JOINTS,
    LEGEND_LAYOUTS,
    MAP_EDGES,
    NARROW_TEXTURE,
    NORTH_STYLES,
    NOT_SHOWN,
    PIN_SHAPES,
    PROFILES,
    QR_PLACES,
    RELIEF_SHAPES,
    ROLES,
    ROSE_POINTS,
    ROSE_STYLES,
    SETTINGS_LEVELS,
    SHAPES,
    START_PRESETS,
    START_SHAPES,
    TEXTURE_KINDS,
    Config,
    TactileClass,
    _check_overlay,
    _merge,
    _texture_dict,
    from_dict,
    resolve_settings,
    settings_dict,
    to_toml,
    without_retired,
)
from .letters import SHOW as LETTERS_SHOW
from .letters import STYLES as LETTER_STYLES

# The groups of the window, in this order; a section added to the config comes after them.
ORDER = ("output", "size", "pieces", "info", "print", "braille", "letters", "features", "scale_bar", "relief", "position",
         "description", "smoothing", "generalize", "tactile", "recognition", "validate", "app", "class", "texture")
LEFT_OUT = ("recognition.known",)  # the symbols told by hand: "Symbols" in page 2
AUTO = ("output.width_mm", "recognition.size_scale", "recognition.outline_width_mm")  # a number, or "auto"
# Chosen on page 1 at every build (app.build_options), which would undo a change made here: the text of its field.
PAGE_ONE = {"output.language": "language", "letters.show": "writing", "output.title": "d_title",
            "features.north_symbol": "d_north", "features.scale_bar": "scale_bar", "position.qr": "d_qr", "position.auto": "d_point",
            "features.window_edge": "d_edge", "relief.enabled": "slopes", "relief.step_mm": "slope_step",
            "size.bed_mm": "bed", "output.map_scale": "map_scale", "output.width_mm": "width"}
# The app reads these when it starts, for every map: they are changed in config/default.toml.
WHOLE_APP = ("app.", "position.north_deg", "position.blank_share")
# The order of a class's settings in the window: what is felt first.
CLASS_ORDER = ("enabled", "role", "height_mm", "texture", "border_mm", "edge_mm", "shape", "size_mm", "min_width_mm", "profile",
               "feel", "pitch_mm", "notches", "notch_mm", "merge_gaps", "domes_mm", "dome_size_mm", "dome_height_mm",
               "merge_into", "same_as", "legend_as", "group", "choices", "label", "colour")
FIXED_CHOICES = {
    "smoothing.line_join": JOINS, "smoothing.line_cap": CAPS, "generalize.narrow_texture": NARROW_TEXTURE,
    "generalize.blend_frame": BLEND_FRAMES, "relief.shape": RELIEF_SHAPES,
    "features.north_style": NORTH_STYLES, "features.rose_points": ROSE_POINTS, "features.rose_style": ROSE_STYLES,
    "features.map_edge": MAP_EDGES,
    "pieces.joint": JOINTS, "info.layout": INFO_LAYOUTS, "info.corner": CORNERS,
    "position.auto": AUTO_POINTS, "position.qr_place": QR_PLACES,
    "position.pin_shape": PIN_SHAPES, "description.style": DESCRIPTION_STYLES, "app.start_shape": START_SHAPES,
    "app.start_preset": START_PRESETS, "app.settings_level": SETTINGS_LEVELS, "braille.dot_shape": DOT_SHAPES, "letters.show": LETTERS_SHOW,
    "letters.style": LETTER_STYLES, "letters.legend_layout": LEGEND_LAYOUTS,
    "class.*.role": ROLES, "class.*.shape": ("as_drawn", *SHAPES), "class.*.profile": PROFILES, "class.*.feel": FEELS,
    "class.*.group": ("", *CLASS_GROUPS), "texture.*.kind": TEXTURE_KINDS, "texture.*.edge": EDGES,
}

# Lists of layers or textures: chosen among the names there are, not typed.
LISTS_OF_CLASSES = ("generalize.blend_classes", "generalize.no_texture_on_lines", "generalize.join_small_classes", "relief.classes",
                    "recognition.fill_rings", "recognition.stairs_from", "recognition.cliff_tags_from")
# What the window shows at "Basic": what changes the plate most, and can be changed here (by help_key).
BASIC = {
    "output.base_mm", "output.title_scale", "output.window_edge_height_mm", "output.max_triangles", "output.split_over_max",
    "pieces.enabled", "pieces.joint", "pieces.joints_per_cut", "pieces.joint_mm", "pieces.joint_gap_mm", "pieces.label",
    "info.layout", "info.corner", "print.nozzle_mm", "print.layer_mm", "print.edge_layers",
    "letters.height_mm", "letters.relief_mm", "letters.gap_mm", "letters.scale", "letters.legend_layout",
    "features.textures", "features.standard_symbols", "features.north_style", "features.rose_mm", "features.map_edge",
    "relief.max_height_mm", "relief.shape", "position.pin_mm", "position.pin_height_mm", "position.coordinates",
    "position.qr_place", "position.qr_module_mm", "description.style", "description.overview",
    "generalize.join_small_mm", "generalize.trees_in_forest", "generalize.blend_classes",
    "tactile.min_feature_mm", "tactile.min_gap_mm",
    "class.enabled", "class.height_mm", "class.texture", "class.border_mm", "class.shape", "class.profile", "class.size_mm", "class.label",
    "texture.kind", "texture.pitch_mm", "texture.size_mm", "texture.height_mm", "texture.edge",
}
UNITS = (("_mm2", "mm²"), ("_mm", "mm"), ("_deg", "°"), ("_nozzles", "unit_nozzles"), ("edge_layers", "unit_layers"))


# ---------------------------------------------------------------- the settings and their starting values
def profiles(preset: str) -> tuple[str, ...]:
    """The settings files a plate starts from: the simple plate has its profile."""
    return ("simple",) if preset == "simple" else ()


def _raw(preset: str) -> dict:
    """The config file and the plate's profile, as written: the starting values."""
    data = tomllib.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    for name in profiles(preset):
        data = _merge(data, tomllib.loads(resolve_settings(name).read_text(encoding="utf-8")))
    return data


def flat(data: dict, prefix: tuple = ()) -> dict:
    """``{"class": {"paved": {"height_mm": 0}}}`` -> ``{"class.paved.height_mm": 0}``. A class's own
    pattern (``texture = { kind = ... }``) stays one value: it is chosen in a list with the named ones."""
    out = {}
    for k, v in data.items():
        path = (*prefix, str(k))
        if isinstance(v, dict) and not (len(path) == 3 and path[0] == "class" and path[2] == "texture"):
            out.update(flat(v, path))
        else:
            out[".".join(path)] = v
    return out


def _class_values(tc: TactileClass) -> dict:
    """Every setting of a class shown on the plate, also those left at their default (settings_dict
    writes only those in use)."""
    if tc.role == "ignore":
        d: dict = {"role": "ignore"}
    else:
        d = {"enabled": tc.enabled, "role": tc.role, "height_mm": tc.height_mm}
        if tc.role == "terrain" or tc.texture:
            d["texture"] = (tc.texture.name or _texture_dict(tc.texture)) if tc.texture else "none"
        if tc.role == "terrain":
            d.update(border_mm=tc.border_mm, edge_mm=tc.edge_mm, merge_into=tc.merge_into, choices=list(tc.choices))
        else:
            d.update(shape=tc.shape or "as_drawn", size_mm=tc.size_mm, min_width_mm=tc.min_width_mm, profile=tc.profile,
                     feel=tc.feel, pitch_mm=tc.pitch_mm, notches=tc.notches, notch_mm=tc.notch_mm, merge_gaps=tc.merge_gaps)
        d.update(domes_mm=tc.domes_mm, dome_size_mm=tc.dome_size_mm, dome_height_mm=tc.dome_height_mm,
                 same_as=tc.same_as, legend_as=tc.legend_as, group=tc.group)
        if tc.colour:
            d["colour"] = list(tc.colour)
    d["label"] = dict(tc.labels) if tc.labels else (tc.label or tc.name.replace("_", " "))
    return d


def starting_values(preset: str) -> tuple[dict, Config]:
    """Every setting of the plate (``"simple"`` or ``"detailed"``) and its starting value, by its
    dotted key (``pieces.joint_gap_mm``), as the file writes it; and the config they make."""
    raw = _raw(preset)
    cfg = from_dict(raw)
    full = settings_dict(cfg)
    full["class"] = {name: _class_values(tc) for name, tc in cfg.classes.items() if name != NOT_SHOWN}
    raw.pop("symbol", None)
    values = flat(raw)
    for key, value in flat(full).items():
        values.setdefault(key, value)
    return {k: v for k, v in values.items() if not left_out(k)}, cfg


def left_out(key: str) -> bool:
    return any(key == k or key.startswith(k + ".") for k in LEFT_OUT)


def fixed_by(key: str) -> str | None:
    """Why a setting cannot be changed here: ``"page1"`` (page 1 chooses it), ``"app"``
    (the whole app's), or None."""
    if key in PAGE_ONE:
        return "page1"
    if any(key.startswith(p) if p.endswith(".") else key == p for p in WHOLE_APP):
        return "app"
    return None


def choices(key: str, cfg: Config) -> list | None:
    """The few values a setting takes, or None for any value of its kind."""
    parts = key.split(".")
    if key in LISTS_OF_CLASSES:
        return [n for n in cfg.classes if n != NOT_SHOWN]
    if parts[0] == "class" and parts[2:] == ["choices"]:
        return ["none", *cfg.textures]
    if parts[0] in ("class", "texture") and len(parts) == 3:
        if f"{parts[0]}.*.{parts[2]}" in FIXED_CHOICES:
            return list(FIXED_CHOICES[f"{parts[0]}.*.{parts[2]}"])
        shown = [n for n, c in cfg.classes.items() if c.role != "ignore" and n != parts[1]]
        terrain = [n for n, c in cfg.classes.items() if c.role == "terrain" and n != parts[1]]
        by_class = {"texture": ["none", *cfg.textures], "merge_into": ["", *terrain], "same_as": ["", *shown],
                    "legend_as": ["", *shown]}
        return by_class.get(parts[2]) if parts[0] == "class" else None
    if key == "output.language":
        return i18n.languages()
    if key == "app.interface_language":
        return ["", *i18n.languages()]
    if key == "recognition.lone_dash_class":
        return [n for n in cfg.classes if n != NOT_SHOWN]
    if key == "recognition.stairs_ground":
        return ["", *(n for n, c in cfg.classes.items() if c.role == "terrain")]
    if key == "recognition.fill_rings_symbol":
        return ["", *(n for n, c in cfg.classes.items() if c.role == "object" and c.shape)]
    return list(FIXED_CHOICES[key]) if key in FIXED_CHOICES else None


def kind_of(key: str, value, options: list | None) -> str:
    """How a setting is typed: "choice", "many" (some of the names there are), "auto" (a number or "auto"), "bool",
    "number", "list" or "text"."""
    if options is not None:
        return "many" if isinstance(value, list) else "choice"
    if key in AUTO:
        return "auto"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    return "list" if isinstance(value, list) else "text"


# ---------------------------------------------------------------- what each setting does
def help_key(key: str) -> str:
    """The key of a setting's explanation: the same for every class and every texture."""
    p = key.split(".")
    if p[0] == "class" and len(p) >= 3:
        return f"texture.{p[3]}" if p[2] == "texture" and len(p) > 3 else f"class.{p[2]}"
    if p[0] == "texture" and len(p) >= 3:
        return f"texture.{p[2]}"
    return ".".join(p[:2])


@cache
def explanations(code: str) -> dict:
    """``locales/settings/<code>.toml``, flat: each setting's ``[title, explanation]`` by ``help_key``, the names of the
    sections (``sections.NAME``) and of the choices (``options.SECTION.KEY.VALUE``)."""
    path = resources.files(__package__).joinpath("locales", "settings", f"{code}.toml")
    return flat(tomllib.loads(path.read_text(encoding="utf-8")))


def _told(key: str, code: str, which: int) -> str:
    k = help_key(key)
    return (explanations(code).get(k) or explanations(i18n.FALLBACK).get(k) or ("", ""))[which]


def title_of(key: str, code: str) -> str:
    """What a setting is, in a few words: always shown beside its name."""
    return _told(key, code, 0)


def explain(key: str, code: str) -> str:
    """What a setting does and what its values mean: shown when the pointer or the focus is on it."""
    return _told(key, code, 1)


def option_name(key: str, value, cfg: Config, code: str) -> str:
    """A choice of a setting's list, in words; "" where the value says it all (a number, a name)."""
    if not isinstance(value, str):
        return ""
    name = f"options.{help_key(key)}.{value}"
    told = explanations(code).get(name) or explanations(i18n.FALLBACK).get(name)
    if told or not value:
        return told or ""
    if value in cfg.classes and (key in LISTS_OF_CLASSES or key.startswith(("class.", "recognition."))) and not key.endswith((".texture", ".choices")):
        return _class_title(cfg.classes[value], code)
    if value == "none":
        return _told_texture("none", code)
    return _told_texture(value, code) if value in cfg.textures else ""


def _told_texture(name: str, code: str) -> str:
    if name == "none":
        return explanations(code).get("options.class.texture.none", "")
    said = i18n.catalogue(code).get(f"tuner.tex_name_{name}")
    return f"{said} ({name})" if said else ""


def unit_of(key: str, code: str) -> str:
    """The unit of a setting's number, from its name: written beside the field."""
    for end, unit in UNITS:
        if key.endswith(end):
            return _texts(code)[unit] if unit.startswith("unit_") else unit
    return ""


# ---------------------------------------------------------------- the page
def _texts(code: str) -> dict[str, str]:
    cat = i18n.catalogue(code)
    return {k.removeprefix("allsettings."): v for k, v in cat.items() if k.startswith("allsettings.")}


def _page_one_field(name: str, code: str) -> str:
    """The name of a field of page 1, as the page shows it, short."""
    text = i18n.catalogue(code).get(f"pick.{name}") or i18n.catalogue(i18n.FALLBACK).get(f"pick.{name}", name)
    return re.sub(r"\s*(1:|:)\s*$", "", text.split(": ")[0])


def _class_title(tc: TactileClass, code: str) -> str:
    label = dict(tc.labels).get(code) or dict(tc.labels).get(i18n.FALLBACK) or tc.label
    return f"{label} ({tc.name})" if label and label != tc.name else tc.name


def page_data(code: str, preset: str, saved: str, page_one: dict | None = None, level: str = "basic") -> dict:
    """What the window shows, in the language ``code``: the groups of settings, each with its short title, its
    starting value, its value for this map and plate (``saved``: their settings text; ``page_one``:
    what page 1 chose for the plate built, key -> value), its kind, its choices by name, and what it does.
    ``level``: "basic" or "advanced", what is shown first."""
    start, cfg = starting_values(preset)
    now = dict(start)
    if saved.strip():
        now.update({k: v for k, v in flat(_parse(saved)).items() if not left_out(k)})
    now.update({k: v for k, v in (page_one or {}).items() if k in PAGE_ONE})
    tuner, texts = i18n.catalogue(code), _texts(code)
    groups: dict[str, dict] = {}
    for key, value in now.items():
        parts = key.split(".")
        if len(parts) < 2:
            continue
        options = choices(key, cfg)
        default = start.get(key)
        if options is not None:
            there = [v for x in (default, value) if x is not None for v in (x if isinstance(x, list) else [x])]
            options = [*options, *(v for i, v in enumerate(there) if v not in options and v not in there[:i])]
        fixed = fixed_by(key)
        if fixed == "page1":
            fixed = texts["fixed_page1"].format(field=_page_one_field(PAGE_ONE[key], code))
        elif fixed == "app":
            fixed = texts["fixed_app"]
        entry = {"key": key, "kind": kind_of(key, default if default is not None else value, options),
                 "start": default, "value": value, "choices": options, "help": explain(key, code), "fixed": fixed,
                 "title": title_of(key, code), "unit": unit_of(key, code), "basic": help_key(key) in BASIC and not fixed}
        if options is not None:
            entry["names"] = [option_name(key, v, cfg, code) for v in options]
        section = parts[0]
        group = groups.setdefault(section, {"id": section, "settings": [], "groups": {},
                                            "title": explanations(code).get(f"sections.{section}")
                                            or explanations(i18n.FALLBACK).get(f"sections.{section}", section)})
        if section in ("class", "texture") and len(parts) >= 3:
            name = parts[1]
            if name not in group["groups"]:
                title = (_class_title(cfg.classes[name], code) if section == "class" and name in cfg.classes else
                         f"{tuner.get(f'tuner.tex_name_{name}', name)} ({name})" if section == "texture" else name)
                group["groups"][name] = {"id": f"{section}.{name}", "title": title, "settings": []}
            entry["name"] = ".".join(parts[2:])
            group["groups"][name]["settings"].append(entry)
        else:
            entry["name"] = ".".join(parts[1:])
            group["settings"].append(entry)
    for group in groups.values():
        for sub in group["groups"].values():
            sub["settings"].sort(key=lambda e: (CLASS_ORDER.index(e["name"].split(".")[0])
                                                if e["name"].split(".")[0] in CLASS_ORDER else len(CLASS_ORDER)))
        group["groups"] = list(group["groups"].values())
    order = [s for s in ORDER if s in groups] + [s for s in groups if s not in ORDER]
    return {"lang": code, "preset": preset, "level": level, "text": texts, "groups": [groups[s] for s in order]}


def page_html(data: dict) -> str:
    template = resources.files(__package__).joinpath("allsettings_template.html").read_text(encoding="utf-8")
    return template.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))


# ---------------------------------------------------------------- saving, key by key
def _parse(text: str) -> dict:
    """Saved settings, without those of earlier versions that are gone."""
    return without_retired(tomllib.loads(text)) if text and text.strip() else {}


def _pruned(data: dict) -> dict:
    """Without the sections left empty."""
    out = {}
    for k, v in data.items():
        if isinstance(v, dict):
            v = _pruned(v)
            if not v:
                continue
        out[k] = v
    return out


def settings_text(data: dict, header: str = "") -> str:
    """A settings file of these values (sections; ``class`` and ``texture`` hold one section each)."""
    return to_toml(_pruned(data), header)


def merge_settings(saved: str, page: str, header: str = "") -> str:
    """Page 2's settings (``page``: all of its own fields) over those already saved for the map:
    what the window "All settings" changed stays, unless page 2 has the same setting."""
    if not saved.strip():
        return page
    return settings_text(_merge(_parse(saved), _parse(page)), header)


def _like(value, start):
    """A value typed in the window, of the same kind as the setting's starting value (5 is 5.0 there)."""
    if isinstance(start, bool) or isinstance(value, bool):
        return value
    if isinstance(start, float) and isinstance(value, int):
        return float(value)
    if isinstance(start, int) and isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(start, list) and isinstance(value, list) and start and all(isinstance(x, float) for x in start):
        return [float(x) if isinstance(x, int) and not isinstance(x, bool) else x for x in value]
    return value


def apply_changes(saved: str, changes: dict, reset: list, preset: str, code: str, header: str = "") -> str:
    """The settings of a map and plate (``saved``) with the window's changes (``changes``: key ->
    value) and without the settings brought back to their starting value (``reset``). Raises
    ValueError, in the language ``code``, for a setting that is not here or values that do not go."""
    start, _ = starting_values(preset)
    known = set(start) | set(flat(_parse(saved)))
    data = _parse(saved)
    texts = _texts(code)
    for key in [*reset, *changes]:
        if not isinstance(key, str) or key not in known or left_out(key) or fixed_by(key):
            raise ValueError(texts["not_here"].format(key=key))
    for key in reset:
        *path, last = key.split(".")
        node = data
        for k in path:
            node = node.get(k) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(last, None)
    for key, value in changes.items():
        *path, last = key.split(".")
        node = data
        for k in path:
            if not isinstance(node.get(k), dict):
                node[k] = {}
            node = node[k]
        node[last] = _like(value, start.get(key))
    text = settings_text(data, header)
    check(preset, text, code)
    return text


def check(preset: str, text: str, code: str) -> None:
    """Raise ValueError if the settings do not make a config (a value of the wrong kind, a size too small...)."""
    data = _raw(preset)
    try:
        over = _parse(text)
        _check_overlay(over, data, "settings")
        from_dict(_merge(data, over))
    except (ValueError, TypeError, KeyError, tomllib.TOMLDecodeError) as e:
        raise ValueError(_texts(code)["wrong"].format(text=e)) from e
