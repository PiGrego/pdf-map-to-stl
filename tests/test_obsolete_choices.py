"""Choices a later decision replaced are gone (17 December 2026: "togli qualsiasi cosa obsoleta"); older
settings files (a map's saved settings, settings_used.toml) still open, and a plate keeps what they asked for
where it is still there."""

import pytest

from pdf_map_to_stl.config import load_config

GONE = ("braille.dot_shape", "letters.style", "letters.legend_layout", "position.pin_shape", "position.coordinates",
        "position.qr_place", "relief.shape", "info.layout", "generalize.blend_frame", "recognition.fill_rings_symbol")

OLD = """
[info]
layout = "strip"
[position]
pin_shape = "pin"
coordinates = true
qr_place = "bottom"
[relief]
shape = "steps"
[generalize]
blend_frame = "outline"
narrow_texture = "full_height"
[recognition]
fill_rings_symbol = ""
[braille]
dot_shape = "cone"
[letters]
style = "lve"
legend_layout = "beside"
[texture.rings]
kind = "rings"
pitch_mm = 5.0
size_mm = 3.0
line_mm = 0.8
height_mm = 0.36
[texture.dots]
line_mm = 0.6
[class.forest]
texture = "rings"
choices = ["dots", "big_dots", "rings"]
[class.canopy]
texture = { kind = "squares", pitch_mm = 3.5, size_mm = 1.6, height_mm = 0.36 }
"""


def test_an_older_settings_file_still_opens(tmp_path):
    old = tmp_path / "old.toml"
    old.write_text(OLD, encoding="utf-8")
    cfg = load_config(settings=(str(old),))
    assert not cfg.wants_box(1000)  # layout = "strip": always strips, as it asked
    assert cfg.generalize.narrow_texture == "full_height"  # what is still a choice is kept
    assert "rings" not in cfg.textures and cfg.texture("forest").kind == "dots" and cfg.classes["forest"].choices == ("dots",)
    assert cfg.texture("canopy").kind == "concentric"  # a pattern of a kind that is gone: the class's own
    assert cfg.fountain == "fountain"
    box = tmp_path / "box.toml"
    box.write_text('[info]\nlayout = "box"\n', encoding="utf-8")
    assert load_config(settings=(str(box),)).wants_box(100)


@pytest.mark.parametrize("key", GONE)
def test_a_choice_that_is_gone_is_no_setting(key):
    with pytest.raises(ValueError, match="no such setting any more"):
        load_config(overrides=(f"{key}=1",))
