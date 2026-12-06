"""Symbols no rule recognises are told in page 2, with a picture of each, and the map
remembers them (``recognition.known``): a new map needs no rule file."""

import base64
import io
import json
import tomllib

import pytest
from PIL import Image
from sample_map import CROP_MM, NAVILE, ROOT, TEST_WIDTH_MM

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import NOT_SHOWN, TOLD, KnownSymbol, load_config
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import Primitive, load_scene
from pdf_map_to_stl.unknown import class_options, colour_name, unknown_symbols

YELLOW = {"kind": "fill", "rgb": "#febf50"}  # 401 open land on the Navile map


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    """The default rules without the one for open land, and with no guessing by colour."""
    text = (ROOT / "config" / "default.toml").read_text(encoding="utf-8")
    head, *symbols = text.split("[[symbol]]")
    kept = [s for s in symbols if 'isom = "401 open land"' not in s]
    assert len(kept) < len(symbols)
    path = tmp_path_factory.mktemp("rules") / "rules.toml"
    path.write_text("[[symbol]]".join([head, *kept]).replace("colour_match_de = 10.0", "colour_match_de = 0"), encoding="utf-8")
    return path


def _map(cfg, crop=CROP_MM):
    return build_map(load_scene(NAVILE, 0, crop, cfg.smoothing.curve_step_mm), cfg)


@pytest.mark.slow
def test_an_unknown_symbol_is_asked_about_with_a_picture(rules):
    cfg = load_config(rules)
    found = unknown_symbols(_map(cfg), cfg, NAVILE)
    first = found[0]  # what covers most comes first
    assert first["state"] == "unknown" and first["key"]["kind"] == "fill" and first["count"] > 5
    assert "area" in first["words"] and "colore" in first["words"]
    im = Image.open(io.BytesIO(base64.b64decode(first["image"].split(",")[1])))
    assert 100 < max(im.size) <= 140
    assert (255, 0, 200) in {im.getpixel((x, y)) for x in range(im.width) for y in range(im.height)}  # outlined
    assert [s["area_mm2"] for s in found] == sorted((s["area_mm2"] for s in found), reverse=True)
    assert unknown_symbols(_map(load_config()), load_config(), NAVILE) == []  # the whole map is recognised


@pytest.mark.slow
def test_a_told_symbol_is_what_the_user_said(rules):
    cfg = load_config(rules)
    key = unknown_symbols(_map(cfg), cfg, NAVILE)[0]["key"]
    told = load_config(rules, overrides=(f"recognition.known={json_toml([{**key, 'class': 'open_land'}])}",))
    m = _map(told)
    assert m.terrain["open_land"].area > 5 * _map(cfg).terrain["open_land"].area
    assert {c.isom for c in m.items if c.cls == "open_land"} >= {TOLD}
    (again,) = [s for s in unknown_symbols(m, told, NAVILE) if s["state"] == "told"]
    assert again["key"] == key and again["class"] == "open_land"  # it can be changed later
    off = load_config(rules, overrides=(f"recognition.known={json_toml([{**key, 'class': NOT_SHOWN}])}",))
    assert not [s for s in unknown_symbols(_map(off), off, NAVILE) if s["state"] == "unknown" and s["key"] == key]


def json_toml(entries):
    return "[" + ", ".join("{ " + ", ".join(f"{k} = {json.dumps(v)}" for k, v in e.items()) + " }" for e in entries) + "]"


@pytest.mark.slow
def test_told_symbols_survive_settings_used(rules, tmp_path):
    known = json_toml([{**YELLOW, "class": "open_land"}])
    build(BuildOptions(NAVILE, tmp_path / "a", config=rules, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False,
                       region_mm=(0, 0, 30, 30), overrides=(f"recognition.known={known}",)))
    used = tmp_path / "a" / "settings_used.toml"
    assert tomllib.loads(used.read_text(encoding="utf-8"))["recognition"]["known"] == [{**YELLOW, "class": "open_land"}]
    again = load_config(rules, settings=(str(used),))
    assert again.recognition.known == (KnownSymbol("fill", (254, 191, 80), "open_land"),)


@pytest.mark.parametrize("p, hit", [
    (Primitive(1, "stroke", (255, 255, 255), None, 5.0, 0.21), True),
    (Primitive(1, "stroke", (255, 255, 255), None, 5.0, 0.24), False),  # another line of the same colour
    (Primitive(1, "stroke", (250, 255, 255), None, 5.0, 0.20), False),
    (Primitive(1, "fill", (255, 255, 255), None, 5.0), False)])
def test_only_that_kind_of_symbol(p, hit):
    assert KnownSymbol("stroke", (255, 255, 255), NOT_SHOWN, width_mm=0.2).matches(p) is hit


@pytest.mark.parametrize("entry", [
    {"kind": "fill", "rgb": "#febf50", "class": "nothing"}, {"kind": "fill", "rgb": "yellow", "class": "forest"},
    {"kind": "stroke", "rgb": "#febf50", "class": "barrier"}, {"kind": "fill", "class": "forest"},
    {"kind": "fill", "rgb": "#febf50", "class": "forest", "colour": 1}, {"kind": "any", "rgb": "#febf50", "class": "forest"}])
def test_a_wrong_entry_is_an_error(entry):
    with pytest.raises(ValueError, match="recognition.known"):
        load_config(overrides=(f"recognition.known={json_toml([entry])}",))


def test_what_a_symbol_can_be():
    cfg = load_config()
    options = {o["class"]: o["label"] for o in class_options(cfg)}
    assert options["forest"] == "bosco" and options["contour"] == "curva di livello (spento)"
    assert options[NOT_SHOWN] == "da non mostrare" and "north_line" not in options
    detailed = load_config(ROOT / "config" / "isom_detailed.toml")
    assert NOT_SHOWN in {o["class"] for o in class_options(detailed)}


@pytest.mark.parametrize("rgb, name", [((255, 219, 0), "giallo"), ((255, 255, 255), "bianco"), ((0, 115, 189), "blu"),
                                       ((209, 145, 192), "rosa"), ((35, 31, 32), "nero")])
def test_colours_have_a_name_for_the_ear(rgb, name):
    load_config()
    assert colour_name(rgb) == name


@pytest.mark.slow
def test_the_page_asks_and_the_answer_is_in_its_settings(rules, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    build(BuildOptions(NAVILE, tmp_path, config=rules, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False))
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(headless=True)
        except sync_api.Error as e:
            pytest.skip(f"no Chromium for Playwright: {e}")
        p = b.new_page()
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto((tmp_path / "tuner.html").as_uri())
        p.wait_for_load_state("load")
        assert p.locator("#symbolsBox").is_visible()
        assert "Simboli da riconoscere" in p.locator("#symbolsTitle").text_content()
        box = p.get_by_label("Che cos'è?").first  # by its label, as a screen reader finds it
        assert "known = []" in p.evaluate("() => toml()")
        box.select_option("open_land")
        told = tomllib.loads(p.evaluate("() => toml()"))["recognition"]["known"]
        assert len(told) == 1 and told[0]["class"] == "open_land" and told[0]["kind"] == "fill"
        assert "simboli riconosciuti da te" in p.locator("#rebuild").text_content()
        settings = tmp_path / "settings.toml"
        settings.write_text(p.evaluate("() => toml()"), encoding="utf-8")
        p.click("#reset")
        assert box.input_value() == "" and "known = []" in p.evaluate("() => toml()")
        assert not errors
        b.close()
    cfg = load_config(rules, settings=(str(settings),))  # the page's own settings file is a valid one
    assert _map(cfg).terrain["open_land"].area > 5 * _map(load_config(rules)).terrain["open_land"].area
