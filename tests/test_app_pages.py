"""The two pages in a real browser (Playwright, skipped where it is not installed):

* drawing on the area page: a dragged rectangle follows the mouse and stops when the
  button is released; the right button and a double click close a polygon;
* "Only the map" switches off everything besides the map;
* the app: page 1 builds the plate with progress lines and opens page 2, which has
  "Update", "Export" and "Back to the area".
"""

import threading
from dataclasses import replace

import pytest
from sample_map import NAVILE, ROOT

from pdf_map_to_stl.app import make_server
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.pick import write_picker

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(headless=True)
        except sync_api.Error as e:
            pytest.skip(f"no Chromium for Playwright: {e}")
        yield b
        b.close()


@pytest.fixture(scope="module")
def pick_page(browser, tmp_path_factory):
    html = tmp_path_factory.mktemp("pick") / "pick.html"
    write_picker(NAVILE, html)
    p = browser.new_page(viewport={"width": 1400, "height": 900})
    p.goto(html.as_uri())
    p.wait_for_function("() => document.getElementById('page').complete")
    yield p
    p.close()


def _reset(p):
    p.reload()
    p.wait_for_function("() => document.getElementById('page').complete")


def _at(p, x_mm, y_mm):
    """Screen position of a point of the map page (mm), scrolled into view."""
    p.locator("#page").scroll_into_view_if_needed()
    box = p.locator("#page").bounding_box()
    k = box["width"] / p.evaluate("() => PAGE.width_mm")
    p.evaluate(f"() => document.getElementById('stage').scrollTo(0, {max(0, y_mm * k - 300)})")
    box = p.locator("#page").bounding_box()
    return box["x"] + x_mm * k, box["y"] + y_mm * k


def test_a_dragged_rectangle_follows_the_mouse_and_stops_on_release(pick_page):
    p = pick_page
    _reset(p)
    x0, y0 = _at(p, 60, 180)
    p.mouse.move(x0, y0)
    p.mouse.down()
    for i in range(1, 21):
        p.mouse.move(x0 + 10 * i, y0 + 6 * i)
    p.mouse.up()
    crop = p.evaluate("() => rect")
    assert crop and crop[2] - crop[0] > 30 and crop[3] - crop[1] > 18  # about 44 x 27 mm, not a few mm
    p.mouse.move(x0 + 400, y0 + 300)  # no button pressed: the rectangle stays
    assert p.evaluate("() => rect") == crop


def test_the_right_button_and_a_double_click_close_a_polygon(pick_page):
    p = pick_page
    _reset(p)
    p.click("input[name=mode][value=poly]")
    for x, y in ((60, 180), (100, 180), (100, 210)):
        p.mouse.click(*_at(p, x, y))
    p.mouse.click(*_at(p, 70, 215), button="right")
    assert p.evaluate("() => [pts.length, closed]") == [3, True]  # closed, no corner added
    prevented = p.evaluate("""() => { const e = new MouseEvent('contextmenu', {bubbles: true, cancelable: true});
                                      return !document.getElementById('wrap').dispatchEvent(e); }""")
    assert prevented  # no browser menu on the map

    _reset(p)
    p.click("input[name=mode][value=poly]")
    for x, y in ((60, 180), (100, 180)):
        p.mouse.click(*_at(p, x, y))
    p.mouse.dblclick(*_at(p, 100, 210))
    assert p.evaluate("() => [pts.length, closed]") == [3, True]  # the double click is one corner


def test_only_the_fields_of_the_chosen_shape_are_shown(pick_page):
    p = pick_page
    _reset(p)
    p.click("#more > summary")
    shown = {}
    for mode in ("rect", "poly", "fixed"):
        p.click(f"input[name=mode][value={mode}]")
        shown[mode] = {i for i in ("cropForm", "pointsBox", "undo", "close", "dEdge", "dQr", "fixedBox", "widthBox")
                       if p.locator(f"#{i}").is_visible()}
    assert shown == {"rect": {"cropForm", "widthBox"}, "poly": {"pointsBox", "undo", "close", "dEdge", "widthBox"},
                     "fixed": {"cropForm", "fixedBox"}}


def test_only_the_map_switches_off_everything_besides_the_map(pick_page):
    p = pick_page
    _reset(p)
    p.click("input[name=mode][value=fixed]")
    before = p.evaluate("() => fixedSize().h")
    p.click("#onlyMap")
    assert not any(p.evaluate("() => DETAILS.map(id => document.getElementById(id).checked)"))
    cmd = p.locator("#cmd").text_content()
    assert '--title ""' in cmd and "features.north_symbol=false" in cmd and "features.scale_bar=false" in cmd
    assert p.evaluate("() => fixedSize().h") > before  # no margins: the plate holds more map
    assert p.locator("#detailsStatus").text_content()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("app_pages")
    rules = replace(load_config().app, work_dir=str(tmp / "work"), memory_dir=str(tmp / "memory"),
                    validate=False, open_folder=False)
    server, state = make_server("it", root=ROOT, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/?t={state.token}"
    server.shutdown()
    load_config()


def test_the_app_builds_from_page_1_and_opens_page_2(browser, app_url):
    p = browser.new_page(viewport={"width": 1400, "height": 900})
    p.goto(app_url)
    p.wait_for_function("() => document.getElementById('page').complete")
    assert p.locator("#appBar").is_visible() and not p.locator("#cmdSection").is_visible()
    assert p.evaluate("() => mode") == "fixed"  # the plate of fixed size is already there
    assert not p.locator("#addGeo").is_visible() and p.locator("#buildBtn").is_visible()  # a short page
    words = p.evaluate("() => document.querySelector('main').innerText.trim().split(/\\s+/).length")
    assert words < 140, words  # it was 284
    p.fill("#plateW", "120")
    p.fill("#plateH", "120")
    p.click("#buildBtn")
    p.wait_for_url("**/tavoletta?**", timeout=180_000)
    p.wait_for_load_state("load")
    assert p.locator("#appSave").is_visible()
    assert p.locator("#appRebuild").text_content() == "Aggiorna"
    assert p.locator("#appExport").text_content() == "Esporta"
    assert "/zona?map=" in p.locator("#appBack").get_attribute("href")
    assert not p.locator("#download").is_visible()
    # "Join to…": one layer joined to another, for the next Update.
    a, b = p.evaluate("() => CLASSES.filter(c => c.on_model).slice(0, 2).map(c => [c.class, c.label])")
    p.select_option(f"#jn-{a[0]}", b[0])
    assert f'same_as = "{b[0]}"' in p.evaluate("() => toml()")
    assert f"{a[1]} unito a: {b[1]}" in p.locator("#rebuild").text_content()
    # The two switches are short; the explanation opens with the keyboard and closes with Esc.
    assert p.locator("#tipTextures").is_hidden()
    p.focus("button[aria-controls=tipTextures]")
    assert p.locator("#tipTextures").is_visible()
    assert p.locator("#fTextures").get_attribute("aria-describedby") == "tipTextures"
    p.keyboard.press("Escape")
    assert p.locator("#tipTextures").is_hidden()
    # A pattern changed number by number, and a raised border, for the next Update.
    c = p.evaluate("() => CLASSES.find(c => c.role === 'terrain' && c.texture_def && c.on_model && "
                   "!state.classes[c.class].same_as).class")
    p.click(f"#px-{c} > summary")

    def put(field, value):
        p.fill(f"#{field}-{c}", value)
        p.press(f"#{field}-{c}", "Tab")

    put("pitch_mm", "5")
    put("bd", "1.2")
    block = p.evaluate("() => toml()").split(f"[class.{c}]")[1].split("[class.")[0]
    assert "pitch_mm = 5" in block and "border_mm = 1.2" in block and "texture = {" in block
    put("size_mm", "9")  # larger than the distance: said at once, and not built
    assert p.locator(f"#pw-{c}").text_content()
    p.click("#appRebuild")
    assert "deve essere più grande" in p.locator("#appStatus").text_content()
    put("size_mm", "1")
    first = p.url
    p.click("#appRebuild")  # the changed pattern and border do build
    p.wait_for_function("u => location.href !== u", arg=first, timeout=180_000)
    p.wait_for_load_state("load")
    assert p.evaluate(f"() => CLASSES.find(c => c.class === '{c}').border_mm") == 1.2
    p.goto(app_url)
    p.wait_for_function("() => document.getElementById('page').complete")
    assert p.evaluate("() => document.getElementById('plateW').value") == "120"  # the map remembers
    p.close()
