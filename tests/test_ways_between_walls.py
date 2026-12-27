"""Walls closer than 3 mm on the plate are joined, because they feel like one; but the gate in a wall, the stairway between two
walls and the alley were joined too, and became obstacles (27 December 2026). Now a way through that the map leaves open is open
on the plate, wide enough for a finger to feel it, and the walls beside it step aside. The standard asks for 0.4 mm between two
walls (ISSprOM 2019-2, 3.3); on real maps stairways and ramps go down to 0.26."""

import pymupdf
import pytest
import shapely
from shapely.geometry import LineString, Point, Polygon, box

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.generalize import generalize
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.model3d import build_layers
from pdf_map_to_stl.scene import load_scene

MM = 72 / 25.4
LEAST = 1.0  # 0.25 mm on the page of a 1:4000 map, on a plate at 1:1000
STREET = {"paved": box(-20, -20, 40, 40)}


def _plate(lines, terrain=STREET, width=1.6, overrides=(), least=LEAST):
    """The ground and the walls of the plate for walls drawn ``width`` wide along ``lines`` (plate mm), and how many ways were
    opened. On the plate no wall is less than 1 mm wide."""
    drawn, walls = (shapely.union_all([LineString(ln).buffer(w / 2, cap_style="flat") for ln in lines]) for w in (width, max(width, 1.0)))
    cfg = load_config(overrides=overrides)
    heights = {c: cfg.classes[c].height_mm for c in terrain}
    ground, out, rep = generalize(dict(terrain), heights, {"barrier": walls}, cfg, {"barrier": drawn}, least)
    return ground, out["barrier"], rep.passages_opened


def _open(*args, **kw):
    return _plate(*args, **kw)[1:]


def _finger_passes(walls, *points, rod=2.6) -> bool:
    """Whether a rod nearly as wide as the narrowest gap that is felt (3 mm) goes from one point to the next, clear of the walls."""
    room = box(-20, -20, 40, 40).difference(walls.buffer(rod / 2))
    return any(all(p.contains(Point(q)) for q in points) for p in polygons(room))


def test_a_gate_in_a_wall_stays_open():
    walls, n = _open([[(0, 0), (9, 0)], [(11, 0), (20, 0)]])
    assert n == 1 and len(list(polygons(walls))) == 2
    assert _finger_passes(walls, (10, -4), (10, 0), (10, 4))
    shut, n = _open([[(0, 0), (9, 0)], [(11, 0), (20, 0)]], overrides=("generalize.open_passages=false",))
    assert n == 0 and len(list(polygons(shut))) == 1  # what the plate had until 27 December 2026


def test_an_alley_between_two_walls_stays_open_and_the_walls_step_aside():
    lines = [[(0, 0), (20, 0)], [(0, 3.4), (20, 3.4)]]  # 1.8 mm between their edges
    walls, n = _open(lines)
    assert n == 1 and _finger_passes(walls, (-3, 1.7), (10, 1.7), (23, 1.7))
    two = list(polygons(walls))
    assert len(two) == 2
    for wall in two:  # both still there along their whole length, and wide enough to feel and to print
        assert wall.bounds[2] - wall.bounds[0] > 19
        assert not wall.buffer(-0.45).is_empty and wall.buffer(-0.45).buffer(0.45).area > 0.9 * wall.area


def test_what_the_map_does_not_leave_open_is_joined():
    crack = [[(0, 0), (9.6, 0)], [(10.4, 0), (20, 0)]]  # 0.8 mm: 0.2 on the map, two lines that do not quite meet
    double = [[(0, 0), (20, 0)], [(0, 2.4), (20, 2.4)]]  # 0.8 mm apart: one wall drawn as two lines
    blind = [[(0, 0), (20, 0), (20, 3.6), (0, 3.6)]]  # it goes nowhere
    for lines in (crack, double, blind):
        walls, n = _open(lines)
        assert n == 0 and len(list(polygons(walls))) == 1


@pytest.mark.parametrize("cls", ["building", "water", "forbidden"])
def test_no_way_across_what_nobody_walks_on(cls):
    ground = {"paved": box(-20, -20, 40, 40).difference(box(5, 0.8, 15, 2.6)), cls: box(5, 0.8, 15, 2.6)}
    assert _open([[(0, 0), (20, 0)], [(0, 3.4), (20, 3.4)]], ground)[1] == 0


def test_a_wall_between_two_alleys_is_not_lost():
    lines = [[(0, y), (20, y)] for y in (0, 3.4, 6.8)]
    walls, n = _open(lines)
    assert n == 2 and all(_finger_passes(walls, (-3, y), (10, y), (23, y), rod=1.9) for y in (1.7, 5.1))
    for y in (0, 3.4, 6.8):  # each wall is still found near where the map has it
        assert walls.intersection(box(5, y - 1.7, 15, y + 1.7)).area > 8


@pytest.mark.parametrize("gap", [0.8, 1.4, 2.0])
def test_walls_drawn_thin_stay_on_a_small_plate(gap):
    # Where the scale is small the walls are drawn less than 1 mm wide, and the plate has them 1 mm.
    ys = [k * (gap + 0.5) for k in range(3)]
    walls, n = _open([[(0, y), (20, y)] for y in ys], width=0.5, least=0.6)
    assert 1 <= n <= 2  # and none along the outer side of a wall: what it gains there, to be felt, is no way
    left = [p for p in polygons(walls) if p.bounds[2] - p.bounds[0] > 19]
    assert len(left) == n + 1 and walls.area > 0.9 * 20 * 1.0 * (n + 1)
    assert walls.bounds[1] > ys[0] - 2.5 and walls.bounds[3] < ys[-1] + 2.5  # not far from where the map has them


def test_alleys_that_meet_are_all_open():
    # A T: from the left and from the right, and down between two walls. Then a cross.
    walls, n = _open([[(-10, 6), (30, 6)], [(-10, 2.4), (8.2, 2.4), (8.2, -12)], [(30, 2.4), (11.8, 2.4), (11.8, -12)]])
    assert n == 2 and _finger_passes(walls, (-13, 4.2), (10, 3.6), (33, 4.2), (10, -8), (10, -15))
    walls, n = _open([[(-10, y), (x, y), (x, z)] for x, y, z in ((8, 8, 22), (8, 4, -12))]
                     + [[(30, y), (x, y), (x, z)] for x, y, z in ((12, 8, 22), (12, 4, -12))])
    assert n == 4 and _finger_passes(walls, (-13, 6), (10, 6), (33, 6), (10, 25), (10, -15))


def test_beside_a_stairway_an_alley_stays_open_too():
    # At Santa Viola: below a short wall a stairway, above it an alley. There is no room for two ways and the whole wall between
    # them, but there is if the wall gives a corner, or a fifth of its width.
    below = [(0.3, -7), (-1.5, -7), (-0.7, -5.4), (-7, -2.3), (-7, -0.5), (1.4, -4.6)]
    short = [(2.2, -2.8), (-2.2, -0.7), (-1.5, 0.8), (2.9, -1.4)]
    house = [(0.6, 1.6), (3.3, 7), (7, 7), (7, 2.4), (5.5, -0.7)]
    walls = shapely.union_all([Polygon(p) for p in (below, short, house)])
    _, out, rep = generalize(dict(STREET), {"paved": 0.0}, {"barrier": walls}, load_config(), {"barrier": walls}, LEAST)
    assert rep.passages_opened == 2
    middle = min(polygons(out["barrier"]), key=lambda p: p.distance(Polygon(short).centroid))
    assert middle.area < 1.5 * Polygon(short).area and middle.intersection(Polygon(short)).area > 0.5 * Polygon(short).area
    assert middle.buffer(-0.35).buffer(0.35).area > 0.9 * middle.area  # not a thread


def _footbridge():
    """A footbridge between its two parapets, over a canal that comes out between two walls: beside each parapet there is an
    opening too, wider than the bridge."""
    lines = [[(5, 0), (15, 0)], [(5, 3.2), (15, 3.2)], [(5, -2.8), (5, -15)], [(15, -2.8), (15, -15)]]
    canal, bridge = box(8, -20, 12, 40), box(-20, 0.9, 40, 2.3)
    return lines, {"paved": bridge, "water": canal.difference(bridge), "open_land": box(-20, -20, 40, 40).difference(canal).difference(bridge)}


def test_the_way_along_a_street_comes_first():
    # On a real plate the two openings beside the bridge were opened, and the only way over the canal stayed shut.
    lines, ground = _footbridge()
    walls, n = _open(lines, ground)
    assert n >= 1 and _finger_passes(walls, (0, 1.6), (10, 1.6), (20, 1.6))
    walls, n = _open(lines)  # street all round: the widest first, and beside them there is no room for the bridge
    assert n >= 1 and not _finger_passes(walls, (0, 1.6), (10, 1.6), (20, 1.6))


def test_the_floor_of_a_way_along_a_street_is_street_from_wall_to_wall():
    lines, ground = _footbridge()
    after, walls, _ = _plate(lines, ground)
    floor = box(6, 0.2, 14, 3.0)  # 2.8 of the 3 mm between the parapets: the bridge on the map is only 1.4 wide
    assert floor.intersection(walls).area < 0.02
    assert after["paved"].intersection(floor).area > 0.99 * floor.area
    assert sum(g.area for g in after.values()) == pytest.approx(60 * 60, abs=0.1)  # the ground still tiles the plate


def test_a_stairway_that_turns_round_a_wall_stays_open():
    # Two flights with a wall between them: in at one mouth, down, up and out at the other. The wall stays, and so the way is
    # narrower (on the whole page of Casteldebole at 1:1500, 15 mm of such a wall were lost); a short one gives way.
    walls, n = _open([[(0, 12), (0, 0), (5.8, 0), (5.8, 12)], [(2.9, 20), (2.9, 2.2)]], width=1.4)
    assert n == 1 and _finger_passes(walls, (-2, 16), (1.45, 8), (4.35, 8), (8, 16), rod=1.9)
    middle = next(p for p in polygons(walls) if p.bounds[3] > 19)
    assert middle.bounds[1] < 4 and middle.intersection(box(-20, 3, 40, 12)).area > 0.9 * 9 * 0.8
    walls, n = _open([[(0, 6), (0, 0), (5.8, 0), (5.8, 6)], [(2.9, 9), (2.9, 2.2)]], width=1.4)
    assert n == 1 and _finger_passes(walls, (-2, 10), (1.45, 4), (4.35, 4), (8, 10))


def test_what_is_a_wall_on_the_plate_only_opens_nothing():
    # At the edge of a page there are walls that the drawn ones do not have: joined as before, and no error.
    near = [LineString([(x0, 0), (x1, 0)]).buffer(0.8, cap_style="flat") for x0, x1 in ((0, 9), (11, 20))]
    far = [LineString([(x0, 20), (x1, 20)]).buffer(0.8, cap_style="flat") for x0, x1 in ((0, 9), (11, 20))]
    walls, drawn = shapely.union_all(near + far), shapely.union_all(near)
    _, out, rep = generalize(dict(STREET), {"paved": 0.0}, {"barrier": walls}, load_config(), {"barrier": drawn}, LEAST)
    assert rep.passages_opened == 1 and len(list(polygons(out["barrier"]))) == 3


def test_the_end_of_one_wall_beside_a_house_is_not_a_way():
    # A way has a wall on both sides. Round the rounded end of a wall that stops at a house there is a strip too: opening it
    # split the end of the wall in two.
    house = box(-20, -20, 40, -0.7)
    ground = {"building": house, "paved": box(-20, -20, 40, 40).difference(house)}
    line, cfg = LineString([(0, 0), (0, 12)]), load_config()
    drawn, wall = line.buffer(0.8, cap_style="flat"), line.buffer(0.8)
    heights = {c: cfg.classes[c].height_mm for c in ground}
    _, out, rep = generalize(ground, heights, {"barrier": wall}, cfg, {"barrier": drawn}, LEAST)
    assert rep.passages_opened == 0
    assert out["barrier"].symmetric_difference(wall).area < 0.05


def test_no_crumbs_of_wall_where_the_map_has_none():
    # The foot of a stairway at Casteldebole: the two walls as drawn, and with the round ends they have on the plate. The wall
    # that stepped aside went on past its end, and left 1 mm2 of wall alone in the street.
    drawn = [[(-3.8, 1.5), (-2, 6), (-0.3, 6), (-2.3, 0.9)], [(-0.1, 2.8), (1.2, 6), (3, 6), (1.4, 2.2)]]
    rounded = [[(-3.3, 0.5), (-3.8, 1.2), (-2, 6), (-0.3, 6), (-2.3, 0.9), (-2.7, 0.5)],
               [(0.9, 1.7), (0.3, 1.7), (-0.1, 2.2), (-0.1, 2.8), (1.2, 6), (3, 6), (1.4, 2.2)]]
    drawn, walls = (shapely.union_all([Polygon(p) for p in ps]) for ps in (drawn, rounded))
    _, out, rep = generalize(dict(STREET), {"paved": 0.0}, {"barrier": walls}, load_config(), {"barrier": drawn}, 0.9)
    assert rep.passages_opened == 1
    assert all(p.intersects(drawn) for p in polygons(out["barrier"]))


def test_from_a_map_to_the_plate(tmp_path):
    """The whole way: a street between two walls that a gate opens, 0.5 mm wide on a map four times smaller than the plate."""
    doc = pymupdf.open()
    page = doc.new_page(width=40 * MM, height=40 * MM)
    page.draw_rect(pymupdf.Rect(0, 0, 40 * MM, 40 * MM), color=None, fill=tuple(v / 255 for v in (245, 220, 196)))
    for x0, x1 in ((5, 19.75), (20.25, 35)):
        page.draw_line(pymupdf.Point(x0 * MM, 20 * MM), pymupdf.Point(x1 * MM, 20 * MM), color=(0, 0, 0), width=0.4 * MM)
    doc.set_metadata({"creator": "OCAD 2018"})
    doc.save(tmp_path / "a.pdf")

    def walls(*overrides):
        cfg = load_config(overrides=overrides)
        cfg.map_scale, cfg.width_mm = 4000, 160.0
        m = build_map(load_scene(tmp_path / "a.pdf", 0, None, cfg.smoothing.curve_step_mm), cfg)
        tm = build_layers(m, cfg, None, "", ())
        return next(lyr.geom for lyr in tm.layers if lyr.cls == "barrier"), tm.generalized["passages_opened"]
    geom, n = walls()
    left, right = sorted(polygons(geom), key=lambda p: p.centroid.x)
    assert n == 1 and right.bounds[0] - left.bounds[2] == pytest.approx(3.0, abs=0.15)
    shut, n = walls("generalize.way_through_mm=0")
    assert n == 0 and isinstance(shut, Polygon)
