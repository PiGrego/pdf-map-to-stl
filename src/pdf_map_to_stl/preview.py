"""Images of the tactile model: a shaded relief (quick look without a slicer), the
tactile check overlay, and the chosen part of the map as it is printed on paper, with the
pieces the plate is cut into (``crop_image``). All are for sighted helpers;
description.txt says the same in text."""

from __future__ import annotations

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry.base import BaseGeometry

from .geometry import polygons
from .model3d import TactileModel
from .scene import Scene
from .validate import rasterize

CROP_LONG_SIDE_PX = 3000  # the crop picture's longer side
OUTSIDE_FADE = 0.75  # outside a polygon window the map is this much paler
CUT_COLOUR, HALO = (20, 20, 20), (255, 255, 255)

BACKGROUND = (255, 255, 255)
PLATE = (205, 205, 198)
TEXTURE_SHADE = 0.8  # textures drawn a little darker than their class
BRAILLE = (40, 40, 40)
GROOVE_SHADE = 0.7  # the bottom of a groove, darker than what it is cut into...
HOLLOW = (150, 150, 145)  # ...and lighter in the compass rose, which is drawn black

# Okabe-Ito colours: distinguishable with colour-vision deficiencies.
CHECK_COLOURS = {
    "thin_parts": ((213, 94, 0), "thin part"),
    "narrow_gaps": ((230, 159, 0), "narrow gap"),
    "low_steps": ((0, 114, 178), "areas that feel the same"),
    "hidden_objects": ((204, 121, 167), "object barely raised"),
    "small_areas": ((86, 180, 233), "small isolated area"),
}


def _mask(g: BaseGeometry, size: tuple[int, int], px_per_mm: float) -> np.ndarray:
    # Model y points up; rasterize with y down, then flip rows.
    return rasterize(g, size, px_per_mm)[::-1]


def relief_image(t: TactileModel, colours: dict, px_per_mm: float = 8.0) -> Image.Image:
    w, h = round(t.width_mm * px_per_mm), round(t.height_mm * px_per_mm)
    plate = _mask(t.plate, (w, h), px_per_mm)
    z = np.zeros((h, w), np.float32)
    rgb = np.full((h, w, 3), BACKGROUND, np.float32)
    rgb[plate] = PLATE
    for layer in sorted(t.layers, key=lambda lyr: lyr.height_mm):
        mask = _mask(layer.geom, (w, h), px_per_mm) & plate
        if layer.role == "groove":  # cut into what is there (a building, the compass rose)
            z[mask] = layer.z0_mm
            rgb[mask] = rgb[mask] * GROOVE_SHADE if layer.on != "north" else HOLLOW
            continue
        top = layer.height_mm
        sel = mask & (top >= z) if top >= 0 else mask
        z[sel] = top
        if layer.role in ("braille", "letters", "north", "frame", "edge", "pin", "scale_bar", "qr", "qr_frame"):
            rgb[sel] = BRAILLE
        elif layer.role == "texture":
            rgb[sel] = np.array(colours.get(layer.on, (255, 255, 255))) * TEXTURE_SHADE
        else:
            rgb[sel] = colours.get(layer.cls, (255, 255, 255))
    z += ground_heights(t, (w, h), px_per_mm) * plate  # slopes: the ground lifts everything on it
    # Lambertian hillshade, light from the north-west.
    gy, gx = np.gradient(z * px_per_mm)
    nx, ny, nz = -gx, gy, np.ones_like(z)
    n = np.sqrt(nx**2 + ny**2 + nz**2)
    light = np.array([-1.0, 1.0, 1.2])
    light /= np.linalg.norm(light)
    shade = np.clip((nx * light[0] + ny * light[1] + nz * light[2]) / n, 0, 1)
    out = rgb * np.where(plate, 0.45 + 0.55 * shade, 1.0)[..., None]
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def ground_heights(t: TactileModel, size: tuple[int, int], px_per_mm: float) -> np.ndarray:
    """Slopes: how high the ground stands at each pixel (0 without slopes): the smooth
    surface, or the terraces."""
    w, h = size
    out = np.zeros((h, w), np.float32)
    if t.surface is not None:
        xs = (np.arange(w) + 0.5) / px_per_mm
        ys = (h - np.arange(h) - 0.5) / px_per_mm  # rows go down, model y goes up
        gx, gy = np.meshgrid(xs, ys)
        inside = _mask(t.surface.area, size, px_per_mm)
        out[inside] = t.surface.at(gx[inside], gy[inside])
        return out
    for area, dz in t.relief:
        out[_mask(area, size, px_per_mm)] += dz
    return out


def terraces_image(t: TactileModel, colours: dict, px_per_mm: float = 8.0) -> Image.Image:
    """Slopes: the relief picture, darker where the ground is higher, so the inferred
    direction of the slopes can be checked at a glance."""
    base = np.asarray(relief_image(t, colours, px_per_mm), np.float32)
    size = (base.shape[1], base.shape[0])
    ground = ground_heights(t, size, px_per_mm)
    tint = ground / max(float(ground.max()), 1e-9)
    out = base * (1 - 0.6 * tint[..., None])
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def check_image(t: TactileModel, problems: dict[str, BaseGeometry], px_per_mm: float = 8.0) -> Image.Image:
    """Grey relief with problem spots in colour, and a key at the bottom."""
    grey = relief_image(t, {}, px_per_mm).convert("L").convert("RGB")
    arr = (np.asarray(grey, np.float32) * 0.6 + 100).clip(0, 255)
    size = (grey.width, grey.height)
    for key, (rgb, _) in CHECK_COLOURS.items():
        g = problems.get(key)
        if g is not None and not g.is_empty:
            arr[_mask(g.buffer(0.3), size, px_per_mm)] = rgb
    img = Image.fromarray(arr.astype(np.uint8))
    key_h = 22 * len(CHECK_COLOURS) + 10
    out = Image.new("RGB", (img.width, img.height + key_h), BACKGROUND)
    out.paste(img, (0, 0))
    dw = ImageDraw.Draw(out)
    for i, (rgb, label) in enumerate(CHECK_COLOURS.values()):
        y = img.height + 8 + 22 * i
        dw.rectangle([10, y, 26, y + 14], fill=rgb)
        dw.text((34, y), label, fill=(0, 0, 0))
    return out


def _font(px: int):
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    return ImageFont.load_default(size=px)


def draw_pieces(img: Image.Image, pieces: dict, to_px, inside: tuple[float, float, float, float] | None = None) -> Image.Image:
    """The cuts of a plate in pieces (pieces.py) on a picture of it, each piece's name in its
    middle, each tab that goes into the next piece and each key as a small bow tie on its cut. ``to_px`` turns plate mm (x, y up) into
    picture pixels; ``inside`` (plate mm) is the part of the plate the picture shows, where the
    names go."""
    out = img.convert("RGB")
    dw = ImageDraw.Draw(out)
    w, h = out.size
    line = max(4, round(min(w, h) / 250))
    for x in pieces["cuts_x_mm"]:
        px = to_px(x, 0)[0]
        if 0 < px < w:
            dw.line([(px, 0), (px, h)], fill=HALO, width=3 * line)
            dw.line([(px, 0), (px, h)], fill=CUT_COLOUR, width=line)
    for y in pieces["cuts_y_mm"]:
        py = to_px(0, y)[1]
        if 0 < py < h:
            dw.line([(0, py), (w, py)], fill=HALO, width=3 * line)
            dw.line([(0, py), (w, py)], fill=CUT_COLOUR, width=line)
    for j in pieces.get("joints") or []:  # each tab as it goes into the next piece
        along = [to_px(x, y) for x, y in j["outline_mm"]]
        for colour, width in ((HALO, 3 * line), (CUT_COLOUR, line)):
            dw.line([*along, along[0]], fill=colour, width=width, joint="curve")
    for key in pieces.get("keys") or []:
        dw.polygon([to_px(x, y) for x, y in bow_tie(key, pieces["key"])], fill=HALO, outline=CUT_COLOUR, width=max(2, line // 2))
    font = _font(max(18, round(min(w, h) / 25)))
    for piece in pieces["pieces"]:
        x0, y0, x1, y1 = piece["box_mm"]
        if inside is not None:
            x0, y0, x1, y1 = max(x0, inside[0]), max(y0, inside[1]), min(x1, inside[2]), min(y1, inside[3])
            if x1 <= x0 or y1 <= y0:
                continue
        cx, cy = to_px((x0 + x1) / 2, (y0 + y1) / 2)
        box = dw.textbbox((cx, cy), piece["name"], font=font, anchor="mm")
        pad = font.size // 4
        dw.rounded_rectangle([box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad], radius=pad, fill=HALO,
                             outline=CUT_COLOUR, width=line)
        dw.text((cx, cy), piece["name"], font=font, fill=CUT_COLOUR, anchor="mm")
    return out


def bow_tie(key: dict, size: dict) -> list[tuple[float, float]]:
    """The corners of a key's pocket (pieces.key_shape), plate mm, from ``report.json``'s
    ``pieces.keys`` and ``pieces.key``."""
    a, b, c = size["length_mm"] / 2, size["width_mm"] / 2, size["waist_mm"] / 2
    corners = [(-a, -b), (0, -c), (a, -b), (a, b), (0, c), (-a, b)]
    if key["axis"] == "y":  # turned by a quarter, as on a cut across
        corners = [(-y, x) for x, y in corners]
    return [(key["x_mm"] + x, key["y_mm"] + y) for x, y in corners]


def plate_pieces_image(img: Image.Image, t: TactileModel, pieces: dict, px_per_mm: float = 8.0) -> Image.Image:
    """``relief_image`` with the cuts and the names of the pieces."""
    return draw_pieces(img, pieces, lambda x, y: (x * px_per_mm, (t.height_mm - y) * px_per_mm))


def crop_image(scene: Scene, t: TactileModel, pieces: dict | None = None, long_px: int = CROP_LONG_SIDE_PX) -> Image.Image:
    """The chosen part of the map as it is printed on paper (7 December 2026: "l'immagine del
    ritaglio stampato 3D"): the window's box rendered from the PDF, paler outside a polygon
    window, with its edge; and the cuts and names of the pieces, if the plate is in pieces."""
    x0, y0, x1, y1 = scene.page_rect
    k = long_px / max(x1 - x0, y1 - y0)  # pixels per PDF point
    with pymupdf.open(scene.path) as doc:
        pix = doc[scene.page_number].get_pixmap(matrix=pymupdf.Matrix(k, k), clip=pymupdf.Rect(scene.page_rect), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    if scene.is_polygon:
        arr = np.asarray(img, np.float32).copy()
        out = ~rasterize(scene.window, img.size, k, (x0, y0))
        arr[out] = arr[out] * (1 - OUTSIDE_FADE) + 255 * OUTSIDE_FADE
        img = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
        dw = ImageDraw.Draw(img)
        width = max(2, round(long_px / 800))
        for p in polygons(scene.window):
            dw.line([((x - x0) * k, (y - y0) * k) for x, y in p.exterior.coords], fill=CUT_COLOUR, width=width)
    if not pieces:
        return img
    mx0, my1 = t.map_box[0], t.map_box[3]

    def to_px(x: float, y: float) -> tuple[float, float]:  # plate mm -> picture pixels
        return (x - mx0) / t.scale * k, (my1 - y) / t.scale * k

    return draw_pieces(img, pieces, to_px, inside=t.map_box)
