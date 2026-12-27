"""A free space between the ridges of the forbidden areas and their edge: "un minimo di padding tra le strisce e il bordo"
(blind readers, 6 December 2026), ``class.NAME.texture_gap_mm``."""

import numpy as np
import pytest
import shapely
from sample_map import NAVILE
from shapely import affinity
from shapely.geometry import LineString, box
from shapely.ops import unary_union

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config, settings_dict, to_toml
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend
from pdf_map_to_stl.model3d import NET_CELLS, FreeSpace, build_layers, place_texture, texture_border
from pdf_map_to_stl.scene import load_scene

CFG = load_config()
NET = CFG.classes["forbidden"].texture
GAP = CFG.classes["forbidden"].texture_gap_mm
ORIGIN = (0.3, 0.7)


def turned(g):
    return affinity.rotate(g, 17, origin=(0, 0))  # no side along the ridges


def net(area, mm=GAP, pattern=NET, **free):
    """(the pattern, what is smooth) on ``area`` with ``mm`` free along its edge."""
    return place_texture(area, pattern, CFG, ORIGIN, free=FreeSpace(mm, pattern.pitch_mm, **free))[:2]


def to_edge(tex, area):
    return tex.distance(area.boundary)


def test_only_the_forbidden_areas_have_it():
    assert GAP == 1.0
    assert {n for n, c in CFG.classes.items() if c.texture_gap_mm} == {"forbidden"}


def test_on_a_wide_area_the_ridges_stop_at_the_space():
    area = turned(box(0, 0, 40, 30))
    tex, smooth = net(area)
    assert to_edge(tex, area) == pytest.approx(GAP, abs=0.01)
    assert smooth.is_empty and area.buffer(-GAP - 3.2).difference(tex.buffer(2.3)).area < 0.01  # the net is all over it
    assert to_edge(place_texture(area, NET, CFG, ORIGIN)[0], area) == 0  # without the setting, up to the edge as before


def test_with_a_raised_border_the_space_is_after_it():
    area = turned(box(0, 0, 40, 30))
    tex = place_texture(area, NET, CFG, ORIGIN, 1.0, free=FreeSpace(GAP, NET.pitch_mm, 1.0))[0]
    assert tex.distance(texture_border(area, 1.0)) == pytest.approx(GAP, abs=0.01)
    t = build_legend(["paved", "forbidden"], load_config(overrides=("class.forbidden.border_mm=1",)))
    sample = next(lyr.geom for lyr in t.layers if lyr.cls == "forbidden")
    assert max(to_edge(lyr.geom, sample) for lyr in t.layers if lyr.cls == "forbidden texture") == pytest.approx(1 + GAP, abs=0.01)


def test_there_is_no_space_where_the_map_ends():
    plate, area = box(0, 0, 40, 30), box(0, 0, 20, 30)
    tex, _ = net(area, edge=plate)
    assert [tex.distance(LineString(side)) for side in (((0, 0), (0, 30)), ((0, 0), (20, 0)), ((0, 30), (20, 30)))] == [0, 0, 0]
    assert tex.distance(LineString([(20, 0), (20, 30)])) == pytest.approx(GAP, abs=0.01)


def test_a_strip_along_the_end_of_the_map_is_as_narrow_as_it_looks():
    # it was taken for wide, as if it went on outside the map, and had one or two ridges in 12 mm
    plate, strip = box(0, 0, 40, 30), box(5, 0, 29, 2.6)
    tex, smooth = net(strip, edge=plate)
    assert smooth.is_empty and LineString([(7, 1.3), (27, 1.3)]).buffer(0.1).difference(tex.buffer(2.0)).is_empty


def test_a_tail_too_narrow_for_the_pattern_is_raised_and_a_corner_is_not():
    tail = box(20, 9.2, 35, 10.8)  # 1.6 mm wide
    area = unary_union([box(0, 0, 20, 20), tail])
    tex, smooth = net(area)
    assert smooth.intersection(tail).area > 0.85 * tail.area and smooth.difference(tail.buffer(0.01)).is_empty
    assert 0 < tex.distance(smooth) and tex.distance(smooth) == pytest.approx(GAP, abs=0.05)
    wedge = turned(shapely.Polygon([(0, 0), (30, 0), (30, 17)]))  # its tip is as narrow, for 3 mm
    assert net(wedge)[1].is_empty


def test_a_wall_on_the_area_is_an_edge_too():
    area, wall = box(0, 0, 40, 30), LineString([(-1, 12), (41, 18)]).buffer(0.5)
    tex, smooth = net(area, walls=wall)
    assert tex.distance(wall) == pytest.approx(GAP, abs=0.01) and smooth.is_empty
    sides = [p.centroid.y for p in polygons(tex)]
    assert min(sides) < 13 and max(sides) > 17


@pytest.mark.parametrize("width, least", [(6.0, 1.0), (4.2, 1.0), (3.6, 0.5), (3.2, 0.5), (2.7, 0.0), (2.2, 0.0)])
def test_the_pattern_comes_before_the_space_on_a_narrow_strip(width, least):
    strip = turned(box(0, 0, 24, width))
    tex, smooth = net(strip)
    assert to_edge(tex, strip) >= least - 0.01 and smooth.is_empty
    middle = turned(LineString([(3, width / 2), (21, width / 2)]))
    far = shapely.distance(shapely.get_parts(shapely.line_interpolate_point(middle, np.linspace(0, 1, 60), normalized=True)), tex)
    assert far.max() < NET.pitch_mm  # wherever a finger follows the strip there is a ridge


@pytest.mark.parametrize("side", np.arange(3.5, 8.1, 0.5))
def test_the_space_never_leaves_one_cross_alone(side):
    # a cross on its own is the sign of an object (class.man_made_object)
    least = 0.6 * NET_CELLS * NET.pitch_mm * NET.size_mm * 2  # the ridges of a cell are two sides long
    for angle in (0, 17, 45):
        area = affinity.rotate(box(0, 0, side, side), angle)
        tex, _ = net(area)
        assert tex.area >= least, f"{side} mm, {angle} degrees"


@pytest.mark.parametrize("cls", ["open_land", "forbidden_plants", "water", "canopy"])
def test_every_pattern_can_have_it_and_its_dots_stay_whole(cls):
    pattern, area = CFG.classes[cls].texture, turned(box(0, 0, 40, 30))
    tex, _ = net(area, pattern=pattern)
    assert not tex.is_empty and to_edge(tex, area) >= GAP - 0.01
    if cls == "open_land":
        areas = shapely.area(shapely.get_parts(tex))
        assert len(areas) > 100 and areas.min() == pytest.approx(areas.max())


def test_the_sample_in_the_legend_has_the_same_space():
    t = build_legend(["paved", "forbidden"], CFG)
    sample = next(lyr.geom for lyr in t.layers if lyr.cls == "forbidden")
    ridges = next(lyr.geom for lyr in t.layers if lyr.on == "forbidden" or lyr.cls == "forbidden texture")
    assert to_edge(ridges, sample) == pytest.approx(GAP, abs=0.01)


@pytest.mark.slow
def test_on_the_map_the_ridges_leave_the_walls_and_the_edges_clean():
    # The forbidden garden of Navile, all in a hedge: the ridges went up over its beads.
    cfg = load_config()
    scene = load_scene(NAVILE, 0, (129.395, 58.165, 163.395, 83.565), cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    t = build_layers(build_map(scene, cfg), cfg, None, "", ())
    area = next(lyr.geom for lyr in t.layers if lyr.cls == "forbidden" and lyr.role == "terrain")
    ridges = next(lyr.geom for lyr in t.layers if lyr.on == "forbidden" and lyr.role == "texture")
    hedge = next(lyr.geom for lyr in t.layers if lyr.cls == "hedge")
    garden = max(polygons(area), key=lambda p: p.area)
    inside = unary_union([p for p in polygons(ridges) if p.within(garden.buffer(0.01))])
    assert inside.distance(hedge) >= GAP - 0.02 and inside.distance(garden.boundary) >= GAP - 0.02
    assert inside.area / garden.area > 0.15  # still the pattern of all of it


def test_the_setting_is_checked_and_kept(tmp_path):
    with pytest.raises(ValueError, match="texture_gap_mm"):
        load_config(overrides=("class.forbidden.texture_gap_mm=-1",))
    for value in (0.0, 1.4):  # 0 too: read again over the starting values it must stay 0
        f = tmp_path / "used.toml"
        f.write_text(to_toml(settings_dict(load_config(overrides=(f"class.forbidden.texture_gap_mm={value}",))), ""), encoding="utf-8")
        assert load_config(settings=(str(f),)).classes["forbidden"].texture_gap_mm == value
