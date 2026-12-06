"""A map that is a picture (a scan, or a map exported as an image) gives no plate: nothing is
drawn with lines. The page says so as soon as the map is chosen, in the page's language, and
tells what to ask for: the vector PDF (2 December 2026: three maps for an event, exported as
images by OpenOrienteering Mapper; the message came only after "Build", half in English)."""

import threading
from dataclasses import replace

import pymupdf
import pytest
from sample_map import CROP_MM, NAVILE

from pdf_map_to_stl import i18n
from pdf_map_to_stl.app import make_server
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.pick import picker_data
from pdf_map_to_stl.scene import image_only, load_scene


def picture(path):
    """The sample map as a picture: one image on the page, nothing drawn."""
    src = pymupdf.open(NAVILE)
    doc = pymupdf.open()
    page = doc.new_page(width=src[0].rect.width, height=src[0].rect.height)
    page.insert_image(page.rect, pixmap=src[0].get_pixmap(dpi=50))
    doc.save(path)
    return path


@pytest.mark.slow
def test_a_picture_of_a_map_is_known_at_once(tmp_path):
    pdf = picture(tmp_path / "foto.pdf")
    assert image_only(pdf) and not image_only(NAVILE)
    assert picker_data(pdf)["image_only"] and not picker_data(NAVILE)["image_only"]


def test_it_says_what_to_ask_for_in_the_language_of_the_page(tmp_path):
    pdf = picture(tmp_path / "foto.pdf")
    try:
        with pytest.raises(ValueError, match="PDF vettoriale") as said:
            load_scene(pdf, crop_mm=CROP_MM)
        assert "OpenOrienteering Mapper" in str(said.value) and "vector" not in str(said.value)
        i18n.set_language("en")
        with pytest.raises(ValueError, match="vector PDF"):
            load_scene(pdf, crop_mm=CROP_MM)
    finally:
        i18n.set_language("it")


def test_a_window_with_nothing_drawn_asks_for_another_part(tmp_path):
    doc = pymupdf.open()
    doc.new_page()
    doc.save(tmp_path / "vuota.pdf")
    with pytest.raises(ValueError, match="scegli un'altra parte"):
        load_scene(tmp_path / "vuota.pdf", crop_mm=(10, 10, 50, 50))


def test_the_page_says_it_before_anything_is_asked(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    (tmp_path / "maps").mkdir()
    picture(tmp_path / "maps" / "foto.pdf")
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
        alert = p.get_by_role("alert")
        assert alert.is_visible() and "è un'immagine" in alert.text_content()
        assert "OpenOrienteering Mapper" in alert.text_content()
        assert p.locator("#scaleBox").is_hidden()  # no scale to type for a map that cannot be used
        p.click("#buildBtn")
        assert "è un'immagine" in p.locator("#buildStatus").text_content()  # at once, nothing is built
        assert not errors
        b.close()
    server.shutdown()
    load_config()
