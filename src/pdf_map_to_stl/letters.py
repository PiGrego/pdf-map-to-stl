"""Raised print letters: text to shapes in millimetres, for readers who do not read Braille.

Most blind people do not (docs/FONTI.md). The Italian guidelines (LVE, p. 88) ask for
Verdana capitals 10 mm high, with some letters redrawn so that a finger tells them apart.
The letters here are strokes drawn after that page, so no font is needed: B has two bowls
that part at once, E and F have a short middle bar, the leg of R starts where its bowl
ends, M and W reach the middle of the height, and an I keeps away from a stem beside it.

Letters are capitals. An accented one is written with an apostrophe after it (E', as on
Italian signs), which keeps every line at one height. A mark with no shape is left out.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, replace
from functools import cache

from shapely import affinity
from shapely.geometry import LineString, MultiPolygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

SHOW = ("braille", "both", "letters")
STYLES = ("plain", "lve")  # "plain": no serifs (an I is one stroke); "lve": the I with a bar at its foot and top, as in Verdana


@dataclass(frozen=True)
class LetterSpec:
    """Physical size of the raised letters; never scaled with the map (docs/FONTI.md)."""

    show: str = "both"  # what the plates are written in: "braille", "both" (since 8 December 2026) or "letters"
    style: str = "plain"  # "plain": no serifs, an I is one stroke (blind readers, 5 December 2026); "lve": the I of Verdana
    height_mm: float = 10.0  # of a capital
    stroke_mm: float = 1.2
    relief_mm: float = 1.2  # how high they stand
    gap_mm: float = 3.5  # between two letters
    scale: bool = True  # "both": the scale too, after the name ("1:1000") and beside the scale bar ("40 M")
    legend_max_width_mm: float = 170.0  # "both", legend_layout "beside": on a wider legend the letters go under the Braille
    legend_layout: str = "stacked"  # "both": "stacked" = the name in Braille, the same in letters under it, beside a sample
    # as tall as both; "beside" = the letters at the right of the Braille
    legend_height_mm: float = 7.0  # the capitals of the legend: smaller than on the plate, so name and sample stay close
    edge_layers: float = 1.0  # the top edge of each letter rounded by this many printed layers; 0 = sharp

    @property
    def stem_gap_mm(self) -> float:
        """More than ``gap_mm``, between an I and a letter with a stem (EDIFICI): 1.5 mm with letters 3.5 apart."""
        return self.gap_mm * 3 / 7

    @property
    def space_mm(self) -> float:
        """Between two words: 8 mm with letters 3.5 apart."""
        return self.gap_mm * 16 / 7

    @property
    def line_spacing_mm(self) -> float:
        """From a line to the next: 14 mm with capitals of 10."""
        return self.height_mm * 1.4

    def for_legend(self, least_mm: float = 0.0) -> LetterSpec:
        """These letters at ``legend_height_mm``: strokes and line spacing in proportion, the
        strokes never thinner than ``least_mm``."""
        k = self.legend_height_mm / self.height_mm
        return replace(self, height_mm=self.legend_height_mm, stroke_mm=max(self.stroke_mm * k, least_mm))

    @property
    def braille(self) -> bool:
        return self.show != "letters"

    @property
    def letters(self) -> bool:
        return self.show != "braille"

    def block_height_mm(self, lines: int) -> float:
        return (lines - 1) * self.line_spacing_mm + self.height_mm if lines else 0.0


class CloseWords(LetterSpec):
    """Letters with half the space between two words: a figure and its unit (40 M)."""

    @property
    def space_mm(self) -> float:
        return super().space_mm / 2


def _arc(cx: float, cy: float, rx: float, ry: float, start: float, end: float) -> list[tuple[float, float]]:
    n = max(4, math.ceil(abs(end - start) / 9))
    angles = [math.radians(start + (end - start) * i / n) for i in range(n + 1)]
    return [(cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in angles]


_O = _arc(0.40, 0.5, 0.40, 0.5, 0, 360)
# The strokes of each character (centre lines), one unit high.
STROKES: dict[str, list[list[tuple[float, float]]]] = {
    "A": [[(0, 0), (0.38, 1), (0.76, 0)], [(0.13, 0.33), (0.63, 0.33)]],
    "B": [[(0, 0), (0, 1), *_arc(0.28, 0.78, 0.24, 0.22, 90, -50), (0, 0.5)],
          [(0, 0.5), *_arc(0.30, 0.25, 0.28, 0.25, 50, -90), (0, 0)]],
    "C": [_arc(0.42, 0.5, 0.42, 0.5, 48, 312)],
    "D": [[(0, 0), (0, 1), *_arc(0.25, 0.5, 0.45, 0.5, 90, -90), (0, 0)]],
    "E": [[(0.5, 1), (0, 1), (0, 0), (0.5, 0)], [(0, 0.5), (0.27, 0.5)]],
    "F": [[(0.5, 1), (0, 1), (0, 0)], [(0, 0.5), (0.27, 0.5)]],
    "G": [[*_arc(0.42, 0.5, 0.42, 0.5, 48, 335), (0.80, 0.42), (0.48, 0.42)]],
    "H": [[(0, 0), (0, 1)], [(0.6, 0), (0.6, 1)], [(0, 0.5), (0.6, 0.5)]],
    "I": [[(0.17, 0), (0.17, 1)], [(0, 1), (0.34, 1)], [(0, 0), (0.34, 0)]],
    "J": [[(0.08, 1), (0.38, 1), (0.38, 0.25), *_arc(0.16, 0.25, 0.22, 0.25, 0, -130)]],
    "K": [[(0, 0), (0, 1)], [(0.58, 1), (0, 0.42)], [(0.2, 0.62), (0.6, 0)]],
    "L": [[(0, 1), (0, 0), (0.48, 0)]],
    "M": [[(0, 0), (0, 1), (0.38, 0.5), (0.76, 1), (0.76, 0)]],
    "N": [[(0, 0), (0, 1), (0.6, 0), (0.6, 1)]],
    "O": [_O],
    "P": [[(0, 0), (0, 1), *_arc(0.28, 0.73, 0.26, 0.27, 90, -90), (0, 0.46)]],
    "Q": [_O, [(0.50, 0.24), (0.80, -0.04)]],
    "R": [[(0, 0), (0, 1), *_arc(0.28, 0.73, 0.26, 0.27, 90, -90), (0, 0.46), (0.58, 0)]],
    "S": [[*_arc(0.29, 0.75, 0.27, 0.25, 35, 270), *_arc(0.29, 0.25, 0.29, 0.25, 90, -145)]],
    "T": [[(0.34, 0), (0.34, 1)], [(0, 1), (0.68, 1)]],
    "U": [[(0, 1), *_arc(0.31, 0.3, 0.31, 0.3, 180, 360), (0.62, 1)]],
    "V": [[(0, 1), (0.36, 0), (0.72, 1)]],
    "W": [[(0, 1), (0.2, 0), (0.46, 0.5), (0.72, 0), (0.92, 1)]],
    "X": [[(0, 0), (0.64, 1)], [(0, 1), (0.64, 0)]],
    "Y": [[(0, 1), (0.32, 0.5), (0.64, 1)], [(0.32, 0.5), (0.32, 0)]],
    "Z": [[(0, 1), (0.6, 1), (0, 0), (0.6, 0)]],
    "0": [_arc(0.30, 0.5, 0.30, 0.5, 0, 360)],
    "1": [[(0.02, 0.78), (0.26, 1), (0.26, 0)], [(0.02, 0), (0.5, 0)]],
    "2": [[*_arc(0.28, 0.72, 0.28, 0.28, 160, -30), (0, 0), (0.58, 0)]],
    "3": [_arc(0.26, 0.75, 0.26, 0.25, 150, -90), _arc(0.26, 0.25, 0.30, 0.25, 90, -150)],
    "4": [[(0.44, 0), (0.44, 1), (0, 0.3), (0.62, 0.3)]],
    "5": [[(0.52, 1), (0.08, 1), (0.06, 0.52), *_arc(0.25, 0.31, 0.31, 0.31, 120, -145)]],
    "6": [_arc(0.30, 0.31, 0.30, 0.31, 0, 360), _arc(0.46, 0.33, 0.46, 0.67, 180, 92)],
    "7": [[(0, 1), (0.56, 1), (0.18, 0)]],
    "8": [_arc(0.30, 0.76, 0.25, 0.24, 0, 360), _arc(0.30, 0.26, 0.30, 0.26, 0, 360)],
    "9": [_arc(0.30, 0.69, 0.30, 0.31, 0, 360), _arc(0.14, 0.67, 0.46, 0.67, 0, -88)],
    ".": [[(0, 0), (0, 0.02)]],
    ":": [[(0, 0.08), (0, 0.10)], [(0, 0.60), (0, 0.62)]],
    ",": [[(0.08, 0.05), (0.02, -0.12)]],
    "-": [[(0, 0.42), (0.36, 0.42)]],
    "'": [[(0, 1), (0, 0.74)]],
    "/": [[(0, 0), (0.42, 1)]],
}
PLAIN = {"I": [[(0, 0), (0, 1)]]}  # letters.style = "plain": the I without its bars ("il serif ... sulla I non è stato apprezzato")
STEM_LEFT = frozenset("BDEFHKLMNPR")  # letters that begin with a stem: they keep away from an I before them
STEM_RIGHT = frozenset("HMN")  # ...and those that end with one, from an I after them


def to_letters(text: str) -> str:
    """The characters that are written: capitals, figures and a few marks, single spaces."""
    out = ""
    for ch in unicodedata.normalize("NFC", " ".join(text.split())):
        base, *marks = unicodedata.normalize("NFD", ch)
        out += "".join(c for c in base.upper() if c in STROKES or c == " ")
        if any(m in "̀́" for m in marks) and base.upper() in STROKES:  # grave or acute
            out += "'"
    return " ".join(out.split())


@cache
def _glyph(ch: str, height: float, stroke: float, style: str = "plain") -> BaseGeometry:
    """One character, its left edge at x = 0 and its foot at y = 0."""
    h = height - stroke
    strokes = PLAIN.get(ch, STROKES[ch]) if style == "plain" else STROKES[ch]
    lines = [LineString([(x * h, y * h) for x, y in s]) for s in strokes]
    shape = unary_union([ln.buffer(stroke / 2, 8) for ln in lines])
    return affinity.translate(shape, -shape.bounds[0], stroke / 2)


def _gap(a: str, b: str, spec: LetterSpec) -> float:
    stems = (a == "I" and b in STEM_LEFT) or (b == "I" and a in STEM_RIGHT)
    return spec.gap_mm + (spec.stem_gap_mm if stems else 0.0)


def _placed(text: str, spec: LetterSpec) -> tuple[list[BaseGeometry], float]:
    """The characters of one line from x = 0 on, feet at y = 0, and the line's width."""
    x, shapes, before = 0.0, [], ""
    for ch in to_letters(text):
        if ch == " ":
            x, before = x + spec.space_mm, ""
            continue
        if before:
            x += _gap(before, ch, spec)
        glyph = _glyph(ch, spec.height_mm, spec.stroke_mm, spec.style)
        shapes.append(affinity.translate(glyph, x, 0))
        x, before = x + glyph.bounds[2], ch
    return shapes, x


def width_mm(text: str, spec: LetterSpec) -> float:
    return _placed(text, spec)[1]


def shape(text: str, spec: LetterSpec, x0: float, y_top: float) -> BaseGeometry:
    """One line of raised letters. ``x0`` is its left edge, ``y_top`` the top of the
    capitals (model y points up); a comma and the tail of Q go a little below."""
    shapes = _placed(text, spec)[0]
    return affinity.translate(unary_union(shapes), x0, y_top - spec.height_mm) if shapes else MultiPolygon()


def wrap(text: str, room_mm: float, spec: LetterSpec) -> list[str]:
    """Split text into lines at most ``room_mm`` wide, at spaces; a word that is wider than
    a line is cut."""
    lines: list[str] = []
    current = ""
    for word in to_letters(text).split():
        if current and width_mm(f"{current} {word}", spec) > room_mm:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
        while len(current) > 1 and " " not in current and width_mm(current, spec) > room_mm:
            n = next((k for k in range(len(current) - 1, 0, -1) if width_mm(current[:k], spec) <= room_mm), 1)
            lines.append(current[:n])
            current = current[n:]
    return [*lines, current] if current else lines
