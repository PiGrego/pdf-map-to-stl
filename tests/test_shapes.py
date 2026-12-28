"""Any texture on any area and any shape for any object (14 December 2026: "permetterei di selezionare tutte le
possibili texture per un singolo oggetto (albero/fontana/statua) e per le aree (strada/palazzo/portici)"), a rounded
dot that is not a flat one, and a fountain shown by another shape than its basin."""
import pytest
from sample_map import NAVILE
from shapely.geometry import box

from pdf_map_to_stl import i18n
from pdf_map_to_stl.compose import build_map
from pdf_map_to_stl.config import SHAPES, load_config
from pdf_map_to_stl.describe import short_legend
from pdf_map_to_stl.legend import build_legend, classes_in_model, feel, legend_classes
from pdf_map_to_stl.model3d import build_layers, build_solid, object_solid, standard_symbol
from pdf_map_to_stl.scene import load_scene

AREAS = ("paved", "open_land", "forest", "forbidden", "forbidden_plants", "building", "water", "canopy", "vineyard")


def _cfg(*overrides):
    cfg = load_config(overrides=("output.map_scale=5000", *overrides))
    cfg.width_mm = 120.0
    return cfg


@pytest.fixture(scope="module")
def scene():
    return load_scene(NAVILE, 0, (80, 195, 110, 222), 0.05)  # green, buildings, portici, walls, trees and a fountain


def _plate(scene, cfg):
    t = build_layers(build_map(scene, cfg), cfg, None, "prova")
    return t, build_solid(t)


@pytest.mark.parametrize("shape", SHAPES)
def test_each_shape_is_one_symbol_as_wide_as_asked(shape):
    g = standard_symbol(shape, 10, 20, 6.0, 1.2)
    x0, _, x1, _ = g.bounds
    assert g.is_valid and g.geom_type == "Polygon" and box(6.9, 16.4, 13.1, 23.6).contains(g)
    assert x1 - x0 == pytest.approx(6, abs=0.35) or shape == "cross"
    assert (g.centroid.x, g.centroid.y) == (pytest.approx(10, abs=0.05), pytest.approx(20, abs=0.05))
    for lang in ("it", "en"):
        cat = i18n.catalogue(lang)
        assert cat[f"legend.{shape}"] and cat[f"short.{shape}"] and cat[f"shape.{shape}"] and cat[f"tuner.form_{shape}"]


def test_a_rounded_dot_is_a_dome_and_a_flat_dot_a_cylinder():
    g = standard_symbol("dot", 0, 0, 2.5, 1.0)
    flat, dome = (object_solid(g, 0.0, 1.2, p) for p in ("flat", "dome"))
    assert flat.volume() == pytest.approx(g.area * 1.2, rel=0.01) and dome.volume() < 0.75 * flat.volume()
    assert dome.slice(1.1).area() < 0.5 * dome.slice(0.1).area()
    i18n.set_language("it")
    assert "cupola" in feel(_cfg(), "tree") and "piatto" in feel(_cfg("class.tree.profile=flat"), "tree")


@pytest.mark.parametrize("texture", ["dots", "hatching", "maze"])
def test_the_street_can_have_a_texture(scene, texture):
    cfg = _cfg(f"class.paved.texture={texture}")  # flat ground: the pattern stands on the plate (or is cut into it)
    t, solid = _plate(scene, cfg)
    mine = next(lyr for lyr in t.layers if lyr.on == "paved")
    top = cfg.texture("paved").height_mm
    assert mine.geom.area > 500 and (mine.z0_mm, mine.height_mm) == ((-top, 0.0) if texture == "maze" else (0.0, top))
    assert next(lyr for lyr in t.layers if lyr.cls == "paved").height_mm == 0 and len(solid.decompose()) == 1


def test_the_legend_explains_the_forest_by_its_trees_only_if_they_feel_the_same():
    there = ["forest", "open_land", "tree"]
    assert legend_classes(there, _cfg()) == ["open_land", "tree"]  # "albero e bosco alla fine sono la stessa cosa"
    for change in ("class.tree.shape=triangle", "class.tree.profile=flat", "class.tree.shape=as_drawn", "class.forest.domes_mm=0"):
        assert set(legend_classes(there, _cfg(change))) == set(there), change
    assert "paved" not in legend_classes(["paved"], _cfg("class.paved.legend_as=canopy"))  # ground by ground: as asked


@pytest.mark.slow
@pytest.mark.parametrize("texture", sorted(load_config().textures))
def test_every_texture_goes_on_every_area(scene, texture):
    t, solid = _plate(scene, _cfg(*(f"class.{a}.texture={texture}" for a in AREAS)))
    have = {lyr.on for lyr in t.layers if lyr.role in ("texture", "groove")}
    assert {"paved", "open_land", "building", "canopy"} <= have  # the others are small here
    assert len(solid.decompose()) == 1
    legend = build_legend(classes_in_model(t, _cfg()), _cfg(f"class.paved.texture={texture}"))
    assert len(build_solid(legend).decompose()) == 1


@pytest.mark.parametrize("shape, profile", [*((s, "flat") for s in SHAPES), ("dot", "dome")])
def test_a_fountain_can_have_any_shape(scene, shape, profile):
    cfg = _cfg(f"class.fountain.shape={shape}", f"class.fountain.profile={profile}", "class.fountain.feel=")
    t, solid = _plate(scene, cfg)
    mine = [lyr for lyr in t.layers if lyr.cls == "fountain"]
    assert len(mine) == 1 and mine[0].profile == profile and mine[0].geom.area > 5
    assert not any(lyr.cls == "water" or lyr.role == "groove" and lyr.on == "fountain" for lyr in t.layers)  # its ring of water is gone
    ground = sum(lyr.geom.area for lyr in t.layers if lyr.role == "terrain")
    usual, _ = _plate(scene, _cfg())
    assert ground == pytest.approx(sum(lyr.geom.area for lyr in usual.layers if lyr.role == "terrain"), abs=30)  # no hole left under it
    i18n.set_language("it")
    assert any(line.endswith("fontana.") and "incavato" not in line for line in short_legend(t, cfg))
    assert len(solid.decompose()) == 1


def test_a_fountain_drawn_as_on_the_map_is_a_disc_of_water(scene):
    t, _ = _plate(scene, _cfg("class.fountain.shape=as_drawn", "class.fountain.feel="))
    assert any(lyr.cls == "water" for lyr in t.layers) and not any(lyr.cls == "fountain" for lyr in t.layers)
    with pytest.raises(ValueError, match="size_mm"):
        load_config(overrides=("class.fountain.size_mm=2",))  # a basin has room for its hollow


def test_a_wall_can_be_a_row_of_domes_and_a_hedge_a_line(scene):
    t, solid = _plate(scene, _cfg("class.barrier.feel=beads", "class.barrier.size_mm=1.6", "class.barrier.pitch_mm=1.2"))
    assert any(lyr.cls == "barrier" and lyr.profile == "beads" for lyr in t.layers) and len(solid.decompose()) == 1
    i18n.set_language("it")
    assert "fila di piccole cupole" not in feel(_cfg("class.hedge.feel="), "hedge")
