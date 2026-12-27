"""Languages: every text a reader touches or hears, and every message an operator reads.

The texts of each language live in ``locales/<code>.toml``: sections of short templates
with ``{name}`` placeholders. English (``en``) is complete and is the fallback for any
text another language does not have yet. Each language also has its Braille code
(``braille.BRAILLE_CODES``): Italian Braille, for one, has its own accented letters and
question mark.

The language of a build is ``output.language`` (default "it"), or ``--lang`` on the
command line. Each thread has its own current language: in the app a build (the plate's
language) and the server answering the pages (the interface's) run at the same time, and
one must not change the other's words. A thread that has not chosen one uses the language
chosen last in the main thread (``--lang``, the app's start). To add a language: copy ``locales/en.toml`` to ``locales/<code>.toml`` and
``locales/settings/en.toml`` (what each setting does, for the app's window "All settings") to
``locales/settings/<code>.toml``, translate the texts (keep the ``{placeholders}``), add the class labels of the
legend in ``config/default.toml`` (``label = { en = "...", <code> = "..." }``) and, if
its Braille code differs from English, its table in ``braille.py``.
"""

from __future__ import annotations

import threading
import tomllib
from functools import cache
from importlib import resources

FALLBACK = "en"
DEFAULT = "it"
_main = DEFAULT  # the main thread's language: also that of the threads that have not chosen one
_thread = threading.local()  # the language each other thread has chosen (a build, a request of the app)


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
    """The current language of this thread (and, from the main thread, of every thread that has not chosen one)."""
    global _main
    if code not in languages():
        raise ValueError(f"unknown language {code!r}: available {', '.join(languages())} (output.language, --lang)")
    _thread.code = code
    if threading.current_thread() is threading.main_thread():
        _main = code


def language() -> str:
    """The current language of this thread."""
    return getattr(_thread, "code", _main)


def _text(key: str, code: str) -> str | None:
    text = catalogue(code).get(key)
    return catalogue(FALLBACK).get(key) if text is None else text


def t(key: str, **values) -> str:
    """The text ``key`` in the current language, with its placeholders filled in.

    A text that depends on a count is a table with a form for one and a form for the
    other numbers, ``key = { one = "{n} parte", other = "{n} parti" }``; the value ``n``
    chooses the form."""
    return text_in(language(), key, **values)


def text_in(code: str, key: str, **values) -> str:
    """The text ``key`` in the language ``code``, whatever the current one: the app's pages and
    messages speak the interface's language (``app.interface_language``), a build the plate's."""
    text = _text(key, code)
    if text is None and "n" in values:
        text = _text(f"{key}.{'one' if values['n'] == 1 else 'other'}", code)
    if text is None:
        raise KeyError(f"no text {key!r} in locales/{code}.toml or locales/{FALLBACK}.toml")
    return text.format(**values) if values else text


class Problem(ValueError):
    """What stops a build, with what to do about it: ``str()`` in the current language (a build's is the plate's),
    ``text(code)`` in another one (the app's pages say it in the interface's). ``values``: numbers that are not whole are
    written as that language writes them."""

    def __init__(self, key: str, **values):
        self.key, self.values = key, values
        super().__init__(self.text(language()))

    def text(self, code: str) -> str:
        mark = _text("number.decimal_mark", code)
        said = {k: format(round(v, 1), "g").replace(".", mark) if isinstance(v, float) else v for k, v in self.values.items()}
        return text_in(code, self.key, **said)


def version_text(code: str | None = None) -> str:
    """"Versione del programma: 0.3.0, del 5 dicembre 2026.": which version made a plate, for
    whoever reports a problem (the foot of the app's first page, build_notes.txt), in the
    language ``code`` (the current one if not given)."""
    from . import __date__, __version__
    code = code or language()
    year, month, day = (int(p) for p in __date__.split("-"))
    return text_in(code, "version.line", version=__version__, day=day, month=text_in(code, f"version.month_{month}"), year=year)


def whole(n: int) -> str:
    """A whole number with its thousands marked as the current language marks them (1.293.458 in Italian)."""
    return format(int(n), ",d").replace(",", t("number.thousands_mark"))


def num(x: float, spec: str = "g") -> str:
    """A number written as the current language writes it (2,5 in Italian, 2.5 in English)."""
    s = format(x, spec)
    return s.replace(".", t("number.decimal_mark"))
