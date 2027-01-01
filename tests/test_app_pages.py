"""The two pages in a real browser (Playwright, skipped where it is not installed):

* drawing on the area page: a dragged rectangle follows the mouse and stops when the
  button is released; the right button and a double click close a polygon;
* "Only the map" switches off everything besides the map;
* the app: page 1 builds the plate with progress lines and opens page 2, which has
  "Update", "Export" and "Back to the area";
* "All settings", a window of its own from both pages: search, changed settings, back to the
  starting value, the keyboard and axe (where axe-playwright-python is installed);
* "Interface language" at the top of the pages: every open page follows, nothing typed is lost,
  the plate's language ("Language of the plate") does not change.
"""

import json
import threading
from dataclasses import replace
from itertools import pairwise
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import pytest
from sample_map import NAVILE, ROOT

from pdf_map_to_stl import i18n
from pdf_map_to_stl.app import make_server
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.pick import write_picker

sync_api = pytest.importorskip("playwright.sync_api")
try:
    from axe_playwright_python.sync_playwright import Axe
except ImportError:  # the accessibility rules are checked where it is installed
    Axe = None


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(headless=True, ignore_default_args=["--hide-scrollbars"])  # with them, as people have it: they take room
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
        shown[mode] = {i for i in ("cropForm", "pointsBox", "undo", "close", "dEdge", "dQr", "fixedBox", "widthBox", "chosenBox")
                       if p.locator(f"#{i}").is_visible()}
    assert shown == {"rect": {"cropForm", "widthBox", "dQr"}, "poly": {"pointsBox", "undo", "close", "dEdge", "widthBox", "dQr"},
                     "fixed": {"cropForm", "fixedBox", "dQr"}}  # the QR code: a point in the middle by itself (14 December 2026)


def test_only_the_map_switches_off_everything_besides_the_map(pick_page):
    p = pick_page
    _reset(p)
    p.click("input[name=mode][value=fixed]")
    before = p.evaluate("() => fixedSize().h")
    p.click("#onlyMap")
    assert not any(p.evaluate("() => DETAILS.filter(id => id !== 'dQr').map(id => document.getElementById(id).checked)"))
    assert p.evaluate("() => pointWhere()") == "none" and p.locator("#dQr").is_hidden()  # no cone, so no code
    cmd = p.locator("#cmd").text_content()
    assert '--title ""' in cmd and "features.north_symbol=false" in cmd and "features.scale_bar=false" in cmd
    assert p.evaluate("() => fixedSize().h") > before  # no margins: the plate holds more map
    assert p.locator("#buildStatus").text_content() == "Solo la mappa, senza margini."


def test_the_sign_for_north_is_chosen_under_its_tick(pick_page):
    p = pick_page
    _reset(p)
    assert p.locator("#northStyle").input_value() == "rose" and "north_style" not in p.locator("#cmd").text_content()
    p.select_option("#northStyle", "guide")
    assert "--set features.north_style=guide" in p.locator("#cmd").text_content()
    assert p.evaluate("() => buildOptions().details.north_style") == "guide"
    kept = p.evaluate("() => pageState()")
    p.uncheck("#dNorth")
    assert p.locator("#northStyle").is_hidden() and "north_style" not in p.locator("#cmd").text_content()
    p.evaluate("s => { document.getElementById('northStyle').value = 'rose'; restoreState(s); update(); }", kept)
    assert p.locator("#northStyle").is_visible() and p.locator("#northStyle").input_value() == "guide"
    p.select_option("#northStyle", "rose")


def test_an_explanation_has_a_picture_that_only_sighted_people_meet(pick_page):
    """ "E se non facesse vedere solo una descrizione ma anche un'immagine?" (1 January 2027)."""
    p = pick_page
    _reset(p)
    assert p.evaluate("() => Object.keys(PICTURES).filter(k => !document.querySelector(`[data-tip=${k}]`))") == []
    assert p.evaluate("() => Object.values(PICTURES).filter(v => /NaN|undefined/.test(v)).length") == 0
    p.hover("#northStyleBox")
    p.wait_for_selector("#tip svg")
    assert p.locator("#tip").get_attribute("aria-hidden") == "true" and p.locator("#tip p").inner_text().startswith("Stella")
    assert p.evaluate("() => [...tips.values()].every(said => !said.querySelector('svg'))")  # what a screen reader reads
    p.keyboard.press("Escape")
    p.wait_for_selector("#tip", state="hidden")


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


@pytest.fixture
def context(browser):
    c = browser.new_context(viewport={"width": 1400, "height": 900})
    c.errors = []
    c.on("weberror", lambda e: c.errors.append(str(e.error)))
    yield c
    assert not c.errors
    c.close()


def _open(context, url):
    p = context.new_page()
    p.goto(url)
    p.wait_for_function("() => document.getElementById('page').complete")
    return p


def _tabs(p):
    """What the Tab key meets, in order: really pressed, as whoever does not use a mouse does."""
    p.evaluate("() => document.activeElement.blur()")
    out = []
    for _ in range(200):
        p.keyboard.press("Tab")
        name = p.evaluate("""() => { const e = document.activeElement; if (e === document.body) return null;
            return (e.getAttribute('aria-label') || (e.labels && e.labels[0] ? e.labels[0].textContent : e.textContent)).trim(); }""")
        if name is None:
            break
        out.append(name.split("\n")[0].strip())
    return out


def _covered(p, bar, stops=60):
    """What the Tab key meets that the bar at the bottom of the window hides."""
    out = []
    for _ in range(stops):
        p.keyboard.press("Tab")
        out.append(p.evaluate("""bar => { const e = document.activeElement, b = document.querySelector(bar), r = e.getBoundingClientRect(),
            t = b.getBoundingClientRect(); return e !== document.body && !b.contains(e) && r.bottom > t.top + 1 && r.top < t.bottom
            && r.right > t.left && r.left < t.right ? e.id || e.textContent : ""; }""", bar))
    return [name for name in out if name]


def _in_view(p, line):
    """Is this line of text on the screen, whatever the page is scrolled to?"""
    box = p.locator(line).bounding_box()
    return box["height"] > 0 and box["y"] >= 0 and box["y"] + box["height"] <= p.viewport_size["height"]


def _build(p, name="Costruisci"):
    p.get_by_role("button", name=name).click()
    p.wait_for_selector("#resultBox:not([hidden])", timeout=180_000)


def _adjust(context, p):
    with context.expect_page() as other:
        p.locator("#tuneBtn").click()  # "Regola" (by its name it would also be "Tutte le regolazioni")
    q = other.value
    q.wait_for_load_state("load")
    return q


def _small(p):
    """A small plate, quick to build, where the map has green, portici, walls and buildings."""
    p.fill("#plateW", "120")
    p.fill("#plateH", "120")
    p.evaluate("() => { centre = [95, 208]; update(); }")


def test_one_page_with_the_few_things_that_matter(context, app_url):
    p = _open(context, app_url)
    assert not p.locator("#cmdSection").is_visible()
    assert [t.split(" ")[0] for t in _tabs(p)] == [
        "Italiano", "English", "Mostra",  # "Interface language" (8 December 2026), "Show the explanations" (26 December)
        "Mappa", "Aggiungi", "Nome", "Mappa", "Dettagliata", "Braille", "Lingua", "Centro", "Dove", "Al", "QR", "Pendenze", "Tolleranza",
        "Altre", "Costruisci", "Zoom", "Zoom"]
    words = p.evaluate("""() => { const heard = document.querySelectorAll('.visually-hidden'); heard.forEach(e => { e.hidden = true; });
        const n = t => t.trim().split(/\\s+/).length, lists = [...document.querySelectorAll('select')].filter(e => e.checkVisibility());
        const shut = lists.reduce((s, e) => s + n(e.innerText) - n(e.selectedOptions[0].text), 0);  // of a list only the choice is seen
        const seen = n(document.body.innerText) - shut; heard.forEach(e => { e.hidden = false; }); return seen; }""")
    assert words < 80, p.evaluate("() => document.body.innerText")  # to see: it was 94, then 44; the name, another map, the
    # language and the slopes "non sono cose rare" (7 December 2026), and the cone is there before building (26 December 2026);
    # one tick for a map already tactile, and the tolerance of the joints (30 December 2026)
    assert p.evaluate("() => document.getElementById('more').getBoundingClientRect().bottom < "
                      "document.getElementById('buildSection').getBoundingClientRect().top")  # all in one screen, nothing to scroll
    assert p.locator("h1").text_content() == "Mappa tattile" == p.title()
    assert p.evaluate("() => buildOptions().preset") == "detailed" and p.evaluate("() => mode") == "fixed"
    assert p.locator("#resultBox").is_hidden() and p.locator("#preview").is_hidden()
    p.click("#more > summary")  # everything else is still there
    for i in ("shapeBox", "fixedBox", "bedBox", "detailsBox"):
        assert p.locator(f"#{i}").is_visible(), i


def test_the_print_bed_is_two_sizes(context, app_url):
    """ "Semplicemente piatto di stampa in cui si imposta le due dimensioni del piatto" (26 December 2026): no list of printers."""
    p = _open(context, app_url)
    p.click("#more > summary")
    width, depth, pieces = p.get_by_label("Piatto di stampa, larghezza in mm"), p.get_by_label("Piatto di stampa, profondità in mm"), p.locator("#piecesInfo")
    assert (width.input_value(), depth.input_value()) == ("256", "256") and p.locator("select:visible").count() == 3  # the map, the sign for north, the language
    p.fill("#plateW", "200")
    assert pieces.text_content() == "In un pezzo solo"
    width.fill("180")
    depth.fill("180")
    assert p.evaluate("() => buildOptions().bed") == [180, 180] and pieces.text_content() == "In 2 pezzi"
    p.evaluate("() => { setBed([220, 215]); update(); }")  # as the app remembers it for every map
    assert (width.input_value(), depth.input_value()) == ("220", "215") and pieces.text_content() == "In un pezzo solo"


def test_the_explanations_are_under_every_choice_when_asked_for(context, app_url):
    """One button at the top of every page, off at the start and remembered, for who does not find the bubbles."""
    p = _open(context, app_url)
    button = p.get_by_role("button", name="Mostra le spiegazioni")
    assert button.get_attribute("aria-pressed") == "false" and p.locator(".told:visible").count() == 0
    p.click("#more > summary")
    w = _all_settings(context, p)
    w.get_by_role("button", name="Pezzi e incastri").click()
    help_ = w.locator("[data-key='pieces.joint'] .help")
    assert help_.bounding_box()["width"] <= 1
    try:
        button.click()
        shown = """() => [...tips].filter(([el]) => el.offsetParent && !el.closest('#buildSection'))
            .map(([el, said]) => [el.dataset.tip, said.offsetHeight > 0 && said.previousElementSibling === el])"""
        assert len(p.evaluate(shown)) > 20 and all(under for _, under in p.evaluate(shown))
        assert p.locator("#dEdge").is_hidden() and p.get_by_text("dice alle dita dove finisce la mappa").is_hidden()  # nor what is not there
        p.locator("#nameBox").hover()
        p.wait_for_timeout(600)
        assert p.locator("#tip").is_hidden()  # not twice
        assert "Coda di rondine" in help_.inner_text() and help_.bounding_box()["width"] > 200  # the other window follows
        assert not p.evaluate("() => document.documentElement.scrollWidth > innerWidth")
        if Axe:
            for page in (p, w):
                found = Axe().run(page).response["violations"]
                assert not found, [(v["id"], v["nodes"][0]["target"]) for v in found]
        p.reload()
        p.wait_for_function("() => document.getElementById('page').complete")
        assert button.get_attribute("aria-pressed") == "true" and p.locator(".told:visible").count() > 10  # remembered
    finally:
        if button.get_attribute("aria-pressed") == "true":
            with p.expect_response("**/api/ui_help**"):
                button.click()
    assert p.locator(".told:visible").count() == 0


@pytest.mark.parametrize("size", [(1400, 900), (1280, 620), (683, 340), (420, 800), (320, 640)])  # the third: a small laptop at 200 %
def test_build_is_last_and_always_in_view(browser, app_url, size):
    """ "Costruisci" was lost once the other options were open (a blind reader, 21 December 2026); after "Altre opzioni", whoever
    does not see the page knows that they are there (another one, 23 December)."""
    context = browser.new_context(viewport={"width": size[0], "height": size[1]})
    p = _open(context, app_url)
    build = p.get_by_role("button", name="Costruisci")
    where = build.bounding_box()
    assert where["y"] + where["height"] <= size[1]
    title = p.locator("#more > summary")
    title.scroll_into_view_if_needed()
    above = title.bounding_box()["y"]
    title.click()
    assert title.bounding_box()["y"] == pytest.approx(above, abs=1)  # the scroll bar that comes does not push it away from the pointer
    assert build.bounding_box()["y"] == pytest.approx(where["y"], abs=1) or size[0] < 760  # in the same place, whatever is open
    p.evaluate("() => { document.activeElement.blur(); document.querySelector('main').scrollTo(0, 0); scrollTo(0, 0); }")
    met = []
    for _ in range(60):
        p.keyboard.press("Tab")
        met.append(p.evaluate("""() => { const e = document.activeElement, bar = document.getElementById('buildSection').getBoundingClientRect();
            const r = e.getBoundingClientRect(), own = e.closest('#buildSection'), map = e.closest('#stage');
            return [e.id, !own && r.bottom > bar.top + 1 && r.top < bar.bottom && r.right > bar.left, !!map || bar.bottom <= innerHeight + 1]; }"""))
        if met[-1][0] == "zout":
            break
    ids = [i for i, _, _ in met]
    assert ids[-3:] == ["buildBtn", "zin", "zout"] and "allSettings" in ids[:-3]
    assert not [i for i, covered, _ in met if covered]  # the bar never hides what has the focus
    assert all(shown for _, _, shown in met)
    assert not p.evaluate("() => document.documentElement.scrollWidth > innerWidth")
    context.close()


def test_what_build_answers_does_not_move_it(context, app_url):
    """A field left by clicking on "Costruisci" makes "Fatta." and its buttons go away: the button must stay under the pointer."""
    p = _open(context, app_url)
    y = "() => document.getElementById('buildBtn').getBoundingClientRect().y"
    alone = p.evaluate(y)
    p.evaluate("() => { built = 'x'; $('resultBox').hidden = false; $('buildStatus').textContent = 'Fatta. '.repeat(20); }")
    assert p.evaluate(y) == alone and p.locator("#saveBtn").is_visible()
    p.evaluate("() => stale()")
    assert p.evaluate(y) == alone and p.locator("#saveBtn").is_hidden() and p.locator("#buildStatus").text_content().startswith("Hai cambiato qualcosa")


def test_the_steps_of_a_build_are_shown_once_and_read_aloud(context, app_url):
    """ "Passo 5 di 9" was on the page twice: the line to see and the line to hear."""
    p = _open(context, app_url)
    line = "Passo 5 di 9: costruisco la tavoletta in 3D…"
    p.route("**/api/build?**", lambda r: r.fulfill(json={"job": "x"}))
    p.route("**/api/job?**", lambda r: r.fulfill(json={"state": "running", "lines": [line]}))
    p.evaluate("() => { APP.ui.announce_every_s = 0.1; }")
    p.get_by_role("button", name="Costruisci").click()
    p.wait_for_function("t => document.getElementById('buildHeard').textContent === t", arg=line)
    assert p.locator("#buildHeard").get_attribute("role") == "status" and p.locator("#buildHeard").bounding_box()["width"] <= 1
    assert p.locator("#buildProgress").text_content() == line and p.locator("#buildProgress").get_attribute("aria-hidden") == "true"
    assert p.locator("#buildStatus").text_content() == "Costruisco…"


READY = "() => ahead.key === plateKey()"  # the program has answered about the plate as it is on the page now


def _asked(p):
    """The builds the page asks for: none is made."""
    asked = []
    p.route("**/api/build?**", lambda r: (asked.append(r.request.post_data_json["options"]), r.fulfill(status=400, json={"error": "Prova."})))
    return asked


def _type(p, **fields):
    for name, value in fields.items():
        p.fill(f"#{name}", str(value))
        p.locator(f"#{name}").press("Tab")
    p.wait_for_function(READY)


def test_the_area_drawn_follows_a_long_name(context, app_url):
    """The strips of the title were guessed from a short one: with a long name the red rectangle showed map that the plate
    does not have (26 December 2026). Now the program works them out (tests/test_before_a_build.py)."""
    p = _open(context, app_url)
    drawn = "() => { const r = fixedRect(); return [r[2] - r[0], r[3] - r[1]].map(v => v * fixedSize().M / fixedSize().N); }"
    p.check("input[name=writing][value=both]")
    _type(p, plateName="Parco")
    short = p.evaluate(drawn)
    middle = p.evaluate("() => centre")
    _type(p, plateName="Giardini della Stazione")
    w, h = p.evaluate(drawn)
    assert w == pytest.approx(short[0]) == pytest.approx(170) and h < short[1] - 20 and p.evaluate("() => centre") == middle
    assert h == pytest.approx(170 - sum(p.evaluate("() => ahead.strips")))
    with p.expect_request("**/api/plate?**"):  # back from "All settings", where something may have changed
        p.evaluate("() => window.dispatchEvent(new Event('focus'))")


def _spoken(p):
    """From now on, what a screen reader says by itself: every change of the lines it follows, in ``spoken``."""
    p.evaluate("""() => { window.spoken = []; for (const line of document.querySelectorAll('[role=status], [role=alert]'))
        new MutationObserver(() => { if (line.getAttribute('aria-live') !== 'off' && line.checkVisibility() && line.textContent.trim()) spoken.push(line.textContent); })
          .observe(line, { childList: true, characterData: true, subtree: true }); }""")


def _focused(p):
    """What a screen reader says on arriving at a field: its name, whether it is wrong, its description."""
    return p.evaluate("""() => { const e = document.activeElement, text = ids => (ids || '').split(' ').filter(Boolean).map(i => document.getElementById(i).textContent);
        return [e.id, e.getAttribute('aria-invalid'), text(e.getAttribute('aria-describedby'))[0]]; }""")


HEIGHT = "Altezza della tavoletta: con queste scritte servono almeno "


def test_what_is_wrong_is_said_once_the_field_is_left_and_only_while_it_is(context, app_url):
    """ "La parte finale di avviso errori non mi sembra pratica e funzionale" (26 December 2026): ten places spoke at every key, and
    could say opposite things. One line, over "Costruisci": the field, and what to type there."""
    p = _open(context, app_url)
    p.click("#more > summary")
    _spoken(p)
    line, height = p.locator("#buildStatus"), p.locator("#plateH")
    height.focus()
    for text in ("", "5", "55"):  # typing: silence
        height.fill(text)
        p.wait_for_timeout(100)
        assert line.text_content() == "" and height.get_attribute("aria-invalid") == "false"
    height.press("Tab")
    p.wait_for_function("t => document.getElementById('buildStatus').textContent.startsWith(t)", arg=HEIGHT)
    said = line.text_content()
    assert height.get_attribute("aria-invalid") == "true" and p.evaluate("() => spoken") == [said]  # once
    p.fill("#plateH", "170")  # put right: gone at once, before leaving the field
    p.wait_for_function("() => !document.getElementById('buildStatus').textContent")
    assert height.get_attribute("aria-invalid") == "false" and p.evaluate("() => spoken") == [said]
    for field, value, words in (("plateW", "20", "Larghezza della tavoletta: scrivi un numero da 50 a 1000."),
                                ("cx0", "5000", "Da sinistra: scrivi un numero da 0 a "), ("bedW", "", "Piatto di stampa: scrivi un numero da 50 a 2000."),
                                ("mapCentre", "boh", "Centro della mappa: scrivi latitudine e longitudine, per esempio 44.5357, 11.3496.")):
        right = p.input_value(f"#{field}")
        p.fill(f"#{field}", value)
        p.locator(f"#{field}").press("Tab")
        p.wait_for_function("t => document.getElementById('buildStatus').textContent.startsWith(t)", arg=words)
        assert p.input_value(f"#{field}") == value  # what was typed stays, to be put right
        p.fill(f"#{field}", right)
        p.locator(f"#{field}").press("Tab")
        p.wait_for_function("() => !document.getElementById('buildStatus').textContent")


def test_build_goes_to_what_is_wrong(context, app_url):
    """Without seeing the page, a message that names a field has the field still to be found, among some forty."""
    p = _open(context, app_url)
    asked, build = _asked(p), p.get_by_role("button", name="Costruisci")
    p.click("#more > summary")
    for fields, field, words in (({"plateH": 55}, "plateH", HEIGHT), ({"plateH": 170, "tscale": 50000}, "tscale", "Scala della tavoletta: la mappa è troppo piccola. Scrivi "),
                                 ({"tscale": 1000, "plateH": 100, "plateName": "Dalla stazione al parco della Montagnola e ritorno"}, "plateName", "Nome sulla tavoletta: è lungo")):
        _type(p, **fields)
        if p.evaluate("() => document.getElementById('more').open"):
            p.click("#more > summary")  # its field is out of sight
        _spoken(p)
        build.click()
        p.wait_for_function("id => document.activeElement.id === id", arg=field)
        where, wrong, reason = _focused(p)
        assert (where, wrong) == (field, "true") and reason.startswith(words) and p.locator(f"#{field}").is_visible()
        assert reason == p.locator("#buildStatus").text_content() and p.evaluate("() => spoken") == [] and not asked  # not said twice
        assert p.evaluate("""() => document.activeElement.closest('label').getBoundingClientRect().top
            >= document.querySelector('main').getBoundingClientRect().top"""), field  # its name too, also where that is over it
        p.wait_for_function("() => document.getElementById('buildStatus').getAttribute('aria-live') === 'polite'")
    _type(p, plateName="Parco")
    assert p.locator("#buildStatus").text_content() == ""
    with p.expect_response("**/api/build?**"):
        build.click()  # at once: no warning to press again on
    p.wait_for_function("() => document.getElementById('buildStatus').textContent === 'La costruzione non è riuscita. Prova.'")
    assert len(asked) == 1 and p.evaluate("() => document.activeElement.id") == "buildBtn"
    p.click("#more > summary")
    _type(p, tscale=4000)  # a large part of the map: a choice, not a mistake; what it means is told with the field
    p.locator("#tscale").focus()
    assert p.locator("#buildStatus").text_content() == "" and "Oltre 1:2000 molti dettagli sono troppo piccoli" in _focused(p)[2]


def test_a_build_can_be_changed_or_stopped_at_any_time(context, app_url):
    """It was "wait until it ends", for as long as half an hour, with a wrong number typed. The last request is the one that counts."""
    p = _open(context, app_url)
    jobs, stopped, state = [], [], {"state": "running", "lines": ["Passo 5 di 8: costruisco la tavoletta in 3D…"]}
    p.route("**/api/build?**", lambda r: (jobs.append(r.request.post_data_json["options"]["name"]), r.fulfill(json={"job": f"job{len(set(jobs))}"})))
    p.route("**/api/stop?**", lambda r: (stopped.append(r.request.post_data_json["job"]), r.fulfill(json={"state": "stopped"})))
    p.route("**/api/job?**", lambda r: r.fulfill(json=state))
    p.route("**/api/preview?**", lambda r: r.fulfill(status=404))
    line, build, stop = p.locator("#buildStatus"), p.get_by_role("button", name="Costruisci"), p.get_by_role("button", name="Ferma")
    assert stop.is_hidden()
    build.focus()
    p.keyboard.press("Enter")
    p.wait_for_function("() => document.getElementById('buildProgress').textContent")
    assert line.text_content() == "Costruisco…" and stop.is_visible() and p.evaluate("() => document.activeElement.id") == "buildBtn"
    p.keyboard.press("Enter")  # pressed again: how far it is, not another plate
    p.wait_for_function("t => document.getElementById('buildHeard').textContent === t", arg=state["lines"][0])
    p.fill("#plateName", "Nuovo")
    p.locator("#plateName").press("Tab")
    assert line.text_content() == "Hai cambiato qualcosa: premi di nuovo «Costruisci»." and stop.is_visible()
    build.click()
    p.wait_for_function("() => running === 'job2'")
    assert line.text_content() == "Costruisco…" and jobs == ["", "", "Nuovo"] and not stopped  # the program stops the first
    stop.focus()
    p.keyboard.press("Enter")
    assert line.text_content() == "Fermata." and stop.is_hidden() and stopped == ["job2"]
    assert p.evaluate("() => document.activeElement.id") == "buildBtn" and p.locator("#buildProgress").text_content() == ""
    build.click()
    p.wait_for_function("() => document.getElementById('buildProgress').textContent")
    p.fill("#plateName", "Altro")  # changed while it is made, and not built again: what comes out is not this page's plate
    p.locator("#plateName").press("Tab")
    state.update(state="done", readable=True, unknown=0, pieces=None)
    p.wait_for_function("() => !running && document.getElementById('buildStatus').textContent === 'Hai cambiato qualcosa: premi di nuovo «Costruisci».'")
    assert p.locator("#resultBox").is_hidden()
    state.clear()
    state.update(state="stopped", lines=[])
    build.click()
    p.wait_for_function("() => document.getElementById('buildStatus').textContent === \"Fermata da un'altra finestra.\"")
    assert "alert" not in (line.get_attribute("class") or "")  # nothing to put right


def test_a_map_without_driveways_is_said_when_the_plate_is_done(context, app_url):
    """OpenOrienteeringMap leaves the ways to the houses out unless asked: the road to a house was missing, and nothing said why."""
    p = _open(context, app_url)
    p.route("**/api/build?**", lambda r: r.fulfill(json={"job": "a"}))
    p.route("**/api/job?**", lambda r: r.fulfill(json={"state": "done", "readable": True, "unknown": 0, "pieces": None, "no_driveways": True}))
    p.route("**/api/preview?**", lambda r: r.fulfill(status=404))
    p.get_by_role("button", name="Costruisci").click()
    p.wait_for_function("() => document.getElementById('buildStatus').textContent.startsWith('Fatta. Mancano le strade')")
    assert "Show driveways" in p.locator("#buildStatus").text_content()


@pytest.mark.parametrize("text, said", [("railway", "che sulla tavoletta non si sente"), ("railway_wall", "i binari si sentono come muri")])
def test_a_railway_is_said_when_the_plate_is_done(context, app_url, text, said):
    """It cannot be felt, or feels like walls, and whoever reads the plate walks there."""
    p = _open(context, app_url)
    p.route("**/api/build?**", lambda r: r.fulfill(json={"job": "a"}))
    p.route("**/api/job?**", lambda r: r.fulfill(json={"state": "done", "readable": True, "unknown": 0, "pieces": None, "railway": text}))
    p.route("**/api/preview?**", lambda r: r.fulfill(status=404))
    p.get_by_role("button", name="Costruisci").click()
    p.wait_for_function("() => document.getElementById('buildStatus').textContent.includes('ferrovia')")
    assert said in p.locator("#buildStatus").text_content()


def test_the_program_closed_is_said(context, app_url):
    """ "Failed to fetch": the black window was closed, or the computer started again."""
    p = _open(context, app_url)
    p.route("**/api/build?**", lambda r: r.abort())
    p.get_by_role("button", name="Costruisci").click()
    p.wait_for_function("() => document.getElementById('buildStatus').textContent.startsWith('Il programma è chiuso.')")
    p.unroute("**/api/build?**")
    p.route("**/api/build?**", lambda r: r.fulfill(status=403, json={"error": "?"}))  # opened again: this page is of the one before
    p.fill("#plateName", "Nuovo")
    p.locator("#plateName").press("Tab")
    p.wait_for_function("() => !document.getElementById('buildStatus').textContent")
    p.get_by_role("button", name="Costruisci").click()
    p.wait_for_function("() => document.getElementById('buildStatus').textContent.startsWith('Il programma è chiuso.')")


def test_every_part_that_opens_has_its_name(context, app_url):
    """ "role=region e aria-labelledby che punta al pulsante che lo apre": otherwise, among many options, one gets lost (a blind
    reader who knows HTML, 23 December 2026)."""
    p = _open(context, app_url)
    other = p.get_by_role("region", name="Altre opzioni")
    assert other.count() == 0 and p.get_by_role("heading", name="Costruisci la tavoletta").count() == 1
    p.click("#more > summary")
    assert other.is_visible() and other.locator("#allSettings").count() == 1
    w = _all_settings(context, p)
    w.get_by_role("button", name="Pezzi e incastri").click()
    assert w.get_by_role("region", name="Pezzi e incastri").is_visible() and w.get_by_role("region").count() == 1
    w.get_by_role("button", name="Avanzate").click()
    w.evaluate("() => GROUPS.forEach(g => show(g, true))")
    inner = w.evaluate("() => [...document.querySelectorAll('.group .group > [aria-labelledby]')].map(e => e.getAttribute('role'))")
    assert len(inner) > 30 and set(inner) == {"group"}  # some 50 landmarks would be too many
    assert w.evaluate("() => GROUPS.every(g => document.getElementById(g.body.getAttribute('aria-labelledby')) === g.button)")
    w.fill("#search", "mm")  # a search opens many at once
    assert w.get_by_role("region").count() == 0 and w.locator("#groups > .group > [role=group]:visible").count() > 6
    w.get_by_role("button", name="Base", exact=True).click()  # as it starts, for the other tests


@pytest.mark.slow  # a page in the browser
def test_the_height_of_the_slopes_is_asked_once_they_are_ticked(context, app_url):
    p = _open(context, app_url)  # "mettiamo una casella che fa scegliere subito quanto deve essere il dislivello" (6 December 2026)
    step = p.get_by_label("Gradino tra due curve di livello")
    assert step.is_hidden() and p.evaluate("() => buildOptions().slope_step") is None
    p.get_by_label("Pendenze").check()
    assert step.is_visible() and step.input_value() == "4,8"  # relief.step_mm, written the Italian way
    assert p.evaluate("() => buildOptions().slope_step") == 4.8
    step.fill("")
    step.type("2,4")  # typed with a comma: 2.4, not 24
    assert p.evaluate("() => buildOptions().slope_step") == 2.4 and p.evaluate("() => pageState().slopeStep") == "2,4"
    assert "--set relief.step_mm=2.4" in p.evaluate("() => command()") and p.locator("#buildStatus").text_content() == ""
    for wrong in ("24", "boh", "0", ""):  # not used, and said
        step.fill(wrong)
        step.press("Tab")
        assert p.evaluate("() => buildOptions().slope_step") == 4.8 and step.get_attribute("aria-invalid") == "true"
        assert p.locator("#buildStatus").text_content() == "Gradino tra due curve di livello: scrivi un numero da 0,1 a 20."
    p.evaluate("() => restoreState({...pageState(), slopes: false, slopeStep: '1,2'})")  # a map remembers it
    assert step.is_hidden() and step.input_value() == "1,2"


def test_the_tolerance_of_the_joints_is_in_view_and_the_same_for_every_map(context, app_url):
    """ "di default nella pagina della mappa metti la tolleranza degli incastri regolabile" (30 December 2026)."""
    p = _open(context, app_url)
    gap = p.get_by_label("Tolleranza degli incastri")
    assert gap.is_visible() and gap.input_value() == "0,1" and p.evaluate("() => buildOptions().joint_gap") == 0.1
    assert "joint_gap" not in p.evaluate("() => command()")
    gap.fill("0,15")
    assert p.evaluate("() => buildOptions().joint_gap") == 0.15 and p.evaluate("() => problem()") is None
    assert "--set pieces.joint_gap_mm=0.15" in p.evaluate("() => command()")
    gap.fill("3")  # a hole that large holds nothing
    assert p.evaluate("() => problem()")[1] == "Tolleranza degli incastri: scrivi un numero da 0 a 1."
    gap.fill("0")
    assert p.evaluate("() => problem()") is None and p.evaluate("() => buildOptions().joint_gap") == 0


def test_the_plate_can_be_written_in_letters(context, app_url):
    p = _open(context, app_url)
    p.get_by_label("Semplice").check()  # the detailed plate's 30 mm margins hold the letters too
    assert p.get_by_role("radio", name="Braille e testo in nero").is_checked()  # the start since 8 December 2026
    p.get_by_role("radio", name="Braille", exact=True).check()
    fixed = p.evaluate("() => fixedSize().mapH")
    p.get_by_role("radio", name="Braille", exact=True).focus()
    p.keyboard.press("ArrowRight")  # without a mouse
    assert p.get_by_role("radio", name="Braille e testo in nero").is_checked()
    assert p.evaluate("() => buildOptions().writing") == "both"
    assert p.evaluate("() => fixedSize().mapH") <= fixed  # the letters fit beside the 20 mm compass rose (5 December 2026)
    p.get_by_role("radio", name="Solo testo in nero").check()
    assert p.evaluate("() => pageState().writing") == "letters"
    p.reload()
    p.wait_for_function("() => document.getElementById('page').complete")
    assert p.get_by_role("radio", name="Braille e testo in nero").is_checked()  # kept only with a build (pageState)


@pytest.mark.slow
def test_build_preview_adjust_and_update(context, app_url):
    p = _open(context, app_url)
    p.get_by_label("Semplice").check()  # the first choice until 5 December 2026: the detailed one comes after
    p.click("#more > summary")
    _small(p)
    p.click("#more > summary")
    p.get_by_role("button", name="Costruisci").focus()
    p.keyboard.press("Enter")
    p.wait_for_function("() => running && document.getElementById('buildStatus').textContent === 'Costruisco…'")
    going = p.evaluate("() => running")
    p.reload()  # F5, or the window closed by mistake: the page follows the same build
    p.wait_for_function("() => document.getElementById('buildProgress').textContent")
    assert p.evaluate("() => running") == going and p.locator("#stopBtn").is_visible() and p.locator("#plateW").input_value() == "120"
    p.get_by_role("button", name="Costruisci").focus()
    p.wait_for_selector("#resultBox:not([hidden])", timeout=180_000)
    assert p.locator("#buildStatus").text_content() == "Fatta."
    assert p.evaluate("() => document.activeElement.id") == "buildBtn"  # the focus did not get lost
    assert p.locator("#buildProgress").text_content() == "" and p.locator("#buildProgress").get_attribute("aria-hidden") == "true"
    assert "/zona?" in p.url  # the page is still this one
    p.wait_for_function("() => document.getElementById('preview').naturalWidth > 300")
    assert p.locator("#preview").is_visible() and p.locator("#wrap").is_hidden()
    p.click("#flip")
    assert p.locator("#wrap").is_visible() and p.locator("#flip").text_content() == "Mostra la tavoletta"
    p.click("#flip")

    # The other window: each layer of the plate, its height and its texture, and "Update".
    q = _adjust(context, p)
    assert q.locator("h1").text_content() == "Regola"
    names = _tabs(q)
    assert names[:5] == ["Italiano", "English", "Mostra le spiegazioni", "Ugello (mm)", "Strato (mm)"]  # the interface's language
    names = names[5:]  # (8 December 2026), then the printer (5 December 2026)
    first_pattern = next(i for i, n in enumerate(names) if n.startswith("Regola motivo e bordo: "))
    fields, patterns = names[:first_pattern], names[first_pattern:names.index("Altro")]
    assert all(", altezza in millimetri" in n or n.endswith((", texture", ", forma")) for n in fields)
    assert len(fields) == 2 * len({n.split(",")[0] for n in fields}) <= 24  # up to 12 layers: forest, fountain, plants and
    # hedges their own since 5 December 2026
    assert all(n.startswith(("Regola motivo e bordo: ", "Misura: ")) for n in patterns)  # at hand, not in "Other"
    after = names[names.index("Altro") + 1:]  # "Update" last, as "Build" on the first page
    assert after[:3] == ["Tutte le regolazioni", "Aggiorna", "Chiudi e torna alla mappa"] and len(names) < 48  # it was 76; 2 more for
    # each layer (the stairs)
    assert not [n for n in names if "3D view" in n]  # nothing in another language
    assert q.locator("#fTextures").is_hidden() and q.locator("#download").is_hidden()
    green = q.get_by_label("verde, texture")
    assert green.locator("option:checked").text_content() == "puntini"
    green.select_option("none")  # a short menu: dots or smooth (5 December 2026)
    first = p.evaluate("() => built")
    before = p.locator("#preview").get_attribute("src")
    q.get_by_role("button", name="Aggiorna").click()
    q.wait_for_function("j => APP.job !== j", arg=first, timeout=180_000)
    q.wait_for_load_state("load")
    p.wait_for_function("j => built !== j", arg=first)
    assert p.evaluate("() => built") == q.evaluate("() => APP.job")  # the page saves the last one
    assert p.locator("#buildStatus").text_content() == "Aggiornata." and p.locator("#preview").get_attribute("src") != before
    assert q.evaluate("() => CLASSES.find(c => c.class === 'open_land').texture") == "none"

    # Something changes on the page: what was built is not what it says any more. Its buttons go away, and one is told why.
    p.get_by_label("Dettagliata").check()
    assert p.locator("#resultBox").is_hidden() and p.locator("#wrap").is_visible()
    assert p.locator("#buildStatus").text_content() == "Hai cambiato qualcosa: premi di nuovo «Costruisci»."


@pytest.mark.slow
def test_save_the_files_says_where(context, app_url):
    p = _open(context, app_url)
    asked = []

    def answer(route):
        asked.append(route.request.post_data_json)
        route.fulfill(json={"folder": "C:\\Mappe\\navile"} if len(asked) == 1 else {"folder": None})

    p.route("**/api/export?**", answer)  # Windows' own window would wait for a person
    p.click("#more > summary")
    _small(p)
    _build(p)
    p.get_by_role("button", name="Salva i file").click()
    p.wait_for_function("() => document.getElementById('buildStatus').textContent === 'Salvata in C:\\\\Mappe\\\\navile.'")
    assert asked[0] == {"job": p.evaluate("() => built")}
    p.get_by_role("button", name="Salva i file").click()
    p.wait_for_function("() => document.getElementById('buildStatus').textContent.startsWith('Non salvata')")


def test_the_simple_plate_keeps_its_small_scale_bar_and_the_page_says_its_version(context, app_url):
    p = _open(context, app_url)
    i18n.set_language("it")  # the page says the version as the program does: no date written here (test_testers has it)
    assert p.locator("#more #version").text_content() == i18n.version_text()
    p.get_by_label("Semplice").check()
    p.click("#more > summary")
    assert p.locator("#scalebar").is_visible() and p.locator("#scalebar").is_checked()  # off before 5 December 2026
    assert p.evaluate("() => buildOptions().details.scale_bar")
    # Saved before then with the simple plate, the bar was off only because the page took it off.
    p.evaluate("() => restoreState({ mode: 'fixed', preset: 'simple', details: { scalebar: false } })")
    assert p.locator("#scalebar").is_checked()
    p.evaluate("() => restoreState({ ...pageState(), details: { scalebar: false } })")  # unticked by hand, now
    assert not p.locator("#scalebar").is_checked()


@pytest.mark.slow
def test_the_other_options_of_the_adjust_window(context, app_url):
    context.add_init_script("""window.drawn = 0; for (const how of ['drawElements', 'drawArrays']) { const real = WebGL2RenderingContext.prototype[how];
        WebGL2RenderingContext.prototype[how] = function (...what) { drawn++; return real.apply(this, what); }; }""")
    p = _open(context, app_url)
    p.get_by_label("Dettagliata").check()
    p.click("#more > summary")
    assert p.locator("#scalebar").is_visible() and p.locator("#scalebar").is_checked()
    _small(p)
    _build(p)
    q = _adjust(context, p)
    # "Manca qualche descrizione quando fai hovering" (1 January 2027): every field and button says what it does. The joining of small
    # pieces has it written under it, always.
    assert q.evaluate("""() => [...document.querySelectorAll('#controls input, #controls select, #controls button, #controls summary')]
        .filter(e => !e.closest('[data-tip], .uilang, #helpBtn, #smallBox, [hidden]')).map(e => e.id)""") == []
    assert q.evaluate("() => [...document.querySelectorAll('[data-tip]')].every(e => $(e.dataset.tip).textContent && !$(e.dataset.tip).textContent.startsWith('tip_'))")
    q.hover("#quickRows select")
    q.wait_for_selector("#tip:not([hidden])")
    assert "passando le dita" in q.locator("#tip").text_content()
    q.keyboard.press("Escape")
    q.wait_for_selector("#tip", state="hidden")
    # Opening the window changes nothing: it used to round to 0.1, 1.45 to 1.5 and 1.65 to 1.7.
    toml = q.evaluate("() => toml()")
    assert "base_mm = 1.8" in toml and "height_mm = 1.2" in toml
    # The 3D view shows everything the plate has: the maze cut into the buildings, the compass rose and the domes of a forest had no place.
    placed = q.evaluate("() => { const v = viewState(); return MODEL.layers.map(l => [l.class, l.role, placeOf(l, v), v.base + (v.heights[l.on] ?? l.height_mm)]); }")
    assert {"groove", "domes"} <= {role for _, role, *_ in placed}
    for name, role, (z, thick), top in placed:
        assert z >= 0 and thick > 0 and (role != "groove" or z == top), name
    # A number out of its limits became the nearest one without a word: it is said, and "Update" goes back to it.
    height, said = q.get_by_label("edificio, altezza in millimetri"), "edificio, altezza in millimetri: scrivi un numero da -2 a 6."
    window, update = q.viewport_size, q.locator("#appRebuild")
    q.set_viewport_size({"width": 1400, "height": 1300})  # taller than the fields: the message that comes must not move the button
    where = update.bounding_box()["y"]
    height.fill("99")
    height.press("Tab")
    assert q.locator("#appStatus").text_content() == said and update.bounding_box()["y"] == where > 1100
    q.set_viewport_size(window)
    for wrong in ("99", ""):
        height.fill(wrong)
        height.press("Tab")
        assert q.locator("#appStatus").text_content() == said and q.evaluate("() => toml()") == toml
        q.click("#appRebuild")
        assert height.evaluate("e => e === document.activeElement") and height.get_attribute("aria-invalid") == "true"
        assert height.input_value() == wrong and q.locator("#appStatus").text_content() == said and not q.evaluate("() => running")
        assert _in_view(q, "#appStatus")  # it was under the buttons, below the end of the screen
        assert q.locator("#appStatus.alert").is_visible()  # marked in red, as on the first page
    height.fill("1.65")
    q.keyboard.press("Tab")
    assert "height_mm = 1.65" in q.evaluate("() => toml()") and q.locator("#appStatus:not(.alert)").text_content() == ""
    # The 3D view is drawn again when something changes, not sixty times a second: that took the processor from "Update".
    still = "() => new Promise(done => { const before = drawn; setTimeout(() => done(drawn === before), 300); })"
    q.wait_for_function(still)
    for field, change in ((height, "1.7"), (height, "1.65"), (q.locator("#view canvas"), None)):
        before = q.evaluate("() => drawn")
        if change:
            field.fill(change)
        field.press("Tab" if change else "ArrowLeft")
        q.wait_for_function("n => drawn > n", arg=before)
        q.wait_for_function(still)
    # Something changed while the plate is made again: it stays as typed, not lost with the page.
    job = {"state": "running", "lines": ["Passo 5 di 8: costruisco la tavoletta in 3D…"]}
    q.route("**/api/rebuild?**", lambda r: r.fulfill(json={"job": "x"}))
    q.route("**/api/job?id=x**", lambda r: r.fulfill(json=job))
    q.click("#appRebuild")
    q.wait_for_function("t => document.getElementById('appProgress').textContent === t", arg=job["lines"][0])
    assert _in_view(q, "#appStatus") and _in_view(q, "#appProgress")
    height.fill("1.6")
    height.press("Tab")
    job.update(state="done", page="/")
    q.wait_for_function("() => document.getElementById('appStatus').textContent === 'Hai cambiato qualcosa: premi di nuovo «Aggiorna».'")
    assert height.input_value() == "1.6" and q.locator("#appProgress").text_content() == ""
    q.unroute("**/api/rebuild?**")
    height.fill("1.65")
    height.press("Tab")
    barrier = q.get_by_label("muro, altezza in millimetri")
    if barrier.count():
        assert barrier.input_value() == "1.2"
    q.click("#other > summary")
    assert q.get_by_role("region", name="Altro").is_visible() and _in_view(q, "#appRebuild")
    height.focus()
    assert not _covered(q, "#appSave")
    # "Join to…": one layer joined to another, for the next Update.
    a, b = q.evaluate("() => CLASSES.filter(c => c.on_model).slice(0, 2).map(c => [c.class, c.label])")
    q.select_option(f"#jn-{a[0]}", b[0])
    assert f'same_as = "{b[0]}"' in q.evaluate("() => toml()")
    assert f"{a[1]} unito a: {b[1]}" in q.locator("#rebuild").text_content()
    # The two switches are short; the explanation opens with the pointer on them and closes with Esc.
    assert q.locator("#tip").is_hidden() and q.locator("button.help").count() == 0
    q.hover("label[data-tip=tipTextures]")
    q.wait_for_selector("#tip:not([hidden])")
    assert q.locator("#tip").text_content() == q.locator("#tipTextures").text_content()
    assert q.locator("#fTextures").get_attribute("aria-describedby") == "tipTextures"
    q.keyboard.press("Escape")
    q.wait_for_selector("#tip", state="hidden")
    q.click("#helpBtn")  # or written under each
    assert q.locator("#tipTextures").is_visible() and q.locator("#printerTip").is_visible()
    with q.expect_response("**/api/ui_help**"):
        q.click("#helpBtn")
    assert q.locator("#tipTextures").is_hidden()
    # A pattern changed number by number, and a raised border, for the next Update.
    c = q.evaluate("() => CLASSES.find(c => c.role === 'terrain' && c.texture_def && c.on_model && "
                   "!state.classes[c.class].same_as).class")
    assert q.locator(f"#quick #px-{c}").count() == 1  # at hand, not in "Other"
    q.click(f"#px-{c} > summary")
    assert q.locator(f"#px-{c} > [role=group]").get_attribute("aria-labelledby") == f"ps-{c}" and "Regola motivo e bordo" in q.locator(f"#ps-{c}").text_content()

    def put(field, value):
        q.fill(f"#{field}-{c}", value)
        q.press(f"#{field}-{c}", "Tab")

    put("pitch_mm", "5")
    put("bd", "1.2")
    block = q.evaluate("() => toml()").split(f"[class.{c}]")[1].split("[class.")[0]
    assert "pitch_mm = 5" in block and "border_mm = 1.2" in block and "texture = {" in block
    put("size_mm", "9")  # larger than the distance: said at once, and not built
    assert q.locator(f"#pw-{c}").text_content()
    q.click("#appRebuild")
    assert "deve essere più grande" in q.locator("#appStatus").text_content() and q.evaluate("() => document.activeElement.id") == f"size_mm-{c}"
    put("size_mm", "1")
    first = q.url
    q.click("#appRebuild")  # the changed pattern and border do build
    q.wait_for_function("u => location.href !== u", arg=first, timeout=180_000)
    q.wait_for_load_state("load")
    assert q.evaluate(f"() => CLASSES.find(c => c.class === '{c}').border_mm") == 1.2
    q.wait_for_function("() => document.getElementById('appStatus').textContent.includes('pagina della mappa')")
    assert q.evaluate("() => document.activeElement.id") == "appRebuild"  # not back at the top of the page
    with q.expect_event("close"):  # back to the map's page, which has updated itself; a window that closes under Playwright's own click is an error to it
        q.evaluate("() => setTimeout(() => document.getElementById('appClose').click())")
    p = _open(context, app_url)
    assert p.evaluate("() => document.getElementById('plateW').value") == "120"  # the map remembers
    assert p.evaluate("() => preset()") == "detailed"  # which plate too
    # The simple plate of the same map: its own settings, not those of the detailed one.
    p.get_by_label("Semplice").check()
    _build(p)
    q = _adjust(context, p)
    simple = {c["class"]: c for c in q.evaluate("() => CLASSES")}
    assert simple["barrier"]["same_as"] == "forbidden" and simple["building"]["height_mm"] == 1.2  # not the 1.65 of the other
    assert all(c["border_mm"] != 1.2 for c in simple.values())


def test_a_narrow_window_has_the_fields_first_and_a_map_to_see(browser, app_url):
    context = browser.new_context(viewport={"width": 640, "height": 700})
    p = context.new_page()
    errors = []
    p.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    p.goto(app_url)
    p.wait_for_function("() => document.getElementById('page').complete")
    p.wait_for_function("() => document.getElementById('page').clientWidth > 500")
    top = [p.locator(i).bounding_box()["y"] for i in ("h1", "#buildBtn", "#page")]
    assert top == sorted(top) and not errors
    assert not p.evaluate("() => document.documentElement.scrollWidth > innerWidth")
    context.close()


@pytest.mark.parametrize("size", [(683, 384), (420, 800)])  # a small laptop with the page at 200 %, a phone
def test_what_is_wrong_can_be_read_in_a_small_window(browser, app_url, size):
    """There the bubble with the explanation has no room beside the fields: it opened over the message under them."""
    context = browser.new_context(viewport={"width": size[0], "height": size[1]})
    p = _open(context, app_url)
    p.click("#more > summary")
    p.fill("#plateW", "20")
    p.press("#plateW", "Tab")  # on its height: the message makes the bar taller, that covered the field one is in
    p.wait_for_timeout(600)
    for on, press in (("plateH", None), ("plateW", "Costruisci")):  # then "Build" goes back to the width: the page scrolls, the bubble with it
        if press:
            p.get_by_role("button", name=press).click()
        p.wait_for_function("id => document.activeElement.id === id && !tip.hidden && tip.textContent.includes('scritte comprese')", arg=on)
        p.wait_for_timeout(100)
        assert p.locator("#buildStatus").text_content() == "Larghezza della tavoletta: scrivi un numero da 50 a 1000."
        assert all(_in_view(p, x) for x in (f"#{on}", "#tip", "#buildStatus", "#buildBtn"))
        rows = sorted((b["y"], b["y"] + b["height"]) for b in (p.locator(x).bounding_box() for x in (f"#{on}", "#tip", "#buildSection")))
        assert all(end <= start + 1 for (_, end), (start, _) in pairwise(rows))  # one under the other
    p.evaluate("() => more($('plateSize'), 'Una riga di prova. '.repeat(80))")  # longer than its room: the rest is read with the wheel
    box = p.locator("#tip").bounding_box()
    p.mouse.move(box["x"] + 20, box["y"] + box["height"] / 2)
    p.mouse.wheel(0, 60)
    p.wait_for_timeout(300)
    assert p.evaluate("() => tip.scrollTop") > 0
    context.close()


@pytest.mark.slow
def test_text_can_be_read_in_dark_mode(browser, app_url):
    context = browser.new_context(color_scheme="dark", viewport={"width": 1400, "height": 900})
    p = _open(context, app_url)
    p.click("#more > summary")
    _small(p)
    _build(p)
    q = _adjust(context, p)
    assert q.locator("a:visible").count() == 0  # the link that was dark blue on black is gone
    context.close()


def _ui_lang(app_url, code):
    """Back to an interface language, whatever a test did: the server remembers it for the whole app."""
    url = urlparse(app_url)
    req = Request(f"{url.scheme}://{url.netloc}/api/ui_lang?{url.query}", data=json.dumps({"lang": code}).encode(),
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=30) as r:
        r.read()


def test_the_interface_language_changes_every_page_never_the_plate(context, app_url):
    """ "a toggle for switching italiano to english of all the interface"; "Only the interface" (8 December 2026)."""
    p = _open(context, app_url)
    try:
        p.click("#more > summary")
        p.fill("#plateName", "Prova lingua")  # typed, not built yet: it stays
        assert p.locator("#lang").input_value() == "it"
        w = _all_settings(context, p)
        w.fill("#search", "joint_mm")
        gap = w.locator("[data-key='pieces.joint_mm'] input")
        gap.fill("6,5")  # not saved yet: it stays
        gap.press("Tab")
        switch = p.get_by_role("group", name="Lingua dell'interfaccia")
        assert switch.get_by_role("button", name="Italiano").get_attribute("aria-pressed") == "true"
        english = switch.get_by_role("button", name="English")
        assert english.get_attribute("aria-pressed") == "false" and english.get_attribute("lang") == "en"
        english.focus()
        with p.expect_navigation(), w.expect_navigation():  # every open page follows
            p.keyboard.press("Enter")
        p.wait_for_function("() => document.getElementById('page').complete")
        w.wait_for_load_state("load")
        assert p.locator("h1").text_content() == "Tactile map" == p.title()
        assert p.evaluate("() => document.documentElement.lang") == "en"
        assert p.evaluate("() => [document.activeElement.textContent, document.activeElement.getAttribute('aria-pressed')]") == [
            "English", "true"]  # the focus is back where it was, on the language now in use
        assert p.locator("#plateName").input_value() == "Prova lingua" and p.locator("#more").get_attribute("open") is not None
        assert p.locator("#lang").input_value() == "it" and p.evaluate("() => buildOptions().lang") == "it"  # the plate's: Italian
        assert w.locator("h1").text_content() == "All settings" == w.title()
        assert gap.input_value() == "6.5" and w.locator("#pending").text_content() == "To save: 1."
        assert w.locator("#search").input_value() == "joint_mm" and gap.is_visible()
        if Axe:
            for page in (p, w):
                found = Axe().run(page).response["violations"]
                assert not found, [(v["id"], v["nodes"][0]["target"]) for v in found]

        with p.expect_navigation(), w.expect_navigation():  # from the window, back to Italian
            w.get_by_role("button", name="Italiano").click()
        p.wait_for_function("() => document.getElementById('page').complete")
        w.wait_for_load_state("load")
        assert p.locator("h1").text_content() == "Mappa tattile" and w.locator("h1").text_content() == "Tutte le regolazioni"
        assert gap.input_value() == "6,5" and p.locator("#plateName").input_value() == "Prova lingua"
    finally:
        _ui_lang(app_url, "it")


@pytest.mark.slow
def test_adjust_speaks_the_interface_language_the_plate_keeps_its_own(context, app_url):
    p = _open(context, app_url)
    try:
        p.get_by_label("Dettagliata").check()
        p.click("#more > summary")
        _small(p)
        _build(p)
        q = _adjust(context, p)
        layers = "() => [...document.querySelectorAll('#quickRows > span:not(.head)')].map(s => s.textContent)"
        italian = q.evaluate(layers)
        assert "strada" in italian  # not the building: a test before this one may have joined it to the street
        with q.expect_navigation(), p.expect_navigation():
            q.get_by_role("button", name="English").click()
        q.wait_for_load_state("load")
        p.wait_for_function("() => document.getElementById('page').complete")
        assert q.locator("h1").text_content() == "Adjust" and q.evaluate("() => document.documentElement.lang") == "en"
        english = q.evaluate(layers)  # the layers by their names in English, the plate's legend still Italian
        assert "street" in english and len(english) == len(italian) and not set(english) & {"edificio", "strada"}
        assert q.get_by_label("street, height in millimetres").is_visible()
        assert p.evaluate("() => built") == q.evaluate("() => APP.job") and p.locator("#resultBox").is_visible()
        assert p.locator("#lang").input_value() == "it"
        if Axe:
            found = Axe().run(q).response["violations"]
            assert not found, [(v["id"], v["nodes"][0]["target"]) for v in found]
        p.get_by_role("button", name="Build").click()  # a build now: its progress in English, the plate in Italian
        p.wait_for_function(r"() => /^Step \d/.test(document.getElementById('buildProgress').textContent)", timeout=60_000)
        p.wait_for_selector("#resultBox:not([hidden])", timeout=180_000)
        assert p.evaluate("() => buildOptions().lang") == "it"
    finally:
        _ui_lang(app_url, "it")


def _all_settings(context, p):
    with context.expect_page() as other:
        p.get_by_role("button", name="Tutte le regolazioni").click()
    w = other.value
    w.wait_for_load_state("load")
    return w


def test_every_setting_in_a_window_of_its_own(context, app_url):
    p = _open(context, app_url)  # "dall'interfaccia sarebbe top aprire una finestra con tutti tutti i settings" (7 December 2026)
    p.get_by_label("Dettagliata").check()  # the map may remember the other plate
    p.click("#more > summary")
    w = _all_settings(context, p)
    assert w.locator("h1").text_content() == "Tutte le regolazioni" == w.title()
    assert w.locator("#sub").text_content().endswith("tavoletta dettagliata")
    names = _tabs(w)  # the groups closed: a few stops
    assert names[:7] == ["Italiano", "English", "Mostra le spiegazioni", "Base", "Avanzate", "Cerca", "Solo quelle cambiate"]
    assert names[-3:] == ["Salva per questa mappa", "Salva come file", "Chiudi"]
    groups = names[7:-3]
    assert groups[0].startswith("Tavoletta: base, titolo, file (") and groups[1] == "Pezzi e incastri (5)"

    # "Uno switch che permette di passare da basic a advanced ... come negli slicer" (14 December 2026).
    shown = "() => ENTRIES.filter(e => !e.row.hidden).length"
    basic = w.evaluate(shown)
    w.get_by_role("button", name="Avanzate").click()
    assert w.evaluate(shown) == w.evaluate("() => ENTRIES.length") > 2.5 * basic
    assert w.get_by_role("button", name="Pezzi e incastri (8)").is_visible() and w.locator("#status").text_content()
    w.wait_for_timeout(200)
    w.reload()  # the app remembers it
    assert w.locator("#advanced").get_attribute("aria-pressed") == "true"
    w.get_by_role("button", name="Base", exact=True).click()
    assert w.evaluate(shown) == basic

    w.fill("#search", "linguett")  # a word: only the settings that say it, their groups open
    shown = w.evaluate("() => ENTRIES.filter(e => !e.row.hidden).map(e => e.key)")
    assert "pieces.joint" in shown and "pieces.joint_mm" in shown
    w.wait_for_function("() => document.getElementById('found').textContent.startsWith('Trovate: ')")
    gap = w.get_by_label("Lunghezza delle linguette", exact=True)
    assert gap.is_visible() and gap.input_value() == "6"
    assert "mm" in w.locator("[data-key='pieces.joint_mm']").inner_text()
    where = w.locator("#send").bounding_box()
    gap.fill("6,5")  # typed with a comma: 6.5
    gap.press("Tab")
    assert abs(w.locator("#send").bounding_box()["y"] - where["y"]) < 2  # "To save: 1" does not move the button clicked
    assert w.evaluate("() => ENTRIES.find(e => e.key === 'pieces.joint_mm').now") == 6.5
    describe = "id => document.getElementById(id).getAttribute('aria-describedby').split(' ').map(x => document.getElementById(x).textContent).join(' ')"
    said = w.evaluate(f"() => ({describe})('{gap.get_attribute('id')}')")
    assert "entra nel pezzo vicino" in said and "Di partenza: 6 mm" in said  # a screen reader reads what the bubble says
    assert "Pezzi e incastri" in w.locator("#groups").inner_text() and "cambiate: 1)" in w.locator("#groups").inner_text()
    assert w.locator("#pending").text_content() == "Da salvare: 1."
    w.fill("#search", "")
    w.check("#onlyChanged")  # only what is changed: here, and by the slow tests before this one (page 2 saved them)
    shown = w.evaluate("() => ENTRIES.filter(e => !e.row.hidden).map(e => e.key)")
    assert shown == w.evaluate("() => ENTRIES.filter(isChanged).map(e => e.key)") and "pieces.joint_mm" in shown
    w.get_by_role("button", name="Ripristina: Lunghezza delle linguette, 6 mm").click()  # the visible words first (axe)
    assert gap.input_value() == "6" and w.evaluate("() => document.activeElement.id") == gap.get_attribute("id")
    assert w.locator("#pending").text_content() == ""
    gap.fill("boh")  # not a number: said, and not used
    gap.press("Enter")
    assert gap.get_attribute("aria-invalid") == "true"
    assert w.locator(".setting .warn:not(:empty)").inner_text() == "Scrivi un numero, per esempio 6."  # its starting value
    status, send = w.locator("#status"), w.locator("#send").bounding_box()  # and over the buttons, that stay where they are
    assert status.text_content() == "Lunghezza delle linguette. Scrivi un numero, per esempio 6." and status.get_attribute("class") == "alert"
    assert status.bounding_box()["y"] < send["y"] and abs(send["y"] - where["y"]) < 2
    assert w.evaluate("() => ENTRIES.find(e => e.key === 'pieces.joint_mm').now") == 6
    # A number, but one that the program does not take: said at its field, that gets the focus, whatever is searched for.
    gap.fill("2")
    gap.press("Tab")
    assert not status.text_content() and not status.get_attribute("class")
    w.fill("#search", "scritte")
    assert gap.is_hidden()
    w.get_by_role("button", name="Salva per questa mappa").click()
    w.wait_for_function("id => document.activeElement.id === id", arg=gap.get_attribute("id"))
    assert status.text_content() == "Prima correggi: Lunghezza delle linguette." and status.get_attribute("class") == "alert"
    assert gap.get_attribute("aria-invalid") == "true"
    assert w.evaluate(f"() => ({describe})('{gap.get_attribute('id')}')").startswith("Questo valore non va bene: pieces.joint_mm")
    gap.fill("6")
    gap.press("Enter")
    assert gap.get_attribute("aria-invalid") is None and not w.locator(".setting .warn:not(:empty)").count() and not status.text_content()
    w.uncheck("#onlyChanged")
    language = w.locator("[data-key='output.language'] select, [data-key='output.language'] input").first  # page 1 chooses it: shown, not changed here
    assert language.is_disabled() and "Si sceglie nella pagina della mappa" in w.evaluate(f"() => ({describe})('{language.get_attribute('id')}')")
    w.fill("#search", "")
    for g in ("Tavoletta: base, titolo, file", "Pezzi e incastri"):
        w.get_by_role("button", name=g).click()
    w.focus("#onlyChanged")
    assert not _covered(w, "footer")  # the bar at the bottom hid one field in four from whoever goes on with the Tab key
    for g in ("Tavoletta: base, titolo, file", "Pezzi e incastri"):
        w.get_by_role("button", name=g).click()
    if Axe:
        w.get_by_role("button", name="Avanzate").click()
        w.evaluate("() => GROUPS.forEach(g => show(g, true))")  # every field
        found = Axe().run(w).response["violations"]
        assert not found, [(v["id"], v["nodes"][0]["target"]) for v in found]
        w.get_by_role("button", name="Base", exact=True).click()


def test_what_a_setting_does_is_said_only_on_it(context, app_url):
    """ "Dovrebbero comparire solo quando si fa hoovering sopra la voce, così le finestre non sono sovraffollate di scritte,
    come negli slicer" (14 December 2026): in both windows, with the keyboard too."""
    p = _open(context, app_url)
    p.click("#more > summary")
    p.fill("#plateW", "300")
    assert p.locator("#tip").is_hidden() and "esce in pezzi che ci stanno" not in p.locator("main").inner_text()
    assert p.locator("#piecesInfo").text_content() == "In 2 pezzi"
    p.locator("#bedSize").hover()
    p.wait_for_selector("#tip:not([hidden])")
    assert "esce in pezzi che ci stanno" in p.locator("#tip").inner_text() and "esce in 2 pezzi uno accanto all'altro" in p.locator("#tip").inner_text()
    p.keyboard.press("Escape")
    p.wait_for_selector("#tip", state="hidden")
    p.locator("#more > summary").focus()
    met = []
    while "allSettings" not in met:  # down with the Tab key: the bubble of each, also where the panel scrolls to it (it closed it for good)
        p.keyboard.press("Tab")
        met.append(p.evaluate("() => document.activeElement.id"))
        p.wait_for_function("""() => { const on = document.activeElement.closest('[data-tip]');
            return !on || !tip.hidden && tip.querySelector('p').textContent.startsWith(tips.get(on).firstElementChild.textContent); }""")
    assert "plateW" in met
    p.keyboard.press("Escape")
    p.locator("#plateName").focus()  # the keyboard: the same, though the panel scrolls under a pointer that is still
    p.wait_for_selector("#tip:not([hidden])")
    p.wait_for_timeout(500)
    assert "Il titolo in Braille" in p.locator("#tip").inner_text()
    tops = "[tipOn, tip].map(e => Math.round(e.getBoundingClientRect().top)).join()"
    field, said = map(int, p.evaluate(tops).split(","))
    p.evaluate("() => document.querySelector('main').scrollBy(0, 40)")
    p.wait_for_function(f"() => {tops} === '{field - 40},{said - 40}'")  # it goes with its field
    assert not p.evaluate("() => [...document.querySelectorAll('[data-tip]')].filter(e => !tips.get(e).textContent.trim() || tips.get(e).textContent.includes('tip_'))").__len__()

    w = _all_settings(context, p)
    w.get_by_role("button", name="Pezzi e incastri").click()
    row = w.locator("[data-key='pieces.joint']")
    assert "Incastro tra i pezzi" in row.inner_text() and w.locator("#tip").is_hidden()  # a short title beside its name
    row.hover()
    w.wait_for_selector("#tip:not([hidden])")
    assert "Coda di rondine" in w.locator("#tip").inner_text() and "pieces.joint" in w.locator("#tip").inner_text()
    w.mouse.move(2, 2)
    w.wait_for_selector("#tip", state="hidden")
    row.hover()
    w.get_by_role("button", name="Cono e QR code").click()
    row.locator("select").focus()
    for _ in range(14):  # down with the Tab key, the pointer still on the page: always what has the focus
        w.keyboard.press("Tab")
        w.wait_for_timeout(450)
        now = w.evaluate("() => { const r = document.activeElement.closest('.setting'); return r && r.dataset.key; }")
        if now:
            assert now in w.locator("#tip:not([hidden])").inner_text(), now
    w.keyboard.press("Escape")
    w.fill("#search", "size_scale")  # "non si capisce quali sono le alternative": automatic, or a number of one's own
    scale = w.locator("[data-key='recognition.size_scale']")
    assert scale.locator("option").all_text_contents() == ["Automatico", "Scelgo io"] and scale.locator(".num").is_hidden()
    scale.locator("select").select_option("own")
    scale.locator(".num").fill("1,5")
    scale.locator(".num").press("Enter")
    assert w.evaluate("() => ENTRIES.find(e => e.key === 'recognition.size_scale').now") == 1.5


@pytest.mark.slow
def test_every_texture_for_every_area_and_every_shape_for_every_object(context, app_url):
    """ "Permetterei di selezionare tutte le possibili texture per un singolo oggetto (albero/fontana/statua) e per le aree
    (strada/palazzo/portici)"; "un punto stondato (che si distingue ad esempio da un punto non stondato che è un cilindro, non
    una cupola)" (14 December 2026)."""
    p = _open(context, app_url)
    p.evaluate("() => { const m = APP.maps.find(x => x.name.includes('Navile')); location.href = `/zona?map=${encodeURIComponent(m.id)}&t=${APP.token}`; }")
    p.wait_for_function("() => typeof APP !== 'undefined' && APP.map.includes('Navile') && document.getElementById('page').complete")
    p.get_by_label("Dettagliata").check()
    p.click("#more > summary")
    _small(p)
    _build(p)
    q = _adjust(context, p)
    library = q.evaluate("() => MODEL.texture_library.map(t => t.name)")
    for key in ("paved", "building", "canopy", "open_land"):
        assert set(q.evaluate(f"() => [...document.querySelectorAll('#tx-{key} option')].map(o => o.value)")) == {"none", *library}
    assert q.locator("#tx-building optgroup").first.get_attribute("label") == "Consigliate"
    assert not any("_" in t for t in q.locator("#tx-paved option").all_text_contents())  # in words
    tree = q.get_by_label("albero, forma")
    assert tree.locator("option:checked").text_content() == "punto stondato (cupola)"
    assert tree.locator("option").all_text_contents() == ["punto stondato (cupola)", "punto piatto (cilindro)", "anello", "croce", "pentagono",
                                                          "quadrato", "triangolo", "come disegnato sulla mappa"]
    assert 'shape = "dot"\nfeel = ""\nprofile = "dome"\nsize_mm = 2.5' in q.evaluate("() => toml()")
    tree.select_option("dot")
    assert 'profile = "flat"\nsize_mm = 2.5' in q.evaluate("() => toml()").split("[class.tree]")[1]
    tree.select_option("square")  # as wide as a finger needs to know it
    assert 'shape = "square"\nfeel = ""\nprofile = "flat"\nsize_mm = 5' in q.evaluate("() => toml()")
    q.get_by_label("strada, texture").select_option("hatching")  # the street, flat, can have one too
    q.get_by_label("muro, forma").select_option("beads")
    assert "strada texture: righe oblique" in q.locator("#rebuild").text_content() and "albero forma: quadrato" in q.locator("#rebuild").text_content()
    first = q.evaluate("() => APP.job")
    q.get_by_role("button", name="Aggiorna").click()
    q.wait_for_function("j => APP.job !== j", arg=first, timeout=180_000)
    q.wait_for_load_state("load")
    assert q.evaluate("() => [state.classes.tree.form, state.classes.tree.size, state.classes.barrier.form]") == ["square", 5, "beads"]
    assert any(t["on"] == "paved" for t in q.evaluate("() => TEXTURES.map(t => ({ on: t.on }))"))
    q.get_by_label("albero, forma").select_option("dome")  # and back
    assert "size_mm = 5" in q.evaluate("() => toml()").split("[class.tree]")[1]
    job = q.evaluate("() => APP.job")
    q.evaluate(f"() => api('/api/settings', {{ job: '{job}', changes: {{}}, reset: ['class.tree.shape'], save: true }}).catch(() => 0)")


@pytest.mark.slow
def test_all_settings_build_again_and_adjust_keeps_them(context, app_url):
    p = _open(context, app_url)
    p.click("#more > summary")
    _small(p)
    _build(p)
    q = _adjust(context, p)
    w = _all_settings(context, q)  # from page 2, for the plate built
    assert w.get_by_role("button", name="Ricostruisci").is_visible()
    w.fill("#search", "linguette")
    tabs = w.get_by_label("Linguette per ogni lato", exact=True)
    tabs.fill("3")
    first = p.evaluate("() => built")
    # Something changed while the plate is made again: it stays as typed, not lost with the page.
    job = {"state": "running", "lines": ["Passo 5 di 8: costruisco la tavoletta in 3D…"]}
    w.route("**/api/settings?**", lambda r: r.fulfill(json={"job": "x"}))
    w.route("**/api/job?id=x**", lambda r: r.fulfill(json=job))
    w.get_by_role("button", name="Ricostruisci").click()
    w.wait_for_function("t => document.getElementById('progress').textContent === t", arg=job["lines"][0])
    tabs.fill("2")
    tabs.press("Tab")
    job.update(state="done")
    w.wait_for_function("() => document.getElementById('status').textContent === 'Hai cambiato qualcosa: premi di nuovo «Ricostruisci».'")
    assert tabs.input_value() == "2" and w.locator("#pending").text_content() == "Da salvare: 1."
    w.unroute("**/api/settings?**")
    w.get_by_role("button", name="Ricostruisci").click()
    w.wait_for_function("j => DATA.job !== j || document.getElementById('status').textContent.startsWith('Non')",
                        arg=first, timeout=180_000)
    assert w.evaluate("() => DATA.job") != first, w.locator("#status").text_content()
    w.wait_for_function("() => document.getElementById('status').textContent.startsWith('Fatto')")
    assert w.locator("#search").input_value() == "linguette" and w.evaluate("() => document.activeElement.id") == "send"  # the window as it was
    q.wait_for_function("j => APP.job !== j", arg=first, timeout=60_000)  # page 2 shows the new plate
    q.wait_for_load_state("load")
    p.wait_for_function("j => built !== j", arg=first)  # page 1 too
    assert p.evaluate("() => built") == q.evaluate("() => APP.job") == w.evaluate("() => DATA.job")
    assert w.get_by_label("Linguette per ogni lato", exact=True).input_value() == "2"
    # "Update" in page 2 does not take it away.
    second = q.evaluate("() => APP.job")
    q.get_by_role("button", name="Aggiorna").click()
    q.wait_for_function("j => APP.job !== j", arg=second, timeout=180_000)
    q.wait_for_load_state("load")
    new = q.evaluate("() => APP.job")
    q.get_by_role("button", name="Tutte le regolazioni").click()  # the same window, now for the new plate
    w.wait_for_url(lambda u: new in u)
    w.wait_for_load_state("load")
    assert w.evaluate("() => ENTRIES.find(e => e.key === 'pieces.joints_per_cut').value") == 2


def test_a_map_already_tactile_is_one_tick(context, app_url):
    """"facciamo mettere una spunta per dire che le mappe sono tattili" (30 December 2026): the whole sheet, nothing added."""
    p = _open(context, app_url)
    assert p.get_by_label("Mappa già tattile").count() == 1
    p.wait_for_function("() => ahead.strips")  # the program has said the strips of the plate
    before = p.evaluate("() => JSON.stringify(buildOptions())")
    p.check("#tactile")
    assert p.locator("#presetBox").is_hidden() and p.locator("#slopesBox").is_hidden() and p.locator("#tscaleBox").is_hidden()
    o = p.evaluate("() => buildOptions()")
    w, h = p.evaluate("() => [PAGE.width_mm, PAGE.height_mm]")
    assert o["tactile"] and o["mode"] == "rect" and o["crop"][:2] == [0, 0] and o["crop"][2:] == pytest.approx([w, h], abs=0.11)
    assert "scale" not in o and "width" not in o and not any(o["details"][k] for k in ("title", "north", "scale_bar", "point"))
    assert p.evaluate("() => problem()") is None
    # "sarebbe meglio avere non nascosti il tuning su altezze e larghezze linee": in view, under the tick
    for label, key, setting, start, new, least in (("Altezza del rilievo", "black_height", "height_mm", 0.6, "0,9", "0,12"),
                                                   ("Linee larghe almeno", "black_width", "min_width_mm", 0.8, "1,2", "0,4")):
        field = p.get_by_label(label)
        assert field.is_visible() and field.bounding_box()["width"] < 100 and o[key] == start and setting not in p.evaluate("() => command()")
        field.fill("0")
        assert p.evaluate("() => problem()")[1] == f"{label}: scrivi un numero da {least} a 5."
        field.fill(new)
        assert p.evaluate("() => problem()") is None and p.evaluate("() => buildOptions()")[key] == float(new.replace(",", "."))
        assert f"--set class.drawing.{setting}={new.replace(',', '.')}" in p.evaluate("() => command()")
    p.evaluate("() => restoreState({...pageState(), blackHeight: 1.2})")  # a map remembers them; a number, from page 2
    assert p.locator("#blackHeight").input_value() == "1,2" and p.locator("#blackWidth").input_value() == "1,2"
    p.click("#more > summary")
    p.click("input[name=mode][value=fixed]")  # a plate of a size: as large as on the sheet, no scale asked
    o = p.evaluate("() => buildOptions()")
    assert "scale" not in o and o["crop"][2] - o["crop"][0] == pytest.approx(o["plate"][0], abs=0.01)
    p.uncheck("#tactile")
    assert p.locator("#blackBox").is_hidden() and p.locator("#presetBox").is_visible()
    p.wait_for_function("was => JSON.stringify(buildOptions()) === was", arg=before)  # once the program has said the strips again


def test_a_plate_larger_than_the_sheet_is_seen_whole_and_moved(context, app_url):
    """1 January 2027: it was refused, and what stood out above the sheet could not be seen."""
    p = _open(context, app_url)
    p.click("#more > summary")
    p.fill("#plateW", "230")
    p.fill("#plateH", "240")
    p.evaluate("() => { $('tscale').value = 10000; update(); }")  # 575 mm of a sheet 420 mm wide
    p.wait_for_function("() => ahead.key === plateKey()")
    assert p.evaluate("() => problem()") is None
    x0, _, x1, _ = p.evaluate("() => window_()")
    assert x0 < 0 and x1 > p.evaluate("() => PAGE.width_mm")
    assert p.evaluate("""() => { const s = $("stage"), r = svg.querySelector("rect.shape").getBoundingClientRect(), b = s.getBoundingClientRect();
        return r.left + s.scrollLeft >= b.left && r.top + s.scrollTop >= b.top; }""")  # nothing of it where no scroll bar gets
    assert p.locator("#windowTitle").text_content() == "Sposta la tavoletta (mm)"
    p.locator("#cx0").fill("-60")
    p.locator("#cx0").press("Enter")
    assert p.evaluate("() => window_()[0]") == pytest.approx(-60, abs=0.1) and p.evaluate("() => problem()") is None
