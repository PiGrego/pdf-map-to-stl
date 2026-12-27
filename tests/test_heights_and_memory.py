"""A handle for small pieces in "Adjust", and what a map remembers when the heights of the plates
change: only the symbols told by hand, not the old heights."""

import threading
from dataclasses import replace

import pymupdf
import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM

from pdf_map_to_stl.app import AppState, make_server
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.pipeline import BuildOptions, build

OLD = """[output]
base_mm = 2.2

[class.building]
enabled = true
height_mm = 2.4

[recognition]
known = [
  { kind = "fill", rgb = "#0073bd", class = "water" },
]
"""


@pytest.fixture
def state(tmp_path):
    yield AppState(replace(load_config().app, memory_dir="memory"), "it", root=tmp_path)
    load_config()


@pytest.mark.parametrize("preset", ["simple", "detailed"])
def test_settings_of_the_same_design_come_back(state, preset):
    state.remember("m.pdf", settings_of={preset: OLD}, design_of={preset: state.design(preset)})
    assert state.saved_settings("m.pdf", preset) == OLD


@pytest.mark.parametrize("memory", [
    {"settings_of": {"detailed": OLD}}, {"settings": OLD},
    {"settings_of": {"detailed": OLD}, "design_of": {"detailed": "another"}}])
def test_of_another_design_only_the_told_symbols_come_back(state, memory):
    state.remember("m.pdf", **memory)
    text = state.saved_settings("m.pdf", "detailed")
    assert "height_mm" not in text and "base_mm" not in text
    assert text.startswith("[recognition]") and 'class = "water"' in text


def test_nothing_told_nothing_comes_back(state):
    state.remember("m.pdf", settings_of={"simple": OLD.split("[recognition]")[0] + "[recognition]\nknown = []\n"})
    assert state.saved_settings("m.pdf", "simple") == ""
    assert state.saved_settings("new.pdf", "simple") == ""


def test_the_two_plates_have_their_own_design(state):
    assert state.design("simple") != state.design("detailed")


@pytest.mark.slow
def test_the_handle_for_small_pieces(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False, settings=("simple",)))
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
        box = p.get_by_label("Unisci i pezzi di verde e portici più piccoli di (mm per lato)")
        assert box.input_value() == "3" and "join_small_mm = 3\n" in p.evaluate("() => toml()")
        box.fill("5.5")
        box.press("Tab")
        assert "join_small_mm = 5.5" in p.evaluate("() => toml()") and "pezzi piccoli: 5.5 mm" in p.locator("#rebuild").text_content()
        handle = p.get_by_label("Pezzi piccoli da unire, millimetri per lato, cursore")
        assert handle.input_value() == "5.5"
        handle.focus()
        p.keyboard.press("ArrowRight")  # the handle moves with the keyboard
        assert box.input_value() == "6" and "join_small_mm = 6\n" in p.evaluate("() => toml()")
        settings = tmp_path / "settings.toml"
        settings.write_text(p.evaluate("() => toml()"), encoding="utf-8")
        p.click("#reset")
        assert box.input_value() == "3" and not errors
        b.close()
    assert load_config(settings=("simple", str(settings))).generalize.join_small_mm == 6


@pytest.mark.slow
def test_the_page_remembers_the_design(tmp_path):
    (tmp_path / "maps").mkdir()
    doc = pymupdf.open()
    page = doc.new_page(width=283, height=283)
    page.draw_rect(page.rect, color=None, fill=(254 / 255, 191 / 255, 80 / 255))
    doc.save(tmp_path / "maps" / "a.pdf")
    rules = replace(load_config().app, work_dir="work", memory_dir="memory", validate=False, open_folder=False)
    server, state = make_server("it", root=tmp_path, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        import json
        import time
        from urllib.request import Request, urlopen

        def call(path, body=None):
            req = Request(f"http://127.0.0.1:{server.server_port}{path}{'&' if '?' in path else '?'}t={state.token}",
                          data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
            with urlopen(req, timeout=60) as r:
                return json.loads(r.read())

        def done(job):
            for _ in range(1500):
                j = call(f"/api/job?id={job}")
                if j["state"] != "running":
                    return j
                time.sleep(0.2)
            raise AssertionError("the build did not end")

        options = {"mode": "fixed", "preset": "simple", "crop": [20, 20, 60, 60], "plate": [120, 120], "scale": 1000, "map_scale": 5000}
        job = call("/api/build", {"map": "maps/a.pdf", "options": options})["job"]
        assert done(job)["state"] == "done"
        again = call("/api/rebuild", {"job": job, "toml": "[class.open_land]\nheight_mm = 0.9\n"})["job"]
        assert done(again)["state"] == "done"
        assert "0.9" in state.saved_settings("maps/a.pdf", "simple") and state.saved_settings("maps/a.pdf", "detailed") == ""
    finally:
        server.shutdown()
        load_config()
