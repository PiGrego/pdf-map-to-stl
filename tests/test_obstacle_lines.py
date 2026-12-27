"""Obstacles with crossed ridges, and no holes where an area is too narrow for its pattern
(2 December 2026: "le zone di divieto con linee più fitte o incrociate per evitare che alcuni
spazi non siano riempiti"). With slanted ridges every 2 mm, the tails and strips of an
obstacle stayed at the floor of the pattern, lower than the obstacle, like holes."""

import pytest
from sample_map import NAVILE
from shapely.geometry import box
from shapely.ops import unary_union

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.model3d import build_layers, place_texture
from pdf_map_to_stl.scene import load_scene

WINDOW = (78.029, 197.463, 112.029, 219.463)
HERE = GeoPoint(98.52, 207.5, 44.53307, 11.3491)
TAIL = box(30, 9.6, 45, 10.4)  # 0.8 mm wide: no ridge fits in it
AREA = unary_union([box(0, 0, 30, 20), TAIL])


# The obstacles' numbers: test_readers_feedback.test_obstacles_have_crossed_ridges_one_line_wide_and_a_node_where_they_cross


def test_a_tail_too_narrow_for_the_pattern_is_smooth_not_a_hole():
    cfg = load_config()
    tex, smooth, use = place_texture(AREA, cfg.texture("forbidden"), cfg)
    assert use.normal == 1 and use.smooth == 0 and use.narrow_area_mm2 > TAIL.area * 0.9
    assert smooth.intersection(TAIL).area == pytest.approx(TAIL.area, rel=0.02)
    assert smooth.intersection(box(5, 5, 25, 15)).area == 0  # the wide part keeps its pattern
    assert tex.intersection(box(5, 5, 25, 15)).area > 50  # 0.45 mm ridges, and their nodes; 20 mm wide, so every 3.2 mm
    off = load_config(overrides=("generalize.fill_narrow_parts=false",))
    assert place_texture(AREA, off.texture("forbidden"), off)[1].is_empty  # as before


@pytest.mark.slow
@pytest.mark.parametrize("space", [0.0, 1.0])  # along the edge: 1 mm since 0.9.0 (tests/test_free_space.py)
def test_on_the_plate_every_bit_of_obstacle_is_near_a_ridge_or_raised(space):
    cfg = load_config(settings=("simple",), overrides=(f"class.forbidden.texture_gap_mm={space}",))
    scene = load_scene(NAVILE, 0, WINDOW, cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    t = build_layers(build_map(scene, cfg), cfg, None, "navile", (HERE,))
    area = next(lyr.geom for lyr in t.layers if lyr.cls == "forbidden" and lyr.role == "terrain")
    top = next(lyr for lyr in t.layers if lyr.on == "forbidden")
    assert top.height_mm == pytest.approx(1.2)
    clear = unary_union([lyr.geom.buffer(cfg.generalize.object_clear_mm) for lyr in t.layers if lyr.role == "object"]
                        + [lyr.geom.buffer(cfg.position.clear_mm) for lyr in t.layers if lyr.role == "pin"])
    far = area.difference(top.geom.buffer(1.0 + space)).difference(clear)  # a fingertip finds a ridge within 1 mm
    assert far.area / area.area < 0.01
