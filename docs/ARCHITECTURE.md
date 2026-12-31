# How pdf-map-to-stl works

This page is for anyone changing the code. For using the tool, see the [README](../README.md).

## The idea in one paragraph

The goal is a tactile map **for blind and visually impaired readers**: everything is
judged by whether the printed plate can be read by touch. The people running the tool
are usually sighted.

An orienteering map exported to PDF (from OCAD or similar) is pure vector data: every
area, line and dot is a path with an exact colour, painted in a fixed order. So the
program never guesses from pixels. It reads the paths, recognises each map symbol from
its exact colour, width and pattern, works out what is visible where by replaying the
paint order with polygons, and turns each kind of area or object into a block of a
chosen height on a base plate. Then it makes the result readable by touch: it
simplifies what a finger cannot resolve, adds textures, north symbols, Braille
and a tactile legend, and checks what is still too fine. Pixels are used only to
*check* the result, never to make it.

## Pipeline

```
 MAP.pdf
   │  scene.py      every paint operation → polygon, cut by its clip paths and the window
   │                (a rectangle, a polygon or a fixed-size plate chosen in pick.html);
   │                dot-grid patterns (ISOM 402…) → one area = their clip outline
   │                (rows of dots in a larger clip: each dot on its own)
   ▼
 primitives (ordered)
   │  config.py     rules in config/*.toml → class (open_land, building, wall, …) + role;
   │                settings files and --set on top; classes switched off → merge_into
   ▼
 classified primitives
   │  compose.py    terrain: painter's algorithm with polygons → each point has one class
   │                objects: kept as drawn (walls, hedges, trees sit on the terrain)
   │  paper.py      the blank paper round the map is outside it, not forest: the window
   │                becomes the map's own shape
   ▼
 map model (PDF points)
   │  size.py       suggested print size from the passages and parts of the map
   │  relief.py     slopes (optional): bands between contours, lowest where the water is
   │  model3d.py    scale to print size, redraw lines along their centre (min width,
   │                caps and joins from [smoothing])
   │  generalize.py (simplify), remove artefact slivers, open narrow passages, widen thin
   │                areas, merge walls that are too close but keep the ways between them
   │                open, (round corners)
   │  model3d.py    standard point symbols, textures, Braille title, north symbols,
   │                scale bar, the cone of the position point (geo.py);
   │                extrude and merge
   ▼
 tactile model (mm) ──▶ model.stl (one body)
   │
   ├─ pieces.py         model_A1.stl… (a plate larger than the printer's bed, cut into pieces that fit it)
   │                    (tabs like swallows' tails, or of a puzzle, hold them)
   ├─ parts.py          parts/*.stl    (one STL per layer, aligned, non-overlapping; parts/A1/… for pieces)
   ├─ legend.py         legend.stl     (tactile key: samples + Braille labels)
   ├─ tactile_check.py  can it be read by touch? thin parts, gaps, height steps…
   ├─ describe.py       description.txt (for the reader: holding, legend, overview, where)
   │                    and build_notes.txt (automatic changes, check, files)
   ├─ config.py         settings_used.toml (every setting the build used)
   ├─ preview.py    relief_preview.png, legend_preview.png, tactile_check.png,
   │                relief_levels.png (slopes), ritaglio.png / crop.png (the chosen part of the map)
   ├─ tuner.py      tuner.html   (heights, switches, textures, shapes → settings.toml)
   ├─ report.py     symbols.csv, layers.svg, report.json
   └─ validate.py   classes.png, validation_errors.png (agreement with the rendered PDF)
```

`pipeline.py` runs these steps in order (`build`), and also makes stand-alone legends
from every symbol in a map (`build_legend_sample`); read it first. `cli.py` only parses
arguments.
`pick.py` is separate: it renders the page so the user can choose a crop. `app.py`
serves both pages from a small local web server. Page 1 (`pick_template.html`) chooses
the area and builds; page 2 (`tuner_template.html`) tunes, updates and exports. A third
window, "All settings" (`allsettings.py` + `allsettings_template.html`, route `/regolazioni`),
shows every setting of the config for one map and plate, built from the config itself, and
saves the changes key by key with those of page 2. "Interface language", at the top of the
three, is the language of their words and of the server's messages (`AppState.ui_lang`,
remembered in the app's memory as `ui_lang`; `app.interface_language`), never the plate's: page 1
gets its texts at each request, page 2 its texts from the server and the rest of its words
(layer names, textures, tactile check, symbols) from `words`, which `tuner.py` writes in every
language. Changing it tells every open page (a `BroadcastChannel`), and each reloads, keeping
what it would lose in `sessionStorage`. The same
templates are the pages of the terminal way, without the app's buttons. `build` reports
each step to a `progress` callback, by its number and name: `step_line` puts them in words.

## Modules

| Module | Does | Main function |
|---|---|---|
| `cli.py` | `pick`, `build` and `legend` commands | `main` |
| `pipeline.py` | runs all steps, writes outputs | `build(BuildOptions)` |
| `scene.py` | PDF → ordered primitives | `load_scene` |
| `geometry.py` | PDF path items → Shapely polygons (fill rules, stroke caps/joins, Béziers) | `fill_geometry`, `stroke_geometry` |
| `config.py` | loads the config and settings files; matches a primitive to a class; writes settings_used.toml | `load_config`, `Config.classify`, `Config.shown_as`, `settings_dict` |
| `compose.py` | visible terrain + objects | `build_map` |
| `paper.py` | where the map ends on the sheet: a ball rolls in from outside the page, on a picture of it, and what it reaches is blank paper | `map_ends` |
| `model3d.py` | layers in mm, textures, standard symbols, Braille title, north symbols, solid, STL | `build_layers`, `build_solid`, `write_stl` |
| `geo.py` | the position point (one on a plate): coordinates in any form, its cone | `parse_geo`, `pin` |
| `relief.py` | slopes (optional): bands between contour lines and their levels; the smooth surface through them | `find_relief`, `smooth_surface` |
| `size.py` | suggested print size from the map's details and scale | `suggest_size` |
| `generalize.py` | tactile simplification and optional smoothing of the layers | `generalize` |
| `braille.py` | text → Braille cells → dot positions in mm | `to_cells`, `dot_centres` |
| `letters.py` | text → raised capitals in mm, drawn as strokes (no font needed) | `shape`, `width_mm`, `wrap` |
| `legend.py` | the tactile legend plate and its text | `build_legend`, `classes_in_map` |
| `parts.py` | one STL per layer for slicers, with a README | `build_parts`, `write_parts` |
| `pieces.py` | a plate larger than the printer's bed, cut into equal pieces that fit it, named A1, A2…, cuts kept off the Braille; tabs like swallows' tails that go into the next piece | `plan`, `piece_outline`, `cut`, `label` |
| `tactile_check.py` | readability-by-touch checks | `check_model` |
| `describe.py` | the reader's description and the operator's build notes | `describe`, `reader_text`, `notes_text`, `automatic_changes` |
| `validate.py` | pixel check against the PDF | `validate`, `validate_drawing` |
| `drawing.py` | a map already tactile: its black, as drawn (`recognition.tactile_drawing`) | `drawing_map`, `raised_black` |
| `preview.py`, `report.py` | images, CSV, SVG, JSON | |
| `tuner.py` + `tuner_template.html` | interactive tuner: heights, switches, textures, shapes | `write_tuner` |
| `i18n.py` + `locales/*.toml` | languages: every text (Braille labels, description, pages, messages) per language; `braille.BRAILLE_CODES` holds each language's Braille cells; the current language is each thread's own (a build in the app keeps the plate's while the server answers in the interface's) | `t`, `text_in`, `num`, `set_language` |
| `pick.py` + `pick_template.html` | interactive area picker: rectangle, polygon or fixed-size plate | `write_picker`, `picker_data`, `picker_html` |
| `unknown.py` | the symbols to ask about in page 2 (unrecognised, guessed, told), each with a picture from the map | `unknown_symbols`, `class_options` |
| `app.py` | the program in the browser: a local server for the two pages, builds with progress, update, test tile, export, what each map remembers | `run_app`, `make_server`, `build_options` |
| `allsettings.py` + `allsettings_template.html` + `locales/settings/*.toml` | the window "All settings": the most used settings or all of them, a short title beside each and what it does on hover, or under it (one title and text per key and language), saved key by key | `page_data`, `apply_changes`, `merge_settings` |

## Key decisions

**Vector only.** Earlier versions (V14, V15) mixed vectors with a 600 dpi raster and
fought anti-aliasing, colour thresholds and a pixel/vector misalignment. Here geometry
comes only from paths, and the renderer and the drawings share one coordinate frame,
so there is nothing to calibrate.

**Dot screens are areas.** OCAD exports patterns such as ISOM 402 as thousands of dots
on a page-wide grid, trimmed by a clip path that is the area outline. `scene.py`
detects a clip whose content is only same-colour, same-size dots and uses the clip
outline as the area. The dot diameter and spacing identify the symbol (open land with
trees yellow dots, orchard green, cultivated land black: the ISOM 2000 sizes times the map's enlargement).

**A window, not the whole page.** A map page also holds a title, control descriptions,
logos and a north arrow printed on top of the map; converted, they would become terrain.
So the operator always picks the part to convert: a rectangle, or a polygon that follows
the area of interest (`Scene.window`). Everything outside it is dropped in `scene.py`;
the model keeps a rectangular plate, with a raised line along a polygon's edge. A plate
of fixed size (`--plate`, "Fixed size" in pick.html) is a rectangle computed in
`pipeline.plate_window`: at the chosen scale it fills the plate, less the margins that
`model3d.margins` gives for the title, north symbols and coordinates. In the app the page asks
for them at every change (`/api/plate`, `pipeline.plate_ahead`): the rectangle it draws is the one
that will be built, however long the name, and what would stop the build is said before it starts.

**An error says what to do.** What the person at the page can put right is an `i18n.Problem`: a text
of `locales/`, said in the plate's language on the command line and in the interface's in the app.
`app.reason` gives the others (no memory, a full disk, a wrong setting, a shape the geometry
library cannot work out) a message of their own. On each page of the app there is one line for all of
them, in the bar at the bottom with "Build", always in view: it speaks when a field is left, never while
one types; it begins with the name of the field, "Build" goes to that field, and nothing asks to be
pressed twice. Neither the bar nor the bubble with an explanation covers the field one is in.

**The last build asked is the one made.** In the app a build is a process of its own
(`app.build_apart`), so it can end at any moment: "Stop", or "Build" pressed again after a change,
which takes the place of the build going on. A page opened again (F5) follows the build that is going on.

**Terrain vs objects.** Terrain classes (paved, open land, forest, buildings, water…)
tile the map: every point has exactly one. They come from replaying the paint order.
Objects (walls, hedges, trees) are placed on top using their own outline, so a wall
never punches a hole in the open land under it. Ignored symbols (course, contours,
north lines, thin outlines) are dropped before composing, so they never hide anything.

**Configuration, not code.** Everything specific to a map or a symbol set is in
`config/default.toml`: which colour is which symbol, which class is terrain or object,
heights, minimum widths. Supporting a new map should normally need no code change.

**Every automatic decision is a setting.** Textures, standard symbols, line ends and
corners, smoothing, each generalisation step, and whether a class is shown at all have a
default in the config and can be changed per build (`--settings`, `--set`, the tuner),
without editing it. Settings are checked key by key, so a typo is an error. Each build
writes `settings_used.toml` and lists its automatic changes in `build_notes.txt`, so
nothing happens without a trace. All settings: [SETTINGS.md](SETTINGS.md).

**Switching a class off keeps the map whole.** A terrain class that is off (canopy, by
default) is resolved in `compose.classify` into its `merge_into` class before the painter's
algorithm runs, so its area is not lost; `Classified.source` keeps the original class
for `symbols.csv` and the description. An object class that is off is ignored.

**The guidebook's symbol set by default.** `config/default.toml` follows the draft
guidebook on converting ISOM / ISSprOM maps into tactile orienteering maps (Norwegian
Orienteering Federation): a few broad categories (paved, open land, forest, forbidden,
building, water, barrier, tree, man-made object, boulder), standard point symbols
(`shape = "dot" | "ring" | "cross"`), title and scale at the top left.

**One part per layer.** 3D printing can do more than a thermoform sheet: each layer can
get its own filament, colour or surface treatment. `parts.py` cuts the model into
touching, non-overlapping solids in one coordinate system: every area owns a top skin
of the plate (so even flat areas are a part), objects only exist above the ground under
them, textures sit on their area, recesses own their floor.

**Readable by touch, by design.** Default heights sit on levels 0.6 mm apart, and
classes that share a level get a raised texture, so no two touching areas feel the
same. Walkable ground is low, barriers are high, water is recessed. A piece too narrow
for its texture gets the pattern moved or made smaller, or else stands smooth at the full
height of its class (`generalize.narrow_texture`); the model records what each texture
became (`TextureUse`), and the legend, the description and the check use that record,
never the settings alone, so they describe what the reader will feel. The thresholds in
`[tactile]` (1 mm features, 3 mm gaps, 0.5 mm steps) are common tactile-graphics
starting values; they should be confirmed with readers.

**The details decide the size.** A tactile map can be printed at any size, so the
size is not a fixed default: `size.py` measures every passage and raised part of the
composed map and suggests the size at which 90 % of them meet the tactile rules, within
100 to 1000 mm, with a one-piece alternative when the plate exceeds the printer bed.
Generalisation then only has to fix the remaining few. The measurement runs on the map
as drawn and takes seconds, so `pdf-map-to-stl size` can answer before a build.

**Generalise, then check.** `generalize.py` does the safe, common simplifications a
tactile cartographer would do by hand, always moving area between terrain classes so
they keep tiling the map. `tactile_check.py` then reports whatever is still too fine,
with locations, instead of silently hiding it.

**Everything a reader needs is on the plate.** North symbols, Braille title and scale,
a scale bar to feel distances, separate Braille legend, and optionally where the map is on Earth (position pins with
their coordinates in Braille, for navigation apps); Braille is placed at standard
physical size, never scaled.

**STL files are closed for every reader.** `manifold3d` keeps two volumes that touch
along an edge (two areas meeting at one corner) apart with duplicate vertices at the same
place. An STL has no topology: any reader merges vertices by position, and that edge then
belongs to 4 faces. Float32 coordinates also merge vertices closer than about 0.00003 mm.
`model3d.printable_mesh` (called by `write_stl`) collapses tiny edges, moves those
duplicates up to 0.002 mm apart into their own volume, and rebuilds the mesh from the
float32 coordinates; `report.json` counts the open edges of each file as written.
Raised layers that cross a recess (a wall along a lake) stand on its floor, like the
position pins, so there is no tunnel under them (`_recess_fills`; `parts.py` does the same).

**Bad input is reported, not converted silently.** A page with `/Rotate` is read as it is
shown (`scene._rotate_drawings`), so the window picked in `pick.html` is the one
converted. A window with no vector drawings (a scan) is an error. After the comparison
with the PDF, low agreement or a small checked area is a warning (`[validate]`), and so
is every symbol recognised only by its nearest colour or a measured size scale
(`[recognition]`, `config.estimate_size_scale`, `Config.nearest_rule_colour`).

**Heights are confirmed by touch.** `tuner.html` lets the operator try heights, switches,
textures and shapes on a 3D view (or in a plain form) and saves `settings.toml`;
`--region` prints a small test tile to have them read before printing the whole map.

## Coordinate frames

| Where | Units | Origin | y axis |
|---|---|---|---|
| PDF / scene / compose | points (1/72 in) | page top-left | down |
| `--crop` (window: rectangle or polygon) | mm on the PDF page | page top-left | down |
| model / STL / `--region` | mm on the print | model bottom-left | up |

`model3d._to_model` is the one place that converts PDF points to model millimetres.

## Common changes

- **A symbol is recognised wrongly or not at all:** look at `symbols.csv`, then add or
  reorder a `[[symbol]]` rule in the TOML (first match wins).
- **A map from another drawing program:** its colours need rules with its `maker`
  (see "Maps from other programs" below).
- **A new kind of feature:** add a `[class.name]` with a role and height, then point a
  rule at it. Objects can set `min_width_mm`.
- **Textures, symbols, Braille labels, heights, colours:** `texture`, `shape`/`size_mm`,
  `label`, `height_mm`, `colour` of each `[class.*]` in the TOML; texture presets in
  `[texture.*]`; Braille size in `[braille]`; switches in `[features]`; outline drawing
  in `[smoothing]`; generalisation steps in `[generalize]`; check thresholds in
  `[tactile]`; top skin of parts and legend height in `[output]`. See SETTINGS.md.
- **A new setting:** only for a choice someone would make: a measure that follows from another is a property of
  the same dataclass (14 December 2026). Add a field to the matching dataclass in `config.py` (unknown keys
  are rejected, so the TOML cannot use it before), use it, add it to `default.toml` and
  to SETTINGS.md, with a title and a text in `locales/settings/`, and to `allsettings.BASIC` if it is one of the most
  used. `settings_dict` writes it to settings_used.toml by itself. A setting that goes is named in `config.RETIRED`.
- **Change how the solid is built:** `model3d.build_solid`.
- **Change the check:** `validate.py`. Keep `tests/test_sample_pipeline.py` passing: it
  checks the STL is watertight, the agreement is at least 99.5 %, and two runs give
  byte-identical files.

## Maps from other programs: limits and work to do

Recognition goes by exact colour (and line width, dot size). Each program that draws
orienteering maps writes the colours of the same symbol its own way, so the rules are
written per program: rules without `maker` were made on maps exported by OCAD (the
Night-BO maps of Bologna), rules with `maker = "OpenOrienteering Mapper"` on three
Bologna town maps drawn with OpenOrienteering Mapper (6 December 2026). `scene.load_scene`
reads the PDF's Creator and Producer into `Scene.maker`; `compose.classify` sets
`Config.maker_used`; `Config.rules_in_use` drops the rules of other programs, so they do
not exist for that map, not even as nearest colours (`validate.py` uses the same list).
Every symbol of seven OCAD maps was classified as before the Mapper rules, and every symbol
of the three Mapper maps as with the hand-told colours they were first built with.

What this cannot do yet, in order of what would help most:

1. **Three palettes only.** OCAD's, Mapper's with the ISSprOM 2019 set (sprint, town), and
   OpenOrienteeringMap's (point 4). A
   forest map (ISOM 2017), a map drawn with another program, or a club's own symbol set
   can still have unknown colours.
   Then the app refuses the plate and page 2 asks what each colour is: the answers are
   `recognition.known` of that map. Copy them into `[[symbol]]` rules with that program's
   `maker` so the next map of it needs nothing (SETTINGS.md, "Maps from other programs").
2. **Meanings learnt on three maps.** Mapper rules whose `isom` starts with `?` are guesses
   from those maps (red, dark blue, the darker yellow-brown, grey dots, the white 0.5 mm
   lines); others are choices made for the event of 13 December 2026: half-strength purple
   (out of bounds) is forbidden ground, thick black lines (0.4 and 0.5 mm) are walls, the
   darker light brown (busy places) is paved, the dark green line is a wall, not a hedge of
   beads. Check them on other Mapper maps.
3. **The maker must be in the PDF.** A Mapper map saved again by another program (printed
   to PDF, edited in a PDF editor) may lose the name "OpenOrienteering Mapper": its
   colours are then unknown. The same black means walls on Mapper maps and other small
   symbols on OCAD maps, so a rule for every PDF is not a way out.
4. **OpenOrienteeringMap** (the website, not Mapper; 28 December 2026). The rules come from its
   public style files (`github.com/oobrien/oomap`) and seven maps, 1:4000 to 1:10000. Paths and
   streets for walking, black dashes there, are street on the plate: often they are the only way
   through. White is forest in its PseudO style and plain ground in StreetO, so `load_scene`
   reads the style on the sheet. Ground nobody described is shown as open land, houses and
   gardens (olive) as forbidden, in town too. The bank of a stream is told from a wall by its
   width (1.6 pt); a power line, as wide as a wall (1 pt), by its masts, painted just before it
   (`marks_mm`), and is left out. The blue square of a fountain, always of one size, becomes the
   usual fountain (`objects_by_shape`). Benches, picnic tables and bins, all a black × there, are left
   out (class `bench`, off): up to 35 on one plate. A railway or a tram line, drawn alike, cannot be felt
   either: the build and `description.txt` warn that there is one. Marsh, sand and scree patterns are not shown. The
   map is OpenStreetMap, not a survey: what is missing there is missing on the plate. The website
   leaves out the driveways to the houses unless "Show driveways" is on: the sheet says so, and
   the program warns.
5. **The next step.** Recognise colours by what they are in the standard (the CMYK of each
   ISOM / ISSprOM colour, which every program starts from, and the names of spot colours
   where a PDF keeps them) instead of exact RGB per program. Then the rules would be
   written once per symbol, not once per program.

## Tests

`pytest` runs unit tests (geometry, Braille, generalisation, tactile checks, parts,
legend) and end-to-end checks on `samples/Navile 1-5000 44.53571, 11.34964.pdf`, a real
sprint map, on a 50 x 37 mm window of it (`tests/sample_map.py`), mostly at a fixed
120 mm print width so they stay fast; `tests/test_size.py` checks the suggested size.
`tests/test_robustness.py` covers inputs and outputs that once failed silently: STL files
closed for any reader, walls over water, rotated pages, scans, other export scales and
colours, coordinates with typos, passages between different classes, and identical
rebuilds from `settings_used.toml`.
Tests of 3 s or more, or that need a whole plate, a large piece of the sample map or a browser
page built for them, are marked `slow` (`pyproject.toml`): `pytest -m "not slow"` runs the others
in under a minute, at every change; `pytest` runs all of them (about 45 minutes) before a merge.
A new test that builds a plate gets `@pytest.mark.slow`.
`ruff check src tests` must pass.
