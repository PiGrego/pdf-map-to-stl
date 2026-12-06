"""The app: the whole program in the browser, with no commands to type.

``pdf-map-to-stl app`` starts a small web server on this computer and opens the browser.

* **Page 1, the area** (``pick_template.html``): the list of maps, the part of the map,
  what goes on the plate besides the map, and "Build" with the build's progress.
* **Page 2, the plate** (``tuner_template.html``): the 3D view, heights and textures of
  each layer, "Update", the test tile, "Export" to a folder chosen in Windows' own
  window, and "Back to the area".

Each map remembers its area, its details and its settings (``app.memory_dir``). The
server answers only this computer (127.0.0.1) and only requests carrying the secret code
it put in the address it opened. Settings are in ``[app]`` (docs/SETTINGS.md).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import pymupdf

from . import i18n
from .config import AppRules, load_config
from .geo import GeoPoint, name_parts
from .letters import SHOW as LETTERS_SHOW
from .pick import picker_data, picker_html
from .pipeline import BuildOptions, build

MAX_UPLOAD_BYTES = 300 * 1024 * 1024
# What Export puts at the top of the chosen folder; everything else goes in "details".
EXPORT_TOP = ("model.stl", "parts", "legend.stl", "legend_parts", "description.txt")


@dataclass
class Job:
    id: str
    kind: str  # "build" or "tile"
    map: str  # map id: its path relative to the working folder, with "/"
    options: dict  # what page 1 chose (buildOptions() in pick_template.html)
    settings: str  # the settings of page 2 (settings.toml text), "" for none
    out: Path
    region: tuple | None = None
    state: str = "running"  # running, done, error
    lines: list[str] = field(default_factory=list)
    error: str = ""
    readable: bool = True  # false: too much of the map is of unknown colours, the plate would be wrong
    unknown: int = 0  # kinds of symbols the program does not know (page "Adjust" asks what they are)


class AppState:
    """Maps, builds and what each map remembers. One build at a time."""

    def __init__(self, rules: AppRules, lang: str, root: Path | None = None):
        self.rules = rules
        self.lang = lang
        self.root = (root or Path.cwd()).resolve()
        self.token = secrets.token_urlsafe(18)
        cfg = load_config()
        self.north_deg, self.blank_share, self.start_writing = cfg.position.north_deg, cfg.position.blank_share, cfg.letters.show
        self.jobs: dict[str, Job] = {}
        self.running: Job | None = None
        self.lock = threading.Lock()
        self.pages: dict[str, dict] = {}  # map id -> picker data (the page picture is slow to draw)
        self.page_counts: dict[tuple, int] = {}  # (path, modified) -> number of pages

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
            raise LookupError(i18n.t("app.no_map"))
        return p

    def add_pdf(self, name: str, data: bytes) -> str:
        if not data.startswith(b"%PDF"):
            raise ValueError(i18n.t("app.not_pdf"))
        folder = self.folders()[0]
        folder.mkdir(parents=True, exist_ok=True)
        # Letters, figures, spaces, - . and , stay: a name may carry its scale and middle
        # ("Navile 1-5000 44.53571, 11.34964.pdf", geo.name_parts); other signs become "_".
        stem = re.sub(r"[^\w\-., ]+", "_", Path(name).stem).strip(" .") or "mappa"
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
        pdf = self.map_path(map_id)
        with self.lock:
            if self.running is not None:
                raise RuntimeError(i18n.t("app.busy"))
            stamp = time.strftime("%Y%m%d-%H%M%S")
            jid = f"{stamp}-{secrets.token_hex(3)}"
            out = self.root / self.rules.work_dir / pdf.stem.replace(" ", "_") / f"{stamp}-{kind}"
            job = Job(jid, kind, map_id, options, settings, out, region)
            self.jobs[jid] = job
            self.running = job
        self._prune(out.parent)
        threading.Thread(target=self._run, args=(job, pdf), daemon=True).start()
        return job

    def _run(self, job: Job, pdf: Path) -> None:
        try:
            job.out.mkdir(parents=True, exist_ok=True)
            settings = ("simple",) if preset_of(job.options) == "simple" else ()
            if job.settings.strip():
                path = job.out / "settings.toml"
                path.write_text(job.settings, encoding="utf-8")
                settings += (str(path),)
            report = build(build_options(pdf, job.options, job.out, settings, job.region, self.rules.validate),
                           progress=job.lines.append)
            job.unknown, job.readable = report["unknown_symbols"], report["readable"]
            job.state = "done"
        except Exception as e:  # noqa: BLE001 - any failure is shown on the page; details stay in the terminal
            job.error = str(e) or type(e).__name__
            job.state = "error"
            if not isinstance(e, ValueError):
                traceback.print_exc()
        finally:
            with self.lock:
                self.running = None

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
            known = re.search(r"^\[recognition\]\n(?:.*\n?)*", text, re.MULTILINE)
            return known.group(0) if known and "class" in known.group(0) else ""
        return text

    def job(self, jid: str) -> Job:
        if jid not in self.jobs:
            raise LookupError(i18n.t("app.no_job"))
        return self.jobs[jid]

    def export(self, job: Job, folder: str | None) -> str | None:
        """Copy a finished build into a new folder inside ``folder`` (asked with Windows'
        own window if not given). Returns the new folder, or None if none was chosen."""
        if not job.readable:
            raise ValueError(i18n.t("app.unreadable"))
        folder = folder or ask_folder(i18n.t("app.dialog_title"))
        if not folder:
            return None
        name = name_parts(Path(job.map).stem)[0] + (" tessera" if job.kind == "tile" else "")
        dest = Path(folder) / i18n.t("app.export_folder", name=name, date=time.strftime("%Y-%m-%d %H.%M"))
        details = dest / i18n.t("app.export_details")
        details.mkdir(parents=True, exist_ok=True)
        for item in job.out.iterdir():
            top = item.name in EXPORT_TOP or item.name in ("model_1.stl", "model_2.stl")  # a plate cut in two halves
            target = (dest if top else details) / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
        if self.rules.open_folder and hasattr(os, "startfile"):
            os.startfile(dest)
        return str(dest)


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
    if o.get("slopes"):
        overrides.append("relief.enabled=true")
        if o.get("slope_step"):  # the height between one contour line and the next, typed on the page
            overrides.append(f"relief.step_mm={float(o['slope_step']):g}")
    if o.get("writing") in LETTERS_SHOW:
        overrides.append(f"letters.show={o['writing']}")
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
        geo=tuple(GeoPoint(float(g["x"]), float(g["y"]), float(g["lat"]), float(g["lon"])) for g in o.get("geo", [])),
        plate_mm=plate,
    )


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

    def _html(self, html: str) -> None:
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    def _allowed(self, query: dict) -> bool:
        """Only this computer, through the address the app opened, with the secret code."""
        host = (self.headers.get("Host") or "").split(":")[0]
        token = (query.get("t") or [""])[0]
        return host in ("127.0.0.1", "localhost") and secrets.compare_digest(token, self.state.token)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD_BYTES:
            raise ValueError(i18n.t("app.bad_request"))
        return self.rfile.read(n)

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
                    self._html(f"<!doctype html><meta charset=utf-8><p>{i18n.t('app.no_maps')}</p>")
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
                app = {"token": st.token, "maps": st.maps(), "map": map_id,
                       "memory": st.memory(map_id).get("state"), "north_deg": st.north_deg,
                       "blank_share": st.blank_share, "start_shape": st.rules.start_shape,
                       "start_preset": st.rules.start_preset, "start_writing": st.start_writing,
                       "version": i18n.version_text(),
                       "map_centre": name_parts(pdf.stem)[2] if st.rules.centre_from_name else None}
                self._html(picker_html(st.pages[map_id], app))
            elif url.path == "/tavoletta":
                job = st.job((q.get("job") or [""])[0])
                html = (job.out / "tuner.html").read_text(encoding="utf-8")
                app = {"token": st.token, "job": job.id}
                self._html(html.replace("/*__APP_DATA__*/null", json.dumps(app)))
            elif url.path == "/api/job":
                job = st.job((q.get("id") or [""])[0])
                self._json({"state": job.state, "lines": job.lines, "error": job.error, "page": self._page_url(job),
                            "unknown": job.unknown, "readable": job.readable})
            elif url.path == "/api/preview":
                job = st.job((q.get("job") or [""])[0])
                self._send(200, (job.out / "relief_preview.png").read_bytes(), "image/png")
            elif url.path == "/api/maps":
                self._json({"maps": st.maps()})
            else:
                self._send(404, b"Not found", "text/plain")
        except LookupError as e:
            self._json({"error": str(e)}, 404)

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
            elif url.path == "/api/rebuild":
                base = st.job(data["job"])
                saved = st.memory(base.map).get("settings_of", {})
                which = preset_of(base.options)
                st.remember(base.map, settings_of={**saved, which: data.get("toml", "")},
                            design_of={**st.memory(base.map).get("design_of", {}), which: st.design(which)})
                job = st.start("build", base.map, base.options, data.get("toml", ""))
            elif url.path == "/api/tile":
                base = st.job(data["job"])
                job = st.start("tile", base.map, base.options, data.get("toml", ""), tuple(data["region"]))
            elif url.path == "/api/export":
                job = st.job(data["job"])
                self._json({"folder": st.export(job, data.get("folder"))})
                return
            else:
                self._send(404, b"Not found", "text/plain")
                return
            self._json({"job": job.id})
        except (KeyError, TypeError, json.JSONDecodeError):
            self._json({"error": i18n.t("app.bad_request")}, 400)
        except LookupError as e:
            self._json({"error": str(e)}, 404)
        except RuntimeError as e:
            self._json({"error": str(e)}, 409)
        except ValueError as e:
            self._json({"error": str(e) or i18n.t("app.bad_request")}, 400)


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
