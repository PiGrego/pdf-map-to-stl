"""A map that is already tactile (``recognition.tactile_drawing``, "Mappa già tattile"): drawn for swell paper, so
its black rises as it is, at the size of the sheet, and nothing is recognised or added. All of the black: a tile that the PDF
repeats comes from MuPDF once, off the page, and a meadow lost its dots so (30 December 2026)."""

import json
import threading
import time
from dataclasses import replace
from urllib.request import Request, urlopen

import pymupdf
import pytest
from shapely.geometry import Point

from pdf_map_to_stl.app import black_from, build_options, make_server
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.drawing import DRAWING, drawing_map, raised_black
from pdf_map_to_stl.i18n import Problem
from pdf_map_to_stl.model3d import build_layers
from pdf_map_to_stl.pipeline import BuildOptions, build, plate_ahead, plate_window
from pdf_map_to_stl.scene import PT_TO_MM, load_scene
from pdf_map_to_stl.validate import validate_drawing

MM = 72 / 25.4
INK, YELLOW, WHITE = (35 / 255, 31 / 255, 32 / 255), (1, 0.75, 0.3), (1, 1, 1)
TILE = 20  # mm, repeated from far under the page


def _sheet(path, text=False):
    """100 x 80 mm: a yellow field, a thick line, a thin one (0.3 mm), a black disc half hidden by white, and a meadow on
    the right whose dots are a tile repeated from an origin off the page."""
    doc = pymupdf.open()
    page = doc.new_page(width=100 * MM, height=80 * MM)
    page.draw_rect(pymupdf.Rect(0, 0, 100 * MM, 80 * MM), color=None, fill=YELLOW)
    page.draw_line((10 * MM, 10 * MM), (40 * MM, 10 * MM), color=INK, width=2 * MM)
    page.draw_line((10 * MM, 20 * MM), (40 * MM, 20 * MM), color=INK, width=0.3 * MM)
    page.draw_circle((20 * MM, 40 * MM), 6 * MM, color=None, fill=INK)
    page.draw_rect(pymupdf.Rect(20 * MM, 30 * MM, 30 * MM, 50 * MM), color=None, fill=WHITE)
    if text:
        page.insert_text((10 * MM, 70 * MM), "ABC", fontsize=40, color=INK)
    tile, s = doc.get_new_xref(), TILE * MM
    doc.update_object(tile, f"<</Type/Pattern/PatternType 1/PaintType 1/TilingType 2/BBox[0 0 {s} {s}]/XStep {s}/YStep {s}"
                            f"/Matrix[1 0 0 1 {3 * MM} {-900 * MM}]/Resources<<>>>>")
    squares = " ".join(f"{(x + 1.5) * MM:.3f} {(y + 1.5) * MM:.3f} {2 * MM:.3f} {2 * MM:.3f} re f" for x in range(0, 20, 5) for y in range(0, 20, 5))
    doc.update_stream(tile, f"{INK[0]:.4f} {INK[1]:.4f} {INK[2]:.4f} rg {squares}".encode())
    kind, res = doc.xref_get_key(page.xref, "Resources")
    where = (int(res.split()[0]), "Pattern") if kind == "xref" else (page.xref, "Resources/Pattern")
    doc.xref_set_key(*where, f"<</Meadow {tile} 0 R>>")
    more = doc.get_new_xref()
    doc.update_object(more, "<<>>")
    doc.update_stream(more, f"q /Pattern cs /Meadow scn {50 * MM} {5 * MM} {45 * MM} {70 * MM} re f Q".encode())
    contents = " ".join(f"{x} 0 R" for x in [*page.get_contents(), more])
    doc.xref_set_key(page.xref, "Contents", f"[{contents}]")
    doc.save(path)
    return path


def _read(pdf):
    cfg = load_config(settings=("tactile_drawing",))
    return drawing_map(load_scene(pdf, 0, None, cfg.smoothing.curve_step_mm, screens=False)), cfg


def test_all_the_black_rises_and_only_the_black(tmp_path):
    m, cfg = _read(_sheet(tmp_path / "map.pdf"))
    black = raised_black(m)
    at = lambda x, y: black.contains(Point(x * MM, y * MM))
    assert at(25, 10) and at(16, 40)  # the line, the disc
    assert not at(24, 40)  # the white painted over the disc hides it
    assert not at(45, 60)  # a colour stays flat
    dots = [g for g in black.geoms if g.bounds[0] * PT_TO_MM > 49]
    assert len(dots) >= 9 * 14  # every 5 mm over 45 x 70 mm: the whole meadow
    v = validate_drawing(m, cfg)  # the PDF as it is drawn, against what rises
    assert v.metrics["missing_mm2"] == 0 and v.metrics["accuracy"] > 0.995


def test_a_thin_line_is_drawn_as_wide_as_the_printer_can(tmp_path):
    m, cfg = _read(_sheet(tmp_path / "map.pdf"))
    cfg.width_mm = 100.0
    t = build_layers(m, cfg, None, "", (), None)
    (drawn,) = [lyr for lyr in t.layers if lyr.cls == DRAWING]
    thin = drawn.geom.intersection(Point(25, 60).buffer(5))  # 20 mm from the top of 80
    assert thin.bounds[3] - thin.bounds[1] == pytest.approx(0.8, abs=0.03)
    assert drawn.height_mm == 0.6 and {lyr.cls for lyr in t.tactile_layers()} <= {DRAWING, "paved"}


def test_the_build_is_the_sheet_alone_and_says_so(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "legend.stl").write_text("of an earlier build")
    r = build(BuildOptions(_sheet(tmp_path / "map.pdf"), out, settings=("tactile_drawing",)))
    assert (r["model"]["width_mm"], r["model"]["height_mm"]) == pytest.approx((100, 80), abs=0.01)  # as large as the sheet
    assert not (out / "legend.stl").exists() and r["legend_parts"] == []
    assert r["warnings"] == [] and r["readable"] and not r["unknown_symbols"] and r["stl"]["open_edges"] == 0
    text = (out / "description.txt").read_text(encoding="utf-8")
    assert "ciò che sul foglio è nero, qui è in rilievo" in text and "nord è in alto" not in text  # nobody knows where it is
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["validation"]["metrics"]["missing_mm2"] == 0


def test_black_that_cannot_rise_is_said(tmp_path):
    r = build(BuildOptions(_sheet(tmp_path / "map.pdf", text=True), tmp_path / "out", settings=("tactile_drawing",)))
    assert any("nero della mappa non è in rilievo" in w for w in r["warnings"])  # words in a font are not drawn as lines


def test_a_fixed_plate_needs_no_scale(tmp_path):
    pdf = _sheet(tmp_path / "map.pdf")
    cfg = load_config(settings=("tactile_drawing",))
    o = BuildOptions(pdf, tmp_path, plate_mm=(60.0, 50.0), title="", settings=("tactile_drawing",))
    x0, y0, x1, y1 = plate_window(o, cfg)
    assert (x1 - x0, y1 - y0) == pytest.approx((60, 50))
    x0, _, x1, _ = plate_window(BuildOptions(pdf, tmp_path, plate_mm=(120.0, 50.0), title=""), cfg)
    assert (x0, x1) == pytest.approx((-10, 110))  # larger than the sheet: flat on both sides of it (1 January 2027)
    with pytest.raises(Problem) as e:
        plate_window(BuildOptions(pdf, tmp_path, plate_mm=(300.0, 250.0), title=""), cfg)
    assert "100 per 80 mm" in str(e.value)


def test_the_page_asks_for_it(tmp_path):
    pdf = _sheet(tmp_path / "map.pdf")
    page = {"tactile": True, "mode": "rect", "crop": [0, 0, 100, 80], "details": {"title": False, "north": False, "scale_bar": False, "point": False}}
    o = build_options(pdf, page, tmp_path)
    assert load_config(overrides=o.overrides).recognition.tactile_drawing
    assert plate_ahead(o) == {"strips": (0.0, 0.0)}
    assert not load_config(overrides=build_options(pdf, {**page, "tactile": False}, tmp_path).overrides).recognition.tactile_drawing


def test_height_and_lines_are_the_ones_typed(tmp_path):
    pdf = _sheet(tmp_path / "map.pdf")
    page = {"tactile": True, "mode": "rect", "crop": [0, 0, 100, 80], "black_height": 0.9, "black_width": 1.2}  # in whole layers of 0.12: 0.96
    drawing = load_config(overrides=build_options(pdf, page, tmp_path).overrides).classes[DRAWING]
    assert (drawing.height_mm, drawing.min_width_mm) == (0.96, 1.2)
    # Page 2 asks for the height too: the last one changed counts, and the lines stay as page 1 has them.
    later = black_from(page, "[class.drawing]\nenabled = true\nheight_mm = 1.2\n")
    assert (later["black_height"], later["black_width"]) == (1.2, 1.2) and page["black_height"] == 0.9
    settings = load_config(settings=("tactile_drawing",), overrides=build_options(pdf, later, tmp_path).overrides)
    settings.width_mm = 100.0
    m = drawing_map(load_scene(pdf, 0, None, settings.smoothing.curve_step_mm, screens=False))
    assert next(x for x in build_layers(m, settings, None, "", (), None).layers if x.cls == DRAWING).height_mm == 1.2
    assert black_from({"tactile": False}, "[class.drawing]\nheight_mm = 1.2\n") == {"tactile": False}  # any other map


def test_the_height_changed_on_page_2_is_built_and_page_1_shows_it(tmp_path):
    (tmp_path / "maps").mkdir()
    _sheet(tmp_path / "maps" / "a.pdf")
    server, state = make_server("it", root=tmp_path, rules=replace(load_config().app, work_dir="work", memory_dir="memory", open_folder=False))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None):
        url = f"http://127.0.0.1:{server.server_port}{path}{'&' if '?' in path else '?'}t={state.token}"
        with urlopen(Request(url, data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json"}), timeout=60) as r:
            return json.loads(r.read())

    def built(job):
        until = time.monotonic() + 120
        while (j := call(f"/api/job?id={job}"))["state"] == "running" and time.monotonic() < until:
            time.sleep(0.2)
        assert j["state"] == "done", j
        notes = (state.job(job).out / "build_notes.txt").read_text(encoding="utf-8")
        return next(line for line in notes.splitlines() if "(recognition.tactile_drawing)" in line)

    try:
        page = {"tactile": True, "mode": "rect", "crop": [0, 0, 100, 80], "black_height": 0.6, "black_width": 1.2,
                "details": {"title": False, "north": False, "scale_bar": False, "point": False}}
        job = call("/api/build", {"map": "maps/a.pdf", "options": page, "state": {"tactile": True, "blackHeight": "0,6", "blackWidth": "1,2"}})["job"]
        said = built(job)
        assert "in rilievo di 0,6 mm" in said and "più sottili di 1,2 mm" in said
        said = built(call("/api/rebuild", {"job": job, "toml": "[class.drawing]\nenabled = true\nheight_mm = 1.2\n"})["job"])
        assert "in rilievo di 1,2 mm" in said and "più sottili di 1,2 mm" in said
        assert state.memory("maps/a.pdf")["state"] == {"tactile": True, "blackHeight": 1.2, "blackWidth": "1,2"}
    finally:
        server.shutdown()
        load_config()
