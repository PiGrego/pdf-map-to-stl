"""Maps drawn with OpenOrienteering Mapper have colours of their own (buildings #666666, not the
grey of OCAD maps). The program reads in the PDF which program made it, and uses the rules of
that program ([[symbol]] maker) only there: the three event maps of Bologna were refused by
the app (77 % of unknown colours) until 6 December 2026; the OCAD maps do not change."""

import tomllib
from pathlib import Path

import pymupdf
import pytest
from sample_map import NAVILE

from pdf_map_to_stl.compose import classify
from pdf_map_to_stl.config import DEFAULT_CONFIG, load_config
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import load_scene

MM = 72 / 25.4
MAPPER = "OpenOrienteering Mapper"
PAVED, BUILDING, FORBIDDEN, OPEN_LAND = (241, 201, 169), (102, 102, 102), (158, 186, 29), (255, 186, 54)
BLACK = (0, 0, 0)


def town(path: Path, creator: str, building=BUILDING) -> Path:
    """A 60 x 60 mm sheet of a town, in Mapper's colours: streets, two buildings with a thin
    outline, a garden that shall not be entered, a lawn and a wall 0.4 mm thick."""
    doc = pymupdf.open()
    page = doc.new_page(width=60 * MM, height=60 * MM)

    def area(rgb, x0, y0, x1, y1, outline=False):
        page.draw_rect(pymupdf.Rect(x0 * MM, y0 * MM, x1 * MM, y1 * MM), fill=tuple(v / 255 for v in rgb),
                       color=(0, 0, 0) if outline else None, width=0.14 * MM if outline else 0)

    area(PAVED, 0, 0, 60, 60)
    area(building, 5, 5, 25, 25, outline=True)
    area(building, 35, 5, 55, 25, outline=True)
    area(FORBIDDEN, 5, 35, 25, 55)
    area(OPEN_LAND, 35, 35, 55, 55)
    page.draw_line(pymupdf.Point(30 * MM, 30 * MM), pymupdf.Point(30 * MM, 58 * MM), color=(0, 0, 0), width=0.4 * MM)
    doc.set_metadata({"creator": creator, "producer": "Qt 5.12.10"})
    doc.save(path)
    return path


def classes(pdf: Path) -> dict[tuple, str]:
    """The class of each kind of symbol of a sheet: (kind, colour, width) -> class."""
    cfg = load_config()
    items = classify(load_scene(pdf, 0, None, cfg.smoothing.curve_step_mm), cfg)
    return {(c.prim.kind, c.prim.rgb, round(c.prim.width_mm, 2)): c.source for c in items}


@pytest.mark.slow
def test_the_pdf_says_which_program_made_it(tmp_path):
    assert MAPPER in load_scene(town(tmp_path / "m.pdf", MAPPER)).maker
    assert MAPPER not in load_scene(NAVILE).maker


def test_mapper_colours_on_a_mapper_map(tmp_path):
    got = classes(town(tmp_path / "m.pdf", MAPPER))
    assert got[("fill", BUILDING, 0)] == "building"
    assert got[("fill", PAVED, 0)] == "paved"
    assert got[("fill", FORBIDDEN, 0)] == "forbidden"
    assert got[("fill", OPEN_LAND, 0)] == "open_land"
    assert got[("stroke", BLACK, 0.4)] == "barrier"  # thick black lines are walls
    assert got[("stroke", BLACK, 0.14)] != "barrier"  # the thin ones around buildings are not


def test_mapper_rules_do_not_exist_for_other_programs(tmp_path):
    """The same sheet said to come from OCAD: Mapper's colours are unknown. Its black wall is one there too: four club maps
    have their walls in pure black (missing from the plate until 27 December 2026)."""
    got = classes(town(tmp_path / "o.pdf", "OCAD 2018"))
    assert got[("fill", BUILDING, 0)] == "unclassified"
    assert got[("fill", FORBIDDEN, 0)] == "unclassified"
    assert got[("stroke", BLACK, 0.4)] == "barrier"


def test_walls_in_pure_black_are_walls_and_the_frame_of_the_page_is_not(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=297 * MM, height=210 * MM)
    page.draw_rect(pymupdf.Rect(5 * MM, 5 * MM, 292 * MM, 205 * MM), color=(0, 0, 0), width=0.4 * MM)
    for y, w in ((40, 0.14), (60, 0.32), (80, 0.5), (100, 0.7)):
        page.draw_line(pymupdf.Point(40 * MM, y * MM), pymupdf.Point(90 * MM, y * MM), color=(0, 0, 0), width=w * MM)
    doc.set_metadata({"creator": "OCAD 2018"})
    doc.save(tmp_path / "a.pdf")
    cfg = load_config()
    items = classify(load_scene(tmp_path / "a.pdf", 0, None, cfg.smoothing.curve_step_mm), cfg)
    got = {(round(c.prim.width_mm, 2), c.prim.extent_mm > 200): c.source for c in items}
    assert got == {(0.4, True): "outline", (0.14, False): "outline", (0.32, False): "barrier", (0.5, False): "barrier",
                   (0.7, False): "outline"}


def test_not_even_as_a_nearest_colour(tmp_path):
    """A grey close to Mapper's building grey is taken for a building on a Mapper map (nearest
    colour), and stays unknown on a map of another program."""
    near = (106, 106, 106)
    assert classes(town(tmp_path / "m.pdf", MAPPER, near))[("fill", near, 0)] == "building"
    assert classes(town(tmp_path / "o.pdf", "OCAD 2018", near))[("fill", near, 0)] == "unclassified"


def test_rules_of_a_program_come_first_and_are_told_apart():
    """The first rule that matches wins: rules with a maker come before the others, so Mapper's
    walls are found before the black frame rule; and every maker rule says which symbol it is."""
    rules = tomllib.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))["symbol"]
    makers = [bool(r.get("maker")) for r in rules]
    assert any(makers) and makers == sorted(makers, reverse=True)
    assert all(r["isom"].strip() for r in rules if r.get("maker"))
    assert {r["maker"] for r in rules if r.get("maker")} == {MAPPER, "OpenOrienteeringMap", "OpenOrienteeringMap StreetO"}


def test_a_misspelt_rule_key_is_an_error(tmp_path):
    text = DEFAULT_CONFIG.read_text(encoding="utf-8").replace(f'maker = "{MAPPER}"', f'makr = "{MAPPER}"', 1)
    (tmp_path / "c.toml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="makr"):
        load_config(tmp_path / "c.toml")


@pytest.mark.slow
def test_the_app_gives_a_plate_and_the_notes_say_why(tmp_path):
    """A whole build of the Mapper sheet: every colour known, so the app gives the plate; the
    build notes and the report name the program."""
    r = build(BuildOptions(town(tmp_path / "m.pdf", MAPPER), tmp_path / "out", width_mm=60.0, validate=False))
    assert r["readable"] and r["unknown_share"] == 0.0 and r["unknown_symbols"] == 0
    assert MAPPER in r["recognition"]["maker"] and r["recognition"]["maker_rules"] > 20
    assert r["stl"]["open_edges"] == 0
    notes = (tmp_path / "out" / "build_notes.txt").read_text(encoding="utf-8")
    assert f"PDF fatto con {MAPPER}" in notes
