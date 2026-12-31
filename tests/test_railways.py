"""A railway on the maps of the orienteering clubs: a black line with white dashes along it (ISOM and ISSprOM 509). The rules, which
go by width, took it for a wall: at Casteldebole two tracks were two walls side by side, and nothing said what they were
(31 December 2026)."""

import pymupdf
import pytest
from shapely.geometry import LineString

from pdf_map_to_stl import i18n
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import reader_text, short_text
from pdf_map_to_stl.model3d import build_layers
from pdf_map_to_stl.pipeline import input_warnings
from pdf_map_to_stl.scene import load_scene

MM = 72 / 25.4
SIZE, ZOOM = 24, 4  # mm of a page at 1:4000, on a plate at 1:1000
BLACK, WHITE, YELLOW = ((v[0] / 255, v[1] / 255, v[2] / 255) for v in ((35, 31, 32), (255, 255, 255), (254, 191, 80)))
WIDE, DASH = 0.45, (0.24, 1.4, 2.9)  # mm on the page, as at Borgo Panigale: the black line; the dashes, how wide, how long, one every


def _pdf(path, *lines):
    """Lines on the page, in mm from the top left corner: ("wall", x0, y0, x1, y1), or "tracks", with their dashes."""
    doc = pymupdf.open()
    page = doc.new_page(width=SIZE * MM, height=SIZE * MM)
    page.draw_rect(page.rect, color=None, fill=YELLOW)
    for what, *ends in lines:
        line = LineString([ends[:2], ends[2:]])
        stroke = lambda a, b, rgb, width, **more: page.draw_line(a * MM, b * MM, color=rgb, width=width * MM, **more)
        a, b = (pymupdf.Point(*xy) for xy in line.coords)
        stroke(a, b, BLACK, WIDE)
        width, long, every = {"tracks": DASH, "one dash": (0.24, 1.4, 99), "white all along": (0.24, 99, 99), "masked": (0.6, 1.4, 2.9)}.get(what, DASH)
        if what == "dashed by the PDF":
            stroke(a, b, WHITE, width, dashes=f"[{long * MM} {(every - long) * MM}] 0")
        elif what != "wall":
            for k in range(int(line.length / every) + 1):
                p, q = (pymupdf.Point(*line.interpolate(min(k * every + s, line.length)).coords[0]) for s in (0.0 if long > 50 else 0.7, long + 0.7))
                if p != q:
                    stroke(p, q, WHITE, width)
    doc.save(path)
    return path


def _plate(tmp_path, *lines, overrides=()):
    cfg = load_config(overrides=[f"output.width_mm={SIZE * ZOOM}", "recognition.size_scale=1", "features.textures=false",
                                 "features.north_symbol=false", "features.scale_bar=false", "info.box_from_mm=0", *overrides])
    m = build_map(load_scene(_pdf(tmp_path / "a.pdf", *lines), 0, None, cfg.smoothing.curve_step_mm), cfg)
    return m, build_layers(m, cfg, None, "", ()), cfg


def _names(m):
    return [c.source for c in m.items if c.prim.kind == "stroke" and c.prim.rgb != (255, 255, 255)]


@pytest.mark.parametrize("what, there", [("tracks", True), ("dashed by the PDF", True), ("wall", False), ("one dash", False),
                                         ("white all along", False), ("masked", False)])
def test_white_dashes_along_a_black_line_are_a_railway(tmp_path, what, there):
    m, t, _ = _plate(tmp_path, (what, 2, 12, 22, 12))
    assert _names(m) == ["railway" if there else "barrier"]
    assert t.railway_text == ("railway_wall" if there else "") and (t.railway is not None) == there
    assert [c.source for c in m.items if c.prim.rgb == (255, 255, 255)].count("not_shown") == (0 if not there else 7 if what == "tracks" else 1)
    assert len(m.objects["barrier"]) == 1  # felt as a wall, as before


def test_dashes_across_a_wall_are_not_a_railway(tmp_path):
    pdf = _pdf(tmp_path / "a.pdf", ("wall", 2, 12, 22, 12), ("tracks", 12, 2, 12, 22))
    cfg = load_config(overrides=["recognition.size_scale=1"])
    assert _names(build_map(load_scene(pdf, 0, None, cfg.smoothing.curve_step_mm), cfg)) == ["barrier", "railway"]


def test_the_shortest_track_has_one_dash(tmp_path):
    """Two black dashes, 4 mm, by the standards: at Borgo Panigale there is one between a bridge and a wall."""
    m, *_ = _plate(tmp_path, ("tracks", 2, 12, 5, 12))
    assert _names(m) == ["railway"]
    m, *_ = _plate(tmp_path, ("one dash", 2, 12, 9, 12))
    assert _names(m) == ["barrier"]


@pytest.mark.parametrize("language, tracks, hidden", [("it", "I binari si sentono come muri", "Sulla tavoletta non si sente"),
                                                      ("en", "Its tracks feel like walls", "It cannot be felt on the plate")])
def test_whoever_reads_the_plate_is_told(tmp_path, language, tracks, hidden):
    line, said = ("tracks", 2, 4, 22, 4), {"it": "nella fascia in alto", "en": "along the top"}[language]
    for more, text in (((), tracks), (("recognition.railway_as_wall=false",), hidden),
                       (("class.railway.role=object", "class.railway.height_mm=0.6"), None)):
        _, t, cfg = _plate(tmp_path, line, overrides=[f"output.language={language}", *more])
        found = [ln for ln in reader_text(t, cfg, {"total_height_mm": 5.0}).splitlines() if tracks in ln or hidden in ln]
        assert len(found) == (text is not None) and all(text in ln and said in ln for ln in found)
        assert bool(text) == (text is not None and text in short_text(t, cfg)) == bool(input_warnings({}, cfg, [], railway=t.railway_text))
        assert ("barrier" in {lyr.cls for lyr in t.layers}) == (text == tracks)
    i18n.set_language("it")
