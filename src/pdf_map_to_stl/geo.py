"""Position points: where the map is on Earth, for the reader's navigation app.

One or two points of the map can be given with their latitude and longitude. On the
plate each point is marked by tall pins, higher than anything else so they are easy to
find: point 1 is one pin, point 2 two pins side by side. Their coordinates are written
in Braille in the bottom margin, in decimal degrees ("1: 44.51234, 11.34567"), the form
navigation apps accept (WGS 84, as GPS and web maps use).

Coordinates can be typed in any common form: ``44.51234``, ``44.51234 N``,
``N 44.51234``, ``-11.3``, ``44°30'44.4"N``, ``44 30 44.4 N``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

EARTH_RADIUS_M = 6_371_000.0
MAX_POINTS = 2


@dataclass(frozen=True)
class GeoPoint:
    x_mm: float  # on the PDF page, from its top-left corner (like --crop)
    y_mm: float
    lat: float  # decimal degrees, north positive
    lon: float  # decimal degrees, east positive

    def text(self, decimals: int = 5) -> str:
        """The coordinates as the build's language writes them (locales: position.format),
        e.g. "44.51234, 11.34567" in English, "44,51234 N 11,34567 E" in Italian."""
        from .i18n import num, t

        spec = f".{decimals}f"
        return t("position.format", lat=num(self.lat, spec), lon=num(self.lon, spec),
                 lat_abs=num(abs(self.lat), spec), lon_abs=num(abs(self.lon), spec),
                 ns=t("position.north") if self.lat >= 0 else t("position.south"),
                 ew=t("position.east") if self.lon >= 0 else t("position.west"))


def parse_coordinate(text: str, axis: str) -> float:
    """One latitude (``axis`` "lat") or longitude ("lon") in decimal degrees."""
    t = text.strip().upper().replace(",", ".")
    if set(re.findall(r"[A-Z]", t)) - set("NSEW"):
        raise ValueError(f"cannot read the coordinate {text!r}: the only letters allowed are N, S, E and W "
                         "(write west as W or as a minus sign)")
    if re.search(r"\d\.\d*\.", t):
        raise ValueError(f"cannot read the coordinate {text!r}: a number has two decimal points")
    hemis = re.findall(r"[NSEW]", t)
    numbers = re.findall(r"-?\d+(?:\.\d+)?", t)
    if not numbers or len(numbers) > 3 or len(hemis) > 1:
        raise ValueError(f"cannot read the coordinate {text!r}")
    d, *rest = (float(n) for n in numbers)
    if any(v >= 60 for v in rest):
        raise ValueError(f"{text!r}: minutes and seconds are below 60")
    value = abs(d) + sum(v / 60**i for i, v in enumerate(rest, 1))
    if d < 0 or (hemis and hemis[0] in "SW"):
        value = -value
    if hemis and (hemis[0] in "NS") != (axis == "lat"):
        raise ValueError(f"{text!r} is a {'latitude' if hemis[0] in 'NS' else 'longitude'}, expected a "
                         f"{'latitude' if axis == 'lat' else 'longitude'} here (latitude first)")
    limit = 90 if axis == "lat" else 180
    if abs(value) > limit:
        raise ValueError(f"{text!r}: a {'latitude' if axis == 'lat' else 'longitude'} is at most {limit} degrees")
    return value


# The middle of the map at the end of its file name, as a web map copies it: "Navile 1-5000 44.53571, 11.34964.pdf".
CENTRE_IN_NAME = re.compile(r"(?:[\s_]+|-)?(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)\s*$")  # a minus stays a sign


def centre_in_name(stem: str) -> tuple[str, str | None]:
    """A map's file name without the coordinate of the middle of the map at its end, and that
    coordinate as typed in "Middle of the map" ("44.53571, 11.34964"); None if the name has none.
    Whoever sends the map can give its coordinate this way (app.centre_from_name)."""
    m = CENTRE_IN_NAME.search(stem)
    if not m or abs(float(m[1])) > 90 or abs(float(m[2])) > 180 or not stem[:m.start()].strip(" _-"):
        return stem, None
    return stem[:m.start()].rstrip(" _-"), f"{m[1]}, {m[2]}"


# The printed map's scale in its file name: "1-4000" for 1:4000 (a colon cannot be in a Windows file name).
SCALE_IN_NAME = re.compile(r"(?:^|[\s_])1[-_](\d{3,6})(?=[\s_]|$)")


def name_parts(stem: str) -> tuple[str, float | None, str | None]:
    """What a map's file name says: its name, the printed map's scale ("1-4000" in the name) and
    the coordinate of the middle of the map at its end. "Navile 1-5000 44.53571, 11.34964" gives
    ("Navile", 5000.0, "44.53571, 11.34964"). Whoever sends a map can give both this way
    (output.scale_from_name, app.centre_from_name)."""
    name, centre = centre_in_name(stem)
    m = SCALE_IN_NAME.search(name)
    if not m or not 500 <= int(m[1]) <= 100_000:
        return name, None, centre
    rest = (name[:m.start()] + name[m.end():]).strip(" _-")
    return rest or name, float(m[1]), centre


def parse_geo(text: str) -> GeoPoint:
    """``X,Y,LAT,LON``: a point on the PDF page (mm from its top-left corner) and its
    latitude and longitude."""
    parts = [p for p in re.split(r"[,;]", text) if p.strip()]
    if len(parts) != 4:
        raise ValueError(f"a position point is X,Y,LATITUDE,LONGITUDE, got {text!r}")
    x, y = float(parts[0]), float(parts[1])
    return GeoPoint(x, y, parse_coordinate(parts[2], "lat"), parse_coordinate(parts[3], "lon"))


METRES_PER_DEGREE = 111_320.0  # of latitude


def on_earth(centre: tuple[float, float], dx_mm: float, dy_mm: float, map_scale: float, north_deg: float = 0.0) -> tuple[float, float]:
    """(latitude, longitude) of a place ``dx_mm`` to the right of the middle of the page and ``dy_mm`` below
    it, on a map 1:``map_scale`` whose middle is at ``centre`` and whose north points ``north_deg`` east of
    true north. The other way round of "Where I am" in the app (pick_template.html, placeOnPage)."""
    a, k = math.radians(north_deg), map_scale / 1000  # metres on the ground per mm on the page
    right, up = dx_mm * k, -dy_mm * k
    east, north = right * math.cos(a) + up * math.sin(a), up * math.cos(a) - right * math.sin(a)
    return (centre[0] + north / METRES_PER_DEGREE,
            centre[1] + east / (METRES_PER_DEGREE * math.cos(math.radians(centre[0]))))


def pins(index: int, x: float, y: float, diameter_mm: float) -> BaseGeometry:
    """Point ``index`` (1 or 2) as that many round pins, centred on (x, y)."""
    r, step = diameter_mm / 2, diameter_mm * 1.5
    offsets = [(i - (index - 1) / 2) * step for i in range(index)]
    return unary_union([Point(x + dx, y).buffer(r, 16) for dx in offsets])


def ground_distance_m(a: GeoPoint, b: GeoPoint) -> float:
    """Great-circle distance between two points (haversine)."""
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def qr_link(point: GeoPoint, template: str, decimals: int = 5) -> str:
    """The text of the QR code of a position point: ``template`` with its coordinates."""
    return template.format(lat=f"{point.lat:.{decimals}f}", lon=f"{point.lon:.{decimals}f}")


@lru_cache(maxsize=64)  # the head of a plate is tried in many ways with the same code (read it, do not change it)
def qr_matrix(text: str) -> list[list[int]]:
    """The dark (1) and light (0) squares of a QR code holding ``text``, without border.
    The error correction is at least M (15 % of the code can be damaged); higher when it
    fits in the same size."""
    import segno

    return [list(row) for row in segno.make(text, error="m", micro=False).matrix]


def check_points(points: list[GeoPoint], map_scale: float) -> list[str]:
    """Sentences for the description; with two points and a known map scale, a check that
    the coordinates agree with the map (a typing mistake would show here)."""
    if len(points) != 2 or not map_scale:
        return []
    a, b = points
    on_map_m = math.hypot(a.x_mm - b.x_mm, a.y_mm - b.y_mm) / 1000 * map_scale
    ground = ground_distance_m(a, b)
    from .i18n import t

    if ground <= 0:
        return [t("position.same_point")]
    diff = 100 * abs(on_map_m - ground) / ground
    line = t("position.check", ground=f"{ground:.0f}", on_map=f"{on_map_m:.0f}", scale=f"{map_scale:g}",
             diff=f"{diff:.0f}")
    if diff > 5:
        line += t("position.check_more")
    return [line]
