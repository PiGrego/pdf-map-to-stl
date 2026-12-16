"""Sizes the reader feels are settings; the build notes say when the mesh repair failed, and the report counts
the specks too small to print (external review of 16 December 2026: T-04, K-02, K-03)."""

from types import SimpleNamespace

import pytest
from shapely.geometry import box

from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.model3d import margins, recess_depth, specks
from pdf_map_to_stl.pipeline import input_warnings


def test_the_new_settings_keep_the_sizes_of_before():
    """The plates do not change: each setting starts at the value the code had."""
    cfg = load_config()
    assert (cfg.info.pad_mm, cfg.info.gap_mm, cfg.features.north_line_mm, cfg.printer.min_floor_mm) == (5.0, 3.0, 1.8, 0.4)


def test_the_margin_round_the_texts_is_the_setting():
    before = margins(load_config(), 170.0, "navile 1:1000", metres_per_mm=1.0)
    after = margins(load_config(overrides=["info.pad_mm=7"]), 170.0, "navile 1:1000", metres_per_mm=1.0)
    assert after.top == pytest.approx(before.top + 4.0)  # 2 mm more above and below the north


def test_the_north_line_is_as_wide_as_the_setting():
    line = ["features.north_style=\"line\""]
    before = margins(load_config(overrides=line), 170.0, "navile")
    after = margins(load_config(overrides=[*line, "features.north_line_mm=2.4"]), 170.0, "navile")
    assert after.line_h == pytest.approx(before.line_h + 0.6)


def test_the_water_leaves_the_plate_the_setting_says():
    assert recess_depth(-5.0, 1.8, 0.4) == pytest.approx(1.4)
    assert recess_depth(-5.0, 1.8, 0.6) == pytest.approx(1.2)
    assert recess_depth(-0.6, 1.8, 0.4) == pytest.approx(0.6)  # shallow water: as deep as asked


@pytest.mark.parametrize("bad", ["info.pad_mm=0", "info.gap_mm=-1", "features.north_line_mm=0", "print.min_floor_mm=0"])
def test_a_size_that_cannot_be_is_refused(bad):
    with pytest.raises(ValueError):
        load_config(overrides=[bad])


def test_specks_too_small_to_print_are_counted():
    speck, area = box(0, 0, 0.1, 0.1), box(10, 10, 20, 20)  # 0.01 mm2 and 100 mm2
    model = SimpleNamespace(layers=[SimpleNamespace(geom=speck.union(area)), SimpleNamespace(geom=area)])
    assert specks(model) == 1


def test_the_notes_say_when_the_repair_failed():
    cfg = load_config()
    assert input_warnings({}, cfg, [{"open_edges": 0}]) == []
    said = input_warnings({}, cfg, [{"open_edges": 0, "definition": {"repair_failed": True}}])
    assert len(said) == 1 and "Bambu Studio" in said[0]
    assert len(input_warnings({}, cfg, [{"open_edges": 0, "repair_failed": True}])) == 1  # a piece written apart
