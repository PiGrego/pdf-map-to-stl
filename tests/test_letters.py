"""Raised letters, for readers who do not read Braille (docs/FONTI.md): the plates can be
written in Braille, in Braille and raised capitals, or in capitals only ("Scritte" on the
page, ``letters.show``). The capitals follow the Italian guidelines (LVE, p. 88)."""

from itertools import pairwise

import pytest
from sample_map import NAVILE, ROOT
from shapely.geometry import box
from shapely.ops import unary_union

from pdf_map_to_stl import letters
from pdf_map_to_stl.app import build_options
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import reader_text
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend
from pdf_map_to_stl.model3d import build_layers, build_solid
from pdf_map_to_stl.pick import _margins_by_details
from pdf_map_to_stl.scene import load_scene

WINDOW = (78.029, 197.463, 112.029, 219.463)
HERE = GeoPoint(98.52, 207.5, 44.53307, 11.3491)
SPEC = letters.LetterSpec()
SIMPLE = ["punto qr", "acqua", "strada", "portici", "verde", "edificio", "ostacolo", "albero"]


def plate(show, settings=("simple",), geo=(HERE,), title="navile"):
    cfg = load_config(settings=settings, overrides=(f"letters.show={show}", "features.north_style=arrow", "position.qr_label=true",
                                                       "position.qr_letters=false", "position.coordinates=true"))
    scene = load_scene(NAVILE, 0, WINDOW, cfg.smoothing.curve_step_mm)  # the title alone in letters: no N on a rose, no "QR"
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    return build_layers(build_map(scene, cfg), cfg, None, title, geo), cfg


def raised(t):
    return next((lyr for lyr in t.layers if lyr.role == "letters"), None)


@pytest.fixture(scope="module")
def plates():
    return {show: plate(show) for show in letters.SHOW}


# ---------------------------------------------------------------- the letters
def test_every_letter_and_figure_is_one_clean_shape_10_mm_high():
    for ch in "ABCDEFGHIJKLMNOPRSTUVWXYZ0123456789":
        g = letters.shape(ch, SPEC, 0, 10)
        assert g.is_valid and len(list(polygons(g))) == 1, ch
        assert g.bounds[1] == pytest.approx(0, abs=0.01) and g.bounds[3] == pytest.approx(10, abs=0.01), ch


def test_they_are_as_wide_as_verdana():
    assert 70 < letters.width_mm("OSTACOLO", SPEC) < 85  # Verdana 10 mm high: 77 mm


def test_the_letters_the_guidelines_redraw():
    def length(stroke):
        return sum(abs(b[0] - a[0]) for a, b in pairwise(stroke))

    e = letters.STROKES["E"]
    assert length(e[1]) == pytest.approx(length(e[0][-2:]) / 2, rel=0.15)  # a short middle bar
    assert letters.STROKES["M"][0][2][1] == letters.STROKES["W"][0][2][1] == 0.5  # the middle at half height
    r = letters.STROKES["R"][0]
    assert r[-2] == (0, 0.46) and r[-1][1] == 0  # the leg starts where the bowl ends
    plain = letters.width_mm("I", SPEC) + SPEC.gap_mm + letters.width_mm("E", SPEC)
    assert letters.width_mm("IE", SPEC) == pytest.approx(plain + SPEC.stem_gap_mm)  # an I keeps away from a stem
    assert letters.width_mm("IT", SPEC) == pytest.approx(letters.width_mm("I", SPEC) + SPEC.gap_mm + letters.width_mm("T", SPEC))


def test_capitals_accents_and_long_words():
    assert letters.to_letters("Città  è  #bella") == "CITTA' E' BELLA"
    assert letters.wrap("giardini margherita", 150, SPEC) == ["GIARDINI", "MARGHERITA"]
    assert all(letters.width_mm(s, SPEC) <= 60 for s in letters.wrap("precipitevolissimevolmente", 60, SPEC))


def test_wrong_settings_are_refused():
    for bad in ("letters.show=print", "letters.stroke_mm=4", "letters.line_spacing_mm=5"):
        with pytest.raises(ValueError, match="letters"):
            load_config(overrides=(bad,))


# ---------------------------------------------------------------- the plate
@pytest.mark.slow
def test_braille_stays_as_it_was(plates):
    t, _ = plates["braille"]
    assert raised(t) is None and t.letters == [] and t.braille_dots


@pytest.mark.slow
def test_braille_and_letters_beside_it(plates):
    t, _ = plates["both"]
    braille_only, _ = plates["braille"]
    lyr = raised(t)
    assert lyr.height_mm == 1.2 and t.letters == ["NAVILE"]  # the name; the rest stays in Braille
    x0, y0, _, y1 = unary_union([p for p in polygons(lyr.geom) if p.bounds[1] > t.map_box[3]]).bounds  # not the scale bar's 40 M
    title_dots = [d for d in t.braille_dots if d[1] > t.map_box[3] and d[0] < x0]  # not the n of the compass rose
    assert x0 >= max(x for x, _ in title_dots) + 9  # at the right of the Braille
    assert y0 - t.map_box[3] >= 3 - 0.01 and y1 == pytest.approx(max(y for _, y in title_dots) + 0.75, abs=0.01)
    more = t.height_mm - braille_only.height_mm
    assert 0 <= more <= 4  # 10 mm letters in a margin made for 6.5 mm of Braille: a plate of fixed size loses at most this
    # much map; none since 5 December 2026, when the 20 mm compass rose makes the margin high enough


@pytest.mark.slow
def test_only_letters(plates):
    t, _ = plates["letters"]
    assert not t.braille_dots and t.letters == ["NAVILE", "44,53307 N", "11,34910 E"]
    lyr = raised(t)
    qr = next(lyr for lyr in t.layers if lyr.role == "qr_frame")
    words = list(polygons(lyr.geom))
    beside_qr = [p for p in words if p.bounds[0] > qr.geom.bounds[0] - 25 and p.bounds[2] < qr.geom.bounds[0]
                 and p.bounds[3] > qr.geom.bounds[1] and p.bounds[1] < qr.geom.bounds[3]]  # (not the scale bar's)
    assert len(beside_qr) == 2  # "QR"
    assert qr.geom.bounds[0] - max(p.bounds[2] for p in beside_qr) >= 3 - 0.01
    assert lyr.geom.intersection(box(*t.map_box)).area == 0  # nothing on the map
    assert build_solid(t).bounding_box()[5] <= t.base_mm + 3.6 + 1e-6  # the cone


@pytest.mark.slow
def test_the_detailed_plate_writes_its_scale_bar_in_letters():
    t, _ = plate("letters", settings=(), geo=(), title="navile 1:1000")
    assert t.letters[0] == "NAVILE 1:1000" and not t.braille_dots
    bar = next(lyr for lyr in t.layers if lyr.role == "scale_bar")
    label = [p for p in polygons(raised(t).geom) if p.bounds[0] > bar.geom.bounds[2]
             and p.bounds[1] < bar.geom.bounds[3] and p.bounds[3] > bar.geom.bounds[1]]
    assert len(label) == 3  # 50 M


@pytest.mark.slow
def test_the_description_says_how_it_is_written():
    t2, cfg2 = plate("letters", settings=(), title="navile 1:1000")
    check = {"total_height_mm": 6.0}
    text = reader_text(t2, cfg2, check)
    assert 'Il titolo in lettere in rilievo, "navile 1:1000"' in text and "Braille" not in text
    t3, cfg3 = plate("both", settings=(), title="navile 1:1000")
    assert "Il nome e la scala sono scritti anche in lettere in rilievo" in reader_text(t3, cfg3, check)  # 14 December 2026
    t4, cfg4 = plate("both", settings=(), title="navile")
    assert "Il nome è scritto anche in lettere in rilievo" in reader_text(t4, cfg4, check)


# ---------------------------------------------------------------- the legend
def _legend(show, **letter_settings):
    cfg = load_config(settings=("simple",), overrides=(f"letters.show={show}", "output.legend_max_height_mm=260",
                      *(f"letters.{k}={v}" for k, v in letter_settings.items())))
    return build_legend(["water", "paved", "canopy", "open_land", "building", "forbidden", "tree"], cfg, you=True), cfg


def test_the_legend_in_braille_and_letters():
    t, _ = _legend("both", legend_layout="beside")
    assert t.letters == ["LEGENDA", *(s.upper() for s in SIMPLE)]
    assert t.width_mm <= 170
    lyr = raised(t)
    x_letters = min(p.bounds[0] for p in polygons(lyr.geom))
    assert x_letters > max(x for x, _ in t.braille_dots)  # a column of letters at the right of the Braille
    for row in polygons(unary_union([p.buffer(2) for p in polygons(lyr.geom)])):  # each name on the row of its Braille
        assert any(row.bounds[1] < y < row.bounds[3] for _, y in t.braille_dots)


def test_a_legend_too_wide_puts_the_letters_under_the_braille():
    t, _ = _legend("both", legend_layout="beside", legend_max_width_mm=120)  # one column still: it fits in legend_max_height_mm
    beside, _ = _legend("both", legend_layout="beside")
    assert t.width_mm < beside.width_mm and t.height_mm > beside.height_mm
    lyr = raised(t)
    assert min(p.bounds[0] for p in polygons(lyr.geom)) < max(x for x, _ in t.braille_dots)


def test_a_legend_in_letters_only():
    t, _ = _legend("letters")
    assert not t.braille_dots and t.width_mm < 120 and len(t.letters) == 9


# ---------------------------------------------------------------- the page
def test_the_page_choice_becomes_a_setting(tmp_path):
    o = build_options(ROOT / "x.pdf", {"mode": "rect", "crop": [1, 2, 3, 4], "writing": "both"}, tmp_path)
    assert "letters.show=both" in o.overrides
    assert not any("letters" in s for s in build_options(ROOT / "x.pdf", {"writing": "x"}, tmp_path).overrides)


def test_the_page_knows_the_margins_of_each_choice():
    by = _margins_by_details()
    assert {"simple", "simple both", "simple letters", "detailed", "detailed both", "detailed letters"} <= set(by)
    assert by["simple both"]["11011"][0] >= by["simple"]["11011"][0]  # 10 mm letters fit beside the 20 mm compass rose
    assert by["simple letters"]["11011"][1] == by["simple"]["11011"][1]  # two lines of letters beside the QR code
