"""Maps from OpenOrienteeringMap (a website, not OpenOrienteering Mapper): colours of their own, green stripes kept in the
PDF as a tile to repeat, paths in dashes. On version 0.9.0 the black bank of a stream was a wall, its water and the green
were missing (28 December 2026)."""

from pathlib import Path

import pymupdf
import pytest
from shapely.geometry import box

from pdf_map_to_stl import i18n
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import reader_text
from pdf_map_to_stl.model3d import build_layers
from pdf_map_to_stl.pipeline import input_warnings
from pdf_map_to_stl.scene import Primitive, load_scene, read_map_scale
from pdf_map_to_stl.validate import validate

OOM = "OpenOrienteeringMap, https://oomap.dna-software.co.uk/"
TILE = "/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 12 12]/XStep 12/YStep 12/Matrix[1 0 0 1 -30 -30]"
STRIPES = b"0.18 0.71 0.34 RG 1 w 2 0 m 2 12 l S 5 0 m 5 12 l S 8 0 m 8 12 l S 11 0 m 11 12 l S"


def sheet(path: Path, producer: str = OOM) -> Path:
    """A 300 x 300 pt sheet, as the website draws it: y goes up."""
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=300)
    form = doc.get_new_xref()  # the tile draws a form, as in the PDFs of the website
    doc.update_object(form, "<</Type/XObject/Subtype/Form/BBox[0 0 12 12]/Resources<<>>>>")
    doc.update_stream(form, STRIPES)
    tile = doc.get_new_xref()
    doc.update_object(tile, f"<<{TILE}/Resources<</XObject<</x1 {form} 0 R>>>>>>")
    doc.update_stream(tile, b"/x1 Do")
    doc.xref_set_key(page.xref, "Resources", f"<</Pattern<</p1 {tile} 0 R>>>>")
    content = doc.get_new_xref()
    doc.update_object(content, "<<>>")
    doc.update_stream(content, b"""1 0.749 0.314 rg 0 0 300 300 re f
        /Pattern cs /p1 scn 150 150 100 100 re f
        1.6 w 0 0 0 RG 20 100 60 60 re S 0.561 0.91 1 rg 20 100 60 60 re f
        3 w 0.561 0.91 1 RG 0 50 m 300 50 l S
        1 w 0 0 0 RG 20 200 m 120 200 l S
        1.5 w 20 220 m 120 220 l S
        [6 2] 0 d 20 240 m 120 240 l S""")
    page.set_contents(content)
    doc.set_metadata({"producer": producer})
    doc.save(path)
    return path


def test_white_is_ground_in_the_streeto_style(tmp_path):
    """There buildings are #fefefe on a white ground; in the other style white is forest."""
    for text, ground in (("style=streeto-COPE-5|", "open_land"), ("style=oterrain-COPE-5|", "forest")):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=300)
        page.draw_rect(pymupdf.Rect(0, 0, 300, 300), color=None, fill=(1, 1, 1))
        page.draw_rect(pymupdf.Rect(50, 50, 100, 100), color=None, fill=(254 / 255,) * 3)
        page.insert_text((10, 290), text, fontsize=4)
        doc.set_metadata({"producer": OOM})
        doc.save(tmp_path / f"{ground}.pdf")
        terrain = read(tmp_path / f"{ground}.pdf").terrain
        assert ground in terrain and ("building" in terrain) == (ground == "open_land")


def test_paint_nobody_sees_is_left_out(tmp_path):
    """The website lays a black, wholly transparent sheet over the map: the check against the PDF saw 0 % of it."""
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=300)
    page.draw_rect(pymupdf.Rect(0, 0, 300, 300), color=None, fill=(1, 1, 1))
    page.draw_rect(pymupdf.Rect(0, 0, 300, 300), color=None, fill=(0, 0, 0), fill_opacity=0)
    doc.save(tmp_path / "a.pdf")
    assert [p.rgb for p in load_scene(tmp_path / "a.pdf").primitives] == [(255, 255, 255)]


def test_a_map_made_without_driveways_says_so(tmp_path):
    """The website leaves the ways to the houses out unless asked: on the plate the road to a house was missing."""
    for asked in ("drives=no", "drives=yes"):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=300)
        page.draw_rect(pymupdf.Rect(0, 0, 300, 300), color=None, fill=(1, 1, 1))
        page.insert_text((10, 290), f"style=oterrain-COPE-5|{asked}|", fontsize=4)
        doc.set_metadata({"producer": OOM})
        doc.save(tmp_path / "a.pdf")
        off = load_scene(tmp_path / "a.pdf").no_driveways
        assert off == (asked == "drives=no")
        assert any("driveways" in w for w in input_warnings({}, load_config(), [], no_driveways=off)) == off


def test_a_vineyard_has_rows_of_its_own():
    """It was read, then shown as the meadow beside it: nothing to feel."""
    cfg = load_config()
    vine = Primitive(0, "pattern", (0, 182, 14), box(0, 0, 9, 9), 3.0)
    cfg.maker_used = OOM
    assert cfg.classify(vine)[0] == "vineyard" and cfg.texture("vineyard").kind == "lines"
    assert cfg.classes["vineyard"].height_mm == cfg.classes["open_land"].height_mm  # one walks there
    assert load_config(overrides=["class.vineyard.enabled=false"]).shown_as("vineyard") == "open_land"


def test_the_check_knows_that_a_vineyard_stands_on_yellow(tmp_path):
    """Between its marks shows the colour of the meadow: right plates were said to agree with the PDF for 89 % only."""
    pdf = sheet(tmp_path / "oom.pdf")
    v = validate(read(pdf), load_config(), 4.0)
    assert v.metrics["accuracy"] > 0.97 and "forest" in {row["class"] for row in v.per_class}


def test_the_scale_before_a_comma_is_read(tmp_path):
    for text, scale in (("scale 1:4000, contours 5m", 4000), ("scale 1:10000, contours 5m", 10000), ("1:4000,5", 0)):
        doc = pymupdf.open()
        doc.new_page().insert_text((10, 90), text)
        doc.save(tmp_path / "s.pdf")
        assert read_map_scale(tmp_path / "s.pdf") == scale


def read(pdf: Path, crop=None, **more):
    cfg = load_config(**more)
    return build_map(load_scene(pdf, 0, crop, cfg.smoothing.curve_step_mm), cfg)


def drawn(path: Path, content: bytes, producer: str = OOM) -> Path:
    """A meadow of 300 x 300 pt, and ``content`` on it (y goes up)."""
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=300)
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, b"1 0.749 0.314 rg 0 0 300 300 re f\n" + content)
    page.set_contents(xref)
    doc.set_metadata({"producer": producer})
    doc.save(path)
    return path


# As the website draws them: a power line is a line as wide as a wall, just after its masts; a railway is black, white and black dashes.
WALL = b"0 0 0 RG 1 w 0 50 m 300 50 l S\n"
POWER = b"0 0 0 RG 1.2 w 100 148 m 100 152 l S 200 148 m 200 152 l S 1 w 0 150 m 300 150 l S\n"
RAILWAY = b"0 0 0 RG 3 w 0 250 m 300 250 l S 1 1 1 RG 1.8 w 0 250 m 300 250 l S 0 0 0 RG 2.5 w [8 6] 9 d 0 250 m 300 250 l S [] 0 d\n"
WINDOW = (110 * 25.4 / 72, 0, 190 * 25.4 / 72, 105)  # mm on the page: between two masts


@pytest.mark.parametrize("crop", [None, WINDOW])
def test_a_power_line_is_not_a_wall(tmp_path, crop):
    """On the plate of a suburb three power lines were walls across streets and meadows (31 December 2026)."""
    m = read(drawn(tmp_path / "a.pdf", WALL + POWER), crop)
    lines = {round(300 - c.prim.lines[0].centroid.y): c.source for c in m.items if c.prim.kind == "stroke" and c.prim.extent_mm > 5}
    assert lines == {50: "barrier", 150: "power_line"}
    assert {c.source for c in m.items if c.prim.kind == "stroke" and c.prim.extent_mm < 5} == (set() if crop else {"power_line"})
    assert all(p.geom.bounds[1] > 240 for p in m.objects["barrier"])  # nothing of it on the plate


def test_marks_painted_before_a_line_elsewhere_are_not_its_masts(tmp_path):
    away = b"0 0 0 RG 1.2 w 100 98 m 100 102 l S 1 w 0 150 m 300 150 l S\n"
    grey = b"0.5 0.5 0.5 RG 1.2 w 100 248 m 100 252 l S 0 0 0 RG 1 w 0 250 m 300 250 l S\n"
    m = read(drawn(tmp_path / "a.pdf", away + grey))
    assert [c.source for c in m.items if c.prim.kind == "stroke" and c.prim.extent_mm > 5] == ["barrier", "barrier"]


@pytest.mark.parametrize("language", ["it", "en"])
def test_a_railway_is_not_on_the_plate_and_whoever_reads_it_is_told(tmp_path, language):
    """The guidebook has no symbol for it, and crossing it is dangerous: until 31 December 2026 nothing said it was there."""
    said = {"it": "una ferrovia o una linea del tram", "en": "a railway or a tram line"}[language]
    where = {"it": "nella fascia in alto", "en": "along the top"}[language]
    for content, there in ((WALL + RAILWAY, True), (WALL + POWER, False)):
        cfg = load_config(overrides=["output.width_mm=200", f"output.language={language}"])
        m = build_map(load_scene(drawn(tmp_path / "a.pdf", content), 0, None, cfg.smoothing.curve_step_mm), cfg)
        assert all(c.source != "barrier" for c in m.items if c.prim.kind == "stroke" and c.prim.width_mm > 0.36)
        t = build_layers(m, cfg, None, "", ())
        told = [line for line in reader_text(t, cfg, {"total_height_mm": 5.0}).splitlines() if said in line]
        assert (t.railway is not None) == there and len(told) == there
        assert not there or where in told[0]
        assert any(said in w for w in input_warnings({}, cfg, [], railway=t.railway_text)) == there
    i18n.set_language("it")


def test_a_railway_that_is_on_the_plate_needs_no_warning(tmp_path):
    cfg = load_config(overrides=["output.width_mm=200", "class.railway.role=object", "class.railway.height_mm=0.6"])
    m = build_map(load_scene(drawn(tmp_path / "a.pdf", RAILWAY), 0, None, cfg.smoothing.curve_step_mm), cfg)
    t = build_layers(m, cfg, None, "", ())
    assert t.railway is None and any(lyr.cls == "railway" for lyr in t.layers)


def test_a_bench_is_not_on_the_plate_unless_asked_and_a_monument_is(tmp_path):
    """The website draws every bench and bin of OpenStreetMap as an X: up to 35 crosses on one plate of a park. Its lines are as wide
    as those round a building."""
    benches = b"".join(b"0 0 0 RG 0.65 w %d 100 m %d 103.25 l S %d 103.25 m %d 100 l S\n" % (x, x + 3, x, x + 3) for x in (50, 150, 250))
    k = 0.5523 * 3
    ring = b"1 1 1 rg 0 0 0 RG 1.2 w 103 200 m 103 %f %f 203 100 203 c %f 203 97 %f 97 200 c 97 %f %f 197 100 197 c %f 197 103 %f 103 200 c h B\n" % (
        200 + k, 100 + k, 100 - k, 200 + k, 200 - k, 100 - k, 100 + k, 200 - k)
    dot = b"0 0 0 rg 99 199 2 2 re f\n"
    m = read(drawn(tmp_path / "a.pdf", benches + ring + dot))
    found = [(c.source, c.cls, c.role) for c in m.items if c.source in ("bench", "man_made_object")]
    assert sorted(found) == [("bench", "bench", "ignore")] * 6 + [("man_made_object", "man_made_object", "object")]
    m = read(drawn(tmp_path / "b.pdf", benches, producer="Another program"))
    assert [c.source for c in m.items if c.prim.kind == "stroke"] == ["man_made_object"] * 6  # there a mapper chose to draw it
    cfg = load_config(overrides=["output.width_mm=200", "class.bench.enabled=true"])
    t = build_layers(build_map(load_scene(tmp_path / "a.pdf", 0, None, cfg.smoothing.curve_step_mm), cfg), cfg, None, "", ())
    crosses = next(lyr for lyr in t.layers if lyr.cls == "bench").geom
    assert len(crosses.geoms) == 3 and "panchina o cestino" in reader_text(t, cfg, {"total_height_mm": 5.0})


def test_stream_stripes_and_paths(tmp_path):
    m = read(sheet(tmp_path / "oom.pdf"))
    got = {(c.prim.kind, c.prim.rgb, round(c.prim.width_mm, 2), c.prim.dashed): c.source for c in m.items}
    assert got[("stroke", (0, 0, 0), 0.56, False)] == "outline"  # the bank: not a wall in front of the water
    assert got[("stroke", (0, 0, 0), 0.35, False)] == "barrier"  # a wall or a fence is still one
    assert got[("stroke", (0, 0, 0), 0.53, False)] == "paved"
    assert got[("stroke", (0, 0, 0), 0.53, True)] == "paved"  # a path, here often the only way through
    assert "unclassified" not in got.values()
    assert m.terrain["water"].area == pytest.approx(60 * 60 + 300 * 3, rel=0.01)
    assert m.terrain["forest"].area == pytest.approx(100 * 100, rel=0.01)  # the whole striped area, not one tile


def test_the_rules_do_not_exist_for_other_programs(tmp_path):
    m = read(sheet(tmp_path / "ocad.pdf", "OCAD"))
    assert "water" not in m.terrain and "forest" not in m.terrain
    assert all(c.prim.kind != "pattern" for c in m.items)  # a tile no rule knows is left out, as before
