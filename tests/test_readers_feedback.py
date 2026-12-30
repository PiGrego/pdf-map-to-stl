"""What the blind readers asked on 5 December 2026, after touching every printed plate, and what
Gregorio decided from their words (notes/reports/2026-12-05_feedback_ciechi.md): plates made for
the nozzle and the layer height ("questo dovrebbe essere parametrico"), domes cut flat ("le spike
sono la cosa peggiore"), a groove like a labyrinth on the buildings, the forest as the meadow's
dots with domes like trees, hedges as a row of small domes, a fountain with notches, a boulder as
a pentagon, a compass rose, a scale bar in four parts, a line where the map meets the margins, a
legend with only what can be found, patterns up to the edge, an I with no bars; then, from the
close-up pictures, the obstacles' ridges one line wide with a node where they cross, and the
portici's ridges 0.8 wide and 0.8 apart, at least 0.4 high."""

import math
import re
from dataclasses import replace
from pathlib import Path

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely import affinity
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from pdf_map_to_stl import i18n, letters
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import _hold_lines, short_text
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import classes_in_model
from pdf_map_to_stl.model3d import (
    build_layers,
    build_solid,
    dome,
    notches,
    place_texture,
    standard_symbol,
    texture_geometry,
)
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, Scene

PAVED, OPEN, FOREST = (245, 220, 196), (254, 191, 80), (255, 255, 255)
BUILDING, FORBIDDEN, HEDGE, TREE, WATER = (138, 140, 142), (180, 179, 22), (8, 108, 49), (45, 180, 87), (0, 157, 221)


@pytest.fixture(autouse=True)
def italian():
    i18n.set_language("it")


def _fill(seq, rgb, geom):
    x0, y0, x1, y1 = geom.bounds
    return Primitive(seq, "fill", rgb, geom, max(x1 - x0, y1 - y0) * PT_TO_MM)


def _plate(prims, *overrides):
    """A made-up map of 100 x 100 points, printed 100 mm wide (1 mm on the plate per point). On the
    plate a point (x, y) of the page is at (x, 100 - y) above the map's bottom edge."""
    cfg = load_config(overrides=overrides)
    scene = Scene(Path("made-up.pdf"), 0, (0.0, 0.0, 100.0, 100.0), [_fill(0, PAVED, box(0, 0, 100, 100)), *prims], {})
    cfg.width_mm = 100.0
    return build_layers(build_map(scene, cfg), cfg, None, "", ()), cfg


def _on_plate(t, g):
    """A page shape where it is on the plate."""
    x0, y0, _, _ = t.map_box
    return affinity.translate(affinity.scale(g, 1, -1, origin=(50, 50)), x0, y0)


def _layer(t, cls, role):
    return next((lyr for lyr in t.layers if lyr.cls == cls and lyr.role == role), None)


# ----------------------------------------------------------------------------- the printer


def test_every_least_width_and_height_comes_from_the_nozzle_and_the_layer():
    pr = load_config().printer
    assert (pr.nozzle_mm, pr.layer_mm) == (0.4, 0.12)
    assert pr.least("dots") == 0.8  # "con un nozzle 0.4 meglio non scendere sotto features 0.8"
    assert pr.least("crosshatch") == 0.45  # "la larghezza di una traccia di default per lo 0.4"
    assert pr.least("maze") == 0.4  # a groove: "è negativo, non positivo"
    assert pr.whole(0.4) == 0.36 and pr.whole(0.6) == 0.6 and pr.whole(1.2) == 1.2
    assert pr.edge_mm == 0.24  # "un paio di volte l'altezza del layer"


def test_another_nozzle_and_layer_widen_and_round_what_does_not_fit_and_say_it():
    cfg = load_config(overrides=("print.nozzle_mm=0.6", "print.layer_mm=0.2"))
    dots = cfg.texture("open_land")
    assert dots.size_mm == 1.2 and dots.pitch_mm == 2.4  # domes: their tops and the gaps between them two nozzles wide
    assert dots.height_mm == 0.4  # 0.36 is not a whole number of 0.2 mm layers
    assert any(n.startswith("texture.dots:") and "pitch_mm 2 -> 2.4" in n and "height_mm 0.36 -> 0.4" in n
               for n in cfg.printer_notes)
    assert any(n.startswith("texture.concentric:") and "size_mm 0.6 -> 0.675" in n for n in cfg.printer_notes)
    assert load_config().printer_notes == []  # the defaults are made for 0.4 and 0.12


def test_a_dome_is_cut_flat_where_it_is_two_nozzles_wide_so_braille_is_about_048_high():
    cfg = load_config()
    pr, r = cfg.printer, cfg.braille.dot_diameter_mm / 2
    cut = pr.dome_cut(r, cfg.braille.dot_height_mm)
    assert cut == pytest.approx(0.48)  # 4 layers: "la cupola attuale tagliata"
    top = r * math.sqrt(1 - (cut / cfg.braille.dot_height_mm) ** 2)  # how wide the dome is there
    assert pr.min_raised_mm - 1e-6 <= 2 * top < pr.min_raised_mm + 0.2
    z = dome(0, 0, 0, r, cfg.braille.dot_height_mm, pr).bounding_box()
    assert z[5] == pytest.approx(0.48, abs=1e-3)
    assert pr.dome_cut(1.25, 1.2) == pytest.approx(1.08)  # a tree: cut at its last whole layer 0.8 wide


# ----------------------------------------------------------------------------- surfaces


def test_buildings_are_1_2_high_with_a_groove_like_a_labyrinth_cut_into_their_top():
    t, _ = _plate([_fill(1, BUILDING, box(20, 20, 60, 60))])
    building, groove = _layer(t, "building", "terrain"), _layer(t, "building texture", "groove")
    assert building.height_mm == 1.2 and groove is not None and groove.on == "building"
    assert groove.z0_mm == pytest.approx(1.2 - 0.36)  # 3 layers deep
    assert groove.geom.difference(building.geom).area < 1e-6
    assert not groove.geom.buffer(-0.19).is_empty and groove.geom.buffer(-0.24).is_empty  # 0.4 wide (0.57 across a bend)
    assert 0.15 < groove.geom.area / building.geom.area < 0.35  # one line every 1.6
    assert min(p.area for p in polygons(groove.geom)) > 1.5  # lines that wind, cut by the edge: no dashes


def test_the_forest_is_the_meadow_dots_with_domes_like_trees_and_no_tree_inside():
    trees = [Point(30, 50).buffer(0.9), Point(75, 50).buffer(0.9)]  # one in the meadow, one in the forest
    t, cfg = _plate([_fill(1, OPEN, box(10, 10, 50, 90)), _fill(2, FOREST, box(50, 10, 90, 90)),
                     *(_fill(3 + i, TREE, g) for i, g in enumerate(trees))])
    assert cfg.texture("forest").name == cfg.texture("open_land").name == "dots"
    domes = _layer(t, "forest domes", "domes")
    forest = _on_plate(t, box(50, 10, 90, 90))
    assert domes is not None and len(list(polygons(domes.geom))) >= 20  # one every 6 mm
    assert domes.geom.difference(forest).area < 1e-6
    assert domes.height_mm == 1.2
    tree = _layer(t, "tree", "object")
    assert tree is not None and len(list(polygons(tree.geom))) == 1  # the one in the meadow
    assert tree.geom.intersection(forest).area == 0


def test_meadow_and_forest_have_dots_up_to_the_line_between_them_with_no_gap():
    t, _ = _plate([_fill(1, OPEN, box(10, 10, 50, 90)), _fill(2, FOREST, box(50, 10, 90, 90))])
    dots = unary_union([lyr.geom for lyr in t.layers if lyr.role == "texture" and lyr.on in ("open_land", "forest")])
    seam = _on_plate(t, LineString([(50, 20), (50, 80)]))
    sx = seam.coords[0][0]
    (_, y0, _, y1) = seam.bounds
    for k in range(int((y1 - y0) / 1.6)):  # every stretch of one pitch along the line has dots
        y = y0 + 1.6 * k
        assert dots.intersects(box(sx - 1.6, y, sx + 1.6, y + 1.6)), y


def test_obstacles_have_crossed_ridges_one_line_wide_and_a_node_where_they_cross():
    for settings in (("simple",), ()):  # 0.6 high on a base 0.6 (6 December 2026), on both plates
        tex = load_config(settings=settings).texture("forbidden")
        assert (tex.kind, tex.size_mm, tex.pitch_mm, tex.node_mm, tex.edge, tex.height_mm) == ("crosshatch", 0.45, 2.0, 1.0, "sharp", 0.6)
    cfg = load_config()
    tex = cfg.texture("forbidden")
    area = box(0, 0, 20, 12)
    g = texture_geometry(area, tex, (0.0, 0.0), 0.0, to_edge=True, min_mm=cfg.printer.least(tex.kind))
    nodes = g.buffer(-0.4)  # a ridge 0.45 wide is gone, a node 1 mm across stays
    assert 30 < len(list(polygons(nodes))) < 80  # about one every 2 x 2 mm, turned by 45 degrees: 20 x 12 / 4
    plain = texture_geometry(area, replace(tex, node_mm=0.0), (0.0, 0.0), 0.0, to_edge=True, min_mm=0.45)
    assert plain.buffer(-0.35).is_empty
    plants = cfg.texture("forbidden_plants")
    assert (plants.size_mm, plants.edge, plants.saddle_mm) == (2.2, "dome", 0.6)  # what grows: soft humps, joined (14 December)


def test_portici_have_ridges_0_6_wide_0_6_apart_and_0_6_high():
    cfg = load_config()
    tex = cfg.texture("canopy")
    assert (tex.kind, tex.size_mm, tex.pitch_mm, tex.edge) == ("concentric", 0.6, 1.2, "round")  # 6 December 2026
    assert cfg.classes["canopy"].height_mm == tex.height_mm == 0.6
    strip = box(0, 0, 40, 2.4)  # a narrow portico still gets a ridge
    assert not texture_geometry(strip, tex, (0, 0), 0.0, to_edge=True, min_mm=cfg.printer.least(tex.kind)).is_empty
    ridges, smooth, use = place_texture(box(0, 0, 40, 2.5), tex, cfg)  # room for two ridges at most: ridges, not smooth
    assert use.normal == 1 and ridges.area > 20 and smooth.area < 5


# ----------------------------------------------------------------------------- symbols


def test_a_hedge_is_a_row_of_small_domes_that_touch():
    line = LineString([(10, 50), (70, 50)])
    t, cfg = _plate([Primitive(1, "stroke", HEDGE, line.buffer(0.5), 60 * PT_TO_MM, 1.0 * PT_TO_MM, lines=[line])])
    hedge = _layer(t, "hedge", "object")
    tc = cfg.classes["hedge"]
    assert tc.feel == "beads" and hedge is not None and hedge.profile == "beads"
    assert len(hedge.points) == pytest.approx(60 / tc.pitch_mm, abs=2)
    gaps = [math.dist(a, b) for a, b in zip(hedge.points, hedge.points[1:])]
    assert max(gaps) <= tc.size_mm  # they touch: no hole that feels like a way through
    assert hedge.height_mm == 1.2


def test_a_fountain_ring_has_notches_across_it():
    cfg = load_config()
    tc = cfg.classes["fountain"]
    assert (tc.size_mm, tc.notches, tc.notch_mm) == (5.0, 8, 0.8)  # "magari leggermente più piccola"
    ring = Point(0, 0).buffer(2.5, 32).difference(Point(0, 0).buffer(1.3, 32))
    cuts = notches(ring, tc).intersection(ring)
    assert len(list(polygons(cuts))) == 8
    assert all(abs(p.centroid.x) > 0.1 for p in polygons(cuts))  # none on the north-south line


def test_a_boulder_is_a_pentagon():
    cfg = load_config()
    assert cfg.classes["boulder"].shape == "pentagon" and cfg.classes["boulder"].size_mm == 4.0
    p = standard_symbol("pentagon", 10, 10, 4.0, 0.8)
    assert len(p.exterior.coords) == 6 and p.area == pytest.approx(5 / 2 * 2**2 * math.sin(2 * math.pi / 5))


def test_north_is_a_compass_rose_hollowed_like_the_bronze_one_with_an_n_on_its_tip():
    t, cfg = _plate([_fill(1, OPEN, box(10, 10, 90, 90))])  # "la rosa dei venti la voglio così" (a photo, 14 December 2026)
    star, hollows = _layer(t, "north", "north"), _layer(t, "north hollows", "groove")
    x0, y0, x1, y1 = star.geom.bounds
    assert x1 - x0 == pytest.approx(cfg.features.rose_mm, abs=0.1) and y1 - y0 == pytest.approx(cfg.features.rose_mm, abs=0.1)
    assert star.height_mm == cfg.north_height_mm and hollows.z0_mm == cfg.rose_low_mm < star.height_mm  # one height, with a floor
    assert len(list(polygons(hollows.geom))) == 8  # half of each point
    assert hollows.geom.buffer(cfg.printer.min_ridge_mm).within(star.geom)  # a rim all round them
    solid = build_solid(t)
    assert solid.slice(cfg.base_mm + 0.9).area() < solid.slice(cfg.base_mm + 0.5).area() - 0.9 * hollows.geom.area  # really cut
    n = _layer(t, "letters", "letters")
    assert [p for p in polygons(n.geom) if p.bounds[1] > y1 and x0 < p.centroid.x < x1]  # the N above the north tip
    braille = _layer(t, "braille", "braille")
    assert braille is None or not [p for p in polygons(braille.geom) if x1 < p.centroid.x < x1 + 8 and p.centroid.y > y1 - 8]


@pytest.mark.parametrize("show, box_from", [("both", 10000), ("letters", 10000), ("braille", 0)])
def test_the_north_of_the_norwegian_guidebook_in_place_of_the_rose(show, box_from):
    asked = (f"letters.show={show}", f"info.box_from_mm={box_from}")
    fills = [_fill(1, OPEN, box(10, 10, 90, 90))]
    rose, _ = _plate(fills, *asked)
    t, cfg = _plate(fills, *asked, "features.north_style=guide")
    assert (t.width_mm, t.height_mm, t.map_box) == (rose.width_mm, rose.height_mm, rose.map_box)  # the map loses nothing
    assert not [lyr for lyr in t.layers if lyr.cls == "north hollows"]
    sign = _layer(t, "north", "north")
    handle, line = sorted(polygons(sign.geom), key=lambda p: -p.area)
    x0, y0, x1, y1 = handle.bounds
    x = (x0 + x1) / 2
    assert y1 - y0 == pytest.approx(23, abs=1) and x1 - x0 == pytest.approx(10.4, abs=0.3)
    assert line.centroid.x == pytest.approx(x, abs=0.01) and line.centroid.y > (y0 + y1) / 2  # in the ring, above the handle
    assert handle.distance(line) >= 2 - 0.01
    assert not handle.intersects(LineString([(x, y0 + 2), (x, y1 + 1)]))  # open at the top, and the handle hollow
    if show == "letters":
        over = [p for p in polygons(_layer(t, "letters", "letters").geom) if p.bounds[1] > y1 and x0 < p.centroid.x < x1]
        assert len(over) == 1 and not t.braille_dots
    else:
        over = [(round(dx - x, 2), round(dy - y1, 1)) for dx, dy in t.braille_dots if dy > y1 and x0 < dx < x1]
        assert sorted({dx for dx, _ in over}) == [-1.25, 1.25] and len(over) == 4  # n: 1, 3, 4 and 5
        assert "n" in t.braille_texts
    words = "\n".join(_hold_lines(cfg, t)) + short_text(t, cfg)
    assert "anello" in words and "stella" not in words and "rosa dei venti" not in words and "north_" not in words


def test_an_older_file_with_a_north_that_is_gone_gets_the_rose(tmp_path):
    for old in ("symbol", "line", "arrow"):
        f = tmp_path / f"{old}.toml"
        f.write_text(f'[features]\nnorth_style = "{old}"\nrose_mm = 20\n', encoding="utf-8")
        assert load_config(settings=(f,)).features.north_style == "rose" and load_config(settings=(f,)).features.rose_mm == 20
        with pytest.raises(ValueError, match="guide"):
            load_config(overrides=(f"features.north_style={old}",))
    with pytest.raises(ValueError, match="north_style"):
        load_config(overrides=("features.north_style=compass",))


# The scale bar of 4 cm in four parts: tests/test_scale_bar.py


def test_a_low_line_marks_where_the_map_meets_the_margins():
    t, cfg = _plate([_fill(1, OPEN, box(10, 10, 90, 90))])
    assert cfg.features.map_edge == "margins"
    edge = _layer(t, "map edge", "edge")
    _, my0, _, my1 = t.map_box
    assert edge is not None and edge.height_mm == cfg.window_edge_height_mm
    for p in polygons(edge.geom):  # outside the map, along its top or bottom edge
        b = p.bounds
        assert b[1] >= my1 - 0.011 or b[3] <= my0 + 0.011  # reaching 0.01 into it, so the file is closed there
        assert b[3] - b[1] == pytest.approx(cfg.window_edge_mm, abs=0.011)


def test_the_legend_has_only_what_can_be_found_on_the_plate():
    t, cfg = _plate([_fill(1, OPEN, box(10, 10, 90, 60)), _fill(2, WATER, box(20, 70, 22, 72)),
                     _fill(3, FOREST, box(60, 70, 64, 74))])
    assert cfg.legend_min_area_mm2 == 9
    found = classes_in_model(t, cfg)
    assert "open_land" in found and "forest" in found  # 4 x 4 mm
    assert "water" not in found  # 2 x 2 mm: "non mettere mai nella legenda cose che non sono presenti"


def test_the_letter_i_is_one_stroke_with_no_bars():
    plain = letters._glyph("I", 10, 1.2)
    x0, _, x1, _ = plain.bounds
    assert x1 - x0 == pytest.approx(1.2, abs=0.05) and len(list(polygons(plain))) == 1
    with pytest.raises(ValueError, match="no such setting"):  # the I of Verdana, with its bars, until 17 December 2026
        load_config(overrides=("letters.style=lve",))


# ----------------------------------------------------------------------------- a build: notes and the Adjust page


@pytest.fixture(scope="module")
def other_printer(tmp_path_factory):
    out = tmp_path_factory.mktemp("printer")
    i18n.set_language("it")
    build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=out, validate=False,
                       overrides=("print.nozzle_mm=0.5",)))
    return out


@pytest.mark.slow
def test_build_notes_say_the_printer_and_what_was_fitted_to_it(other_printer):
    notes = (other_printer / "build_notes.txt").read_text(encoding="utf-8")
    assert "fatta per un ugello da 0,5 mm e strati da 0,12 mm" in notes
    assert "Adattato a questa stampante" in notes and "- texture.crosshatch: size_mm 0.45 -> 0.5625 mm" in notes


@pytest.mark.slow
def test_the_adjust_page_has_nozzle_and_layer_at_the_top(other_printer):
    html = (other_printer / "tuner.html").read_text(encoding="utf-8")
    assert re.search(r'"printer":\{"nozzle_mm":0\.5,"layer_mm":0\.12\}', html)
    assert html.index('id="nozzle"') < html.index('id="fTextures"')  # before the other choices
    assert "[print]" in html and "nozzle_mm = ${state.printer.nozzle}" in html  # into the settings it saves
