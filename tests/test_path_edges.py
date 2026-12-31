"""A path is not an obstacle. On maps drawn larger than the one the rules were measured on, the
outlines of areas are as wide as thin walls, and the two edges of a path became two walls; a
dashed path became a row of small walls. Now a wall is told from an outline by the lines
around the buildings of the map itself."""

import pymupdf
import pytest
from sample_map import CROP_MM, NAVILE

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.outlines import DASH_NOTE, NOTE, ROW_NOTE, beside
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import load_scene

MM = 72 / 25.4
BLACK, YELLOW, PAVED, BUILDING = ((35, 31, 32), (254, 191, 80), (245, 220, 196), (138, 140, 142))
ALL = (0, 0, 100, 100)


def _c(rgb):
    return tuple(v / 255 for v in rgb)


def sheet(path, outline=0.2, edge=0.2, lines=(), buildings=True, size=100):
    """Open land; two buildings with an outline (about 160 mm of it) at the bottom; a path from left to right at
    y = 40..43, with a line along each edge; and ``lines``: (x0, y0, x1, y1, width)."""
    doc = pymupdf.open()
    page = doc.new_page(width=size * MM, height=100 * MM)
    r = lambda *v: pymupdf.Rect(*(x * MM for x in v))
    page.draw_rect(r(0, 0, size, 100), color=None, fill=_c(YELLOW))
    page.draw_rect(r(0, 40, size, 43), color=None, fill=_c(PAVED))
    for x in (10, 50) if buildings else ():
        page.draw_rect(r(x, 70, x + 30, 80), color=None, fill=_c(BUILDING))
        page.draw_rect(r(x, 70, x + 30, 80), color=_c(BLACK), width=outline * MM)
    for y in (40, 43):
        page.draw_line(pymupdf.Point(5 * MM, y * MM), pymupdf.Point((size - 5) * MM, y * MM), color=_c(BLACK), width=edge * MM)
    for x0, y0, x1, y1, w in lines:
        page.draw_line(pymupdf.Point(x0 * MM, y0 * MM), pymupdf.Point(x1 * MM, y1 * MM), color=_c(BLACK), width=w * MM)
    doc.save(path)
    return path


def _map(pdf, crop=None, **more):
    cfg = load_config(**more)
    return build_map(load_scene(pdf, 0, crop, cfg.smoothing.curve_step_mm), cfg)


def _walls(m):
    return [c for c in m.items if c.source == "barrier"]


def test_the_edges_of_a_path_are_not_walls(tmp_path):
    pdf = sheet(tmp_path / "a.pdf", lines=[(10, 20, 60, 20, 0.4)])  # and a wall, twice as wide
    before = _map(pdf, overrides=("recognition.outline_width_mm=0", "recognition.dashed_gap_mm=0", "recognition.path_dash_width=0"))
    m = _map(pdf)
    assert len(_walls(before)) >= 5  # the buildings, the two edges and the wall
    (wall,) = _walls(m)
    assert wall.prim.width_mm == pytest.approx(0.4, abs=0.01)
    assert m.outlines["width_mm"] == 0.2 and m.outlines["outlines"] >= 4
    assert all(c.isom.endswith(NOTE) for c in m.items if c.source == "outline")
    assert m.terrain["paved"].equals(before.terrain["paved"])  # lines do not change the ground


def test_a_wall_as_wide_as_on_the_sample_stays_a_wall(tmp_path):
    m = _map(sheet(tmp_path / "a.pdf", outline=0.12, edge=0.12, lines=[(10, 20, 60, 20, 0.2)]))
    assert [c.prim.width_mm for c in _walls(m)] == [pytest.approx(0.2, abs=0.01)] and m.outlines["outlines"] == 0


def test_the_dashes_along_a_path_and_across_a_junction(tmp_path):
    # Outlines of 0.14; the edges of a second path are dashes of 0.16. One dash, at the junction, lies
    # on the first path, with paved ground on both sides.
    dashes = [(x, 40, x + 2.2, 40, 0.16) for x in range(10, 60, 3)] + [(70, 41.5, 72.2, 41.5, 0.16)]
    m = _map(sheet(tmp_path / "a.pdf", outline=0.14, edge=0.14, lines=dashes))
    assert not _walls(m) and m.outlines["dashes"] == len(dashes)
    assert sum(c.isom.endswith(DASH_NOTE) for c in m.items) == len(dashes)
    # The same dashes away from paved ground, and with gaps too wide for a dashed line, are walls.
    far = [(x, 20, x + 2.2, 20, 0.16) for x in range(10, 90, 5)]
    assert len(_walls(_map(sheet(tmp_path / "b.pdf", outline=0.14, edge=0.14, lines=far)))) == len(far)


def test_a_dashed_path_is_not_a_row_of_walls(tmp_path):
    row = [(x / 10, 20, x / 10 + 0.9, 20, 0.3) for x in range(100, 300, 11)]
    m = _map(sheet(tmp_path / "a.pdf", outline=0.14, edge=0.14, lines=row))
    assert not _walls(m) and m.outlines["rows"] == len(row)
    assert {c.source for c in m.items if c.isom.endswith(ROW_NOTE)} == {"footpath"}
    off = _map(sheet(tmp_path / "a2.pdf", outline=0.14, edge=0.14, lines=row), overrides=("recognition.dashed_gap_mm=0",))
    assert len(_walls(off)) == len(row)


@pytest.mark.parametrize("lines", [
    [(10, 20, 10.9, 20, 0.3), (11.1, 20, 11.7, 20, 0.3)],  # two only, one longer than the other
    [(10, 20, 10.9, 20, 0.3), (11.6, 20, 12.5, 20, 0.3)],  # two only, farther apart than the standards draw them
    [(x, 20, x + 2.2, 20, 0.6) for x in (10, 12.5, 15, 17.5)],  # too wide for a path
    [(x, 20, x + 1.8, 20, 0.4) for x in (10, 12.4, 14.8)],  # as wide as a wall: its pieces between the gates
    [(x, 20, x + 3.8, 20, 0.3) for x in (10, 14.3, 18.6)],  # too long for dashes: pieces of wall
    [(10, 20 + i * 1.0, 11, 20 + i * 1.0, 0.3) for i in range(6)],  # side by side: steps or ticks, not a row
    [(10, 20, 12, 20, 0.3), (12.5, 20.5, 12.5, 22.5, 0.3), (12, 23, 10, 23, 0.3), (9.5, 22.5, 9.5, 20.5, 0.3)],  # a square
])
def test_what_is_not_a_dashed_path_stays_a_wall(tmp_path, lines):
    m = _map(sheet(tmp_path / "a.pdf", outline=0.14, edge=0.14, lines=lines))
    assert len(_walls(m)) == len(lines) and m.outlines["rows"] == 0


@pytest.mark.parametrize("lines", [
    [(10, 20, 10.9, 20, 0.3), (11.1, 20, 12.0, 20, 0.3)],  # two dashes: the shortest path of the standards
    [(10, 20, 10.45, 20, 0.2), (10.65, 20, 11.55, 20, 0.2), (11.75, 20, 12.2, 20, 0.2)],  # one, and half a dash at each end
    [(10, 20, 10.9, 20, 0.3), (11.1, 20, 11.55, 20, 0.3), (11.75, 20, 12.65, 20, 0.3)],  # past half a dash the next one is near too
])
def test_the_shortest_path_of_the_standards_is_a_path(tmp_path, lines):
    m = _map(sheet(tmp_path / "a.pdf", outline=0.14, edge=0.14, lines=lines))
    assert not _walls(m) and m.outlines["rows"] >= 1


def test_a_path_that_the_pdf_holds_as_one_line_is_a_path(tmp_path):
    # OpenOrienteering Mapper writes a dashed path so (a park, 27 December 2026); a wall in one piece stays a wall.
    pdf = sheet(tmp_path / "a.pdf", outline=0.14, edge=0.14, lines=[(10, 30, 14, 30, 0.27)])
    doc = pymupdf.open(pdf)
    shape = doc[0].new_shape()
    for x in range(4):
        shape.draw_line(pymupdf.Point((20 + 1.8 * x) * MM, 20 * MM), pymupdf.Point((21.5 + 1.8 * x) * MM, 20 * MM))
    shape.finish(color=_c(BLACK), width=0.27 * MM, closePath=False)
    shape.commit()
    doc.save(tmp_path / "b.pdf")
    m = _map(tmp_path / "b.pdf")
    assert m.outlines["rows"] == 1 and [round(c.prim.extent_mm) for c in _walls(m)] == [4]


def test_a_low_wall_in_pieces_is_not_a_path(tmp_path):
    # The parapet of a portico: a line with a black dot in the middle (513.1), then a gap, then another.
    row = [(x, 20, x + 1.8, 20, 0.21) for x in (10, 12.3, 14.6, 16.9)]
    pdf = sheet(tmp_path / "a.pdf", outline=0.14, edge=0.14, lines=row)
    assert not _walls(_map(pdf))  # with no dots: a path
    doc = pymupdf.open(pdf)
    for x, *_ in row:
        doc[0].draw_circle(pymupdf.Point((x + 0.9) * MM, 20 * MM), 0.3 * MM, color=None, fill=_c(BLACK))
    doc.save(tmp_path / "b.pdf")
    assert len(_walls(_map(tmp_path / "b.pdf"))) == len(row)


def test_a_window_without_buildings_asks_the_whole_page(tmp_path):
    pdf = sheet(tmp_path / "a.pdf")
    park = _map(pdf, (0, 10, 100, 60))
    assert park.outlines["width_mm"] == 0.2 and not _walls(park)
    # ...and where the page has none either, the rules decide alone.
    wild = _map(sheet(tmp_path / "b.pdf", buildings=False), (0, 10, 100, 60))
    assert wild.outlines["width_mm"] == 0.0 and len(_walls(wild)) == 2


def test_what_was_told_by_hand_stays(tmp_path):
    pdf = sheet(tmp_path / "a.pdf")
    known = '[{ kind = "stroke", rgb = "#231f20", width_mm = 0.2, class = "barrier" }]'
    assert len(_walls(_map(pdf, overrides=(f"recognition.known={known}",)))) >= 4


@pytest.mark.slow
def test_the_sample_map_does_not_change():
    on = _map(NAVILE, CROP_MM)
    off = _map(NAVILE, CROP_MM, overrides=("recognition.outline_width_mm=0", "recognition.dashed_gap_mm=0", "recognition.path_dash_width=0"))
    assert on.outlines["width_mm"] == 0.12 and not any(on.outlines[k] for k in ("outlines", "dashes", "rows"))
    assert [(c.source, c.isom) for c in on.items] == [(c.source, c.isom) for c in off.items]


@pytest.mark.slow
def test_the_reader_and_the_maker_are_told(tmp_path):
    r = build(BuildOptions(sheet(tmp_path / "a.pdf"), tmp_path / "out", width_mm=100.0, validate=False))
    assert r["outlines"]["outlines"] >= 4
    assert "non sono muri" in (tmp_path / "out" / "build_notes.txt").read_text(encoding="utf-8")
    assert "muri" not in (tmp_path / "out" / "description.txt").read_text(encoding="utf-8")


def test_beside_counts_one_side_and_at_least_one(tmp_path):
    m = _map(sheet(tmp_path / "a.pdf", lines=[(10, 41.5, 30, 41.5, 0.2), (10, 20, 30, 20, 0.2)]))
    by_y = {round(c.prim.lines[0].coords[0][1] / MM): beside(c.prim, m.terrain["paved"]) for c in m.items
            if c.prim.kind == "stroke" and c.prim.lines and c.prim.extent_mm < 25}
    assert by_y[42 if 42 in by_y else 41] == (0.0, 1.0) and by_y[20] == (0.0, 0.0)
    edge = next(c for c in m.items if c.prim.extent_mm > 80 and c.prim.kind == "stroke")
    assert beside(edge.prim, m.terrain["paved"]) == (1.0, 1.0)


@pytest.mark.parametrize("setting", ["outline_width_mm=-1", "outline_width_mm=thick", "outline_margin=0.5", "dashed_gap_mm=-1",
                                     "path_dash_width=-1", "path_dash_mm=-1"])
def test_the_settings_are_checked(setting):
    with pytest.raises(ValueError, match="outline_width_mm|outline_margin"):
        load_config(overrides=(f"recognition.{setting}",))
