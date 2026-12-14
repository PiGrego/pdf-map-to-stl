"""Rounded or sharp edges of the textures (2 December 2026: "cambia il feeling se la texture è
smussata oppure no... il prato lo farei con una texture smussata... una texture dal bordo
netto per cose human made"). Sharp edges feel stronger, and readers differ on which they
like (docs/FONTI.md): a setting for every pattern, "Bordo del motivo" in the Adjust page."""

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely.geometry import box

from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.model3d import _cross_section, texture_round_mm, texture_solid
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.tuner import _pattern


def test_what_grows_is_round_and_what_is_built_is_sharp():
    edges = {name: tex.edge for name, tex in load_config().textures.items()}
    assert edges == {"dots": "dome", "big_dots": "round", "rings": "round", "waves": "round", "hatching": "sharp",
                     "squares": "sharp", "crosshatch": "sharp", "crosshatch_round": "round", "maze": "sharp",
                     "stripes": "sharp", "concentric": "round", "bumps": "dome"}  # plants and portici rounded (5 December 2026), meadow
    # dots small domes (6 December 2026)
    with pytest.raises(ValueError, match="edge"):
        load_config(overrides=("texture.dots.edge=soft",))


def test_how_round_each_pattern_is():
    lib = load_config().textures
    assert texture_round_mm(lib["dots"], 0.4) == 0.4  # half of a 0.8 mm dot, no more than its height
    assert texture_round_mm(lib["big_dots"], 0.4) == 0.4  # half of a 1.6 mm dot, but no more than its height
    assert texture_round_mm(lib["waves"], 0.4) == 0.4  # half of a 0.8 mm ridge
    assert texture_round_mm(lib["rings"], 0.4) == 0.4  # half of the ring's wall (0.8)
    assert texture_round_mm(lib["hatching"], 0.4) == 0.0


def test_a_round_edge_narrows_to_the_top():
    cs = _cross_section(box(0, 0, 1.2, 1.2))
    sharp, rounded = texture_solid(cs, 0.0, 0.4), texture_solid(cs, 0.0, 0.4, 0.4)
    assert sharp.slice(0.38).area() == pytest.approx(1.44, rel=0.01)
    assert rounded.slice(0.38).area() < 0.6  # the top is narrower
    assert rounded.slice(0.02).area() == pytest.approx(1.44, rel=0.01)  # the same foot
    assert rounded.bounding_box()[5] == pytest.approx(0.4) and rounded.volume() < sharp.volume() * 0.85


@pytest.mark.slow
def test_a_plate_with_rounded_dots_is_whole(tmp_path):
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False))
    assert r["stl"]["open_edges"] == 0 and not any(p.get("open_edges") for p in r["parts"])


def test_the_adjust_page_knows_the_edge():
    assert _pattern(load_config().textures["dots"])["edge"] == "dome"
    assert _pattern(load_config().textures["hatching"])["edge"] == "sharp"
