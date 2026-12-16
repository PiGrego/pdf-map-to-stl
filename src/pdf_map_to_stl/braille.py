"""Uncontracted 6-dot Braille: text to dot positions in millimetres.

Letters a-z, digits (number sign + a-j), space, and a few punctuation marks, in the
Braille code of the current language (``i18n``; ``BRAILLE_CODES``): Italian Braille has
its own cells for the accented letters (a with grave accent: dots 12356, ...) and a
different question mark (dots 26) from English. Other accented letters are reduced to
their base letter, and capitals are written as lowercase (no capital sign), which
keeps labels short. A mark a language's table does not have is left out; ``unwritten``
says which, so build_notes.txt can tell the operator.

Cell layout (dot numbers)::

    1 4
    2 5
    3 6
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from . import i18n

LETTERS = {
    "a": "1", "b": "12", "c": "14", "d": "145", "e": "15", "f": "124", "g": "1245",
    "h": "125", "i": "24", "j": "245", "k": "13", "l": "123", "m": "134", "n": "1345",
    "o": "135", "p": "1234", "q": "12345", "r": "1235", "s": "234", "t": "2345",
    "u": "136", "v": "1236", "w": "2456", "x": "1346", "y": "13456", "z": "1356",
}  # fmt: skip
DIGITS = {str(d): LETTERS["jabcdefghi"[d]] for d in range(10)}
PUNCTUATION = {",": "2", ";": "23", ":": "25", ".": "256", "!": "235", "?": "236", "-": "36", "'": "3", "/": "34",
               "(": "2356", ")": "2356", "\u201c": "236", "\u201d": "356"}
# What each language's Braille code adds to the letters a-z and the digits: its accented
# letters and its punctuation. Italian follows the Codice Braille italiano (Biblioteca Italiana
# per i Ciechi "Regina Margherita", table "a sei punti", pp. 7-10,
# https://www.bibliotecaciechi.it/wp-content/uploads/2022/03/Codice_Braille.pdf): the slash is
# dots 34, the same cell as i with grave accent ("e/o"); round brackets are dots 2356, open and
# closed alike; quotes open with 236 and close with 356.
BRAILLE_CODES = {
    "en": {"accents": {}, "punctuation": PUNCTUATION},
    "it": {
        "accents": {"\u00e0": "12356", "\u00e8": "2346", "\u00e9": "123456", "\u00ec": "34", "\u00f2": "346",
                    "\u00f3": "346", "\u00f9": "23456"},
        "punctuation": {",": "2", ";": "23", ":": "25", ".": "256", "!": "235", "?": "26", "-": "36", "'": "3",
                        "/": "34", "(": "2356", ")": "2356", "\u201c": "236", "\u201d": "356"},
    },
}
# Signs written with the cell of another: the codes have one hyphen (dots 36) for every dash,
# one apostrophe, and the same quotes for every kind of quotation mark.
SAME_AS = {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
           "\u2019": "'", "\u2018": "'", "\u00ab": "\u201c", "\u00bb": "\u201d", "\u201e": "\u201c"}
NUMBER_SIGN = "3456"
LETTER_SIGN = "56"  # after a number, before a letter a-j, so it is not read as a digit

# (column, row) of each dot inside a cell
DOT_POSITION = {"1": (0, 0), "2": (0, 1), "3": (0, 2), "4": (1, 0), "5": (1, 1), "6": (1, 2)}


@dataclass(frozen=True)
class BrailleSpec:
    """Physical Braille size. Defaults follow common standards for embossed Braille
    (dot base about 1.5 mm, 2.5 mm between dots, 6 mm between cells, 10 mm between
    lines), with dots a little higher than on paper because printed plastic is harder."""

    dot_diameter_mm: float = 1.5
    dot_height_mm: float = 0.6
    dot_spacing_mm: float = 2.5
    cell_spacing_mm: float = 6.0
    line_spacing_mm: float = 10.0
    dot_shape: str = "dome"  # "dome": rounded, no sharp tip when printed; "cone": a cut cone

    @property
    def cell_height_mm(self) -> float:
        return 2 * self.dot_spacing_mm + self.dot_diameter_mm


def to_cells(text: str, code: str | None = None) -> list[str]:
    """Text -> list of cells, each a string of dot numbers ("" = blank cell), in the
    Braille code of language ``code`` (default: the current language)."""
    return _cells(text, code)[0]


def unwritten(texts: list[str] | str, code: str | None = None) -> dict[str, str]:
    """The signs of ``texts`` the Braille cannot write as they are: sign -> "" when it is left
    out, or the letter it is written as (u for u with diaeresis). Empty when all is written."""
    out: dict[str, str] = {}
    for text in [texts] if isinstance(texts, str) else texts:
        out.update(_cells(text, code)[1])
    return out


def _cells(text: str, code: str | None) -> tuple[list[str], dict[str, str]]:
    table = BRAILLE_CODES.get(code or i18n.language(), BRAILLE_CODES["en"])
    accents, punctuation = table["accents"], table["punctuation"]
    changed: dict[str, str] = {}
    chars, quote_open = [], False
    for ch in unicodedata.normalize("NFC", " ".join(text.split()).lower()):  # one blank between words
        if ch == '"':  # straight quotes: open, then close
            quote_open = not quote_open
            ch = "“" if quote_open else "”"
        ch = SAME_AS.get(ch, ch)
        if ch in accents or ch in punctuation or ch.isspace() or ch in LETTERS or ch in DIGITS:
            chars.append(ch)
            continue
        base = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        if base and all(c in LETTERS or c in DIGITS for c in base):  # u with diaeresis -> u
            changed[ch] = base
            chars.append(base)
        else:  # no cell for it: left out
            changed[ch] = ""
    plain = "".join(chars)
    cells: list[str] = []
    in_number = False
    for ch in plain:
        if ch in accents:
            cells.append(accents[ch])
            in_number = False
            continue
        if ch.isdigit():
            if not in_number:
                cells.append(NUMBER_SIGN)
                in_number = True
            cells.append(DIGITS[ch])
            continue
        if ch in LETTERS:
            if in_number and ch in "abcdefghij":
                cells.append(LETTER_SIGN)
            cells.append(LETTERS[ch])
        elif ch in punctuation:
            cells.append(punctuation[ch])
            if ch in ".,":  # decimal point / thousands separator keep the number going
                continue
        elif ch.isspace():
            cells.append("")
        in_number = False
    return cells, changed


def wrap(text: str, max_cells: int) -> list[str]:
    """Split text into lines of at most ``max_cells`` cells, breaking at spaces."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and len(to_cells(candidate)) > max_cells:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def dot_centres(text: str, spec: BrailleSpec, x0: float, y_top: float) -> list[tuple[float, float]]:
    """Centres (mm) of the raised dots of one line of text. ``x0`` is the left edge of the
    first cell, ``y_top`` the top edge of the cells (model y points up)."""
    r = spec.dot_diameter_mm / 2
    out = []
    for i, cell in enumerate(to_cells(text)):
        for dot in cell:
            col, row = DOT_POSITION[dot]
            out.append((x0 + r + i * spec.cell_spacing_mm + col * spec.dot_spacing_mm, y_top - r - row * spec.dot_spacing_mm))
    return out


def width_mm(text: str, spec: BrailleSpec) -> float:
    n = len(to_cells(text))
    return 0.0 if n == 0 else (n - 1) * spec.cell_spacing_mm + spec.dot_spacing_mm + spec.dot_diameter_mm
