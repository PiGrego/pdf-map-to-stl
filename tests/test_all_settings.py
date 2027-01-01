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
    assert keys == set(start) and len(keys) > 600  # 176 of the sections, the others of each class and texture
    if preset == "simple":  # the simple plate starts from its profile
        assert start["description.style"] == "short" and start["class.barrier.same_as"] == "forbidden"


@pytest.mark.parametrize("code", ["it", "en"])
def test_every_setting_says_what_it_does_in_both_languages(code):
    assert set(i18n.languages()) == {"it", "en"}
    start, _ = allsettings.starting_values("detailed")
    texts = allsettings.explanations(code)
    assert not [k for k in start if not all(s.strip() for s in texts.get(allsettings.help_key(k), [""]))]
    assert not [k for k, v in texts.items() if isinstance(v, list) and (len(v) != 2 or len(v[0]) > 40)]  # a title is a few words
    assert {f"class.{k}" for k in CLASS_KEYS} <= set(texts)  # also those no class of the file has
    assert {f"texture.{f.name}" for f in fields(Texture) if f.name != "name"} <= set(texts)
    assert {f"sections.{s}" for s in allsettings.ORDER} <= set(texts)
    known = {allsettings.help_key(k) for k in start} | {f"class.{k}" for k in CLASS_KEYS}
    known |= {f"texture.{f.name}" for f in fields(Texture)} | {f"sections.{s}" for s in allsettings.ORDER}
    assert not {k for k in texts if not k.startswith("options.")} - known  # no explanation of a setting that is not there
    assert set(texts) == set(allsettings.explanations("en"))  # the same keys in both
    page = allsettings.page_data(code, "detailed", "")
    assert all(e["help"] and e["title"] for e in _every(page)) and set(page["text"]) == set(allsettings.page_data("en", "detailed", "")["text"])


def test_what_page_1_chooses_is_said_by_the_name_of_its_field():
    """ "Si sceglie nella pagina della mappa: «d_point»": a field that was no longer there."""
    for code in i18n.languages():
        assert not [n for n in allsettings.PAGE_ONE.values() if f"pick.{n}" not in i18n.catalogue(code)]
    by_key = {e["key"]: e for e in _every(allsettings.page_data("it", "detailed", ""))}
    assert "«Cono segnaposto»" in by_key["position.auto"]["fixed"] and "«Piatto di stampa»" in by_key["size.bed_mm"]["fixed"]


def test_each_setting_has_its_field():
    by_key = {e["key"]: e for e in _every(allsettings.page_data("it", "detailed", ""))}
    assert by_key["pieces.joint"]["choices"] == ["dovetail", "puzzle", "none"] and by_key["pieces.joint_gap_mm"]["kind"] == "number"
    assert by_key["smoothing.line_join"]["choices"] == ["round", "mitre", "bevel"]
    assert by_key["class.paved.texture"]["choices"][0] == "none" and "dots" in by_key["class.paved.texture"]["choices"]
    assert by_key["features.north_style"]["choices"] == ["rose", "guide"] and by_key["features.rose_mm"]["kind"] == "number"
    assert by_key["features.north_style"]["fixed"]  # asked on page 1
    assert by_key["generalize.blend_classes"]["kind"] == "many" and by_key["recognition.size_scale"]["kind"] == "auto"
    assert by_key["class.paved.label.it"]["value"] == "strada"
    assert by_key["letters.show"]["fixed"] == "Si sceglie nella pagina della mappa: «Scritte»."  # page 1 sets it at each build
    assert by_key["app.keep_builds"]["fixed"] and by_key["position.north_deg"]["fixed"]  # read when the app starts
    assert by_key["pieces.joint_gap_mm"]["unit"] == "mm" and by_key["print.edge_layers"]["unit"] == "strati" and not by_key["position.decimals"]["unit"]
    assert not by_key["pieces.joint_mm"]["fixed"] and "«Tolleranza degli incastri»" in by_key["pieces.joint_gap_mm"]["fixed"]
    assert [g["id"] for g in allsettings.page_data("it", "detailed", "")["groups"]][:3] == ["output", "size", "pieces"]
    classes = next(g for g in allsettings.page_data("en", "detailed", "")["groups"] if g["id"] == "class")
    assert classes["title"] == "Layers: streets, buildings, trees…" and classes["groups"][0]["title"] == "street (paved)"
    assert [e["name"] for e in classes["groups"][0]["settings"]][:3] == ["enabled", "role", "height_mm"]


@pytest.mark.parametrize("code", ["it", "en"])
def test_every_choice_of_a_list_has_a_name(code):
    """ "Non si capisce quali sono le alternative rispetto il default" (14 December 2026)."""
    for e in _every(allsettings.page_data(code, "detailed", "")):
        if e["choices"] is None:
            continue
        assert len(e["names"]) == len(e["choices"])
        unnamed = [c for c, name in zip(e["choices"], e["names"]) if not name and c != ""]
        assert all(isinstance(c, int) for c in unnamed), e["key"]  # a number says it all


def test_the_basic_settings_are_the_ones_that_change_the_plate_most():
    page = allsettings.page_data("it", "detailed", "")
    start, _ = allsettings.starting_values("detailed")
    assert page["level"] == "basic" and allsettings.page_data("it", "detailed", "", level="advanced")["level"] == "advanced"
    assert not allsettings.BASIC - {allsettings.help_key(k) for k in start}  # every one is there
    shown = {allsettings.help_key(e["key"]) for e in _every(page) if e["basic"]}
    assert shown == allsettings.BASIC and len(shown) < 60  # none of them is chosen on page 1
    assert not any(e["basic"] for e in _every(page) if e["fixed"])


def test_settings_saved_by_an_earlier_version_do_not_show_what_is_gone():
    saved = "[pieces]\nkey_gap_mm = 0.15\njoint_mm = 5\n"
    by_key = {e["key"]: e for e in _every(allsettings.page_data("it", "detailed", saved))}
    assert "pieces.key_gap_mm" not in by_key and by_key["pieces.joint_mm"]["value"] == 5
    assert "key_gap_mm" not in allsettings.apply_changes(saved, {"output.base_mm": 2.4}, [], "detailed", "it")


def test_the_window_shows_what_is_saved_and_what_page_1_chose():
    saved = "[pieces]\njoint_mm = 6.5\n\n[class.open_land]\ntexture = { kind = \"dots\", pitch_mm = 3.0, size_mm = 1.0 }\n"
    by_key = {e["key"]: e for e in _every(allsettings.page_data("it", "detailed", saved, {"letters.show": "both"}))}
    assert by_key["pieces.joint_mm"]["value"] == 6.5 and by_key["pieces.joint_mm"]["start"] == 6
    assert by_key["letters.show"]["value"] == "both"
    own = by_key["class.open_land.texture"]  # a pattern made in "Adjust" is one of the choices
    assert own["value"]["pitch_mm"] == 3.0 and own["value"] in own["choices"]


def test_changes_are_saved_key_by_key(tmp_path):
    page2 = "[output]\nbase_mm = 1.8\n\n[class.building]\nenabled = true\nheight_mm = 1.2\n"
    text = allsettings.apply_changes(page2, {"pieces.joint_mm": 6.5, "class.building.height_mm": 1.8,
                                             "class.paved.label.it": "via", "generalize.blend_classes": ["open_land"],
                                             "scale_bar.max_length_mm": 30}, [], "detailed", "it")
    data = tomllib.loads(text)
    assert data["pieces"]["joint_mm"] == 6.5 and data["class"]["building"] == {"enabled": True, "height_mm": 1.8}
    assert data["output"]["base_mm"] == 1.8  # what page 2 saved stays
    assert isinstance(data["scale_bar"]["max_length_mm"], int)  # as the file writes it
    used = settings_dict(_load(tmp_path, text))  # the build uses them: they are in its settings_used.toml
    assert used["pieces"]["joint_mm"] == 6.5 and used["class"]["paved"]["label"]["it"] == "via"
    assert used["generalize"]["blend_classes"] == ["open_land"]

    # Back to the starting value: out of the settings.
    back = tomllib.loads(allsettings.apply_changes(text, {}, ["pieces.joint_mm", "class.building.height_mm"], "detailed", "it"))
    assert "pieces" not in back and back["class"]["building"] == {"enabled": True}

    # "Update" in page 2 writes all of its fields: they win, the others stay.
    merged = tomllib.loads(allsettings.merge_settings(text, page2))
    assert merged["class"]["building"]["height_mm"] == 1.2 and merged["pieces"]["joint_mm"] == 6.5
    assert allsettings.merge_settings("", page2) == page2  # nothing saved before: as page 2 wrote it


def _load(folder, text):
    f = folder / "settings.toml"
    f.write_text(text, encoding="utf-8")
    cfg = load_config(settings=(str(f),))
    load_config()  # the default language for the other tests
    return cfg


@pytest.mark.parametrize("changes, reset, says", [
    ({"letters.show": "both"}, [], "non si cambia qui"),  # page 1 chooses it
    ({"pieces.joint_gap_mm": 0.2}, [], "non si cambia qui"),  # this too (30 December 2026)
    ({"app.keep_builds": 3}, [], "non si cambia qui"),  # the whole app's
    ({"recognition.known": []}, [], "non si cambia qui"),  # "Symbols" in page 2
    ({"pieces.no_such_thing": 1}, [], "non si cambia qui"),
    ({}, ["output.language"], "non si cambia qui"),
    ({"pieces.joint_mm": 2.0}, [], "Questo valore non va bene"),  # a tab that small breaks
    ({"smoothing.line_join": "zigzag"}, [], "Questo valore non va bene"),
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
