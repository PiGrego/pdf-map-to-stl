# pdf-map-to-stl

**In italiano:** come installare e provare il programma, in [COME_PROVARE.md](COME_PROVARE.md).

Turns a vector orienteering map (a PDF exported from OCAD or similar) into a tactile
map for blind and visually impaired orienteers: a 3D-printable model, as one STL and as
one STL per layer for the slicer, with a tactile legend. Made by Gregorio Pisaneschi with
the contribution of BrailleFly and Corifea ([licence](#licence)).

**Paper:** Gregorio Pisaneschi, [From orienteering maps to 3D-printed tactile maps: an open-source tool
co-designed with blind readers](https://arxiv.org/abs/2612.32577), preprint, arXiv:2612.32577, 2026.
It says how the tool works, why the plates are made this way and what blind readers said about them.
To cite the tool, please cite this paper.

The PDF must be drawn with lines, not be a picture: from OpenOrienteering Mapper export it
as vector graphics, not raster. Where there is no orienteering map, the free website
[OpenOrienteeringMap](https://oomap.dna-software.co.uk/) draws one from OpenStreetMap: turn on
"Show driveways" in its "Rendering options" before saving the PDF. A scan, or a map exported as an image, gives no plate (the
app says so as soon as the map is chosen).

How it works inside: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). The IOF map
specifications (ISOM, ISSprOM) are in [docs/specifications](docs/specifications). Every setting, and every
decision the tool takes on its own: [docs/SETTINGS.md](docs/SETTINGS.md).

## Made to be read by touch

The default symbol set follows the draft guidebook *Conversion of ISOM and ISSprOM
orienteering maps into tactile orienteering maps* (Norwegian Orienteering Federation
with Tommaso Scalet): a few broad categories a cane user can tell apart, instead of the
full ISOM / ISSprOM set.

Blind readers touched the first printed plates (December 2026); the defaults follow what they said
(notes of 5 December 2026). The defaults are a starting point: every choice can be changed.

| Tactile symbol | How it feels (default) | From map symbols |
|---|---|---|
| paved area | flat, smooth, the lowest level | paved areas |
| canopy | street level, ridges along the edge, 0.6 mm wide and 0.6 apart, 0.6 high: a feel more than a pattern | canopies (portici) |
| open land | raised 0.6 mm, small close domes (1.2 mm at the foot, 0.8 on top, every 2), no border | 401, 402, 403, 412, 415 |
| forest | the open-land domes, with domes like trees on them every 6 mm (2.5 mm across, 1.2 high); in the legend it is the tree | 405, 406, 408 |
| vineyard | as low as open land, soft straight ridges like rows, 1.2 mm wide, every 3 | 414 (on OpenOrienteeringMap maps) |
| impassable vegetation ("cespugli") | soft: a base 0.6 mm high with a round edge, humps 0.6 high on it (2.2 mm wide, every 2.8, up to 3.6 on wide areas), joined by thin saddles half as high: no way through | 410 |
| forbidden area | a base 0.6 mm high, thin sharp crossed ridges 0.6 high on it (one line, 0.45 mm, every 2, up to 3.2 on wide areas) with a round node where they cross; 1 mm free between them and the edge | 520 out of bounds |
| building | raised 1.2 mm, a groove winding over its top like a maze (0.4 mm wide, a turn every 1.6) | 521 |
| water | recessed 0.6 mm, wavy ridges | water |
| wall | smooth ridge 1.2 mm high | walls, fences, the tracks of a railway |
| hedge | ridge 1.2 mm high, a row of small domes that touch | impassable hedges |
| stairs | low ridges, 0.6 mm, one per step, on flat street | 532 stairway |
| tree | dome, 2.5 mm across, 1.2 mm high (none inside a forest) | tree dots and rings |
| fountain | ring 5 mm across, 1.2 mm high, notched across, hollow inside | small rings of water, small blue crosses or asterisks |
| man-made object | cross, 3.5 mm | the black × objects, small black rings (statues), high towers |
| boulder | pentagon, 4 mm | (no rule yet) |
| where I am | cone with a round tip, 6 mm across, 3.6 mm high | the point you choose |

Heights are multiples of 0.6 mm: streets are 0, what can be walked on is low (0.6), what cannot is
high (1.2), water is a hollow. Patterns run up to the edge of their area; only the ridges of the forbidden areas
stop 1 mm before it, so that a finger feels where they end. The plate is made for the
nozzle and the layer height in `[print]` (0.4 and 0.12 mm by default; "Nozzle" and "Layer" in "Adjust"):
nothing raised and no gap is narrower than two nozzles (0.8 mm), no ridge narrower than one printed
line (0.45 mm), no groove narrower than one nozzle, every height is a whole number of
layers, every dome is cut flat where it is two nozzles wide, so that its last layer is not a point,
and edges are rounded by two layers. Braille dots are the standard dome cut that way, about 0.48 mm
high. Why: [docs/FONTI.md](docs/FONTI.md) (in Italian).

The **simple** plate (`--settings simple`, or "Simple" in the app) keeps only streets, buildings,
obstacles, portici, green, trees and water, the compass rose, and a text of about ten lines.

**A map that is already tactile**, drawn for swell paper (`--settings tactile_drawing`, or "Map already tactile"
in the app), is not converted: the black of the sheet rises 0.6 mm as it is drawn, at the size of the
sheet, and the colours stay flat. Under the tick, the height and the least width of the lines can be changed. The symbols and the legend are those of whoever drew it. The PDF must be a
drawing (vector), not an image; text must be turned into outlines, and the build warns if some black is missing.

Footpaths, contours and the tags of cliffs are switched off (they can be switched on; a cliff
stays a wall, without its tags), and the course and other symbols with no tactile use are
left out.

Every model also has:

- A **compass rose** at the top right: a star of 8 points standing up, half of each point
  hollowed out with a rim round it, and an N in raised letters on its north point, like the rose of a tested
  tactile city model in bronze, or the north symbol of the Norwegian guidebook, a ring with a
  handle under an n in Braille (`features.north_style`, asked on the first page), and the **Braille title**
  at the top left. Braille is standard size (dots 1.5 mm, 2.5 mm apart, cells 6 mm apart),
  never scaled with the map.
- A **scale bar** under the title, to feel distances: 4 cm long at most, in four equal parts
  of a round distance (at 1:1000, 40 m in 40 mm), long ticks at the ends and in the middle,
  short ones between, and the distance in Braille beside it (`[scale_bar]` in docs/SETTINGS.md).
- A **raised line where the map ends**, between the map and the margins with the title and the
  QR code, so that a margin is not taken for a street (`features.map_edge`).
- **A tactile legend** (`legend.stl`) with one sample of every symbol on the plate, and
  nothing else, each with its name in raised letters and in Braille under them, beside a sample as
  tall as both. Flat symbols get a raised frame so they can be found; a low line parts two columns.
- A **cone** and its **QR code**, which opens the place in a map app: at the middle of the plate, or at the point you
  choose on the map; one on a plate. The code needs the coordinates of the middle of the map, from its file name or
  from you; without them the cone is there alone. The code is left of
  the compass rose, or where it takes least room; its three corner squares stand higher, to know it by touch.
- **Raised letters** for readers who do not read Braille, most blind people: the plates can be
  written in Braille, in Braille and raised capitals, or in capitals only ("Writing" in the app,
  `[letters]` in docs/SETTINGS.md).
- **Tactile generalisation:** drawing artefacts removed, passages narrower than 3 mm
  widened, areas narrower than 1 mm widened, walls closer than 3 mm merged, but a gate, a
  stairway or an alley between two walls stays open. Walls are
  redrawn along their centre line at least 1 mm wide, with round ends and corners.
- **A tactile check** of what is still too thin, too close or too similar to feel,
  with locations (`build_notes.txt`, `tactile_check.png`).
- **A plain-text description for the reader** (`description.txt`): how to hold the
  plate, the legend in words, an overview of what is where, the scale, where it is.
- **Build notes for whoever prints it** (`build_notes.txt`): every automatic change
  with its setting, the check results, the files.

## Everything is a setting

Each of these choices has a default you can change for one build, without editing the
config: textures on or off (all of them, or per class), which texture goes on which
area, standard symbols or shapes as drawn, round or sharp corners, how much smoothing,
each generalisation step, and which classes are shown (canopy, footpaths, contours).

```
pdf-map-to-stl build MAP.pdf --settings no_textures           all areas smooth: texture them in the slicer
pdf-map-to-stl build MAP.pdf --set class.canopy.enabled=true  show canopy (portici, galleries)
```

`tuner.html` does the same with switches and a 3D view. Each build writes
`settings_used.toml` with every value it used. All settings: [docs/SETTINGS.md](docs/SETTINGS.md).

## Where the map is: the position point

Blind readers use the map together with a navigation app, so the plate can say where it
is on Earth. A tall cone marks one place: the middle of the plate by itself, or the one you
choose, on the page ("Cono", "Dove scelgo io", then a click on the map) or with `--geo`:

```
pdf-map-to-stl build MAP.pdf --crop ... --geo 80,200
pdf-map-to-stl build MAP.pdf --crop ... --geo 80,200,44.51500,11.34000
```

`X,Y` is the place on the PDF page in mm from its top-left corner. Its latitude and longitude
are worked out from those of the middle of the map and its scale, or given after it: decimal, as a
web map copies them, or degrees, minutes and seconds. The cone is higher than anything else;
its coordinates are in `description.txt`, not on the plate, in
decimal degrees, the form navigation apps accept, and in the QR code. `build_notes.txt` gives a web-map link.

## Slopes (experimental)

Off unless you ask for it: tick **Show slopes** in `pick.html`, or add
`--set relief.enabled=true` to the command. The ground then rises smoothly, 4.8 mm at
every contour line, so a hill can be felt; the page asks for that height once slopes are
ticked (`relief.step_mm`). The lowest ground is where the water is; check
`relief_levels.png` (darker = higher). Details in [docs/SETTINGS.md](docs/SETTINGS.md) (`[relief]`).

## Size and scale

A tactile map can be printed from 100 mm to 1000 mm across; the right size depends on
the map's detail. By default every build uses the **suggested size**: the one at which
90 % of the map's passages are at least 3 mm wide and its raised parts at least 1 mm,
rounded to a round tactile scale. The map scale is read from the page ("Scala 1: 5000")
or given with `--map-scale`. When the plate is larger than the printer's bed (`size.bed_mm`,
256 mm; 180 for an A1 mini), it comes out in **pieces** that fit it, `model_A1.stl`,
`model_A2.stl`… (rows A, B… from the top, columns 1, 2… from the left; each name cut under
its piece, and tabs like swallows' tails that go into the next piece and hold them together), and the build also says which `--scale` fits the bed in one piece and how much
detail that keeps. Every build also writes a picture of the chosen part of the map
(`ritaglio.png`, or `crop.png` in English) with the cuts of the pieces; see `[pieces]` in
[docs/SETTINGS.md](docs/SETTINGS.md).

```
pdf-map-to-stl size "maps\my map.pdf" --crop 70,190,120,227     the suggestion only, in seconds
```

`--scale 1000` or `--width 250` build at another size. The guidebook recommends
**1:500 to 1:1000**; details are in [docs/SETTINGS.md](docs/SETTINGS.md) (`[size]`). The thresholds (1 mm features, 3 mm gaps, 0.5 mm height
steps) are common tactile-graphics starting values in `[tactile]` of the config: confirm
them with readers, using test tiles (step 5).

## Install (once)

**The simple way, on Windows:**
1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/). In
   the installer, tick "Add python.exe to PATH".
2. Get the program: on GitHub, "Code" → "Download ZIP", then extract it. You can also
   use `git clone`.
3. Double-click **`Installa.cmd`** in the program's folder. It prepares everything, which
   takes a few minutes and needs internet, and puts a **"Mappe tattili"** icon on the
   desktop.
4. Double-click "Mappe tattili" on the desktop: see **The simple way: the app** below.

**By hand, or to work on the program** (Python 3.11 or newer):

```
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
```

Below, `pdf-map-to-stl` means `.venv\Scripts\pdf-map-to-stl` (or just `pdf-map-to-stl`
after `.venv\Scripts\activate`).

Put your own maps in `maps/`: Git ignores that folder (except its README), so they stay
on your computer.

**Language.** Everything a reader touches or hears (the Braille on the plates, the
legend, `description.txt`) and every page and message is in Italian by default, or in
English with `--lang en` (`output.language`). In the app, **Interface language** at the top of
each page changes the words of every page (Italiano or English) and never the plate's language,
which is **Language of the plate** on the first page. Braille follows the code of the language:
Italian Braille has its own accented letters and punctuation. The texts are in
`src/pdf_map_to_stl/locales/`: copy `en.toml` to add a language.

## The simple way: the app

Double-click **`Avvia mappe tattili.cmd`** in the project folder (or run
`pdf-map-to-stl app`). The browser opens one page; there is nothing to type in a terminal.

1. **Map:** choose it from the list, the PDFs in `maps\` and `samples\`. With the keyboard,
   Enter opens the chosen one. To add one: **Add a map (PDF)**, or drag its PDF onto the page. Its
   name on the plate can be changed.
2. **Simple or detailed**; Braille, print letters or both; the language of the plate.
3. **Middle of the map**, which comes with the map, and **Where I am**, from a phone
   (latitude, longitude). The page answers "Found", "You are near the edge" or that the place is
   off the map. Good to some tens of metres. Both can be left empty: then move the plate on the
   map with the mouse. The **cone** marks the middle of the plate, or the place you choose. **Slopes** are off.
4. **Build**, always in view at the bottom of the panel. If something is to be put right it goes to that field and says what
   to type there. Changed your mind while it builds? Change it and press **Build** again, or **Stop**. The preview of the
   plate takes the place of the map.
5. **Save the files** asks for a folder, then saves the plate as one model (`model.stl`) and as
   separate parts (`parts\`), the legend and `description.txt`. Everything else goes in a
   `dettagli` (details) folder.

**Adjust** opens another window with the 3D preview and, for each layer of the plate, its
height and its texture (any texture of the library, the recommended ones first) or, for a tree, a fountain or a
statue, its shape: a rounded dot (a dome), a flat one (a cylinder), ring, cross, pentagon, square, triangle, or as
drawn on the map. Heights show at once; **Update** builds the plate again, and the first
page then shows and saves the new one. Under **Other**: pattern and border of each layer,
**Join to…** (a layer becomes part of another, for example walls joined to private areas), a
test tile to try by touch. If the map has symbols the program does not know, the window shows
each with a picture and asks what it is; the map remembers it.

**All settings** (at the end of **Adjust**, and in **More options** on the first page) opens a
window with the settings of the program, in Italian or in English: **Basic**, the most used ones, or
**Advanced**, all of them, each with a short title, what it does and its starting value. Search for a word, change what you need, **Rebuild**. Changed settings are marked, each
can be put back to its starting value, and they are kept for that map and that plate only, together
with those of **Adjust**. **Save as a file** gives them as a `settings.toml` for the terminal way.

If the colours of most of the area are unknown, the plate would be wrong (a river shown as green):
the page says so and saves nothing until **Adjust** has been told what they are.

The program knows the colours of maps exported by OCAD (the sample maps) and of maps drawn with
OpenOrienteering Mapper and its sprint symbol set (ISSprOM 2019), and those of the OpenOrienteeringMap
website: it reads in the PDF which program made it. Maps from other programs may need **Adjust** the first time; what is still
missing is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), "Maps from other programs".

**More options** on the first page: the shape of the area (a plate of fixed size, a rectangle,
a polygon), drawn on the map or typed in mm, the two sizes of the print bed (a larger plate comes out in pieces that fit it),
what goes on the plate besides the map, the scale.

What a choice does is said with the pointer or the keyboard on it; **Show the explanations**, at the top of every page, writes
it under each one. With a screen reader each part that opens is a region or a group with the name of its button.

Each map remembers its area, its details and its settings (in `maps\.app\`). Keep the
black window open while you work; close it to quit. The settings are in `[app]`
([docs/SETTINGS.md](docs/SETTINGS.md)). The steps below do the same from a terminal.

## Make a tactile map, step by step

**1. Pick the window**

```
pdf-map-to-stl pick "maps\my map.pdf"
```

Open the `pick.html` it writes and draw the part of the map you want: drag a
**rectangle**, click the corners of a **polygon**, or choose **Fixed size** (or type
the window in millimetres). Copy the command it shows. Pick only map: a whole page also
holds the title, the control descriptions and logos, which would become terrain.

**Fixed size** is for a plate of a given size, for example to fill a printer bed. Type
the plate size (170 × 170 mm suits a 180 × 180 mm bed such as the Bambu Lab A1 mini),
and the scale of the tactile map (1:1000 by default), then click on the map where the
middle of the plate should go, or drag the square. The scale of the printed map, at the
top of the panel, is filled in when the page states it as text; otherwise type it. The command gets `--plate` and `--scale`: the
model comes out exactly that size, with the map filling it and the Braille title and
north symbols in its margins. If the title or the coordinates of the position point need
more room, the map gets a little less height, and the plate keeps its size.

A polygon window gives a map with the shape of the polygon: the plate stays a
rectangle, a low raised line runs along the polygon's edge so it can be felt, and
outside it the plate is flat (`features.window_edge`). The same happens where the window
takes in the blank paper round the map: the map ends where its drawing ends, and the
white of the sheet is not taken for forest (`recognition.blank_outside`).

**2. Build**

```
pdf-map-to-stl build "maps\my map.pdf" --crop 14.6,14.6,27.8,24.1
```

It builds at the suggested size (see **Size and scale** above), or at `--scale 1000` or
`--width 200` if you give one, or on a plate of fixed size (`--plate 170,170 --scale 1000`). Results go to
`outputs\<map name>\` (change with `-o`):

| File | What it is |
|---|---|
| `model.stl` | the tactile map as one body (one-material prints) |
| `parts\*.stl` | the same map, one STL per layer: see **Printing** below |
| `legend.stl`, `legend_parts\*.stl` | the tactile legend, as one body and per layer |
| `description.txt` | for the reader: how to hold it, the legend in words, an overview, scale, where it is |
| `build_notes.txt` | for whoever prints it: size, every automatic change with its setting, tactile check |
| `settings_used.toml` | every setting used; `--settings settings_used.toml` builds the same model again |
| `tactile_check.png` | where the model is still too thin, too close or too similar to feel |
| `relief_preview.png`, `legend_preview.png` | quick look at the models |
| `relief_levels.png` | only with slopes on: the levels the tool inferred, darker = higher |
| `tuner.html` | heights, on/off, textures and shapes of every layer, with a 3D view |
| `symbols.csv` | every map symbol found and what it became; **check this for a new map** |
| `validation_errors.png` | red = model disagrees with the PDF, grey = not checked |
| `classes.png`, `layers.svg`, `report.json` | details |

**3. Check the symbols** (needed for a map you have not used before)

Open `symbols.csv`. Each row is one kind of symbol found in the map (colour, line
width, dot pattern) and the class it was given. If a row says `unclassified`, or a
symbol got the wrong class, copy `config\default.toml` to e.g. `config\my_map.toml`,
fix the `[[symbol]]` rules there, and build again with `-c config\my_map.toml`.
Rows marked `[nearest colour ...]` were recognised by a colour close to a rule's colour
(another export of a map): check them too. If the map is printed larger or smaller than
the one the rules were made on, the build measures it and says so (`[recognition]` in
[docs/SETTINGS.md](docs/SETTINGS.md)). Read every line that starts with `Warning:`.

**4. Tune** in `tuner.html`: per layer, whether it is shown, its height, and its texture
or symbol shape; textures and standard symbols on or off for the whole model. It warns
when two areas would feel the same. Download `settings.toml` into the project folder and
run the build command the page shows (it adds `--settings settings.toml`).

**5. Print a test tile first:** in `tuner.html`, type a rectangle under **Test tile**:
it gives a command with `--region` that builds only that piece. Have it read by touch,
adjust, repeat.

**6. Print** the map and the legend, and give the reader `description.txt` (or read it
to them) with the plates.

## Printing

Print the plate and its legend (`legend.stl`) with the nozzle and the layer height they were made for
(`build_notes.txt` says them; 0.4 and 0.12 mm by default), in PLA, flat on the bed, outer walls slow
(40-50 mm/s), the fan at full speed, 4 or 5 solid top layers (a short guide in Italian:
[COME_PROVARE.md](COME_PROVARE.md); more on Braille: [braille3d.com](https://braille3d.com/beginners-guide-to-3d-printing-braille-at-home/)).

### One STL per layer

`parts\` holds one STL per layer: the base plate, every area (each owns the top 0.6 mm
of the plate under it, so flat areas too), every object, every texture, the north
symbols and the Braille. All files share one coordinate system and touch without
overlapping, so the slicer can give each layer its own filament or colour, fuzzy skin
or ironing, and so on. `parts\README.txt` lists the parts with a suggested colour.

Load them **as one object with several parts**, not as separate objects (the slicer
would drop each one to the bed and move it):

- Bambu Studio, OrcaSlicer: import all files at once and answer Yes to loading them as
  a single object with multiple parts.
- PrusaSlicer: the same question appears when the printer profile has more than one
  extruder; otherwise load `00_base.stl` and add the others with right-click > Add part.

## A stand-alone legend

```
pdf-map-to-stl legend "maps\my map.pdf" --title "key navile"
```

builds a legend plate with every tactile symbol found in the whole map (or `--crop`),
as `legend.stl`, `parts\*.stl` and `legend.txt` (which also lists the map symbols behind
each entry), in `outputs\<map name>\legend\`.

## Command reference

```
pdf-map-to-stl pick   MAP.pdf [--page N] [-o DIR]
pdf-map-to-stl size   MAP.pdf [--page N] [--crop X0,Y0,X1,Y1[,...]] [--map-scale N] [settings options]
pdf-map-to-stl build  MAP.pdf [--page N] [--crop X0,Y0,X1,Y1[,...]] [--width MM]
                              [--map-scale N] [--scale N] [--plate W,H] [-c CONFIG.toml]
                              [--settings FILE_OR_PROFILE]... [--set SECTION.KEY=VALUE]...
                              [--no-textures] [--region X0,Y0,X1,Y1] [--geo X,Y[,LAT,LON]]
                              [--title TEXT] [--no-validate] [-o DIR]
pdf-map-to-stl legend MAP.pdf [--page N] [--crop X0,Y0,X1,Y1[,...]] [-c CONFIG.toml]
                              [--settings FILE_OR_PROFILE]... [--set SECTION.KEY=VALUE]...
                              [--no-textures] [--title TEXT] [-o DIR]
```

- `--crop`: the window on the PDF page, in mm from the page's top-left corner: `X0,Y0,X1,Y1`
  for a rectangle, or `X,Y` of each corner (3 or more) for a polygon.
- `--map-scale`: the printed map's scale (e.g. `5000`); by default read from the page.
- `--scale`: build at this tactile scale (e.g. `1000`) instead of the suggested size.
- `--width`: printed width of the map in mm, instead of the suggested size.
- `--plate`: a plate of exactly `W,H` mm (one number for a square), with `--scale`: the
  window is made to fill it, centred where `--crop` is (`pick.html`, Fixed size).
- `--region`: part of the *map* on the model, in mm from its bottom-left corner (test tiles).
- `--title`: Braille title (default: the file name; `--title ""` for none).
- `--settings`: a settings file or a profile (`simple`, `no_textures`, `tactile_drawing`);
  repeatable, applied in order. `--heights` still works for old tuner files.
- `--set`: change one setting, e.g. `--set smoothing.line_join=mitre`; repeatable, applied last.
- `--no-textures`: every area smooth.
- `--geo`: where the cone is: `X,Y` on the page in mm, then, if you have them, latitude and longitude. One on a plate.

## Development

```
.venv\Scripts\python -m pytest -m "not slow"
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check src tests
```

The first line runs the quick tests (about four minutes), for every change. The second runs all
of them (about 45 minutes), before a change is merged: the tests marked `slow` build whole
plates or open browser pages.

GitHub runs the quick tests by itself (`.github/workflows/tests.yml`) on every pull request, on
`main` and every night: on Windows after `Installa.cmd`, as a tester installs the program (Python
3.12 and the newest), on Linux with the oldest Python allowed, with `ruff`, and once more on Linux
after a normal install (`pip install .`): the package carries a copy of `config/`, which stays at the
top of the repository, where it is edited. Each night's run
catches a new release of a library that breaks a new install; GitHub sends an email when a run
fails. Every test runs there when asked: Actions, "tests", "Run workflow", tick "full".

The tests that click in `pick.html` with a real browser need Playwright and its Chromium
(`.venv\Scripts\pip install playwright`, then `.venv\Scripts\playwright install chromium`).
Without them those tests are skipped.

Version 0.1 (V15: hybrid vector + raster, DXF for Creo) is in the Git history on `main`
before the `rebuild/vector-native` branch.

## Licence

Copyright (C) 2026 Gregorio Pisaneschi, member of the start-up BrailleFly and of the association
Corifea. Both contributed: BrailleFly with the 3D printing, Corifea with the feedback of blind
readers, and both with the public event of 13 December 2026.

pdf-map-to-stl is free software under the [GNU Affero General Public License](LICENSE), version 3
or any later version: anyone may use it, change it and pass it on, also for money. Whoever passes on
a changed version, or lets others use it over a network, gives them its source code under the same
licence. It comes with no warranty.

The licence is for the program. A map, and the plates made from it, keep the rights of whoever drew
the map. Not covered: the sample maps in [samples](samples) (Night-BO and the clubs that made them)
and the IOF specifications in [docs/specifications](docs/specifications) (CC BY-ND 4.0).
