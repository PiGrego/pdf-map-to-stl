"""What the person at the page knows before a build, and when one stops (26 December 2026): the part of the map that goes
on the plate, whatever its name; why a plate cannot be made, in which field and with a number that works; and, if the build
stops, what to do. What the page does with it is checked in a browser in tests/test_app_pages.py.
"""

import json
import re
import threading
import time
from dataclasses import replace
from itertools import product
from pathlib import Path
from urllib.request import Request, urlopen

import pytest
from sample_map import CROP_MM, ROOT

from pdf_map_to_stl import i18n
from pdf_map_to_stl.app import Handler, build_options, make_server, reason
from pdf_map_to_stl.config import SettingError, load_config
from pdf_map_to_stl.letters import SHOW
from pdf_map_to_stl.pipeline import plate_window, pointed, set_map_scale, with_code

NAVILE_ID = "samples/Navile 1-5000 44.53571, 11.34964.pdf"
OPTIONS = {"mode": "fixed", "crop": list(CROP_MM), "plate": [170, 170], "scale": 1000, "map_scale": 5000, "lang": "it", "details": {}, "geo": []}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("before")
    rules = replace(load_config().app, work_dir=str(tmp / "work"), memory_dir=str(tmp / "memory"), validate=False, open_folder=False)
    server, state = make_server("it", root=ROOT, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None):
        url = f"http://127.0.0.1:{server.server_port}{path}{'&' if '?' in path else '?'}t={state.token}"
        with urlopen(Request(url, data=None if body is None else json.dumps(body).encode()), timeout=60) as r:
            text = r.read().decode("utf-8")
            return json.loads(text) if r.headers.get_content_type() == "application/json" else text

    yield call, state
    server.shutdown()
    load_config()  # the default language for the other tests


def _stopped(call, options) -> str:
    """The message of a build that cannot be made: its first step says so, nothing is computed."""
    job = call("/api/build", {"map": NAVILE_ID, "options": options})["job"]
    for _ in range(600):  # one or two seconds; a busy computer takes ten to start the process
        j = call(f"/api/job?id={job}")
        if j["state"] != "running":
            assert j["state"] == "error"
            return j["error"]
        time.sleep(0.1)
    raise AssertionError("the build did not stop")


# ---------------------------------------------------------------- the part of the map on the plate
@pytest.mark.parametrize("name", ["", "Parco", "Giardini della Stazione", "Dalla stazione al parco della Montagnola"])
def test_the_page_knows_the_part_of_the_map_that_will_be_built(app, name):
    """With a long name the page drew more map than the plate had: it guessed the strips with a short one."""
    call, state = app
    taken = {}
    for (w, h), show, preset in product([(170, 170), (120, 120), (240, 170), (300, 300)], SHOW, ["detailed", "simple"]):
        options = {**OPTIONS, "plate": [w, h], "writing": show, "preset": preset, "name": name}
        ahead = call("/api/plate", {"map": NAVILE_ID, "options": options})
        o = build_options(state.map_path(NAVILE_ID), options, Path("out"), ("simple",) if preset == "simple" else ())
        cfg = load_config(settings=o.settings, overrides=o.overrides)  # as build() does before it takes the window
        set_map_scale(cfg, o.map_scale, o.pdf, o.page)
        o, _, centre, _ = pointed(o, cfg)
        try:
            x0, y0, x1, y1 = plate_window(with_code(o, centre), cfg)
        except i18n.Problem as e:
            assert ahead["problem"] == e.text("it")
            continue
        assert "problem" not in ahead and x1 - x0 == pytest.approx(w / 5, abs=0.002)
        assert y1 - y0 == pytest.approx((h - sum(ahead["strips"])) / 5, abs=0.002)
        taken[w, show, preset] = sum(ahead["strips"])
    assert taken[300, "both", "detailed"] == 0  # in a box on the map
    short = call("/api/plate", {"map": NAVILE_ID, "options": {**OPTIONS, "writing": "both"}})["strips"]
    assert taken[170, "both", "detailed"] > sum(short) + 10 or len(name) < 10  # a long name takes room from the map


def test_the_settings_saved_with_the_map_count_too(app):
    call, state = app
    before = call("/api/plate", {"map": NAVILE_ID, "options": OPTIONS})["strips"]
    try:
        state.save_settings(NAVILE_ID, "detailed", "[features]\nrose_mm = 40\n")
        assert call("/api/plate", {"map": NAVILE_ID, "options": OPTIONS})["strips"][0] > before[0] + 10
    finally:
        state.save_settings(NAVILE_ID, "detailed", "")


def test_the_page_asks_nothing_of_a_plate_not_yet_known(app):
    call, _ = app
    for missing in ({"plate": None}, {"scale": None}, {"mode": "rect", "plate": None, "width": None}):
        assert "strips" not in call("/api/plate", {"map": NAVILE_ID, "options": {**OPTIONS, **missing}})
    wide = call("/api/plate", {"map": NAVILE_ID, "options": {**OPTIONS, "mode": "rect", "width": 150}})
    assert wide["strips"][0] > 0 and "problem" not in wide  # a rectangle with its width typed


# ---------------------------------------------------------------- a plate that cannot be made
def _ahead(call, **options) -> tuple[str | None, str | None]:
    a = call("/api/plate", {"map": NAVILE_ID, "options": {**OPTIONS, **options}})
    return a.get("field"), a.get("problem")


@pytest.mark.parametrize(("options", "field", "words", "good", "bad"), [
    ({"plate": [170, 40]}, "plateH", r"Altezza della tavoletta: con queste scritte servono almeno (\d+) mm\.",
     lambda n: {"plate": [170, n]}, lambda n: {"plate": [170, n - 1]}),
    ({"plate": [170, 100], "writing": "both", "name": "Dalla stazione al parco della Montagnola e ritorno"}, "plateName",
     r"Nome sulla tavoletta: è lungo .* almeno (\d+) mm\.", lambda n: {"plate": [170, n]}, lambda n: {"plate": [170, n - 1]}),
    ({"scale": 20000}, "tscale", r"Scala della mappa tattile: .* può arrivare a 1:(\d+), poi la mappa finisce\.",
     lambda n: {"scale": n}, lambda n: {"scale": n + 100}),
])
def test_the_number_the_page_gives_works(app, options, field, words, good, bad):
    """Each message names its field and says what to type there: that number is right, and one step past it is not."""
    call, _ = app
    where, said = _ahead(call, **options)
    n = int(re.fullmatch(words, said)[1])
    assert where == field and _ahead(call, **{**options, **good(n)}) == (None, None) and _ahead(call, **{**options, **bad(n)})[1]


def test_a_short_name_is_asked_only_where_it_would_do(app):
    """ "Shorten it" on a plate too low for any name would be a waste of time."""
    call, _ = app
    long = {"writing": "both", "name": "Dalla stazione al parco della Montagnola e ritorno"}
    assert _ahead(call, **long, plate=[170, 100])[0] == "plateName" and _ahead(call, plate=[170, 100], writing="both", name="Parco") == (None, None)
    assert _ahead(call, **long, plate=[170, 50])[0] == "plateH"


def test_a_map_reduced_to_a_strip_is_not_built():
    """Who sees notices it on the page, a blind person with the plate in hand. ``size.min_map_share``, 0 = 10 mm are enough."""
    def lowest(share):
        cfg = load_config(overrides=[f"size.min_map_share={share}", "letters.show=braille"])
        cfg.map_scale = 5000
        o = build_options(ROOT / NAVILE_ID, {**OPTIONS, "name": "Parco"}, Path("out"))
        for h in range(30, 200):
            try:
                w = plate_window(replace(o, plate_mm=(170.0, float(h))), cfg)
            except i18n.Problem:
                continue
            return h, (w[3] - w[1]) * 5
    h, of_map = lowest(0.25)
    assert of_map == pytest.approx(h / 4, abs=1)
    h, of_map = lowest(0)
    assert of_map == pytest.approx(10, abs=1)
    with pytest.raises(ValueError, match="min_map_share"):
        load_config(overrides=["size.min_map_share=1"])


def test_a_cone_off_the_plate_is_said(app):
    call, _ = app
    middle = [(CROP_MM[0] + CROP_MM[2]) / 2, (CROP_MM[1] + CROP_MM[3]) / 2]
    assert _ahead(call, geo=[{"x": middle[0], "y": middle[1]}]) == (None, None)
    field, said = _ahead(call, geo=[{"x": 5, "y": 5}])
    assert field == "geoX" and said == "Cono: è fuori dalla parte di mappa scelta. Spostalo dentro, o scegli «Al centro»."


@pytest.mark.parametrize(("crop", "words"), [
    ([90, 200, 100, 200, 110, 200], "in fila"), ([90, 200, 90, 210, 90, 220], "in fila"), ([90, 200] * 3, "in fila"),
    ([300, 300, 320, 300, 320, 320], "fuori dalla pagina, che è 210 per 297 mm"),
])
def test_a_polygon_with_nothing_inside_is_said(app, crop, words):
    """Points in a row were "off the page", and only once the build had started."""
    call, _ = app
    options = {"mode": "poly", "crop": crop, "width": 170, "plate": None, "scale": None}
    field, said = _ahead(call, **options)
    assert field == "points" and said.startswith("Angoli del poligono: ") and words in said
    assert _stopped(call, {**OPTIONS, **options}) == said
    for good in ([90, 200, 105, 215, 105, 200, 90, 215], [-20, 200, 20, 200, 20, 240]):  # it crosses itself; half of it is off the page
        assert _ahead(call, **{**options, "crop": good}) == (None, None)


# ---------------------------------------------------------------- why a build stopped
def test_a_problem_is_said_in_the_language_of_who_reads_it(app):
    """The plate in English, the page in Italian: the reason is for whoever is at the page."""
    call, _ = app
    small = {**OPTIONS, "plate": [170, 40], "lang": "en"}
    said = _stopped(call, small)
    assert said.startswith("Altezza della tavoletta:") and said == call("/api/plate", {"map": NAVILE_ID, "options": small})["problem"]
    e = i18n.Problem("pipeline.plate_no_room", least=69)
    assert e.text("en") == "Height of the plate: with this writing it takes at least 69 mm." and str(e) == e.text(i18n.language())


def test_a_wrong_setting_is_named(app):
    call, state = app
    try:
        state.save_settings(NAVILE_ID, "detailed", "[letters]\nstroke_mm = 90\n")
        said = _stopped(call, OPTIONS)
        assert "«Tutte le regolazioni»" in said and "stroke_mm" in said
        assert _ahead(call) == ("allSettings", said)  # before the build too, on the button that opens them
    finally:
        state.save_settings(NAVILE_ID, "detailed", "")


@pytest.mark.parametrize(("error", "words"), [
    (MemoryError(), ("memoria del computer", "più piccola")),
    (RuntimeError("bad allocation"), ("memoria del computer", "più piccola")),
    (OSError(28, "No space left on device"), ("spazio sul disco", "No space left on device")),
    (SettingError("letters.gap_mm is not negative"), ("Tutte le regolazioni", "letters.gap_mm is not negative")),
    (RuntimeError("TopologyException: side location conflict at 12 34"), ("Sposta un po' la tavoletta", "side location conflict at 12 34")),
    (KeyError("roof"), ("Sposta un po' la tavoletta", "KeyError: 'roof'")),
])
def test_whatever_stops_a_build_the_page_says_what_to_do(app, error, words):
    _, state = app
    said = state.said(reason(error))
    assert all(w in said for w in words), said
    try:
        state.remember("__app__", ui_lang="en")
        assert state.said(reason(error)) != said and "build again" in state.said(reason(error))
    finally:
        state.remember("__app__", ui_lang=None)


def test_a_page_closed_before_its_answer_is_not_an_error(capsys):
    """The black window showed a page of Python for it, as if the program had broken."""
    Handler._failed(Handler.__new__(Handler), ConnectionAbortedError(10053, "aborted by the software in your host machine"))
    assert not capsys.readouterr().err
