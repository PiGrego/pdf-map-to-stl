"""With coordinates: a person who does not see the map types the coordinate that came with it
and their own, and the plate is centred there."""

import threading
from dataclasses import replace
from urllib.parse import quote

import pytest
from sample_map import ROOT

from pdf_map_to_stl.app import make_server
from pdf_map_to_stl.config import load_config

MAP = "44.53571, 11.34964"  # the middle of the sample map
OFF = "Dove sono io: questo posto è fuori dalla mappa."
LIKE_THIS = "scrivi latitudine e longitudine, per esempio 44.5357, 11.3496."


def test_north_is_a_setting():
    assert load_config().position.north_deg == 2.0
    with pytest.raises(ValueError, match="north_deg"):
        load_config(overrides=("position.north_deg=90",))
    with pytest.raises(ValueError, match="blank_share"):
        load_config(overrides=("position.blank_share=0",))


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    sync_api = pytest.importorskip("playwright.sync_api")
    tmp = tmp_path_factory.mktemp("coords")
    rules = replace(load_config().app, work_dir=str(tmp / "w"), memory_dir=str(tmp / "m"), validate=False, open_folder=False)
    server, state = make_server("it", root=ROOT, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/zona?map={quote('samples/Navile 1-5000 44.53571, 11.34964.pdf')}&t={state.token}"
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(headless=True)
        except sync_api.Error as e:
            pytest.skip(f"no Chromium for Playwright: {e}")
        p = b.new_page(viewport={"width": 1400, "height": 900})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))

        def fresh():
            p.goto(url)
            p.wait_for_function("() => document.getElementById('page').complete")
            return p

        yield fresh, errors
        b.close()
    server.shutdown()
    load_config()


def _type(p, map_at, me):
    """With the keyboard only, finding the fields by their labels as a screen reader does."""
    p.get_by_label("Centro della mappa").fill(map_at)
    p.keyboard.press("Tab")
    p.get_by_label("Dove sono io").fill(me)
    p.keyboard.press("Tab")
    return p.locator("#buildStatus").text_content()


@pytest.mark.slow
def test_the_plate_is_centred_where_the_person_is(page):
    fresh, errors = page
    p = fresh()
    said = _type(p, MAP, "44.53661, 11.34964")  # 100 m north of the middle
    assert said == "Trovato."
    x, y = p.evaluate("() => centre")
    w, h = p.evaluate("() => [PAGE.width_mm, PAGE.height_mm]")
    assert y == pytest.approx(h / 2 - 20.0, abs=0.2)  # 100 m is 20 mm at 1:5000
    assert x == pytest.approx(w / 2 - 0.70, abs=0.1)  # the map's north is 2 degrees east: true north is to its left
    o = p.evaluate("() => buildOptions()")
    assert o["mode"] == "fixed" and o["geo"][0]["lat"] == pytest.approx(44.53661)
    assert o["geo"][0]["x"] == pytest.approx(x, abs=0.1) and not errors


@pytest.mark.slow
@pytest.mark.parametrize("map_at, me, words", [  # each names its field and says what to type there
    (MAP, MAP, "Trovato."), (MAP, "44.53571, 11.35090", "Trovato."),
    (MAP, "44.53307, 11.3491", "Trovato."),  # the place the testers' guide gives (COME_PROVARE.md)
    (MAP, "44.60, 11.34964", OFF),  # off the sheet
    (MAP, "44.54120, 11.34650", OFF),  # on the sheet, on its title
    (MAP, "44.53780, 11.34620", OFF),  # on the table of the course
    (MAP, "boh", f"Dove sono io: {LIKE_THIS}"), ("boh", MAP, f"Centro della mappa: {LIKE_THIS}"), ("boh", "", f"Centro della mappa: {LIKE_THIS}"),
    ("", MAP, "Centro della mappa: scrivilo, serve per «Dove sono io». Esempio: 44.5357, 11.3496."), (MAP, "", "")])
def test_it_says_what_happened(page, map_at, me, words):
    fresh, errors = page
    p = fresh()
    before = p.evaluate("() => JSON.stringify([centre, geo])")
    said = _type(p, map_at, me)
    assert said == words and not errors
    if said not in ("Trovato.", "Sei vicino al bordo."):
        assert p.evaluate("() => JSON.stringify([centre, geo])") == before  # nothing moved


@pytest.mark.slow
def test_the_map_remembers_its_coordinate_and_a_build_marks_the_place(page):
    fresh, _ = page
    p = fresh()
    _type(p, MAP, "44.53571, 11.35005")
    p.click("#more > summary")
    p.fill("#plateW", "120")
    p.fill("#plateH", "120")
    p.click("#buildBtn")
    p.wait_for_selector("#resultBox:not([hidden])", timeout=180_000)
    p = fresh()
    assert p.input_value("#mapCentre") == MAP and p.input_value("#mePlace") == "44.53571, 11.35005"


@pytest.mark.slow
def test_a_map_without_a_scale_asks_for_it_where_it_can_be_typed(page):
    fresh, errors = page
    p = fresh()
    # a map that does not say its scale: the page shows the field outside the closed part
    p.evaluate("() => { document.getElementById('mscale').value = ''; document.getElementById('more').before(document.getElementById('scaleBox')); }")
    assert _type(p, MAP, "44.53661, 11.34964") == "Scala di questa mappa: scrivila, per esempio 4000. È stampata sul foglio."
    p.locator("#mscale").fill("5000")  # no need to type the place again
    p.keyboard.press("Tab")
    assert p.locator("#buildStatus").text_content() == "Trovato." and not errors


@pytest.mark.slow
def test_changing_the_place_moves_the_cone_and_emptying_it_puts_it_back_in_the_middle(page):
    fresh, _ = page
    p = fresh()
    p.evaluate("() => { setPoint('chosen'); movePoint({ x: 100, y: 210, text: '44.5, 11.3' }); }")  # a point put by hand
    _type(p, MAP, "44.53661, 11.34964")
    _type(p, MAP, "44.53571, 11.35090")
    assert p.evaluate("() => [geo.text, geo.me]") == ["44.53571, 11.35090", True]  # one cone a plate (14 December 2026)
    assert len(p.evaluate("() => buildOptions()")["geo"]) == 1
    _type(p, MAP, "")
    assert p.evaluate("() => [geo, pointWhere()]") == [None, "middle"]


@pytest.mark.slow
@pytest.mark.parametrize("me", ["44.60, 11.34964", "boh"])
def test_nothing_is_built_where_the_person_is_not(page, me):
    fresh, errors = page
    p = fresh()
    said = _type(p, MAP, me)
    p.click("#buildBtn")
    p.wait_for_function("() => document.activeElement.id === 'mePlace'")
    assert p.locator("#buildStatus").text_content() == said and not errors and p.locator("#resultBox").is_hidden()
    assert _type(p, MAP, "") == "" and not p.evaluate("() => problem()")  # emptied: the plate is where the page shows it


@pytest.mark.slow
def test_blank_paper_can_be_let_through(page):
    fresh, _ = page
    p = fresh()
    p.evaluate("() => { APP.blank_share = 1; }")  # a map of open, white forest
    assert _type(p, MAP, "44.54120, 11.34650") in ("Trovato.", "Sei vicino al bordo.")


@pytest.mark.slow
def test_the_middle_of_the_map_comes_in_its_name(page):
    """"Navile 1-5000 44.53571, 11.34964.pdf": who does not see the map types only where they are."""
    fresh, errors = page
    p = fresh()
    assert p.get_by_label("Centro della mappa").input_value() == "44.53571, 11.34964"
    p.get_by_label("Dove sono io").fill("44.53307, 11.3491")
    p.keyboard.press("Tab")
    assert p.locator("#buildStatus").text_content() == "Trovato." and not errors
