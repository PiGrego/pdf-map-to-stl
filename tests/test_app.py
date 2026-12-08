"""The app (app.py): the program in the browser. These tests talk to its server as the two
pages do: choose a map, build, follow the progress, open the plate, update it with new
settings, build a test tile and export. The pages themselves are checked in a browser
in tests/test_app_pages.py.
"""

import json
import re
import threading
import time
from dataclasses import replace
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest
from sample_map import CROP_MM, NAVILE, ROOT

from pdf_map_to_stl.app import EXPORT_TOP, build_options, make_server
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geo import name_parts
from pdf_map_to_stl.pipeline import CROP_FILES, KEY_FILES

NAVILE_ID = "samples/Navile 1-5000 44.53571, 11.34964.pdf"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("app")
    rules = replace(load_config().app, work_dir=str(tmp / "work"), memory_dir=str(tmp / "memory"),
                    validate=False, open_folder=False)
    server, state = make_server("it", root=ROOT, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    state.base_url = base

    def call(path, body=None, token=True, raw=None, headers=None):
        url = base + path + (("&" if "?" in path else "?") + f"t={state.token}" if token else "")
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
        with urlopen(req, timeout=300) as r:
            text = r.read().decode("utf-8")
            return json.loads(text) if r.headers.get_content_type() == "application/json" else text

    yield call, state, tmp
    server.shutdown()
    load_config()  # the default language for the other tests


def _wait(call, job):
    for _ in range(600):
        j = call(f"/api/job?id={job}")
        if j["state"] != "running":
            return j
        time.sleep(0.5)
    raise AssertionError("the build did not end")


# A 120 x 120 mm plate at 1:1000 over the test window: small enough to be quick.
OPTIONS = {"mode": "fixed", "crop": list(CROP_MM), "plate": [120, 120], "scale": 1000, "map_scale": 5000,
           "lang": "it", "details": {"title": True, "north": True, "scale_bar": True, "qr": True, "edge": True},
           "geo": []}


def test_only_this_computer_with_the_secret_code(app):
    call, _, _ = app
    with pytest.raises(HTTPError) as e:
        call("/api/maps", token=False)
    assert e.value.code == 403
    assert any(m["id"] == NAVILE_ID for m in call("/api/maps")["maps"])
    with pytest.raises(HTTPError) as e:  # nothing outside the map folders
        call("/zona?map=pyproject.toml")
    assert e.value.code == 404


def test_page_1_is_the_area_page_in_app_mode(app):
    call, state, _ = app
    html = call(f"/zona?map={quote(NAVILE_ID)}")
    assert f'"token": "{state.token}"' in html and '"start_shape": "fixed"' in html
    assert "/*__APP_DATA__*/null" not in html and '"margins_by_details"' in html
    assert '"map_centre": "44.53571, 11.34964"' in html  # from the map's name: "Middle of the map" is filled in


def _page_data(html: str, name: str) -> dict:
    """The data a page was written with (``const PAGE = {...};``, on one line)."""
    return json.loads(re.search(rf"const {name} = (\{{.*\}});", html).group(1))


def test_the_interface_language_changes_the_pages_never_the_plate(app):
    """ "a toggle for switching italiano to english of all the interface" ... "Only the interface" (8 December 2026)."""
    call, state, _ = app
    try:
        page = _page_data(call(f"/zona?map={quote(NAVILE_ID)}"), "PAGE")
        assert page["lang"] == page["plate_lang"] == "it" and page["text"]["build"] == "Costruisci"
        with pytest.raises(HTTPError) as e:  # only a language there are texts for
            call("/api/ui_lang", {"lang": "xx"})
        assert e.value.code == 400
        assert call("/api/ui_lang", {"lang": "en"}) == {"lang": "en"}
        assert state.memory("__app__")["ui_lang"] == "en"  # for the whole app, every map

        html = call(f"/zona?map={quote(NAVILE_ID)}")
        page, data = _page_data(html, "PAGE"), _page_data(html, "APP")
        assert page["lang"] == "en" and page["text"]["build"] == "Build"
        assert page["plate_lang"] == "it"  # "Language of the model" starts from the plate's language, not the switch's
        assert data["ui"] == {"lang": "en", "label": "Interface language", "names": {"it": "Italiano", "en": "English"}}
        assert data["version"].startswith("Program version")
        window = _page_data(call(f"/regolazioni?map={quote(NAVILE_ID)}&preset=detailed"), "DATA")
        assert window["lang"] == "en" and window["text"]["heading"] == "All settings" and window["ui"]["lang"] == "en"
        with pytest.raises(HTTPError) as e:  # the server's messages too
            call("/api/job?id=nothing")
        assert "no longer there" in json.loads(e.value.read())["error"]

        # Until one is chosen on a page: app.interface_language, else the language the app started in.
        state.remember("__app__", ui_lang=None)
        assert state.ui_lang() == "it"
        state.rules = replace(state.rules, interface_language="en")
        assert state.ui_lang() == "en"
    finally:
        state.rules = replace(state.rules, interface_language="")
        call("/api/ui_lang", {"lang": "it"})
    with pytest.raises(ValueError, match="interface_language"):
        load_config(overrides=('app.interface_language="xx"',))


@pytest.mark.slow
def test_build_update_tile_and_export(app):
    call, state, tmp = app
    state_of_page = {"mode": "fixed", "centre": [95, 208]}
    job = call("/api/build", {"map": NAVILE_ID, "options": OPTIONS, "state": state_of_page})["job"]
    done = _wait(call, job)
    assert done["state"] == "done", done["error"]
    assert done["lines"][0].startswith("Passo 1 di 8:")  # the progress the page shows
    assert done["page"].startswith("/tavoletta?job=")

    # Page 2: the plate, in app mode.
    html = call(done["page"].split("&t=")[0])
    assert f'"job": "{job}"' in html
    assert done["unknown"] == 0
    with urlopen(f"{state.base_url}/api/preview?job={job}&t={state.token}", timeout=30) as r:  # the picture on page 1
        assert r.headers.get_content_type() == "image/png" and r.read(8) == b"\x89PNG\r\n\x1a\n"

    # The map remembers page 1's choices.
    assert call(f"/zona?map={quote(NAVILE_ID)}").count('"centre": [95, 208]') == 1

    # Update with page 2's settings: forest lower; the map remembers them too.
    toml = '[class.forest]\nenabled = true\nheight_mm = 0.6\n'
    job2 = call("/api/rebuild", {"job": job, "toml": toml})["job"]
    done2 = _wait(call, job2)
    assert done2["state"] == "done", done2["error"]
    out2 = state.job(job2).out
    used = (out2 / "settings_used.toml").read_text(encoding="utf-8")
    assert "height_mm = 0.6" in used.split("[class.forest]")[1].split("[class.")[0]
    job3 = call("/api/build", {"map": NAVILE_ID, "options": OPTIONS, "state": state_of_page})["job"]
    assert _wait(call, job3)["state"] == "done"
    assert (state.job(job3).out / "settings.toml").read_text(encoding="utf-8") == toml

    # A test tile of the updated plate.
    tile = call("/api/tile", {"job": job2, "region": [10, 10, 40, 40], "toml": toml})["job"]
    assert _wait(call, tile)["state"] == "done"
    assert json.loads((state.job(tile).out / "report.json").read_text(encoding="utf-8"))["region_mm"] == [10, 10, 40, 40]

    # "All settings" changes a setting and builds again; "Update" in page 2 keeps it (saved key by key).
    job4 = call("/api/settings", {"job": job2, "changes": {"pieces.key_gap_mm": 0.15}, "reset": [], "save": True,
                                  "build": True})["job"]
    assert _wait(call, job4)["state"] == "done"
    job5 = call("/api/rebuild", {"job": job4, "toml": toml})["job"]
    assert _wait(call, job5)["state"] == "done"
    used = (state.job(job5).out / "settings_used.toml").read_text(encoding="utf-8")
    assert "key_gap_mm = 0.15" in used and "height_mm = 0.6" in used.split("[class.forest]")[1].split("[class.")[0]

    # Export into a folder (the page asks for it in Windows' own window).
    folder = call("/api/export", {"job": job2, "folder": str(tmp / "export")})["folder"]
    names = {p.name for p in (tmp / "export").iterdir()}
    assert len(names) == 1 and folder.endswith(next(iter(names)))
    top = {p.name for p in (tmp / "export" / next(iter(names))).iterdir()}
    assert set(EXPORT_TOP) - set(CROP_FILES) - set(KEY_FILES) <= top and "dettagli" in top
    assert not top & set(KEY_FILES)  # one plate, no pieces: no keys to print
    assert len(top & set(CROP_FILES)) == 1  # the picture of the chosen part of the map, named in the build's language
    assert (tmp / "export" / next(iter(names)) / "dettagli" / "build_notes.txt").exists()


@pytest.mark.slow
def test_one_build_at_a_time_and_clear_errors(app):
    call, _, _ = app
    job = call("/api/build", {"map": NAVILE_ID, "options": OPTIONS})["job"]
    with pytest.raises(HTTPError) as e:
        call("/api/build", {"map": NAVILE_ID, "options": OPTIONS})
    assert e.value.code == 409 and "già una costruzione" in json.loads(e.value.read())["error"]
    assert _wait(call, job)["state"] == "done"
    with pytest.raises(HTTPError) as e:
        call("/api/build", {"options": OPTIONS})  # no map
    assert e.value.code == 400
    with pytest.raises(HTTPError) as e:
        call("/api/job?id=nothing")
    assert e.value.code == 404 and "non c'è più" in json.loads(e.value.read())["error"]


def test_all_settings_are_saved_for_the_map_and_its_plate(app):
    call, state, _ = app
    html = call(f"/regolazioni?map={quote(NAVILE_ID)}&preset=simple")  # from page 1, before a build
    assert "/*__DATA__*/null" not in html and '"preset": "simple"' in html and '"name": "Navile"' in html
    change = {"map": NAVILE_ID, "preset": "simple", "changes": {"pieces.key_gap_mm": 0.15}, "reset": []}
    detailed = state.saved_settings(NAVILE_ID, "detailed")
    file = call("/api/settings", {**change, "save": False})["toml"]  # "Save as a file": only the file
    assert "key_gap_mm = 0.15" in file and "--settings simple --settings settings.toml" in file
    assert state.saved_settings(NAVILE_ID, "simple") == ""
    assert call("/api/settings", {**change, "save": True}) == {"saved": True}
    assert "key_gap_mm = 0.15" in state.saved_settings(NAVILE_ID, "simple")
    assert state.saved_settings(NAVILE_ID, "detailed") == detailed  # each plate its own
    with pytest.raises(HTTPError) as e:
        call("/api/settings", {**change, "changes": {"pieces.key_gap_mm": 5}, "save": True})
    assert e.value.code == 400 and "non vanno" in json.loads(e.value.read())["error"]
    assert "key_gap_mm = 0.15" in state.saved_settings(NAVILE_ID, "simple")  # nothing saved
    call("/api/settings", {**change, "changes": {}, "reset": ["pieces.key_gap_mm"], "save": True})
    assert "key_gap_mm" not in state.saved_settings(NAVILE_ID, "simple")
    with pytest.raises(HTTPError) as e:
        call("/regolazioni?map=pyproject.toml")
    assert e.value.code == 404


def test_a_dropped_pdf_joins_the_list(app):
    call, state, tmp = app
    rules = replace(state.rules, map_folders=(str(tmp / "dropped"),))
    state.rules = rules
    try:
        pdf = NAVILE.read_bytes()
        map_id = call("/api/upload", raw=pdf, headers={"X-File-Name": "nuova%20mappa.pdf"})["map"]
        assert map_id.endswith("nuova mappa.pdf") and (tmp / "dropped" / "nuova mappa.pdf").exists()
        # the scale and the middle in the name stay (6 December 2026: they became "44_482386_ 11_351974",
        # and the Braille title "Giardini Margherita 44 11")
        named = "Giardini Margherita 1-4000 44.482386, 11.351974.pdf"
        map_id = call("/api/upload", raw=pdf, headers={"X-File-Name": quote(named)})["map"]
        assert map_id.endswith(named) and name_parts(Path(map_id).stem) == ("Giardini Margherita", 4000.0,
                                                                            "44.482386, 11.351974")
        odd = call("/api/upload", raw=pdf, headers={"X-File-Name": quote("a/b:c*d?.pdf")})["map"]
        assert Path(odd).name == "b_c_d_.pdf"  # no folders, no signs Windows refuses
        with pytest.raises(HTTPError) as e:
            call("/api/upload", raw=b"not a pdf", headers={"X-File-Name": "x.pdf"})
        assert e.value.code == 400
    finally:
        state.rules = replace(rules, map_folders=("maps", "samples"))


def test_page_choices_become_build_options(tmp_path):
    o = build_options(ROOT / "x.pdf", {**OPTIONS, "details": {"title": False, "north": False, "scale_bar": False,
                                                              "qr": False, "edge": False}, "slopes": True}, tmp_path)
    assert o.title == "" and o.plate_mm == (120.0, 120.0) and o.scale == 1000 and o.width_mm is None
    assert set(o.overrides) == {"output.language=it", "features.north_symbol=false", "features.scale_bar=false",
                                "position.qr=false", "features.window_edge=false", "relief.enabled=true"}
    steep = build_options(ROOT / "x.pdf", {**OPTIONS, "slopes": True, "slope_step": 2.4}, tmp_path)  # typed on the page
    assert {"relief.enabled=true", "relief.step_mm=2.4"} <= set(steep.overrides)
    flat = build_options(ROOT / "x.pdf", {**OPTIONS, "slopes": False, "slope_step": 2.4}, tmp_path)
    assert not any(s.startswith("relief.") for s in flat.overrides)  # no slopes: the height is not used
    rect = build_options(ROOT / "x.pdf", {"mode": "rect", "crop": [1, 2, 3, 4], "width": 150}, tmp_path)
    assert rect.plate_mm is None and rect.width_mm == 150 and rect.title is None and rect.crop_mm == (1, 2, 3, 4)
