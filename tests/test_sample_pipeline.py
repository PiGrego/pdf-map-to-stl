"""End-to-end checks on part of the Navile map (tests/sample_map.py)."""

import hashlib
from pathlib import Path

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.i18n import version_text
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import load_scene


@pytest.fixture(scope="module")
def mapmodel():
    return build_map(load_scene(NAVILE, crop_mm=CROP_MM), load_config())


def test_dot_screens_become_402_areas(mapmodel):
    dots = [c for c in mapmodel.items if c.prim.kind == "dots"]
    assert len(dots) == 8
    assert {c.cls for c in dots} == {"open_land"}
    assert all(c.isom.startswith("402") for c in dots)


def test_every_symbol_on_the_page_is_classified(mapmodel):
    assert [c for c in mapmodel.items if c.cls == "unclassified"] == []


def test_visible_terrain_tiles_the_page_without_overlap(mapmodel):
    page_area = mapmodel.scene.width_pt * mapmodel.scene.height_pt
    geoms = list(mapmodel.terrain.values())
    assert sum(g.area for g in geoms) == pytest.approx(page_area, rel=1e-6)
    for i, a in enumerate(geoms):
        for b in geoms[i + 1 :]:
            assert a.intersection(b).area < 1e-6


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_full_build_is_valid_and_deterministic(tmp_path):
    r1 = build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=tmp_path / "a"))
    build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=tmp_path / "b"))
    assert r1["stl"]["genus"] == 0
    assert r1["stl"]["status"].endswith("NoError")
    assert r1["validation"]["metrics"]["accuracy"] >= 0.995
    assert r1["validation"]["metrics"]["evaluated_share"] >= 0.75
    assert version_text() in (tmp_path / "a" / "build_notes.txt").read_text(encoding="utf-8")  # whoever reports says which
    for name in ("model.stl", "legend.stl", "description.txt", "build_notes.txt", "classes.png", "symbols.csv", "layers.svg", "settings_used.toml"):
        assert _sha(tmp_path / "a" / name) == _sha(tmp_path / "b" / name), name


def test_crop_selects_part_of_the_page():
    scene = load_scene(NAVILE, crop_mm=(80, 195, 100, 210))
    x0, y0, x1, y1 = scene.page_rect
    assert (x1 - x0) * 25.4 / 72 == pytest.approx(20)
    assert (y1 - y0) * 25.4 / 72 == pytest.approx(15)


def test_heights_file_overrides_config(tmp_path):
    h = tmp_path / "heights.toml"
    h.write_text("[output]\nbase_mm = 3.0\n[class.building]\nheight_mm = 1.5\n", encoding="utf-8")
    cfg = load_config(heights=h)
    assert cfg.base_mm == 3.0
    assert cfg.classes["building"].height_mm == pytest.approx(1.56)  # 1.5 as 13 whole layers of 0.12 mm ([print])
    assert cfg.classes["barrier"].height_mm == load_config().classes["barrier"].height_mm


def test_heights_file_rejects_unknown_class(tmp_path):
    h = tmp_path / "heights.toml"
    h.write_text("[class.not_a_class]\nheight_mm = 1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(heights=h)


def test_region_makes_a_small_test_tile(tmp_path):
    r = build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=tmp_path, region_mm=(40, 30, 70, 50), validate=False))
    assert r["model"]["width_mm"] == pytest.approx(30)
    assert r["model"]["height_mm"] == pytest.approx(20)
    assert r["stl"]["genus"] == 0
