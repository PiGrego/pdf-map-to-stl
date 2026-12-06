""""Unisci a…" (``class.X.same_as = "Y"``): layer X becomes part of layer Y, with Y's
height and texture, in Y's STL part and Y's legend entry (30 November 2026: "unisci a
deve unire anche gli stl"). Also: the app lists only PDFs that look like maps.
"""

from dataclasses import replace

import pymupdf
import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely.geometry import box

from pdf_map_to_stl.app import AppState
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.model3d import Layer, join_layers
from pdf_map_to_stl.pipeline import BuildOptions, build


def test_a_wall_joined_to_an_area_becomes_part_of_it_and_leaves_the_ground_below():
    cfg = load_config(overrides=("class.barrier.same_as=forbidden",))
    layers = [Layer("forbidden", "terrain", 1.8, box(0, 0, 10, 10)),
              Layer("paved", "terrain", 0.0, box(10, 0, 20, 10)),
              Layer("barrier", "object", 1.8, box(12, 4, 18, 6))]
    out = {lyr.cls: lyr for lyr in join_layers(layers, cfg)}
    assert "barrier" not in out
    assert out["forbidden"].geom.area == pytest.approx(112) and out["forbidden"].height_mm == 1.8
    assert out["paved"].geom.area == pytest.approx(88)  # the ground stays in one piece per place
    assert out["forbidden"].geom.intersection(out["paved"].geom).area == pytest.approx(0)


def test_joined_to_a_class_that_is_off_hides_it_too():
    cfg = load_config(overrides=("class.barrier.same_as=forbidden", "class.forbidden.enabled=false"))
    out = join_layers([Layer("barrier", "object", 1.8, box(0, 0, 1, 5))], cfg)
    assert out == []


@pytest.mark.parametrize("value, words", [("nothing", "another class"), ("barrier", "another class"),
                                          ("forest", "itself joined")])
def test_a_wrong_join_is_an_error_that_says_why(value, words):
    extra = ("class.forest.same_as=open_land",) if words == "itself joined" else ()
    with pytest.raises(ValueError, match=words):
        load_config(overrides=(f"class.barrier.same_as={value}", *extra))


@pytest.mark.slow
def test_joined_layers_make_one_stl_part_and_one_legend_entry(tmp_path):
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False,
                           overrides=("class.barrier.same_as=forbidden",)))
    names = {p["file"] for p in r["parts"]}
    assert not any("barrier" in n for n in names) and any("forbidden" in n for n in names)
    assert r["stl"]["open_edges"] == 0 and all(not p.get("open_edges") for p in r["parts"])
    legend = (tmp_path / "description.txt").read_text(encoding="utf-8")
    assert "- muro" not in legend and "comprende anche: muro" in legend
    notes = (tmp_path / "build_notes.txt").read_text(encoding="utf-8")
    assert "muro in vietato" in notes and "class.NOME.same_as" in notes
    used = (tmp_path / "settings_used.toml").read_text(encoding="utf-8")
    assert 'same_as = "forbidden"' in used


def test_the_app_lists_only_pdfs_that_look_like_maps(tmp_path):
    for name, pages in (("una mappa.pdf", 1), ("una guida.pdf", 3)):
        doc = pymupdf.open()
        for _ in range(pages):
            doc.new_page()
        doc.save(tmp_path / name)
    rules = replace(load_config().app, map_folders=(str(tmp_path),))
    names = [m["name"] for m in AppState(rules, "it", tmp_path).maps()]
    assert names == [f"una mappa ({tmp_path.name})"]
