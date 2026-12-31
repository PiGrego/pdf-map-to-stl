"""The app: the whole program in the browser, with no commands to type.

``pdf-map-to-stl app`` starts a small web server on this computer and opens the browser.

* **Page 1, the area** (``pick_template.html``): the list of maps, the part of the map,
  what goes on the plate besides the map, and "Build" with the build's progress.
* **Page 2, the plate** (``tuner_template.html``): the 3D view, heights and textures of
  each layer, "Update", the test tile, "Export" to a folder chosen in Windows' own
  window, and "Back to the area".
* **All settings** (``allsettings.py``, ``/regolazioni``): a window with every setting, opened
  from both pages, for this map and this plate.

Each map remembers its area, its details and its settings (``app.memory_dir``): page 2 and
"All settings" add theirs to the same settings, key by key (``allsettings.merge_settings``).
"Interface language", at the top of each page, changes the words of every page and message
(``AppState.ui_lang``, remembered for the whole app), never the plate's language. The
server answers only this computer (127.0.0.1) and only requests carrying the secret code
it put in the address it opened. Settings are in ``[app]`` (docs/SETTINGS.md).
"""

from __future__ import annotations

import hashlib
import html
import json
import multiprocessing
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
import traceback
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import pymupdf

from . import allsettings, i18n
from .config import (
    NORTH_STYLES,
    SETTINGS_LEVELS,
    AppRules,
    SettingError,
    load_config,
    parse_override,
)
from .drawing import DRAWING
from .geo import GeoPoint, name_parts
from .letters import SHOW as LETTERS_SHOW
from .pick import picker_data, picker_html
from .pipeline import CROP_FILES, BuildOptions, build, plate_ahead, step_line
from .scene import check_pdf

MAX_UPLOAD_BYTES = 300 * 1024 * 1024
SPAWN = multiprocessing.get_context("spawn")
NO_MEMORY = (8, 14, 1455)  # how Windows says that there is none left
# Where to correct what would stop a build: the field of page 1 (its id in pick_template.html).
FIELDS = {"pipeline.plate_long_name": "plateName", "pipeline.plate_no_room": "plateH", "pipeline.plate_past_page": "tscale",
          "pipeline.plate_past_sheet": "plateW",
          "pipeline.window_flat": "points", "pipeline.window_outside": "points", "pipeline.point_outside": "geoX",
          "app.bad_setting": "allSettings"}
WINDOWS_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
# Page 1's fields under "Map already tactile" (class.drawing), which page 2 can change too (black_from).
BLACK = {"black_height": "height_mm", "black_width": "min_width_mm"}
# What Export puts at the top of the chosen folder; everything else goes in "details".
EXPORT_TOP = ("model.stl", "parts", "legend.stl", "legend_parts", "description.txt", *CROP_FILES)


def export_top(name: str) -> bool:
    """A file Export puts at the top: the plate, or its files where it is in more than one (model_1.stl,
    model_A1.stl...), the legend, the description and the picture of
    the chosen part of the map."""
    return name in EXPORT_TOP or bool(re.fullmatch(r"(model|legend)_\w+\.stl", name))


@dataclass
class Job:
    id: str
    kind: str  # "build" or "tile"
    map: str  # map id: its path relative to the working folder, with "/"
    options: dict  # what page 1 chose (buildOptions() in pick_template.html)
    settings: str  # the settings of page 2 (settings.toml text), "" for none
    out: Path
    region: tuple | None = None
    state: str = "running"  # running, done, error, stopped
    steps: list[tuple] = field(default_factory=list)  # those it has come to: (n, total, name), for pipeline.step_line
    error: tuple[str, dict] | None = None  # what stopped it: a text and its values (reason)
    process: multiprocessing.Process | None = None
    began: float = field(default_factory=time.monotonic)
    readable: bool = True  # false: too much of the map is of unknown colours, the plate would be wrong
    unknown: int = 0  # kinds of symbols the program does not know (page "Adjust" asks what they are)
    pieces: dict | None = None  # the plate in pieces that fit the printer's bed: {"n", "rows", "columns"}
    no_driveways: bool = False  # the map was made without the ways to the houses (Scene.no_driveways)
    railway: str = ""  # the text to show if the map has a railway or a tram line (TactileModel.railway_text)


class AppState:
    """Maps, builds and what each map remembers. One build at a time: the last one asked."""

    def __init__(self, rules: AppRules, lang: str, root: Path | None = None):
        self.rules = rules
        self.lang = lang
        self.root = (root or Path.cwd()).resolve()
        self.token = secrets.token_urlsafe(18)
        cfg = load_config()
        self.blank_share, self.start_writing = cfg.position.blank_share, cfg.letters.show
        self.jobs: dict[str, Job] = {}
        self.running: Job | None = None
        self.lock = threading.Lock()
        self.pages: dict[str, dict] = {}  # map id -> picker data (the page picture is slow to draw)
        self.page_counts: dict[tuple, int] = {}  # (path, modified) -> number of pages

    # ------------------------------------------------------------ the interface's language
    def ui_lang(self) -> str:
        """The language of the pages and of the messages: the one chosen at the top of a page
        (remembered for the whole app), else ``app.interface_language``, else the one the app started
        in. Never the plate's: that is "Language of the plate" on page 1 (``output.language``)."""
        for code in (self.memory("__app__").get("ui_lang"), self.rules.interface_language, self.lang):
            if code in i18n.languages():
                return code
        return i18n.DEFAULT

    def ui_level(self) -> str:
        """The settings "All settings" shows, "basic" or "advanced": the ones chosen last there, else ``app.settings_level``."""
        level = self.memory("__app__").get("ui_level")
        return level if level in SETTINGS_LEVELS else self.rules.settings_level

    def ui_help(self) -> bool:
        """Whether the pages write what each choice does under it: as left with "Show the explanations", at the top of
        a page, else ``app.explanations``."""
        on = self.memory("__app__").get("ui_help")
        return on if isinstance(on, bool) else self.rules.explanations

    def t(self, key: str, **values) -> str:
        """A message in the interface's language (a build changes the current language to the plate's)."""
        return i18n.text_in(self.ui_lang(), key, **values)

    def switch(self, code: str) -> dict:
        """What every page needs. The switches at its top: the languages, each by its own name (Italian first, then the
        others), and the one in use; the explanations, shown or not. While a build goes on: how often its steps are read
        aloud, and what to say when the program does not answer any more, or another build took its place."""
        order = sorted(i18n.languages(), key=lambda c: (c != i18n.DEFAULT, c))
        return {"lang": code, "label": i18n.text_in(code, "app.interface_language"),
                "names": {c: i18n.catalogue(c)["meta.name"] for c in order},
                "help": self.ui_help(), "help_label": i18n.text_in(code, "app.explanations"),
                "announce_every_s": self.rules.announce_every_s,
                "closed": i18n.text_in(code, "app.closed"), "stopped": i18n.text_in(code, "app.stopped_other")}

    def texts(self, section: str, code: str) -> dict[str, str]:
        """The texts of a page (``[pick]``, ``[tuner]``) in a language, with English where it has none."""
        cat = {**i18n.catalogue(i18n.FALLBACK), **i18n.catalogue(code)}
        return {k.removeprefix(f"{section}."): v for k, v in cat.items() if k.startswith(f"{section}.")}

    # ------------------------------------------------------------ maps
    def folders(self) -> list[Path]:
        return [(self.root / f).resolve() for f in self.rules.map_folders]

    def maps(self) -> list[dict]:
        """The PDFs of the map folders that look like maps: at most ``app.max_pages`` pages."""
        out = []
        for folder in self.folders():
            if folder.is_dir():
                for pdf in sorted(folder.glob("*.pdf"), key=lambda p: p.name.lower()):
                    if self._pages(pdf) <= self.rules.max_pages:
                        out.append({"id": self.map_id(pdf), "name": f"{name_parts(pdf.stem)[0]} ({folder.name})"})
        return out

    def _pages(self, pdf: Path) -> int:
        key = (str(pdf), pdf.stat().st_mtime)
        if key not in self.page_counts:
            try:
                with pymupdf.open(pdf) as doc:
                    self.page_counts[key] = len(doc)
            except Exception:  # noqa: BLE001 - a damaged PDF is simply not listed
                self.page_counts[key] = 10**6
        return self.page_counts[key]

    def map_id(self, pdf: Path) -> str:
        """The PDF's path relative to the working folder (absolute for a map folder elsewhere)."""
        pdf = pdf.resolve()
        return pdf.relative_to(self.root).as_posix() if pdf.is_relative_to(self.root) else pdf.as_posix()

    def map_path(self, map_id: str) -> Path:
        """The PDF of a map id, only inside the map folders."""
        p = (self.root / map_id).resolve()
        if p.suffix.lower() != ".pdf" or not p.is_file() or not any(p.parent == f for f in self.folders()):
            raise LookupError(self.t("app.no_map"))
        return p

    def add_pdf(self, name: str, data: bytes) -> str:
        if not data.startswith(b"%PDF"):
            raise ValueError(self.t("app.not_pdf"))
        check_pdf(data, 0, Path(name).name)  # damaged, or locked with a password: say so now, not at the build
        folder = self.folders()[0]
        folder.mkdir(parents=True, exist_ok=True)
        # Letters, figures, spaces, - . and , stay: a name may carry its scale and middle
        # ("Navile 1-5000 44.53571, 11.34964.pdf", geo.name_parts); other signs become "_".
        # At most 120 characters (Windows stops a path at 260), and never a name Windows keeps for
        # itself (CON, NUL, COM1...).
        stem = re.sub(r"[^\w\-., ]+", "_", Path(name).stem)[:120].strip(" .") or "mappa"
        if stem.split(".")[0].upper() in WINDOWS_NAMES:
            stem += "_"
        target, n = folder / f"{stem}.pdf", 1
        while target.exists() and target.read_bytes() != data:
            n += 1
            target = folder / f"{stem} {n}.pdf"
        if not target.exists():
            target.write_bytes(data)
        return self.map_id(target)

    # ------------------------------------------------------------ memory
    def memory_file(self, map_id: str) -> Path:
        key = hashlib.sha1(map_id.encode("utf-8")).hexdigest()[:8]
        return self.root / self.rules.memory_dir / f"{Path(map_id).stem}-{key}.json"

    def memory(self, map_id: str) -> dict:
        try:
            return json.loads(self.memory_file(map_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def remember(self, map_id: str, **values) -> None:
        mem = {**self.memory(map_id), **values}
        f = self.memory_file(map_id)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(mem, ensure_ascii=False, indent=1), encoding="utf-8")

    # ------------------------------------------------------------ builds
    def start(self, kind: str, map_id: str, options: dict, settings: str, region: tuple | None = None) -> Job:
        """Starts a build. One already running is stopped, whichever page asked for it: whoever asks again has changed
        something and does not want the old one, that can take half an hour. The same one goes on."""
        pdf = self.map_path(map_id)
        stamp, code = time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(3)
        job = Job(f"{stamp}-{code}", kind, map_id, options, settings,
                  self.root / self.rules.work_dir / pdf.stem.replace(" ", "_") / f"{stamp}-{kind}-{code}", region)
        used = ("simple",) if preset_of(options) == "simple" else ()
        if settings.strip():
            used += (str(job.out / "settings.toml"),)
        o = build_options(pdf, options, job.out, used, region, self.rules.validate)
        with self.lock:
            now = self.running
            if now and (now.kind, now.map, now.options, now.settings, now.region) == (kind, map_id, options, settings, region):
                return now
            if now:
                self._end(now)
            self.jobs[job.id] = self.running = job
        self._prune(job.out.parent)
        threading.Thread(target=self._run, args=(job, o), daemon=True).start()
        return job

    def stop(self, job: Job) -> None:
        with self.lock:
            self._end(job)

    def _end(self, job: Job) -> None:
        if job.state == "running":
            job.state = "stopped"
            if job.process:
                job.process.kill()
            self.running = None

    def _run(self, job: Job, o: BuildOptions) -> None:
        """The build, in a process of its own (``build_apart``), followed until it ends or is stopped."""
        end = None
        try:
            job.out.mkdir(parents=True, exist_ok=True)
            if job.settings.strip():
                (job.out / "settings.toml").write_text(job.settings, encoding="utf-8")
            here, there = SPAWN.Pipe(duplex=False)
            process = SPAWN.Process(target=build_apart, args=(o, there), daemon=True)
            process.start()
            there.close()
            with self.lock:
                job.process = process
                if job.state == "stopped":  # while it was starting
                    process.kill()
            while end is None:
                alive = process.is_alive()  # asked first: what it said just before it ended is still read
                if here.poll(0.2 if alive else 0):
                    what, value = here.recv()
                    if what == "step":
                        job.steps.append(value)
                    else:
                        end = what, value
                elif not alive:
                    break
        except (EOFError, BrokenPipeError):  # it is over
            pass
        except Exception as e:  # noqa: BLE001 - it could not start: a full disk
            traceback.print_exc()
            end = "error", reason(e)
        if job.process:
            job.process.join()
        with self.lock:
            if job.state == "running":
                what, value = end or ("error", ("app.no_memory", {}))  # ended without a word: Windows closed it, short of memory
                if what == "done":
                    job.unknown, job.readable, job.pieces, job.no_driveways, job.railway = value
                else:
                    job.error = value
                job.state = what
                self.running = None
        if job.state == "stopped":
            shutil.rmtree(job.out, ignore_errors=True)

    def said(self, why: tuple[str, dict]) -> str:
        """What ``reason`` found, in the interface's language."""
        return i18n.Problem(why[0], **why[1]).text(self.ui_lang())

    def lines(self, job: Job) -> list[str]:
        """The steps a build has come to, in the interface's language: the last with the minutes gone by, as the longest one
        takes some."""
        ui, minutes = self.ui_lang(), int((time.monotonic() - job.began) // 60)
        out = [step_line(*step, ui) for step in job.steps]
        if out and minutes and job.state == "running":
            out[-1] += " " + self.t("app.minute" if minutes == 1 else "app.minutes", n=minutes)
        return out

    def plate(self, map_id: str, options: dict) -> dict:
        """The plate page 1 is about to ask for, as the build will make it (``pipeline.plate_ahead``): the page draws the
        part of the map that goes on it, not a guess, and says what would stop the build, and in which field."""
        which = preset_of(options)
        saved = self.saved_settings(map_id, which)
        settings = (("simple",) if which == "simple" else ()) + ((tomllib.loads(saved),) if saved.strip() else ())
        try:
            out = plate_ahead(build_options(self.map_path(map_id), options, self.root / self.rules.work_dir, settings))
        except SettingError as e:
            out = {"problem": e}
        if "problem" in out:
            why = reason(out["problem"])
            out.update(problem=self.said(why), field=FIELDS.get(why[0]))
        return out

    def _prune(self, folder: Path) -> None:
        """Keep the newest ``keep_builds`` builds of a map."""
        if folder.is_dir():
            old = sorted((p for p in folder.iterdir() if p.is_dir()), key=lambda p: p.name)[:-self.rules.keep_builds]
            for p in old:
                if not any(j.out == p and j.state == "running" for j in self.jobs.values()):
                    shutil.rmtree(p, ignore_errors=True)

    def design(self, preset: str) -> str:
        """The heights a plate starts with. Settings saved with others belong to another design:
        they would bring its heights back, and of them only the symbols told by hand are kept."""
        cfg = load_config(settings=("simple",) if preset == "simple" else ())
        i18n.set_language(self.lang)
        key = [cfg.base_mm, sorted((n, tc.height_mm, tc.enabled) for n, tc in cfg.classes.items())]
        return hashlib.sha1(json.dumps(key).encode("utf-8")).hexdigest()[:8]

    def saved_settings(self, map_id: str, preset: str) -> str:
        """Page 2's settings for this map and this plate (each plate keeps its own)."""
        mem = self.memory(map_id)
        text = mem.get("settings_of", {}).get(preset, mem.get("settings", "") if preset == "detailed" else "")
        if text and mem.get("design_of", {}).get(preset) != self.design(preset):
            known = re.search(r"^\[recognition\]\n(?:(?!\[).*\n?)*", text, re.MULTILINE)  # up to the next section
            return known.group(0) if known and "class" in known.group(0) else ""
        return text

    def save_settings(self, map_id: str, preset: str, text: str) -> None:
        """The settings of this map and this plate, from page 2 or "All settings", with the design they belong to."""
        mem = self.memory(map_id)
        self.remember(map_id, settings_of={**mem.get("settings_of", {}), preset: text},
                      design_of={**mem.get("design_of", {}), preset: self.design(preset)})

    def joint_gap(self, map_id: str) -> float | None:
        """The play of the joints page 1 starts from: the last one used, for any map, as the printer's bed. Before the first,
        the one saved with this map: until 30 December 2026 it was changed in "All settings"."""
        used = self.memory("__app__").get("joint_gap")
        saved = (tomllib.loads(self.saved_settings(map_id, preset)).get("pieces", {}).get("joint_gap_mm") for preset in ("detailed", "simple"))
        return used if used is not None else next((v for v in saved if v is not None), None)

    def page_one(self, job: Job) -> dict:
        """What page 1 chose for this build, as settings (key -> value): "All settings" shows them."""
        o = build_options(self.map_path(job.map), job.options, job.out)
        out = {".".join(path): value for path, value in map(parse_override, o.overrides)}
        if o.title is not None:
            out["output.title"] = o.title
        if o.map_scale:
            out["output.map_scale"] = o.map_scale
        if o.width_mm:
            out["output.width_mm"] = o.width_mm
        return out

    def settings_header(self) -> str:
        return i18n.catalogue(self.ui_lang()).get("allsettings.toml_header", "")

    def job(self, jid: str) -> Job:
        if jid not in self.jobs:
            raise LookupError(self.t("app.no_job"))
        return self.jobs[jid]

    def export(self, job: Job, folder: str | None) -> str | None:
        """Copy a finished build into a new folder inside ``folder`` (asked with Windows'
        own window if not given). Returns the new folder, or None if none was chosen. Only a
        finished build: one still running, or stopped by an error, would be half a plate."""
        if job.state != "done":
            raise RuntimeError(self.t("app.export_running" if job.state == "running" else "app.export_failed"))
        if not job.readable:
            raise ValueError(self.t("app.unreadable"))
        folder = folder or ask_folder(self.t("app.dialog_title"))
        if not folder:
            return None
        name = name_parts(Path(job.map).stem)[0] + (" tessera" if job.kind == "tile" else "")
        dest = Path(folder) / self.t("app.export_folder", name=name, date=time.strftime("%Y-%m-%d %H.%M"))
        details = dest / self.t("app.export_details")
        try:
            details.mkdir(parents=True, exist_ok=True)
            for item in job.out.iterdir():
                target = (dest if export_top(item.name) else details) / item.name
                if item.is_dir():
                    shutil.copytree(item, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, target)
        except OSError as e:  # a protected folder, a full USB stick
            raise ValueError(self.t("app.export_no_folder", text=e.strerror or e)) from e
        if self.rules.open_folder and hasattr(os, "startfile"):
            os.startfile(dest)
        return str(dest)


def reason(e: Exception) -> tuple[str, dict]:
    """Why a build stopped and what to do about it: a text (locales) and its values. What no message was written for (a
    shape the geometry library cannot work out) says how to go on, and its own words are there to be reported."""
    words = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
    if isinstance(e, i18n.Problem):
        return e.key, e.values
    if isinstance(e, MemoryError) or "bad alloc" in words.lower() or getattr(e, "winerror", None) in NO_MEMORY:
        return "app.no_memory", {}
    if isinstance(e, SettingError):
        return "app.bad_setting", {"text": str(e)}
    if isinstance(e, OSError):
        return "app.no_files", {"text": words}
    return "app.stopped", {"text": words}


def build_apart(o: BuildOptions, app: multiprocessing.connection.Connection) -> None:
    """A build in a process of its own: it can be stopped at any moment, and gives back all the memory it took. It tells the
    app each step it comes to, then how it ended; it ends with the app, however that is closed."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C in the black window closes the app, and this with it
    threading.Thread(target=lambda: multiprocessing.parent_process().join() or os._exit(1), daemon=True).start()
    try:
        r = build(o, progress=lambda *step: app.send(("step", step)))
        cut = r.get("pieces")
        app.send(("done", (r["unknown_symbols"], r["readable"],
                           {"n": len(cut["files"]), "rows": cut["rows"], "columns": cut["columns"]} if cut else None,
                           r["no_driveways"], r["railway"])))
    except Exception as e:  # noqa: BLE001 - any failure is said on the page; its details stay in the black window
        if not isinstance(e, i18n.Problem):
            traceback.print_exc()
        app.send(("error", reason(e)))


def preset_of(options: dict) -> str:
    """The plate chosen on page 1: "simple" or "detailed"."""
    return "simple" if options.get("preset") == "simple" else "detailed"


def build_options(pdf: Path, o: dict, out: Path, settings: tuple = (), region: tuple | None = None,
                  validate: bool = True) -> BuildOptions:
    """Page 1's choices as the options of a build."""
    details = o.get("details") or {}
    overrides = []
    if o.get("lang") in i18n.languages():
        overrides.append(f"output.language={o['lang']}")
    for key, setting in (("north", "features.north_symbol"), ("scale_bar", "features.scale_bar"),
                         ("qr", "position.qr"), ("edge", "features.window_edge")):
        if not details.get(key, True):
            overrides.append(f"{setting}=false")
    if details.get("north", True) and details.get("north_style") in NORTH_STYLES:
        overrides.append(f"features.north_style={details['north_style']}")
    if not details.get("point", True):  # no cone, coordinates and QR code at the middle of the plate by themselves
        overrides.append("position.auto=none")
    elif details.get("point_middle"):  # asked on the page where the settings say none
        overrides.append("position.auto=middle")
    if o.get("tactile"):  # the map is already tactile: its black rises as drawn (drawing.py)
        overrides.append("recognition.tactile_drawing=true")
        for key, setting in BLACK.items():  # how high, and how wide its thin lines: typed under the tick
            if o.get(key):
                overrides.append(f"class.{DRAWING}.{setting}={float(o[key]):g}")
    if o.get("slopes"):
        overrides.append("relief.enabled=true")
        if o.get("slope_step"):  # the height between one contour line and the next, typed on the page
            overrides.append(f"relief.step_mm={float(o['slope_step']):g}")
    if o.get("writing") in LETTERS_SHOW:
        overrides.append(f"letters.show={o['writing']}")
    if o.get("bed"):  # the printer's bed: a larger plate comes out in pieces that fit it
        w, d = (float(v) for v in o["bed"])
        overrides.append(f"size.bed_mm=[{w:g}, {d:g}]")
    if o.get("joint_gap") is not None:  # how much larger than their tabs the holes are
        overrides.append(f"pieces.joint_gap_mm={float(o['joint_gap']):g}")
    plate = tuple(float(v) for v in o["plate"]) if o.get("mode") == "fixed" and o.get("plate") else None
    crop = tuple(float(v) for v in o["crop"]) if o.get("crop") else None
    return BuildOptions(
        pdf, out,
        crop_mm=crop,
        width_mm=float(o["width"]) if o.get("width") and not plate else None,
        region_mm=tuple(float(v) for v in region) if region else None,
        title=(str(o.get("name") or "").strip() or None) if details.get("title", True) else "",
        map_scale=float(o["map_scale"]) if o.get("map_scale") else None,
        scale=float(o["scale"]) if plate and o.get("scale") else None,
        validate=validate,
        settings=settings,
        overrides=tuple(overrides),
        geo=point_of(o.get("geo") if details.get("point", True) else None),
        plate_mm=plate,
        map_centre=tuple(float(v) for v in o["map_centre"]) if o.get("map_centre") else None,
    )


def black_from(options: dict, toml: str) -> dict:
    """Page 1's choices with the height page 2 (``toml``) gives the black of a map already tactile: the same number is asked
    on both pages, and the last one changed is the one built."""
    if not options.get("tactile"):
        return options
    said = tomllib.loads(toml).get("class", {}).get(DRAWING, {})
    return {**options, **{key: said[setting] for key, setting in BLACK.items() if said.get(setting)}}


def point_of(asked: list | None) -> tuple[GeoPoint, ...]:
    """The point chosen on page 1: one (an older page 1 remembered two: the first), with its coordinates if they were typed."""
    if not asked:
        return ()
    g = asked[0]
    if g.get("lat") is None or g.get("lon") is None:
        return (GeoPoint(float(g["x"]), float(g["y"])),)
    return (GeoPoint(float(g["x"]), float(g["y"]), float(g["lat"]), float(g["lon"])),)


def ask_folder(title: str) -> str | None:
    """Windows' own "choose a folder" window, in a separate process so it does not depend
    on the server's threads. A screen reader reads it like any Windows window."""
    code = ("import sys, tkinter as tk\nfrom tkinter import filedialog\nr = tk.Tk(); r.withdraw()\n"
            "r.attributes('-topmost', True)\nprint(filedialog.askdirectory(title=sys.argv[1], mustexist=True) or '')")
    try:
        done = subprocess.run([sys.executable, "-c", code, title], capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout.strip() or None


# ---------------------------------------------------------------- the web server
class Handler(BaseHTTPRequestHandler):
    state: AppState  # set by make_server

    def log_message(self, format, *args):
        pass

    # ------------------------------------------------------------ helpers
    def _send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict, status: int = 200) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _html(self, page: str, status: int = 200) -> None:
        self._send(status, page.encode("utf-8"), "text/html; charset=utf-8")

    def _say(self, text: str, status: int = 200) -> None:
        """A page that only says something, with a way back to the maps: it has a language and a title, for a screen reader."""
        st, ui = self.state, self.state.ui_lang()
        self._html(f"<!doctype html><html lang={ui}><meta charset=utf-8><title>{i18n.text_in(ui, 'pick.app_heading')}</title>"
                   "<body style='font: 18px/1.5 system-ui, sans-serif; max-width: 40rem; margin: 3rem auto; padding: 0 1rem'>"
                   f"<main><p>{html.escape(text)}</p><p><a href='/?t={st.token}'>{st.t('app.to_maps')}</a></p></main>", status)

    def _allowed(self, query: dict) -> bool:
        """Only this computer, through the address the app opened, with the secret code."""
        host = (self.headers.get("Host") or "").split(":")[0]
        token = (query.get("t") or [""])[0]
        return host in ("127.0.0.1", "localhost") and secrets.compare_digest(token, self.state.token)

    def _failed(self, e: Exception) -> None:
        """Anything else that went wrong: the page says it (its status line is read aloud), the
        details go to the black window, and the server goes on. Never a dropped connection."""
        if isinstance(e, ConnectionError):  # the page went away before the answer, closed or opened again: nothing is wrong
            return
        traceback.print_exception(e)
        try:
            self._wrong(self.state.t("app.server_error", text=str(e) or type(e).__name__), 500)
        except OSError:  # the page went away: nobody to tell
            pass

    def _wrong(self, text: str, status: int) -> None:
        """An error said to whoever asked: a page that was opened, or a page that asked for something (``/api/``)."""
        if urlparse(self.path).path.startswith("/api/"):
            self._json({"error": text}, status)
        else:
            self._say(text, status)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > MAX_UPLOAD_BYTES:  # a negative length would wait for ever
            raise ValueError(self.state.t("app.bad_request"))
        return self.rfile.read(n)

    def _file_header(self, preset: str, data: dict) -> str:
        """The first lines of the settings: for the file of a simple plate, how to use it."""
        header = self.state.settings_header()
        if not data.get("save") and preset == "simple":
            header += "\n" + i18n.catalogue(self.state.ui_lang()).get("allsettings.file_simple", "")
        return header

    def _page_url(self, job: Job) -> str:
        return f"/tavoletta?job={job.id}&t={self.state.token}"

    # ------------------------------------------------------------ routes
    def do_GET(self) -> None:
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if not self._allowed(q):
            self._send(403, b"Forbidden", "text/plain")
            return
        st = self.state
        try:
            if url.path == "/":
                maps = st.maps()
                if not maps:
                    self._say(st.t("app.no_maps"))
                    return
                last = st.memory("__app__").get("last_map")
                first = last if any(m["id"] == last for m in maps) else maps[0]["id"]
                self.send_response(HTTPStatus.SEE_OTHER)
                self.send_header("Location", f"/zona?map={quote(first)}&t={st.token}")
                self.end_headers()
            elif url.path == "/zona":
                map_id = unquote((q.get("map") or [""])[0])
                pdf = st.map_path(map_id)
                if map_id not in st.pages:
                    st.pages[map_id] = picker_data(pdf)
                st.remember("__app__", last_map=map_id)
                # The page's words in the interface's language; "Language of the plate" starts from the
                # language the app started in (output.language), whatever the interface's (plate_lang).
                ui, now = st.ui_lang(), st.running
                page = {**st.pages[map_id], "lang": ui, "plate_lang": st.lang, "text": st.texts("pick", ui)}
                app = {"token": st.token, "maps": st.maps(), "map": map_id, "ui": st.switch(ui),
                       "memory": st.memory(map_id).get("state"),
                       "blank_share": st.blank_share, "start_shape": st.rules.start_shape,
                       "start_preset": st.rules.start_preset, "start_writing": st.start_writing,
                       "running": now.id if now and (now.kind, now.map) == ("build", map_id) else None,
                       "version": i18n.version_text(ui), "bed": st.memory("__app__").get("bed"), "joint_gap": st.joint_gap(map_id),
                       "map_centre": name_parts(pdf.stem)[2] if st.rules.centre_from_name else None}
                self._html(picker_html(page, app))
            elif url.path == "/regolazioni":  # "All settings": from page 2 (job=) or page 1 (map=, preset=)
                jid = (q.get("job") or [""])[0]
                if jid:
                    job = st.job(jid)
                    map_id, preset, chosen = job.map, preset_of(job.options), st.page_one(job)
                else:
                    map_id = unquote((q.get("map") or [""])[0])
                    st.map_path(map_id)
                    preset, chosen = preset_of({"preset": (q.get("preset") or [""])[0]}), None
                ui = st.ui_lang()
                data = allsettings.page_data(ui, preset, st.saved_settings(map_id, preset), chosen, st.ui_level())
                data.update(token=st.token, job=jid or None, map=map_id, name=name_parts(Path(map_id).stem)[0], ui=st.switch(ui))
                self._html(allsettings.page_html(data))
            elif url.path == "/tavoletta":
                job = st.job((q.get("job") or [""])[0])
                page = (job.out / "tuner.html").read_text(encoding="utf-8")
                ui = st.ui_lang()  # the page's words: those of the interface, not the plate's (tuner.py, "words")
                app = {"token": st.token, "job": job.id, "lang": ui, "text": st.texts("tuner", ui), "ui": st.switch(ui)}
                self._html(page.replace("/*__APP_DATA__*/null", json.dumps(app)))
            elif url.path == "/api/job":
                job = st.job((q.get("id") or [""])[0])
                self._json({"state": job.state, "lines": st.lines(job), "error": st.said(job.error) if job.error else "",
                            "page": self._page_url(job), "unknown": job.unknown, "readable": job.readable, "pieces": job.pieces,
                            "no_driveways": job.no_driveways, "railway": job.railway})
            elif url.path == "/api/preview":
                job = st.job((q.get("job") or [""])[0])
                self._send(200, (job.out / "relief_preview.png").read_bytes(), "image/png")
            elif url.path == "/api/maps":
                self._json({"maps": st.maps()})
            else:
                self._send(404, b"Not found", "text/plain")
        except LookupError as e:
            self._wrong(str(e), 404)
        except Exception as e:  # noqa: BLE001 - a missing file, a full disk, a bug: said, not a dropped connection
            self._failed(e)

    def do_POST(self) -> None:
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if not self._allowed(q):
            self._send(403, b"Forbidden", "text/plain")
            return
        st = self.state
        try:
            if url.path == "/api/upload":
                name = unquote(self.headers.get("X-File-Name") or "mappa.pdf")
                self._json({"map": st.add_pdf(name, self._body())})
                return
            data = json.loads(self._body() or b"{}")
            if url.path == "/api/build":
                map_id = data["map"]
                job = st.start("build", map_id, data["options"], st.saved_settings(map_id, preset_of(data["options"])))
                st.remember(map_id, state=data.get("state"), options=data["options"])
                if data["options"].get("bed"):  # the printer's bed is the same for every map: the last one used
                    st.remember("__app__", bed=data["options"]["bed"])
                if data["options"].get("joint_gap") is not None:  # and so is the play of the joints
                    st.remember("__app__", joint_gap=data["options"]["joint_gap"])
            elif url.path == "/api/stop":  # "Stop"
                job = st.job(data["job"])
                st.stop(job)
                self._json({"state": job.state})
                return
            elif url.path == "/api/plate":  # page 1, at every change: the strips above and below the map, and what is wrong
                self._json(st.plate(data["map"], data["options"]))
                return
            elif url.path == "/api/rebuild":  # page 2's settings, over those "All settings" changed
                base = st.job(data["job"])
                which = preset_of(base.options)
                text = allsettings.merge_settings(st.saved_settings(base.map, which), data.get("toml", ""), st.settings_header())
                st.save_settings(base.map, which, text)
                options = black_from(base.options, data.get("toml", ""))
                if options != base.options:  # page 1 shows it too
                    st.remember(base.map, options=options, state={**(st.memory(base.map).get("state") or {}), "blackHeight": options["black_height"]})
                job = st.start("build", base.map, options, text)
            elif url.path == "/api/tile":
                base = st.job(data["job"])
                text = allsettings.merge_settings(st.saved_settings(base.map, preset_of(base.options)), data.get("toml", ""),
                                                  st.settings_header())
                job = st.start("tile", base.map, black_from(base.options, data.get("toml", "")), text, tuple(data["region"]))
            elif url.path == "/api/settings":  # "All settings": save the changes (and build again), or only the file
                base = st.job(data["job"]) if data.get("job") else None
                map_id = base.map if base else data["map"]
                which = preset_of(base.options if base else data)
                st.map_path(map_id)
                text = allsettings.apply_changes(st.saved_settings(map_id, which), data.get("changes") or {},
                                                 data.get("reset") or [], which, st.ui_lang(), self._file_header(which, data))
                if not data.get("save"):
                    self._json({"toml": text})
                    return
                st.save_settings(map_id, which, text)
                if not (data.get("build") and base):
                    self._json({"saved": True})
                    return
                job = st.start("build", map_id, base.options, text)
            elif url.path == "/api/ui_lang":  # "Interface language" at the top of a page: for the whole app
                if data.get("lang") not in i18n.languages():
                    raise ValueError(st.t("app.bad_request"))
                st.remember("__app__", ui_lang=data["lang"])
                self._json({"lang": data["lang"]})
                return
            elif url.path == "/api/ui_help":  # "Show the explanations" at the top of a page: for the whole app
                if not isinstance(data.get("on"), bool):
                    raise ValueError(st.t("app.bad_request"))
                st.remember("__app__", ui_help=data["on"])
                self._json({"on": data["on"]})
                return
            elif url.path == "/api/ui_level":  # "Basic" or "Advanced" in "All settings": for the whole app
                if data.get("level") not in SETTINGS_LEVELS:
                    raise ValueError(st.t("app.bad_request"))
                st.remember("__app__", ui_level=data["level"])
                self._json({"level": data["level"]})
                return
            elif url.path == "/api/export":
                job = st.job(data["job"])
                self._json({"folder": st.export(job, data.get("folder"))})
                return
            else:
                self._send(404, b"Not found", "text/plain")
                return
            self._json({"job": job.id})
        except (KeyError, TypeError, json.JSONDecodeError):
            self._json({"error": st.t("app.bad_request")}, 400)
        except LookupError as e:
            self._json({"error": str(e)}, 404)
        except RuntimeError as e:
            self._json({"error": str(e)}, 409)
        except ValueError as e:
            self._json({"error": str(e) or st.t("app.bad_request")}, 400)
        except Exception as e:  # noqa: BLE001 - a long file name, a missing folder, a bug: said
            self._failed(e)


def make_server(lang: str | None = None, port: int = 0, root: Path | None = None,
                rules: AppRules | None = None) -> tuple[ThreadingHTTPServer, AppState]:
    """The server and its state, not started yet (``serve_forever`` starts it)."""
    cfg = load_config()
    lang = lang or cfg.language
    i18n.set_language(lang)
    state = AppState(rules or cfg.app, lang, root)
    handler = type("AppHandler", (Handler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server, state


def run_app(lang: str | None = None, open_browser: bool = True, port: int = 0) -> None:
    server, state = make_server(lang, port)
    url = f"http://127.0.0.1:{server.server_port}/?t={state.token}"
    if open_browser and webbrowser.open(url):
        print(i18n.t("app.started", url=url))
    else:
        print(i18n.t("app.started_no_browser", url=url))
    print(i18n.t("app.stop"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
