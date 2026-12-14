"""The information in a box in a corner of large plates (8 December 2026: "vorrei che la tavoletta
delle informazioni nella mappa, che adesso occupa un'intera striscia, occupasse un riquadro, perchè
sennò nelle mappe grandi sprechiamo un sacco di spazio"; the plan: "Vai"). The title, the north,
the scale bar, the coordinates and the QR code go in one box, the map on all the rest of the plate;
a low line where the box meets the map; strips as before on plates narrower than info.box_from_mm."""

from dataclasses import replace
from pathlib import Path

import pytest
from sample_map import NAVILE
from shapely.geometry import box

from pdf_map_to_stl import describe, i18n
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import _hold_lines, notes_text, position_lines, short_text
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.model3d import TactileModel, box_corner, build_layers, info_box, margins
from pdf_map_to_stl.pieces import key_shape, plan, plan_for
from pdf_map_to_stl.pipeline import BuildOptions, plate_window
from pdf_map_to_stl.relief import Relief
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, Scene

PAVED, OPEN, BUILDING = (245, 220, 196), (254, 191, 80), (128, 128, 128)
MIDDLE = GeoPoint(150 * PT_TO_MM, 100 * PT_TO_MM, 44.4938, 11.3427)  # the middle of the made-up page
INFO_ROLES = ("braille", "letters", "north", "scale_bar", "qr", "qr_frame")


def _cfg(*overrides, settings=()):
    return load_config(settings=settings, overrides=overrides)


def _fill(seq, rgb, geom):
    x0, y0, x1, y1 = geom.bounds
    return Primitive(seq, "fill", rgb, geom, max(x1 - x0, y1 - y0) * PT_TO_MM)


def _plate(*overrides, geo=(MIDDLE,)):
    """A made-up map of 300 x 200 points, printed 300 mm wide (1 mm a point, 1 m on the ground a mm):
    paved, with open land all along its top and a building in the middle of its bottom; in Braille only."""
    cfg = _cfg("letters.show=braille", *overrides)
    prims = [_fill(0, PAVED, box(0, 0, 300, 200)), _fill(1, OPEN, box(0, 0, 300, 70)), _fill(2, BUILDING, box(120, 150, 180, 190))]
    scene = Scene(Path("piazza.pdf"), 0, (0.0, 0.0, 300.0, 200.0), prims, {})
    cfg.width_mm, cfg.map_scale = 300.0, 1000 / PT_TO_MM
    return build_layers(build_map(scene, cfg), cfg, None, "piazza grande 1:1000", geo), cfg


@pytest.fixture(scope="module")
def boxed():
    return _plate()


def test_large_plates_get_a_box_and_small_ones_keep_the_strips():
    cfg = _cfg()
    assert (cfg.info.layout, cfg.info.box_from_mm, cfg.info.corner) == ("auto", 250, "top_left")
    assert cfg.wants_box(340) and cfg.wants_box(250) and not cfg.wants_box(170)  # on 170 mm a sliver of map is left
    assert _cfg('info.layout="box"').wants_box(170) and not _cfg('info.layout="strip"').wants_box(1000)
    assert not _cfg('features.north_style="line"').wants_box(1000)  # the north line runs along the whole edge
    title, point = "bologna a3 1:1000", (MIDDLE,)
    assert info_box(cfg, 170, 170, title, point, None, 1.0) is None
    strip = margins(cfg, 340, title, point, None, 1.0)
    ib = info_box(cfg, 340, 340, title, point, None, 1.0)
    assert ib.margins.bar.metres == strip.bar.metres == 40  # the same scale bar as on the strip
    assert len(ib.margins.title_lines) <= cfg.info.box_title_lines and ib.margins.qr and ib.margins.bar_letters is not None  # its distance in letters too
    assert ib.width <= 170 and ib.height <= 170 and not ib.margins.second_north  # one north symbol: one place
    assert ib.width * ib.height < 340 * (strip.top + strip.bottom) * 0.6  # much less room than the strips
    assert info_box(_cfg("info.box_width_mm=200"), 340, 340, title, point, None, 1.0).width == 200
    assert info_box(cfg, 340, 340, title, point, (0, 0, 10, 10), 1.0) is None  # a test tile has nothing
    nothing = _cfg("features.north_symbol=false", "features.scale_bar=false")
    assert info_box(nothing, 340, 340, "", (), None, 1.0) is None  # nothing to put in it: the map fills the plate
    assert info_box(cfg, 340, 60, title, point, None, 1.0) is None  # more than half the map high: strips


def test_the_box_goes_to_the_next_corner_free_of_points():
    cfg = _cfg()
    ib = info_box(cfg, 340, 340, "bologna", (), None, 1.0)
    w, h = ib.width, ib.height
    assert box_corner(cfg, 340, 340, ib) == ("top_left", (0, 340 - h, w, 340))
    corner, rect = box_corner(cfg, 340, 340, ib, [(10, 330)])  # a point under the box at the top left
    assert corner == "top_right" and rect == pytest.approx((340 - w, 340 - h, 340, 340))
    assert box_corner(_cfg('info.corner="bottom_right"'), 340, 340, ib)[0] == "bottom_right"
    assert box_corner(cfg, 340, 340, ib, [(10, 330), (330, 330), (10, 10), (330, 10)]) is None  # strips


def test_the_map_wraps_round_the_box_and_the_plate_has_no_strips(boxed):
    t, _ = boxed
    b = t.info_box
    assert b["corner"] == "top_left" and b["x_mm"] == 0 and b["y_mm"] + b["h_mm"] == pytest.approx(200)
    assert (t.width_mm, t.height_mm) == (300, 200) and t.map_box == (0, 0, 300, 200)  # no margins
    inside = box(b["x_mm"], b["y_mm"], b["x_mm"] + b["w_mm"], b["y_mm"] + b["h_mm"])
    for lyr in t.layers:
        if lyr.role in ("terrain", "object", "texture", "groove", "domes") and lyr.on != "north":
            assert lyr.geom.intersection(inside.buffer(-0.01)).area < 1e-6, lyr.cls  # nothing of the map under it
        elif lyr.role in INFO_ROLES:
            assert inside.buffer(1e-6).contains(lyr.geom), lyr.cls  # all of the information in it
    field = next(lyr for lyr in t.layers if lyr.cls == "open_land")  # along the top, beside the box and under it
    assert field.geom.bounds[2] == pytest.approx(300) and field.geom.area == pytest.approx(300 * 70 - b["w_mm"] * min(70, b["h_mm"]), rel=0.02)
    edge = next(lyr for lyr in t.layers if lyr.cls == "map edge")  # the low line, inside the box, on its two sides on the map
    assert inside.buffer(0.02).contains(edge.geom) and edge.height_mm == 1.2
    right, low = box(b["w_mm"] - 1.5, b["y_mm"], b["w_mm"], 200), box(0, b["y_mm"], b["w_mm"], b["y_mm"] + 1.5)  # 1.5 mm wide
    assert edge.geom.symmetric_difference(right.union(low)).area < 3  # and 0.01 mm into the map (model3d.DRAPE_OVERLAP_MM)
    assert t.title == "piazza grande / 1:1000" and t.qr and t.scale_bar["where"] == "under_title"
    north = next(lyr for lyr in t.layers if lyr.cls == "north")
    assert north.geom.bounds[2] == pytest.approx(b["w_mm"] - 5, abs=1)  # the rose at the box's top right
    assert t.positions[0]["x_mm"] == 150 and t.positions[0]["y_mm"] == 100  # the map did not move


def test_strips_as_before_where_asked(boxed):
    t, _ = _plate('info.layout="strip"')
    assert not t.info_box and t.height_mm > 200 and t.map_box[3] < t.height_mm  # a margin above the map (and none below: 14 December 2026)
    assert not any(lyr.geom.intersection(box(0, t.map_box[1], 300, t.map_box[3])).area > 1
                   for lyr in t.layers if lyr.role in INFO_ROLES)


def test_cuts_and_keys_keep_off_the_box():
    cfg = _cfg("size.bed_mm=180", "pieces.joint=keys")
    whole = [box(0, 150, 160, 200)]
    p = plan(300, 200, cfg, whole=whole)  # 2 x 2 pieces of at most 170: the cut at 150 would cross the box
    assert p.xs[1] == pytest.approx(160) and p.moved and not p.crossing
    assert p.keys and not any(whole[0].intersects(key_shape(cfg, k.x, k.y, k.axis)) for k in p.keys)
    t = TactileModel(300, 200, 1.8, 1.0, [], box(0, 0, 300, 200), (0, 0, 300, 200),
                     info_box={"corner": "top_left", "x_mm": 0, "y_mm": 150, "w_mm": 160, "h_mm": 50})
    assert plan_for(t, cfg).xs[1] == pytest.approx(160)
    assert plan(300, 200, cfg).xs[1] == 150  # without a box, where it was
    tabs = plan(300, 200, _cfg("size.bed_mm=180"), whole=whole)
    assert tabs.joints and not any(whole[0].intersects(j.hole) for j in tabs.joints)


def test_the_reader_is_told_where_the_box_is_and_what_is_in_it(boxed, monkeypatch):
    t, cfg = boxed
    i18n.set_language("it")
    hold = _hold_lines(cfg, t)
    assert ("Un riquadro nell'angolo in alto a sinistra contiene il titolo, la rosa dei venti, la barra della scala "
            "e il QR code; la mappa occupa tutto il resto della tavoletta.") in hold
    assert "Una linea in rilievo separa il riquadro dalla mappa." in hold
    assert any(s.startswith("In alto a destra nel riquadro c'è una rosa dei venti") for s in hold)
    assert any(s.startswith("Il titolo in Braille è in alto a sinistra nel riquadro, su 2 righe") for s in hold)
    assert not any("margine" in s or s.startswith("In alto a destra c'è") for s in hold)
    where = position_lines(t, cfg)
    asked = replace(cfg, position=replace(cfg.position, coordinates=True))  # on the plate only where asked (14 December 2026)
    assert any("nella parte bassa del riquadro" in s for s in position_lines(t, asked))
    assert not any("parte bassa" in s for s in where) and any(s.endswith("E.") and "44," in s for s in where) and any(s.startswith("Un QR code a sinistra del simbolo del nord") for s in where)
    short = short_text(t, replace(cfg, description=replace(cfg.description, style="short")))
    assert "Tienila con il riquadro della stella in alto a sinistra: la punta in alto della stella indica il nord." in short
    assert "Il cono è il posto che apre il QR code, a sinistra del simbolo del nord." in short and "Le sue coordinate: 44," in short and "In basso" not in short
    monkeypatch.setattr(describe, "summary_lines", lambda check: [])  # the tactile check is not what is tried here
    notes = notes_text(t, cfg, {"total_height_mm": 3.6, "ok": True}, "piazza.pdf", [], None, [], [])
    b = t.info_box
    assert f"Il riquadro delle informazioni è di {b['w_mm']:.0f} per {b['h_mm']:.0f} mm, nell'angolo in alto a sinistra (info.layout)" in notes
    i18n.set_language("en")
    try:
        assert "A raised line parts the box from the map." in _hold_lines(cfg, t)
        assert any(s.startswith("A box in the corner at the top left holds the title, the compass rose") for s in _hold_lines(cfg, t))
    finally:
        i18n.set_language("it")


def test_on_a_plate_with_strips_the_reader_hears_what_he_heard_before():
    t, cfg = _plate('info.layout="strip"')
    hold = _hold_lines(cfg, t)
    assert not any("riquadro" in s for s in hold)
    assert "Una linea in rilievo segna dove finisce la mappa." in hold


def test_a_fixed_plate_with_a_box_shows_the_map_on_all_of_it():
    cfg = _cfg()
    cfg.map_scale = 5000.0
    o = BuildOptions(NAVILE, Path("x"), plate_mm=(340.0, 340.0), scale=1000.0, title="navile")
    x0, y0, x1, y1 = plate_window(o, cfg)
    assert (x1 - x0, y1 - y0) == pytest.approx((68, 68))  # 340 mm at 1:1000 of a 1:5000 map: the whole plate
    x0, y0, x1, y1 = plate_window(replace(o, plate_mm=(170.0, 170.0)), cfg)
    assert x1 - x0 == pytest.approx(34) and y1 - y0 < 34 - 5  # the strips take their part of a small plate


def test_the_settings_are_checked():
    for bad in ('info.layout="corner"', 'info.corner="middle"', "info.box_from_mm=-1", "info.box_title_lines=0"):
        with pytest.raises(ValueError, match="info"):
            _cfg(bad)


def test_slopes_stay_where_they_are_on_a_plate_with_a_qr_code():
    """The QR code's drawing used the names of the map's corner (x0, y0) for its own: the slopes, put
    on the plate after it, moved by as much as the code was from the map's corner (seen 8 December 2026)."""
    cfg = _cfg()
    prims = [_fill(0, PAVED, box(0, 0, 300, 200))]
    scene = Scene(Path("piazza.pdf"), 0, (0.0, 0.0, 300.0, 200.0), prims, {})
    cfg.width_mm, cfg.map_scale = 300.0, 1000 / PT_TO_MM
    hill = Relief(bands=[(box(200, 120, 280, 190), 1)])
    t = build_layers(build_map(scene, cfg), cfg, None, "piazza", (MIDDLE,), relief=hill)
    assert t.qr and t.info_box and len(t.relief) == 1
    assert t.relief[0][0].bounds == pytest.approx((200, 10, 280, 80))  # 1 mm a point, y up from the bottom
