"""Fountains and wells are small closed blue rings on the map. Taken as drawn they were a
moat around white forest, 1.2 mm high, and the ground around grew into them (30 November
2026: "la fontana del Navile viene sempre non pulita"). They were full discs of water; a hollow
disc "non funziona" (3 December), so since 5 December a fountain is a little basin: a raised ring
around a hollow as deep as the water ("la proposta che hai fatto della fontanella va bene")."""

import csv

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely.geometry import LineString, Point, Polygon, box

from pdf_map_to_stl.compose import RING_NOTE, Classified, _filled_rings, build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import short_legend
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend, classes_in_model, feel
from pdf_map_to_stl.model3d import Layer, _keep_discs, _map_layers, basin, build_layers
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, load_scene

FOUNTAIN = (100.0, 215.6, 101.3, 216.9)  # the one near the crossing, on the page (mm)


def _layers(crop, *overrides):
    cfg = load_config(overrides=overrides)
    scene = load_scene(NAVILE, 0, crop, cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, scene.width_pt * PT_TO_MM * 5
    return build_layers(build_map(scene, cfg), cfg, None, "", ())


def _around(mm=8):
    x, y = (FOUNTAIN[0] + FOUNTAIN[2]) / 2, (FOUNTAIN[1] + FOUNTAIN[3]) / 2
    return (x - mm, y - mm, x + mm, y + mm)


def _water(t):
    return next(lyr for lyr in t.layers if lyr.cls == "water" and lyr.role == "terrain").geom


@pytest.mark.slow
def test_the_fountain_of_the_navile_is_a_little_basin():
    t = _layers(_around())
    (hollow,) = polygons(_water(t))
    rim = next(lyr for lyr in t.layers if lyr.cls == "fountain")
    assert rim.role == "object" and rim.height_mm == 1.2
    assert hollow.area == pytest.approx(3.14159 * 1.8**2, rel=0.02)  # 6 mm across, a rim 1.2 mm wide
    assert rim.geom.area == pytest.approx(3.14159 * (3.0**2 - 1.8**2), rel=0.02)
    assert rim.geom.intersection(hollow).area < 0.01
    for lyr in t.layers:  # nothing in the hollow: no ground, no pattern, no tree
        if lyr.cls != "water" and lyr.role in ("terrain", "object", "texture"):
            assert lyr.geom.intersection(hollow.buffer(-0.05)).area < 0.01, lyr.cls


@pytest.mark.slow
def test_the_basin_is_in_the_legend_and_the_short_text_and_water_only_there_is_not():
    t = _layers(_around(), "description.style=short")
    cfg = load_config(settings=("simple",))
    assert "fountain" in classes_in_model(t, cfg) and "water" not in classes_in_model(t, cfg)
    assert "Anello a tacche con il centro incavato: fontana." in short_legend(t, cfg)  # notches: 5 December 2026
    assert feel(cfg, "fountain") == "un anello di 5 mm, alto 1,2 mm, intorno a un incavo profondo 0,6 mm, con 8 tacche di traverso"
    legend = build_legend(["fountain"], cfg)
    hollow = next(lyr for lyr in legend.layers if lyr.cls == "water")  # the sample has its hollow
    assert hollow.height_mm == -0.6 and hollow.geom.area == pytest.approx(3.14159 * 1.3**2, rel=0.03)  # 5 mm, rim 1.2


@pytest.mark.slow
def test_the_blue_x_of_the_navile_is_the_same_little_basin():
    t = _layers((145, 158, 155.5, 167.5))  # near a playground: an X, and on its left a ring
    rims = list(polygons(next(lyr for lyr in t.layers if lyr.cls == "fountain").geom))
    assert len(rims) == 2 and len(list(polygons(_water(t)))) == 2  # nothing else is water
    assert [r.bounds[2] - r.bounds[0] for r in rims] == pytest.approx([5.5, 5.5], abs=0.6)


def test_a_larger_ring_keeps_its_size():
    rim, hollow = basin(Point(0, 0).buffer(4.0), 6.0, 1.2)
    assert hollow.area == pytest.approx(3.14159 * 2.8**2, rel=0.02) and rim.bounds[2] == pytest.approx(4.0, abs=0.01)


@pytest.mark.slow
def test_the_fountain_switched_off_is_a_hollow_disc_and_its_size_is_checked():
    t = _layers(_around(), "class.fountain.enabled=false")  # as before 5 December 2026
    assert not any(lyr.cls == "fountain" for lyr in t.layers)
    (disc,) = polygons(_water(t))
    assert disc.area == pytest.approx(3.14159 * 3.0**2, rel=0.02)
    with pytest.raises(ValueError, match="fountain"):  # a basin needs room for its hollow
        load_config(overrides=("class.fountain.size_mm=2",))
    with pytest.raises(ValueError, match="no such setting"):  # the fountain is its class (17 December 2026)
        load_config(overrides=("recognition.fill_rings_symbol=tree",))


@pytest.mark.slow
def test_the_fountain_of_the_navile_was_one_clean_disc():
    t = _layers(_around(), "class.fountain.enabled=false")
    (disc,) = polygons(_water(t))
    assert not disc.interiors and disc.area == pytest.approx(3.14159 * 3.0**2, rel=0.02)  # 1.2 mm on the page, 1:1000
    assert disc.area > 0.97 * disc.convex_hull.area
    for lyr in t.tactile_layers():
        if lyr.cls != "water":
            assert lyr.geom.intersection(disc).area < 0.02, lyr.cls


@pytest.mark.slow
def test_it_can_be_left_as_drawn():
    t = _layers(_around(), "recognition.fill_rings=[]")
    assert any(p.interiors for p in polygons(_water(t)))
    small = _layers(_around(), "recognition.fill_rings_max_mm=1.0")  # the ring is 1.2 mm
    assert any(p.interiors for p in polygons(_water(small)))


@pytest.mark.slow
def test_a_fountain_cut_by_the_window_is_filled_up_to_the_edge():
    x = (FOUNTAIN[0] + FOUNTAIN[2]) / 2
    crop = (x, FOUNTAIN[1] - 6, x + 12, FOUNTAIN[3] + 6)  # the window starts in its middle
    cfg = load_config()
    m = build_map(load_scene(NAVILE, 0, crop, cfg.smoothing.curve_step_mm), cfg)
    (disc,) = [g for cls, g in m.fountains if cls == "water" and g.area * PT_TO_MM**2 > 0.3]
    assert m.scene.area.buffer(1e-6).contains(disc)
    assert disc.area * PT_TO_MM**2 == pytest.approx(3.14159 * 0.6**2 / 2, rel=0.1)


def _stroke(coords, width=0.25, extent=1.0, cls="water", role="terrain"):
    line = LineString(coords)
    p = Primitive(1, "stroke", (0, 157, 221), line.buffer(width / 2 / PT_TO_MM), extent, width, lines=[line])
    return Classified(p, cls, "3xx water", role, cls)


CIRCLE = list(Point(0, 0).buffer(1.4, 16).exterior.coords)
SQUARE = list(box(-1, -1, 1, 1).exterior.coords)
PATHS = {"circle": (CIRCLE, True), "square": (SQUARE, True), "open line": (CIRCLE[:40], False),
         "a bent pond": ([(0, 0), (3, 0), (3, 1), (1, 1), (1, 3), (0, 3), (0, 0)], False)}


@pytest.mark.parametrize("name", PATHS)
def test_only_small_closed_rings_are_filled(name):
    coords, filled = PATHS[name]
    cfg = load_config()
    (c,) = _filled_rings([_stroke(coords)], cfg)
    assert c.isom.endswith(RING_NOTE) is filled
    assert (not any(p.interiors for p in polygons(c.prim.geom))) or not filled
    for other in (_stroke(coords, extent=2.5), _stroke(coords, cls="barrier", role="object")):  # too large; not water
        assert _filled_rings([other], cfg) == [other]


def test_the_ground_and_trees_give_way_and_walls_stay():
    cfg = load_config()
    disc = Point(0, 0).buffer(3)
    layers = [Layer("water", "terrain", -0.6, Polygon()), Layer("open_land", "terrain", 0.6, box(-9, -9, 9, 9)),
              Layer("tree", "object", 1.8, Point(2, 0).buffer(1.25)), Layer("barrier", "object", 1.8, box(-9, -0.5, 9, 0.5))]
    out = {lyr.cls: lyr.geom for lyr in _keep_discs(layers, [("water", disc)], cfg)}
    assert out["water"].equals(disc)
    assert out["open_land"].intersection(disc).area == pytest.approx(0, abs=1e-6)
    assert "tree" not in out or out["tree"].intersection(disc).area == pytest.approx(0, abs=1e-6)
    assert out["barrier"].intersection(disc).area > 5


@pytest.mark.slow
def test_a_build_says_so_stays_closed_and_still_agrees_with_the_map(tmp_path):
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM))
    assert r["stl"]["open_edges"] == 0 and not any(p.get("open_edges") for p in r["parts"])
    assert r["validation"]["metrics"]["accuracy"] > 0.995
    assert "recognition.fill_rings" in (tmp_path / "build_notes.txt").read_text(encoding="utf-8")
    with (tmp_path / "symbols.csv").open(encoding="utf-8-sig", newline="") as f:
        assert any(RING_NOTE in row["isom"] for row in csv.DictReader(f))


def test_a_wrong_size_is_an_error():
    with pytest.raises(ValueError, match="fill_rings_max_mm"):
        load_config(overrides=("recognition.fill_rings_max_mm=-1",))


@pytest.mark.slow
def test_map_layers_are_untouched_without_fountains():
    cfg = load_config()
    scene = load_scene(NAVILE, 0, (84, 204, 90, 210), cfg.smoothing.curve_step_mm)
    cfg.width_mm = 60.0
    m = build_map(scene, cfg)
    assert m.discs == []
    layers = _map_layers(m, cfg, scene.page_rect, cfg.width_mm / scene.width_pt, box(0, 0, 60, 60))
    assert _keep_discs(layers, m.discs, cfg) == layers
