"""Tags of cliffs off (3 December 2026, the user's choice: only the line of the cliff, high as a
wall; the tags would feel like stairs, and no source was found). The tags are short lines side
by side that touch the cliff at one end only; the rules took them as walls. Ticks across a wall
touch nothing at their ends, steps between two walls touch both: those stay walls."""

import numpy as np
import pymupdf
import pytest

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.pipeline import switchable_classes
from pdf_map_to_stl.scene import PT_TO_MM, load_scene

MM = 72 / 25.4
BLACK, PAVED = (35, 31, 32), (245, 220, 196)
TAGS_X = (45.0, 46.0, 47.0, 48.0, 49.0)  # five tags 1 mm apart, 0.8 mm long, as on the maps
ARC_DEG = range(0, 91, 15)  # seven tags around a bend, 15 degrees apart: they fan out


def sheet(path):
    """Paved ground with: a straight cliff and its tags (y 30); a wall with ticks across it
    (y 50); short walls between two walls, touching both (y 70); a cliff bent round a quarter
    circle with its tags on the outside (around 30, 85)."""
    doc = pymupdf.open()
    page = doc.new_page(width=100 * MM, height=100 * MM)
    page.draw_rect(pymupdf.Rect(0, 0, 100 * MM, 100 * MM), color=None, fill=tuple(v / 255 for v in PAVED))

    def line(points, width_mm):
        page.draw_polyline([(x * MM, y * MM) for x, y in points], color=tuple(v / 255 for v in BLACK), width=width_mm * MM)

    line([(40, 30), (60, 30)], 0.35)  # a cliff, its tags on one side
    for x in TAGS_X:
        line([(x, 30.0), (x, 30.8)], 0.18)
    line([(40, 50), (60, 50)], 0.35)  # a wall, ticks across it
    for x in TAGS_X:
        line([(x, 49.6), (x, 50.4)], 0.18)
    for y in (70.0, 70.8):  # two walls, short walls between them
        line([(40, y), (60, y)], 0.35)
    for x in TAGS_X:
        line([(x, 70.0), (x, 70.8)], 0.18)
    a = np.radians(np.arange(0, 90.5, 1.0))  # a cliff round a bend, its tags on the outside
    line(list(zip(30 + 5 * np.cos(a), 85 - 5 * np.sin(a))), 0.35)
    for d in ARC_DEG:
        r = np.radians(d)
        line([(30 + 5 * np.cos(r), 85 - 5 * np.sin(r)), (30 + 5.8 * np.cos(r), 85 - 5.8 * np.sin(r))], 0.18)
    doc.save(path)
    return path


def _items(pdf, *overrides):
    cfg = load_config(overrides=overrides)
    return build_map(load_scene(pdf, 0, None, cfg.smoothing.curve_step_mm), cfg).items, cfg


def _at(items, source):
    """The middles (page mm, rounded) of the short lines the build gave this class."""
    return sorted((round(c.prim.lines[0].centroid.x * PT_TO_MM, 1), round(c.prim.lines[0].centroid.y * PT_TO_MM, 1))
                  for c in items if c.source == source and c.prim.extent_mm < 2)


def test_tags_of_cliffs_are_off_and_the_cliff_stays_a_wall(tmp_path):
    items, cfg = _items(sheet(tmp_path / "scarpate.pdf"))
    tags = _at(items, "cliff_tags")
    assert [p for p in tags if p[1] == 30.4] == [(x, 30.4) for x in TAGS_X]  # the straight cliff
    assert len(tags) == len(TAGS_X) + len(ARC_DEG)  # and all around the bend
    assert all(c.role == "ignore" for c in items if c.source == "cliff_tags")  # off: not on the model
    cliffs = [c for c in items if c.source == "barrier" and c.role == "object" and c.prim.extent_mm > 5]
    assert len(cliffs) == 5  # the two cliffs and the three walls stay walls
    assert "cliff_tags" in switchable_classes(items, cfg)  # the Adjust page can switch them on


def test_ticks_across_a_wall_and_short_walls_between_two_walls_stay_walls(tmp_path):
    items, _ = _items(sheet(tmp_path / "scarpate.pdf"))
    walls = _at(items, "barrier")
    assert [p for p in walls if p[1] == 50.0] == [(x, 50.0) for x in TAGS_X]  # nothing at their ends
    assert [p for p in walls if p[1] == 70.4] == [(x, 70.4) for x in TAGS_X]  # touch at both ends
    assert not _at(items, "stairs")  # walls, not the thin lines of a stairway


def test_switched_on_they_are_as_high_as_walls(tmp_path):
    items, cfg = _items(sheet(tmp_path / "scarpate.pdf"), "class.cliff_tags.enabled=true")
    tags = [c for c in items if c.source == "cliff_tags"]
    assert len(tags) == len(TAGS_X) + len(ARC_DEG)
    assert all(c.cls == "cliff_tags" and c.role == "object" for c in tags)
    assert cfg.classes["cliff_tags"].height_mm == cfg.classes["barrier"].height_mm


def test_fewer_tags_than_the_setting_stay_walls(tmp_path):
    items, _ = _items(sheet(tmp_path / "scarpate.pdf"), "recognition.cliff_tags_min=6")
    tags = _at(items, "cliff_tags")
    assert len(tags) == len(ARC_DEG)  # seven round the bend; the five of the straight cliff stay walls
    assert (TAGS_X[0], 30.4) in _at(items, "barrier")


@pytest.mark.parametrize("setting, word", [("recognition.cliff_tags_min=1", "cliff_tags_min"),
                                           ("recognition.cliff_tags_max_mm=0", "cliff_tags_max_mm"),
                                           ("recognition.cliff_tags_max_gap_mm=-1", "cliff_tags_max_gap_mm")])
def test_wrong_settings_are_refused(setting, word):
    with pytest.raises(ValueError, match=word):
        load_config(overrides=(setting,))
