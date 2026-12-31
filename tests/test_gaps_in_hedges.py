"""A hedge is a row of small domes. Until 31 December 2026 there was one on each tip of it, and half of that dome stood past
the end of the hedge: a gap between two hedges was 1.6 mm narrower on the plate than on the map, and at Casteldebole, at 1:1000,
63 gaps beside a hedge were shut, or too narrow to be felt. Now a hedge ends where the map ends it, and a way through beside it
is as wide as one between two walls (test_ways_between_walls)."""

from itertools import pairwise

import pymupdf
import pytest
import shapely
from shapely.geometry import LineString, Point, box

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.model3d import build_layers
from pdf_map_to_stl.scene import load_scene

MM = 72 / 25.4
SIZE, ZOOM = 20, 4  # mm of a page at 1:4000, on a plate at 1:1000
GREEN, BLACK, YELLOW, PAVED = ((8, 108, 49), (35, 31, 32), (254, 191, 80), (245, 220, 196))


def _plate(tmp_path, *lines, street=None, overrides=()):
    """The domes and the walls of a plate, from lines on the page, 0.4 mm wide: ("hedge" or "wall", x0, y0, x1, y1), in mm from the
    bottom left corner."""
    doc = pymupdf.open()
    page = doc.new_page(width=SIZE * MM, height=SIZE * MM)
    paint = lambda rgb: tuple(v / 255 for v in rgb)
    rect = lambda x0, y0, x1, y1: pymupdf.Rect(x0 * MM, (SIZE - y1) * MM, x1 * MM, (SIZE - y0) * MM)
    page.draw_rect(rect(0, 0, SIZE, SIZE), color=None, fill=paint(YELLOW))
    if street:
        page.draw_rect(rect(*street), color=None, fill=paint(PAVED))
    for what, x0, y0, x1, y1 in lines:
        page.draw_line(pymupdf.Point(x0 * MM, (SIZE - y0) * MM), pymupdf.Point(x1 * MM, (SIZE - y1) * MM),
                       color=paint(GREEN if what == "hedge" else BLACK), width=0.4 * MM)
    doc.save(tmp_path / "a.pdf")
    cfg = load_config(overrides=[f"output.width_mm={SIZE * ZOOM}", "recognition.size_scale=1", "features.textures=false",
                                 "features.north_symbol=false", "features.scale_bar=false", "info.box_from_mm=0", *overrides])
    m = build_map(load_scene(tmp_path / "a.pdf", 0, None, cfg.smoothing.curve_step_mm), cfg)
    t = build_layers(m, cfg, None, "", ())
    x0, y0 = t.map_box[:2]
    on_page = lambda g: shapely.transform(g, lambda xy: (xy - (x0, y0)) / ZOOM)  # mm of the page again
    layer = {lyr.cls: lyr for lyr in t.layers if lyr.role == "object"}
    domes = shapely.get_coordinates(on_page(shapely.multipoints(layer["hedge"].points))) if "hedge" in layer else []
    return domes, *(on_page(layer[c].geom) if c in layer else shapely.Polygon() for c in ("hedge", "barrier"))


def _finger_passes(*stand, by, rod=2.6) -> bool:
    """Whether a rod nearly as wide as the narrowest gap that is felt (3 mm on the plate) goes through the points ``by``."""
    room = box(0, 0, SIZE, SIZE).difference(shapely.union_all(stand).buffer(rod / 2 / ZOOM))
    return any(all(p.contains(Point(q)) for q in by) for p in polygons(room))


def _hedge(x0, y0, x1, y1):
    return "hedge", x0, y0, x1, y1


THROUGH = ((10, 6), (10, 10), (10, 14))


@pytest.mark.parametrize("left", ["hedge", "wall"])
@pytest.mark.parametrize("gap", [0.3, 0.6])
def test_a_gate_beside_a_hedge_stays_open(tmp_path, left, gap):
    lines = [(left, 3, 10, 10 - gap / 2, 10), _hedge(10 + gap / 2, 10, 17, 10)]
    _, hedge, wall = _plate(tmp_path, *lines)
    assert _finger_passes(hedge, wall, by=THROUGH)
    _, hedge, wall = _plate(tmp_path, *lines, overrides=("generalize.open_passages=false",))
    assert not _finger_passes(hedge, wall, by=THROUGH)  # what the plate had


def test_what_the_map_does_not_leave_open_is_shut(tmp_path):
    crack = [_hedge(3, 10, 9.92, 10), _hedge(10.08, 10, 17, 10)]
    corner = [_hedge(3, 10, 10, 10), _hedge(10, 10, 10, 16)]
    on_a_wall = [_hedge(3, 10, 9.8, 10), ("wall", 10, 4, 10, 16)]
    for lines in (crack, corner, on_a_wall):
        domes, hedge, wall = _plate(tmp_path, *lines)
        assert len(list(polygons(hedge.union(wall)))) == 1 and len(domes) > 20


def test_a_hedge_ends_where_the_map_ends_it(tmp_path):
    domes, hedge, _ = _plate(tmp_path, _hedge(3, 10, 17, 10), _hedge(3, 5, 3.3, 5))
    long, short = sorted(polygons(hedge), key=lambda p: -p.area)
    assert (long.bounds[0], long.bounds[2]) == pytest.approx((3, 17), abs=0.01)  # 0.2 more on each side, before
    assert short.centroid.x == pytest.approx(3.15, abs=0.01) and sum(y < 7 for _, y in domes) == 1  # one dome, in the middle


def test_an_alley_between_two_hedges_stays_open_and_they_step_aside(tmp_path):
    domes, hedge, _ = _plate(tmp_path, _hedge(4, 9.6, 16, 9.6), _hedge(4, 10.4, 16, 10.4), street=(0, 9.8, 20, 10.2))
    assert _finger_passes(hedge, by=((2, 10), (10, 10), (18, 10)))
    low, high = (sorted(x for x, y in domes if side * (y - 10) > 0) for side in (-1, 1))
    for row in (low, high):  # both still there, all along, the domes as near as before
        assert row[-1] - row[0] > 11.4 and max(b - a for a, b in pairwise(row)) < 1.6 / ZOOM
    assert all(0.3 < abs(y - 10) < 0.8 for _, y in domes)  # not far from where the map has them


def test_a_hedge_between_two_paths_stays_between_them(tmp_path):
    ys = (9.0, 10.0, 11.0)
    domes, hedge, _ = _plate(tmp_path, *(_hedge(4, y, 16, y) for y in ys))
    for y in ys:
        row = sorted(x for x, at in domes if abs(at - y) < 0.2)
        assert row[-1] - row[0] > 11.4 and max(b - a for a, b in pairwise(row)) < 1.6 / ZOOM
    assert len(domes) == sum(abs(at - y) < 0.2 for _, at in domes for y in ys)  # and none elsewhere
    assert all(_finger_passes(hedge, by=((2, y), (10, y), (18, y)), rod=1.6) for y in (9.5, 10.5))


def test_a_hedge_all_round_a_garden_has_no_end(tmp_path):
    corners = ((6, 6), (14, 6), (14, 14), (6, 14), (6, 6))
    _, hedge, _ = _plate(tmp_path, *(_hedge(*a, *b) for a, b in pairwise(corners)))
    (ring,) = polygons(hedge)
    assert len(ring.interiors) == 1 and LineString(corners).within(ring.buffer(0.01))


def test_a_wall_made_of_domes_opens_its_gate_too(tmp_path):
    lines = [("wall", 3, 10, 9.7, 10), ("wall", 10.3, 10, 17, 10)]
    beads = ("class.barrier.feel=beads", "class.barrier.size_mm=1.6", "class.barrier.pitch_mm=1.2")
    _, _, wall = _plate(tmp_path, *lines, overrides=beads)
    assert _finger_passes(wall, by=THROUGH) and len(list(polygons(wall))) == 2
