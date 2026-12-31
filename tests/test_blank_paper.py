"""The blank paper around the map: as white as the forest, it was a forest on the plate, with the title and the tables of the
sheet lost in it. The map ends where its drawing ends (paper.py, 31 December 2026)."""

from dataclasses import replace

import pymupdf
import pytest
from shapely.geometry import Point, Polygon, box

from pdf_map_to_stl import i18n
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import automatic_changes, reader_text, short_text
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.model3d import MAP_END, build_layers
from pdf_map_to_stl.paper import map_ends
from pdf_map_to_stl.pipeline import BuildOptions, auto_point, build
from pdf_map_to_stl.scene import load_scene

MM = 72 / 25.4
PAGE = (120, 90)  # mm, a sheet at 1:4000
WINDOW, ZOOM = (20, 10, 60, 45), 4  # mm of the sheet, on a plate at 1:1000: its left and upper sides are paper
GROUND = [(30, 25), (90, 25), (90, 70), (30, 70)]  # the coloured part of the map
BLACK, WHITE, YELLOW, BROWN, BLUE, PALE, PURPLE, GREEN = ((r / 255, g / 255, b / 255) for r, g, b in (
    (35, 31, 32), (255, 255, 255), (254, 191, 80), (207, 117, 24), (0, 157, 221), (188, 241, 255), (236, 0, 140), (37, 165, 80)))


def _pdf(path, *drawn, ground=GROUND, outside=True):
    """A sheet with an open land on it, in mm from the top left corner; ``outside`` it, what every sheet has: a title, a table,
    the north lines, a purple frame. ``drawn``: more shapes, (what, points)."""
    doc = pymupdf.open()
    page = doc.new_page(width=PAGE[0] * MM, height=PAGE[1] * MM)

    def shape(points, closed=True, **more):
        page.draw_polyline([pymupdf.Point(x * MM, y * MM) for x, y in points], closePath=closed, **more)

    def stroke(points, rgb, width):
        shape(points, False, color=rgb, width=width * MM)
    if ground:
        shape(ground, color=None, fill=YELLOW)
    if outside:
        for k in range(5):  # a title, in letters turned into shapes
            shape([(24 + 3 * k, 12), (26 + 3 * k, 12), (26 + 3 * k, 15), (24 + 3 * k, 15)], color=None, fill=BLACK)
        for k in range(6):  # a table
            stroke([(100, 30 + 5 * k), (116, 30 + 5 * k)], BLACK, 0.3)
        for x in (10, 40, 70, 100):
            stroke([(x, 2), (x, 88)], BLUE, 0.18)
        stroke([(4, 4), (116, 4), (116, 86), (4, 86), (4, 4)], PURPLE, 0.6)
    for what, points in drawn:
        if what == "forest":
            shape(points, color=None, fill=WHITE)
        elif what == "building":
            shape(points, color=None, fill=(0.54, 0.55, 0.56))
        elif what in ("yellow", "pale green"):
            shape(points, color=None, fill=YELLOW if what == "yellow" else (0.77, 0.89, 0.78))
        elif what == "tree":
            page.draw_circle(pymupdf.Point(points[0][0] * MM, points[0][1] * MM), 0.35 * MM, color=None, fill=GREEN)
        else:
            rgb, width = {"wall": (BLACK, 0.45), "thin wall": (BLACK, 0.3), "contour": (BROWN, 0.21), "stripe": (PALE, 2.0), "outline": (BLACK, 0.12)}[what]
            stroke(points, rgb, width)
    doc.save(path)
    return path


def _map(tmp_path, *drawn, window=WINDOW, overrides=(), **sheet):
    cfg = load_config(overrides=[f"output.width_mm={(window[2] - window[0]) * ZOOM}", "recognition.size_scale=1", "features.textures=false",
                                 "features.north_symbol=false", "features.scale_bar=false", "info.box_from_mm=0", *overrides])
    m = build_map(load_scene(_pdf(tmp_path / "a.pdf", *drawn, **sheet), 0, window, cfg.smoothing.curve_step_mm), cfg)
    return map_ends(m, cfg), cfg


def _mm(m, x, y):
    """A place of the sheet, in the units of the map."""
    return Point(x * MM, y * MM)


def _layer(t, cls):
    return next((lyr.geom for lyr in t.layers if lyr.cls == cls), Polygon())


def test_the_paper_is_flat_and_a_raised_line_follows_the_map(tmp_path):
    m, cfg = _map(tmp_path)
    t = build_layers(m, cfg, None, "", ())
    assert set(m.terrain) == {"open_land"} and not m.objects  # no forest; nor the title, the table
    assert m.scene.blank_share == pytest.approx(1 - 30 * 20 / (40 * 35), abs=0.01)
    assert t.blank_share == m.scene.blank_share
    land, line = _layer(t, "open_land"), _layer(t, MAP_END)
    assert land.bounds == pytest.approx((40, 0, 160, 80), abs=0.5)  # where it was, on a plate as large as the window
    assert (t.width_mm, t.height_mm) == pytest.approx((160, 140), abs=0.1)
    assert line.bounds == pytest.approx((40 - cfg.window_edge_mm, 0, 160, 80 + cfg.window_edge_mm), abs=0.5)
    assert line.distance(land) == 0 and line.intersection(land).area < 0.01
    assert not any(lyr.geom.intersects(box(0, 0, 37, 140)) or lyr.geom.intersects(box(0, 83, 160, 140)) for lyr in t.layers
                   if lyr.role not in ("base", "braille", "letters", "plate"))


@pytest.mark.parametrize("off", ["recognition.blank_outside=false", "features.window_edge=false"])
def test_it_can_be_turned_off_and_needs_the_line(tmp_path, off):
    m, cfg = _map(tmp_path, overrides=[off])
    t = build_layers(m, cfg, None, "", ())
    assert m.scene.blank_share == t.blank_share == 0 and not m.scene.is_polygon
    assert _layer(t, MAP_END).is_empty and _layer(t, "forest").area > 160 * 140 * 0.4


def test_white_in_the_map_is_still_forest(tmp_path):
    inside = [(45, 32), (57, 32), (57, 42), (45, 42)]
    ajar = [(30, 34), (40, 28), (40, 42), (30, 38)]  # it opens on the paper, by 4 mm
    m, _ = _map(tmp_path, ("forest", inside), ("forest", ajar))
    wood = m.terrain["forest"]
    assert wood.contains(_mm(m, 51, 37)) and wood.contains(_mm(m, 36, 36))
    assert not wood.intersects(box(20 * MM, 10 * MM, 29 * MM, 45 * MM))


def test_a_wide_bay_is_paper(tmp_path):
    """Wider than the ball (recognition.blank_width_mm): the map has a bay there. With a larger ball it is forest."""
    bay = [(44, 25), (56, 25), (56, 36), (44, 36)]
    m, _ = _map(tmp_path, ("forest", bay))
    assert not m.scene.window.contains(_mm(m, 50, 29)) and m.scene.window.contains(_mm(m, 50, 38))
    m, _ = _map(tmp_path, ("forest", bay), overrides=["recognition.blank_width_mm=14"])
    assert m.terrain["forest"].contains(_mm(m, 50, 29))


def test_a_corner_of_the_map_holds_no_forest(tmp_path):
    """The ball does not get into a corner: the bit of white it leaves there is paper."""
    m, _ = _map(tmp_path, ground=[(30, 25), (45, 25), (45, 35), (90, 35), (90, 70), (30, 70)])
    assert set(m.terrain) == {"open_land"}


def test_a_line_that_runs_out_on_the_paper_ends_with_the_map(tmp_path):
    m, _ = _map(tmp_path, ("contour", [(45, 30), (45, 13)]))
    assert m.scene.window.bounds[1] / MM == pytest.approx(25, abs=0.1)


def test_white_that_only_a_line_holds_is_paper_if_it_is_shallow(tmp_path):
    """Nobody feels an outline: the white behind it, 4 mm, was a bump of forest on the edge. A wood 12 mm deep is a wood."""
    for window in (WINDOW, (20, 20, 60, 45)):  # in the second, less paper than the ball is wide
        m, _ = _map(tmp_path, ("outline", [(40, 25), (40, 21), (52, 21), (52, 25)]), window=window)
        assert set(m.terrain) == {"open_land"} and m.scene.window.bounds[1] / MM == pytest.approx(25, abs=0.1)
    m, _ = _map(tmp_path, ("outline", [(32, 25), (32, 13), (58, 13), (58, 25)]), outside=False)
    assert m.terrain["forest"].area / MM**2 == pytest.approx(26 * 12, rel=0.05)


def test_what_stands_a_little_off_the_map_is_not_lost(tmp_path):
    """A house, a wall: closer than the ball is wide, they are the map's, with the white in between."""
    for house in ([(43, 18), (47, 18), (47, 21), (43, 21)], [(44, 21), (45.2, 21), (45.2, 22.2), (44, 22.2)]):
        m, _ = _map(tmp_path, ("building", house))
        assert m.terrain["building"].area == pytest.approx(Polygon(house).area * MM**2, rel=0.05) and m.scene.window.geom_type == "Polygon"
    m, _ = _map(tmp_path, ("wall", [(32, 21), (58, 21)]))
    assert m.scene.window.buffer(0.05 * MM).covers(m.objects["barrier"][0].geom) and m.terrain["forest"].contains(_mm(m, 45, 23))


def test_pale_green_on_the_edge_is_the_maps(tmp_path):
    """Forest on the plate, as white is; on the map it is ground in a colour, however narrow."""
    m, _ = _map(tmp_path, ("forest", [(35, 25), (55, 25), (55, 28), (35, 28)]), ("pale green", [(35, 23), (55, 23), (55, 25), (35, 25)]))
    assert m.terrain["forest"].area / MM**2 == pytest.approx(40 + 60, rel=0.02)
    # Hidden under the white ground of a title, it is not on the map.
    m, _ = _map(tmp_path, ("pale green", [(35, 19), (55, 19), (55, 25), (35, 25)]), ("forest", [(33, 12), (57, 12), (57, 22), (33, 22)]))
    assert m.scene.window.bounds[1] / MM == pytest.approx(22, abs=0.6)


def test_white_behind_a_wall_on_the_edge_is_the_maps(tmp_path):
    """However narrow: the paper does not get across the wall, and the wall is whole."""
    m, _ = _map(tmp_path, ("forest", [(35, 25), (50, 25), (50, 27.3), (35, 27.3)]), ("thin wall", [(30, 25), (60, 25)]))
    assert m.terrain["forest"].contains(_mm(m, 42, 26.5)) and m.scene.window.buffer(0.05 * MM).covers(m.objects["barrier"][0].geom)


def test_the_edge_does_not_depend_on_the_window(tmp_path):
    """The white between the map and a house just beyond the side of the window is the map's, whether the house is seen or not."""
    house = ("building", [(42, 16), (48, 16), (48, 20), (42, 20)])
    wide, _ = _map(tmp_path, house)
    near, _ = _map(tmp_path, house, window=(20, 21, 60, 45))
    assert near.terrain["forest"].contains(_mm(near, 45, 23))
    assert wide.scene.window.intersection(near.scene.area).symmetric_difference(near.scene.window).area < 0.5 * MM**2
    # A wall there, the last thing of the map: beyond the window it is only a line, but the paper does not get across it.
    wall = [("forest", [(32, 25), (58, 25), (58, 30), (32, 30)]), ("wall", [(30, 25), (60, 25)])]
    m, _ = _map(tmp_path, *wall, window=(20, 26, 60, 50))
    assert m.terrain["forest"].contains(_mm(m, 45, 26.5)) and m.scene.window.bounds[1] / MM == pytest.approx(26, abs=0.1)


def test_what_the_sheet_hides_does_not_hold_the_edge(tmp_path):
    """Under the white ground of a title, a bit of the map: nobody sees it, and the edge went round it."""
    m, _ = _map(tmp_path, ("tree", [(45, 23)]), ("forest", [(35, 14), (55, 14), (55, 24.5), (35, 24.5)]))
    assert m.scene.window.bounds[1] / MM == pytest.approx(25, abs=0.1) and set(m.terrain) == {"open_land"}


def test_lines_close_together_are_no_bump_on_the_edge(tmp_path):
    """The end of an embankment beside the road: a little white with many lines in it, on the last straight edge of the map."""
    m, _ = _map(tmp_path, *[("contour", [(44 + k / 2, 25), (44 + k / 2, 23)]) for k in range(6)], ("contour", [(44, 23.5), (47, 23.5)]))
    assert m.scene.window.bounds[1] / MM == pytest.approx(25, abs=0.1)


def test_trees_in_a_row_on_the_edge_are_joined(tmp_path):
    """Not round each of them: a tree is no edge."""
    trees = [("tree", [(x, 20)]) for x in (31, 37, 43, 49, 55)]
    m, _ = _map(tmp_path, *trees, outside=False, window=(28, 10, 60, 40))
    top = [y / MM for x, y in m.scene.window.exterior.coords if 33 < x / MM < 53 and y / MM < 24]
    assert 19 < min(top) and max(top) < 21 and m.terrain["forest"].contains(_mm(m, 40, 22))


def test_a_title_with_a_little_colour_is_no_map(tmp_path):
    """A logo, the arrow of the north: a spot of yellow or green does not make a map of them."""
    m, _ = _map(tmp_path, ("yellow", [(24, 12), (26, 12), (26, 14), (24, 14)]))
    assert m.scene.window.geom_type == "Polygon" and m.scene.window.bounds[1] / MM == pytest.approx(25, abs=0.1)


def test_a_wall_that_runs_out_on_the_paper_ends_with_the_map(tmp_path):
    m, _ = _map(tmp_path, ("wall", [(45, 30), (45, 13)]))
    assert m.scene.window.bounds[1] / MM == pytest.approx(25, abs=0.4)


def test_the_north_lines_do_not_close_the_paper(tmp_path):
    """From the map to a stripe at the foot of the sheet, in the ink that runs from side to side: no paper would be left there."""
    m, _ = _map(tmp_path, ("stripe", [(0, 84), (120, 84)]), window=(42, 55, 68, 82))
    assert m.scene.window.bounds[3] / MM == pytest.approx(70, abs=0.1) and set(m.terrain) == {"open_land"}


def test_an_edge_in_white_ground_is_almost_straight(tmp_path):
    """Houses here and there on white ground, the last things of the map: the edge goes from one to the next, not round each."""
    houses = [("building", [(x, 18), (x + 2, 18), (x + 2, 20), (x, 20)]) for x in (31, 38, 45, 52, 59)]
    m, _ = _map(tmp_path, *houses, outside=False, window=(28, 10, 63, 40))
    assert m.terrain["forest"].contains(_mm(m, 36, 22))  # the white behind them
    top = [y / MM for x, y in m.scene.window.exterior.coords if 34 < x / MM < 57 and y / MM < 24]
    assert 17.5 < min(top) and max(top) < 19.5


def test_a_wall_on_the_edge_is_whole(tmp_path):
    m, cfg = _map(tmp_path, ("wall", [(30, 25), (60, 25)]))
    assert m.scene.window.buffer(0.05 * MM).covers(m.objects["barrier"][0].geom.intersection(m.scene.area))
    t = build_layers(m, cfg, None, "", ())
    assert m.scene.window.bounds[1] / MM == pytest.approx(25 - 0.45 / 2, abs=0.1)  # and no forest beyond it
    assert _layer(t, "barrier").area >= 118 * cfg.classes["barrier"].min_width_mm


def test_a_wood_without_an_edge_stays_as_it_is(tmp_path):
    """White, with contours here and there and a clearing: nobody could say where it ends."""
    contours = [("contour", [(x, y), (x + 8, y + 3), (x + 16, y)]) for x in range(8, 100, 18) for y in range(8, 84, 11)]
    m, _ = _map(tmp_path, *contours, ground=[(36, 28), (46, 28), (46, 36), (36, 36)], outside=False)
    assert m.scene.blank_share == 0 and m.terrain["forest"].area > 0.8 * m.scene.area.area


def test_a_window_far_from_the_paper_stays_as_it_is(tmp_path):
    m, _ = _map(tmp_path, ("forest", [(52, 45), (60, 45), (60, 50), (52, 50)]), window=(45, 40, 70, 55))
    assert m.scene.blank_share == 0 and m.terrain["forest"].area / MM**2 == pytest.approx(40)


def test_a_window_without_any_map_stays_as_it_is(tmp_path):
    m, _ = _map(tmp_path, window=(2, 40, 28, 60))
    assert m.scene.blank_share == 0


def test_the_sheets_of_openorienteeringmap_are_full(tmp_path):
    m, cfg = _map(tmp_path, overrides=["recognition.blank_outside=false"])
    cfg = replace(cfg, recognition=replace(cfg.recognition, blank_outside=True))
    theirs = replace(m, scene=replace(m.scene, maker="OpenOrienteeringMap 4"))
    assert map_ends(theirs, cfg) is theirs and map_ends(m, cfg) is not m


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_page_saved_turned_is_the_same_map(tmp_path, turn):
    """Drawn on its side, on a page that says it is to be shown turned: many programs save a sheet so."""
    drawn = (("wall", [(30, 25), (60, 25)]), ("building", [(40, 30), (48, 30), (48, 36), (40, 36)]))
    upright, cfg = _map(tmp_path, *drawn)
    sheet = pymupdf.open(tmp_path / "a.pdf")
    doc = pymupdf.open()
    page = doc.new_page(width=PAGE[turn != 180] * MM, height=PAGE[turn == 180] * MM)
    page.show_pdf_page(page.rect, sheet, 0, rotate=turn)
    page.set_rotation(turn)
    doc.save(tmp_path / "turned.pdf")
    m = map_ends(build_map(load_scene(tmp_path / "turned.pdf", 0, WINDOW, cfg.smoothing.curve_step_mm), cfg), cfg)
    assert m.scene.blank_share == pytest.approx(upright.scene.blank_share, abs=0.002) and upright.scene.blank_share > 0.5
    assert m.scene.window.bounds == pytest.approx(upright.scene.window.bounds, abs=0.02 * MM)
    assert {k: g.area for k, g in m.terrain.items()} == pytest.approx({k: g.area for k, g in upright.terrain.items()}, rel=0.01, abs=1)


def test_the_cone_goes_on_the_map(tmp_path):
    """By itself, on the map's nearest place to the middle; where somebody asks for it, there, on the paper too."""
    window = (5, 20, 45, 50)  # its middle, at 25 mm, is paper
    m, cfg = _map(tmp_path, window=window)
    p = auto_point(BuildOptions(tmp_path / "a.pdf", tmp_path), cfg, m.scene, "", None)
    assert m.scene.window.contains(Point(m.scene.page_point(p.x_mm, p.y_mm)))
    asked = GeoPoint(20.0, 35.0, 44.5, 11.3)
    t = build_layers(m, cfg, None, "", (asked,))
    assert t.positions[0]["x_mm"] == pytest.approx(60, abs=0.2)


def test_the_reader_is_told(tmp_path):
    said = {"it": ("La mappa finisce prima del bordo della tavoletta", "carta bianca (57 % della zona scelta)"),
            "en": ("The map ends before the edge of the plate", "blank paper around the map (57 % of the chosen window)")}
    for language, (told, noted) in said.items():
        m, cfg = _map(tmp_path, overrides=[f"output.language={language}"])
        t = build_layers(m, cfg, None, "", ())
        assert told in reader_text(t, cfg, {"total_height_mm": 5.0}) and told in short_text(t, cfg)
        assert any(noted in ln for ln in automatic_changes(cfg, t, m.items))
    m, cfg = _map(tmp_path, window=(40, 30, 80, 60))  # all map
    t = build_layers(m, cfg, None, "", ())
    assert m.scene.blank_share == 0 and said["it"][0] not in short_text(t, cfg)
    i18n.set_language("it")


@pytest.mark.slow
def test_a_whole_plate_with_paper_around_the_map(tmp_path):
    """From the PDF to the files to print: the pieces are closed, and whoever prints is told how much was paper."""
    pdf = _pdf(tmp_path / "a.pdf", ("wall", [(30, 25), (60, 25)]), ("building", [(40, 30), (48, 30), (48, 36), (40, 36)]))
    out = tmp_path / "out"
    report = build(BuildOptions(pdf, out, crop_mm=WINDOW, width_mm=120, map_scale=4000, validate=False))
    assert report["stl"]["open_edges"] == 0 and report["blank_share"] == pytest.approx(0.57, abs=0.02)
    assert "carta bianca" in (out / "build_notes.txt").read_text(encoding="utf-8")
    assert "La mappa finisce prima del bordo della tavoletta" in (out / "description.txt").read_text(encoding="utf-8")
