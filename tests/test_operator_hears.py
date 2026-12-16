"""The blind operator hears what happens (external review of 16 December 2026, phase 3): the
step a build is at, every error of the server as a message on the page (never a dropped
connection), and Export only for a finished build (A-04, T-01, T-02)."""

import http.client
import json
import threading
from dataclasses import replace
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pymupdf
import pytest

from pdf_map_to_stl.app import Job, make_server
from pdf_map_to_stl.config import load_config


def _map_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    page.draw_rect(pymupdf.Rect(20, 20, 120, 80), color=None, fill=(0.5, 0.5, 0.5))
    return doc.tobytes()


@pytest.fixture
def app(tmp_path):
    rules = replace(load_config().app, work_dir=str(tmp_path / "work"), memory_dir=str(tmp_path / "memory"),
                    validate=False, open_folder=False)
    server, state = make_server("it", root=tmp_path, rules=rules)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port

    def call(path, body=None, raw=None, headers=None):
        url = f"http://127.0.0.1:{port}{path}{'&' if '?' in path else '?'}t={state.token}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        with urlopen(Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})}),
                     timeout=60) as r:
            text = r.read().decode("utf-8")
            return json.loads(text) if r.headers.get_content_type() == "application/json" else text

    yield call, state, tmp_path, port
    server.shutdown()
    load_config()


def _error(e: pytest.ExceptionInfo) -> tuple[int, str]:
    return e.value.code, json.loads(e.value.read().decode("utf-8"))["error"]


def test_with_no_maps_the_page_has_a_language_and_a_title(app):
    call, *_ = app
    html = call("/")
    assert "<html lang=it>" in html and "<title>Mappa tattile</title>" in html and "Non ci sono mappe" in html


def test_page_1_knows_how_often_to_say_the_step(app):
    call, state, _, _ = app
    map_id = call("/api/upload", raw=_map_pdf(), headers={"X-File-Name": "piazza.pdf"})["map"]
    html = call(f"/zona?map={quote(map_id)}")
    assert f'"announce_every_s": {state.rules.announce_every_s}' in html and state.rules.announce_every_s == 30
    with pytest.raises(ValueError, match="announce_every_s"):
        load_config(overrides=["app.announce_every_s=-1"])


def test_a_long_or_reserved_file_name_is_shortened_not_a_dropped_connection(app):
    call, _, tmp, _ = app
    long_id = call("/api/upload", raw=_map_pdf(), headers={"X-File-Name": "m" * 300 + ".pdf"})["map"]
    assert len(Path(long_id).stem) == 120 and (tmp / long_id).is_file()
    assert Path(call("/api/upload", raw=_map_pdf(), headers={"X-File-Name": "CON.pdf"})["map"]).name == "CON_.pdf"


def test_any_other_error_is_said_on_the_page(app, capsys):
    call, state, tmp, _ = app
    state.jobs["x1"] = Job("x1", "build", "maps/piazza.pdf", {}, "", tmp / "nothing", state="done")
    with pytest.raises(HTTPError) as e:  # the preview picture is not there: an OSError, said in words
        call("/api/preview?job=x1")
    code, text = _error(e)
    assert code == 500 and text.startswith("Qualcosa non ha funzionato:") and "finestra nera" in text
    assert "Traceback" in capsys.readouterr().err  # the details, for whoever helps


def test_a_negative_length_is_refused_at_once(app):
    _, state, _, port = app
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("POST", f"/api/build?t={state.token}")
    conn.putheader("Content-Length", "-1")
    conn.endheaders()
    assert conn.getresponse().status == 400  # before: the server thread waited for ever


def test_only_a_finished_build_is_exported(app, tmp_path):
    call, state, tmp, _ = app
    out = tmp / "job"
    out.mkdir()
    for state_, words in (("running", "non è ancora finita"), ("error", "non è riuscita")):
        state.jobs["j"] = Job("j", "build", "maps/piazza.pdf", {}, "", out, state=state_)
        with pytest.raises(HTTPError) as e:
            call("/api/export", {"job": "j", "folder": str(tmp_path / "dest")})
        code, text = _error(e)
        assert code == 409 and words in text
    assert not (tmp_path / "dest").exists()
