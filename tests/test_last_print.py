"""What was decided for the last prints before the event (4-5 December 2026): waves in every pond
but not in a stream drawn as a line ("il canale è quando lo spessore della linea è minimo, cioè
non rappresenta la dimensione del ruscello ma semplicemente lo indica"), canals too narrow for
waves smooth and deep, a small scale bar where there is room, ridges along the edge of narrow
portici, and an STL of at most a million triangles ("se lo supera, si divide in due, o si riduce
la definizione")."""

from pathlib import Path

import pytest
from shapely import affinity
from shapely.geometry import LineString, box
from shapely.ops import unary_union

from pdf_map_to_stl import i18n
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.model3d import (
    build_layers,
    build_solid,
    margins,
    printable_mesh,
    solid_within,
)
from pdf_map_to_stl.pipeline import model_file_line, write_model
from pdf_map_to_stl.scene import PT_TO_MM, Primitive, Scene

PAVED, WATER, GREEN = (245, 220, 196), (0, 157, 221), (254, 191, 80)


def _fill(seq, rgb, geom):
    x0, y0, x1, y1 = geom.bounds
    return Primitive(seq, "fill", rgb, geom, max(x1 - x0, y1 - y0) * PT_TO_MM)


def _plate(prims, *overrides, settings=()):
    """A made-up map of 100 x 100 points, printed 100 mm wide (1 mm on the plate per point), with
    no margins: on the plate, a point (x, y) of the page is at (x, 100 - y)."""
    cfg = load_config(settings=settings, overrides=("features.north_symbol=false", *overrides))
    scene = Scene(Path("made-up.pdf"), 0, (0.0, 0.0, 100.0, 100.0), [_fill(0, PAVED, box(0, 0, 100, 100)), *prims], {})
    cfg.width_mm = 100.0
    return build_layers(build_map(scene, cfg), cfg, None, "", ()), cfg


def _on_plate(g):
    return affinity.scale(g, 1, -1, origin=(50, 50))


def _waves(t):
    return next((lyr.geom for lyr in t.layers if lyr.on == "water" and lyr.role == "texture"), box(0, 0, 0, 0))


def _stream(width_pt=6.0):
    line = LineString([(10, 20), (90, 20)])
    return Primitive(2, "stroke", WATER, line.buffer(width_pt / 2), 80 * PT_TO_MM, width_pt * PT_TO_MM, lines=[line])


def test_a_pond_has_waves_and_a_stream_drawn_as_a_line_has_none():
    pond = box(10, 40, 90, 90)
    t, _ = _plate([_fill(1, WATER, pond), _stream()])
    waves, stream, pond = _waves(t), _on_plate(box(10, 17, 90, 23)), _on_plate(pond)  # the stream: 6 mm wide
    assert waves.intersection(pond).area > 300
    assert waves.intersection(stream).area == 0
    water = next(lyr for lyr in t.layers if lyr.cls == "water" and lyr.role == "terrain")
    assert water.geom.intersection(stream).area > 0.9 * stream.area  # still water, recessed: only smooth
    t, _ = _plate([_fill(1, WATER, pond), _stream()], "generalize.no_texture_on_lines=[]")  # as before 5 December
    assert _waves(t).intersection(stream).area > 10


def test_a_canal_too_narrow_for_waves_is_smooth_and_as_deep_as_the_water():
    canal = box(10, 30, 90, 32.5)  # 2.5 mm: narrower than the waves' pitch, beside a pond
    t, cfg = _plate([_fill(1, WATER, box(10, 40, 90, 90)), _fill(2, WATER, canal)])
    canal = _on_plate(canal)
    assert cfg.texture("water").pitch_mm > 2.5
    assert _waves(t).intersection(canal.buffer(-0.3)).area < 0.05  # no bits of wave
    water = next(lyr for lyr in t.layers if lyr.cls == "water" and lyr.role == "terrain")
    assert water.height_mm == -0.6 and water.geom.intersection(canal).area > 0.9 * canal.area


def _wall(width_pt=3.0):
    line = LineString([(10, 70), (90, 70)])
    return Primitive(2, "stroke", (35, 31, 32), line.buffer(width_pt / 2), 80 * PT_TO_MM, width_pt * PT_TO_MM, lines=[line])


def test_a_wall_joined_to_the_obstacles_is_smooth_and_full():
    obstacle = box(10, 10, 90, 50)  # an area: crossed ridges
    t, cfg = _plate([_fill(1, (180, 179, 22), obstacle), _wall()], settings=("simple",))  # walls are obstacles there
    wall = _on_plate(box(10, 69, 90, 71)).buffer(-0.2)  # 3 mm wide on the plate
    top = next(lyr for lyr in t.layers if lyr.on == "forbidden" and lyr.role == "texture")
    assert top.height_mm == pytest.approx(cfg.classes["forbidden"].height_mm)
    assert top.geom.intersection(wall).area > 0.98 * wall.area  # smooth, at full height
    assert top.geom.intersection(_on_plate(obstacle)).area < 0.8 * obstacle.area  # the area keeps its ridges
    t, _ = _plate([_fill(1, (180, 179, 22), obstacle), _wall()], "generalize.no_texture_on_lines=[]", settings=("simple",))
    top = next(lyr for lyr in t.layers if lyr.on == "forbidden" and lyr.role == "texture")
    assert top.geom.intersection(wall).area < 0.9 * wall.area  # ridges on the wall too, as before


# Narrow portici keep their ridges: test_readers_feedback.test_portici_have_ridges_0_6_wide_0_6_apart_and_0_6_high


HERE = GeoPoint(98.52, 207.5, 44.53307, 11.3491)


def test_a_small_scale_bar_goes_where_the_plate_need_not_grow():
    simple = load_config(settings=("simple",))
    plain = margins(simple, 170.0, "navile", (HERE,))  # no scale known: no bar
    beside = margins(simple, 170.0, "navile", (HERE,), metres_per_mm=1.0)
    assert (beside.bar.metres, beside.bar.length_mm, beside.bar_where) == (40, 40.0, "top")  # 4 cm (5 December 2026),
    # under the title, beside the compass rose: the rose makes the top margin high enough
    assert (beside.top, beside.bottom) == (plain.top, plain.bottom)
    both = load_config(settings=("simple",), overrides=("letters.show=both",))  # the letters fill the title's line
    under = margins(both, 170.0, "navile", (HERE,), metres_per_mm=1.0)
    assert under.bar_where == "top"
    assert (under.top, under.bottom) == (margins(both, 170.0, "navile", (HERE,)).top, margins(both, 170.0, "navile", (HERE,)).bottom)
    long = margins(simple, 170.0, "giardini margherita del parco grande", (), metres_per_mm=1.0)
    assert long.bar_where == "top"  # no room beside the title and no coordinates: a taller top margin


def _meadow():
    return _plate([_fill(1, GREEN, box(5, 5, 35, 35))])[0]  # dots with rounded tops: many triangles


@pytest.mark.slow
def test_a_model_with_too_many_triangles_gets_a_coarser_definition():
    t = _meadow()
    full = printable_mesh(build_solid(t))[0].num_tri()
    solid, how = solid_within(t, full - 1)
    assert how["level"] >= 1 and solid.num_tri() == how["triangles"] < full
    assert how["round_step_mm"] > 0.08 and solid.genus() == 0
    same, how = solid_within(t, 0)  # no limit
    assert how["level"] == 0 and same.num_tri() == full


@pytest.mark.slow
def test_and_if_even_the_coarsest_is_too_many_it_is_cut_in_as_many_as_it_takes(tmp_path):
    t = _meadow()
    cfg = load_config(overrides=("output.max_triangles=1000",))
    r = write_model(t, tmp_path, "model", cfg)
    n = len(r["files"])
    assert n > 2 and r["files"] == [f"model_{i}.stl" for i in range(1, n + 1)] and not (tmp_path / "model.stl").exists()
    assert r["open_edges"] == 0 and all(h["open_edges"] == 0 and h["genus"] == 0 for h in r["split"])
    sizes = [(b[3] - b[0], b[4] - b[1]) for b in (h["bounds_mm"] for h in r["split"])]
    assert sum(w * d for w, d in sizes) == pytest.approx(100 * t.height_mm, rel=1e-3)  # together, the whole plate
    assert all(h["triangles"] <= 1000 or max(w, d) < 40 for h, (w, d) in zip(r["split"], sizes, strict=True))  # none under 20 mm
    whole = write_model(t, tmp_path, "model", load_config(overrides=("output.split_over_max=false", "output.max_triangles=1000")))
    assert whole["files"] == ["model.stl"] and not (tmp_path / "model_1.stl").exists()
    # build_notes.txt says why there are more files, and that they are not tiles (6 December 2026)
    i18n.set_language("it")
    line = model_file_line(r)
    assert line.startswith(f"model_1.stl … model_{n}.stl:") and f"divisa in {n} file" in line and "Non sono pezzi da stampare separati" in line
    assert f"ha {i18n.whole(r['definition']['triangles'])} triangoli, più dei 1.000 di un file" in line
    assert "semplificata" in model_file_line(whole) and model_file_line(write_model(t, tmp_path, "model", load_config(
        overrides=("output.max_triangles=0",)))) == i18n.t("pipeline.file_model")
    assert i18n.whole(1293458) == "1.293.458"
    with pytest.raises(ValueError, match="max_triangles"):
        load_config(overrides=("output.max_triangles=-1",))


def _border(t, cls="open_land"):
    marks = [lyr for lyr in t.layers if lyr.on == cls and lyr.role == "texture"]
    return min(marks, key=lambda lyr: lyr.height_mm).geom  # the border is lower than the dots


def _outline(seq, coords, width_mm=0.1):  # a thin black line, as round the green areas of a map
    line = LineString(coords)
    return Primitive(seq, "stroke", (35, 31, 32), line.buffer(width_mm / PT_TO_MM / 2), 80 * PT_TO_MM, width_mm, lines=[line])


BORDERS = ("class.open_land.border_mm=0.6", "class.forest.border_mm=0.6")  # a low border, as on 5 December 2026


@pytest.mark.slow
def test_meadow_and_wood_blend_with_no_border_between_them():
    round_green = _outline(3, [(10, 10), (90, 10), (90, 90), (10, 90), (10, 10)])
    prims = [_fill(1, GREEN, box(10, 10, 50, 90)), _fill(2, (255, 255, 255), box(50, 10, 90, 90)), round_green]
    t, _ = _plate(prims)  # no border by default since 6 December 2026 ("non c'è bisogno di un cordolo")
    assert not any(lyr.on == "open_land" and lyr.role == "texture" and lyr.height_mm < 0.55 for lyr in t.layers)
    t, _ = _plate(prims, *BORDERS)
    shared, street = box(49, 20, 50, 80), box(10, 20, 11, 80)  # where the meadow meets the wood, and the street
    assert _border(t).intersection(shared).area < 0.5
    assert _border(t).intersection(street).area > 30  # 0.6 mm wide along 60 mm
    wood_side = box(89, 20, 90, 80)  # the wood has the same border: one frame round both, closed
    assert _border(t, "forest").intersection(wood_side).area > 30 and _border(t, "forest").intersection(shared).area < 0.5
    green = _on_plate(box(10, 10, 90, 90))
    frame = unary_union([_border(t), _border(t, "forest")])
    rim = green.difference(green.buffer(-0.6))
    assert frame.intersection(rim).area > 0.95 * rim.area  # all round the green, no gap
    t, _ = _plate(prims, *BORDERS, "generalize.blend_classes=[]")  # a border everywhere, as before
    assert _border(t).intersection(shared).area > 30
    t, _ = _plate(prims[:2], *BORDERS)  # no black line drawn round them: no frame
    assert not any(lyr.on in ("open_land", "forest") and lyr.role == "texture" and lyr.height_mm < 0.5
                   and lyr.geom.intersection(street).area > 1 for lyr in t.layers)
    t, _ = _plate([prims[0], _outline(3, [(10, 10), (50, 10)])], *BORDERS, settings=())  # a meadow alone: only where the line is
    assert _border(t).intersection(_on_plate(box(20, 10, 40, 11))).area > 10
    assert _border(t).intersection(_on_plate(box(10, 20, 11, 80))).area < 0.5
    t, _ = _plate(prims[:2], *BORDERS, "generalize.blend_frame=outline")  # along their outline instead
    assert _border(t).intersection(street).area > 30 and _border(t).intersection(shared).area < 0.5
