"""What the sources say about touch (docs/FONTI.md), on the plates: "you are here" is the most
prominent thing, there is no false frame, north takes little room, and small soft pieces join
the area around them while a small obstacle stays."""

import json

import numpy as np
import pytest
import shapely
from sample_map import NAVILE
from shapely.geometry import Point, box
from shapely.ops import unary_union

from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.describe import short_text
from pdf_map_to_stl.geo import GeoPoint
from pdf_map_to_stl.geometry import polygons
from pdf_map_to_stl.legend import build_legend, classes_in_model
from pdf_map_to_stl.model3d import (
    Layer,
    build_layers,
    build_solid,
    join_small,
    margins,
    object_solid,
    texture_border,
)
from pdf_map_to_stl.parts import build_parts
from pdf_map_to_stl.pipeline import BuildOptions, build
from pdf_map_to_stl.scene import load_scene

WINDOW = (78.029, 197.463, 112.029, 219.463)
HERE, THERE = GeoPoint(98.52, 207.5, 44.53307, 11.3491), GeoPoint(90.0, 208.0, 44.533, 11.348)


def plate(*overrides, geo=(HERE,), settings=("simple",), title="navile"):
    cfg = load_config(settings=settings, overrides=overrides)
    scene = load_scene(NAVILE, 0, WINDOW, cfg.smoothing.curve_step_mm)
    cfg.map_scale, cfg.width_mm = 5000.0, 170.0
    return build_layers(build_map(scene, cfg), cfg, None, title, geo), cfg


@pytest.fixture(scope="module")
def simple():
    return plate()


# ---------------------------------------------------------------- "you are here"
@pytest.mark.slow
def test_you_are_here_is_a_cone_and_the_highest_thing(simple):
    t, _ = simple
    (cone,) = [lyr for lyr in t.layers if lyr.role == "pin"]
    x0, _, x1, _ = cone.geom.bounds
    assert cone.profile == "cone" and x1 - x0 == pytest.approx(6.0, abs=0.01)
    others = max(lyr.height_mm for lyr in t.layers if lyr.role != "pin")
    assert cone.height_mm - others >= 1.8  # 1.8 mm above the buildings is enough (5 December 2026; 3 mm before)
    solid = build_solid(t)
    x, y = cone.geom.centroid.x, cone.geom.centroid.y
    for z, r in ((1.85, 2.97), (3.6, 3.0 - 2.25 * 1.8 / 3.6), (5.3, (1 - 0.9**2) ** 0.5)):  # narrower, up to a round tip 2 mm across
        cut = solid.trim_by_plane((0, 0, 1), z).trim_by_plane((0, 0, -1), -(z + 0.02))
        part = cut ^ object_solid(Point(x, y).buffer(4), 0, 10)
        assert max(part.bounding_box()[3] - x, 0) == pytest.approx(r, abs=0.12), z
    assert solid.bounding_box()[5] == pytest.approx(1.8 + 3.6, abs=0.01)


@pytest.mark.slow
def test_nothing_is_close_to_it():
    inside_green = GeoPoint(100.6, 213.0, 44.532, 11.3495)
    t, _ = plate(geo=(inside_green,))
    cone = next(lyr for lyr in t.layers if lyr.role == "pin")
    around = cone.geom.centroid.buffer(5.99)
    assert all(lyr.geom.intersection(around).area < 1e-6 for lyr in t.layers if lyr.role == "texture")
    near, _ = plate("position.clear_mm=0", geo=(inside_green,))
    ring = cone.geom.centroid.buffer(5.9).difference(cone.geom.centroid.buffer(3.1))
    assert any(lyr.geom.intersection(ring).area > 1 for lyr in near.layers if lyr.role == "texture")


@pytest.mark.slow
def test_it_can_be_a_pin_and_the_second_point_is_two_pins():
    t, _ = plate("position.pin_shape=pin", geo=(HERE, THERE))
    first, second = [lyr for lyr in t.layers if lyr.role == "pin"]
    assert first.profile == "flat" and len(list(polygons(second.geom))) == 2
    assert second.height_mm == 2.4 and {p["shape"] for p in t.positions} == {"pin"}
    parts = [p.name for p in build_parts(t) if p.kind == "pin"]
    assert parts == ["position", "position_2"]
    text = short_text(t, load_config(settings=("simple",), overrides=("position.pin_shape=pin",)))
    assert "Il perno è il posto che apre il QR code, a sinistra del simbolo del nord." in text and "I due perni vicini sono il secondo punto." in text


@pytest.mark.slow
def test_it_is_the_first_thing_of_the_legend(simple):
    t, cfg = simple
    classes = classes_in_model(t, cfg)
    legend = build_legend(classes, cfg, textures=t.textures, you=True)
    cone = next(lyr for lyr in legend.layers if lyr.role == "pin")
    assert cone.profile == "cone" and cone.geom.bounds[3] - cone.geom.bounds[1] == pytest.approx(6.0, abs=0.01)
    others = [q for lyr in legend.layers if lyr.role == "terrain" for q in polygons(lyr.geom) if q.bounds[0] < cone.geom.bounds[2]]
    assert cone.geom.centroid.y > max(q.bounds[3] for q in others)  # the top of the first column (the legend may have two)
    without = build_legend(classes, cfg, textures=t.textures)
    assert not [lyr for lyr in without.layers if lyr.role == "pin"] and len(legend.braille_dots) > len(without.braille_dots)


@pytest.mark.slow
@pytest.mark.parametrize("shape, words", [("cone", "un cono alto"), ("pin", "un perno alto")])
def test_the_full_text_says_what_it_is(tmp_path, shape, words):
    build(BuildOptions(NAVILE, tmp_path, crop_mm=WINDOW, plate_mm=(170.0, 170.0), scale=1000.0, title="navile", validate=False,
                       geo=(HERE,), overrides=(f"position.pin_shape={shape}",)))
    assert words in (tmp_path / "description.txt").read_text(encoding="utf-8")
    r = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert r["stl"]["open_edges"] == 0 and r["legend_stl"]["open_edges"] == 0
    assert not any(p.get("open_edges") for p in [*r["parts"], *r["legend_parts"]])


# ---------------------------------------------------------------- no false frame
def _green_border(t):  # the low border of the meadow, lower than its dots
    return unary_union([lyr.geom for lyr in t.layers if lyr.on == "open_land" and lyr.role == "texture" and lyr.height_mm < 0.55])


@pytest.mark.slow
def test_there_is_no_border_where_the_map_is_cut(simple):
    t, _ = simple
    x0, y0, x1, y1 = t.map_box
    ribbon = box(x0, y0, x1, y1).difference(box(x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5))
    area = next(lyr.geom for lyr in t.layers if lyr.cls == "open_land" and lyr.role == "terrain")
    cut = area.intersection(ribbon).area
    outline, _ = plate("generalize.blend_frame=outline", "class.open_land.border_mm=0.8", "class.forest.border_mm=0.8")  # a frame
    # along the green's outline, not the map's lines (no border by default since 6 December 2026)
    for one in (t, outline):
        assert _green_border(one).intersection(ribbon).area < 0.2 * cut  # what is left are borders that arrive there
    framed, _ = plate("generalize.blend_frame=outline", "generalize.border_at_map_edge=true", "class.open_land.border_mm=0.8",
                      "class.forest.border_mm=0.8")
    assert cut > 5 and _green_border(framed).intersection(ribbon).area > 0.9 * cut


def test_the_other_edges_keep_their_border():
    area, edge = box(0, 0, 20, 20), box(0, 0, 100, 100)  # cut by the map at the left and at the bottom
    b = texture_border(area, 1.0, edge)
    assert b.contains(Point(19.5, 10)) and b.contains(Point(10, 19.5))
    assert not b.intersects(box(0, 1, 0.9, 18.9)) and not b.intersects(box(1, 0, 18.9, 0.9))
    assert texture_border(area, 1.0).area == pytest.approx(20**2 - 18**2)  # no map given: all around
    assert texture_border(area, 0.0, edge).is_empty


def test_a_sharp_notch_makes_no_spike():
    area = box(0, 0, 30, 30).difference(shapely.Polygon([(30, 14), (12, 15), (30, 16)]))
    b = texture_border(area, 1.0)
    assert b.difference(area.boundary.buffer(2.0)).area < 1e-6  # it used to reach 5 mm


# ---------------------------------------------------------------- north
@pytest.mark.parametrize("style, room", [("symbol", 30.0), ("line", 22.3), ("arrow", 22.0)])
def test_north_takes_little_room(style, room):
    cfg = load_config(settings=("simple",), overrides=(f"features.north_style={style}", "features.second_north_symbol=false",
                                                       "letters.show=braille"))  # measured in Braille only (the starting value until 8 December 2026)
    assert margins(cfg, 170.0, "navile").top == pytest.approx(room, abs=0.15)  # with no QR code beside it


@pytest.mark.slow
def test_the_arrow_points_up_and_has_a_braille_n():
    t, cfg = plate("features.north_style=arrow", title="")
    arrow = next(lyr for lyr in t.layers if lyr.role == "north").geom
    x0, y0, x1, y1 = arrow.bounds
    upper, lower = arrow.intersection(box(x0, (y0 + y1) / 2, x1, y1)), arrow.intersection(box(x0, y0, x1, (y0 + y1) / 2))
    assert upper.area > 1.5 * lower.area and y1 == pytest.approx(t.height_mm - 5)
    n = [d for d in t.braille_dots if d[1] > t.height_mm - 25 and d[0] > x0]  # (the scale bar's are at the left)
    assert len(n) == 4 and min(d[0] for d in n) > x1 + 2  # dots 1, 3, 4, 5, to its right
    assert "freccia" in short_text(t, cfg)


@pytest.mark.slow
def test_the_line_is_whole_and_above_the_title():
    t, cfg = plate("features.north_style=line")  # a choice: the rose since 5 December 2026
    line = next(lyr for lyr in t.layers if lyr.role == "north")
    title = [d for d in t.braille_dots if d[1] > t.height_mm - 25]
    assert len(list(polygons(line.geom))) == 1 and line.height_mm == cfg.north_height_mm
    assert line.geom.bounds[1] - max(d[1] for d in title) >= 3.0


@pytest.mark.slow
def test_the_detailed_plate_keeps_the_symbol_of_the_guidebook():
    t, _ = plate("features.north_style=symbol", settings=())  # a choice: the rose since 5 December 2026
    assert len(list(polygons(next(lyr for lyr in t.layers if lyr.role == "north").geom))) == 6


# ---------------------------------------------------------------- small pieces
def _ground(**geoms):
    heights = {"paved": 0.0, "open_land": 0.6, "canopy": 0.6, "building": 1.2, "forbidden": 1.2, "water": -0.6}
    return [Layer(c, "terrain", heights[c], g) for c, g in geoms.items()]


def _joined(layers, *overrides):
    out = {lyr.cls: lyr.geom for lyr in join_small(layers, load_config(settings=("simple",), overrides=overrides))}
    total = sum(lyr.geom.area for lyr in layers)
    assert sum(g.area for g in out.values()) == pytest.approx(total, abs=0.02)  # nothing lost, nothing twice
    return out


def test_a_small_piece_of_green_joins_the_ground_around_it():
    bed, tall = box(10, 10, 12.5, 12.5), box(0, 20, 30, 30)
    out = _joined(_ground(paved=box(0, 0, 30, 20).difference(bed), open_land=bed, building=tall))
    assert "open_land" not in out and out["paved"].area == pytest.approx(600, abs=0.02)
    (street,) = polygons(out["paved"])
    assert not street.interiors  # no seam


def test_it_joins_other_ground_before_a_building():
    bed = box(10, 15, 12.5, 17.5)  # three sides on a building, one on the street
    building = box(0, 15, 30, 30).difference(bed)
    out = _joined(_ground(paved=box(0, 0, 30, 15), open_land=bed, building=building))
    assert out["paved"].contains(Point(11, 16.5)) and out["building"].area == pytest.approx(building.area, abs=0.02)
    alone = _joined(_ground(open_land=box(10, 10, 12.5, 12.5), building=box(0, 0, 30, 30).difference(box(10, 10, 12.5, 12.5))))
    assert set(alone) == {"building"}  # nothing else around it


@pytest.mark.parametrize("cls", ["building", "forbidden", "water"])
def test_a_small_obstacle_stays(cls):
    thing = box(10, 10, 12, 12)
    out = _joined(_ground(paved=box(0, 0, 30, 30).difference(thing), **{cls: thing}))
    assert out[cls].area == pytest.approx(4.0)


def test_a_large_piece_stays_and_it_can_be_switched_off():
    big, small = box(10, 10, 14, 14), box(20, 20, 22.5, 22.5)
    street = box(0, 0, 30, 30).difference(big).difference(small)
    out = _joined(_ground(paved=street, open_land=big.union(small)))
    assert out["open_land"].equals(big)
    off = _joined(_ground(paved=street, open_land=big.union(small)), "generalize.join_small_mm=0")
    assert off["open_land"].area == pytest.approx(16 + 6.25)


@pytest.mark.slow
def test_the_simple_plate_keeps_small_obstacles_and_drops_small_green(simple):
    t, cfg = simple
    sizes = {lyr.cls: np.array([p.area for p in polygons(lyr.geom)]) for lyr in t.layers if lyr.role == "terrain"}
    assert (sizes["open_land"] >= 9).all() and ((sizes["forbidden"] > 2) & (sizes["forbidden"] < 36)).sum() >= 3
    assert cfg.generalize.min_area_mm2 == 2.0  # it was 12: an obstacle of 3 x 3 mm was lost


# ---------------------------------------------------------------- trees
@pytest.mark.slow
def test_the_simple_plate_has_trees_that_stand_alone(simple):
    t, _ = simple
    trees = next(lyr for lyr in t.layers if lyr.cls == "tree")
    assert trees.profile == "dome" and trees.height_mm == 1.2 and len(list(polygons(trees.geom))) > 20
    near = trees.geom.buffer(0.99)
    striped, _ = plate("class.canopy.texture=stripes")  # ridges, as the portici had them before
    ridges = next(lyr.geom for lyr in striped.layers if lyr.on == "canopy" and lyr.role == "texture")
    smooth = unary_union([p for p in polygons(ridges) if p.area > 30])  # a piece with no pattern, not a ridge
    assert ridges.difference(smooth).intersection(near).area < 1e-6
    green = next(lyr.geom for lyr in t.layers if lyr.on == "open_land")
    dots = [p for p in polygons(green) if p.area < 1.3]
    assert len(dots) > 100 and all(p.distance(trees.geom) > 0.99 for p in dots)  # borders go on, dots do not
    crowded, _ = plate("generalize.object_clear_mm=0")
    green = next(lyr.geom for lyr in crowded.layers if lyr.on == "open_land")
    assert sum(p.distance(trees.geom) < 0.9 for p in polygons(green) if p.area < 1.3) > 10


@pytest.mark.slow
def test_the_portici_are_on_the_street_with_ridges_along_the_edge(simple):
    t, _ = simple  # one walks there: at street level, a feel of low ridges one inside the other (3 December 2026)
    canopy = next(lyr for lyr in t.layers if lyr.cls == "canopy")
    ridges = next(lyr for lyr in t.layers if lyr.on == "canopy" and lyr.role == "texture")
    assert canopy.height_mm == 0.0 and canopy.geom.area > 50 and t.textures["canopy"].pattern.kind == "concentric"
    assert ridges.height_mm == pytest.approx(0.6)  # 0.6 wide, 0.6 apart, 0.6 high (6 December 2026)
    smooth, _ = plate("class.canopy.texture=none", "class.canopy.height_mm=0.6")  # raised and smooth, as before
    assert not any(lyr.on == "canopy" for lyr in smooth.layers)


@pytest.mark.slow
def test_water_is_no_deeper_than_its_height():
    t, cfg = plate("recognition.fill_rings_symbol=", settings=())  # with waves, as in the guidebook: the fountain as a disc
    water = next(lyr for lyr in t.layers if lyr.cls == "water")
    waves = next(lyr for lyr in t.layers if lyr.on == "water")
    assert water.height_mm == -0.6 and (waves.z0_mm, waves.height_mm) == (-0.6, pytest.approx(-0.24))  # 3 layers
    solid = build_solid(t)
    c = water.geom.centroid
    floor = (object_solid(c.buffer(0.2), 0, 3) ^ solid).bounding_box()
    assert cfg.base_mm - 0.6 - 0.02 <= floor[5] <= cfg.base_mm - 0.24 + 0.02  # the floor, a wave, or its rounded side


@pytest.mark.slow
def test_what_is_high_is_no_way_through(simple):
    t, cfg = simple
    high = {lyr.cls for lyr in t.layers if lyr.role == "terrain" and cfg.classes[lyr.cls].height_mm >= 1.2}
    assert high == {"building", "forbidden", "forbidden_plants"}  # walls are obstacles on the simple plate
    assert short_text(t, cfg).splitlines()[-1] == "Dove è alto non si passa."  # low and high (5 December 2026)


@pytest.mark.parametrize("setting, match", [
    ("position.pin_shape=star", "pin_shape"), ("position.pin_mm=0", "pins"), ("position.pin_top_mm=7", "pin_top_mm"),
    ("position.clear_mm=-1", "clear_mm"), ("features.north_style=star", "north_style")])
def test_the_settings_are_checked(setting, match):
    with pytest.raises(ValueError, match=match):
        load_config(overrides=(setting,))
