"""A plate larger than the printer's bed comes out in pieces that each fit it, with a picture of
the chosen part of the map (7 December 2026: "dare la dimensione dell'area che si vuole
renderizzare 3D ma allo stesso tempo l'area di stampa (così da avere già i modelli divisi)";
"avere nella cartella di output anche l'immagine del ritaglio stampato 3D"), held together by
tabs like swallows' tails (tests/test_after_the_event.py). And files with too many triangles, in as
many as it takes (14 December 2026: "dovrebbe tagliare non in due ma in "n" tavole se necessario")."""

from pathlib import Path

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM
from shapely.geometry import Point, box
from test_last_print import _meadow

from pdf_map_to_stl import i18n
from pdf_map_to_stl.app import build_options, export_top
from pdf_map_to_stl.config import load_config, settings_dict, to_toml
from pdf_map_to_stl.describe import pieces_notes, pieces_reader_line, relief_lines
from pdf_map_to_stl.legend import _layout
from pdf_map_to_stl.model3d import Layer, build_solid, split_within
from pdf_map_to_stl.pieces import grid, label_shape, one_more, plan, usable_bed
from pdf_map_to_stl.pipeline import BuildOptions, build, output_files, write_model


def _cfg(*overrides):
    return load_config(overrides=overrides)


def test_a_plate_larger_than_the_bed_comes_out_in_equal_pieces_that_fit():
    cfg = _cfg("size.bed_mm=180")
    assert usable_bed(cfg) == (170, 170)  # 5 mm free on each side (pieces.margin_mm)
    p = plan(300, 260, cfg)
    assert (p.rows, p.columns) == (2, 2) and [q.name for q in p.pieces] == ["A1", "A2", "B1", "B2"]
    a1, b2 = p.pieces[0].box, p.pieces[3].box
    assert a1 == pytest.approx((0, 130, 150, 260)) and b2 == pytest.approx((150, 0, 300, 130))  # A1 top left, B2 bottom right
    assert all(max(q.size) <= 170 for q in p.pieces)
    assert plan(170, 170, cfg) is None  # it fits: one piece
    assert plan(300, 260, _cfg("size.bed_mm=180", "pieces.enabled=false")) is None


def test_the_bed_is_turned_when_that_makes_fewer_pieces():
    cfg = _cfg("size.bed_mm=[300, 200]", "pieces.margin_mm=0")
    assert cfg.size.bed == (300, 200)
    assert plan(190, 290, cfg) is None  # turned, the plate fits
    cols, rows, w, h = grid(400, 280, usable_bed(cfg))
    assert (cols, rows, w, h) == (2, 1, 200, 300)  # 2 pieces turned, instead of 2 x 2 as it is
    with pytest.raises(ValueError, match="bed_mm"):
        _cfg('size.bed_mm="large"')
    toml = to_toml({"size": settings_dict(cfg)["size"]})
    assert "bed_mm = [300.0, 200.0]" in toml


def test_a_cut_moves_off_the_braille_and_says_so_when_it_cannot():
    dots = Layer("braille", "braille", 0.6, Point(149, 250).buffer(0.75).union(Point(151.5, 250).buffer(0.75)))
    cfg = _cfg("size.bed_mm=180")
    p = plan(300, 260, cfg, [dots])
    x = p.xs[1]
    assert x != 150 and not 147.75 < x < 152.75 and abs(x - 150) <= cfg.pieces.move_mm  # half a mm off the cell
    assert p.moved and p.moved[0]["axis"] == "x" and not p.crossing
    wide = Layer("scale bar", "scale_bar", 0.6, box(100, 240, 200, 245))  # nothing free within 15 mm
    q = plan(300, 260, cfg, [wide])
    assert q.xs[1] == 150 and q.crossing == [{"axis": "x", "at_mm": 150.0}]


def test_each_name_is_cut_under_its_piece_mirrored():
    cfg = _cfg("size.bed_mm=180")
    p = plan(300, 260, cfg)
    shape = label_shape(p.pieces[0], cfg)
    cx, cy = 75, 195
    assert shape.centroid.distance(Point(cx, cy)) < cfg.pieces.label_mm
    x0, y0, x1, y1 = shape.bounds
    assert y1 - y0 == pytest.approx(cfg.pieces.label_mm, abs=0.01)
    # Mirrored: the "1" (a single upright stroke) is on the left, where the "A" would be when read from above.
    left = shape.intersection(box(x0, y0, (x0 + x1) / 2, y1)).area
    right = shape.intersection(box((x0 + x1) / 2, y0, x1, y1)).area
    assert left < right
    assert label_shape(type(p.pieces[0])("A1", (0, 0, 20, 20)), cfg) is None  # too small for its name


@pytest.mark.slow
def test_the_pieces_are_closed_files_with_their_names_underneath(tmp_path):
    t = _meadow()  # 100 x 100 mm
    cfg = _cfg("size.bed_mm=70", "pieces.margin_mm=5")
    r = write_model(t, tmp_path, "model", cfg)
    assert r["files"] == ["model_A1.stl", "model_A2.stl", "model_B1.stl", "model_B2.stl"]
    assert not (tmp_path / "model.stl").exists()
    assert r["open_edges"] == 0 and all(f["open_edges"] == 0 and f["genus"] == 0 for f in r["pieces"]["files"])
    a1 = next(f for f in r["pieces"]["files"] if f["name"] == "A1")
    assert a1["bounds_mm"][0] == pytest.approx(0)  # the cut is at 50, its tabs go 6 mm into the piece under it
    assert a1["bounds_mm"][1] == pytest.approx(50 - cfg.pieces.joint_mm, abs=0.01)
    whole = write_model(t, tmp_path, "model", _cfg())
    assert whole["files"] == ["model.stl"] and not list(tmp_path.glob("model_*.stl"))  # no pieces of before
    assert whole["volume_mm3"] > r["volume_mm3"]  # the names are cut out of the pieces


def test_the_reader_is_told_in_one_line_and_the_printer_everything():
    i18n.set_language("it")
    cfg = _cfg("size.bed_mm=180")
    p = {**plan(300, 260, cfg).as_dict(), "label": True, "move_mm": 15,
         "files": [{"name": n, "file": f"model_{n}.stl", "size_mm": [150, 130]} for n in ("A1", "A2", "B1", "B2")]}
    assert pieces_reader_line(p) == ["La tavoletta è in 4 pezzi da accostare: 2 righe da 2."]
    assert pieces_reader_line({**p, "rows": 1, "columns": 4}) == ["La tavoletta è in 4 pezzi da accostare, uno accanto all'altro."]
    notes = "\n".join(pieces_notes(p))
    assert "180 per 180 mm" in notes and "170 per 170 mm" in notes and "- A1: 150 per 130 mm, model_A1.stl" in notes
    assert "inciso" in notes and pieces_reader_line(None) == []


def test_slopes_are_said_in_round_numbers_to_the_reader_and_in_full_in_the_notes():
    i18n.set_language("it")

    class Relief:
        levels, ticks, note, asked_mm = 3, 4, "", 0.0

    class Surface:
        top = 11.4752

    class Model:
        relief, surface = [(box(0, 0, 1, 1), 0.0)], Surface()

    cfg = _cfg()
    reader = " ".join(relief_lines(Relief(), cfg, Model()))
    notes = " ".join(relief_lines(Relief(), cfg, Model(), notes=True))
    assert "11,5 mm" in reader and "relief." not in reader and "relief_levels.png" not in reader and "trattini" not in reader
    assert "11,48 mm" in notes and "relief.step_mm" in notes and "4 trattini" in notes and "4,8 mm" in notes

    class Flat:
        relief, surface = [], None

    assert relief_lines(Relief(), cfg, Flat()) == []  # slopes not shown: nothing for the reader
    assert relief_lines(Relief(), cfg, Flat(), notes=True)


def test_the_app_sends_the_bed_and_puts_the_pieces_and_the_crop_on_top(tmp_path):
    o = build_options(Path("map.pdf"), {"bed": [180, 180], "crop": [0, 0, 10, 10]}, tmp_path)
    assert "size.bed_mm=[180, 180]" in o.overrides
    assert all(export_top(n) for n in ("model.stl", "model_A1.stl", "model_C12.stl", "model_1.stl", "legend_A1.stl",
                                       "ritaglio.png", "crop.png", "description.txt"))
    assert not any(export_top(n) for n in ("relief_preview.png", "build_notes.txt", "legend_preview.png"))


@pytest.mark.slow
def test_a_real_map_in_pieces_with_its_crop_picture(tmp_path):
    r = build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False,
                           overrides=("size.bed_mm=100", "output.language=it")))
    p = r["pieces"]
    assert p and len(p["files"]) == p["rows"] * p["columns"] >= 2 and r["stl"]["open_edges"] == 0
    assert all((tmp_path / f["file"]).exists() for f in p["files"])
    assert (tmp_path / "parts" / "A1" / "00_base.stl").exists() and (tmp_path / "parts" / "A1" / "README.txt").exists()
    crop = tmp_path / "ritaglio.png"
    assert r["crop_image"] == "ritaglio.png" and crop.exists()
    from PIL import Image

    with Image.open(crop) as img:
        w, h = img.size
    assert max(w, h) == pytest.approx(3000, abs=2) and w / h == pytest.approx((CROP_MM[2] - CROP_MM[0]) / (CROP_MM[3] - CROP_MM[1]), rel=0.02)
    notes = (tmp_path / "build_notes.txt").read_text(encoding="utf-8")
    assert "PEZZI" in notes
    assert "pezzi da accostare" in (tmp_path / "description.txt").read_text(encoding="utf-8")
    assert p["joints"] and "keys" not in r  # tabs: nothing to print apart
    assert "a coda di rondine" in notes and "linguett" not in (tmp_path / "description.txt").read_text(encoding="utf-8")
    assert "chiavett" not in (tmp_path / "description.txt").read_text(encoding="utf-8")  # less is more


def test_a_plate_with_too_many_triangles_is_divided_in_as_many_files_as_it_takes():
    t = _meadow()
    whole = build_solid(t)
    sides = lambda p: (p.bounding_box()[3] - p.bounding_box()[0], p.bounding_box()[4] - p.bounding_box()[1])
    parts = split_within(whole, whole.num_tri() // 2)  # two files would not do: the meadow is all in one corner
    assert len(parts) > 3 and all(p.num_tri() <= whole.num_tri() // 2 or max(sides(p)) < 40 for p in parts)
    assert sum(p.volume() for p in parts) == pytest.approx(whole.volume(), rel=1e-6)
    assert all(p.genus() == 0 and len(p.decompose()) == 1 for p in parts)
    assert len(split_within(whole, whole.num_tri())) == 1
    small = split_within(whole, 10)  # never down to crumbs, however many triangles are left
    assert all(max(sides(p)) >= 20 - 1e-6 for p in small)


@pytest.mark.slow
def test_the_files_of_a_divided_plate(tmp_path):
    i18n.set_language("it")
    t = _meadow()
    least = write_model(t, tmp_path, "model", _cfg("output.max_triangles=1"))["definition"]["triangles"]  # the coarsest it gets
    r = write_model(t, tmp_path, "model", _cfg(f"output.max_triangles={least // 3}"))
    assert len(r["files"]) > 3 and r["files"] == [f"model_{i}.stl" for i in range(1, len(r["files"]) + 1)]
    assert all((tmp_path / f).exists() for f in r["files"]) and not (tmp_path / "model.stl").exists() and r["open_edges"] == 0
    line = output_files(r)[0]
    assert f"model_1.stl … {r['files'][-1]}" in line and f"in {len(r['files'])} file" in line
    one = write_model(t, tmp_path, "model", _cfg(f"output.max_triangles={least // 3}", "output.split_over_max=false"))
    assert one["files"] == ["model.stl"]


@pytest.mark.slow
def test_a_plate_in_pieces_is_cut_in_more_pieces_where_one_is_too_heavy(tmp_path):
    i18n.set_language("it")
    t, bed = _meadow(), "size.bed_mm=70"  # 2 x 2 pieces of 50 mm
    cfg = _cfg(bed, "pieces.joints_per_cut=1", "pieces.joint_mm=3")
    least = write_model(t, tmp_path, "model", _cfg(bed, "pieces.joints_per_cut=1", "pieces.joint_mm=3", "output.max_triangles=1",
                                                   "output.split_over_max=false"))["definition"]["triangles"]
    p = plan(120, 100, cfg)
    assert (p.columns, p.rows) == (2, 2) and one_more(p) == (3, 2)  # across the longer side of its pieces
    assert one_more(plan(120, 100, cfg, least=(3, 2))) is None  # 40 mm: smaller would be hard to put together
    r = write_model(t, tmp_path, "model", _cfg(bed, "pieces.joints_per_cut=1", "pieces.joint_mm=3", f"output.max_triangles={least}"))
    assert len(r["files"]) == 4 and r["pieces"]["bed_asks"] == 4
    notes = "\n".join(pieces_notes({**r["pieces"], "bed_asks": 2, "max_triangles": 1000}))
    assert "In 4 pezzi invece dei 2" in notes


def test_the_legend_wraps_into_columns_to_fit_the_bed_instead_of_being_cut():
    cfg, small = _cfg(), _cfg("size.bed_mm=180")  # bed 256 (legend up to 200 mm), A1 mini (170 mm)
    labels = []
    while _layout(labels, cfg, "Legenda").height <= 170:
        labels.append(f"voce {len(labels) + 1}")
    tall = _layout(labels, cfg, "Legenda")
    assert 170 < tall.height <= 200 and tall.cols == 1
    fitted = _layout(labels, small, "Legenda")
    assert fitted.height <= 170 and fitted.cols == 2
    assert _layout(labels, _cfg("size.bed_mm=180", "pieces.enabled=false"), "Legenda").height == pytest.approx(tall.height)
