"""Textures as they come out on the map (29 November 2026): pieces too narrow for their
texture get a smaller pattern or stand at the full height of their class; the legend, the
description and the tactile check say what the reader will feel; test tiles line up; and
every STL is closed, also for slicers that weld nearby corners."""

import numpy as np
import pytest
from sample_map import CROP_MM, NAVILE, ROOT, TEST_WIDTH_MM
from shapely import affinity
from shapely.geometry import box
from shapely.ops import unary_union

from pdf_map_to_stl import i18n
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import Texture, load_config
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend, feel
from pdf_map_to_stl.model3d import (
    Layer,
    TactileModel,
    TextureUse,
    build_layers,
    open_edges,
    place_texture,
    scaled_texture,
    texture_geometry,
)
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import load_scene
from pdf_map_to_stl.tactile_check import check_model

RINGS = Texture("rings", pitch_mm=4.0, size_mm=2.4, height_mm=0.5, line_mm=0.6)


@pytest.fixture(autouse=True)
def italian():
    i18n.set_language("it")


def config(*overrides, path=None):
    return load_config(path, overrides=list(overrides))


def navile_model(cfg, region=None):
    scene = load_scene(NAVILE, crop_mm=CROP_MM, curve_step_mm=cfg.smoothing.curve_step_mm)
    m = build_map(scene, cfg)
    cfg.width_mm = TEST_WIDTH_MM
    return build_layers(m, cfg, region, title="")


@pytest.fixture(scope="module")
def navile():
    cfg = config()
    return cfg, navile_model(cfg)


# ----------------------------------------------------------------------------- narrow pieces


def test_a_smaller_pattern_keeps_its_height_and_stays_printable():
    dots = Texture("dots", pitch_mm=3.0, size_mm=1.2, height_mm=0.5)
    small = scaled_texture(dots, 0.6, 0.8)
    assert small.size_mm == pytest.approx(0.8)  # 0.72 would be too thin to print
    assert small.pitch_mm >= small.size_mm + 0.8  # and so would the gap
    assert small.height_mm == dots.height_mm  # the height still tells the class
    assert scaled_texture(dots, 1.0, 0.8) == dots


def test_a_narrow_strip_gets_a_smaller_pattern_inside_it():
    strip = box(0, 0, 2.8, 30)  # too narrow for 2.4 mm rings kept 0.3 mm from the edge
    assert texture_geometry(strip, RINGS).is_empty
    tex, smooth, use = place_texture(strip, RINGS, config())
    assert (use.pieces, use.normal, use.fitted, use.smooth) == (1, 0, 1, 0)
    assert smooth.is_empty and not tex.is_empty
    assert strip.contains(tex)
    assert use.smallest_scale < 1
    assert use.shown(0.8).size_mm < RINGS.size_mm  # the legend shows the pattern that is there


def test_a_strip_too_narrow_for_any_pattern_stays_smooth():
    tex, smooth, use = place_texture(box(0, 0, 1.0, 30), RINGS, config())
    assert tex.is_empty and use.smooth == 1 and use.fitted == 0
    assert smooth.area == pytest.approx(30.0)
    assert use.shown() is None


def test_lowered_is_the_old_behaviour():
    _, smooth, use = place_texture(box(0, 0, 2.8, 30), RINGS, config("generalize.narrow_texture=lowered"))
    assert use.fitted == 0 and use.smooth == 1 and not smooth.is_empty


def test_a_wrong_narrow_texture_value_is_an_error():
    with pytest.raises(ValueError, match="narrow_texture"):
        config("generalize.narrow_texture=tiny")


def test_no_forest_piece_is_left_smooth_and_lowered(navile):
    cfg, t = navile
    use = t.textures["forest"]
    assert use.pieces == use.normal + use.fitted + use.smooth
    assert use.normal > 0  # patterns go on up to the edge (5 December 2026): narrow pieces are cut, not fitted
    forest = next(lyr for lyr in t.layers if lyr.cls == "forest")
    rings = next(lyr for lyr in t.layers if lyr.cls == "forest texture")
    # Every piece has rings, or is covered from the area height to the full class height; not the slivers narrower than
    # two nozzles, which stay low: raised, they were points (6 December 2026).
    least = cfg.printer.min_raised_mm / 2
    assert all(p.intersects(rings.geom) for p in polygons(forest.geom) if not p.buffer(-least).is_empty)
    assert rings.height_mm == pytest.approx(cfg.classes["forest"].height_mm)


def test_lowered_pieces_are_a_problem_for_the_check():
    cfg = config("generalize.narrow_texture=lowered")
    t = navile_model(cfg)
    s = check_model(t, cfg).summary
    assert s["smooth_textures"]["lowered"] > 0
    assert not s["ok"]


# ----------------------------------------------------------------------------- what the texts say


def test_legend_and_check_use_the_textures_that_are_there():
    cfg = config("class.canopy.texture=stripes")  # the portici as they were: ridges
    t = TactileModel(60, 40, 2.0, 1.0, [Layer("paved", "terrain", 0.0, box(0, 0, 30, 40)),
                                         Layer("canopy", "terrain", 0.0, box(30, 0, 60, 40))],
                     box(0, 0, 60, 40), (0.0, 0.0, 60, 40))
    stripes = cfg.texture("canopy")
    assert check_model(t, cfg).summary["low_steps"]["count"] == 0  # as set, the stripes tell them apart
    t.textures = {"canopy": TextureUse(stripes, pieces=1, smooth=1, smooth_area_mm2=1200.0, smooth_at="full", flat=True)}
    pairs = check_model(t, cfg).summary["low_steps"]["pairs"]
    assert [{p["a"], p["b"]} for p in pairs] == [{"canopy", "paved"}]  # as built, they feel the same
    legend = build_legend(["paved", "canopy"], cfg, textures=t.textures)
    assert not any(lyr.cls == "canopy texture" for lyr in legend.layers)
    assert i18n.t("legend.smooth") in feel(cfg, "canopy", t.textures)


@pytest.fixture(scope="module")
def navile_build(tmp_path_factory):
    out = tmp_path_factory.mktemp("textures")
    return out, build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=out, validate=False))


def test_description_says_where_the_pattern_is_smaller(navile_build):
    out, r = navile_build
    text = (out / "description.txt").read_text(encoding="utf-8")
    assert "generalize.narrow_texture" in (out / "build_notes.txt").read_text(encoding="utf-8")
    forest_line = next(ln for ln in text.splitlines() if ln.startswith("- bosco,"))
    assert "alcuni pezzi molto stretti sono lisci" in forest_line  # the pattern runs to the edge: none is smaller
    assert r["textures"]["forest"]["smooth"] > 0  # report.json has the counts


def test_detailed_config_keeps_its_level_0_textures():
    cfg = config(path=ROOT / "config" / "isom_detailed.toml")
    t = navile_model(cfg, region=(20, 20, 60, 50))
    canopy = [lyr for lyr in t.layers if lyr.cls == "canopy texture"]
    assert canopy and canopy[0].z0_mm == 0.0  # the dots stand on the flat canopy
    assert not t.textures["canopy"].flat


# ----------------------------------------------------------------------------- test tiles


def _textures(t: TactileModel):
    return unary_union([lyr.geom for lyr in t.layers if lyr.role == "texture"])


def test_test_tiles_line_up():
    # "lowered": only the patterns on the map's grid (no fitted patterns, no raised smooth pieces).
    lowered = ("generalize.narrow_texture=lowered", "generalize.object_clear_mm=0",  # the trees would leave little of it here
               "class.canopy.texture=stripes")
    a = navile_model(config(*lowered), region=(70, 40, 111, 80))  # open land, forest, canopy
    b = navile_model(config(*lowered), region=(71, 40, 111, 80))  # starts 1 mm to the right on the map
    inner = box(4, 3, 38, 37)  # away from the tile edges, where generalisation differs
    tex_a = _textures(a).intersection(inner)
    tex_b = affinity.translate(_textures(b), 1, 0)
    assert tex_a.area > 20
    assert tex_a.intersection(tex_b).area / tex_a.area >= 0.95


# ----------------------------------------------------------------------------- closed files


def test_corners_a_slicer_welds_count_as_one():
    tetra = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]], dtype=float)
    faces = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
    tri = tetra[np.array(faces)]
    assert open_edges(tri) == 0
    tri[2, 0] += 5e-6  # one corner of one triangle, a hair away from the others
    assert open_edges(tri) == 0  # welded, as a slicer does


def test_every_part_is_closed_at_1_to_1000(tmp_path):
    # At 1:1000 the base used to have 4 edges shared by 4 faces once nearby corners were welded.
    r = build(BuildOptions(NAVILE, crop_mm=CROP_MM, scale=1000, out=tmp_path, validate=False))
    files = [r["stl"], r["legend_stl"], *r["parts"], *r["legend_parts"]]
    assert all(f["open_edges"] == 0 for f in files), [f.get("file") for f in files if f["open_edges"]]
    assert not [w for w in r["warnings"] if "bordi aperti" in w or "open edges" in w]
