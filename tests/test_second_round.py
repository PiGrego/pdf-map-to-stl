"""The blind readers' second round and Gregorio's words on the 0.4.0 plates (6 December 2026):
domed meadow dots, the legend (letters over Braille, the forest shown by the tree), the QR code's
corners, letters spaced and rounded by one layer."""
import pytest
from shapely.geometry import Point

from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend, legend_classes
from pdf_map_to_stl.model3d import _cross_section, texture_round_mm, texture_solid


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


@pytest.mark.parametrize("first", ["letters", "braille"])
def test_in_the_legend_the_two_writings_are_one_above_the_other_beside_a_tall_sample(first):
    # "la prima riga in nero, la seconda braille" (blind readers, 6 December 2026): the starting value since 0.9.0
    cfg = load_config(overrides=("letters.show=both", *(() if first == "letters" else ("letters.legend_first=braille",))))
    assert cfg.letters.legend_first == first
    t = build_legend(["paved", "open_land", "building"], cfg, you=True)
    let = cfg.letters.for_legend(cfg.printer.min_raised_mm)
    assert let.height_mm == 7.0 and let.stroke_mm >= cfg.printer.min_raised_mm
    letters_layer = next(lyr for lyr in t.layers if lyr.role == "letters")
    road = next(lyr for lyr in t.layers if lyr.cls == "paved")
    _, y0, _, y1 = road.geom.bounds
    assert y1 - y0 >= cfg.braille.cell_height_mm + let.height_mm  # the sample as tall as the two rows
    beside = [p.bounds for p in polygons(letters_layer.geom) if y0 - 0.5 < p.centroid.y < y1 + 0.5]
    dots = [y for _, y in t.braille_dots if y0 - 0.5 < y < y1 + 0.5]
    assert beside and dots
    r = cfg.braille.dot_diameter_mm / 2
    gap = min(b[1] for b in beside) - max(dots) - r if first == "letters" else min(dots) - r - max(b[3] for b in beside)
    assert 2.0 < gap < 4.0  # close enough to be one entry, never touching


@pytest.mark.parametrize("first", ["letters", "braille"])
def test_the_legends_title_follows_the_same_order(first):
    cfg = load_config(overrides=(f"letters.legend_first={first}",))
    t = build_legend(["paved", "building"], cfg, title="legenda della mappa di Casteldebole sud")  # two lines of letters
    top = max(lyr.geom.bounds[3] for lyr in t.layers if lyr.cls not in ("letters", "braille"))  # the first sample
    letters_y = [p.bounds for lyr in t.layers if lyr.role == "letters" for p in polygons(lyr.geom) if p.bounds[1] > top]
    dots_y = [y for _, y in t.braille_dots if y > top]
    r = cfg.braille.dot_diameter_mm / 2
    assert letters_y and dots_y
    if first == "letters":
        assert min(b[1] for b in letters_y) > max(dots_y) + r + 1.0
    else:
        assert min(dots_y) - r > max(b[3] for b in letters_y) + 1.0
    assert max(max(b[3] for b in letters_y), max(dots_y) + r) <= t.height_mm - cfg.info.pad_mm + 0.01  # inside the plate


def test_only_one_writing_does_not_care_for_the_order():
    for show in ("braille", "letters"):
        a, b = (build_legend(["paved", "building"], load_config(overrides=(f"letters.show={show}", f"letters.legend_first={f}")))
                for f in ("letters", "braille"))
        assert (a.width_mm, a.height_mm, a.braille_dots, a.letters) == (b.width_mm, b.height_mm, b.braille_dots, b.letters)
    with pytest.raises(ValueError, match="legend_first"):
        load_config(overrides=("letters.legend_first=side",))


def test_two_legend_columns_are_close_with_a_line_between():
    cfg = load_config(overrides=("output.legend_max_height_mm=80", "letters.show=braille"))  # measured in Braille only (the starting value until 8 December 2026)
    t = build_legend(["paved", "open_land", "building", "forbidden", "water", "canopy"], cfg)
    frames = next(lyr for lyr in t.layers if lyr.role == "frame")
    lines = [p for p in polygons(frames.geom) if p.bounds[3] - p.bounds[1] > 30 and p.bounds[2] - p.bounds[0] < 1.0]
    assert len(lines) == 1  # "al massimo puoi usare una riga per separarle"
    off = load_config(overrides=("output.legend_max_height_mm=80", "features.legend_column_line=false", "letters.show=braille"))
    plain = build_legend(["paved", "open_land", "building", "forbidden", "water", "canopy"], off)
    assert not any(lyr.role == "frame" and lyr.geom.intersects(lines[0]) for lyr in plain.layers)


def test_the_qr_code_has_higher_corners():
    pos = load_config().position
    assert pos.qr_height_mm < pos.qr_corner_height_mm == pos.qr_frame_height_mm  # one setting says them all


def test_letters_are_spaced_and_rounded_by_one_layer():
    cfg = load_config()  # "si sono troppo attaccate"; "smussare leggermente i bordi del font (un layer sarebbe abbastanza)"
    assert cfg.letters.gap_mm == 3.5 and cfg.letters.edge_layers == 1.0
    t = build_legend(["paved"], load_config(overrides=("letters.show=both",)))
    letters_layer = next(lyr for lyr in t.layers if lyr.role == "letters")
    assert letters_layer.round_mm == pytest.approx(cfg.printer.layer_mm)  # one layer, not the two of the other signs
