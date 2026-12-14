"""The blind readers' second round and Gregorio's words on the 0.4.0 plates (6 December 2026):
domed meadow dots, the legend (Braille over letters, the forest shown by the tree), the QR code's
corners and letters, letters spaced and rounded by one layer."""
import pytest
from shapely.geometry import Point

from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend, legend_classes
from pdf_map_to_stl.model3d import (
    QR_LETTERS_GAP_MM,
    _cross_section,
    _qr_letters,
    texture_round_mm,
    texture_solid,
)


def test_meadow_dots_are_small_domes_not_cylinders():
    cfg = load_config()  # "il prato dovrebbero essere puntini sferici non cilindrici"
    dots = cfg.texture("open_land")
    assert (dots.size_mm, dots.pitch_mm, dots.edge) == (1.2, 2.0, "dome")  # "prato un poco più rado" (14 December 2026)
    top = texture_round_mm(dots, dots.height_mm, cfg.printer)
    solid = texture_solid(_cross_section(Point(0, 0).buffer(dots.size_mm / 2, 32)), 0, dots.height_mm, top, dome_mm=dots.size_mm)
    widths = []
    for z in (0.06, 0.18, 0.30):  # the middle of each printed layer of 0.12 mm
        x0, _, x1, _ = solid.slice(z).bounds()
        widths.append(x1 - x0)
    assert widths[0] > widths[1] > widths[2] >= cfg.printer.min_raised_mm - 0.02  # narrower layer by layer, no point on top
    with pytest.raises(ValueError, match="dome"):
        load_config(overrides=("texture.crosshatch.edge=dome",))  # domes are for dots only


def test_the_legend_shows_the_forest_by_the_tree_and_the_cone_as_the_qr_point():
    cfg = load_config()
    assert cfg.classes["forest"].legend_as == "tree"  # "albero e bosco alla fine sono la stessa cosa"
    assert legend_classes(["forest", "open_land"], cfg) == ["open_land", "tree"]
    assert cfg.classes["forbidden_plants"].legend_label == "cespugli" and cfg.classes["fountain"].legend_label == "fontana"
    plain = load_config(overrides=("class.forest.legend_as=",))
    assert "forest" in legend_classes(["forest"], plain)
    with pytest.raises(ValueError, match="legend_as"):
        load_config(overrides=("class.forest.legend_as=nothing",))


def test_in_the_legend_the_braille_is_over_the_letters_beside_a_tall_sample():
    cfg = load_config(overrides=("letters.show=both",))
    t = build_legend(["paved", "open_land", "building"], cfg, you=True)
    let = cfg.letters.for_legend(cfg.printer.min_raised_mm)
    assert let.height_mm == 7.0 and let.stroke_mm >= cfg.printer.min_raised_mm
    letters_layer = next(lyr for lyr in t.layers if lyr.role == "letters")
    road = next(lyr for lyr in t.layers if lyr.cls == "paved")
    _, y0, _, y1 = road.geom.bounds
    assert y1 - y0 >= cfg.braille.cell_height_mm + let.height_mm  # the sample as tall as the two rows
    beside = [p for p in polygons(letters_layer.geom) if y0 - 0.5 < p.centroid.y < y1 + 0.5]
    dots = [y for _, y in t.braille_dots if y0 - 0.5 < y < y1 + 0.5]
    assert beside and dots and min(dots) > max(p.bounds[3] for p in beside) - 0.01  # the Braille over the letters


def test_two_legend_columns_are_close_with_a_line_between():
    cfg = load_config(overrides=("output.legend_max_height_mm=80", "letters.show=braille"))  # measured in Braille only (the starting value until 8 December 2026)
    t = build_legend(["paved", "open_land", "building", "forbidden", "water", "canopy"], cfg)
    frames = next(lyr for lyr in t.layers if lyr.role == "frame")
    lines = [p for p in polygons(frames.geom) if p.bounds[3] - p.bounds[1] > 30 and p.bounds[2] - p.bounds[0] < 1.0]
    assert len(lines) == 1  # "al massimo puoi usare una riga per separarle"
    off = load_config(overrides=("output.legend_max_height_mm=80", "features.legend_column_line=false", "letters.show=braille"))
    plain = build_legend(["paved", "open_land", "building", "forbidden", "water", "canopy"], off)
    assert not any(lyr.role == "frame" and lyr.geom.intersects(lines[0]) for lyr in plain.layers)


def test_the_qr_code_has_higher_corners_and_qr_in_letters():
    cfg = load_config()
    pos = cfg.position
    assert pos.qr_height_mm < pos.qr_corner_height_mm <= pos.qr_frame_height_mm and pos.qr_letters
    block = (25 + 2 * pos.qr_quiet_modules) * pos.qr_module_mm + 2 * pos.qr_frame_mm
    assert _qr_letters(cfg, block) and not _qr_letters(cfg, cfg.braille.cell_height_mm + QR_LETTERS_GAP_MM)
    assert not _qr_letters(load_config(overrides=("letters.show=letters",)), block)  # the label is in letters already
    with pytest.raises(ValueError, match="qr_corner_height_mm"):
        load_config(overrides=("position.qr_corner_height_mm=2.4",))


def test_letters_are_spaced_and_rounded_by_one_layer():
    cfg = load_config()  # "si sono troppo attaccate"; "smussare leggermente i bordi del font (un layer sarebbe abbastanza)"
    assert cfg.letters.gap_mm == 3.5 and cfg.letters.edge_layers == 1.0
    t = build_legend(["paved"], load_config(overrides=("letters.show=both",)))
    letters_layer = next(lyr for lyr in t.layers if lyr.role == "letters")
    assert letters_layer.round_mm == pytest.approx(cfg.printer.layer_mm)  # one layer, not the two of the other signs
