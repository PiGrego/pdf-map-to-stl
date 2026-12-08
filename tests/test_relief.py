"""Slopes (relief.py): bands between contour lines, terraces or a smooth surface, and lifting the model."""

from pathlib import Path

import numpy as np
import pytest
from manifold3d import Manifold
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely.geometry import LineString, Polygon, box

from pdf_map_to_stl import model3d
from pdf_map_to_stl.compose import Classified, MapModel
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.model3d import LIFT_CUT_MM, Layer, TactileModel, drape, lift
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.relief import clip_relief, find_relief, smooth_surface
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, Scene

MM = 1 / PT_TO_MM


def _stroke(line: LineString) -> Classified:
    p = Primitive(0, "stroke", (207, 117, 24), line.buffer(0.1), 10.0, width_mm=0.26, lines=[line])
    return Classified(p, "contour", "101", "ignore", "contour")


def _slope(*extra) -> MapModel:
    """A 100 x 60 mm window: water at the bottom, contour lines at 20 and 40 mm."""
    window = box(0, 0, 100 * MM, 60 * MM)
    water = Classified(Primitive(0, "fill", (0, 157, 221), box(0, 0, 100 * MM, 8 * MM), 100.0), "water", "301",
                       "terrain", "water")
    lines = [_stroke(LineString([(0, y * MM), (100 * MM, y * MM)])) for y in (20, 40)]
    scene = Scene(Path("synthetic.pdf"), 0, window.bounds, [], {}, window)
    return MapModel(scene, [water, *lines, *extra], {}, {}, "forest")


def _levels(relief) -> list[int]:
    return [lv for _, lv in sorted(relief.bands, key=lambda b: b[0].centroid.y)]


def test_the_ground_rises_away_from_the_water():
    r = find_relief(_slope(), load_config())
    assert _levels(r) == [0, 1, 2] and r.levels == 2


def test_a_slope_tick_says_where_the_ground_falls():
    tick = _stroke(LineString([(50 * MM, 40 * MM), (50 * MM, 41 * MM)]))  # on the 40 mm line, pointing up
    assert _levels(find_relief(_slope(tick), load_config())) == [0, 1, 0]


def test_a_gap_in_a_contour_line_is_closed():
    gap = [_stroke(LineString([(0, 30 * MM), (45 * MM, 30 * MM)])), _stroke(LineString([(52 * MM, 30 * MM), (100 * MM, 30 * MM)]))]
    m = _slope()
    m.items = [m.items[0], *gap]  # one contour line, broken where a path crosses it
    assert _levels(find_relief(m, load_config())) == [0, 1]


def _on_edge(a, b, y):
    """The point of the edge from a to b (page mm) at height y, in PDF points."""
    t = (y - a[1]) / (b[1] - a[1])
    return np.array([a[0] + t * (b[0] - a[0]), y]) * MM


@pytest.mark.parametrize("hair_pt", [1e-3, -1e-3, 5e-3, -5e-3])
def test_a_contour_a_hair_from_the_edge_still_splits_the_window(hair_pt):
    # A window drawn as a polygon; the contour lines end a hair inside (+) or outside (-) its slanted edges, as
    # they do after the cut: the Giardini Margherita lost two of their three steps that way (6 December 2026).
    corners = [(0, 0), (100, 3), (97, 60), (2, 58)]
    window = Polygon([(x * MM, y * MM) for x, y in corners])
    lines = []
    for y in (20, 40):
        left, right = _on_edge(corners[0], corners[3], y), _on_edge(corners[1], corners[2], y)
        u = (right - left) / np.hypot(*(right - left))
        lines.append(_stroke(LineString([tuple(left + u * hair_pt), tuple(right - u * hair_pt)])))
    water = Classified(Primitive(0, "fill", (0, 157, 221), box(10 * MM, 4 * MM, 90 * MM, 10 * MM), 100.0), "water", "301",
                       "terrain", "water")
    m = MapModel(Scene(Path("synthetic.pdf"), 0, window.bounds, [], {}, window), [water, *lines], {}, {}, "forest")
    assert _levels(find_relief(m, load_config())) == [0, 1, 2]


def test_without_water_there_is_no_relief():
    m = _slope()
    m.items = m.items[1:]
    r = find_relief(m, load_config())
    assert not r.bands and "water" in r.note


def test_lift_raises_one_side_and_fills_under_it():
    plate = Manifold.cube((100, 60, 2))
    lifted = lift(plate, [(box(0, 30, 100, 60), 0.8)], fill=True)
    assert lifted.bounding_box()[5] == pytest.approx(2.8)
    assert lifted.volume() == pytest.approx(100 * 60 * 2 + 100 * 30 * 0.8, rel=1e-6)
    two = lift(Manifold.cube((100, 80, 2)), [(box(0, 0, 100, 30), 1.2), (box(0, 30, 100, 60), 2.4)], fill=True)
    assert len(two.decompose()) == 1 and two.genus() == 0  # the bottom of the plate is not a separate body
    part = Manifold.cube((10, 10, 1)).translate((0, 40, 1.5))  # a part standing on the lifted side
    assert lift(part, [(box(0, 30, 100, 60), 0.8)], fill=False).bounding_box()[2] == pytest.approx(2.3)
    assert LIFT_CUT_MM < 0.4  # below every recess floor


@pytest.mark.slow
def test_relief_on_a_flat_map_says_why_it_is_not_shown(tmp_path):
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, region_mm=(0, 0, 30, 30),
                           validate=False, overrides=("relief.enabled=true",)))
    assert r["relief"]["levels"] == 0 and r["relief"]["note"]
    assert r["stl"]["genus"] == 0 and r["stl"]["open_edges"] == 0
    assert "PENDENZE" in (tmp_path / "build_notes.txt").read_text(encoding="utf-8")  # why, for whoever builds it
    assert "PENDENZE" not in (tmp_path / "description.txt").read_text(encoding="utf-8")  # nothing to feel: not said (7 December 2026)


# Smooth slopes (relief.shape = "smooth"): a model 100 x 60 mm, water at the bottom, contour
# lines at 20 and 40 mm, 1.2 mm a contour.
BANDS = [(box(0, 0, 100, 20), 0.0), (box(0, 20, 100, 40), 1.2), (box(0, 40, 100, 60), 2.4)]
WATER = box(0, 0, 100, 8)


def _heights(surface, ys):
    return surface.at(np.full(len(ys), 50.0), np.array(ys, float))


def test_the_smooth_surface_passes_through_the_contour_lines():
    s = smooth_surface(BANDS, box(0, 0, 100, 60), WATER, round_mm=0)
    water, line1, mid, line2, top = _heights(s, [4, 20, 30, 40, 55])
    assert water == pytest.approx(0, abs=1e-6)  # water is flat, at its band's height
    assert line1 == pytest.approx(1.2, abs=0.05) and line2 == pytest.approx(2.4, abs=0.05)
    assert mid == pytest.approx(1.8, abs=0.05)  # halfway between two lines, halfway up
    assert top == pytest.approx(2.4, abs=1e-6)  # above the last line the map says no more: flat
    assert np.all(np.diff(_heights(s, np.linspace(8, 40, 50))) > 0)  # it rises evenly, no steps


def test_rounding_keeps_water_flat_and_the_heights_within_the_steps():
    s = smooth_surface(BANDS, box(0, 0, 100, 60), WATER, round_mm=6)
    assert np.allclose(_heights(s, [1, 4, 7.5]), 0)
    assert s.top <= 2.4 + 1e-6 and s.heights.min() >= 0
    assert np.all(np.diff(_heights(s, np.linspace(10, 38, 30))) > 0)


def test_drape_makes_one_closed_body_that_follows_the_ground():
    s = smooth_surface(BANDS, box(0, 0, 100, 60), WATER, round_mm=4)
    plate = Manifold.cube((100, 80, 2))  # the map, and a margin above it (y 60-80) that stays flat
    tree = Manifold.cube((4, 4, 1.2)).translate((48, 28, 2))
    margin_dot = Manifold.cube((2, 2, 0.6)).translate((50, 70, 2))
    pond = Manifold.cube((10, 4, 0.6)).translate((20, 2, 1.4))  # recessed water
    d = drape(plate + tree + margin_dot - pond, s)
    assert d.status().name == "NoError" and len(d.decompose()) == 1 and d.genus() == 0
    assert d.bounding_box()[2] == pytest.approx(0)  # the bottom stays flat on the table
    assert drape(plate, s).bounding_box()[5] == pytest.approx(2 + 2.4, abs=0.05)
    assert d.trim_by_plane((0, 1, 0), 60.5).bounding_box()[5] == pytest.approx(2.6)  # the margin: not lifted
    ground_at_tree = float(_heights(s, [31])[0])  # the highest corner of the probe below
    tree_top = (d ^ Manifold.cube((2, 2, 20)).translate((49, 29, 0))).bounding_box()[5]
    assert tree_top == pytest.approx(2 + 1.2 + ground_at_tree, abs=0.02)
    assert d.volume() > (plate + tree + margin_dot - pond).volume()  # the space under the slope is filled


def test_a_definition_that_cannot_fit_is_not_draped(monkeypatch):
    # Draping only adds triangles; draping the whole Giardini Margherita at full definition (22 million triangles)
    # needed more memory than the computer had (6 December 2026). Too large before it: the next definition.
    t = TactileModel(100, 80, 2.0, 1.0, [Layer("open_land", "terrain", 0.6, box(0, 0, 100, 60))], box(0, 0, 100, 80),
                     (0.0, 0.0, 100, 60))
    t.surface = smooth_surface(BANDS, box(0, 0, 100, 60), WATER, round_mm=4)
    draped = []
    real = model3d.drape
    monkeypatch.setattr(model3d, "drape", lambda solid, surface: draped.append(surface.mesh_mm) or real(solid, surface))
    flat = model3d.flat_solid(t).num_tri()
    _, how = model3d.solid_within(t, flat - 1)
    assert how["level"] == len(model3d.DEFINITIONS) - 1  # the last definition is kept anyway...
    assert draped == [t.surface.mesh_mm * model3d.DEFINITIONS[-1][1]]  # ...and it is the only one draped
    draped.clear()
    solid, how = model3d.solid_within(t, 0)  # no limit: as before, the full definition, draped
    assert how["level"] == 0 and len(draped) == 1 and solid.bounding_box()[5] == pytest.approx(2 + 0.6 + 2.4, abs=0.05)


def test_a_window_keeps_the_slope_direction_of_the_whole_map():
    tick = _stroke(LineString([(50 * MM, 40 * MM), (50 * MM, 41 * MM)]))  # above 40 mm the ground falls
    whole = find_relief(_slope(tick), load_config())
    piece = clip_relief(whole, box(0, 25 * MM, 100 * MM, 60 * MM))  # no water and no tick in this piece
    assert [lv for _, lv in sorted(piece.bands, key=lambda b: b[0].centroid.y)] == [1, 0]


def test_a_piece_of_the_map_slopes_as_the_whole_map_does():
    piece = box(0, 0, 100, 30)  # only the water and the lowest band are shown...
    s = smooth_surface(BANDS, box(0, 0, 100, 60), WATER, round_mm=0, show=piece)
    alone = smooth_surface([(g.intersection(piece), z) for g, z in BANDS[:2]], piece, WATER, round_mm=0)
    assert s.area.equals(piece) and s.top == pytest.approx(1.8, abs=0.1)  # ...but rise towards the next line
    assert alone.top == pytest.approx(1.2, abs=1e-6)  # cut first, the piece goes flat past its last line
    upper = smooth_surface(BANDS, box(0, 0, 100, 60), WATER, round_mm=0, show=box(0, 30, 100, 60))
    assert upper.heights.min() == 0 and upper.top == pytest.approx(2.4 - 1.8, abs=0.1)  # lowered: no wall at its edge


@pytest.mark.parametrize("setting", ["relief.shape=hills", "relief.round_mm=-1", "relief.mesh_mm=0",
                                     "relief.context_mm=[1,2,3]"])
def test_wrong_slope_settings_are_refused(setting):
    with pytest.raises(ValueError):
        load_config(overrides=("relief.enabled=true", setting))


def test_slopes_are_off_and_when_asked_smooth_4_8_mm_a_contour():
    r = load_config().relief  # as on the Giardini plates the readers liked ("è venuto bene ... 4.8", 6 December 2026)
    assert not r.enabled and r.context_mm == ()
    assert (r.shape, r.step_mm) == ("smooth", 4.8)
