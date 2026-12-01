"""Raised borders around textured areas, two new patterns, and patterns set number by
number (30 November 2026: "voglio customizzare le texture... voglio definire se le aree
texturizzate hanno un bordo o no"); contours and paths under their own heading."""

import tomllib

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely.geometry import box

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
    assert plain.equals(texture_geometry(AREA, cfg.textures["dots"]))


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
    text = (tmp_path / "description.txt").read_text(encoding="utf-8")
    line = next(ln for ln in text.splitlines() if ln.startswith("- prato,"))
    assert "un bordo in rilievo largo 1 mm" in line
    used = tomllib.loads((tmp_path / "settings_used.toml").read_text(encoding="utf-8"))
    assert used["class"]["open_land"]["border_mm"] == 1.0


def test_the_legend_sample_has_the_border():
    over = load_config(overrides=("class.open_land.border_mm=1",))
    plain = load_config(overrides=("class.open_land.border_mm=0",))
    with_border = next(lyr for lyr in build_legend(["open_land"], over).layers if lyr.role == "texture")
    without = next(lyr for lyr in build_legend(["open_land"], plain).layers if lyr.role == "texture")
    assert with_border.geom.intersection(texture_border(box(*with_border.geom.bounds), 0.9)).area > 30
    assert without.geom.bounds[0] > with_border.geom.bounds[0] + 0.5
    assert "bordo" in feel(over, "open_land") and "bordo" not in feel(plain, "open_land")


def test_a_pattern_set_number_by_number(tmp_path):
    settings = tmp_path / "s.toml"
    settings.write_text('[class.forest]\ntexture = { kind = "squares", pitch_mm = 4.0, size_mm = 2.0, height_mm = 0.6, '
                        'angle_deg = 0, line_mm = 0.6 }\nborder_mm = 0\n', encoding="utf-8")
    cfg = load_config(settings=(str(settings),))
    assert cfg.texture("forest").kind == "squares" and cfg.texture("forest").height_mm == 0.6
    assert "quadratini ogni 4 mm" in feel(cfg, "forest")


@pytest.mark.parametrize("override, words", [
    ("texture.dots.pitch_mm=1.0", "larger than"), ("texture.dots.pitch_mm=0", "above 0"),
    ("texture.dots.height_mm=0", "above 0"), ("class.forest.border_mm=-1", "border_mm"),
    ("class.forest.group=sky", "group")])
def test_wrong_numbers_are_errors_not_endless_builds(override, words):
    with pytest.raises(ValueError, match=words):
        load_config(overrides=(override,))


def test_contours_and_paths_have_a_heading_of_their_own():
    cfg = load_config()
    groups = {c: _class_row(c, cfg, {}, {})["group"] for c in ("contour", "footpath", "barrier", "tree", "forest")}
    assert groups == {"contour": "lines", "footpath": "lines", "barrier": "objects", "tree": "objects", "forest": "ground"}
