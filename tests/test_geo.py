"""The position point: coordinates in any common form, the cone where it is asked, its QR code. One on a plate (14
December 2026: "userei solo una coordinata/cono/QR nella mappa ... o quello di default al centro o uno a scelta nella mappa")."""

from pathlib import Path

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM

from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geo import GeoPoint, on_earth, parse_coordinate, parse_geo, pin
from pdf_map_to_stl.pipeline import BuildOptions, build, located, rebuild_command


@pytest.mark.parametrize("text, axis, value", [
    ("44.51234", "lat", 44.51234),
    ("44.51234 N", "lat", 44.51234),
    ("N 44.51234", "lat", 44.51234),
    ("44°30'44.4\"N", "lat", 44 + 30 / 60 + 44.4 / 3600),
    ("44 30 44.4 N", "lat", 44 + 30 / 60 + 44.4 / 3600),
    ("33.86 S", "lat", -33.86),
    ("11.3 W", "lon", -11.3),
    ("-11.3", "lon", -11.3),
])
def test_coordinates_in_any_common_form(text, axis, value):
    assert parse_coordinate(text, axis) == pytest.approx(value)


@pytest.mark.parametrize("text, axis", [("11.3 E", "lat"), ("95", "lat"), ("181", "lon"), ("north", "lat")])
def test_a_wrong_coordinate_is_an_error(text, axis):
    with pytest.raises(ValueError):
        parse_coordinate(text, axis)


def test_a_position_point_is_a_place_on_the_page_and_its_coordinates():
    assert parse_geo("80,200,44.515,11.34") == GeoPoint(80, 200, 44.515, 11.34)
    assert parse_geo("80,200") == GeoPoint(80, 200) and not GeoPoint(80, 200).known  # the place alone: worked out, if it can be
    with pytest.raises(ValueError):
        parse_geo("80,200,44.515")


def test_the_foot_of_the_cone_is_round():
    assert pin(10, 10, 6.0).bounds == pytest.approx((7, 7, 13, 13))


def test_a_point_chosen_on_the_map_gets_its_coordinates_from_the_middle_of_the_map():
    cfg = load_config()
    cfg.map_scale = 5000
    o = BuildOptions(NAVILE, None, geo=(GeoPoint(80, 200),))  # the coordinate of the middle is in the file's name
    p = located(o, cfg).geo[0]
    assert (p.x_mm, p.y_mm) == (80, 200) and p.known and 44.4 < p.lat < 44.7 and 11.2 < p.lon < 11.5
    further = located(BuildOptions(NAVILE, None, geo=(GeoPoint(180, 200),)), cfg).geo[0]
    assert further.lon > p.lon  # 100 mm to the right on the page: 500 m to the east
    assert on_earth((p.lat, p.lon), 100, 0, 5000, cfg.position.north_deg) == pytest.approx((further.lat, further.lon), abs=1e-5)
    typed = BuildOptions(NAVILE, None, geo=(GeoPoint(80, 200, 44.0, 11.0),))
    assert located(typed, cfg) is typed  # typed coordinates win


def test_a_point_whose_place_on_earth_is_not_known_is_a_cone_alone():
    cfg = load_config()  # no scale of the map: nothing to work it out from
    o = BuildOptions(NAVILE, None, geo=(GeoPoint(80, 200),))
    assert located(o, cfg) is o and not cfg.position.qr and not cfg.position.coordinates
    assert "44." not in rebuild_command(BuildOptions(NAVILE, Path("out"), geo=(GeoPoint(80, 200),))).split("--geo 80,200")[1]
    with pytest.raises(ValueError, match="one position point"):
        located(BuildOptions(NAVILE, None, geo=(GeoPoint(80, 200), GeoPoint(90, 200))), cfg)


@pytest.fixture(scope="module")
def geo_build(tmp_path_factory):
    out = tmp_path_factory.mktemp("geo")
    points = (GeoPoint(80, 200, 44.515, 11.34),)
    o = BuildOptions(NAVILE, out, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False, geo=points)
    return o, build(o)


@pytest.mark.slow
def test_the_point_becomes_a_cone_and_a_qr_code(geo_build):
    o, r = geo_build
    assert [p["text"] for p in r["positions"]] == ["44,51500 N 11,34000 E"] and r["positions"][0]["shape"] == "cone"
    assert any(lyr["role"] == "pin" for lyr in r["layers"]) and any(p["kind"] == "pin" for p in r["parts"])
    assert r["stl"]["genus"] == 0
    text = (o.out / "description.txt").read_text(encoding="utf-8")
    notes = (o.out / "build_notes.txt").read_text(encoding="utf-8")
    assert "DOVE SI TROVA" in text and "openstreetmap.org/?mlat=44.515000" in notes
    # Its QR code, in a frame at the bottom right: its own parts, to print dark on light.
    assert r["qr"]["link"] == "https://maps.google.com/?q=44.51500,11.34000" and r["qr"]["modules"] >= 21
    assert {"qr", "qr_frame"} <= {p["kind"] for p in r["parts"]} and "QR code" in text
    assert "--geo 80,200,44.5150000,11.3400000" in rebuild_command(o)


@pytest.mark.slow
def test_a_point_outside_the_window_is_an_error(tmp_path):
    outside = GeoPoint(10, 10, 44.5, 11.3)
    with pytest.raises(ValueError, match="outside the window"):
        build(BuildOptions(NAVILE, tmp_path, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, validate=False, geo=(outside,)))
