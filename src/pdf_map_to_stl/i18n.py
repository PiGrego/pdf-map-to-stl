"""Languages: every text a reader touches or hears, and every message an operator reads.

The texts of each language live in ``locales/<code>.toml``: sections of short templates
with ``{name}`` placeholders. English (``en``) is complete and is the fallback for any
text another language does not have yet. Each language also has its Braille code
(``braille.BRAILLE_CODES``): Italian Braille, for one, has its own accented letters and
question mark.

The language of a build is ``output.language`` (default "it"), or ``--lang`` on the
command line. To add a language: copy ``locales/en.toml`` to ``locales/<code>.toml``,
translate the texts (keep the ``{placeholders}``), add the class labels of the
legend in ``config/default.toml`` (``label = { en = "...", <code> = "..." }``) and, if
its Braille code differs from English, its table in ``braille.py``.
"""

from __future__ import annotations

import tomllib
from functools import cache
from importlib import resources

FALLBACK = "en"
DEFAULT = "it"
_current = DEFAULT


def _locales():
    return resources.files(__package__).joinpath("locales")


def languages() -> list[str]:
    """Codes of the languages there are texts for."""
    return sorted(p.name.removesuffix(".toml") for p in _locales().iterdir() if p.name.endswith(".toml"))


@cache
def catalogue(code: str) -> dict[str, str]:
    """All texts of a language, keyed "section.name"."""
    data = tomllib.loads(_locales().joinpath(f"{code}.toml").read_text(encoding="utf-8"))
    flat: dict[str, str] = {}

    def walk(prefix: str, d: dict) -> None:
        for k, v in d.items():
            key = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                walk(key, v)
            else:
                flat[key] = v

    walk("", data)
    return flat


def set_language(code: str) -> None:
    global _current
    if code not in languages():
        raise ValueError(f"unknown language {code!r}: available {', '.join(languages())} (output.language, --lang)")
    _current = code


def language() -> str:
    return _current


def _text(key: str) -> str | None:
    text = catalogue(_current).get(key)
    return catalogue(FALLBACK).get(key) if text is None else text


def t(key: str, **values) -> str:
    """The text ``key`` in the current language, with its placeholders filled in.

    A text that depends on a count is a table with a form for one and a form for the
    other numbers, ``key = { one = "{n} parte", other = "{n} parti" }``; the value ``n``
    chooses the form."""
    text = _text(key)
    if text is None and "n" in values:
        text = _text(f"{key}.{'one' if values['n'] == 1 else 'other'}")
    if text is None:
        raise KeyError(f"no text {key!r} in locales/{_current}.toml or locales/{FALLBACK}.toml")
    return text.format(**values) if values else text


def version_text() -> str:
    """"Versione del programma: 0.3.0, del 5 dicembre 2026.": which version made a plate, for
    whoever reports a problem (the foot of the app's first page, build_notes.txt)."""
    from . import __date__, __version__
    year, month, day = (int(p) for p in __date__.split("-"))
    return t("version.line", version=__version__, day=day, month=t(f"version.month_{month}"), year=year)


def whole(n: int) -> str:
    """A whole number with its thousands marked as the current language marks them (1.293.458 in Italian)."""
    return format(int(n), ",d").replace(",", t("number.thousands_mark"))


def num(x: float, spec: str = "g") -> str:
    """A number written as the current language writes it (2,5 in Italian, 2.5 in English)."""
    s = format(x, spec)
    return s.replace(".", t("number.decimal_mark"))
