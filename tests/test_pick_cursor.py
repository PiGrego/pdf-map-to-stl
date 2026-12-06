"""pick.html: after a click on the map places a position point, the cursor (keyboard
focus) is in that point's coordinates field, so what the operator types next is kept.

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
    page.focus("#addGeo")
    page.keyboard.press("Enter")
    _click_map(page, 80, 200)
    assert page.evaluate(FOCUS) == "geoText0"

    page.keyboard.type("44.515, 11.34")
    assert re.search(r"--geo \d+\.\d,\d+\.\d,44\.5150000,11\.3400000", page.locator("#cmd").text_content())


@pytest.mark.slow
def test_the_same_with_the_button_pressed_by_mouse_and_a_second_point(page):
    _reset(page)
    page.click("#addGeo")
    _click_map(page, 80, 200)
    assert page.evaluate(FOCUS) == "geoText0"
    page.keyboard.type("44.515, 11.34")

    page.click("#addGeo")
    _click_map(page, 120, 150)
    assert page.evaluate(FOCUS) == "geoText1"
    page.keyboard.type("44.52 N 11.35 E")
    assert page.locator("#cmd").text_content().count("--geo ") == 2


@pytest.mark.slow
def test_a_click_that_places_no_point_leaves_the_focus_alone(page):
    _reset(page)
    page.click("#addGeo")
    _click_map(page, 80, 200)
    page.focus("#geoX0")
    _click_map(page, 100, 100)  # draws a rectangle corner: no new point, no focus jump
    assert page.evaluate(FOCUS) != "geoText0"
    assert page.locator("#geoRows .geo-row").count() == 1
