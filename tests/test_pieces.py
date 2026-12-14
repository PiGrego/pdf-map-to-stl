"""A plate larger than the printer's bed comes out in pieces that each fit it, with a picture of
the chosen part of the map (7 December 2026: "dare la dimensione dell'area che si vuole
renderizzare 3D ma allo stesso tempo l'area di stampa (così da avere già i modelli divisi)";
"avere nella cartella di output anche l'immagine del ritaglio stampato 3D"), held together by
tabs like swallows' tails (tests/test_after_the_event.py), or by
butterfly keys ("il top sarebbe una feature negativa tra pezzi, e poi stampo la "chiavetta" che li
collega"; "basterebbe un incavo di 0.6"; "un decimo di millimetro va bene")."""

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
from pdf_map_to_stl.model3d import Layer, TactileModel, build_solid
from pdf_map_to_stl.pieces import (
    carve,
    cut,
    grid,
    key_shape,
    key_thickness,
    keys_solid,
    label_shape,
    plan,
    plan_for,
    usable_bed,
)
from pdf_map_to_stl.pipeline import BuildOptions, build, output_files, write_model
from pdf_map_to_stl.preview import bow_tie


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
        levels, ticks, note = 3, 4, ""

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
                                       "ritaglio.png", "crop.png", "description.txt", "chiavette.stl", "keys.stl"))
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
    assert p["joints"] and not r["keys"] and not (tmp_path / "chiavette.stl").exists()  # tabs: nothing to print apart
    assert "a coda di rondine" in notes and "linguett" not in (tmp_path / "description.txt").read_text(encoding="utf-8")
    assert "chiavett" not in (tmp_path / "description.txt").read_text(encoding="utf-8")  # less is more


def _key_cfg(*overrides):
    return _cfg("size.bed_mm=180", "pieces.joint=keys", *overrides)  # a choice: the tabs since 14 December 2026


def test_two_keys_sit_across_each_cut_away_from_the_corners_and_the_names():
    cfg = _key_cfg()
    p = plan(300, 260, cfg)
    assert len(p.keys) == 8 and not p.keys_missing  # 4 edges two pieces share, 2 keys each
    boxes = {q.name: box(*q.box) for q in p.pieces}
    names = [label_shape(q, cfg) for q in p.pieces]
    for k in p.keys:
        pocket = key_shape(cfg, k.x, k.y, k.axis)
        on_cut = k.x if k.axis == "x" else k.y
        assert on_cut in (p.xs[1], p.ys[1])  # the middle of the key is on the cut
        a, b = (boxes[n] for n in k.between)
        assert a.intersection(pocket).area == pytest.approx(b.intersection(pocket).area)  # half in each piece
        corners = [Point(c) for q in (a, b) for c in q.exterior.coords]
        assert min(Point(k.x, k.y).distance(c) for c in corners) >= cfg.pieces.key_edge_mm - 1e-9
        assert not any(pocket.intersects(n) for n in names)
    a1_a2 = sorted(k.y for k in p.keys if k.between == ("A1", "A2"))
    assert a1_a2 == pytest.approx([130 + 130 / 4, 130 + 3 * 130 / 4])  # spread along the edge
    assert not plan(300, 260, _key_cfg("pieces.joint=none")).keys
    assert len(plan(300, 260, _key_cfg("pieces.keys_per_cut=1")).keys) == 4


def test_a_key_moves_off_the_braille_and_stays_off_water_that_would_be_too_thin():
    cfg = _key_cfg()
    dots = Layer("braille", "braille", 0.6, Point(150, 227.5).buffer(0.75))  # where a key would be
    p = plan(300, 260, cfg, [dots])
    key = max((k for k in p.keys if k.between == ("A1", "A2")), key=lambda k: k.y)
    assert key.y != 227.5 and not key_shape(cfg, key.x, key.y, "x").intersects(dots.geom.buffer(0.5))
    water = Layer("water", "terrain", -0.6, box(0, 0, 300, 260))  # cut 0.6 from the top of 1.8: 0.6 left over a pocket
    assert len(plan(300, 260, cfg, [water]).keys) == 8
    deep = Layer("pond", "terrain", -1.2, box(0, 0, 300, 260))  # cut 1.2: nothing would be left over a pocket
    q = plan(300, 260, cfg, [deep])
    assert not q.keys and len(q.keys_missing) == 4 and q.keys_missing[0] == {"between": ["A1", "A2"], "placed": 0, "wanted": 2}


def test_a_key_is_its_pocket_less_the_gap_and_never_stands_out_under_the_plate():
    cfg = _key_cfg()
    pocket, key = key_shape(cfg), key_shape(cfg, gap=0.1)
    assert pocket.area == pytest.approx(16 * (10 + 6) / 2)  # 16 mm long, 10 at the ends, 6 in the middle
    assert pocket.contains(key) and key.buffer(0.1, join_style="mitre").symmetric_difference(pocket).area < 0.01
    assert key_thickness(cfg) == pytest.approx(0.48)  # 0.6 - 0.1, in whole layers of 0.12, rounded down
    assert key_thickness(_key_cfg("pieces.key_gap_mm=0.2")) == pytest.approx(0.36)
    solid = keys_solid(8, cfg)
    x0, _, z0, x1, _, z1 = solid.bounding_box()
    assert len(solid.decompose()) == 8 and z0 == 0 and z1 == pytest.approx(0.48) and x1 - x0 <= usable_bed(cfg)[0]
    with pytest.raises(ValueError, match="key_waist_mm"):
        _key_cfg("pieces.key_waist_mm=12")
    with pytest.raises(ValueError, match="key_gap_mm"):
        _key_cfg("pieces.key_gap_mm=0.6")


def test_the_pockets_are_cut_from_below_and_leave_0_6_mm_under_the_water():
    cfg = _key_cfg()
    water = Layer("water", "terrain", -0.6, box(100, 0, 200, 260))  # the upright cut at x 150 runs under it
    t = TactileModel(300, 260, 1.8, 1.0, [water], box(0, 0, 300, 260), (0, 0, 300, 260), printer=cfg.printer)
    p = plan_for(t, cfg)
    assert len(p.keys) == 8 and any(water.geom.contains(Point(k.x, k.y)) for k in p.keys)
    solid = build_solid(t)
    carved = carve(solid, p, cfg)
    pockets = 8 * key_shape(cfg).area
    assert solid.slice(0.3).area() - carved.slice(0.3).area() == pytest.approx(pockets)  # open from below
    assert solid.slice(0.9).area() == pytest.approx(carved.slice(0.9).area())  # closed from 0.6 up to the water's floor (1.2)
    assert solid.volume() - carved.volume() == pytest.approx(pockets * 0.6)
    assert all(q.genus() == 0 and len(q.decompose()) == 1 for q in cut(carved, p))  # each piece one closed body
    top = solid.trim_by_plane((0, 0, 1), 1.0)  # a part above the pockets stays as it is
    assert carve(top, p, cfg).volume() == pytest.approx(top.volume())


def test_the_notes_say_how_many_keys_to_print_and_where_and_the_pictures_show_them():
    i18n.set_language("it")
    cfg = _key_cfg()
    p = {**plan(300, 260, cfg).as_dict(), "label": True, "move_mm": 15,
         "files": [{"name": n, "file": f"model_{n}.stl", "size_mm": [150, 130]} for n in ("A1", "A2", "B1", "B2")]}
    notes = "\n".join(pieces_notes(p))
    assert "Stampa chiavette.stl: 8 chiavette" in notes and "spesse 0,48 mm" in notes and "0,1 mm più piccole" in notes
    assert "- tra A1 e A2 (taglio verticale a x 150,0 mm): a y 162,5 e 227,5 mm" in notes
    assert "- tra A1 e B1 (taglio orizzontale a y 130,0 mm): a x 37,5 e 112,5 mm" in notes
    assert "faccia in giù" in notes and "farfalle" in notes
    assert any("chiavette.stl: le 8 chiavette" in line for line in output_files({"pieces": p, "files": ["model_A1.stl"]}, 8))
    across = next(k for k in p["keys"] if k["axis"] == "y")
    xs, ys = zip(*bow_tie(across, p["key"]))
    assert max(ys) - min(ys) == pytest.approx(16) and max(xs) - min(xs) == pytest.approx(10)  # turned on a cut across
    deep = Layer("pond", "terrain", -1.2, box(0, 0, 300, 260))
    none = {**plan(300, 260, cfg, [deep]).as_dict(), "files": []}
    assert "Nessuna chiavetta" in "\n".join(pieces_notes(none))


def test_the_legend_wraps_into_columns_to_fit_the_bed_instead_of_being_cut():
    cfg, small = _cfg(), _key_cfg()  # bed 256 (legend up to 200 mm), A1 mini (170 mm)
    labels = []
    while _layout(labels, cfg, "Legenda").height <= 170:
        labels.append(f"voce {len(labels) + 1}")
    tall = _layout(labels, cfg, "Legenda")
    assert 170 < tall.height <= 200 and tall.cols == 1
    fitted = _layout(labels, small, "Legenda")
    assert fitted.height <= 170 and fitted.cols == 2
    assert _layout(labels, _key_cfg("pieces.enabled=false"), "Legenda").height == pytest.approx(tall.height)
