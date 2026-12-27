"""Plates that tell the truth (external review of 16 December 2026, phase 2): what the program
cannot do as asked, it says, in build_notes.txt or in a message, instead of doing it quietly.
Braille: every sign it leaves out or writes as a plain letter is listed (S-02). An unknown map
scale is said in `size` and in the build notes (P-02). A picture printed to PDF is known for one
(X-01). A missing page, a password, a window off the page: a message in the language (R1, R3, R4)."""

from pathlib import Path

import pymupdf
import pytest
from shapely.geometry import box

from pdf_map_to_stl import describe, i18n
from pdf_map_to_stl.cli import main
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import braille_lines, notes_text
from pdf_map_to_stl.legend import build_legend
from pdf_map_to_stl.model3d import TactileModel, build_layers
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import (
    PICTURE_FEW_SHAPES,
    PT_TO_MM,
    Primitive,
    Scene,
    check_pdf,
    image_only,
    load_scene,
    window_pt,
)
from pdf_map_to_stl.size import describe_size, suggest_size

PAVED, BUILDING = (245, 220, 196), (128, 128, 128)


def _fill(seq, rgb, geom):
    x0, y0, x1, y1 = geom.bounds
    return Primitive(seq, "fill", rgb, geom, max(x1 - x0, y1 - y0) * PT_TO_MM)


@pytest.fixture
def italian():
    before = i18n.language()
    i18n.set_language("it")
    yield
    i18n.set_language(before)


def test_the_plate_and_the_legend_keep_what_they_write_in_braille(italian):
    cfg = load_config(overrides=["letters.show=braille"])
    scene = Scene(Path("piazza.pdf"), 0, (0.0, 0.0, 120.0, 80.0),
                  [_fill(0, PAVED, box(0, 0, 120, 80)), _fill(1, BUILDING, box(40, 20, 80, 60))], {})
    cfg.width_mm, cfg.map_scale = 120.0, 1000 / PT_TO_MM
    t = build_layers(build_map(scene, cfg), cfg, None, "Müller (nord) 5 €", ())
    assert any("Müller" in s for s in t.braille_texts)
    legend = build_legend(["building"], cfg)
    assert legend.braille_texts and all(not describe.braille.unwritten(s) for s in legend.braille_texts)


def test_build_notes_list_every_sign_left_out_or_written_plain(italian, monkeypatch):
    assert braille_lines(["Navile (nord)", "e/o", "Città – prova"]) == []  # all written: nothing to say
    lines = braille_lines(["Müller 5 €"])
    assert lines == ["Braille: questi segni non hanno una cella e non sono scritti: «€». Se servono, cambia il testo.",
                     "Braille: scritti con la lettera semplice: «ü» → u."]
    cfg = load_config()
    monkeypatch.setattr(describe, "summary_lines", lambda check: [])  # the tactile check is not what is tried here
    t = TactileModel(100, 100, 1.8, 1.0, [], box(0, 0, 100, 100), (0, 0, 100, 100), braille_texts=["piazza"])
    notes = notes_text(t, cfg, {"total_height_mm": 3.6, "ok": True}, "piazza.pdf", [], None, [], legend_texts=["5 €"])
    assert "«€»" in notes  # the legend's texts are checked with the plate's


def _piazza(cfg):
    scene = Scene(Path("piazza.pdf"), 0, (0.0, 0.0, 120.0, 80.0),
                  [_fill(0, PAVED, box(0, 0, 120, 80)), _fill(1, BUILDING, box(40, 20, 80, 60))], {})
    return build_map(scene, cfg)


def test_an_unknown_map_scale_is_said_in_size_and_in_the_build_notes(italian, monkeypatch):
    cfg = load_config()
    cfg.map_scale = 0  # not in the file name nor on the page (P-02: OpenOrienteering Mapper exports)
    lines = describe_size(suggest_size(_piazza(cfg), cfg), cfg, 200.0, "")
    assert any(s.startswith("Non ho trovato la scala della mappa") and "--map-scale 4000" in s for s in lines)
    cfg.map_scale = 4000
    lines = describe_size(suggest_size(_piazza(cfg), cfg), cfg, 200.0, "")
    assert not any("Non ho trovato" in s for s in lines) and any(s.startswith("La mappa è 1:4000") for s in lines)
    cfg.map_scale = 0
    monkeypatch.setattr(describe, "summary_lines", lambda check: [])
    t = TactileModel(100, 100, 1.8, 1.0, [], box(0, 0, 100, 100), (0, 0, 100, 100))
    notes = notes_text(t, cfg, {"total_height_mm": 3.6, "ok": True}, "piazza.pdf", [], None, [])
    assert "la scala della mappa non è nota" in notes and "--map-scale" in notes


def _pdf(path, image_share=0.0, white_background=False, coloured=0):
    """A made-up A4 page: an image over ``image_share`` of its width and height, a white
    rectangle under it, and ``coloured`` small rectangles drawn in green."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    if white_background:
        page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
    if image_share:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
        pix.set_rect(pix.irect, (90, 140, 60))
        page.insert_image(pymupdf.Rect(0, 0, 595 * image_share, 842 * image_share), pixmap=pix)
    for i in range(coloured):
        x, y = 20 + (i % 50) * 11, 20 + (i // 50) * 11
        page.draw_rect(pymupdf.Rect(x, y, x + 8, y + 8), color=None, fill=(0.2, 0.6, 0.2))
    doc.save(path)
    return path


def test_a_picture_printed_to_pdf_is_known_for_what_it_is(tmp_path, italian):
    # X-01: Granaglione, printed through Foxit, is an image over 82 % of the page on a white rectangle
    assert image_only(_pdf(tmp_path / "foto.pdf", 0.9, white_background=True))
    assert image_only(_pdf(tmp_path / "cornice.pdf", 0.9, coloured=12))  # a frame and a title in colour on a picture
    assert image_only(_pdf(tmp_path / "solo.pdf", 0.9))
    assert not image_only(_pdf(tmp_path / "logo.pdf", 0.2, coloured=600))  # a vector map with a club logo
    assert not image_only(_pdf(tmp_path / "vettoriale.pdf", coloured=600))
    assert not image_only(_pdf(tmp_path / "disegnata.pdf", 0.9, coloured=PICTURE_FEW_SHAPES))  # drawn on a photo
    assert not image_only(_pdf(tmp_path / "logo_solo.pdf", 0.2, coloured=1))  # a logo and a drawing: not a picture
    with pytest.raises(ValueError, match="è un'immagine, non un disegno a linee"):
        load_scene(tmp_path / "foto.pdf")  # build says it too, not only the app


def test_a_wrong_page_a_password_or_not_a_pdf_get_a_message(tmp_path, italian, capsys):
    two = tmp_path / "due.pdf"
    doc = pymupdf.open()
    doc.new_page(), doc.new_page()
    doc.save(two)
    check_pdf(two, 1)  # --page counts from 0: 1 is the second page
    with pytest.raises(ValueError, match=r"La pagina 5 non c'è: il file ha 2 pagine, numerate da 0 a 1"):
        check_pdf(two, 5)
    locked = tmp_path / "chiuso.pdf"
    doc.save(locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="segreta", owner_pw="segreta")
    with pytest.raises(ValueError, match="chiuso.pdf è protetto da una password"):
        check_pdf(locked)
    with pytest.raises(ValueError, match="mappa.pdf è protetto da una password"):
        check_pdf(locked.read_bytes(), 0, "mappa.pdf")  # an upload in the app
    with pytest.raises(ValueError, match="Non riesco ad aprire foto.pdf"):
        check_pdf(b"%PDF-1.7 not really", 0, "foto.pdf")
    with pytest.raises(SystemExit):  # the command line says it, with no traceback (R1)
        main(["size", str(two), "--page", "5"])
    assert "Errore: La pagina 5 non c'è" in capsys.readouterr().err
    with pytest.raises(ValueError, match=r"Angoli del poligono: 300,300,310,310 mm sono fuori dalla pagina, che è 210 per 297 mm"):
        window_pt(pymupdf.Rect(0, 0, 595.28, 841.89), (300, 300, 310, 310))  # R4: in Italian, with the page size


def test_a_build_stopped_half_way_leaves_a_note_that_says_so(tmp_path, italian):
    out = tmp_path / "out"
    blank = tmp_path / "bianca.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(blank)
    with pytest.raises(ValueError):  # nothing drawn: the build stops at the scene
        build(BuildOptions(blank, out, validate=False))
    note = out / "COSTRUZIONE_NON_FINITA.txt"
    assert note.read_text(encoding="utf-8").startswith("Questa costruzione non è finita")


@pytest.mark.slow
def test_a_finished_build_takes_the_note_away_in_any_language(tmp_path, italian):
    out = tmp_path / "out"
    out.mkdir()
    (out / "BUILD_NOT_FINISHED.txt").write_text("an earlier build, in English, stopped", encoding="utf-8")
    build(BuildOptions(_pdf(tmp_path / "piazza.pdf", coloured=40), out, validate=False, width_mm=120.0))
    assert (out / "build_notes.txt").exists()
    assert not (out / "COSTRUZIONE_NON_FINITA.txt").exists() and not (out / "BUILD_NOT_FINISHED.txt").exists()
