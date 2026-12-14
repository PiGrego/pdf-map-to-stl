"""What the reader is told (report of 27 November 2026: S-5, M-13, M-14 and the parts of
S-1 that a reader touches or hears).

* ``description.txt`` holds only what whoever reads the plate needs: size and scale, how
  to hold it, the legend, an overview, where it is. No setting names, file names or
  links, and short lines a listener can follow. The operator's notes are in
  ``build_notes.txt``.
* The Braille title is read without a "/", water has one depth, shares under 1 % say so.
* Each position point starts its own Braille line with its number.
* Counts agree with their noun ("1 parte sottile", not "1 parti sottili").
* The detailed rules have Italian Braille labels.
"""

import re
from dataclasses import replace
from itertools import takewhile
from types import SimpleNamespace

import pytest
from sample_map import CROP_MM, NAVILE, ROOT, TEST_WIDTH_MM
from shapely.geometry import box

from pdf_map_to_stl import i18n
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import _share, where_on_map
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.legend import feel
from pdf_map_to_stl.model3d import margins
from pdf_map_to_stl.pipeline import BuildOptions, build

POINTS = (GeoPoint(92, 206, 44.515, 11.34), GeoPoint(104, 211, 44.5141, 11.3419))
SETTING_OR_FILE = re.compile(r"\b[a-z_]+\.[a-z_]+\b")  # class.forest.enabled, legend.stl, …


@pytest.fixture(scope="module", params=["it", "en"])
def plate(request, tmp_path_factory):
    """A 170 x 170 mm plate at 1:1000 with two position points and the QR code."""
    out = tmp_path_factory.mktemp(f"plate_{request.param}")
    r = build(BuildOptions(NAVILE, out, crop_mm=CROP_MM, plate_mm=(170, 170), scale=1000, geo=POINTS, title="orienteering map sample Navile", validate=False,
                           overrides=(f"output.language={request.param}", "position.coordinates=true", "position.qr_label=true")))
    yield request.param, out, r
    load_config()  # back to the default language for the other tests


@pytest.mark.slow
def test_the_reader_file_has_no_settings_files_or_links_and_short_lines(plate):
    _, out, _ = plate
    text = (out / "description.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        assert len(line) <= 200, line
        assert not SETTING_OR_FILE.search(line), line
        assert "http" not in line and "--" not in line, line


@pytest.mark.slow
def test_the_operator_notes_have_the_changes_the_check_and_the_links(plate):
    lang, out, _ = plate
    notes = (out / "build_notes.txt").read_text(encoding="utf-8")
    words = {"it": ("SCELTE AUTOMATICHE", "CONTROLLO TATTILE", "Esempi di punti"),
             "en": ("AUTOMATIC CHANGES", "TACTILE CHECK", "Example places")}[lang]
    assert all(w in notes for w in words[:2])
    assert "openstreetmap.org/?mlat=44.515000" in notes and "maps.google.com" in notes
    assert "description.txt" in notes and "settings_used.toml" in notes
    # Example places are written "x 93,2 mm, y 89,9 mm", never "93,2, 89,9".
    lines = notes.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(words[2]))
    examples = list(takewhile(lambda ln: ln.startswith("- "), lines[start + 1:]))
    assert examples
    for ln in examples:
        for pair in ln.split(": ", 1)[1].split("; "):
            assert re.fullmatch(r"x [\d.,]+ mm, y [\d.,]+ mm", pair), pair


@pytest.mark.slow
def test_the_title_is_read_without_a_slash(plate):
    lang, out, r = plate
    text = (out / "description.txt").read_text(encoding="utf-8")
    heading = text.splitlines()[0]
    assert "/" not in heading.split(":", 1)[1]
    assert " / " in r["model"]["braille_title"]  # on the plate the title has two lines
    assert {"it": "su 3 righe", "en": "on 3 lines"}[lang] in text  # the name on two, the scale under it (14 December 2026)
    assert "/" not in (out / "parts" / "README.txt").read_text(encoding="utf-8").splitlines()[0]


@pytest.mark.slow
def test_the_reader_hears_the_legend_an_overview_and_where_it_is(plate):
    lang, out, _ = plate
    text = (out / "description.txt").read_text(encoding="utf-8")
    headings = {"it": ("COME TENERLA", "LEGENDA", "SGUARDO D'INSIEME", "DOVE SI TROVA"),
                "en": ("HOW TO HOLD IT", "LEGEND", "OVERVIEW", "WHERE IT IS")}[lang]
    positions = [text.find("\n" + h) for h in headings]
    assert all(p > 0 for p in positions) and positions == sorted(positions)
    legend = [ln for ln in text[positions[1]:positions[2]].splitlines() if ln.startswith("- ")]
    overview = [ln for ln in text[positions[2]:positions[3]].splitlines() if ln.startswith("- ")]
    assert {ln.split(",")[0].split(":")[0] for ln in legend} == {ln.split(":")[0] for ln in overview}
    assert "44,51500 N 11,34000 E" in text if lang == "it" else "44.51500" in text
    for operator_word in ("SCELTE AUTOMATICHE", "AUTOMATIC CHANGES", "CONTROLLO TATTILE", "TACTILE CHECK", "DIMENSIONI"):
        assert operator_word not in text


@pytest.mark.slow
def test_each_point_starts_its_own_braille_line(plate):
    lang, out, r = plate
    text = (out / "description.txt").read_text(encoding="utf-8")
    # "44,51500 N 11,34000 E" fits on one line once the QR code moves below it: no north symbol at the
    # bottom left since 5 December 2026, the coordinates have the whole margin
    assert [p["braille_lines"] for p in r["positions"]] == [1, 1] and r["qr"]["y_mm"] < 10
    assert {"it": "dopo il numero del punto", "en": "after the point number"}[lang] in text


def test_coordinates_take_the_whole_margin_when_that_keeps_them_on_one_line():
    cfg = load_config(overrides=("position.coordinates=true", "position.qr_label=true"))  # as until 14 December 2026, both now a choice
    narrow = margins(cfg, 160, "a title", POINTS)
    assert narrow.geo_lines[0].startswith("1: ") and narrow.geo_lines[2].startswith("2: ")
    assert narrow.geo_lines[1].startswith("    ") and narrow.geo_lines[3].startswith("    ")  # indented longitude
    assert narrow.qr["down"] == 0  # the QR code stays beside them: it would not save a line

    wide = margins(cfg, 170, "a title", POINTS)
    assert wide.geo_point_lines == [1, 1] and wide.qr["down"] > 0  # one line each, the code below them

    beside = margins(replace(cfg, position=replace(cfg.position, coordinates_full_width=False)), 170, "a title", POINTS)
    assert beside.geo_point_lines == [2, 2] and beside.qr["down"] == 0
    assert all(not ln.startswith(" ") or ln.strip()[0].isdigit() for ln in beside.geo_lines)


def test_water_has_one_depth_and_small_shares_say_so():
    cfg = load_config()
    water = feel(cfg, "water")
    assert "incavo profondo 0,6 mm" in water and "0,24 mm sotto la tavoletta" in water  # floor 0.6 mm, waves 3 layers high
    tm = SimpleNamespace(map_box=(0.0, 0.0, 100.0, 100.0))
    assert _share(cfg, tm, "water", 40.0) == ", meno dell'1 % della mappa"
    assert _share(cfg, tm, "water", 1200.0) == ", circa 12 % della mappa"
    assert _share(cfg, tm, "barrier", 1200.0) == ""  # objects: no share


def test_counts_agree_with_their_noun():
    t = i18n.t
    assert t("check.count_thin_parts", n=1) == "1 parte sottile"
    assert t("check.count_thin_parts", n=6) == "6 parti sottili"
    assert t("describe.passages", n=1, mm="3") == "1 passaggio allargato a 3 mm (open_passages)"
    for code in i18n.languages():
        keys = set(i18n.catalogue(code))
        for k in keys:
            if k.endswith(".one"):
                assert k[:-4] + ".other" in keys, (code, k)
    i18n.set_language("en")
    try:
        assert t("check.count_hidden_objects", n=1) == "1 hidden object"
        assert t("check.count_hidden_objects", n=2) == "2 hidden objects"
    finally:
        i18n.set_language("it")


@pytest.mark.parametrize("rules", ["default.toml", "isom_detailed.toml"])
def test_every_class_has_an_italian_and_an_english_label(rules):
    cfg = load_config(ROOT / "config" / rules)
    for name, tc in cfg.classes.items():
        labels = dict(tc.labels)
        assert labels.get("it") and labels.get("en"), (rules, name)
    assert cfg.classes["forest"].legend_label == "bosco"


def test_the_overview_says_where_things_are():
    cfg = load_config()
    m = (0.0, 0.0, 90.0, 90.0)
    assert where_on_map(box(60, 60, 90, 90), m, cfg) == "quasi solo in alto a destra"
    assert where_on_map(box(0, 60, 90, 90), m, cfg) == "quasi solo nella fascia in alto"
    assert where_on_map(box(0, 0, 30, 90), m, cfg) == "quasi solo nella fascia a sinistra"
    assert where_on_map(box(0, 0, 90, 90), m, cfg) == "su tutta la mappa"
    two = box(60, 60, 90, 90).union(box(30, 30, 60, 60)).union(box(0, 0, 20, 20))  # 41 %, 41 %, 18 %
    assert where_on_map(two, m, cfg) == "soprattutto in alto a destra e al centro"


@pytest.mark.slow
def test_the_overview_can_be_left_out(tmp_path):
    build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, region_mm=(0, 0, 30, 30),
                       validate=False, overrides=("description.overview=false",)))
    text = (tmp_path / "description.txt").read_text(encoding="utf-8")
    assert "LEGENDA" in text and "SGUARDO D'INSIEME" not in text
