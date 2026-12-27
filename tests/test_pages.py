"""The generated HTML pages carry their data and nothing is left of the placeholders."""

import json
import re

import pytest
from sample_map import CROP_MM, NAVILE, TEST_WIDTH_MM

from pdf_map_to_stl import i18n
from pdf_map_to_stl.pick import write_picker
from pdf_map_to_stl.pipeline import BuildOptions, build


def _embedded_json(html: str, var: str) -> dict:
    m = re.search(rf"const {var} = (\{{.*?\}});\n", html, re.DOTALL)
    assert m, f"{var} not found"
    return json.loads(m.group(1))


@pytest.mark.parametrize("code", i18n.languages())
def test_a_field_named_in_a_text_is_on_the_pages(code):
    """The picture of the map told a blind reader to write the area under "Finestra": no field had that name (21 December 2026)."""
    texts = i18n.catalogue(code)
    fields = {re.sub(r" \(mm\)$", "", v) for v in texts.values()}
    named = {(k, re.sub(r" \(mm\)$", "", name)) for k, v in texts.items() if k.startswith(("pick.", "tuner.", "allsettings.", "app."))
             for name in re.findall(r"[«“]([^«»“”{]+)[»”]", v)} - {("app.closed", "Mappe tattili"), ("app.no_maps", "maps")}  # an icon, a folder
    assert len(named) > 8 and not {(k, name) for k, name in named if name not in fields}
    for key in ("pick.tip_rect", "pick.tip_poly", "pick.tip_fixed"):  # without a mouse too (another blind reader, 23 December)
        assert {"it": "Con la tastiera", "en": "With the keyboard"}[code] in texts[key], key


@pytest.mark.slow
def test_picker_page_has_page_image_and_size(tmp_path):
    out = tmp_path / "pick.html"
    write_picker(NAVILE, out)
    html = out.read_text(encoding="utf-8")
    assert "__PAGE_DATA__" not in html
    data = _embedded_json(html, "PAGE")
    assert data["image"].startswith("data:image/png;base64,")
    assert data["width_mm"] > 0 and data["height_mm"] > 0
    # Fixed size: the map's scale as printed on the page, and the usual margins of a plate.
    assert data["map_scale"] == 5000 and data["margins_mm"][0] > 0  # none at the bottom without coordinates (5 December 2026)
    assert 'value="fixed"' in html and 'id="slopes"' in html  # slopes stay a choice, off by default
    assert '<input type="checkbox" id="slopes" checked' not in html
    assert '<input type="checkbox" id="scalebar" checked' in html  # the scale bar is on unless unticked


@pytest.mark.slow
def test_tuner_page_lists_every_layer(tmp_path):
    r = build(BuildOptions(NAVILE, crop_mm=CROP_MM, width_mm=TEST_WIDTH_MM, out=tmp_path, validate=False))
    html = (tmp_path / "tuner.html").read_text(encoding="utf-8")
    assert "__MODEL_DATA__" not in html
    data = _embedded_json(html, "MODEL")
    assert {lyr["class"] for lyr in data["layers"]} == {lyr["class"] for lyr in r["layers"]}
    assert data["base_mm"] == r["model"]["base_mm"]
