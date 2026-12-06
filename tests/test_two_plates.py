"""Two plates, simple and detailed, and what the first print taught (30 November 2026): lower
heights, a border around meadows, finer ridges under the portici, and no piece with a
lone line. Each plate of a map remembers its own settings."""

import re
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest
from sample_map import CROP_MM, NAVILE, ROOT, TEST_WIDTH_MM
from shapely.geometry import box

from pdf_map_to_stl.app import AppState, preset_of
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import Texture, load_config
from pdf_map_to_stl.describe import on_the_street, short_legend, short_text
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.model3d import Layer, build_layers, join_layers, place_texture
from pdf_map_to_stl.pipeline import BuildOptions, build, plate_title
from pdf_map_to_stl.scene import load_scene

WINDOW = (78.0, 199.7, 112.0, 221.7)  # what a 170 mm plate at 1:1000 shows
WINDOW_SIMPLE = (78.029, 197.463, 112.029, 219.463)  # a plate with portici, green and a fountain


def _plate(*settings):
    cfg = load_config(settings=settings)
    scene = load_scene(NAVILE, 0, WINDOW, cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    return build_layers(build_map(scene, cfg), cfg, None, "navile", ()), cfg


@pytest.fixture(scope="module")
def detailed():
    return _plate()


def test_the_simple_plate_has_eight_things_and_three_textures(tmp_path):  # stairs since 3 December 2026
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False, settings=("simple",)))
    shown = {lyr["class"] for lyr in r["layers"] if lyr["role"] in ("terrain", "object")}
    assert shown <= {"paved", "canopy", "forest", "open_land", "forbidden", "forbidden_plants", "building", "water", "tree",
                     "hedge", "stairs", "fountain"}  # plants and hedges apart since 5 December 2026
    assert {lyr["class"] for lyr in r["layers"] if lyr["role"] == "texture"} <= {
        "open_land texture", "forest texture", "canopy texture", "forbidden texture", "forbidden_plants texture",
        "water texture"}
    assert r["stl"]["open_edges"] == 0 and not any(p.get("open_edges") for p in r["parts"])
    text = (tmp_path / "description.txt").read_text(encoding="utf-8")
    assert "Piatto: strada." in text and "Basso, a puntini: verde." in text and "Alto, a righe incrociate: ostacolo." in text
    assert "Alto, a solco: edificio." in text  # as high as the obstacles, with a groove (5 December 2026)
    assert len(text.splitlines()) < 20 and len(text.split()) < 110  # woods, plants, fountains: a line each (5 December)


def test_heights_are_multiples_of_the_height_of_braille(detailed):
    t, cfg = detailed
    top = t.base_mm + max(lyr.height_mm for lyr in t.layers if lyr.role not in ("pin", "braille"))
    assert top == pytest.approx(3.0)  # it was 4.6, then 3.45, then 3, then 3.6 (buildings 1.8 on 4-5 December 2026)
    levels = sorted({0.0 if on_the_street(cfg, c, tc.texture) else tc.height_mm  # the portici: ridges on the street
                     for c, tc in cfg.classes.items() if tc.role == "terrain" and tc.enabled})
    assert all(b - a >= cfg.tactile.min_height_step_mm for a, b in pairwise(levels))
    assert levels == [-0.6, 0.0, 0.6, 1.2] and max(tc.height_mm for tc in cfg.classes.values()) == 1.2
    others = (cfg.base_mm, cfg.north_height_mm, cfg.position.pin_height_mm, cfg.scale_bar.height_mm, cfg.position.qr_height_mm)
    assert all(v / 0.6 == pytest.approx(round(v / 0.6)) for v in others)
    assert cfg.braille.dot_height_mm == 0.6  # a scaled print would flatten the Braille too


def test_meadows_have_no_border(detailed):
    t, _ = detailed  # "non c'è bisogno di un cordolo" (blind readers, 6 December 2026; 0.8 from 3 to 5 December)
    assert t.textures["open_land"].border_mm == 0.0 and t.textures["forest"].border_mm == 0.0


def test_no_piece_has_a_lone_line(detailed):
    t, cfg = detailed
    for cls in ("forbidden", "forest"):  # the portici are smooth
        area = next(lyr.geom for lyr in t.layers if lyr.cls == cls and lyr.role == "terrain")
        tex = next(lyr.geom for lyr in t.layers if lyr.on == cls and lyr.role == "texture")
        for p in polygons(area):
            marks = [e for e in polygons(tex.intersection(p)) if e.area > 0.01]
            opened = p.buffer(-cfg.printer.min_raised_mm / 2).buffer(cfg.printer.min_raised_mm / 2)  # without its slivers
            # smooth, at the full height of its class; its slivers narrower than two nozzles stay low (6 December 2026),
            # so a smooth piece may be in two and cover a little less than the piece opened by them
            whole = opened.is_empty or sum(e.area for e in marks) > 0.7 * opened.area
            least = 1 if t.textures[cls].pattern.kind == "crosshatch" else cfg.generalize.min_texture_elements
            assert whole or len(marks) >= least, (cls, len(marks))  # crossed ridges are one shape


def test_the_portici_are_on_the_street_with_ridges(detailed):
    t, _ = detailed  # at street level, with low ridges along the edge (3 December 2026)
    area = next(lyr for lyr in t.layers if lyr.cls == "canopy" and lyr.role == "terrain")
    assert area.height_mm == 0.0 and any(lyr.on == "canopy" and lyr.role == "texture" for lyr in t.layers)


def test_a_lone_line_becomes_smooth_and_can_be_kept():
    lines = Texture("lines", pitch_mm=4.0, size_mm=1.0, height_mm=0.35, angle_deg=0)
    piece = box(0, 0, 20, 5.5)
    cfg = load_config(overrides=("generalize.narrow_texture=full_height",))
    assert place_texture(piece, lines, cfg)[2].smooth == 1
    any_ = load_config(overrides=("generalize.narrow_texture=full_height", "generalize.min_texture_elements=1"))
    assert place_texture(piece, lines, any_)[2].normal == 1


def test_joined_areas_have_no_crack_between_them():
    cfg = load_config(settings=("simple",), overrides=("class.forest.same_as=open_land",))  # as until 4 December
    layers = [Layer("open_land", "terrain", 0.5, box(0, 0, 10, 10)), Layer("forest", "terrain", 1.0, box(10.6, 0, 20, 10)),
              Layer("paved", "terrain", 0.0, box(10, 0, 10.6, 10)), Layer("building", "terrain", 2.0, box(0, 10, 20, 12))]
    out = {lyr.cls: lyr.geom for lyr in join_layers(layers, cfg)}
    assert len(list(polygons(out["open_land"]))) == 1 and "paved" not in out
    assert out["building"].area == pytest.approx(40)  # higher things are not eaten
    wide = [Layer("open_land", "terrain", 0.5, box(0, 0, 10, 10)), Layer("forest", "terrain", 1.0, box(12, 0, 20, 10)),
            Layer("paved", "terrain", 0.0, box(10, 0, 12, 10))]
    assert "paved" in {lyr.cls for lyr in join_layers(wide, cfg)}  # a path is not a crack


def test_each_plate_of_a_map_remembers_its_own_settings(tmp_path):
    rules = replace(load_config().app, memory_dir=str(tmp_path))
    st = AppState(rules, "it", ROOT)
    design = {which: st.design(which) for which in ("simple", "detailed")}
    st.remember("m.pdf", settings="old", design_of=design)  # "settings" is from before there were two plates
    assert st.saved_settings("m.pdf", "detailed") == "old" and st.saved_settings("m.pdf", "simple") == ""
    st.remember("m.pdf", settings_of={"simple": "a", "detailed": "b"})
    assert (st.saved_settings("m.pdf", "simple"), st.saved_settings("m.pdf", "detailed")) == ("a", "b")
    assert preset_of({"preset": "simple"}) == "simple" and preset_of({}) == "detailed"
    assert rules.start_preset == "detailed"  # the simple plate is a choice (4 December 2026)
    with pytest.raises(ValueError, match="start_preset"):
        load_config(overrides=("app.start_preset=huge",))


# ---- what is indispensable on the simple plate, agreed on 30 November 2026

HERE = GeoPoint(98.52, 207.5, 44.53307, 11.3491)  # on a street, at the place its coordinates say


@pytest.fixture(scope="module")
def simple(tmp_path_factory):
    out = tmp_path_factory.mktemp("simple")
    r = build(BuildOptions(NAVILE, out, crop_mm=WINDOW_SIMPLE, plate_mm=(170.0, 170.0), scale=1000.0, title="navile",
                           validate=False, settings=("simple",), geo=(HERE,)))
    return r, (out / "description.txt").read_text(encoding="utf-8"), (out / "settings_used.toml")


def test_the_simple_plate_says_who_you_are_and_what_you_touch(simple):
    r, text, _ = simple
    assert text.splitlines() == [
        "Navile.", "1 centimetro sono 10 metri.", "Tienila con la stella in alto a destra: la sua punta in alto indica il nord.",
        "Il cono è il punto delle coordinate e del QR code.", "In basso ci sono le coordinate e il QR code.",
        "Una linea bassa in rilievo segna dove finisce la mappa: oltre ci sono il titolo e le coordinate.", "",
        "Piatto: strada.", "Piatto, a righe lungo il bordo: portici.", "Basso, a puntini e cupole: bosco.",
        "Basso, a puntini: verde.", "Alto, a solco: edificio.", "Alto, a righe incrociate: ostacolo.",
        "Alto, a righe incrociate tonde: cespugli.", "Righe basse: scale.",
        "Anello a tacche con il centro incavato: fontana.", "Cupola: albero.",
        "Dove è alto non si passa."]  # the only water is in the fountain: no line of its own (5 December 2026)
    assert not re.search(r"\d", text.replace("1 centimetro sono 10 metri", ""))  # no other number
    assert {lyr["class"] for lyr in r["layers"] if lyr["role"] == "terrain"} == {
        "paved", "canopy", "forest", "open_land", "forbidden", "forbidden_plants", "building", "water"}  # 5 December
    assert r["stl"]["open_edges"] == 0 and not any(p.get("open_edges") for p in r["parts"])
    assert [r["model"]["width_mm"], r["model"]["height_mm"]] == pytest.approx([170.0, 170.0], abs=0.01)


def test_a_compass_rose_for_north_the_name_only_the_coordinates_and_the_code():
    cfg = load_config(settings=("simple",))
    scene = load_scene(NAVILE, 0, WINDOW_SIMPLE, cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    t = build_layers(build_map(scene, cfg), cfg, None, "navile", (HERE,))
    north = next(lyr for lyr in t.layers if lyr.role == "north")
    x0, y0, x1, y1 = north.geom.bounds
    assert x1 - x0 == pytest.approx(20) == y1 - y0 and y1 == pytest.approx(t.height_mm - 5 - 2 - 7)  # a rose, at the top right,
    # under its N (6 December 2026)
    assert x1 > t.width_mm - 35 and len(list(polygons(north.geom))) == 1
    assert t.title == "navile" and t.qr and len(t.positions) == 1
    assert t.scale_bar["length_mm"] == 40.0 and t.scale_bar["divisions"] == 4  # 4 cm in four parts (5 December 2026)
    assert t.map_box[3] - t.map_box[1] == pytest.approx(110.0, abs=0.5)  # the map loses nothing for it
    assert t.positions[0]["braille_lines"] == 2  # two short lines, beside the code
    assert any(lyr.role == "pin" for lyr in t.layers)


def test_the_title_has_its_scale_unless_it_is_switched_off():
    o = BuildOptions(NAVILE, Path("x"), title="navile")
    assert plate_title(o, load_config(), 1000.4) == "navile 1:1000"
    assert plate_title(o, load_config(settings=("simple",)), 1000.4) == "navile"
    assert plate_title(o, load_config(), 0.0) == "navile"  # the scale is not known


def test_the_detailed_plate_has_one_compass_rose(detailed):
    t, cfg = detailed  # two north symbols of the guidebook until 5 December 2026: "non so cosa fosse e neanche i ciechi"
    north = next(lyr for lyr in t.layers if lyr.role == "north")
    assert cfg.features.north_style == "rose"
    assert len(list(polygons(north.geom))) == 1


@pytest.mark.parametrize("language, words", [("it", ("Alto, a solco: edificio.", "Tienila")),
                                              ("en", ("High, with a groove: building.", "Hold it"))])
def test_the_short_text_in_both_languages_and_without_a_north_symbol(language, words):
    cfg = load_config(settings=("simple",), overrides=(f"output.language={language}", "features.north_symbol=false"))
    scene = load_scene(NAVILE, 0, WINDOW_SIMPLE, cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    text = short_text(build_layers(build_map(scene, cfg), cfg, None, "", ()), cfg)
    load_config()
    assert all(w in text for w in words) and not any(w in text for w in ("la croce", "the cross", "linea lunga", "long line"))


def _short(*overrides):
    cfg = load_config(overrides=overrides)
    scene = load_scene(NAVILE, 0, WINDOW_SIMPLE, cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    lines = short_legend(build_layers(build_map(scene, cfg), cfg, None, "", ()), cfg)
    return lines, {s.split(":")[1].strip(" ."): s.split(",")[0] for s in lines if "," in s}


def test_low_and_high_are_told_apart_and_what_is_said_of_no_way_through():
    lines, words = _short()  # buildings as high as obstacles again since 5 December 2026: low and high
    assert words["prato"] == "Basso" and words["vietato"] == "Alto" and words["edificio"] == "Alto"
    assert words["portici"] == "Piatto" and lines[-1] == "Dove è alto non si passa."
    lines, words = _short("class.forest.height_mm=1.2")  # a wood one walks through, as high: nothing is said
    assert words["bosco"] == "Alto" and not any("non si passa" in s for s in lines)
    lines, _ = _short("class.open_land.height_mm=2.4")  # the highest is a meadow: nothing is said
    assert not any("non si passa" in s for s in lines)


def test_the_style_of_the_text_is_checked():
    with pytest.raises(ValueError, match="style"):
        load_config(overrides=("description.style=long",))
