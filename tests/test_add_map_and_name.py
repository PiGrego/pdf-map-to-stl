"""Without a mouse: adding a map, and choosing one from the list. And a short name in Braille."""

import threading
from dataclasses import replace
from pathlib import Path

import pymupdf
import pytest
from sample_map import NAVILE

from pdf_map_to_stl.app import build_options, make_server
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.pick import picker_data
from pdf_map_to_stl.pipeline import resolve_title, short_name

MM = 72 / 25.4


@pytest.mark.parametrize("stem, name", [
    ("orienteering-map-sample-Navile", "Navile"), ("giardini_margherita_2025", "giardini margherita"),
    ("villa_angeletti", "villa angeletti"), ("Mappa Bologna 20251011", "Bologna"), ("map", "map"), ("2025", "2025"),
    ("sprint 2", "sprint 2"), ("mappa_di_casa", "di casa"),
    ("Navile 44.53571, 11.34964", "Navile"), ("Villa_Angeletti_44.5,11.3", "Villa Angeletti")])  # not the coordinate
def test_a_file_name_becomes_a_short_name(stem, name):
    assert short_name(stem, load_config().title_skip) == name


def test_the_words_left_out_are_a_setting():
    cfg = load_config(overrides=('output.title_skip=["navile"]',))
    named = Path("orienteering-map-sample-Navile.pdf")  # the sample's name until 5 December 2026
    assert resolve_title(None, "auto", named, cfg.title_skip) == "orienteering map sample"
    assert resolve_title(None, "auto", named) == "orienteering map sample Navile"  # none: every word
    assert resolve_title("Parco", "auto", named, cfg.title_skip) == "Parco"  # a title given is as given
    assert resolve_title("", "auto", named, cfg.title_skip) == ""


def test_the_page_knows_the_name_and_sends_what_is_typed():
    assert picker_data(NAVILE)["name"] == "Navile"
    title = lambda **o: build_options(NAVILE, o, Path("x")).title
    assert title(name=" Parco nord ") == "Parco nord" and title(name="") is None and title() is None
    assert title(name="Parco", details={"title": False}) == ""  # no title, whatever is typed


def _sheet(path):
    doc = pymupdf.open()
    page = doc.new_page(width=100 * MM, height=100 * MM)
    page.draw_rect(page.rect, color=None, fill=(254 / 255, 191 / 255, 80 / 255))
    doc.save(path)
    return path


@pytest.fixture
def page(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    (tmp_path / "maps").mkdir()
    for n in ("alfa", "beta", "gamma"):
        _sheet(tmp_path / "maps" / f"{n}.pdf")
    rules = replace(load_config().app, work_dir="work", memory_dir="memory", validate=False, open_folder=False)
    server, state = make_server("it", root=tmp_path, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(headless=True)
        except sync_api.Error as e:
            pytest.skip(f"no Chromium for Playwright: {e}")
        p = b.new_page(viewport={"width": 1400, "height": 900})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto(f"http://127.0.0.1:{server.server_port}/?t={state.token}")
        p.wait_for_function("() => document.getElementById('page').complete")
        yield p
        assert not errors
        b.close()
    server.shutdown()
    load_config()


def _map(p):
    return p.evaluate("() => APP.map")


@pytest.mark.slow
def test_the_arrows_only_go_through_the_list(page):
    p = page
    assert _map(p) == "maps/alfa.pdf"
    p.focus("#appMap")
    p.keyboard.press("ArrowDown")
    p.keyboard.press("ArrowDown")
    p.wait_for_timeout(300)
    assert _map(p) == "maps/alfa.pdf" and p.input_value("#appMap") == "maps/gamma.pdf"  # chosen, not open yet
    p.keyboard.press("Enter")
    p.wait_for_function("() => APP.map === 'maps/gamma.pdf'")
    assert p.evaluate("() => [document.activeElement.id, document.activeElement.placeholder]") == ["plateName", "gamma"]  # it goes on
    # from there, not from the top; and a screen reader reads the name of the map now open


@pytest.mark.slow
def test_leaving_the_list_opens_the_map(page):
    p = page
    p.focus("#appMap")
    p.keyboard.press("ArrowDown")
    p.keyboard.press("Tab")
    p.wait_for_function("() => APP.map === 'maps/beta.pdf'")
    assert p.evaluate("() => document.activeElement.id") == "plateName"
    p.keyboard.press("Tab")
    assert p.evaluate("() => document.activeElement.id") == "tactile"  # a map already tactile
    p.keyboard.press("Tab")
    assert p.evaluate("() => document.activeElement.name") == "preset"
    p.keyboard.press("Tab")
    assert p.evaluate("() => document.activeElement.name") == "writing"  # Braille, or raised letters
    p.keyboard.press("Tab")
    assert p.evaluate("() => document.activeElement.id") == "lang"
    p.keyboard.press("Tab")
    assert p.evaluate("() => document.activeElement.id") == "mapCentre"


@pytest.mark.slow
def test_with_the_mouse_one_choice_is_enough(page):
    p = page
    p.select_option("#appMap", "maps/beta.pdf")
    p.wait_for_function("() => APP.map === 'maps/beta.pdf'")


@pytest.mark.slow
def test_a_map_is_added_without_a_mouse(page, tmp_path):
    p = page
    asked = []
    p.on("filechooser", lambda c: asked.append(c))  # from the start: Playwright needs a moment before it sees one
    p.wait_for_timeout(200)
    p.focus("#appMap")
    p.keyboard.press("Tab")  # in view, after the list: "non sono cose rare" (7 December 2026)
    assert p.evaluate("() => document.activeElement.textContent") == "Aggiungi una mappa (PDF)"
    p.keyboard.press("Enter")  # Windows' own window opens
    for _ in range(100):
        if asked:
            break
        p.wait_for_timeout(50)
    asked[0].set_files(_sheet(tmp_path / "Parco nuovo.pdf"))
    p.wait_for_function("() => APP.map === 'maps/Parco nuovo.pdf'")
    assert p.locator("#appMap option:checked").text_content().startswith("Parco nuovo")
    assert (tmp_path / "maps" / "Parco nuovo.pdf").exists()


@pytest.mark.slow
def test_the_name_is_proposed_typed_and_remembered(page):
    p = page
    assert p.locator("#plateName").is_visible() and p.locator("#plateName").get_attribute("placeholder") == "alfa"
    assert p.evaluate("() => buildOptions().name") == ""
    p.get_by_label("Nome sulla tavoletta").fill("Parco")
    assert p.evaluate("() => buildOptions().name") == "Parco" and p.evaluate("() => pageState().plateName") == "Parco"
    p.evaluate("() => restoreState({ ...pageState(), plateName: 'Giardino' })")
    assert p.input_value("#plateName") == "Giardino"
