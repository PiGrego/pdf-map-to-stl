"""Recognition on maps drawn unlike the sample: rows of dots, close shades, north lines."""

import math
from dataclasses import replace
from pathlib import Path

import pymupdf
import pytest
from shapely import affinity
from shapely.geometry import LineString, Point, box

from pdf_map_to_stl.compose import RING_NOTE, build_map, classify
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, Scene, load_scene


def _pdf(tmp_path, content: str):
    """A one-page PDF whose page content is ``content`` (PDF drawing operators)."""
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=300)
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, content.encode("ascii"))
    page.set_contents(xref)
    path = tmp_path / "dots.pdf"
    doc.save(path)
    return path


def _dots(scene):
    return [p for p in scene.primitives if p.kind == "dots"]


def test_a_row_of_dots_in_a_page_wide_clip_is_a_row_of_single_dots(tmp_path):
    row = " ".join(f"{20 + 6 * i} 150 2 2 re f" for i in range(20))  # 20 dots, 6 pt apart, in one row
    scene = load_scene(_pdf(tmp_path, f"q 0 0 300 300 re W n 0 0.6 0.3 rg {row} Q"))
    assert not _dots(scene)  # not a dot pattern covering the page
    fills = [p for p in scene.primitives if p.kind == "fill"]
    assert len(fills) == 20 and all(abs(p.geom.area - 4) < 1e-6 for p in fills)  # each dot as drawn (a tree)


def test_a_dot_screen_filled_to_its_outline_keeps_its_outline(tmp_path):
    grid = " ".join(f"{x} {y} 2 2 re f" for x in range(40, 170, 6) for y in range(40, 170, 6))
    scene = load_scene(_pdf(tmp_path, f"q 50 50 100 100 re W n 0 0.6 0.3 rg {grid} Q"))
    (dots,) = _dots(scene)
    assert abs(dots.geom.area - 100 * 100) < 1e-6  # exactly the clip outline, as before


def test_two_close_shades_of_one_class_do_not_block_the_guess():
    cfg = load_config()
    near = cfg.nearest_rule_colour((243, 213, 184))  # between the paved shades, no rule's exact colour
    assert near is not None
    assert cfg.classify(Primitive(0, "fill", (243, 213, 184), box(0, 0, 10, 10), 5.0))[0] == "paved"


def test_white_halos_under_the_course_overprint_are_not_forest(tmp_path):
    # Yellow open land, a white forest patch on it, a black path; then, on top of the map,
    # a white halo and the purple course overprint (as map programs export them).
    # A white patch painted late but with no course symbol on it stays forest (some maps do that).
    content = ("0.996 0.749 0.314 rg 0 0 300 300 re f  1 1 1 rg 50 50 40 40 re f  "
               "0.137 0.122 0.125 RG 1 w 0 150 m 300 150 l S  1 1 1 rg 120 30 30 30 re f  "
               "1 1 1 rg 200 200 20 20 re f  0.925 0 0.549 rg 203 203 14 14 re f")
    items = classify(load_scene(_pdf(tmp_path, content)), load_config())
    whites = sorted((c for c in items if c.prim.rgb == (255, 255, 255)), key=lambda c: c.prim.seqno)
    assert [c.source for c in whites] == ["forest", "forest", "course"]  # only the halo under the course
    assert all(c.role == "ignore" for c in items if c.source == "course")


def _black_stroke(seq: float, line: LineString, width_mm: float = 0.22) -> Primitive:
    x0, y0, x1, y1 = line.bounds
    return Primitive(seq, "stroke", (35, 31, 32), line.buffer(0.3), max(x1 - x0, y1 - y0) * PT_TO_MM,
                     width_mm=width_mm, lines=[line])


def test_a_cross_is_two_strokes_crossing_and_a_lone_dash_is_a_path():
    prims = [_black_stroke(1, LineString([(10, 10), (13, 13)])), _black_stroke(2, LineString([(10, 13), (13, 10)])),
             _black_stroke(3, LineString([(50, 10), (53, 10)]))]  # an X, and a dash of the same size and width
    window = box(0, 0, 100, 100)
    items = classify(Scene(Path("synthetic.pdf"), 0, window.bounds, prims, {}, window), load_config())
    assert [c.source for c in items] == ["man_made_object", "man_made_object", "footpath"]


def test_a_small_black_ring_is_an_object_not_a_dash():
    """A statue on an OpenOrienteering Mapper map (the Neptune in Bologna, 8 December 2026: "sembra manchi la
    statua accanto alla fontanella"): a black ring 0.8 mm across with a dot, and black x's 0.22 mm wide."""
    ring = LineString([(10, 10), (12, 10), (12, 12), (10, 12), (10, 10)])
    prims = [Primitive(1, "stroke", (0, 0, 0), ring.buffer(0.3), 2 * PT_TO_MM, width_mm=0.22, lines=[ring]),
             Primitive(2, "stroke", (0, 0, 0), LineString([(50, 10), (53, 13)]).buffer(0.3), 3 * PT_TO_MM, width_mm=0.22,
                       lines=[LineString([(50, 10), (53, 13)])]),
             Primitive(3, "stroke", (0, 0, 0), LineString([(50, 13), (53, 10)]).buffer(0.3), 3 * PT_TO_MM, width_mm=0.22,
                       lines=[LineString([(50, 13), (53, 10)])])]
    window = box(0, 0, 100, 100)
    scene = Scene(Path("mapper.pdf"), 0, window.bounds, prims, {}, window, maker="OpenOrienteering Mapper 0.9.5")
    assert [c.source for c in classify(scene, load_config())] == ["man_made_object"] * 3


def _signs(*strokes: tuple[LineString, float], dots: tuple = (), overrides: tuple = ()) -> list[str]:
    """The classes of black lines on a map, each given with its width in mm; ``dots``: the middles of black dots."""
    prims = [_black_stroke(k, line, width) for k, (line, width) in enumerate(strokes)]
    prims += [Primitive(100 + k, "fill", (35, 31, 32), Point(p).buffer(0.8), 1.6 * PT_TO_MM) for k, p in enumerate(dots)]
    window = box(0, 0, 100, 100)
    scene = Scene(Path("synthetic.pdf"), 0, window.bounds, prims, {}, window)
    return [c.source for c in classify(scene, load_config(overrides=["recognition.size_scale=1", *overrides]))][:len(strokes)]


def _x(size_mm: float, x: float = 50.0) -> tuple[LineString, LineString]:
    r = size_mm / PT_TO_MM / 8 ** 0.5  # half of what one line goes across
    return LineString([(x - r, 50 - r), (x + r, 50 + r)]), LineString([(x - r, 50 + r), (x + r, 50 - r)])


def _ring(size_mm: float) -> LineString:
    return LineString(Point(50, 50).buffer(size_mm / PT_TO_MM / 2, 16).exterior.coords)


@pytest.mark.parametrize("width_mm, size_mm", [(0.18, 1.2), (0.22, 1.5), (0.28, 1.25), (0.28, 2.3)])
def test_an_x_is_an_object_however_wide_its_lines(width_mm, size_mm):
    """The rules knew the X by the width of its lines: on other maps benches became dashes of a path or edges of buildings, and
    were not on the plate; the wider ones became walls (31 December 2026)."""
    signs = [(line, width_mm) for line in _x(size_mm)]
    assert _signs(*signs) == ["man_made_object"] * 2
    assert "man_made_object" not in _signs(*signs, overrides=("recognition.objects_by_shape=false",)) or width_mm == 0.22


def test_lines_that_cross_otherwise_are_no_object():
    a, b = _x(2.0)
    half = LineString([a.coords[0], a.centroid.coords[0]])
    away = LineString([(x + 2, y) for x, y in b.coords])
    for pair in ([(a, 0.28), (half, 0.28)], [(a, 0.28), (away, 0.28)], [(a, 0.28), (b, 0.35)], [(line, 0.35) for line in _x(6.0)]):
        assert "man_made_object" not in _signs(*pair)


@pytest.mark.parametrize("dash_mm, width_mm", [(2.0, 0.18), (1.0, 0.18), (1.2, 0.25)])
def test_dashed_paths_that_cross_in_the_middle_of_a_dash_are_no_object(dash_mm, width_mm):
    """A mapper can put the middle of a dash where two paths cross: alone, those two dashes are an X."""
    step, half = (dash_mm + 0.25) / PT_TO_MM, dash_mm / PT_TO_MM / 2
    rows = [[LineString([(50 + (k * step - half) * dx, 50 + (k * step - half) * dy), (50 + (k * step + half) * dx, 50 + (k * step + half) * dy)])
             for k in range(-2, 3)] for dx, dy in ((1, 0), (0.2, 0.98))]
    assert "man_made_object" not in _signs(*((line, width_mm) for row in rows for line in row))
    assert _signs(*((row[2], width_mm) for row in rows)) == ["man_made_object"] * 2
    assert "man_made_object" not in _signs((rows[0][1], width_mm), (rows[0][2], width_mm), (rows[1][2], width_mm))  # one path, ending there


def test_a_row_of_x_is_a_row_of_objects():
    r = 1.5 / PT_TO_MM / 8 ** 0.5
    lines = [LineString([(50 + s - r, 50 + s - d * r), (50 + s + r, 50 + s + d * r)]) for s in (0, 5, 10) for d in (1, -1)]  # aslant: in line
    assert _signs(*((line, 0.18) for line in lines)) == ["man_made_object"] * 6


def test_a_small_thick_ring_is_an_object_and_a_round_building_is_not():
    assert _signs((_ring(0.8), 0.18)) == _signs((_ring(1.0), 0.23)) == ["man_made_object"]
    assert _signs((_ring(2.1), 0.42), dots=[(50, 50)]) == ["man_made_object"]  # with a dot in it: a monument
    square = LineString([(48, 48), (51, 48), (51, 51), (48, 51), (48, 48)])
    for line, width in ((_ring(2.1), 0.42), (_ring(1.95), 0.14), (_ring(1.0), 0.12), (square, 0.28)):
        assert _signs((line, width)) != ["man_made_object"]


def test_what_was_told_by_hand_stays_so():
    known = 'recognition.known=[{kind="stroke", rgb="#231f20", width_mm=0.28, class="barrier"}]'
    assert _signs(*((line, 0.28) for line in _x(1.5)), overrides=(known,)) == ["barrier"] * 2


def test_rough_open_land_and_white_dots_on_yellow_are_open_land():
    cfg = load_config()
    area = box(0, 0, 10, 10)
    assert cfg.classify(Primitive(0, "fill", (255, 209, 131), area, 5.0))[0] == "open_land"  # 403, half yellow
    white_dots = Primitive(0, "dots", (255, 255, 255), area, 5.0, dot_mm=0.66, pitch_mm=0.75)
    assert cfg.classify(white_dots)[0] == "open_land"  # 402 / 404: scattered trees as white dots on yellow


def _blue_stroke(line: LineString, width_mm: float = 0.18) -> Primitive:
    x0, y0, x1, y1 = line.bounds
    return Primitive(0, "stroke", (0, 157, 221), line.buffer(0.3), max(x1 - x0, y1 - y0) * PT_TO_MM,
                     width_mm=width_mm, lines=[line])


def _fountains(*strokes: tuple[list[LineString], float], overrides: tuple = ()) -> tuple[int, list[tuple[float, float, float]]]:
    """Blue strokes on a map, each given with its lines and its width in mm: how many of them are part of a sign of water, and the
    fountains they make: where (points) and how wide (mm)."""
    prims = [replace(_blue_stroke(LineString([p for line in lines for p in line.coords]), width), seqno=k, lines=list(lines))
             for k, (lines, width) in enumerate(strokes)]
    window = box(0, 0, 100, 100)
    scene = Scene(Path("synthetic.pdf"), 0, window.bounds, prims, {}, window)
    cfg = load_config(overrides=["recognition.size_scale=1", *overrides])
    m = build_map(scene, cfg)
    assert sum(c.isom.endswith(RING_NOTE) for c in m.items) == len(m.fountains)
    return (sum(c.role == "ignore" or c.isom.endswith(RING_NOTE) for c in m.items),
            [(round(g.centroid.x, 1), round(g.centroid.y, 1), round((g.bounds[2] - g.bounds[0]) * PT_TO_MM, 1)) for _, g in m.fountains])


def _star(size_mm: float) -> list[LineString]:
    r = size_mm / PT_TO_MM / 2
    return [LineString([(50 - r * math.sin(a), 50 - r * math.cos(a)), (50 + r * math.sin(a), 50 + r * math.cos(a))])
            for a in (0, math.pi / 3, 2 * math.pi / 3)]


@pytest.mark.parametrize("lines, width_mm", [(_x(1.6), 0.22), (_star(1.2), 0.25), (_star(0.9), 0.16)])
def test_a_blue_x_or_asterisk_is_one_fountain(lines, width_mm):
    """13 of them on the map of Borgo Panigale: each was a ragged hollow, told as water (31 December 2026)."""
    assert _fountains(*(([line], width_mm) for line in lines)) == (len(lines), [(50, 50, 1.1)])
    assert _fountains((lines, width_mm)) == (1, [(50, 50, 1.1)])  # the same lines, in one piece in the PDF
    assert _fountains((lines, width_mm), overrides=("recognition.objects_by_shape=false",)) == (0, [])


def test_the_blue_square_of_a_website_map_is_a_fountain_and_a_pool_is_not():
    def square(w_mm, h_mm=None, turned=0):
        w, h = w_mm / PT_TO_MM / 2, (h_mm or w_mm) / PT_TO_MM / 2
        return [affinity.rotate(LineString([(50 - w, 50 - h), (50 + w, 50 - h), (50 + w, 50 + h), (50 - w, 50 + h), (50 - w, 50 - h)]), turned)]

    for turned in (0, 5):  # the north of a sheet can be turned
        assert _fountains((square(1.98, turned=turned), 0.463)) == (1, [(50, 50, 1.1)])
    for lines, width_mm in ((square(1.98), 0.18), (square(1.98, 3.0), 0.463), (square(4.0), 0.6), ([_ring(2.3)], 0.463)):
        assert _fountains((lines, width_mm)) == (0, [])  # a pool drawn with its bank, a moat: as drawn
    assert _fountains((square(0.8), 0.25)) == (1, [(50, 50, 1.0)])  # a small one was a fountain already, as large as it is


def test_two_streams_that_cross_are_no_fountain():
    r = 1.6 / PT_TO_MM / 2
    ditch = [LineString([(50 - 3 * r, 50 - 3 * r), (50 + 3 * r, 50 + 3 * r)])]
    assert _fountains((ditch, 0.18), ([LineString([(50 - 3 * r, 50 + 3 * r), (50 + 3 * r, 50 - 3 * r)])], 0.18)) == (0, [])
    assert _fountains((ditch, 0.18), ([LineString([(50 - r, 50 + r), (50 + r, 50 - r)])], 0.18)) == (0, [])


def test_a_long_straight_upright_blue_line_is_a_north_line_not_water():
    cfg = load_config()
    assert cfg.classify(_blue_stroke(LineString([(100, 0), (101, 400)])))[0] == "north_line"  # 141 mm, upright
    assert cfg.classify(_blue_stroke(LineString([(0, 0), (100, 400)])))[0] == "water"  # 14 degrees off
    assert cfg.classify(_blue_stroke(LineString([(100, 0), (110, 200), (100, 400)])))[0] == "water"  # bends
    assert cfg.classify(_blue_stroke(LineString([(100, 0), (100, 50)])))[0] == "water"  # 18 mm: a ditch
    assert cfg.classify(_blue_stroke(LineString([(100, 0), (101, 400)]), width_mm=0.5))[0] == "water"  # wide


def test_a_piece_of_a_north_line_is_no_canal(tmp_path):
    """The north lines of Casteldebole are cut where the map stops: two short pieces were a straight canal, across a road too
    (31 December 2026). They lie on the grid of the long ones, in their colour and width."""
    pdf = tmp_path / "north.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=130 / PT_TO_MM, height=100 / PT_TO_MM)

    def line(x0, y0, x1, y1, width=0.18):
        page.draw_line(pymupdf.Point(x0 / PT_TO_MM, y0 / PT_TO_MM), pymupdf.Point(x1 / PT_TO_MM, y1 / PT_TO_MM), color=(0, 157 / 255, 221 / 255),
                       width=width / PT_TO_MM)
    for x in (10, 40, 100):  # one every 30 mm; at 70 only pieces of it
        line(x, 5, x, 95)
    pieces = [(70, 10, 70, 25), (70.2, 40, 70.2, 47)]
    canals = [(55, 10, 55, 25), (70, 60, 74, 75), (70, 80, 70, 84), (115, 60, 125, 60)]  # off the grid, slanting, too short, level
    for ends in pieces + canals:
        line(*ends)
    line(70, 50, 70, 58, width=0.4)
    doc.save(pdf)
    cfg = load_config()

    def north(crop):
        return sum(c.source == "north_line" for c in classify(load_scene(pdf, 0, crop), cfg))
    assert north(None) == 3 + 2
    assert north((60, 5, 80, 30)) == 1 and north((50, 5, 60, 30)) == 0  # a window that shows none of the long ones
