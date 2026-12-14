"""The window "All settings" (allsettings.py): every setting of config/default.toml, with what it does
in Italian and in English, saved key by key with those of page 2 ("dall'interfaccia sarebbe top aprire
una finestra con tutti tutti i settings", 7 December 2026). The pages in a browser: tests/test_app_pages.py.
"""

import tomllib
from dataclasses import fields

import pytest

from pdf_map_to_stl import allsettings, i18n
from pdf_map_to_stl.config import (
    CLASS_KEYS,
    DEFAULT_CONFIG,
    Texture,
    load_config,
    settings_dict,
    to_toml,
)


def _every(data):
    return [e for g in data["groups"] for e in g["settings"] + [x for s in g["groups"] for x in s["settings"]]]


@pytest.mark.parametrize("preset", ["detailed", "simple"])
def test_every_setting_of_the_file_is_in_the_window(preset):
    raw = tomllib.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    raw.pop("symbol")
    start, _ = allsettings.starting_values(preset)
    missing = set(allsettings.flat(raw)) - set(start) - set(allsettings.LEFT_OUT)
    assert not missing
    assert not any(k.startswith(("symbol", "recognition.known")) for k in start)  # lists of their own
    keys = {e["key"] for e in _every(allsettings.page_data("it", preset, ""))}
    assert keys == set(start) and len(keys) > 600  # 196 of the sections, the others of each class and texture
    if preset == "simple":  # the simple plate starts from its profile
        assert start["description.style"] == "short" and start["class.barrier.same_as"] == "forbidden"


@pytest.mark.parametrize("code", ["it", "en"])
def test_every_setting_says_what_it_does_in_both_languages(code):
    assert set(i18n.languages()) == {"it", "en"}
    start, _ = allsettings.starting_values("detailed")
    texts = allsettings.explanations(code)
    assert not [k for k in start if not texts.get(allsettings.help_key(k), "").strip()]
    assert {f"class.{k}" for k in CLASS_KEYS} <= set(texts)  # also those no class of the file has
    assert {f"texture.{f.name}" for f in fields(Texture) if f.name != "name"} <= set(texts)
    assert {f"sections.{s}" for s in allsettings.ORDER} <= set(texts)
    known = {allsettings.help_key(k) for k in start} | {f"class.{k}" for k in CLASS_KEYS}
    known |= {f"texture.{f.name}" for f in fields(Texture)} | {f"sections.{s}" for s in allsettings.ORDER}
    assert not set(texts) - known  # no explanation of a setting that is not there
    assert set(texts) == set(allsettings.explanations("en"))  # the same keys in both
    page = allsettings.page_data(code, "detailed", "")
    assert all(e["help"] for e in _every(page)) and set(page["text"]) == set(allsettings.page_data("en", "detailed", "")["text"])


def test_each_setting_has_its_field():
    by_key = {e["key"]: e for e in _every(allsettings.page_data("it", "detailed", ""))}
    assert by_key["pieces.joint"]["choices"] == ["dovetail", "puzzle", "keys", "none"] and by_key["pieces.key_gap_mm"]["kind"] == "number"
    assert by_key["smoothing.line_join"]["choices"] == ["round", "mitre", "bevel"]
    assert by_key["class.paved.texture"]["choices"][0] == "none" and "dots" in by_key["class.paved.texture"]["choices"]
    assert by_key["features.rose_points"]["choices"] == [4, 8]
    assert by_key["generalize.blend_classes"]["kind"] == "list" and by_key["recognition.size_scale"]["kind"] == "auto"
    assert by_key["class.paved.label.it"]["value"] == "strada"
    assert by_key["letters.show"]["fixed"] == "Si sceglie nella pagina della mappa: «Scritte»."  # page 1 sets it at each build
    assert by_key["app.keep_builds"]["fixed"] and by_key["position.north_deg"]["fixed"]  # read when the app starts
    assert not by_key["pieces.key_gap_mm"]["fixed"]
    assert [g["id"] for g in allsettings.page_data("it", "detailed", "")["groups"]][:3] == ["output", "size", "pieces"]
    classes = next(g for g in allsettings.page_data("en", "detailed", "")["groups"] if g["id"] == "class")
    assert classes["title"] == "Classes: the layers of the plate" and classes["groups"][0]["title"] == "street (paved)"
    assert [e["name"] for e in classes["groups"][0]["settings"]][:3] == ["enabled", "role", "height_mm"]


def test_the_window_shows_what_is_saved_and_what_page_1_chose():
    saved = "[pieces]\nkey_gap_mm = 0.15\n\n[class.open_land]\ntexture = { kind = \"dots\", pitch_mm = 3.0, size_mm = 1.0 }\n"
    by_key = {e["key"]: e for e in _every(allsettings.page_data("it", "detailed", saved, {"letters.show": "both"}))}
    assert by_key["pieces.key_gap_mm"]["value"] == 0.15 and by_key["pieces.key_gap_mm"]["start"] == 0.1
    assert by_key["letters.show"]["value"] == "both"
    own = by_key["class.open_land.texture"]  # a pattern made in "Adjust" is one of the choices
    assert own["value"]["pitch_mm"] == 3.0 and own["value"] in own["choices"]


def test_changes_are_saved_key_by_key(tmp_path):
    page2 = "[output]\nbase_mm = 1.8\n\n[class.building]\nenabled = true\nheight_mm = 1.2\n"
    text = allsettings.apply_changes(page2, {"pieces.key_gap_mm": 0.15, "class.building.height_mm": 1.8,
                                             "class.paved.label.it": "via", "generalize.blend_classes": ["open_land"],
                                             "scale_bar.max_length_mm": 30}, [], "detailed", "it")
    data = tomllib.loads(text)
    assert data["pieces"]["key_gap_mm"] == 0.15 and data["class"]["building"] == {"enabled": True, "height_mm": 1.8}
    assert data["output"]["base_mm"] == 1.8  # what page 2 saved stays
    assert isinstance(data["scale_bar"]["max_length_mm"], int)  # as the file writes it
    used = settings_dict(_load(tmp_path, text))  # the build uses them: they are in its settings_used.toml
    assert used["pieces"]["key_gap_mm"] == 0.15 and used["class"]["paved"]["label"]["it"] == "via"
    assert used["generalize"]["blend_classes"] == ["open_land"]

    # Back to the starting value: out of the settings.
    back = tomllib.loads(allsettings.apply_changes(text, {}, ["pieces.key_gap_mm", "class.building.height_mm"], "detailed", "it"))
    assert "pieces" not in back and back["class"]["building"] == {"enabled": True}

    # "Update" in page 2 writes all of its fields: they win, the others stay.
    merged = tomllib.loads(allsettings.merge_settings(text, page2))
    assert merged["class"]["building"]["height_mm"] == 1.2 and merged["pieces"]["key_gap_mm"] == 0.15
    assert allsettings.merge_settings("", page2) == page2  # nothing saved before: as page 2 wrote it


def _load(folder, text):
    f = folder / "settings.toml"
    f.write_text(text, encoding="utf-8")
    cfg = load_config(settings=(str(f),))
    load_config()  # the default language for the other tests
    return cfg


@pytest.mark.parametrize("changes, reset, says", [
    ({"letters.show": "both"}, [], "non si cambia qui"),  # page 1 chooses it
    ({"app.keep_builds": 3}, [], "non si cambia qui"),  # the whole app's
    ({"recognition.known": []}, [], "non si cambia qui"),  # "Symbols" in page 2
    ({"pieces.no_such_thing": 1}, [], "non si cambia qui"),
    ({}, ["output.language"], "non si cambia qui"),
    ({"pieces.key_gap_mm": 5.0}, [], "Questi valori non vanno"),  # no key would be left
    ({"smoothing.line_join": "zigzag"}, [], "Questi valori non vanno"),
])
def test_what_does_not_go_is_said(changes, reset, says):
    with pytest.raises(ValueError, match=says):
        allsettings.apply_changes("", changes, reset, "detailed", "it")


def test_a_written_file_reads_back():
    data = {"class": {"open_land": {"texture": {"kind": "dots", "pitch_mm": 3.0, "size_mm": 1.0}, "label": {"it": "verde"}}},
            "recognition": {"known": [{"kind": "fill", "rgb": "#0073bd", "class": "water"}]}, "pieces": {}}
    text = allsettings.settings_text(data, "a header")
    assert text.startswith("# a header") and "[pieces]" not in text  # empty sections are left out
    assert tomllib.loads(text) == {k: v for k, v in data.items() if v} == tomllib.loads(to_toml(tomllib.loads(text)))
