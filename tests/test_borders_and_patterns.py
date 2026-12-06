"""Raised borders around textured areas, two new patterns, and patterns set number by
number (30 November 2026: "voglio customizzare le texture... voglio definire se le aree
texturizzate hanno un bordo o no"); contours and paths under their own heading."""

import tomllib

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely import affinity
from shapely.geometry import box
from shapely.ops import unary_union

from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend, feel
from pdf_map_to_stl.model3d import place_texture, texture_border, texture_geometry
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.tuner import _class_row

AREA = box(0, 0, 40, 30)


@pytest.mark.parametrize("name", ["squares", "crosshatch", "dots", "rings", "hatching", "waves"])
def test_every_pattern_keeps_clear_of_the_border(name):
    cfg = load_config()
    tex, _, use = place_texture(AREA, cfg.textures[name], cfg, (0, 0), 1.0)
    rim = texture_border(AREA, 1.0)
    assert use.normal == 1 and use.border_mm == 1.0
    assert rim.distance(tex) >= cfg.generalize.border_gap_mm - 1e-6
    assert rim.bounds == AREA.bounds and rim.area == pytest.approx(40 * 30 - 38 * 28)  # inside the edge


def test_no_border_changes_nothing():
    cfg = load_config()
    assert texture_border(AREA, 0).is_empty
    plain = place_texture(AREA, cfg.textures["dots"], cfg)[0]
    assert plain.equals(texture_geometry(AREA, cfg.textures["dots"], margin_mm=cfg.generalize.texture_margin_mm,
                                         to_edge=cfg.generalize.texture_to_edge, min_mm=cfg.printer.least("dots")))


def test_a_crosshatch_is_the_same_ridges_crossed():
    cfg = load_config(overrides=("texture.crosshatch.angle_deg=0",))
    g = texture_geometry(AREA, cfg.textures["crosshatch"])
    assert sum(len(p.interiors) for p in polygons(g)) > 20  # closed cells between the ridges


def test_a_border_is_in_the_texture_part_the_legend_and_the_words(tmp_path):
    over = ("class.open_land.border_mm=1",)
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False, overrides=over))
    plain = build(BuildOptions(NAVILE, tmp_path / "plain", crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False))
    assert [p["file"] for p in r["parts"]] == [p["file"] for p in plain["parts"]]  # no part of its own
    assert r["stl"]["open_edges"] == 0 and not any(p.get("open_edges") for p in r["parts"])
    assert r["textures"]["open_land"]["border_mm"] == 1.0
    dots, rim = [lyr["height_mm"] for lyr in r["layers"] if lyr["class"] == "open_land texture"]
    floor = next(lyr["height_mm"] for lyr in r["layers"] if lyr["class"] == "open_land")
    assert dots - floor == pytest.approx(0.36)
    assert rim - floor == pytest.approx(0.24)  # the border: half as high as the dots, in whole layers of 0.12
    text = (tmp_path / "description.txt").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- prato,"))
    assert "un bordo in rilievo largo 1 mm" in line
    used = tomllib.loads((tmp_path / "settings_used.toml").read_text(encoding="utf-8"))
    assert used["class"]["open_land"]["border_mm"] == 1.0


def test_the_legend_sample_has_the_border():
    over = load_config(overrides=("class.open_land.border_mm=1",))
    plain = load_config(overrides=("class.open_land.border_mm=0",))
    textures = [lyr for lyr in build_legend(["open_land"], over).layers if lyr.role == "texture"]
    dots, rim = textures  # the border is a layer of its own: lower than the dots
    without = next(lyr for lyr in build_legend(["open_land"], plain).layers if lyr.role == "texture")
    with_border = type(rim)(rim.cls, rim.role, rim.height_mm, unary_union([dots.geom, rim.geom]))
    assert with_border.geom.intersection(texture_border(box(*with_border.geom.bounds), 0.9)).area > 30
    assert rim.height_mm - rim.z0_mm == pytest.approx(over.printer.whole((dots.height_mm - dots.z0_mm) * over.generalize.border_height))
    assert without.geom.bounds[0] >= with_border.geom.bounds[0] - 1e-6  # the border reaches the edge (the pattern too, since 5 December)
    assert "bordo" in feel(over, "open_land") and "bordo" not in feel(plain, "open_land")


def test_a_pattern_set_number_by_number(tmp_path):
    settings = tmp_path / "s.toml"
    settings.write_text('[class.forest]\ntexture = { kind = "squares", pitch_mm = 4.0, size_mm = 2.0, height_mm = 0.6, '
                        'angle_deg = 0, line_mm = 0.6 }\nborder_mm = 0\n', encoding="utf-8")
    cfg = load_config(settings=(str(settings),))
    assert cfg.texture("forest").kind == "squares" and cfg.texture("forest").height_mm == 0.6
    assert "quadratini ogni 4 mm" in feel(cfg, "forest")


@pytest.mark.parametrize("override, words", [
    ("texture.dots.pitch_mm=0.5", "larger than"), ("texture.dots.pitch_mm=0", "above 0"),
    ("texture.dots.height_mm=0", "above 0"), ("class.forest.border_mm=-1", "border_mm"),
    ("class.forest.group=sky", "group")])
def test_wrong_numbers_are_errors_not_endless_builds(override, words):
    with pytest.raises(ValueError, match=words):
        load_config(overrides=(override,))


def test_contours_and_paths_have_a_heading_of_their_own():
    cfg = load_config()
    groups = {c: _class_row(c, cfg, {}, {})["group"] for c in ("contour", "footpath", "barrier", "tree", "forest")}
    assert groups == {"contour": "lines", "footpath": "lines", "barrier": "objects", "tree": "objects", "forest": "ground"}


def test_the_green_is_dense_and_its_border_low():
    cfg = load_config()
    dots = cfg.textures["dots"]
    assert (dots.pitch_mm, dots.size_mm, dots.edge) == (1.6, 1.2, "dome")  # small domes, "puntini sferici non cilindrici" (6 December)
    forest = cfg.classes["forest"]  # the same dots, with domes like trees on them (5 December 2026)
    assert cfg.texture("forest") == dots and forest.dome_size_mm >= 2 * dots.size_mm
    assert forest.domes_mm - dots.pitch_mm > 4  # more than 4 mm apart: blind readers tell them apart (Matsumori 2014)
    assert cfg.generalize.border_height == 0.5 and cfg.generalize.border_gap_mm == 0.0
    assert cfg.classes["open_land"].border_mm == 0.0 and cfg.generalize.texture_margin_mm == 0.0  # no border (6 December 2026)
    with pytest.raises(ValueError, match="border_height"):
        load_config(overrides=("generalize.border_height=0",))


def test_concentric_ridges_follow_the_edge_and_feel_the_same_at_any_angle():
    cfg = load_config()
    tex = cfg.textures["concentric"]
    strip = box(0, 0, 60, 6)  # a portico 6 mm wide
    areas = []
    for angle in (0, 30, 45, 80):
        turned = affinity.rotate(strip, angle, origin=(0, 0))
        areas.append(texture_geometry(turned, tex, margin_mm=0.15).area)
    assert max(areas) - min(areas) < 0.01 * max(areas)  # straight ridges would change with the angle
    ridges = texture_geometry(strip, tex, margin_mm=0.15)
    assert ridges.distance(strip.exterior) == pytest.approx(0.15, abs=0.01)  # close to the edge: the strip feels full
    across = ridges.intersection(box(29.9, -1, 30.1, 7))
    assert len(list(polygons(across))) == 5  # ridges from each side, one inside the other (0.6 every 1.2 mm), one in the middle


def test_portici_are_walked_on_with_low_fine_ridges():
    cfg = load_config()
    canopy = cfg.classes["canopy"]
    assert canopy.height_mm == 0.6 and cfg.texture("canopy").kind == "concentric"
    assert cfg.texture("canopy").height_mm == 0.6  # the whole pattern stands on the street ("profonde 0.4 almeno")
