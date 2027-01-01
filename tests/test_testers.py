"""What the people who try the program need (5 December 2026): a short guide in Italian,
COME_PROVARE.md, that names the app's own words, and the version of the program on the
first page and in build_notes.txt, so whoever reports a problem can say which one they tried."""

import datetime
import re
import tomllib

import pytest
from sample_map import ROOT

from pdf_map_to_stl import __date__, __version__, i18n
from pdf_map_to_stl.app import make_server
from pdf_map_to_stl.cli import _default_out
from pdf_map_to_stl.config import load_config
from pdf_map_to_stl.geo import centre_in_name, name_parts
from pdf_map_to_stl.pick import picker_data
from pdf_map_to_stl.pipeline import set_map_scale

GUIDE = ROOT / "COME_PROVARE.md"

# What the app says or shows, as the guide names it: if the app changes a word, the guide must too.
APP_WORDS = ["Mappa", "Altre opzioni", "Aggiungi una mappa (PDF)", "Tavoletta", "Dettagliata", "Semplice", "Scritte",
             "Braille", "Braille e testo in nero", "Solo testo in nero", "Centro della mappa", "Dove sono io", "Trovato.",
             "Sei vicino al bordo.", "Costruisci", "Ferma", "Fatta.", "Salva i file", "Regola",
             "Altro", "Unisci a…", "Aggiorna", "Nome sulla tavoletta", "Lingua della tavoletta", "Cono segnaposto", "Dove scelgo io", "Piatto di stampa",
             "Mostra le spiegazioni", "Lingua dell'interfaccia", "Tutte le regolazioni"]


def _italian_texts() -> set[str]:
    return set(i18n.catalogue("it").values())


def test_the_version_and_its_day():
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    day = datetime.date.fromisoformat(__date__)
    try:
        i18n.set_language("it")
        month = f"version.month_{day.month}"
        assert i18n.version_text() == f"Versione del programma: {__version__}, del {day.day} {i18n.t(month)} {day.year}."
        i18n.set_language("en")
        assert i18n.version_text() == f"Program version: {__version__}, of {day.day} {i18n.t(month)} {day.year}."
    finally:
        load_config()  # the default language again


def test_the_package_takes_its_version_from_one_place():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" not in project["project"] and "version" in project["project"]["dynamic"]
    assert project["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "pdf_map_to_stl.__version__"}


def test_every_texture_has_a_name_in_every_language():
    """The "Adjust" window lists the textures by name: "big_dots" was shown as it is."""
    kinds = {name for name in tomllib.loads((ROOT / "config" / "default.toml").read_text(encoding="utf-8"))["texture"]}
    for code in i18n.languages():
        missing = {k for k in kinds if f"tuner.tex_name_{k}" not in i18n.catalogue(code)}
        assert not missing, (code, missing)


def test_the_middle_of_the_map_can_come_in_its_name():
    """The coordinate that comes with a map, at the end of its file name as a web map copies it."""
    assert centre_in_name("Navile 44.53571, 11.34964") == ("Navile", "44.53571, 11.34964")
    assert centre_in_name("Villa_Angeletti_44.5,11.3") == ("Villa_Angeletti", "44.5, 11.3")
    assert centre_in_name("Rizzoli -33.86, 151.21") == ("Rizzoli", "-33.86, 151.21")
    for stem in ("orienteering-map-sample-Navile", "mappa 2019", "44.5, 11.3", "piano 95.5, 11.3", "sprint 1,2"):
        assert centre_in_name(stem) == (stem, None), stem
    assert _default_out(ROOT / "samples" / "Navile 1-5000 44.53571, 11.34964.pdf").name == "Navile"


@pytest.mark.slow
def test_the_scale_can_come_in_the_name_too():
    """"1-4000" for 1:4000: a colon cannot be in a Windows file name."""
    assert name_parts("Navile 1-5000 44.53571, 11.34964") == ("Navile", 5000.0, "44.53571, 11.34964")
    assert name_parts("Borgo_Panigale_1_4000") == ("Borgo_Panigale", 4000.0, None)
    for stem in ("sprint 1-2 notte", "mappa 1-50", "Navile"):
        assert name_parts(stem)[1] is None, stem
    viola = ROOT / "samples" / "Santa Viola 1-4000 44.504955, 11.298010.pdf"  # its page does not say it
    cfg = load_config()
    assert set_map_scale(cfg, None, viola, 0) == "the file name" and cfg.map_scale == 4000
    assert picker_data(viola)["map_scale"] == 4000  # "Fixed size" knows it at once
    off = load_config(overrides=("output.scale_from_name=false",))
    assert set_map_scale(off, None, viola, 0) != "the file name"
    load_config()


def test_the_samples_come_with_their_scale_middle_and_source():
    samples = sorted((ROOT / "samples").glob("*.pdf"))
    assert [name_parts(p.stem)[0] for p in samples] == ["Casteldebole", "Navile", "Santa Viola"]
    assert all(name_parts(p.stem)[1] and name_parts(p.stem)[2] for p in samples)
    readme = (ROOT / "samples" / "README.md").read_text(encoding="utf-8")
    assert "Night-BO" in readme and "https://nightbo.blogspot.com/" in readme
    assert all(f"`{p.name}`" in readme for p in samples)
    assert "Night-BO" in GUIDE.read_text(encoding="utf-8")


def test_the_app_lists_the_samples_without_their_coordinates(tmp_path):
    rules = load_config().app
    server, state = make_server("it", root=ROOT, rules=rules)
    try:
        names = [m["name"] for m in state.maps() if m["id"].startswith("samples/")]
        assert names == ["Casteldebole (samples)", "Navile (samples)", "Santa Viola (samples)"]
    finally:
        server.server_close()
        load_config()


def test_the_guide_uses_the_words_of_the_app():
    guide = " ".join(GUIDE.read_text(encoding="utf-8").split())  # a word may run over two lines
    texts = _italian_texts()
    for word in APP_WORDS:
        assert f'"{word}"' in guide or f"**{word}:**" in guide, word
        assert word in texts, word


def test_the_guide_gives_coordinates_the_app_finds():
    """A tester without a mouse tries the sample map with these (tests/test_coordinates.py)."""
    guide = GUIDE.read_text(encoding="utf-8")
    assert "`Navile 1-5000 44.53571, 11.34964.pdf`" in guide and "`44.53307, 11.3491`" in guide
    assert (ROOT / "samples" / "Navile 1-5000 44.53571, 11.34964.pdf").exists()
    assert "Installa.cmd" in guide and "build_notes" not in guide  # what a tester opens, not the files for printers
