"""Command line.

    pdf-map-to-stl pick   MAP.pdf             choose the window to convert: rectangle, polygon or
                                              fixed-size plate (pick.html)
    pdf-map-to-stl build  MAP.pdf [options]   convert to STL: one body + one STL per layer,
                                              legend, description, tuner.html, previews
    pdf-map-to-stl legend MAP.pdf [options]   stand-alone tactile legend of every symbol in a map
    pdf-map-to-stl size   MAP.pdf [options]   only the suggested print size (quick, builds nothing)

Settings (build and legend): every value in config/default.toml can be changed for one
build with --settings FILE (or a profile name: no_textures, as_drawn, heights_only) and
--set section.key=value. See docs/SETTINGS.md.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from . import i18n
from .config import load_config
from .geo import name_parts, parse_geo
from .pick import write_picker
from .pipeline import BuildOptions, LegendOptions, build, build_legend_sample, suggest
from .scene import check_pdf


def _rect(text: str) -> tuple[float, float, float, float]:
    try:
        x0, y0, x1, y1 = (float(v) for v in text.split(","))
    except ValueError as e:
        raise argparse.ArgumentTypeError("expected four numbers: x0,y0,x1,y1") from e
    return (x0, y0, x1, y1)


def _window(text: str) -> tuple[float, ...]:
    """--crop: four numbers are a rectangle (two corners), six or more a polygon."""
    try:
        v = tuple(float(x) for x in text.replace(";", ",").split(",") if x.strip())
    except ValueError as e:
        raise argparse.ArgumentTypeError("expected numbers separated by commas") from e
    if len(v) != 4 and (len(v) < 6 or len(v) % 2):
        raise argparse.ArgumentTypeError("expected x0,y0,x1,y1 (a rectangle) or x,y of 3 or more points (a polygon)")
    return v


def _plate(text: str) -> tuple[float, float]:
    """--plate: W,H in mm (170,170 or 170x170), or one number for a square plate."""
    try:
        v = [float(x) for x in re.split(r"[,x\u00d7]", text.lower()) if x.strip()]
    except ValueError as e:
        raise argparse.ArgumentTypeError("expected the plate size in mm: W,H, or one number for a square") from e
    if len(v) == 1:
        v = v * 2
    if len(v) != 2 or min(v) <= 0:
        raise argparse.ArgumentTypeError("expected the plate size in mm: W,H, or one number for a square")
    return v[0], v[1]


WINDOW_HELP = ("the window to convert, mm from the page's top-left corner: X0,Y0,X1,Y1 for a rectangle, "
               "or X,Y of each corner of a polygon (3 or more points); get it from pick.html")


def _geo(text: str):
    try:
        return parse_geo(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def _default_out(pdf: Path) -> Path:
    return Path("outputs") / name_parts(pdf.stem)[0].replace(" ", "_")


def _settings_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("-c", "--config", type=Path, help="symbol rules, classes and defaults (default config/default.toml)")
    p.add_argument("--settings", action="append", default=[], metavar="FILE",
                   help="settings file or profile name (no_textures, as_drawn, heights_only), applied after the "
                        "config; repeat to apply several in order. settings.toml from tuner.html and "
                        "settings_used.toml from a build are settings files")
    p.add_argument("--heights", type=Path, help="same as --settings (heights.toml from older tuner pages)")
    p.add_argument("--set", action="append", default=[], dest="overrides", metavar="SECTION.KEY=VALUE",
                   help="change one setting, e.g. --set class.canopy.enabled=true or --set smoothing.line_join=mitre; "
                        "repeatable, applied last")
    p.add_argument("--no-textures", action="store_true", help="all areas smooth (same as --set features.textures=false)")
    p.add_argument("--lang", choices=i18n.languages(),
                   help="language of the Braille, the legend, description.txt, build_notes.txt and the messages "
                        "(default: output.language, Italian)")


def _overrides(a) -> tuple:
    return (tuple(a.overrides) + (("features.textures=false",) if a.no_textures else ())
            + ((f"output.language={a.lang}",) if getattr(a, "lang", None) else ()))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="pdf-map-to-stl", description="Vector orienteering map PDF -> tactile STL.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("pick", help="open the map page to choose the window to convert "
                                    "(rectangle, polygon or fixed-size plate)")
    p.add_argument("pdf", type=Path)
    p.add_argument("--page", type=int, default=0, help="page number, from 0")
    p.add_argument("-o", "--out", type=Path, help="output folder (default outputs/<map name>)")
    p.add_argument("--lang", choices=i18n.languages(), help="language of the page (default: output.language)")

    b = sub.add_parser("build", help="convert the map (or a part of it) to STL")
    b.add_argument("pdf", type=Path)
    b.add_argument("--page", type=int, default=0, help="page number, from 0")
    b.add_argument("--crop", type=_window, metavar="X0,Y0,X1,Y1[,...]", help=WINDOW_HELP)
    b.add_argument("--width", type=float, metavar="MM",
                   help="printed map width (default: the suggested size, from the map's details)")
    _settings_args(b)
    b.add_argument("--region", type=_rect, metavar="X0,Y0,X1,Y1",
                   help="only this rectangle of the model, mm from its bottom-left corner: a test tile")
    b.add_argument("--title", metavar="TEXT",
                   help='Braille title at the top left (default: the file name; --title "" for none)')
    b.add_argument("--map-scale", type=float, metavar="N",
                   help="scale of the printed map, e.g. 5000 for 1:5000 (default: read from the page)")
    b.add_argument("--scale", type=float, metavar="N",
                   help="build at this tactile scale, e.g. 1000 for 1:1000, instead of the suggested size; "
                        "the guidebook recommends 1:500 to 1:1000")
    b.add_argument("--plate", type=_plate, metavar="W,H",
                   help="a plate of exactly this size in mm, e.g. 170,170 for a 180 mm printer bed (one number: a "
                        "square). Needs --scale; the window is made to fill the plate, centred where --crop is "
                        "(pick.html: Fixed size)")
    b.add_argument("--geo", type=_geo, action="append", default=[], metavar="X,Y[,LAT,LON]",
                   help="where the cone of the plate goes, instead of its middle: X,Y in mm from the page's top-left "
                        "corner (as --crop; pick.html gives them). Its latitude and longitude (44.51234 or 44°30'44\"N), "
                        "in description.txt and in a QR code, are worked out from the middle of the map (the coordinate in "
                        "the file's name) unless you give them")
    b.add_argument("--no-validate", action="store_true", help="skip the pixel check against the PDF")
    b.add_argument("-o", "--out", type=Path, help="output folder (default outputs/<map name>)")

    z = sub.add_parser("size", help="suggested print size of a map or part of it (quick, builds nothing)")
    z.add_argument("pdf", type=Path)
    z.add_argument("--page", type=int, default=0, help="page number, from 0")
    z.add_argument("--crop", type=_window, metavar="X0,Y0,X1,Y1[,...]", help=WINDOW_HELP)
    z.add_argument("--map-scale", type=float, metavar="N", help="scale of the printed map (default: read from the page)")
    _settings_args(z)

    w = sub.add_parser("app", help="the simple way: one page in the browser to choose the part of the map, build, "
                                   "tune and export, with no commands to type")
    w.add_argument("--lang", choices=i18n.languages(), help="language of the pages (default: output.language)")
    w.add_argument("--no-browser", action="store_true", help="do not open the browser; print the address instead")

    g = sub.add_parser("legend", help="stand-alone tactile legend with every tactile symbol found in a map")
    g.add_argument("pdf", type=Path)
    g.add_argument("--page", type=int, default=0, help="page number, from 0")
    g.add_argument("--crop", type=_window, metavar="X0,Y0,X1,Y1[,...]",
                   help="only symbols in this window (rectangle or polygon, as for build)")
    _settings_args(g)
    g.add_argument("--title", default=None, metavar="TEXT",
                   help='Braille title of the legend (default the word "legend" in the language: "legenda")')
    g.add_argument("-o", "--out", type=Path, help="output folder (default outputs/<map name>/legend)")

    a = ap.parse_args(argv)
    try:
        _run(a)
    except ValueError as e:  # a wrong setting, crop or region: say what, without a traceback
        ap.exit(1, i18n.t("cli.error", text=e) + "\n")


def _run(a: argparse.Namespace) -> None:
    if a.command == "app":
        from .app import run_app

        run_app(lang=a.lang, open_browser=not a.no_browser)
        return
    check_pdf(a.pdf, getattr(a, "page", 0))  # not a PDF, a password, no such page: a message, not a traceback
    out = getattr(a, "out", None) or _default_out(a.pdf)

    if a.command == "legend":
        out = a.out or _default_out(a.pdf) / "legend"
        r = build_legend_sample(LegendOptions(a.pdf, out, a.config, a.heights, a.page, a.crop, a.title,
                                              tuple(a.settings), _overrides(a)))
        print(i18n.t("cli.legend_plate", path=out / "legend.stl", w=f"{r['size_mm'][0]:.0f}", h=f"{r['size_mm'][1]:.0f}",
                     n=len(r["classes"]), names=", ".join(r["classes"])))
        print(i18n.t("cli.legend_parts", path=out / "parts"))
        print(i18n.t("cli.legend_text", path=out / "legend.txt"))
        return

    if a.command == "size":
        _, lines = suggest(a.pdf, a.page, a.crop, a.config, tuple(a.settings), _overrides(a), a.map_scale)
        for line in lines:
            print(line)
        print(i18n.t("cli.size_hint"))
        return

    if a.command == "pick":
        i18n.set_language(a.lang or load_config().language)
        write_picker(a.pdf, out / "pick.html", a.page)
        print(i18n.t("cli.picker_written", path=out / "pick.html"))
        print(i18n.t("cli.picker_open"))
        return

    r = build(BuildOptions(a.pdf, out, a.config, a.heights, a.page, a.crop, a.width, a.region,
                           a.title, a.map_scale, a.scale, not a.no_validate, tuple(a.settings), _overrides(a),
                           tuple(a.geo), a.plate), progress=lambda line: print(line, flush=True))
    # Plain sentences, one per line: easy to follow with a screen reader.
    tr, num = i18n.t, i18n.num
    m, c = r["model"], r["tactile_check"]
    for line in r["size"]["lines"]:
        print(line)
    files = r["stl"]["files"]
    print(tr("cli.model_written", path=out / files[0], w=num(m["width_mm"], ".0f"), h=num(m["height_mm"], ".0f"),
             top=num(c["total_height_mm"])))
    if r.get("pieces"):
        print(tr("cli.pieces_written", n=len(files), first=files[0], last=files[-1], path=out))
    for p in r["positions"]:
        print(tr("cli.position", text=p["text"]) if p["text"] else tr("cli.position_alone"))
    scale = tr("cli.parts_scale", scale=m["tactile_scale"]) if m["tactile_scale"] else ""
    print(tr("cli.parts_written", path=out / "parts", n=len(r["parts"]), scale=scale))
    print(tr("cli.legend_written", stl=out / "legend.stl", parts=out / "legend_parts"))
    print(tr("cli.description_written", path=out / "description.txt"))
    print(tr("cli.notes_written", path=out / "build_notes.txt"))
    print(tr("cli.settings_written", path=out / "settings_used.toml"))
    problems = [tr(f"check.count_{k}", n=c[k]["count"]) for k in ("thin_parts", "narrow_gaps", "narrow_passages",
                                                                   "low_steps", "hidden_objects") if c[k]["count"]]
    if c.get("smooth_textures", {}).get("lowered"):
        problems.append(tr("check.count_smooth_textures_lowered", n=c["smooth_textures"]["lowered"]))
    print(tr("check.summary", problems=", ".join(problems)) if problems else tr("check.passed"))
    print(tr("cli.tuner", path=out / "tuner.html"))
    if r["validation"]:
        v = r["validation"]["metrics"]
        print(tr("cli.agreement", pct=format(v["accuracy"], ".2%").replace(".", tr("number.decimal_mark"))))
    if r["unclassified"]:
        n = len(r["unclassified"])
        print(tr("cli.unclassified_one", path=out / "symbols.csv") if n == 1 else tr("cli.unclassified", n=n, path=out / "symbols.csv"))
    for w in r.get("warnings", []):
        print(tr("cli.warning", text=w))
    print(tr("cli.done", seconds=num(r["seconds"])))


if __name__ == "__main__":
    main()
