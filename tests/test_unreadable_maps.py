"""A map whose colours the rules do not know gives no plate. The plate would show what lies under
the unknown areas (a river as green), and whoever touches it could not know. The page says so,
saves nothing, and offers "Adjust", where the symbols can be told."""

import json
import threading
from dataclasses import replace

import pymupdf
import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM

from pdf_map_to_stl.app import AppState, Job, make_server
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import load_scene
from pdf_map_to_stl.unknown import unknown_share

YELLOW, RIVER = (254, 191, 80), (0, 115, 189)  # 401 open land; a blue that no rule knows
MM = 72 / 25.4


def draw(path, river_mm, above=()):
    """A sheet of 100 x 100 mm of open land with a strip ``river_mm`` wide of an unknown blue."""
    doc = pymupdf.open()
    page = doc.new_page(width=100 * MM, height=100 * MM)
    for rgb, (x0, y0, x1, y1) in [(YELLOW, (0, 0, 100, 100)), (RIVER, (0, 0, river_mm, 100)), *above]:
        page.draw_rect(pymupdf.Rect(x0 * MM, y0 * MM, x1 * MM, y1 * MM), color=None, fill=tuple(v / 255 for v in rgb))
    doc.save(path)
    return path


def _share(pdf, **more):
    cfg = load_config(**more)
    return unknown_share(build_map(load_scene(pdf, 0, (0, 0, 100, 100), cfg.smoothing.curve_step_mm), cfg))


def test_the_unknown_part_is_what_can_be_seen_of_it(tmp_path):
    assert _share(draw(tmp_path / "half.pdf", 50)) == pytest.approx(0.5, abs=0.01)
    # Half of it is under something the rules know: it is not missing from the plate.
    hidden = draw(tmp_path / "hidden.pdf", 50, [((138, 140, 142), (0, 0, 25, 100))])
    assert _share(hidden) == pytest.approx(0.25, abs=0.01)
    told = json.dumps([{"kind": "fill", "rgb": "#0073bd", "class": "water"}]).replace(":", " =").replace('"kind"', "kind")
    told = told.replace('"rgb"', "rgb").replace('"class"', "class")
    assert _share(draw(tmp_path / "told.pdf", 50), overrides=(f"recognition.known={told}",)) == 0.0  # told: it is known


@pytest.mark.slow
def test_the_sample_map_is_read_completely():
    cfg = load_config()
    assert unknown_share(build_map(load_scene(NAVILE, 0, CROP_MM, cfg.smoothing.curve_step_mm), cfg)) == 0.0


@pytest.mark.slow
@pytest.mark.parametrize("river, readable", [(5, True), (30, False)])
def test_the_build_says_whether_the_map_could_be_read(tmp_path, river, readable):
    pdf = draw(tmp_path / "map.pdf", river)
    r = build(BuildOptions(pdf, tmp_path / "out", width_mm=100.0, validate=False))
    assert r["readable"] is readable and r["unknown_share"] == pytest.approx(river / 100, abs=0.01)
    assert any("colori sconosciuti" in w for w in r["warnings"]) is not readable
    again = build(BuildOptions(pdf, tmp_path / "all", width_mm=100.0, validate=False, overrides=("recognition.max_unknown_share=1",)))
    assert again["readable"] and not any("colori sconosciuti" in w for w in again["warnings"])


@pytest.mark.slow
def test_a_known_map_has_nothing_to_say(tmp_path):
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False))
    assert r["readable"] and r["unknown_share"] == 0.0


@pytest.mark.parametrize("value", ["0", "1.1", "-1"])
def test_the_limit_is_checked(value):
    with pytest.raises(ValueError, match="max_unknown_share"):
        load_config(overrides=(f"recognition.max_unknown_share={value}",))


def test_the_server_does_not_save_it(tmp_path):
    state = AppState(load_config().app, "it", root=tmp_path)
    job = Job("j", "build", "maps/a.pdf", {}, "", tmp_path / "work", state="done", readable=False)  # built, unreadable
    with pytest.raises(ValueError, match="tavoletta sarebbe sbagliata"):
        state.export(job, str(tmp_path / "saved"))
    assert not (tmp_path / "saved").exists()


@pytest.mark.slow
def test_the_page_gives_no_plate_until_the_symbols_are_told(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    (tmp_path / "maps").mkdir()
    draw(tmp_path / "maps" / "fiume.pdf", 30)
    rules = replace(load_config().app, work_dir="work", memory_dir="memory", validate=False, open_folder=False)
    server, state = make_server("it", root=tmp_path, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch(headless=True)
        except sync_api.Error as e:
            pytest.skip(f"no Chromium for Playwright: {e}")
        context = b.new_context(viewport={"width": 1400, "height": 900})
        errors = []
        context.on("weberror", lambda e: errors.append(str(e.error)))
        p = context.new_page()
        p.goto(f"http://127.0.0.1:{server.server_port}/?t={state.token}")
        p.wait_for_function("() => document.getElementById('page').complete")
        p.fill("#mscale", "5000")
        p.evaluate("() => { document.getElementById('plateW').value = document.getElementById('plateH').value = 120; centre = [12, 50]; update(); }")
        p.click("#buildBtn")
        p.wait_for_selector("#resultBox:not([hidden])", timeout=120_000)
        assert p.locator("#buildStatus").text_content() == ("Non conosco i colori di questa mappa: la tavoletta sarebbe "
                                                                 "sbagliata. Premi «Regola» per dire che cosa sono.")
        assert p.locator("#saveBtn").is_hidden() and p.locator("#tuneBtn").is_visible()
        assert p.locator("#preview").is_hidden() and p.locator("#flip").is_hidden()  # nothing to look at either
        with context.expect_page() as other:
            p.click("#tuneBtn")
        q = other.value
        q.wait_for_load_state("load")
        assert "Simboli da riconoscere" in q.locator("#symbolsTitle").text_content()
        first = p.evaluate("() => built")
        # Still wrong after an update that tells nothing.
        q.get_by_role("button", name="Aggiorna").click()
        p.wait_for_function("j => built !== j", arg=first, timeout=120_000)
        p.wait_for_function("() => document.getElementById('buildStatus').textContent.includes('sbagliata')")  # the same words, heard again
        assert p.locator("#saveBtn").is_hidden()
        # Told what it is: the plate is right, and can be saved.
        q.wait_for_function("j => APP.job !== j", arg=first)
        q.wait_for_load_state("load")
        second = p.evaluate("() => built")
        q.get_by_label("Che cos'è?").first.select_option("water")
        q.get_by_role("button", name="Aggiorna").click()
        p.wait_for_function("j => built !== j", arg=second, timeout=120_000)
        p.wait_for_function("() => document.getElementById('buildStatus').textContent === 'Aggiornata.'")
        p.wait_for_selector("#preview")
        assert p.locator("#saveBtn").is_visible() and p.locator("#flip").is_visible()
        assert not errors
        b.close()
    server.shutdown()
    load_config()
