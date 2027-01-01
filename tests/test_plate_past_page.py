"""A plate larger than the sheet of the map (the map of a small park, 1 January 2027: 250 x 170 mm asked of a sheet of 248 x 124): the
plate holds the whole sheet and is flat beyond it. It was refused. That sheet was also a 1:4000 map printed at twice its
size, in a frame, in the colours of OCAD 11: its north lines were canals, its gardens and its margins a wood."""

import pymupdf
import pytest
from sample_map import NAVILE
from shapely.geometry import LineString, box

from pdf_map_to_stl.compose import NORTH, build_map, classify
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.model3d import MAP_END, build_layers
from pdf_map_to_stl.paper import map_ends
from pdf_map_to_stl.pipeline import BuildOptions, build, plate_window, rebuild_command
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, load_scene, page_picture

MM = 72 / 25.4
PAGE = (100, 50)  # mm
YELLOW, BLACK, CYAN, PALE_BLUE = ((r / 255, g / 255, b / 255) for r, g, b in (
    (254, 191, 80), (35, 31, 32), (0, 174, 239), (180, 217, 243)))
QUIET = ("letters.show=braille", "features.textures=false")


def _sheet(path, ground=(0, 0, 100, 50), frame=False, north=()):
    doc = pymupdf.open()
    page = doc.new_page(width=PAGE[0] * MM, height=PAGE[1] * MM)
    page.draw_rect(pymupdf.Rect(*(v * MM for v in ground)), color=None, fill=YELLOW)
    page.draw_line(pymupdf.Point(40 * MM, 30 * MM), pymupdf.Point(60 * MM, 30 * MM), color=BLACK, width=0.45 * MM)
    for x, y0, y1 in north:
        page.draw_line(pymupdf.Point(x * MM, y0 * MM), pymupdf.Point(x * MM, y1 * MM), color=CYAN, width=0.19 * MM)
    if frame:
        page.draw_rect(pymupdf.Rect(MM, MM, 99 * MM, 49 * MM), color=PALE_BLUE, width=MM)
    doc.save(path)
    return path


def _options(pdf, out, plate, **more):
    return BuildOptions(pdf, out, **{"map_scale": 4000, "scale": 2000, "plate_mm": plate, "title": "", "overrides": QUIET, **more})


def _window(o, **settings):
    cfg = load_config(overrides=[*o.overrides, *(f"{k.replace('__', '.')}={v}" for k, v in settings.items())])
    cfg.map_scale = o.map_scale
    return plate_window(o, cfg)


def test_the_window_holds_the_whole_sheet(tmp_path):
    pdf = _sheet(tmp_path / "a.pdf")
    plate = (220.0, 200.0)  # at twice the size, 110 mm of a sheet 100 mm wide
    x0, y0, x1, y1 = _window(_options(pdf, tmp_path, plate))
    assert x1 - x0 == pytest.approx(110) and (x0, x1) == pytest.approx((-5, 105)) and y0 < 0 and y1 > 50
    # Moved as far as it goes: an edge of the sheet on the edge of the plate, never off it.
    left = _window(_options(pdf, tmp_path, plate, crop_mm=(0, 0, 1, 1)))
    right = _window(_options(pdf, tmp_path, plate, crop_mm=(99, 49, 100, 50)))
    assert (left[0], left[3]) == pytest.approx((-10, 50)) and (right[0], right[1]) == pytest.approx((0, 0))


def test_the_title_in_a_box_gets_the_room_past_the_sheet(tmp_path):
    o = _options(_sheet(tmp_path / "a.pdf"), tmp_path, (260.0, 200.0), title="Parco")
    assert _window(o)[1::2] == pytest.approx((-50, 50))  # the sheet at the foot of the plate, the box above it
    assert _window(o, info__corner='"bottom_left"')[1::2] == pytest.approx((0, 100))


def test_a_sheet_lost_on_its_plate_is_refused(tmp_path):
    o = _options(_sheet(tmp_path / "a.pdf"), tmp_path, (200.0, 200.0), scale=9000)
    with pytest.raises(ValueError, match=r"Scrivi (\d+) o meno"):
        _window(o)
    assert _window(o, size__min_map_share=0)


def test_beyond_the_sheet_the_plate_is_flat(tmp_path):
    pdf = _sheet(tmp_path / "a.pdf")
    cfg = load_config(overrides=[*QUIET, "output.width_mm=240", "features.north_symbol=false", "features.scale_bar=false"])
    window = (-10.0, -20.0, 110.0, 70.0)
    s = load_scene(pdf, 0, window, whole=True)
    assert s.blank_share == pytest.approx(1 - 5000 / (120 * 90)) and s.area.bounds == pytest.approx((0, 0, 100 * MM, 50 * MM))
    picture = page_picture(s, 2.0)
    assert picture.shape[:2] == pytest.approx((90 * MM * 2, 120 * MM * 2), abs=2)
    assert picture[5, 5].tolist() == [255] * 3 and picture[picture.shape[0] // 2, 60].tolist() != [255] * 3
    m = map_ends(build_map(s, cfg), cfg)
    t = build_layers(m, cfg, None, "", ())
    land = next(lyr.geom for lyr in t.layers if lyr.cls == "open_land")
    assert (t.width_mm, t.height_mm) == pytest.approx((240, 180), abs=0.1)
    assert land.bounds == pytest.approx((20, 40, 220, 140), abs=0.1)
    assert next(lyr.geom for lyr in t.layers if lyr.cls == MAP_END).distance(land) == 0  # a raised line where the map ends
    assert load_scene(pdf, 0, window).blank_share == 0  # a window picked by hand is cut to the sheet, as before


@pytest.mark.slow
def test_it_is_built_and_built_again(tmp_path):
    o = _options(_sheet(tmp_path / "a.pdf"), tmp_path / "out", (220.0, 150.0))
    r = build(o)
    assert (r["model"]["width_mm"], r["model"]["height_mm"]) == pytest.approx((220, 150), abs=0.01)
    assert r["validation"]["metrics"]["accuracy"] > 0.99 and r["blank_share"] > 0.05
    command = rebuild_command(BuildOptions(**{**o.__dict__, "crop_mm": tuple(r["size"]["window_mm"])}))
    assert "--crop=-" in command and "--plate 220,150 --scale 2000 --map-scale 4000" in command


def test_a_frame_round_the_sheet_does_not_keep_the_paper_out(tmp_path):
    cfg = load_config(overrides=["recognition.size_scale=1"])
    m = map_ends(build_map(load_scene(_sheet(tmp_path / "a.pdf", (20, 15, 80, 45), frame=True)), cfg), cfg)
    assert m.scene.area.bounds == pytest.approx([v * MM for v in (20, 15, 80, 45)], abs=1)
    assert "forest" not in m.terrain and not [c for c in m.items if c.source == "unclassified"]


def test_the_short_north_lines_of_a_small_map_are_no_canals(tmp_path):
    lines = [(20, 2, 48), (50, 2, 24), (50, 32, 48), (80, 2, 48)]  # the one in the middle cut in two
    items = classify(load_scene(_sheet(tmp_path / "a.pdf", north=lines)), load_config(overrides=["recognition.size_scale=1"]))
    assert [c.source for c in items if c.prim.rgb == (0, 174, 239)] == [NORTH] * 4


def _dots(dot, pitch, rgb=(255, 255, 255)):
    g = box(0, 0, 50, 50)
    return Primitive(1, "dots", rgb, g, 50 * PT_TO_MM, dot_mm=dot, pitch_mm=pitch)


@pytest.mark.parametrize(("screens", "scale"), [
    ([(1.317, 1.499)], 2.0), ([(0.659, 0.75)], 1.0), ([(0.878, 1.0)], 1.0), ([(0.615, 0.7)], 1.0),  # the three usual ones
    ([(1.317, 1.499), (0.659, 0.75)], 1.0)])
def test_a_map_printed_twice_as_large_is_known_by_its_dots(screens, scale):
    from pdf_map_to_stl.config import estimate_size_scale
    assert estimate_size_scale(load_config(), [_dots(*s) for s in screens])[0] == pytest.approx(scale, abs=0.01)


def test_the_colours_of_ocad_11():
    def known(kind, rgb, width=0.0):
        line = LineString([(0, 0), (50, 20)])
        return load_config().classify(Primitive(1, kind, rgb, line.buffer(1), 20, width_mm=width, lines=[line]))[0]
    assert known("fill", (172, 166, 55)) == "forbidden" and known("stroke", (0, 133, 68), 0.8) == "hedge"


def test_a_map_as_large_as_usual_is_unchanged():
    w = _window(BuildOptions(NAVILE, NAVILE.parent, scale=1000, plate_mm=(170.0, 170.0), map_scale=5000, overrides=QUIET))
    assert min(w) > 0 and load_scene(NAVILE, 0, w, whole=True).blank_share == 0


@pytest.mark.parametrize(("size", "shown"), [(1, "barrier"), (2, "footpath")])
def test_the_dashes_of_a_path_are_longer_on_a_map_printed_twice_as_large(tmp_path, size, shown):
    doc = pymupdf.open()
    shape = doc.new_page(width=100 / PT_TO_MM, height=60 / PT_TO_MM).new_shape()
    for x in range(20, 60, 4):
        shape.draw_line((x / PT_TO_MM, 30 / PT_TO_MM), ((x + 3) / PT_TO_MM, 30 / PT_TO_MM))
        shape.finish(color=(0.14, 0.12, 0.13), width=0.54 / PT_TO_MM, closePath=False)
    shape.commit()
    doc.save(tmp_path / "a.pdf")
    items = build_map(load_scene(tmp_path / "a.pdf"), load_config(overrides=[f"recognition.size_scale={size}"])).items
    assert {c.source for c in items} == {shown}


@pytest.mark.parametrize(("width", "shown"), [(0.18, "outline"), (0.4, "barrier")])
def test_the_black_edge_of_a_canal_is_its_bank_and_not_a_wall(tmp_path, width, shown):
    """Two banks as wide as walls closed the water between them: a canal was one broad wall (1 January 2027)."""
    doc = pymupdf.open()
    shape = doc.new_page(width=100 / PT_TO_MM, height=60 / PT_TO_MM).new_shape()
    for y, rgb, wide in ((30, (0, 0.68, 0.94), 1.0), (29.5 - width / 2, (0.14, 0.12, 0.13), width), (30.5 + width / 2, (0.14, 0.12, 0.13), width)):
        shape.draw_line((10 / PT_TO_MM, y / PT_TO_MM), (90 / PT_TO_MM, y / PT_TO_MM))
        shape.finish(color=rgb, width=wide / PT_TO_MM, closePath=False)
    shape.commit()
    doc.save(tmp_path / "a.pdf")
    items = build_map(load_scene(tmp_path / "a.pdf"), load_config(overrides=["recognition.size_scale=1"])).items
    assert [c.source for c in items] == ["water", shown, shown]
