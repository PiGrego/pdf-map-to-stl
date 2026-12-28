"""Tactile readability: generalisation, checks, textures, legend and model features."""

from pathlib import Path

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely.geometry import GeometryCollection, LineString, MultiPolygon, Point, box

from pdf_map_to_stl.config import Texture, load_config
from pdf_map_to_stl.generalize import generalize
from pdf_map_to_stl.legend import build_legend, classes_in_model
from pdf_map_to_stl.model3d import Layer, TactileModel, _clip_layer, build_solid, texture_geometry
from pdf_map_to_stl.pipeline import BuildOptions, build, plate_ahead
from pdf_map_to_stl.tactile_check import check_model


def model(layers, w=60.0, h=40.0):
    return TactileModel(w, h, 2.0, 1.0, layers, box(0, 0, w, h), (0.0, 0.0, w, h))


@pytest.fixture
def cfg():
    return load_config()


# ----------------------------------------------------------------------------- checks


def test_check_flags_a_thin_raised_strip(cfg):
    t = model([Layer("building", "terrain", 3.0, box(10, 10, 30, 10.5)),
               Layer("paved", "terrain", 0.0, box(0, 0, 60, 40).difference(box(10, 10, 30, 10.5)))])
    s = check_model(t, cfg).summary
    assert s["thin_parts"]["by_class"] == {"building": 1}
    assert not s["ok"]


def test_check_flags_a_narrow_passage_between_buildings(cfg):
    buildings = box(10, 10, 20, 30).union(box(21.5, 10, 30, 30))  # 1.5 mm passage
    t = model([Layer("building", "terrain", 3.0, buildings)])
    assert check_model(t, cfg).summary["narrow_gaps"]["count"] == 1


def test_check_flags_touching_areas_that_feel_the_same():
    # paved and building are both smooth; at 0 and 0.3 mm they would feel the same.
    cfg = load_config(overrides=("class.building.texture=none",))  # a groove on them since 5 December 2026
    t = model([Layer("paved", "terrain", 0.0, box(0, 0, 30, 40)),
               Layer("building", "terrain", 0.3, box(30, 0, 60, 40))])
    pairs = check_model(t, cfg).summary["low_steps"]["pairs"]
    assert [(p["a"], p["b"]) for p in pairs] == [("paved", "building")]


def test_a_line_left_by_the_cut_to_the_plate_does_not_stop_the_build():
    # A piece that only touches the plate's edge from outside leaves a line when the layer is
    # cut to the plate. With smooth green and smooth portici, equally high and side by side,
    # that line stopped the build (2 December 2026). The cut keeps only areas, and the check
    # copes with a line anyway; the two areas are still told to feel the same.
    cfg = load_config(overrides=("class.open_land.texture=none", "class.canopy.texture=none"))
    plate = box(0, 0, 60, 40)
    green = Layer("open_land", "terrain", 0.6, box(0, 0, 30, 40))
    portici = _clip_layer(Layer("canopy", "terrain", 0.6, MultiPolygon([box(30, 0, 50, 40), box(60, 10, 62, 20)])), plate)
    assert portici.geom.geom_type in ("Polygon", "MultiPolygon")
    with_line = Layer("canopy", "terrain", 0.6, GeometryCollection([box(30, 0, 50, 40), LineString([(60, 10), (60, 20)])]))
    for canopy in (portici, with_line):
        pairs = check_model(model([green, canopy]), cfg).summary["low_steps"]["pairs"]
        assert [(p["a"], p["b"]) for p in pairs] == [("open_land", "canopy")]


def test_a_texture_makes_equal_heights_distinguishable(cfg):
    # open land (dots) and forest (the same dots, with domes like trees on them) at the same height still feel different.
    t = model([Layer("open_land", "terrain", 0.5, box(0, 0, 30, 40)),
               Layer("forest", "terrain", 0.5, box(30, 0, 60, 40))])
    assert check_model(t, cfg).summary["low_steps"]["count"] == 0


def test_check_flags_an_object_hidden_in_higher_ground(cfg):
    t = model([Layer("building", "terrain", 3.0, box(0, 0, 60, 40)),
               Layer("tree", "object", 2.0, Point(30, 20).buffer(1.5))])
    assert check_model(t, cfg).summary["hidden_objects"]["by_class"] == {"tree": 1}


# ----------------------------------------------------------------------------- generalisation


def test_generalize_keeps_the_tiling_and_absorbs_slivers(cfg):
    paved = box(0, 0, 60, 40).difference(box(10, 10, 50, 30))
    lawn = box(10, 10, 50, 30).difference(box(29.9, 10, 30.1, 30))  # 0.2 mm artefact strip
    sliver = box(29.9, 10, 30.1, 30)
    terrain = {"paved": paved, "open_land": lawn, "forest": sliver}
    heights = {"paved": 0.0, "open_land": 0.5, "forest": 1.0}
    out, _, rep = generalize(terrain, heights, {}, cfg)
    assert "forest" not in out  # the strip was an artefact
    assert rep.slivers_moved >= 1
    assert sum(g.area for g in out.values()) == pytest.approx(60 * 40, rel=1e-6)


def test_generalize_opens_a_narrow_passage(cfg):
    buildings = box(10, 10, 20, 30).union(box(21.5, 10, 30, 30))
    paved = box(0, 0, 60, 40).difference(buildings)
    out, _, rep = generalize({"building": buildings, "paved": paved}, {"building": 3.0, "paved": 0.0}, {}, cfg)
    assert rep.passages_opened >= 1
    passage = box(15, 15, 25, 25).difference(out["building"])
    assert passage.bounds[2] - passage.bounds[0] >= cfg.tactile.min_gap_mm * 0.9


def test_generalize_merges_double_walls_but_not_trees(cfg):
    walls = box(0, 0, 40, 1).union(box(0, 2.5, 40, 3.5))  # 1.5 mm apart
    trees = Point(10, 10).buffer(1).union(Point(12.5, 10).buffer(1))
    _, objs, rep = generalize({}, {}, {"barrier": walls, "tree": trees}, cfg)
    assert objs["barrier"].geom_type == "Polygon"
    assert objs["tree"].geom_type == "MultiPolygon"
    assert rep.objects_merged == {"barrier": 1}


# ----------------------------------------------------------------------------- textures, legend, solid


def test_dot_texture_stays_inside_the_area():
    area = box(0, 0, 20, 10)
    dots = texture_geometry(area, Texture("dots", pitch_mm=3.0, size_mm=1.2))
    assert area.buffer(-0.5).contains(dots)
    assert len(dots.geoms) >= 12


def test_line_texture_is_ridges():
    ridges = texture_geometry(box(0, 0, 20, 20), Texture("lines", pitch_mm=3.0, size_mm=1.0))
    assert 5 <= len(ridges.geoms) <= 12


def test_legend_has_one_sample_per_class_and_prints(cfg):
    t = model([Layer("open_land", "terrain", 0.5, box(0, 0, 30, 40)),
               Layer("building", "terrain", 3.0, box(30, 0, 60, 40)),
               Layer("barrier", "object", 3.5, box(5, 5, 50, 6))])
    legend = build_legend(classes_in_model(t, cfg), cfg)
    assert {lyr.cls for lyr in legend.tactile_layers()} == {"open_land", "building", "barrier"}
    assert len(legend.braille_dots) > 10
    solid = build_solid(legend)
    assert solid.genus() == 0 and str(solid.status()).endswith("NoError")


# ----------------------------------------------------------------------------- whole build


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("built")
    return out, build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=out, validate=False))


@pytest.mark.slow
def test_model_has_a_compass_rose_and_braille_title(built):
    _, r = built
    assert any(lyr["class"] == "north" and lyr["parts"] == 1 for lyr in r["layers"])  # one star, at one height (14 December 2026)
    assert any(lyr["class"] == "north hollows" and lyr["parts"] == 8 for lyr in r["layers"])  # half of each point hollowed out
    assert r["model"]["braille_title"].replace(" / ", " ").startswith("Navile 1:")  # the file name, short
    _, y0, _, y1 = r["model"]["map_box_mm"]
    assert 0 == y0 and y1 < r["model"]["height_mm"]  # a margin above the map; none below without coordinates (5 December 2026)
    ahead = plate_ahead(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=Path("out")))  # page 1 knew it before the build
    assert ahead["strips"] == pytest.approx((r["model"]["height_mm"] - y1, y0), abs=0.01)
    assert r["legend_stl"]["genus"] == 0


@pytest.mark.slow
def test_description_tells_how_to_hold_the_model(built):
    out, _ = built
    text = (out / "description.txt").read_text(encoding="utf-8")
    assert "In alto a destra c'è una rosa dei venti, una stella" in text and "con sopra una N in nero" in text
    assert "LEGENDA" in text and "CONTROLLO TATTILE" in (out / "build_notes.txt").read_text(encoding="utf-8")


@pytest.mark.slow
def test_generalisation_leaves_few_problems_on_the_sample(built):
    _, r = built
    c = r["tactile_check"]
    assert c["low_steps"]["count"] == 0
    assert c["thin_parts"]["count"] < 60  # 164 before generalisation
    # Areas and barriers (what generalisation changes); trees are point symbols left
    # unmerged on purpose, and at 120 mm (about 1:2100) rows of trees are too dense, as
    # are the narrow strips of portici (canopy).
    not_trees = sum(n for cls, n in c["narrow_gaps"]["by_class"].items() if cls not in ("tree", "canopy"))
    assert not_trees < 15  # 72 before generalisation


@pytest.mark.slow
def test_test_tile_has_no_title_strip(tmp_path):
    r = build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=tmp_path, region_mm=(40, 30, 70, 50), validate=False))
    assert r["model"]["braille_title"] == ""
    assert r["model"]["height_mm"] == pytest.approx(20)


@pytest.mark.slow
def test_tiling_is_unchanged_by_generalisation(built):
    _, r = built
    terrain_area = sum(lyr["area_mm2"] for lyr in r["layers"] if lyr["role"] == "terrain")
    x0, y0, x1, y1 = r["model"]["map_box_mm"]
    corner = r["tactile_check"]["orientation_corner_mm"]
    assert terrain_area == pytest.approx((x1 - x0) * (y1 - y0) - corner**2 / 2, rel=2e-3)


def test_a_stream_met_by_a_street_does_not_run_beside_it():
    """Between two woods the street and the stream it meets are one narrow gap: the stream, the larger, filled all of it, and
    the plate had water along the street (28 December 2026)."""
    cfg = load_config()
    street, stream = box(0, 10, 40, 11), box(19, -60, 21, 10)
    ground = {"forest": box(0, -60, 40, 30).difference(street).difference(stream), "paved": street, "water": stream}
    out, _, rep = generalize(ground, {c: cfg.classes[c].height_mm for c in ground}, {}, cfg)
    assert rep.passages_opened == 1 and out["water"].intersection(box(0, 5, 15, 16)).area == 0
    _, y0, _, y1 = out["paved"].intersection(box(2, 0, 15, 20)).bounds
    assert y1 - y0 == pytest.approx(3, abs=0.2)  # the street is as wide as a finger needs
