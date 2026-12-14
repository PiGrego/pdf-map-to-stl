"""What was missing beside the Neptune of Bologna, and the thickets as a net (14 December 2026): the low walls ("i muretti come
muri normali"), the steps that turn a corner or fan out ("sono scomparse anche le scale, se vedi a dx e sx della statua"), the
short flights against a wall ("qui ci sono due scale non riconosciute"), and soft humps joined by thin saddles for what grows
and cannot be crossed ("gobbe morbide meglio, però collegale con delle selle sottili, così rimane l'idea di impenetrabilità")."""

import numpy as np
import pymupdf
import pytest
import shapely
from shapely.geometry import LineString, box

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend
from pdf_map_to_stl.model3d import (
    Layer,
    TactileModel,
    _steps_apart,
    build_solid,
    own_grid,
    place_texture,
    saddle_layer,
)
from pdf_map_to_stl.scene import Primitive, load_scene

MM = 72 / 25.4
MAPPER = "OpenOrienteering Mapper"
PAVED, BUILDING, WHITE = (241, 201, 169), (102, 102, 102), (255, 255, 255)


def steps_of(tmp_path, draw, *settings, maker=MAPPER):
    """The steps recognised on a paved sheet of 60 x 60 mm with what ``draw(line, area)`` puts on it, and the whole map."""
    doc = pymupdf.open()
    page = doc.new_page(width=60 * MM, height=60 * MM)

    def area(rgb, x0, y0, x1, y1):
        page.draw_rect(pymupdf.Rect(x0 * MM, y0 * MM, x1 * MM, y1 * MM), color=None, fill=tuple(v / 255 for v in rgb), width=0)

    def line(*points, width=0.1):
        page.draw_polyline([pymupdf.Point(x * MM, y * MM) for x, y in points], color=(0, 0, 0), width=width * MM, closePath=False)

    area(PAVED, 0, 0, 60, 60)
    draw(line, area)
    doc.set_metadata({"creator": maker, "producer": "Qt 5.12.10"})
    doc.save(tmp_path / "m.pdf")
    cfg = load_config(overrides=settings)
    m = build_map(load_scene(tmp_path / "m.pdf", 0, None, cfg.smoothing.curve_step_mm), cfg)
    return sum(len(c.prim.lines) for c in m.items if c.source == "stairs"), m


def corner(line, area):
    """Three steps round a corner, one inside the other."""
    for k in range(3):
        line((20, 20 + 0.45 * k), (30 - 0.45 * k, 20 + 0.45 * k), (30 - 0.45 * k, 32))


def test_steps_that_turn_a_corner_are_stairs(tmp_path):
    n, m = steps_of(tmp_path, corner)
    assert n == 3 and all(c.cls == "stairs" for c in m.items if c.source == "stairs")
    assert steps_of(tmp_path, corner, "recognition.stairs_bent=false")[0] == 0


def test_also_where_the_outer_and_the_inner_step_are_one_line(tmp_path):
    def folded(line, area):
        line((20, 20), (30, 20), (33, 34), (29.1, 20.9), (20, 20.9))  # out along the outermost, back along the innermost
        line((20, 20.45), (29.5, 20.45), (32.0, 32.0))

    assert steps_of(tmp_path, folded)[0] == 3


def test_steps_of_different_lengths_are_stairs(tmp_path):
    def fan(line, area):
        for k in range(4):
            line((20 + 1.1 * k, 20 + 0.4 * k), (34 - 1.1 * k, 20 + 0.4 * k))

    assert steps_of(tmp_path, fan)[0] == 4


def test_lines_that_are_no_steps(tmp_path):
    def lanes(line, area):  # white between the lines: a drawing on the street, a ramp
        area(WHITE, 19, 19, 35, 22)
        for k in range(4):
            line((20 + k, 20 + 0.4 * k), (34 - k, 20 + 0.4 * k))

    def dashes(line, area):  # each goes on where it stops: the lanes of a road
        for k in range(4):
            for x in (10, 20.4, 30.8):
                line((x, 20 + 0.4 * k), (x + 10, 20 + 0.4 * k))

    def pattern(line, area):  # equal straight lines with no sides
        for k in range(4):
            line((20, 20 + 0.4 * k), (30, 20 + 0.4 * k))

    def hidden(line, area):  # in the file, under the colour of the street: nobody sees them on the map
        corner(line, area)
        area(PAVED, 15, 15, 40, 40)

    for draw in (lanes, dashes, pattern, hidden):
        assert steps_of(tmp_path, draw)[0] == 0, draw.__name__


def short_flight(wall_at_the_foot=True, ground=None):
    """Two steps between a house and a wall, that turns at the end of the flight."""
    def draw(line, area):
        area(BUILDING, 10, 10, 40, 20)
        line((10, 20), (40, 20), width=0.14)
        if ground:
            area(ground, 10, 20, 40, 21)
        line(*((20, 21), (21.8, 21), (21.8, 20))[:3 if wall_at_the_foot else 2], width=0.4)
        for x in (20.4, 21.0):
            line((x, 20.0), (x, 20.85))

    return draw


def test_two_steps_are_a_stairway_where_a_wall_is_the_third(tmp_path):
    assert steps_of(tmp_path, short_flight())[0] == 2
    assert steps_of(tmp_path, short_flight(wall_at_the_foot=False))[0] == 0  # two lines between a house and a wall
    assert steps_of(tmp_path, short_flight(ground=BUILDING))[0] == 0  # on a roof
    assert steps_of(tmp_path, short_flight(), "recognition.stairs_min_steps=4")[0] == 0


def test_low_walls_are_walls_and_thinner_lines_and_small_rings_are_not(tmp_path):
    def draw(line, area):
        line((10, 10), (20, 10), (20, 20), (10, 20), (10, 10.4), width=0.21)  # the rim of a fountain, wide as drawn
        line((30, 10), (40, 10), width=0.14)

    _, m = steps_of(tmp_path, draw)
    got = {round(c.prim.width_mm, 2): c.cls for c in m.items if c.prim.kind == "stroke"}
    assert got[0.21] == "barrier" and got[0.14] != "barrier"
    cfg = load_config()
    assert cfg.classes["barrier"].height_mm == pytest.approx(1.2)  # as the high ones: one walks into them too
    _, m = steps_of(tmp_path, draw, maker="OCAD")  # other programs draw outlines that wide
    assert all(c.cls != "barrier" for c in m.items if c.prim.kind == "stroke")


def _stroke(*points):
    ln = LineString(points)
    return Primitive(1, "stroke", (0, 0, 0), ln.buffer(0.05), ln.length, 0.1, lines=[ln])


def test_steps_have_room_for_a_finger_between_them():
    close = [_stroke((0, 0.4 * k), (5, 0.4 * k)) for k in range(6)]  # 1.6 mm apart on the model: a ridge and a gap take 1.6
    kept = [ln for p in _steps_apart(close, 4.0, 2.0) for ln in p.lines]
    at = sorted(round(ln.centroid.y, 3) for ln in kept)
    assert at[0] == 0 and at[-1] == 2.0  # the first and the last where they are, the others evenly between
    assert np.diff(at) == pytest.approx([2.0 / (len(at) - 1)] * (len(at) - 1), abs=0.01) and 4 * np.diff(at).min() >= 1.9
    bent = [_stroke((0, 0.3 * k), (10 - 0.3 * k, 0.3 * k), (10 - 0.3 * k, 8)) for k in range(4)]
    kept = [ln for p in _steps_apart(bent, 4.0, 2.0) for ln in p.lines]
    assert 1 < len(kept) < 4 and max(ln.length for ln in kept) == pytest.approx(18)  # the outermost stays, whole
    assert min(a.distance(b) for i, a in enumerate(kept) for b in kept[:i]) * 4 >= 1.9
    assert len(_steps_apart(close, 8.0, 2.0)) == 6  # where there is room nothing changes


# --------------------------------------------------------------------------- thickets: a net of soft humps


def _net(piece, cfg, cls="forbidden_plants"):
    tex, _, use = place_texture(piece, cfg.texture(cls), cfg)
    return tex, saddle_layer(cls, tex, piece, cfg.texture(cls), 0.6, cfg), use


@pytest.mark.parametrize("piece", [box(0, 0, 9, 9), box(0, 0, 30, 24), shapely.affinity.rotate(box(0, 0, 4, 25), 31),
                                   LineString([(0, 0), (18, 0), (18, 14)]).buffer(2.6), shapely.Point(0, 0).buffer(5)],
                         ids=["square", "wide", "strip", "corner", "round"])
def test_a_thicket_is_a_net_with_no_way_through(piece):
    cfg = load_config()
    tex, saddles, use = _net(piece, cfg)
    humps = list(polygons(tex))
    assert use.normal == 1 and len(humps) >= 4
    net = tex.union(saddles.geom)
    assert len(list(polygons(net))) == 1 and net.difference(piece).area < 1e-6  # every hump joined to the others
    assert saddles.height_mm == pytest.approx(0.6 + 0.36) and cfg.printer.whole(0.36) == 0.36  # half as high, in whole layers
    assert piece.difference(net.buffer(2.6)).area < 0.02 * piece.area  # and no side of it is left smooth


def test_the_net_stays_off_what_stands_on_it_and_can_be_taken_away():
    cfg = load_config()
    piece, tree = box(0, 0, 20, 20), shapely.Point(10, 10).buffer(2.5)
    tex, _, _ = place_texture(piece, cfg.texture("forbidden_plants"), cfg, keep_clear=tree)
    saddles = saddle_layer("forbidden_plants", tex, piece.difference(tree), cfg.texture("forbidden_plants"), 0.6, cfg)
    assert tex.union(saddles.geom).intersection(tree).area < 1e-3
    plain = load_config(overrides=("texture.bumps.saddle_mm=0",))
    tex, saddles, _ = _net(piece, plain)
    assert saddles is None and len(list(polygons(tex))) > 20  # humps on their own
    with pytest.raises(ValueError, match="saddle_mm"):
        load_config(overrides=("texture.crosshatch.saddle_mm=0.6",))


def test_a_cut_hump_is_at_least_half_a_hump():
    cfg = load_config()
    tex = cfg.texture("forbidden_plants")
    whole = shapely.Point(0, 0).buffer(tex.size_mm / 2, quad_segs=4).area
    for piece in (shapely.affinity.rotate(box(0, 0, 5, 30), 20), shapely.Point(0, 0).buffer(7)):
        assert min(g.area for g in polygons(own_grid(piece, tex, cfg))) >= 0.49 * whole


def test_the_thicket_prints_as_one_body_and_the_legend_shows_the_same_net():
    cfg = load_config()
    piece = box(3, 3, 21, 17)
    tex, saddles, _ = _net(piece, cfg)
    pattern = cfg.texture("forbidden_plants")
    layers = [Layer("forbidden_plants", "terrain", 0.6, piece), saddles,
              Layer("forbidden_plants texture", "texture", 1.2, tex, z0_mm=0.6, on="forbidden_plants", profile="dome",
                    size_mm=pattern.size_mm, round_mm=0.7)]
    t = TactileModel(24, 20, 1.8, 1.0, layers, box(0, 0, 24, 20), (0, 0, 24, 20), printer=cfg.printer)
    solid = build_solid(t)
    assert solid.genus() == 0 and len(solid.decompose()) == 1
    between, top = solid.slice(1.8 + 0.9), solid.slice(1.8 + 1.1)  # the saddles join the humps, lower than their tops
    assert len(between.decompose()) == 1 < len(top.decompose())
    legend = [lyr for lyr in build_legend(["forbidden_plants"], cfg).layers if lyr.cls == "forbidden_plants texture"]
    assert sorted(round(lyr.height_mm, 2) for lyr in legend) == [0.96, 1.2]
