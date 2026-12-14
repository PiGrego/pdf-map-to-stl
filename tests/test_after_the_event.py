"""What Gregorio asked for on 14 December 2026, after the plates of the event: slopes with no teeth, what
grows told from what people built, patterns more open on wide areas, higher frames, pieces held together
by tabs like swallows' tails, and the cone and the QR code on a plate by default."""

import math
from pathlib import Path

import numpy as np
import pytest
from manifold3d import Manifold
from sample_map import NAVILE
from shapely.geometry import Point, box
from shapely.ops import unary_union

from pdf_map_to_stl import i18n, letters
from pdf_map_to_stl.app import build_options
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import pieces_notes
from pdf_map_to_stl.geo import GeoPoint, on_earth
from pdf_map_to_stl.model3d import (
    Layer,
    TactileModel,
    _bodies,
    build_layers,
    build_solid,
    drape,
    margins,
    place_texture,
    printable_mesh,
)
from pdf_map_to_stl.parts import build_parts
from pdf_map_to_stl.pieces import cut, joint_shape, piece_bed, piece_outline, plan, plan_for
from pdf_map_to_stl.pipeline import (
    BuildOptions,
    _off,
    build,
    map_centre,
    short_name,
    wants_auto_point,
)
from pdf_map_to_stl.relief import smooth_surface
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, Scene


@pytest.fixture(autouse=True)
def italian():
    i18n.set_language("it")


# ---------------------------------------------------------------- slopes ("mesh con molti problemi, vedi giardini")
# A canal 4 mm wide along a contour line: the ground beside it 4.8 mm higher at once.
CANAL = box(0, 28, 80, 32)
BANDS = [(box(0, 0, 80, 33), 0.0), (box(0, 33, 80, 60), 4.8)]
MAP = box(0, 0, 80, 60)


def _surface(bank):
    return smooth_surface(BANDS, MAP, CANAL, round_mm=4.0, bank_mm=bank)


def test_beside_a_canal_the_ground_rises_in_a_bank_not_in_a_cliff():
    x = np.full(200, 40.0)
    y = np.linspace(32, 45, 200)
    cliff, bank = (np.diff(_surface(b).at(x, y)).max() / (y[1] - y[0]) for b in (0.0, 4.0))
    assert cliff > 4 and bank < 2.5  # mm up for each mm along
    s = _surface(4.0)
    edge = s.at(np.linspace(1, 79, 400), np.full(400, 32.0))
    assert np.ptp(edge) < 0.01  # the edge of the water is level: it was the teeth of a saw
    assert float(s.at([40.0], [50.0])[0]) == pytest.approx(4.8, abs=0.1)  # and the ground gets where it was


def test_the_model_follows_the_ground_with_small_triangles_only_where_it_bends():
    s = _surface(4.0)
    plate = Manifold.cube((80, 60, 2))
    d = drape(plate, s)
    assert d.genus() == 0 and len(d.decompose()) == 1 and d.num_tri() < 12_000  # 1 mm triangles all over were 20 000 and more
    v = np.asarray(d.to_mesh().vert_properties)[:, :3]
    tri = np.asarray(d.to_mesh().tri_verts)
    top = v[tri][(v[tri][:, :, 2] > 1.9).all(axis=1)]
    top = top[np.cross(top[:, 1] - top[:, 0], top[:, 2] - top[:, 0])[:, 2] > 1e-3]  # not the upright sides
    for w in ((1 / 3, 1 / 3, 1 / 3), (0.5, 0.5, 0), (0, 0.5, 0.5), (0.5, 0, 0.5)):  # inside the triangles and on their sides
        p = np.tensordot(top, np.array(w), axes=(1, 0))
        assert np.abs(p[:, 2] - 2 - s.at(p[:, 0], p[:, 1])).max() < 0.12  # a printed layer


def test_no_specks_are_left_in_a_file():
    plate, speck = Manifold.cube((10, 10, 2)), Manifold.cube((0.001, 0.02, 0.2)).translate((20, 0, 0))
    assert len(_bodies(Manifold.compose([plate, speck])).decompose()) == 1
    assert len(printable_mesh(Manifold.compose([plate, speck]))[0].decompose()) == 1


# ---------------------------------------------------------------- what grows and what people built
def test_vegetation_nobody_crosses_is_not_a_forbidden_area_on_the_maps_of_bologna():
    cfg = load_config()
    mine = {r.rgb: r.cls for r in cfg.rules if r.maker and r.kind == "fill"}
    assert mine[(58, 242, 22)] == mine[(31, 127, 11)] == "forbidden_plants"  # it was forbidden: the same under the finger
    assert mine[(158, 186, 29)] == mine[(229, 127, 255)] == "forbidden"
    assert next(r.cls for r in cfg.rules if r.maker and r.kind == "stroke" and r.rgb == (31, 127, 11)) == "hedge"


def test_the_white_disc_of_a_tree_is_no_bit_of_forest(tmp_path):
    import pymupdf

    from pdf_map_to_stl.compose import build_map
    from pdf_map_to_stl.scene import load_scene
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    ring, white, yellow = (45 / 255, 180 / 255, 87 / 255), (1, 1, 1), (254 / 255, 191 / 255, 80 / 255)
    page.draw_rect(page.rect, color=None, fill=yellow)
    page.draw_circle((60, 60), 2.0, color=None, fill=white)  # under the tree: part of its symbol
    page.draw_circle((60, 60), 1.4, color=ring, width=0.7)
    page.draw_circle((140, 140), 2.0, color=None, fill=white)  # nothing on it: a clump of trees, as drawn
    doc.save(tmp_path / "trees.pdf")
    cfg = load_config()
    m = build_map(load_scene(tmp_path / "trees.pdf"), cfg)
    assert len(m.objects["tree"]) == 1 and m.terrain["forest"].distance(Point(140, 140)) == 0
    assert m.terrain["forest"].area == pytest.approx(math.pi * 4, rel=0.05)  # one disc, not two
    off = load_config(overrides=("recognition.symbol_disc_mm=0",))
    assert build_map(load_scene(tmp_path / "trees.pdf"), off).terrain["forest"].area > 1.4 * math.pi * 4  # as before


def test_a_pattern_is_close_on_a_small_area_and_more_open_on_a_wide_one():
    cfg = load_config()
    tex = cfg.texture("forbidden")
    assert tex.on(6).pitch_mm == 2.0 < tex.on(14).pitch_mm < tex.on(30).pitch_mm == 3.2
    small, strip, wide = box(0, 0, 6, 6), box(20, 0, 80, 7), box(0, 20, 60, 70)  # a strip is as wide as it is across
    _, _, use = place_texture(unary_union([small, strip, wide]), tex, cfg)
    assert set(use.pitches) == {2.0, 3.2} and use.pitches[3.2] == pytest.approx(wide.area)
    assert use.shown().pitch_mm == 3.2  # the legend shows the one most of the area has
    same = load_config(overrides=("texture.crosshatch.pitch_wide_mm=0",)).texture("forbidden")
    assert same.on(30).pitch_mm == 2.0
    with pytest.raises(ValueError, match="wide_from_mm"):
        load_config(overrides=("texture.crosshatch.wide_from_mm=30",))


def _square(cls, cfg):
    """A square of one class on a plate, with its pattern, as build_layers makes it."""
    from pdf_map_to_stl.model3d import round_edges, texture_foot, texture_levels, texture_round_mm
    area, tex = box(10, 10, 40, 40), cfg.texture(cls)
    h, z0, top = texture_levels(cfg.classes[cls].height_mm, tex, cfg)
    pattern, _, _ = place_texture(area, tex, cfg)
    layers = [Layer(cls, "terrain", h, area), Layer(f"{cls} texture", "texture", top, pattern, z0_mm=z0, on=cls,
              round_mm=texture_round_mm(tex, top - z0, cfg.printer), foot_mm=texture_foot(cfg, cls, z0))]
    round_edges(layers, cfg)
    return TactileModel(50, 50, 1.8, 1.0, layers, box(0, 0, 50, 50), (0, 0, 50, 50), printer=cfg.printer)


def test_thickets_are_soft_where_obstacles_are_crisp():
    cfg = load_config()
    areas = {}
    for cls in ("forbidden", "forbidden_plants"):
        solid = build_solid(_square(cls, cfg))
        assert solid.genus() == 0 and len(solid.decompose()) == 1
        areas[cls] = [solid.slice(1.8 + z).area() for z in (0.06, 0.3, 0.54)]  # up the edge of the area
    assert areas["forbidden"][2] == pytest.approx(areas["forbidden"][0], rel=0.001)  # upright
    assert areas["forbidden_plants"][2] < areas["forbidden_plants"][1] < areas["forbidden_plants"][0]  # round, like a bush
    parts = {p.name: p.solid for p in build_parts(_square("forbidden_plants", cfg))}  # the files by layer are as soft
    ridges = parts["forbidden_plants_texture"]
    assert ridges.slice(1.8 + 1.15).area() < 0.8 * ridges.slice(1.8 + 0.65).area()
    assert (ridges ^ parts["forbidden_plants"]).volume() < 1e-3  # and do not overlap


def test_frames_and_map_edges_are_higher_than_the_portici():
    cfg = load_config()  # "riquadro alto come il portico si può confondere, bordo più alto"
    portici = cfg.classes["canopy"].height_mm
    assert cfg.window_edge_height_mm == cfg.features.legend_frame_mm == 1.2 >= portici + cfg.tactile.min_height_step_mm


# ---------------------------------------------------------------- the pieces ("effetto puzzle con code di rondine")
def _tabs(*overrides):
    return load_config(overrides=("size.bed_mm=180", *overrides))


def test_a_tab_is_narrower_at_its_neck_and_has_no_sharp_corner():
    cfg = _tabs()
    tab = joint_shape(cfg)
    widths = [tab.intersection(box(x, -20, x + 0.01, 20)).area / 0.01 for x in np.arange(0.2, 6, 0.1)]
    neck, head = min(widths), max(widths[30:])
    assert head - neck > 2 and neck > 4  # it holds, and does not break
    ring = np.array(tab.exterior.coords)[:-1]
    ring = ring[(ring[:, 0] > 0.05)]  # past the cut
    turn = []
    for a, b, c in zip(ring, ring[1:], ring[2:]):
        u, v = b - a, c - b
        turn.append(abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v))))
    assert max(turn) < 12  # "smussata in modo che non abbia spigoli"
    hole = joint_shape(cfg, gap=0.1)
    assert hole.contains(tab.intersection(box(0, -20, 10, 20))) and hole.buffer(-0.1).symmetric_difference(tab).intersection(box(0.5, -5, 10, 5)).area < 0.1
    for wrong in ("pieces.joint_gap_mm=3", "pieces.joint_round_mm=2.5", "pieces.joint=glue"):
        with pytest.raises(ValueError, match="pieces"):
            _tabs(wrong)


def test_the_pieces_fit_the_bed_with_their_tabs_and_each_other():
    cfg = _tabs()
    assert piece_bed(cfg) == (170, 170)
    trees = Layer("tree", "object", 1.2, unary_union([Point(170, y).buffer(1.25) for y in (205, 255, 312)]))
    p = plan(340, 340, cfg, [trees])
    assert len(p.joints) == 12 and not p.joints_missing
    outlines = {q.name: piece_outline(p, q).intersection(box(0, 0, 340, 340)) for q in p.pieces}
    for g in outlines.values():
        x0, y0, x1, y1 = g.bounds
        assert max(x1 - x0, y1 - y0) <= 178  # the bed is 180
    names = list(outlines)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert outlines[a].intersection(outlines[b]).area < 1e-6  # put together, none is inside another
    assert 340 * 340 - sum(g.area for g in outlines.values()) == pytest.approx(0.1 * sum(
        j.tab.intersection(box(j.x, j.y - 20, j.x + 20, j.y + 20) if j.axis == "x" else box(j.x - 20, j.y - 20, j.x + 20, j.y)).length - 10
        for j in p.joints), rel=0.35)  # only the thin gap round each tab
    assert not any(trees.geom.intersects(j.hole) for j in p.joints)  # no tree cut where there is room beside it


def test_each_piece_is_one_closed_body_and_the_files_by_layer_are_cut_alike():
    cfg = _tabs("pieces.label=false")
    water = Layer("water", "terrain", -0.6, box(100, 0, 240, 100))
    wall = Layer("barrier", "object", 1.2, box(20, 120, 320, 122))
    t = TactileModel(340, 200, 1.8, 1.0, [water, wall], box(0, 0, 340, 200), (0, 0, 340, 200), printer=cfg.printer)
    p = plan_for(t, cfg)
    solid = build_solid(t)
    pieces = cut(solid, p)
    assert len(pieces) == 4 and all(len(s.decompose()) == 1 and s.genus() == 0 for s in pieces)
    assert sum(s.volume() for s in pieces) == pytest.approx(solid.volume(), rel=0.002)
    by_layer = [cut(part.solid, p) for part in build_parts(t)]
    for k, s in enumerate(pieces):
        assert sum(part[k].volume() for part in by_layer) == pytest.approx(s.volume(), rel=0.002)


def test_deep_water_has_no_tab_and_the_notes_say_how_to_put_the_pieces_together():
    cfg = _tabs()
    deep = Layer("pond", "terrain", -1.2, box(0, 0, 340, 340))
    assert not plan(340, 340, cfg, [deep]).joints
    said = "\n".join(pieces_notes({**plan(340, 340, cfg).as_dict(), "files": []}))
    assert "3 linguette a coda di rondine" in said and "calandoli dall'alto" in said and "chiavett" not in said
    i18n.set_language("en")
    assert "swallows' tails" in "\n".join(pieces_notes({**plan(340, 340, cfg).as_dict(), "files": []}))


def test_settings_of_earlier_versions_are_read_without_what_is_gone(tmp_path):
    """The butterfly keys and the settings that follow from others now (14 December 2026: "riduciamo il numero di opzioni a quelle che
    servono e parametrizziamo le altre"): a map's saved settings still load; typed by hand, a message says what to use."""
    old = tmp_path / "old.toml"
    old.write_text('[pieces]\njoint = "keys"\nkey_gap_mm = 0.15\njoint_neck_mm = 5\njoint_gap_mm = 0.2\n[position]\nqr_frame_mm = 2\nsecond_pin_mm = 4\n'
                   "[relief]\nmax_levels = 5\n", encoding="utf-8")
    cfg = load_config(settings=(str(old),))
    assert cfg.pieces.joint == "dovetail" and cfg.pieces.joint_gap_mm == 0.2
    for gone, says in (("pieces.key_gap_mm=0.2", "no butterfly keys"), ("pieces.joint_neck_mm=5", "joint_mm"), ("relief.max_levels=5", "max_height_mm")):
        with pytest.raises(ValueError, match=says):
            load_config(overrides=(gone,))
    with pytest.raises(ValueError, match="joint"):
        load_config(overrides=("pieces.joint=keys",))


def test_the_measures_of_a_tab_follow_from_its_length():
    one, big = load_config().pieces, load_config(overrides=("pieces.joint_mm=12",)).pieces
    assert (one.joint_width_mm, one.joint_neck_mm, one.joint_round_mm, one.joint_edge_mm) == pytest.approx((9, 4, 1.2, 12))
    assert big.joint_width_mm == 18 and big.joint_edge_mm == 24


# ---------------------------------------------------------------- the cone and the QR code
def test_the_middle_of_the_plate_is_marked_when_the_map_says_where_it_is():
    cfg = load_config()
    cfg.map_scale = 5000
    o = BuildOptions(NAVILE, Path("out"))
    assert map_centre(o, cfg) == (44.53571, 11.34964) and wants_auto_point(o, cfg)  # from the file name
    unnamed = BuildOptions(Path("piazza.pdf"), Path("out"))
    assert wants_auto_point(unnamed, cfg) and map_centre(unnamed, cfg) is None  # nobody knows where that is: the cone alone
    assert map_centre(BuildOptions(Path("piazza.pdf"), Path("out"), map_centre=(44.5, 11.3)), cfg) == (44.5, 11.3)  # typed in the app
    assert not wants_auto_point(o, load_config(overrides=("position.auto=none", "output.map_scale=5000")))
    off = build_options(NAVILE, {"details": {"point": False}}, Path("out"))
    assert "position.auto=none" in off.overrides
    assert build_options(NAVILE, {"map_centre": [44.5, 11.3]}, Path("out")).map_centre == (44.5, 11.3)


def test_a_place_on_the_page_is_a_place_on_earth():
    centre = (44.5, 11.3)
    assert on_earth(centre, 0, 0, 5000) == centre
    lat, lon = on_earth(centre, 0, -20, 5000)  # 20 mm up at 1:5000: 100 m north
    assert (lat - 44.5) * 111_320 == pytest.approx(100) and lon == pytest.approx(11.3)
    lat, lon = on_earth(centre, 20, 0, 5000)  # 100 m east
    assert lat == pytest.approx(44.5) and (lon - 11.3) * 111_320 * math.cos(math.radians(44.5)) == pytest.approx(100)
    lat, lon = on_earth(centre, 0, -20, 5000, north_deg=2)  # the map's north is 2 degrees east of the true one
    assert lon > 11.3


def test_the_cone_keeps_off_the_cuts():
    assert _off(170, [170], 6, 340) in (164, 176) and _off(100, [170], 6, 340) == 100
    assert _off(170, [165, 175], 6, 340) in (159, 181)  # no room between the two


def test_the_coordinates_are_in_the_code_and_in_the_text_not_on_the_plate():
    here = (GeoPoint(0.0, 0.0, 44.48395, 11.35268),)
    cfg = load_config()  # "Sì, toglile": twenty signs to read for a place the code gives already
    m = margins(cfg, 170.0, "giardini margherita 1:1000", here, metres_per_mm=1.0)
    assert m.qr and not m.geo_lines and not m.geo_letters
    on = margins(load_config(overrides=("position.coordinates=true",)), 170.0, "giardini margherita 1:1000", here, metres_per_mm=1.0)
    assert on.geo_lines and m.top + m.bottom < on.top + on.bottom - 10


def test_the_qr_code_goes_where_the_plate_loses_least_and_has_no_name():
    here = (GeoPoint(0.0, 0.0, 44.48395, 11.35268),)  # "metti il QR accanto al nord ... non sprecare spazi vuoti"
    cfg = load_config()
    m = margins(cfg, 170.0, "navile", here, metres_per_mm=1.0)
    assert m.qr["place"] == "beside_north" and m.bottom == 0  # no strip at the bottom any more
    rose = 170 - 5 - cfg.features.rose_mm
    assert rose - (m.qr["x"] + m.qr["block"]) == pytest.approx(5)  # clear of the rose
    assert m.bar.metres == 40 and m.bar_letters is not None  # the scale bar is as long, with its distance in letters
    places = {}
    for place in ("beside_north", "under_north", "bottom"):
        one = margins(load_config(overrides=(f"position.qr_place={place}",)), 170.0, "navile", here, metres_per_mm=1.0)
        assert one.qr["place"] == place
        places[place] = one.top + one.bottom
    assert m.top + m.bottom == min(places.values()) < places["bottom"] - 30  # 3 cm more of map
    narrow = margins(cfg, 100.0, "navile", here, metres_per_mm=1.0)  # a small plate too: no word is cut in two
    assert not narrow.cut_words
    pos = cfg.position  # known by its three corner squares: twice as high as the others
    assert pos.qr_corner_height_mm - pos.qr_height_mm >= cfg.tactile.min_height_step_mm
    with pytest.raises(ValueError, match="qr_place"):
        load_config(overrides=("position.qr_place=left",))


def test_a_joint_goes_elsewhere_along_the_edge_where_its_share_is_taken():
    cfg = _tabs()
    whole = [box(0, 291, 170, 340)]  # the box of the information, as wide as the first piece: the cut runs along it
    p = plan(340, 340, cfg, whole=whole)
    assert p.xs[1] == 170 and not p.crossing and len(p.joints) == 12 and not p.joints_missing
    assert not any(whole[0].intersects(j.hole) for j in p.joints)


@pytest.mark.slow
def test_a_plate_has_the_cone_and_the_code_without_asking(tmp_path):
    r = build(BuildOptions(NAVILE, tmp_path, plate_mm=(170, 170), scale=1000, validate=False))
    assert len(r["positions"]) == 1 and r["qr"]["link"].startswith("https://maps.google.com/?q=44.5")
    assert r["positions"][0]["x_mm"] == pytest.approx(85, abs=0.2) and r["model"]["height_mm"] == pytest.approx(170, abs=0.1)
    layers = {lyr["class"]: lyr for lyr in r["layers"]}
    assert layers["position"]["height_mm"] == 3.6 and "qr" in layers


# ---------------------------------------------------------------- the scale in letters ("la scala scrivila anche in nero")
def test_the_head_of_the_plate_is_always_in_the_same_order():
    cfg = load_config()  # the name in Braille and in letters, the scale in Braille and in letters, the scale bar
    for name in ("navile 1:1000", "giardini margherita 1:1000", "parco regionale dei gessi bolognesi 1:1000"):
        m = margins(cfg, 170.0, name, (GeoPoint(0.0, 0.0, 44.48395, 11.35268),), metres_per_mm=1.0)
        text, _, down = m.scale_letters
        assert text == "1:1000" == m.title_lines[-1] and m.named == len(m.title_lines) - 1
        assert max(m.line_downs[:-1]) <= max(m.letter_downs) < m.line_downs[-1]  # the scale after the name in both writings
        assert abs((down + 3.5) - (m.line_downs[-1] + cfg.braille.cell_height_mm / 2)) < 0.01  # the two on one line
        assert m.bar_where == "top" and m.bar.label == "40 m" and m.bar_letters is not None  # the bar last, "40 M" beside its Braille
    off = margins(load_config(overrides=("letters.scale=false",)), 170.0, "navile 1:1000", metres_per_mm=1.0)
    assert off.scale_letters is None and off.bar_letters is None and off.title_lines == ["navile 1:1000"]


def test_a_long_name_goes_on_under_the_qr_code_across_the_whole_plate():
    here = (GeoPoint(0.0, 0.0, 44.48395, 11.35268),)
    m = margins(load_config(), 170.0, "parco regionale dei gessi bolognesi e calanchi dell'abbadessa 1:1000", here, metres_per_mm=1.0)
    spec = load_config().letters
    narrow = [letters.width_mm(s, spec) for s, d in zip(m.letter_lines, m.letter_downs) if d < 36]
    wide = [letters.width_mm(s, spec) for s, d in zip(m.letter_lines, m.letter_downs) if d >= 36]
    assert not m.cut_words and all(v <= 98.2 for v in narrow) and max(wide) > 110


def test_paper_sizes_are_no_part_of_a_name():
    assert short_name("Bologna A3 1-4000 44.493943, 11.349574", load_config().title_skip) == "Bologna"


NAMES = ("Po", "Navile", "Giardini Margherita", "Parco regionale dei Gessi Bolognesi e Calanchi dell'Abbadessa", "Montesolemassimoalpino")
PLATES = {  # what a plate can have at its head: the layout works itself out ("deve funzionare automaticamente")
    "detailed": (), "simple": ("simple",), "braille": ("letters.show=braille",), "letters": ("letters.show=letters",),
    "symbol": ("features.north_style=symbol",), "line": ("features.north_style=line",), "arrow": ("features.north_style=arrow",),
    "no north": ("features.north_symbol=false",), "coordinates": ("position.coordinates=true",),
    "no code": ("position.qr=false",), "no bar": ("features.scale_bar=false",), "box": ("info.layout=box",), "corner": ("output.orientation_corner_mm=12",)}


def _head(cfg, width, name):
    """The plate of a made-up map, ``width`` mm wide, with a point in its middle."""
    prims = [Primitive(0, "fill", (245, 220, 196), box(0, 0, width, width), width * PT_TO_MM)]
    scene = Scene(Path("made-up.pdf"), 0, (0.0, 0.0, float(width), float(width)), prims, {})
    cfg.width_mm, cfg.map_scale = float(width), 1000 / PT_TO_MM
    middle = GeoPoint(width / 2 * PT_TO_MM, width / 2 * PT_TO_MM, 44.49363, 11.34333)
    return build_layers(build_map(scene, cfg), cfg, None, name, (middle,))


def _nothing_touches(t, what):
    """Everything at the head of a plate is on it and clear of everything else."""
    parts = {}
    for lyr in t.layers:
        if lyr.role in ("braille", "letters", "north", "scale_bar", "qr_frame", "edge"):
            parts.setdefault(lyr.role, []).append(lyr.geom)
    parts = {role: unary_union(gs) for role, gs in parts.items()}
    if "qr_frame" in parts:
        parts["qr_frame"] = box(*parts["qr_frame"].bounds)  # with the code in it
    inside = t.plate.buffer(-3)
    for a, g in parts.items():
        assert a == "edge" or g.difference(inside).area < 1e-6, (what, a)
        for b, o in parts.items():
            least = 1.95 if {a, b} == {"letters", "north"} else 2.95  # the N over its point
            assert a >= b or g.distance(o) >= least, (what, a, b, round(g.distance(o), 2))


@pytest.mark.parametrize("width", [100, 170, 340])
def test_nothing_at_the_head_of_a_plate_touches_anything_else(width):
    for name in NAMES[:3]:
        _nothing_touches(_head(load_config(), width, f"{name} 1:1000"), (name, width))


@pytest.mark.slow
@pytest.mark.parametrize("plate", list(PLATES))
def test_whatever_the_name_the_size_and_the_choices_the_head_lays_itself_out(plate):
    simple = plate == "simple"
    cfg = load_config(settings=PLATES[plate] if simple else (), overrides=() if simple else PLATES[plate])
    for name in NAMES[1:]:  # (tried on 14 December 2026 with every name on plates 100, 130, 170, 246, 340 and 600 mm wide)
        for width in (100, 170, 340):
            _nothing_touches(_head(cfg, width, name if simple else f"{name} 1:1000"), (plate, name, width))


def test_the_legend_has_every_name_in_braille_and_in_letters():
    from pdf_map_to_stl.legend import build_legend
    t = build_legend(["paved", "building", "forbidden_plants"], load_config())
    assert t.braille_dots and [s for s in t.letters if s in ("STRADA", "EDIFICIO", "CESPUGLI")] == ["STRADA", "EDIFICIO", "CESPUGLI"]
