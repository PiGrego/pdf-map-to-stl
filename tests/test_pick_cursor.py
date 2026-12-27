"""pick.html: after a click on the map says where the cone goes, the cursor (keyboard
focus) is in its coordinates field, so what the operator types next is kept.

Before the fix the focus went to the page right after the click and the typing was lost
(report of 27 November 2026, A-2). These tests drive a real browser with Playwright; they
are skipped where Playwright or its Chromium is not installed.
"""

import re

import pytest
from sample_map import NAVILE

from pdf_map_to_stl.pick import write_picker

sync_api = pytest.importorskip("playwright.sync_api")

FOCUS = "() => document.activeElement && document.activeElement.id"


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    html = tmp_path_factory.mktemp("pick") / "pick.html"
    write_picker(NAVILE, html)
    with sync_api.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except sync_api.Error as e:  # Playwright installed without its browser
            pytest.skip(f"no Chromium for Playwright: {e}")
        p = browser.new_page(viewport={"width": 1400, "height": 900})
        p.goto(html.as_uri())
        p.wait_for_load_state("load")
        p.wait_for_function("() => document.getElementById('page').complete")
        yield p
        browser.close()


def _click_map(p, x_mm: float, y_mm: float) -> None:
    """A real mouse click (press and release) on the page picture, scrolled into view."""
    px_per_mm = p.locator("#page").bounding_box()["width"] / p.evaluate("() => PAGE.width_mm")
    p.locator("#page").click(position={"x": x_mm * px_per_mm, "y": y_mm * px_per_mm})


def _reset(p) -> None:
    p.reload()
    p.wait_for_function("() => document.getElementById('page').complete")
    p.click("#more > summary")  # position points are under "More options"


@pytest.mark.slow
def test_after_a_click_on_the_map_the_cursor_is_in_the_coordinates_field(page):
    _reset(page)
    page.get_by_label("Dove scelgo io").check()
    assert page.locator("#howto").text_content() == "Clicca sulla mappa dove va il cono."
    _click_map(page, 80, 200)
    assert page.evaluate(FOCUS) == "geoText"
    assert page.locator("#cmd").text_content().endswith("--geo 80.0,200.0")  # no coordinates typed: the build works them out
    assert page.locator("#geoText").get_attribute("placeholder").startswith("44.5")  # as the page does
    page.keyboard.type("44.515, 11.34")
    assert re.search(r"--geo \d+\.\d,\d+\.\d,44\.5150000,11\.3400000", page.locator("#cmd").text_content())


@pytest.mark.slow
def test_the_cone_is_one_and_moves(page):
    """ "Userei solo una coordinata/cono/QR nella mappa ... o quello di default al centro o uno a scelta nella mappa"."""
    _reset(page)
    assert page.get_by_label("Al centro").is_checked() and "--geo" not in page.locator("#cmd").text_content()
    page.get_by_label("Dove scelgo io").check()
    _click_map(page, 80, 200)
    page.keyboard.type("44.515, 11.34")
    page.click("#placeGeo")
    assert page.locator("#placeGeo").get_attribute("aria-pressed") == "true"
    _click_map(page, 120, 150)
    said = page.locator("#cmd").text_content()
    assert said.count("--geo ") == 1 and said.endswith("--geo 120.0,150.0")  # the coordinates typed were of the other place
    page.fill("#geoX", "90")  # without a mouse
    page.keyboard.press("Tab")
    assert page.evaluate("() => [geo.x, geo.y]") == [90, pytest.approx(150, abs=0.3)]
    page.get_by_label("Senza cono").check()
    said = page.locator("#cmd").text_content()
    assert "--geo" not in said and "--set position.auto=none" in said and page.locator("#dQr").is_hidden()


@pytest.mark.slow
def test_a_cone_off_the_plate_is_said(page):
    _reset(page)
    page.evaluate("() => { rect = [60, 180, 100, 220]; update(); }")
    page.get_by_label("Dove scelgo io").check()
    _click_map(page, 80, 200)
    assert page.locator("#buildStatus").text_content() == ""
    page.fill("#geoX", "150")
    page.keyboard.press("Tab")
    assert page.locator("#buildStatus").text_content() == "Cono: è fuori dalla parte di mappa scelta. Spostalo dentro, o scegli «Al centro»."
    page.get_by_label("Al centro").check()
    assert page.locator("#buildStatus").text_content() == ""


@pytest.mark.slow
def test_a_click_that_places_no_point_leaves_the_focus_alone(page):
    _reset(page)
    page.get_by_label("Dove scelgo io").check()
    _click_map(page, 80, 200)
    page.focus("#geoX")
    _click_map(page, 100, 100)  # draws a rectangle corner: the cone stays where it is, no focus jump
    assert page.evaluate(FOCUS) != "geoText" and page.evaluate("() => Math.round(geo.x)") == 80
