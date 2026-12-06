"""Stairs (ISSprOM 532) as low ridges, one per step, on flat street (3 December 2026, LVE:
a ruled rectangle). The steps are thin lines that the rules took as outlines, so a stairway
was flat street with nothing to tell it. Short lines side by side are stairs only between two
sides: the tags of a cliff touch a line at one end, a pattern touches none."""

import pymupdf
import pytest
from sample_map import CROP_MM, NAVILE

from pdf_map_to_stl.compose import build_map, classify
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import PT_TO_MM, load_scene

MM = 72 / 25.4
BLACK, PAVED, WHITE = (35, 31, 32), (245, 220, 196), (255, 255, 255)
STEPS_X = (45.0, 45.7, 46.4, 47.1, 47.8)  # five steps 0.7 mm apart, as on the maps


def sheet(path):
    """Paved ground with: a stairway (two sides, five steps between them, white inside); the
    tags of a cliff (thin lines touching the cliff at one end only); a pattern of the same
    short lines with no sides."""
    doc = pymupdf.open()
    page = doc.new_page(width=100 * MM, height=100 * MM)

    def rect(rgb, x0, y0, x1, y1):
        page.draw_rect(pymupdf.Rect(x0 * MM, y0 * MM, x1 * MM, y1 * MM), color=None, fill=tuple(v / 255 for v in rgb))

    def line(x0, y0, x1, y1, width_mm):
        page.draw_line((x0 * MM, y0 * MM), (x1 * MM, y1 * MM), color=tuple(v / 255 for v in BLACK), width=width_mm * MM)

    rect(PAVED, 0, 0, 100, 100)
    rect(WHITE, 44.0, 50.0, 49.0, 52.0)  # the white of the stairway
    for y in (50.0, 52.0):  # its sides
        line(40, y, 60, y, 0.1)
    for x in STEPS_X:
        line(x, 50.0, x, 52.0, 0.1)
    line(40, 30.0, 60, 30.0, 0.5)  # a cliff, and its tags on one side
    for x in STEPS_X:
        line(x, 30.25, x, 31.0, 0.1)
    for x in STEPS_X:  # a pattern: no sides
        line(x, 70.0, x, 72.0, 0.1)
    doc.save(path)
    return path


def _steps(items):
    return sorted(round(c.prim.lines[0].centroid.y * PT_TO_MM, 1) for c in items if c.source == "stairs")


def test_only_the_steps_between_two_sides_are_stairs(tmp_path):
    pdf = sheet(tmp_path / "scale.pdf")
    cfg = load_config()
    items = classify(load_scene(pdf, 0, None, cfg.smoothing.curve_step_mm), cfg)
    assert _steps(items) == [51.0] * len(STEPS_X)  # the stairway; not the tags, not the pattern
    assert all(c.cls == "stairs" and c.role == "object" for c in items if c.source == "stairs")


def test_flat_street_under_the_stairway(tmp_path):
    pdf = sheet(tmp_path / "scale.pdf")
    cfg = load_config()
    m = build_map(load_scene(pdf, 0, None, cfg.smoothing.curve_step_mm), cfg)
    ground = [g for cls, g in m.discs if cls == "paved"]
    assert len(ground) == 1
    x0, y0, x1, y1 = (v * PT_TO_MM for v in ground[0].bounds)  # first step to last, side to side
    assert (x0, x1) == pytest.approx((45.0, 47.8), abs=0.1) and (y1 - y0) == pytest.approx(2.0, abs=0.1)
    off = load_config(overrides=("recognition.stairs_ground=",))
    assert not build_map(load_scene(pdf, 0, None, off.smoothing.curve_step_mm), off).discs


def test_off_as_before(tmp_path):
    pdf = sheet(tmp_path / "scale.pdf")
    cfg = load_config(overrides=("class.stairs.enabled=false",))
    assert _steps(classify(load_scene(pdf, 0, None, cfg.smoothing.curve_step_mm), cfg)) == []


@pytest.fixture(scope="module")
def navile(tmp_path_factory):
    out = tmp_path_factory.mktemp("navile_stairs")
    return build(BuildOptions(NAVILE, out, crop_mm=CROP_MM, scale=1000.0, settings=("simple",), validate=False)), out


@pytest.mark.slow
def test_on_the_navile_plate_the_steps_are_low_ridges_on_the_street(navile):
    r, out = navile
    stairs = [lyr for lyr in r["layers"] if lyr["class"] == "stairs"]
    assert stairs and stairs[0]["role"] == "object" and stairs[0]["height_mm"] == pytest.approx(0.6)
    check = r["tactile_check"]
    assert "stairs" not in check["hidden_objects"]["by_class"]  # not sunk in green, not lost inside the walls
    assert not any(k in ("stairs",) for k in check["narrow_gaps"]["by_class"])  # close on purpose
    assert "Righe basse: scale." in (out / "description.txt").read_text(encoding="utf-8")
    assert r["stl"]["open_edges"] == 0


def test_the_legend_sample_is_a_few_steps():
    cfg = load_config()
    legend = build_legend(["stairs"], cfg)
    sample = next(lyr for lyr in legend.layers if lyr.cls == "stairs")
    assert len(list(polygons(sample.geom))) == 4 and sample.height_mm == pytest.approx(0.6)


@pytest.mark.parametrize("setting, word", [("class.stairs.feel=stairs", "feel"), ("recognition.stairs_ground=tree", "stairs_ground"),
                                           ("recognition.stairs_min_steps=1", "stairs_min_steps")])
def test_wrong_settings_are_refused(setting, word):
    with pytest.raises(ValueError, match=word):
        load_config(overrides=(setting,))
