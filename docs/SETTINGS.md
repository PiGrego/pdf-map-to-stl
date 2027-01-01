# Settings

Every choice the tool makes on its own is a setting with a default. This page lists them
all: what each one does, its default, and how to change it.

## How to change a setting

The defaults live in `config/default.toml`. You rarely need to edit it; instead, change
values for one build:

| How | Example | Use it for |
|---|---|---|
| a profile | `--settings no_textures` | a ready-made set of changes (below) |
| a settings file | `--settings my_settings.toml` | your own set of changes; only the values you want to change |
| one value | `--set class.canopy.enabled=true` | trying one change |
| the tuner | `tuner.html` → `settings.toml` | heights, switches, textures and shapes, with a 3D view |
| the app | "Tutte le regolazioni" (All settings) | any setting below, for one map and one plate, with its starting value and what it does: the most used ones ("Base") or all of them ("Avanzate") |

In the app, the window **All settings** (`allsettings.py`) is made from this file: a setting added
to `config/default.toml` shows up in it by itself. Beside each one only a short title is always on the
page; what it does is said with the pointer or the focus on it, as in a slicer (14 December 2026), or written under
it with "Show the explanations" (`app.explanations`). Both are in
`src/pdf_map_to_stl/locales/settings/it.toml` and `en.toml`, a title and a text per key, the same for
every class and every texture (a test checks every setting has them in each language). "Base" / "Avanzate"
at the top shows the most used settings or all of them (`allsettings.BASIC`, `app.settings_level`); a
setting with a few fixed values shows them all by name, and one that can be `"auto"` says so. Its changes
are saved with the map, key by key with those of page 2 ("Adjust"). Not there: the `[[symbol]]`
rules and `recognition.known` (page 2, "Symbols"). Settings chosen on page 1 at every build (the
language, the writing, the details, the slopes, the printer's bed, the name, the scale, the width)
and those of the whole app (`[app]`, `position.north_deg`, `position.blank_share`) are shown
but changed where they belong.

They are applied in order: the config file, then each `--settings` (in the order given),
then each `--set`. A later value wins. `--settings` and `--set` can be repeated.

A settings file looks like the config, with only the values you change:

```toml
[features]
textures = false

[class.canopy]
enabled = true
height_mm = 0.3
```

Every build writes **`settings_used.toml`**: all the values it used, and in what order
they were applied. Build the same model again with `--settings settings_used.toml`.
**`build_notes.txt`** has an *Automatic changes* section: what the tool changed on this
map (how many passages it widened, which symbols it merged…) and the setting behind each.
`description.txt` is for whoever reads the plate and names no settings.

**Measures that follow from another** are not settings ("riduciamo il numero di opzioni a quelle che servono e
parametrizziamo le altre", 14 December 2026): the neck and the corners of a tab from its length, the frame and
the corners of the QR code from its height, the tip of the cone from its foot. A settings file of before that
date still works: the settings that are gone are left out (`config.RETIRED`); `--set` of one is an error that
names what to use.

A misspelt setting or an unknown class is an error that names the known values; it is
never silently ignored. `--no-textures` is a shortcut for `--set features.textures=false`.

### Profiles (`config/profiles/`)

| Profile | What it changes |
|---|---|
| `simple` | the simple plate ("Semplice" in the app): streets, portici, green, woods, obstacles (walls are obstacles too, smooth and full), buildings, water, stairs, fountains and trees; the name without the scale, a small scale bar (`scale_bar.max_length_mm = 20`, a couple of centimetres), a short description |
| `no_textures` | every area smooth; classes differ only by height (texture them in the slicer) |
| `tactile_drawing` | for a map that is already tactile (`recognition.tactile_drawing`): only its black, raised; no title, north, scale bar or cone |

Add your own profile by putting a `.toml` file in `config/profiles/` (until 17 December 2026 there were also
`as_drawn` and `heights_only`, shapes as drawn on the map: `features.standard_symbols = false` and the
`[generalize]` steps switched off do the same).

## The settings

### `[size]`: the suggested print size

A tactile map can be printed at any size; what decides the right size is the map's
detail. With `output.width_mm = "auto"` (the default) every build uses the **suggested
size**, and `--width` or `--scale` override it. `pdf-map-to-stl size MAP.pdf [--crop …]`
prints the suggestion in a few seconds without building.

How it is found, on the map as drawn (before any generalisation):

1. Every **passage** between two raised parts of the same class (two buildings, two
   walls, two patches of open land; for trees, the gap between the printed dots) gives
   the enlargement at which it becomes `tactile.min_gap_mm` (3 mm) wide. Every **raised
   part** gives the enlargement at which it becomes `tactile.min_feature_mm` (1 mm) wide.
2. The suggestion is the enlargement that satisfies `detail_share` (90 %) of them. The
   rest is what generalisation adjusts and the tactile check reports.
3. With a known map scale it is rounded to a round tactile scale (1:900, 1:1000…),
   otherwise the width is rounded up to 10 mm.
4. The plate (map plus about 60 mm for the title and north symbols) is kept between
   `min_mm` and `max_mm` on its longer side. When the maximum decides, `build_notes.txt`
   says how big the map would need to be, and what share of the details survive.
5. If the plate is larger than the printer's bed (`bed_mm`, less `pieces.margin_mm` on each
   side), it comes out in pieces that fit it (`[pieces]`), and `build_notes.txt` also gives the
   `--scale` (or `--width`) that fits the bed in one piece, and the share of details at that size.

On the Navile sample: the 50 × 37 mm part used by the tests gets 1:900 (map 278 mm wide,
90 % of 373 details), or 1:1000 to fit a 256 mm bed (88 %); the whole A4 page would need
about 1040 × 1470 mm at 1:1012, and is capped at 1000 mm (68 % of its details).

| Setting | Default | What it does |
|---|---|---|
| `min_mm` | `100` | the plate's longer side is at least this |
| `max_mm` | `1000` | ...and at most this |
| `detail_share` | `0.9` | share of passages and parts that must meet the tactile rules |
| `ignore_below_mm` | `0.15` | details narrower than this on the PDF page are drawing artefacts, not counted |
| `bed_mm` | `256` | the printer's bed in mm: one number for a square bed, or `[width, depth]` (Bambu Lab A1 mini: 180; on P1 and X1 nothing can lie on the front left corner, 18 × 28 mm: `[238, 256]` for a piece that fills the bed). A larger plate comes out in pieces that fit it (`[pieces]`). In the app: "Piatto di stampa", its two sizes, in "Altre opzioni", the same for every map (the last ones used) |
| `min_map_share` | `0.25` | on a plate of fixed size the title, the scale and the symbols take their room first, and a long name on a small plate left the map a strip of a centimetre or two, that only its reader would find out. Where the map would have less than this part of the plate's height, or than 10 mm, the plate is not built: the message says to shorten the name, or how high the plate must be. `0`: 10 mm are enough. A plate may be larger than the sheet of the map: it is flat beyond it, with a raised line where the map ends; it is not built only where the sheet would fill less than this part of it |

### `[pieces]`: a plate larger than the printer's bed, in pieces

"Dare la dimensione dell'area che si vuole renderizzare 3D ma allo stesso tempo l'area di
stampa (così da avere già i modelli divisi)" (7 December 2026). The plate is built whole, so
the slopes, the patterns and the lines go on from one piece to the next; then it is cut
straight across into rows and columns of **equal pieces**, each at most the bed less
`margin_mm` on every side (256 → 246 mm), as few as the bed allows as it is or turned by a
quarter. A cut that would cross the Braille, the raised letters, the north symbols, the
scale bar, the QR code or a position pin moves up to `move_mm` to the nearest gap (half a
millimetre from them), as long as every piece still fits; `build_notes.txt` says which cuts
moved, and which could not.

Pieces are named like the squares of a chessboard read from the top left: rows A, B, C…
from the top, columns 1, 2, 3… from the left. The files are `model_A1.stl`,
`model_A2.stl`…, each closed and each within `output.max_triangles` (so a plate in pieces
keeps more detail than one file would); `parts/A1/`, `parts/A2/`… hold each piece's layers
for a multi-colour print. A legend larger than the bed is cut the same way (`legend_A1.stl`…,
its names starting with L). `description.txt` tells the reader in one line ("La tavoletta è
in 4 pezzi da accostare: 2 righe da 2."); `build_notes.txt` has a PIECES section with the
size of each piece; `relief_preview.png` and the picture of the chosen part of the map
(`ritaglio.png` in Italian, `crop.png` in English) show the cuts and the names. Page 1 of
the app says before building how many pieces a plate of known size makes, and draws the cuts
on the map.

| Setting | Default | What it does |
|---|---|---|
| `enabled` | `true` | `false`: one file, however big the plate |
| `margin_mm` | `5` | kept free on each side of the bed: a piece is at most the bed minus twice this |
| `move_mm` | `15` | how far a cut may move off Braille, letters or a symbol of the margins |
| `label` | `true` | each piece's name cut into its underside, mirrored so it reads when the piece is turned over, in the middle of the piece (left out on a piece too small for it) |
| `joint` | `"dovetail"` | how the pieces hold together (below): `"dovetail"`, tabs like swallows' tails that go into holes of the next piece; `"puzzle"`, the same with round heads; `"none"`, the pieces are only put side by side |
| `joints_per_cut` | `3` | tabs along each edge two pieces share, each in its own share of the edge, as near its middle as it can be |
| `joint_mm` | `6` | how far a tab goes into the next piece, at least 3. The rest follows: its head is 1.5 times as wide (9 mm, 7.8 once its corners are rounded), its neck on the cut 2/3 (4, then 5.2), every corner rounded with 1/5 of it (1.2: "falla smussata in modo che non abbia spigoli"), and no tab's middle is nearer than twice as much (12) to the corner of a piece |
| `joint_gap_mm` | `0.1` | asked on the first page of the app ("Tolleranza degli incastri"), which remembers it for every map: the hole is this much larger than the tab on every side. Tight, as the fit Gregorio tried on 7 December 2026 ("0.1 va bene, la chiavetta forza un pochino"); guides say 0.2 to 0.3. Raise it if the pieces do not go together, lower it if they are loose |

**Tabs** ("chiavette troppo larghe, troppo sottili, al posto delle chiavette effetto puzzle con code
di rondine o simile", 14 December 2026). Along each edge two pieces share, `joints_per_cut` tabs of the
left (or upper) piece go into holes of the other, as thick as the plate and all that stands on it:
nothing to print apart, and nothing under the plate. They are placed as the cuts are: never through the
Braille, the letters, a symbol of the margins, the box or a piece's name, never where less than 1 mm of
plate is left (deep water), and beside the trees and the other point symbols where there is room. They
stand out at the right and at the bottom of a piece, into the margin of the bed: a piece with its tabs
keeps at least 1 mm of it free. To put the pieces together, lay the bottom right one on the table and add
the others from above, going left and up. `build_notes.txt` (PIECES) says it, and the pictures show the
tabs. Sources: docs/FONTI.md.

Until 14 December 2026 the pieces could also be held by butterfly keys printed apart, in pockets under the
plate ("facciamo solo dovetail o puzzle o none").

A plate that fits the bed but has more than `output.max_triangles` triangles (wide slopes) comes out in as many
files as it takes: `output.split_over_max`.

### `[info]`: the box of the information

"Vorrei che la tavoletta delle informazioni nella mappa, che adesso occupa un'intera striscia,
occupasse un riquadro, perchè sennò nelle mappe grandi sprechiamo un sacco di spazio" (8 December
2026). The title, the north, the scale bar and the QR code go either in **strips**
as wide as the plate, above and below the map, or in a **box** in one corner of the map: the title,
the north and the scale bar at its top (as in the top strip), the QR code under
them (as in the bottom strip), and the map on all the rest of the plate, beside and under the box.
One north symbol only. A raised line (`features.map_edge`, `output.window_edge_*`) runs inside the box
along its sides that face the map. The guides group the title and the like in one place, usually
the top left, and close a legend on the map with a line (docs/FONTI.md).

**How the head of a plate lays itself out** (strips or box; 14 December 2026: "deve funzionare automaticamente").
From the top left, always in the same order, each thing in Braille and then in letters as in the legend: the
name, the scale, the scale bar with its distance. At the right the north symbol and the QR code, their feet on one
line. For each place of the code (left of the north symbol, under it, at the bottom right) and, in a box, each width, the rows are laid out and
the one that takes least of the plate is kept, as long as no word is cut (a shorter bar counts as a little plate
lost). The bar's distance in letters goes after its Braille, or under it where there is no room. A
long name goes on across the whole plate once it is under the code; nothing is nearer than 3 mm to anything else
(2 mm between the N and its point). `tests/test_after_the_event.py` tries it on 14 kinds of plate.

| Setting | Default | What it does |
|---|---|---|
| `box_from_mm` | `250` | a box on plates at least this wide, strips on narrower ones (on a 170 mm plate a 14 cm box would leave a sliver of map). `0`: always a box where one fits; a width larger than any plate (`10000`): always strips. Until 17 December 2026 `layout` (`"auto"`, `"box"`, `"strip"`) said the same |
| `corner` | `"top_left"` | the corner tried first; if a position point (with its pin and the room kept round it) is under the box there, the next free one of `top_left`, `top_right`, `bottom_left`, `bottom_right`; none free: strips |
| `box_width_mm` | `0` | 0: of the widths from 60 mm up to half the plate's, every 5 mm, the box with the same scale bar as the strips would have, the title on at most two lines and, among those, the least area; or this width |
| `pad_mm` | `5` | free round the title, the north and the QR code (in the strips or the box), and round the legend |
| `gap_mm` | `3` | between the things in the margins: the title and the scale bar, the bar and its distance in Braille, the arrow and its n |

A box is never more than half the map high: where it would be, strips. A fixed
plate (`--plate`, "Fixed size" on page 1) with a box shows the map on all of it. The cuts between
pieces and their tabs keep off the whole box, so it stays in one piece. `description.txt` says
where the box is and what is in it, and where each thing is in it; `build_notes.txt` gives its
size. On a 340 x 340 mm plate at 1:1000 with a position point the box is 140 x 77 mm: the strips
took 340 x 77.

The map scale comes from `--map-scale`, else `output.map_scale`, else the page itself
("Scala 1: 5000", "1:4 000"; `output.read_map_scale`). It sets the tactile scale in the
title and lets the suggestion use round scales.

### `[position]`: the position point

**One point on a plate** ("userei solo una coordinata/cono/QR nella mappa ... o quello di default al centro o uno a
scelta nella mappa", 14 December 2026; up to two before): a tall cone on the map, a QR code that opens its place
in a map app, and its coordinates in `description.txt` (not on the plate: "Sì, toglile", 14 December 2026). It is in the middle
of the plate by itself, or where you choose: "Cono" on page 1 ("Al centro", "Dove scelgo io": a click on the map,
"Senza cono"), or `--geo`. `--geo X,Y,LAT,LON` gives its place on the page and its coordinates; `--geo X,Y` only
its place, and its coordinates are worked out from those of the middle of the map (below). Where they cannot be
known, the cone is there alone, with no QR code: the place the plate is read from.

| Setting | Default | What it does |
|---|---|---|
| `auto` | `"middle"` | with no point asked for, the cone is at the middle of the plate, moved off a cut between two pieces. Its coordinates are worked out from the coordinate of the middle of the map (at the end of its file name, `app.centre_from_name`, or typed in the app), the map's scale and `north_deg`; a map that does not say where it is gets the cone alone. `"none"`: no cone unless asked for ("Senza cono" on page 1 of the app) |
| `auto_map_share` | `0.5` | on a small plate of fixed size the cone put by itself has no QR code where the code would leave the map less than this part of the plate's height, and more without it (`build_notes.txt` says so); `0`: always with the code. A point you put always has it |
| `pin_mm` | `6.0` | the cone's diameter at the foot ([why](FONTI.md)). The cone ends in a round tip a third as wide (2 mm; blind readers: "sarebbe meglio più smussato"), and no texture or raised border is nearer to it than half of this (3 mm) |
| `pin_height_mm` | `3.6` | above the plate: the most prominent thing on the plate, 2.4 mm above the buildings (5 December 2026) |
| `decimals` | `5` | decimals of the degrees; 5 is about 1 m |
| `qr` | `true` | a QR code of the point, in a raised frame: a phone camera opens the place in a map app. It goes left of the north symbol, under it or at the bottom right: where the margins (or the box) take least of the plate, and no word of the title is cut; a shorter scale bar, or one without its distance in letters, counts as a few mm of plate lost ("metti il QR accanto al nord, o comunque cerchiamo di non sprecare spazi vuoti", 14 December 2026). The coordinates are in the code and in `description.txt`, not on the plate: they were twenty signs to read for a place the code opens already |
| `qr_link` | `"https://maps.google.com/?q={lat},{lon}"` | what the code holds; `{lat}` and `{lon}` are the point's decimal degrees |
| `qr_module_mm` | `0.7` | side of one square of the code (33 × 33 squares: about 26 mm with its border) |
| `qr_height_mm` | `0.6` | how high the dark squares stand; print the `qr` part dark and the plate light. The code's three corner squares and its frame (1 mm wide, to find it by touch) stand twice as high (1.2), so that the finger tells it is a QR code ("si riconosce già se i tre quadrati di riconoscimento sono più in rilievo", 14 December 2026) |
| `blank_share` | `0.5` | "Where I am" in the app: where this much of the plate would be blank paper (around the map, the title, a table) the person is off the map, and nothing is built; `1` = never, for maps of open, white forest |
| `north_deg` | `2.0` | "Where I am" in the app: how many degrees east of true north the map's north points. Orienteering maps point to magnetic north as it was when they were drawn; 2 was measured on the sample map. At 500 m from the map's centre an error of 2 degrees is 17 m |

Coordinates that do not fit on one Braille line have the latitude on the first and the longitude on the next. Where
they need fewer lines across the whole margin than beside the QR code, the code moves below them.

The margin grows to hold the code; with `--plate` the plate keeps its size and
the map gets less height.

### `[app]`: the program in the browser

`pdf-map-to-stl app` (or `Avvia mappe tattili.cmd`) opens the program in the browser:
- page 1, with what changes from one plate to the next in view (the map, its name, the kind of plate, the writing, the
  language, the place, the cone, the slopes), the rest in "More options", and "Build";
- page 2, the plate, with "Update" and "Export".

Builds print a line at each step ("Step 2 of 9: …"), in the terminal and on the page.

| Setting | Default | What it does |
|---|---|---|
| `start_preset` | `"detailed"` | the plate already chosen on a map not built before: `"detailed"` or `"simple"` (streets, buildings, obstacles, portici, green and water: the profile `simple`; the first choice until 4 December 2026) |
| `start_shape` | `"fixed"` | the shape already chosen on a map not built before: `"fixed"` (a plate of fixed size, 170 × 170 mm at 1:1000, to move on the map), `"rect"` or `"poly"` |
| `map_folders` | `["maps", "samples"]` | the folders whose PDFs make the list of maps; a PDF dropped on the page is saved in the first |
| `max_pages` | `2` | PDFs with more pages than this (guides, symbol sets) are left out of the list of maps |
| `work_dir` | `"outputs/app"` | where the builds go while you work; they can be deleted |
| `memory_dir` | `"maps/.app"` | what each map remembers: the area, the details and the settings of page 2 |
| `first_symbols` | `8` | symbols to recognise shown at once in page 2; the others are in a closed list |
| `keep_builds` | `5` | builds kept in `work_dir` for each map; older ones are deleted |
| `validate` | `true` | compare each build with the PDF; a few seconds more, and it warns about unusual maps |
| `explanations` | `false` | `true` = what each choice does is written under it; `false` = it is said in a bubble, with the pointer or the focus on the choice (a screen reader reads it both ways). Until "Show the explanations", at the top of every page, is pressed: that is remembered for the whole app, and every open page follows it |
| `settings_level` | `"basic"` | "All settings" opens with the most used settings (`"basic"`) or with all of them (`"advanced"`), until one is chosen at its top; the choice is remembered for the whole app |
| `open_folder` | `true` | after Export, open the folder in the file explorer |
| `announce_every_s` | `30` | during a build, the step it is at ("Passo 5 di 9: …") is read aloud by the screen reader (a `role=status` line, on all three pages), at most every this many seconds, so a blind operator is not left in silence for minutes; `0` = never: only "Costruisco…" and "Fatta." |
| `centre_from_name` | `true` | a coordinate at the end of the PDF's name, as a web map copies it (`Navile 1-5000 44.53571, 11.34964.pdf`), fills in "Middle of the map" when the map has no remembered one: the coordinate that comes with the map travels in its name. The list of maps, the plate's title and the saved folder leave it out. `false` = the field starts empty |
| `interface_language` | `""` | the language of the app's pages (the area page, "Adjust", "All settings") and of its messages, until one is chosen with "Interface language" at the top of a page: `"it"`, `"en"`, or `""` for the language the app starts in (`--lang`, else `output.language`). The choice made on a page is remembered for the whole app and every open page follows it. It never changes the plate's language ("Language of the plate" on page 1, `output.language`: Braille, legend, description). How far a build has gone, and why it stopped, are said in the interface's language too; what a build writes (`build_notes.txt`) is in the plate's |

The server answers only this computer (127.0.0.1), and only requests that carry the
secret code of the address it opened.

### `[description]`: what the reader is told

Every build writes two texts. **`description.txt`** is for whoever reads the plate,
read aloud or on a Braille display: its size and scale, how to hold it, the legend in
words, an overview of what is where, and where it is on Earth. One sentence per line,
no setting names, file names or links. **`build_notes.txt`** is for whoever makes and
prints it: the window, the size, web-map links of the position points, every automatic
change with its setting, the tactile check and the files.

The overview splits the map into thirds across and down (nine parts: "at the top
left", "in the centre"…) and says, for each item of the legend, which parts hold most
of it (the rules: `describe.where_on_map`). Three parts in a row or a column are said as one band ("along the top").

| Setting | Default | What it does |
|---|---|---|
| `style` | `"full"` | `"short"` (the simple plate): only how to hold the plate and what each thing feels like, compared with the others instead of measured, in about ten lines |
| `overview` | `true` | write the overview ("SGUARDO D'INSIEME" in `description.txt`: where each thing of the legend mostly is); `false` = leave it out. The plate is the same |

### `[relief]`: slopes, a smooth surface (experimental, off by default)

With `--set relief.enabled=true`, every band between two contour lines is raised one
step above the band below it, like the "layer cake" relief of tactile and 3D maps, so a
reader can feel a hill rise and a slope fall. Everything on the ground rises with its
band. In `parts/` every part rises too, and the plate fills the space under them.

A map does not print the height of each band, so the direction is inferred: the bands
with water (lakes, canals) are the lowest, and the ground rises at every contour going
away from them, except where a slope tick on the map says it falls. This fits a park or
a hillside that slopes one way, with hills inside closed contours; a valley between two
hills without slope ticks can come out upside down. Check `relief_levels.png` (darker =
higher) and the SLOPES section of `build_notes.txt`. The reader's `description.txt` only says how
the ground rises and how high, in round numbers ("Il terreno sale piano a ogni curva di
livello: 3 curve, fino a 11,5 mm sopra il punto più basso.", 7 December 2026: what a reader
needs, without settings and file names).

Contour lines that are interrupted, or end at the window's edge, are joined across the
gap or to the edge; every join goes 0.02 mm past the line or edge it meets, so that the
two always cross (until 6 December 2026 a join could miss the edge of a window drawn as a
polygon by a rounding error, and two bands became one).

When the plate shows only a piece of a larger map, the piece may hold too few contour
lines and slope ticks to tell up from down. `context_mm` gives a larger area of the page
(usually the whole map): the contour lines are read there, and the bands keep the levels
found on the whole map when they are cut to the plate's window.

The ground is not a stair of flat terraces (as until 6 December 2026, `shape = "steps"`) but a surface that
passes through the contour lines: each line stands at the height of the step it marks,
water is flat, and between two lines the ground rises evenly, like a soap film stretched
between them. The bend where the surface crosses a line is then rounded over about
`round_mm`. The top of a hill inside its last contour stays flat at that height, because
the map does not say how much higher it goes. Everything on the ground (paths, trees,
buildings) follows the surface; the bottom of the plate stays flat. The model has many
more triangles, but only where the ground bends (`accuracy_mm`).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | `false` | slopes |
| `step_mm` | `4.8` | height of one contour step on the model (`0.4` until 6 December 2026). The app's page asks for it ("Height between one contour line and the next") once slopes are ticked |
| `max_height_mm` | `60` | the slopes are at most this high in all: where the map has more contour lines than fit (12 at 4.8 mm), every step is lower, so the whole hill is there, and `build_notes.txt` says it. Until 14 December 2026 `max_levels = 12`, a limit from when a step was 0.4 mm: the hill above the twelfth line was cut flat |
| `classes` | `["contour"]` | classes whose lines are contours |
| `min_width_mm` | `0.2` | thinner lines (dashed form lines) are left out (mm on the page) |
| `close_gaps_mm` | `10` | contour lines interrupted by paths or buildings are joined across gaps up to this (mm on the page) |
| `round_mm` | `4.0` | the bend where the surface crosses a contour line is rounded over about this (mm on the model; `0` = not rounded) |
| `bank_mm` | `6.0` | beside water the ground starts at the water's height and reaches its own over this distance, in a curve. `0` = at once: where a contour line runs along a canal it is a cliff, and came out as the teeth of a saw (14 December 2026) |
| `accuracy_mm` | `0.015` | how far the model may be from the surface: its triangles are halved, where the ground bends and only there, until it is this near (smaller = smoother, larger file). No side is made shorter than about 20 times this |
| `context_mm` | `[]` | where the contour lines are read to tell up from down: a rectangle `[x0, y0, x1, y1]` or a polygon in mm on the page, like `--crop`; `[]` = the plate's window |

### `[features]`: what the model contains

| Setting | Default | What it does |
|---|---|---|
| `textures` | `true` | raised patterns on areas; `false` = every area smooth |
| `standard_symbols` | `true` | trees, boulders, fountains and man-made objects drawn as standard tactile symbols (`class.NAME.shape`); `false` = as drawn on the map |
| `north_symbol` | `true` | a raised sign at the top right that shows north (`north_style`) |
| `north_style` | `"rose"` | `"rose"`: the compass rose, a star of 8 points (4 long, 4 short), all at one height, one half of each point hollowed out with a rim round it, as on a tested tactile city model in bronze, with an N on its north tip. `"guide"`: the north symbol of the draft guidebook of the Norwegian Orienteering Federation, a ring open at the top with an upright line inside, on a hollow handle, under an n in Braille; it takes the same height, so the map keeps its size. Asked on the first page. A line, an arrow and a dot and ring (a wrong copy of the guidebook's symbol: the one touched on 5 December 2026) were choices until 16 December 2026 |
| `scale_bar` | `true` | a raised scale bar under the Braille title, with its distance in Braille (see `[scale_bar]`) |
| `rose_mm` | `24` | the star, from the tip of one long point to the other; the guidebook's symbol takes the same height |
| `legend_frames` | `true` | a raised frame around flat samples (paved) on the legend, so they can be found |
| `legend_frame_mm` | `1.2` | how high that frame stands: twice the ridges of the portici, not to be taken for them ("riquadro alto come il portico si può confondere, bordo più alto", 14 December 2026; 0.6 before) |
| `window_edge` | `true` | where the map ends before the plate does (a polygon window, or blank paper round the map: `recognition.blank_outside`), a raised line just outside its edge, so that it can be felt (outside it the plate is flat, like paved ground) |
| `legend_column_line` | `true` | a low line between two columns of the legend |
| `map_edge` | `"margins"` | a raised line (`output.window_edge_mm` wide, `window_edge_height_mm` high) in the margin, where the map meets the margins with the title and the QR code, so that a margin is not taken for a street; `"none"` |

### `[scale_bar]`: the scale bar

Under the Braille title, a raised bar as long as a round distance on the ground (1, 2
or 5 times 1, 10, 100... m: at 1:1000, 50 m is 50 mm), with a tick at each end and ticks
between them (50 m: a tick every 10 m), and the distance in Braille at its right. It sits
where the plate need not grow for it: under the title, beside the top-right north symbol,
where the plate is usually empty; else, if the same bar fits there, on the title's line
after it, or at the bottom left beside the QR code; else under the title, in a taller top margin. It needs the map's scale (read from the page, or `--map-scale`);
`description.txt` says what the bar measures. Switch it off with
`--set features.scale_bar=false` (or untick it in `pick.html`). Sizes in mm on the model.

| Setting | Default | What it does |
|---|---|---|
| `max_length_mm` | `80` | the longest round distance up to this long |
| `height_mm` | `1.0` | how high the bar and its ticks stand above the plate |
| `width_mm` | `1.5` | width of the bar and of the ticks; the long ticks (the ends, and the middle) are 10/3 as long (5 mm), the short ones 3/5 of those. No bar under 10 mm, and no ticks nearer than 6 mm |
| `parts` | `4` | the bar is this many equal parts of a round distance (1, 2, 2.5 or 5 times 1, 10, 100 m): long ticks at the ends and in the middle, short ones between; `0` = the longest round distance with a tick every 1/5 or 1/4 of it |

### `[class.NAME]`: each tactile class

| Setting | What it does |
|---|---|
| `enabled` | `false` = not on the model. A ground class that is off gives its area to `merge_into` (without one, what is painted under it on the map shows instead); an object class that is off is left out |
| `merge_into` | the ground class that takes the area of this class when it is off |
| `domes_mm` | ground: domes like trees on it, one every this many mm in rows shifted by half (the forest: `6`, on the meadow's dots); `0` = none. `dome_size_mm` (2.5) and `dome_height_mm` (1.2) are their width and height |
| `choices` | ground: the textures recommended for it, at the top of its menu on the page "Adjust" ("una selezione delle più interessanti"); all the others of the library are under them ("permetterei di selezionare tutte le possibili texture", 14 December 2026) |
| `pitch_mm` | `feel = "beads"` (hedges): one dome `size_mm` across every this many mm along the line, so that they touch |
| `notches`, `notch_mm` | `feel = "basin"` (fountains): notches cut across the rim, evenly round it, each `notch_mm` wide and 3 layers deep; `0` = a smooth rim |
| `texture_gap_mm` | ground: free space between the edge of the area, or a wall on it, and its pattern: "un minimo di padding tra le strisce e il bordo" (blind readers, 6 December 2026, of the forbidden areas). None where the map cuts the area. The pattern comes first: narrow parts get it at its closest, then half the space, then none, so that no lone cross is left; a tail too narrow for any pattern is smooth and as high as it, the same space away. `0` = the pattern reaches the edge (all but the forbidden areas) |
| `border_mm` | a raised border along the inside of the edge of a textured area, this wide; `0` = none. It stands at half the height of the texture (`generalize.border_height`), so it marks the edge without feeling like a wall, and is in the texture's STL part; the pattern keeps `generalize.border_gap_mm` clear of it, and the legend sample and the description have it too. A piece too narrow for border and pattern is smooth |
| `edge_mm` | ground: its top edge rounded with this radius, all the way down where it is as large as the area is high, and the sides of its pattern go down to the plate; `0` = as the others (`print.edge_layers`). `0.6` on the thickets: soft, like a bush |
| `group` | the heading of the class in the app and the tuner: `"ground"`, `"objects"` or `"lines"` (walls, hedges, stairs, contours and paths); empty = by role. An object that is not a line can have any `shape` |
| `legend_as` | in the tactile legend this class is that other class's entry: the forest is shown by the tree (its domes), "albero e bosco alla fine sono la stessa cosa" (6 December 2026). `""` = an entry of its own |
| `same_as` | "Join to…" in the app: this class is shown as that other class, with its height, texture, STL part and legend entry; for example `class.barrier.same_as = "forbidden"` makes walls part of the forbidden areas. What joins a ground class is taken out of the ground below it. Empty = a layer of its own |
| `feel` | objects: how the class is made and told in the legend and the description: `"steps"` = a few short low ridges side by side, "Righe basse" (stairs); `"basin"` = a ring `size_mm` across with a rim `min_width_mm` wide around a hollow of the class of the rings it shows (fountains, `recognition.fill_rings`), "Anello a tacche con il centro incavato"; `"beads"` = a row of small domes `size_mm` across, one every `pitch_mm` along the line, so that they touch (hedges), "Fila di cupolette"; empty = by its shape |
| `role` | `terrain` (areas that tile the map), `object` (on top) or `ignore` (never shown) |
| `height_mm` | top above the base plate, including the texture on it (see `output.heights_include_texture`); negative = recessed into it, and the texture stands on its floor |
| `texture` | a name from the texture library, `"none"`, or an inline table |
| `shape` | objects: `dot`, `ring`, `cross` or `pentagon` (a filled pentagon, its corners rounded: boulders, "un poligono, intuitivo ed evocativo") draws every instance as that standard symbol of `size_mm`; `as_drawn` keeps the shape on the map |
| `profile` | objects: `"flat"` (straight sides, flat top) or `"dome"` (a rounded bump: trees, so they do not feel like columns; "un punto stondato, che si distingue da un punto non stondato, che è un cilindro", 14 December 2026) |
| `size_mm` | width of the standard symbol. To be known by a finger a ring and a pentagon want about 4 mm, a square 5, a triangle 6.4 (docs/FONTI.md): the page "Adjust" puts at least that when such a shape is chosen, and "Misura" changes it |
| `min_width_mm` | objects: lines and small objects are widened to at least this (see `generalize.widen_objects`) |
| `merge_gaps` | objects: `false` keeps close instances apart (trees) |
| `label` | the Braille label on the legend, short: one per language, `{ it = "prato", en = "open land" }`, or one text for every language |
| `colour` | `[r, g, b]` for previews and the suggested filament colour of the part |

The default classes and how they feel. Heights step by 0.6 mm and include the texture on
top: what can be walked on is low (0.6), what cannot is high (1.2), water is a hollow. The
plate is 1.8 mm, so with the buildings the model is 3.0 mm in all, and 5.4 mm at the top of
the cone of point 1. Patterns, borders and Braille are whole layers (`[print]`).

| Class | Default | Map symbols | On? |
|---|---|---|---|
| paved | flat, smooth | 501 paved area (three colours) | on |
| open land | 0.6 mm with its dots: small domes 1.2 mm at the foot, 0.8 on top, every 2, 0.36 high ("prato un poco più rado", 14 December 2026; every 1.6 before). No raised border: "passando il dito ... inizia a passare l'erba, quindi non c'è bisogno di un cordolo" (blind readers, 6 December 2026); with `border_mm` above 0, a narrow low one along the map's thin black line (`generalize.blend_classes`) | 401, 402, 403, 404, 412, 413 | on |
| canopy | at street level (one walks there), with ridges 0.6 mm wide and 0.6 apart along the edge, one inside the other, 0.6 mm high (`concentric`): a feel rather than a pattern to count, the same whatever the direction of the strip ("le linee sono troppo distanti, ridurrei la distanza a 0.6 e la larghezza della linea a 0.6 e alta 0.6", 6 December 2026; 0.8 every 1.6, 0.48 high, on 5 December). Before 3 December: 0.6 mm and smooth (`height_mm = 0.6`, `texture = "none"`) | 522 canopy (portici, galleries) | on |
| forest | the open-land dots, with domes like trees on them, one every 6 mm in shifted rows (2.5 mm across, 1.2 high: `domes_mm`, `dome_size_mm`, `dome_height_mm`), and, like open land, no raised border (with `border_mm` above 0 on both, meadow and wood together have one frame all round: `generalize.blend_classes`). The dots run on across the line between them. No tree symbol inside it (`generalize.trees_in_forest`). Large dots on 5 December 2026, rings before | 405 (white, and unpainted paper), 406, 408 | on |
| vineyard | as low as open land (one walks along the rows), with soft straight ridges 1.2 mm wide every 3, 0.36 high (`rows`), upright on the map like the lines of the symbol; the real direction of the rows is not in the PDF. Not felt by a blind reader yet (28 December 2026). `enabled = false`: shown as open land | 414 vineyard, on OpenOrienteeringMap maps | on |
| forbidden | 1.2 mm with its pattern: on a base 0.6 high, crossed sharp ridges 0.6 high, one line wide (0.45 mm every 2 on narrow areas, up to 3.2 on wide ones, `crosshatch`, `pitch_wide_mm`), a round node 1 mm across where they cross; 1 mm free between the ridges and the edge (`texture_gap_mm`), where a finger feels the base; no curb ("se c'è una base alta 0.6 ... il cordolo non è necessario", 6 December 2026) | 520 out of bounds | on |
| forbidden plants | 1.2 mm with its pattern: on a base 0.6 high, soft humps 0.6 high (2.2 mm wide every 2.8, up to 3.6 on wide areas, `bumps`), each joined to the next by a thin saddle half as high: "gobbe morbide meglio, però collegale con delle selle sottili, così rimane l'idea di impenetrabilità" (14 December 2026; wide rounded crossed ridges before, `crosshatch_round`). Its edge is rounded down to the street (`edge_mm`: "più tondeggiante ... partire da 0.6 con la texture alta 0.6", 6 December 2026): what grows and cannot be crossed, told from what people built by the edge ("Make obstacles of nature ... different in texture from that of humans", 5 December 2026) | 410 impassable vegetation | on |
| building | 1.2 mm, a groove cut into its top that winds like a labyrinth (`maze`: 0.4 mm wide, every 1.6, 0.36 deep), clear of walls and symbols on it; its top edge rounded (`print.edge_layers`). As high as the obstacles, told apart by the surface. 1.8 mm and smooth until 5 December 2026 | 521 | on |
| water | 0.6 mm below the plate, wavy ridges; none where it is drawn as a line (`generalize.no_texture_on_lines`) | water | on |
| fountain | a little basin: a ring 5 mm across, 1.2 mm high, its rim 1.2 mm wide with 8 notches across it (`notches`, `notch_mm`), around a hollow as deep as the water (`feel = "basin"`). Before 5 December 2026: a smooth ring 6 mm across | small closed rings of water (`recognition.fill_rings`), a small blue × or asterisk (313), the blue square of OpenOrienteeringMap (`recognition.objects_by_shape`); off: a full disc of water | on |
| barrier | 1.2 mm high, at least 1 mm wide, a smooth ridge | walls, fences, black filled walls, the tracks of a railway (`recognition.railway_as_wall`); on OpenOrienteering Mapper maps also the low walls, black lines 0.21 mm wide (the rim of a fountain, 14 December 2026) | on |
| hedge | 1.2 mm high, a row of small domes 1.6 mm across, one every 1.2 mm, that touch (`feel = "beads"`): grainy under the finger, a wall is smooth | 411 uncrossable vegetation: hedges | on |
| stairs | one ridge per step, 0.6 mm high (one walks over them), at least 1 mm wide, each its own (`merge_gaps = false`), stopping at the walls beside them; flat street under the stairway (`recognition.stairs_ground`) | 532 stairway: its thin steps between the two sides, found by `recognition.stairs_*` | on |
| **cliff tags** | off: only the line of the cliff stays, a wall (the tags would feel like stairs). On: ridges as high as walls, with their own legend entry | 201, 202 cliff: the short tags along its lower side, found by `recognition.cliff_tags_*` | **off** |
| tree | 2.5 mm rounded bump (`profile = "dome"`), 1.2 mm high, cut flat on top (`print.cut_domes`); none inside a forest | green dots and green rings | on |
| man-made object | 3.5 mm cross, 1.2 mm high | the black ×, a small black ring (a statue), a high tower | on |
| **bench** | off. On: the cross of a man-made object | on OpenOrienteeringMap the black ×: every bench, picnic table and bin that OpenStreetMap knows, up to 35 on one plate | **off** |
| drawing | 0.6 mm high (swell paper rises by about 0.5), as drawn, lines at least 0.8 mm wide (two nozzles) | the black of a map that is already tactile (`recognition.tactile_drawing`) | only there; height and lines are asked on the first page, under "Mappa già tattile" |
| boulder | 4 mm pentagon, 1.2 mm high (`shape = "pentagon"`; a 3 mm ring before: "l'anello forse è difficile da distinguere") | (no rule matches it yet) | on |
| **footpath** | off. On: a raised line 0.6 mm high, its dashes joined | 505 footpath | **off** |
| **contour** | off. On: low ridges 0.6 mm high | 101 contour | **off** |

Never shown (role `ignore`): thin black outlines of buildings and areas, dotted lines,
small black dots around vegetation, green vegetation lines, the course overprint, north
lines, grey lines, power lines, the railways and tram lines of OpenOrienteeringMap (the build
warns that there is one; on other maps a railway is a wall, `railway_as_wall`), and anything no
rule recognises. To show one of these, give it a role and a height in a copy of the config.

Examples:

```
--set class.canopy.enabled=false                canopy off: shown as paved
--set class.canopy.texture=hatching             canopy with straight ridges instead of ridges along the edge
--set class.footpath.enabled=true               footpaths as raised lines
--set class.tree.shape=ring                     trees as rings
--set class.paved.texture=hatching              streets with a texture, standing on the plate
--set class.forest.texture=dots                 forest with the open-land dots
```

### `[texture.NAME]`: the texture library

| Texture | Kind | Default | Used by |
|---|---|---|---|
| `dots` | dots | small domes (`edge = "dome"`) 1.2 mm at the foot and 0.8 on top, every 2 mm (1.6 until 14 December 2026), 0.36 mm high: small and close, so the area is felt as a surface. "Puntini sferici non cilindrici" (6 December 2026): 0.8 mm dots had nothing left to round with a 0.4 nozzle and came out as cylinders | open land, forest (with domes on them) |
| `hatching` | lines | 0.8 mm ridges every 2 mm at 45°, 0.36 mm high | none (forbidden until 2 December 2026) |
| `rows` | lines | 1.2 mm ridges every 3 mm, upright on the map (90°), 0.36 mm high, rounded | vineyard |
| `crosshatch` | crosshatch | 0.45 mm ridges (one line of a 0.4 nozzle) every 2 mm (up to 3.2 on wide areas, `pitch_wide_mm`), crossed, at 45°, 0.6 mm high (0.36 until 6 December 2026), sharp, with a round node 1 mm across at every crossing (`node_mm`): "per il vietato va bene scendere a 0.45 ... rafforziamo solo dove si incrociano le linee, aggiungendo un nodo" (5 December 2026) | forbidden: crossed ridges also reach into narrow pieces |
| `crosshatch_round` | crosshatch | 1.6 mm ridges every 2.8 mm (up to 4 on wide areas), crossed, at 45°, 0.6 mm high, rounded all over (1.2 every 2.4 until 14 December 2026: "cespugli smussati") | none (a choice for the thickets) |
| `bumps` | dots | soft domes 2.2 mm wide every 2.8 mm (up to 3.6 on wide areas), 0.6 mm high, joined by saddles 0.6 wide and half as high (`saddle_mm`): a net with no way through. Each thicket has rows of its own, along its longest side, placed where they cover it best; a hump the edge cuts to less than half is left out | forbidden plants |
| `maze` | maze | a groove 0.4 mm wide (a groove can be narrower than what stands up), 0.36 mm deep, one line that winds like a labyrinth (a Hilbert curve) with 1.2 mm of top between two turns ("un pattern simile a hilbert curve (un solco)", 5 December 2026) | building |
| `waves` | waves | 0.8 mm wavy ridges every 3 mm, 0.36 mm high | water |
| `concentric` | concentric | 0.6 mm ridges every 1.2 mm along the edge of the area, one inside the other, 0.6 mm high, rounded (6 December 2026; 0.8 every 1.6, 0.48 high, on 5 December; 0.4 every 0.8, 0.3 high and sharp before). One ridge is enough on a strip too narrow for more | canopy |

Until 17 December 2026 the library also had `big_dots` (the forest on 5 December, confused with the meadow's dots),
`rings` (the forest until 4 December), `stripes` (the canopy until 2 December) and `squares`, which no class used:
a settings file that names them still opens, and the class keeps its own texture.

Keys: `kind` (`dots`, `lines`, `waves`, `crosshatch`, `concentric`, `maze`), `pitch_mm` (distance between dots or
ridges), `size_mm` (dot diameter, ridge width; the groove's width for `maze`), `height_mm` (the
groove's depth for `maze`), `angle_deg` (ridge direction, 0 = east-west), `node_mm`
(`crosshatch`: a round node this wide where two ridges cross, so ridges one line wide hold; `0` = none), `saddle_mm`
(`dots`: each dot joined to the next ones by a ridge this wide, half as high; `0` = none), `pitch_wide_mm`, `wide_from_mm`, `wide_to_mm` (the distance on wide areas, below), `edge`: `"round"`, the top edge of each dot
or ridge rounded (a quarter circle as wide as half the dot or ridge, at most its height, in
steps of about one printed layer), `"sharp"`, straight sides, or for dots `"dome"`, each dot a small dome over its
whole height, the outline of a ball through its foot, cut flat on top as wide as the smallest raised part (`[print]`),
so its last layer is no point; the gap between two domes is then at least a groove at their feet and two nozzles at their tops. By default what grows is
round (dots, waves: green, forest, water) and what is built is sharp (hatching,
crossed ridges): sharp edges feel stronger than rounded ones, and readers
differ on which they like (docs/FONTI.md). "Edge of the pattern" in the app's Adjust page. Add your own as `[texture.my_name]` in
a settings file and use it with `texture = "my_name"`.

With `generalize.texture_to_edge` (the default) a pattern goes on up to the edge of its area
(or to the free space of its class, `texture_gap_mm`: the forbidden areas), cut by it, and the
bits narrower than `[print]` allows are left out; otherwise only whole dots
and ridges, `generalize.texture_margin_mm` inside the edge. Their grid is anchored to the map's own origin, so
neighbouring pieces line up, and so do test tiles of the same map (`--region`). Pieces of
ridge too short to feel are dropped. On a recessed area (water) the texture stands on the
floor; where a recessed area is too narrow for it (a canal narrower than the waves' pitch)
it is smooth, as deep as the class, with no bits of pattern.

**Narrow pieces.** A piece of an area can be too narrow for its texture: the grid misses
it, or there is no room for a whole dot, ring or ridge. What happens then is
`generalize.narrow_texture` (below). With the default, the same pattern is first moved
to fit the piece, then made smaller step by step (pitch and size, never below
`narrow_texture_min_scale` and `narrow_texture_min_size_mm`), at the same height, so the
height still tells the class. A piece where even the smallest pattern does not fit stays
smooth, at the full height of its class. If no piece of a class gets a pattern, the whole
class stays at its full height, smooth (with every value of the setting).

The legend, `description.txt` and the tactile check describe the textures as they came
out on the map: a class smooth everywhere has a smooth legend sample, and the description
says how many pieces have a smaller pattern or none, and where (`report.json`,
`textures`). Any texture can go on any ground class: on flat ground (a street, height 0) it stands on the
plate, also with `output.heights_include_texture` (smooth there until 14 December 2026).

**Close on small areas, more open on wide ones** (`pitch_wide_mm`; "troppo fitto per distinguersi, un po'
meno, ma anche in funzione della dimensione della feature: più grande è l'area più è difficile, se l'area
è piccola il bordo frastagliato aiuta, ma se la rete non è fitta scompare", 14 December 2026). Each piece
of an area is measured by the largest circle that fits in it: up to `wide_from_mm` (8) across it has
`pitch_mm`, from `wide_to_mm` (20) on it has `pitch_wide_mm`, in between in proportion. The legend shows
the distance most of the area has, and `build_notes.txt` says the range. `0` = the same everywhere. Not for
ground that blends (meadow and wood have one grid).

Kinds: `dots`, `lines`, `crosshatch` (ridges crossed at right angles),
`waves`, `concentric` (ridges that follow the edge of the area, one inside the other, from just inside the
edge to the middle: they feel the same whatever the direction of the area, and fill narrow strips) and
`maze` (a groove cut into the top of the area, not a raised pattern). Sizes and heights are above 0 and `pitch_mm` is larger than `size_mm`; anything else is an error.
In the app, "Adjust pattern and border" changes a class's pattern number by number: it is saved as
`texture = { kind = …, pitch_mm = …, … }` in that class.

### `[smoothing]`: how outlines are drawn

| Setting | Default | What it does |
|---|---|---|
| `line_join` | `"round"` | corners of redrawn lines (walls, fences): `round`, `mitre` or `bevel` |
| `line_cap` | `"round"` | ends of redrawn lines: `round`, `flat` or `square` |
| `arc_segments` | `4` | segments per quarter circle wherever the tool rounds a shape |
| `curve_step_mm` | `0.035` | chord length when reading curves from the PDF (mm on the PDF page); smaller = smoother and slower |
| `simplify_mm` | `0` | remove outline detail smaller than this; `0` = exact outlines |
| `round_corners_mm` | `0` | round sharp corners of areas and objects with this radius; `0` = as drawn |

**Where the rounding you see comes from**, with the defaults:

1. Walls and other line objects are not copied from the PDF: they are redrawn along their
   centre line, at least `min_width_mm` wide, with round ends and round corners
   (`line_cap`, `line_join`). Use `mitre` and `flat` for sharp corners.
2. Objects closer than `merge_gap_mm` merge (double walls). This fills in the inside
   corners of walls: the biggest visible rounding (`generalize.merge_close_objects`,
   `generalize.merge_gap_mm`).
3. Generalisation widens passages and thin parts with rounded growth (`[generalize]`).
4. Small objects narrower than their `min_width_mm` grow, with rounded corners.

Area outlines are otherwise exact: they follow the PDF to within `curve_step_mm`.
`simplify_mm` and `round_corners_mm` add more smoothing if you want it. Areas keep
tiling the map exactly: what one loses, its neighbour gains.

### `[generalize]`: automatic changes for touch

Run in this order; each can be switched off. The targets come from `[tactile]`.

| Setting | Default | What it does |
|---|---|---|
| `clean_slivers` | `true` | ground strips narrower than `sliver_mm` are drawing artefacts (fills that do not quite meet): given to the area around them |
| `sliver_mm` | `0.4` | |
| `open_passages` | `true` | passages between parts of a raised area (two buildings) narrower than `tactile.min_gap_mm` are widened to it, by trimming the raised area; so are the ways between walls and hedges (`way_through_mm`) |
| `way_through_mm` | `0.25` | where the map leaves at least this much between two walls, in mm on the PDF page, there is a way through (a gate, a stairway, an alley, a footbridge between its parapets): it stays open on the plate, as wide as `tactile.min_gap_mm`, and the walls beside it step aside. The map standards ask for 0.4 mm, but maps go narrower ([why 0.25](FONTI.md)). Walls nearer than this are joined (`merge_close_objects`). Not across ground where nobody walks (buildings, forbidden areas, water). Where there is no room for two ways and the wall between them, the one along a street or a path comes first, then the wider one; the other gets less room, down to 0.7 of the gap, or stays shut. Where one way turns back beside itself (the two flights of a stairway), it gets less room so that a long wall between the two stays, but not for a short one (up to twice the gap). A wall that still has no room goes, and the two flights are one way: rare on real maps, and only at small scales for a long one. A way along a street is street from wall to wall. The same between two hedges, or a hedge and a wall, since 31 December 2026: the row of domes ends where the hedge ends on the map (until then a dome stood on its tip, half of it in the gap, which was up to 1.6 mm narrower than on the map), and steps aside from a way. `0` = off: every gap up to `merge_gap_mm` is closed, as until 27 December 2026 |
| `widen_thin` | `true` | raised parts narrower than `tactile.min_feature_mm` grow into the lower ground around them |
| `merge_close_objects` | `true` | objects of one class closer than `merge_gap_mm` merge into one (double walls, the dashes of a path); not classes with `merge_gaps = false` (trees), and not across a way between two walls (`way_through_mm`) |
| `merge_gap_mm` | `3.0` | |
| `widen_objects` | `true` | lines and small objects are widened to their class `min_width_mm`; `false` = drawn width |
| `border_at_map_edge` | `false` | `true` = an area has its raised border, or the free space round its pattern (`texture_gap_mm`), also where the edge of the map cuts it, which feels like a frame |
| `join_small_mm` | `0` | pieces of soft ground (`join_small_classes`) smaller than a square with this side join the area around them they share most edge with, other ground first; `3` on the simple plate, and a handle in "Adjust"; `0` = off ([what the guides say](FONTI.md)) |
| `join_small_classes` | `["open_land", "forest", "canopy", "vineyard"]` | soft ground. Buildings, obstacles and water are never joined: a small obstacle is still one |
| `object_clear_mm` | `1.0` | no texture this near to a point symbol (a tree), nor inside a ring (a fountain): a point is lost among dots and ridges |
| `blend_classes` | `["open_land", "forest", "vineyard"]` | ground of these classes blends where it meets: no raised border between them, only their patterns change (meadow and wood, "l'ideale è che prato e bosco siano blended tra loro, non che ci sia un bordo che li divide", 5 December 2026). Where they have a border (`border_mm` above 0; none by default since 6 December 2026), it stays where they meet anything else: with the same border on both, meadow and wood together have one frame all round, closed ("devono avere una cornice comune senno si crea confusione se c'è un bordo aperto"). `[]` = borders everywhere |
| `no_texture_on_lines` | `["water", "forbidden"]` | ground of these classes drawn on the map as a line, not an area, gets no texture, at the full height of its class: a stream drawn with the thinnest line says it is there, not how wide it is ("non rappresenta la dimensione del ruscello ma semplicemente lo indica"), and is smooth and as deep as the water; a wall joined to the obstacles (`class.barrier.same_as = "forbidden"`, the simple plate) is thin, so smooth and full ("il muro, siccome è sottile lo farei pieno e liscio"), 5 December 2026. Drawn as an area (a lake, an obstacle), it has its pattern. `[]` = like the rest |
| `min_area_mm2` | `0.4` | pieces smaller than this are dropped (too small to feel or print) |
| `narrow_texture` | `"smaller"` | a piece of a textured area too narrow for its texture: `"smaller"` = the pattern moved or made smaller to fit, and smooth at the full height of its class if even that does not fit; `"full_height"` = smooth, at the full height of its class (`"lowered"`, smooth at the height of the area under the texture, until 17 December 2026: it could feel like a lower class) |
| `narrow_texture_min_scale` | `0.6` | the smallest pattern, as a share of its pitch and size (forest rings: 1.44 mm every 2.4 mm) |
| `min_texture_elements` | `3` | a piece that would get fewer dots or lines than this gets a smaller pattern, or is smooth: one or two lines feel like a sign of their own. `1` = any |
| `join_gap_mm` | `1.0` | ground layers joined with `class.NAME.same_as` also take the lower cracks between them, up to this wide |
| `border_gap_mm` | `0` | space between a raised border (`class.NAME.border_mm`) and the pattern inside it: none, the pattern reaches the border |
| `texture_margin_mm` | `0` | a pattern keeps this clear of the edge of its area |
| `texture_to_edge` | `true` | the pattern goes on up to the edge of its area, with or without a raised border (up to the free space where `class.NAME.texture_gap_mm` leaves one): the dots and ridges the edge cuts are cut, and the bits narrower than two nozzles (`[print]`) are left out. Meadow and forest share one grid: the dots run on across the line between them. `false` = only whole dots and ridges, inside the area |
| `cut_dot_share` | `0` | a dot the edge cuts to less than this share of itself is left out (`0.4`: no thin cut bits); `0` = every bit wide enough to print |
| `trees_in_forest` | `false` | no tree symbol inside a forest with domes like trees (`class.forest.domes_mm`): it would feel like one of them |
| `border_height` | `0.5` | a raised border stands this share of its texture's height (`1` = as high as the texture). Low, so the edge of a green area is found without feeling like an obstacle (3 December 2026) |
| `narrow_texture_min_size_mm` | `0.8` | dots, rings and ridges of a smaller pattern, and the gaps between them, stay at least this wide, so they can be printed |
| `fill_narrow_parts` | `true` | a part of a patterned piece narrower than the pattern's pitch (a tail, a strip along a wall, a corner) has room for no dot or ridge: it is smooth at the height the narrow pieces get (`narrow_texture`). `false` = it stays at the floor of the pattern, lower than the class, and feels like a hole (before 2 December 2026) |

Whether smaller patterns are still told apart from open-land dots and from Braille has
to be checked by touch (tester list T7 and T8 of the 27 November evaluation).

### `[tactile]`: the tactile check

| Setting | Default | What it checks |
|---|---|---|
| `min_feature_mm` | `1.0` | raised parts narrower than this are hard to feel and to print |
| `min_gap_mm` | `3.0` | raised parts closer than this feel like one |
| `min_height_step_mm` | `0.5` | neighbouring areas whose heights differ less, with the same texture, feel the same |
| `min_symbol_area_mm2` | `9.0` | isolated areas smaller than this are hard to identify |

Starting values from common tactile-graphics practice: confirm them with the people who
read the maps, using test tiles.

The check also reports **narrow passages**: lower ground narrower than `min_gap_mm`
between raised parts of different classes (a wall next to a strip of grass), at least
`min_height_step_mm` below them. A finger cannot follow such a passage. Same-class gaps
are counted as narrow gaps, not here.

It compares textures as they came out on the map, not as set: two neighbouring classes
whose textures are both missing feel the same. It also counts the pieces of textured
areas that came out smooth (`smooth_textures` in `report.json`): they stand at the full
height of their class.

### `[recognition]`: other exports of a map

The `[[symbol]]` rules match the exact colours and sizes of the map they were made on
(maps of another program have rules of their own: `maker`, in "`[[symbol]]` rules" below).
The same map exported by another program, or printed at another scale, has slightly other
colours and proportionally thicker or thinner lines. These settings let the rules still
work. Every symbol they affect is marked in `symbols.csv` and `build_notes.txt`, and the
build prints a warning, so check those rows.

| Setting | Default | What it does |
|---|---|---|
| `tactile_drawing` | `false` | `true`: the map is already tactile, drawn for swell paper ("Mappa già tattile" in the app). Its black rises as it is drawn, 0.6 mm (`class.drawing`), at the size of the sheet; the colours stay flat. No symbol is recognised, nothing is simplified and there is no legend plate. The build compares what rises with the black of the PDF and warns where some is missing (text written with a font, an image). None of the settings below counts then |
| `size_scale` | `"auto"` | sizes in the rules (line widths, extents, dot screens) are multiplied by this: `"auto"`, or a number above 0 (1 = as in the rules, 1.2 = a fifth larger). `"auto"` measures it on the dot screens of the map (402...): their dots and spacing must both differ by the same factor; within 10 % of 1 it stays 1. White or pale green dots at least 1.6 times as large as usual say that the sheet is printed enlarged (a 1:4000 map at 1:2000: twice). On an enlarged map the sizes in page mm of `path_dash_mm`, `dashed_gap_mm`, `symbol_disc_mm`, `fill_rings_max_mm` and of the stairways go with it |
| `colour_match_de` | `10.0` | a colour that no rule matches takes the nearest rule colour, if within this perceptual distance (CIE delta E; 2 is just visible). `0` = off |
| `colour_margin_de` | `3.0` | ...but only if every other rule colour that means something else is at least this much farther; otherwise the symbol stays unrecognised (two rule greys can be close). Close colours of the same class (two shades of paved) do not block the guess |
| `railway_as_wall` | `true` | a black line with white dashes along its middle is a railway (ISOM and ISSprOM 509), whatever its width: it is felt as a wall, since nobody walks across it. `false` = not on the plate. Either way `description.txt` says where it is, and the build tells whoever prints the plate. With a `role` and a height of its own (`[class.railway]`) it is felt as that. Not on OpenOrienteeringMap maps: a tram has the same sign there, and as a wall it would close its street |
| `blank_outside` | `true` | the blank paper round the map is not forest, though it is as white: the map ends where its drawing ends, with a raised line along the edge (`features.window_edge`) and a flat plate beyond it. What stands alone on the paper (a title, a table, a logo) is left out; what touches the map stays. White inside the map is forest as before. `description.txt` says that the map ends before the plate, and `build_notes.txt` how much of the window was paper. `false`, or no line at the edge = that white becomes forest too. Not on the sheets of OpenOrienteeringMap, which the map fills |
| `blank_width_mm` | `8.0` | how the paper is told from the white of the map: it is the white that a ball this wide (mm on the PDF page) reaches, rolling in from outside the sheet without touching anything drawn. Smaller, and it gets into the map between two lines; larger, and it stops farther from the edge |
| `lone_dash_class` | `"footpath"` | a cross (a class with `shape = "cross"`) is two short strokes crossing in an X. A stroke its rule matched that no other stroke crosses is a dash of a dashed line (a small path, a fence tick), and gets this class instead; maps with other line widths fool rules that go by width alone |
| `objects_by_shape` | `true` | a black X (two short lines, up to 2.6 mm on the PDF page, that cross at their middles), a small black ring (0.6 to 1.3 mm) and a ring up to 3 mm with a black dot in its middle are objects (class `man_made_object`: a bench, a statue, a high tower), whatever the width of their lines. Every map program draws them its own way, and the rules knew one width: on other maps benches were lost, or became walls (31 December 2026). Thin rings, the outlines of round buildings, stay as they were. In blue, an asterisk (ISSprOM 2019-2, 313, "prominent water feature"), an X (the same on older maps) and the square of a fountain on OpenOrienteeringMap (up to 3.5 mm) are fountains, like the rings of `fill_rings`: as drawn, they were a ragged hollow and a moat. `false` = only the `[[symbol]]` rules |
| `known` | `[]` | kinds of symbols of one map told by hand, tried before the rules: `{ kind = "fill", rgb = "#ffdb00", class = "open_land" }`; a stroke also has `width_mm`, dots `dot_mm` and `pitch_mm`. Page 2 of the app asks about the symbols no rule recognises, with a picture of each, and writes this; each map remembers its own. The class `not_shown` leaves a symbol out |
| `symbol_disc_mm` | `2.0` | a small disc of ground up to this wide (mm on the PDF page) whose middle is the middle of a tree or of another point symbol is part of the symbol, not ground: map programs draw a tree as a green ring on a white disc, and taken as white forest it put a smooth step under the tree's dome; `0` = as drawn |
| `fill_rings` | `["water"]` | ground classes whose small closed rings (circles or squares drawn with a line) are point symbols: fountains and wells. They are shown as the class `fountain` (`feel = "basin"`: a raised ring around a hollow of the ring's own class, water: a little basin, found by its raised rim, [why](FONTI.md); a ring larger than its `size_mm` keeps its size; with another `shape` and `feel = ""` that symbol stands on the ground around, with no water; water that is only in fountains has no line of its own in the legend and the description), or with the fountain switched off as a full disc of their class (as before 5 December 2026; until 17 December 2026 also `fill_rings_symbol = ""`), and the ground around and the standard symbols of trees and other point objects stay out of them; a wall that crosses one on the map still does. `[]` = as drawn: a moat around whatever lies under the ring |
| `outline_width_mm` | `"auto"` | black lines up to this wide, in mm on the PDF page, are outlines of areas and edges of paths, not walls. `"auto"` measures the lines around the buildings (on the whole page if the window has few): on every map tried they have one width. `0` = off: only the rules decide. A black line of 0.18 mm with water along one side is the bank of a river or a lake (301), never a wall |
| `outline_margin` | `1.06` | ...times this |
| `path_dash_width` | `1.2` | a short line up to this many times as wide as the outlines, with paved ground beside it, is a dash of a path's edge; `0` = off |
| `path_dash_mm` | `4.0` | ...at most this long, in mm on the PDF page |
| `dashed_gap_mm` | `1.2` | short black lines of one width, at least three in a row, each going on where the one before it stopped after a gap of up to this (mm on the PDF page), are a dashed path (`lone_dash_class`) and not walls. Two are enough if they are as the standards draw the shortest path (equally long, a quarter of a dash apart; half a dash at each end counts), and so is a line that the PDF itself holds in pieces: some programs write a whole dashed path so (all this since 27 December 2026; until then a path with its dashes in pairs, or of only two, became a row of small walls). A dash bent around a corner belongs to a ruin and stays; so do lines as wide as a wall (0.38 mm and more: its pieces between the gates) and lines with a black dot on them (a low wall in pieces). `0` = off |
| `max_unknown_share` | `0.1` | where more of the window than this is painted with colours the rules do not know, a plate would be wrong (a river shown as green): the app does not give it and asks what the symbols are; a build from the terminal warns. `1` = never refuse. Measured on nine maps: at most 0.09 where the colours are known, 0.58 and more on most of one whose colours are not |
| `fill_rings_max_mm` | `2.0` | the largest such ring, in mm on the PDF page; a larger one stays as drawn |
| `stairs_min_steps` | `3` | the steps of a stairway (class `stairs`): short black lines side by side, parallel, equally long and wide, ends in line, evenly spaced, each touching a side of the stairway (a thin line or a wall) at both ends; at least this many. Measured on nine maps: 122 stairways; the few others found lie outside the map (legend, control descriptions). Three steps since 14 December 2026 (four before): 100 more stairways on the maps tried, all real ones. Two steps are enough on the street between two sides where a wall, at the top or the foot, is the third ("qui ci sono due scale non riconosciute", 14 December 2026). Lines the map hides under another colour do not count |
| `stairs_max_step_mm` | `3.0` | ...each step at most this long, in mm on the PDF page |
| `stairs_max_gap_mm` | `1.2` | ...at most this far from the next one, in mm on the PDF page |
| `stairs_bent` | `true` | ...also steps drawn as bent lines, or as lines of different lengths, one beside the other: round a church or a monument, or fanning out at a corner ("sono scomparse anche le scale", 14 December 2026). At least `stairs_min_steps` thin black lines, evenly spaced, at most 0.7 mm apart on the page, with only street or portici between them; not the lanes of a road. On the plate two steps are never nearer than `class.stairs.min_width_mm` and two nozzles: where the map has more, only as many as have room |
| `stairs_ground` | `"paved"` | the ground under a stairway, from its first step to its last: flat street, so the low steps do not sink into the white of the stairway (forest) or into green. `""` = as drawn |
| `stairs_from` | `["outline"]` | ...lines the rules took as one of these classes: thin lines. With `"barrier"` the tags of cliffs (short lines along a wall) would be taken too |
| `cliff_tags_min` | `3` | the tags of a cliff (class `cliff_tags`, off: the line of the cliff stays alone): short black lines side by side, parallel (around a bend they may fan out), equally long and wide, ends in line, most of them touching another line (the cliff) at one end only; at least this many. Steps between two walls touch a line at both ends, ticks across a wall and dashes of a path at neither: they stay walls, and so do single ticks. Measured on nine maps: 328 tags in 25 places, seen one by one; none on the Navile; not cliffs: the ticks of a scale bar in a map's margin, and three hidden lines off a map. Missed: one row of four tags |
| `cliff_tags_max_mm` | `2.0` | ...each at most this long, in mm on the PDF page (0.65 to 1.15 on the maps) |
| `cliff_tags_max_gap_mm` | `2.0` | ...at most this far from the next one, in mm on the PDF page |
| `cliff_tags_from` | `["barrier"]` | ...lines still taken as one of these classes once the outlines are found: the tags that would be walls (thin ones are outlines already) |

### `[validate]`: warnings from the comparison with the PDF

After a build, the class map is compared with the PDF as rendered (`validation_errors.png`).
A low result means something is wrong with the input, not with the map.

| Setting | Default | What it does |
|---|---|---|
| `min_agreement` | `0.99` | warn when the model agrees with the PDF on less of the checked area |
| `min_checked_share` | `0.3` | warn when less of the window could be checked (colours the rules do not know, a scan) |

### `[output]`: size and layout

| Setting | Default | What it does |
|---|---|---|
| `width_mm` | `"auto"` | printed width of the map in mm; `"auto"` = the suggested size (`[size]`); `--width` and `--scale` override it |
| `base_mm` | `1.8` | base plate thickness; recesses always leave 0.4 mm of plate (1.8 + buildings 1.8 = 3.6 mm) |
| `heights_include_texture` | `true` | a class height is the top of its texture: open land at 0.6 mm is a surface at 0.1 mm with 0.5 mm dots on it; `false`: the texture stands on the area (`config/isom_detailed.toml` uses `false`: its levels are those of the areas) |
| `language` | `"it"` | language of the Braille, the legend, `description.txt`, `build_notes.txt`, `legend.txt`, the pages and the messages: `"it"` (Italian) or `"en"` (English); `--lang` on the command line. Texts are in `src/pdf_map_to_stl/locales/` |
| `top_skin_mm` | `0.6` | per-layer parts: each area owns this much of the plate under it |
| `north_height_mm` | `1.0` | height of the north symbols |
| `window_edge_mm`, `window_edge_height_mm` | `1.5`, `1.2` | width and height of the raised line along the map's edge: round a polygon window, along the blank paper round the map, and where the map meets the margins or the box (`features.map_edge`). As high as the walls, twice the ridges of the portici (0.6 until 14 December 2026) |
| `orientation_corner_mm` | `0` | cut off the top-right corner of the plate by this much |
| `title` | `"auto"` | Braille title at the top left: `"auto"` = the file name, `""` = none |
| `title_skip` | `["orienteering", "map", ...]` | with `title = "auto"`, these words of the file name are left out, and numbers of four digits or more (years), and a coordinate at its end (`app.centre_from_name`): `orienteering-map-sample-Navile.pdf` and `Navile 1-5000 44.53571, 11.34964.pdf` become "Navile". `[]` = leave every word |
| `title_scale` | `true` | the scale after the title ("navile 1:1000"); `false` (the simple plate) = only the name |
| `map_scale` | `0` | scale of the printed map (or `--map-scale`); 0 = unknown |
| `read_map_scale` | `true` | when the scale is unknown, read it from the page ("1:5000") |
| `scale_from_name` | `true` | ...but first from the file name: `1-4000` is 1:4000 (a colon cannot be in a Windows file name), as in `Santa Viola 1-4000 44.504955, 11.298010.pdf`. The title and the list of maps leave it out. `false` = only `map_scale` and the page |
| `legend_max_height_mm` | `200` | the legend plate wraps into columns above this height, and above the printer's bed less its margins (`size.bed_mm`, `pieces.margin_mm`: 170 on an A1 mini), so it is not cut in pieces (with `pieces.enabled = false`, only this height) |
| `legend_min_area_mm2` | `9` | a ground class is in the legend only if a piece of it this large (3 x 3 mm) is on the plate: nothing in the legend that the reader cannot find |
| `max_triangles` | `1000000` | the plate's STL has at most this many triangles, so the slicer opens it easily (5 December 2026). Above, the program tries coarser definitions, one after the other: the rounded edges of the patterns in steps of 0.2 mm (two for a 0.4 mm dot: what 0.2 mm layers print anyway) instead of 0.08; then the outlines of dots and ridges drawn with fewer corners (moving by at most 0.03 mm, then 0.06); then the smooth relief in larger triangles; then one step. With smooth slopes, a definition that has too many triangles already on a flat plate is skipped without bending it on the slopes (bending only adds triangles; on the whole Giardini Margherita it needed more memory than the computer had, 6 December 2026). `report.json` (`stl.definition`) says which one the plate got. `0` = no limit |
| `split_over_max` | `true` | if even the coarsest definition has more triangles, the plate is cut in as many files as it takes ("non in due ma in n tavole se necessario", 14 December 2026; two before): the one with most is halved across its longer side until all are within `max_triangles`, none under 20 mm. `model_1.stl`, `model_2.stl`, ... (from the left, and from the bottom up), each closed; `build_notes.txt` says so and why. Opened together they make the whole plate; they are not tiles to print on their own. `false` = one file anyway. A plate larger than the printer's bed comes out in pieces instead (`[pieces]`), each within `max_triangles` |

Fixed layout, not settings: 5 mm margins, north symbols 7 × 20 mm, legend samples
16 × 10 mm, legend frames 0.8 mm wide and 0.6 mm high.

Fixed, not settings, because they are far below what a printer or a finger resolves:
before an STL is written, edges shorter than 0.0001 mm are collapsed, and where two
volumes touch along an edge (two areas meeting at one corner), or have corners closer
than 0.00001 mm, they are moved up to 0.002 mm apart. So the file is closed (watertight)
for every program that reads it, also for slicers that weld corners closer than that.
`report.json` gives `open_edges` (0 = closed, counted with that welding) for the model,
the legend and every file in `parts/` and `legend_parts/`, and `separated_vertices` for
the model and the legend; the build warns about any file that is not closed.

Fixed, not settings, for the same reason: on a piece too narrow for its texture
(`generalize.narrow_texture`), the pattern is tried in 4 × 4 positions per pitch (4 for
ridges) and 0.2 smaller at each step.

### `[braille]`: Braille size

`dot_diameter_mm` 1.5, `dot_height_mm` 0.6, `dot_spacing_mm` 2.5, `cell_spacing_mm` 6,
`line_spacing_mm` 10. Uncontracted Braille, never scaled with the
map, in the Braille code of the language (`output.language`): Italian Braille has its
own cells for à è é ì ò ù and its question mark (dots 2-6). Dots are rounded domes, so
the printed dot has no sharp tip (cut cones until 17 December 2026, `dot_shape = "cone"`).

### `[print]`: the printer the plate is made for

Every size and height follows the nozzle and the layer height ("questo dovrebbe essere
parametrico", 5 December 2026). What does not fit is widened or rounded when the settings are
read, and `build_notes.txt` says what. In the app: "Nozzle" and "Layer".

| Setting | Default | What it does |
|---|---|---|
| `nozzle_mm` | `0.4` | the printer's nozzle |
| `layer_mm` | `0.12` | the layer height: thin layers make round tops smooth |
| `min_raised_nozzles` | `2` | dots, borders, nodes and the gaps around them are at least this many nozzles wide (0.8 mm) |
| `min_ridge_nozzles` | `1.125` | ridges (lines, crossed, wavy, concentric) and the gaps between them at least this many: one line as the slicer lays it, 0.45 mm with a 0.4 nozzle ("per il vietato va bene scendere a 0.45, la larghezza di una traccia di default per lo 0.4", 5 December 2026) |
| `min_groove_nozzles` | `1` | a groove cut into a surface (the buildings' maze) at least this many (0.4 mm) |
| `whole_layers` | `true` | every height is a whole number of layers (patterns 0.36 mm, a low border 0.24) |
| `cut_domes` | `true` | every dome (Braille, trees, the forest's) is cut flat where it is as wide as the smallest raised part: its last layer would otherwise be a point, "la cosa peggiore" under a finger that slides. Braille dots are then about 0.48 mm high |
| `edge_layers` | `2` | the top edge of buildings, walls, obstacles and of the signs in the margins rounded by this many layers (0.24 mm); a line keeps a flat top a nozzle wide; `0` = sharp |
| `min_floor_mm` | `0.4` | a recess (the water) is never cut deeper than the plate less this: the plate stays whole under it |

### `[letters]`: raised letters

Most blind people do not read Braille: about 80 % in Italy, say the Italian guidelines (LVE,
p. 81; docs/FONTI.md). The plates can be written in raised capitals too, or only in them.
The capitals are strokes drawn after the LVE guidelines (p. 88): Verdana-like, 10 mm high,
B with two bowls that part at once, E and F with a short middle bar, the leg of R where its
bowl ends, M and W reaching half the height, more room between an I and a stem. An accented
letter is written with an apostrophe (CITTA'). Never scaled with the map.

| Setting | Default | What it does |
|---|---|---|
| `show` | `"both"` | what the plates are written in: `"braille"`, Braille only (the starting value until 8 December 2026); `"both"`, Braille and raised letters; `"letters"`, raised letters only. "Writing" on the first page of the app |
| `height_mm` | `10` | of a capital, with no serifs: an I is one stroke (blind readers did not like the bars on the I of Verdana, `style = "lve"` until 17 December 2026). The sources do not agree: 10 mm (LVE, maps), at least 15 (ISO 24508), 16 to 51 on signs (ADA, USA) |
| `stroke_mm` | `1.2` | width of the strokes; at most a quarter of the height |
| `relief_mm` | `1.2` | how high they stand: a multiple of 0.6, and above the 0.8 mm of the American signs |
| `gap_mm` | `3.5` | between two letters ("si sono troppo attaccate", blind readers, 6 December 2026; the American signs ask at least 3.2). Two words are this plus 4.5 mm apart, an I and a stem (EDIFICI) this plus 1.5; a line is 1.4 times `height_mm` from the next |
| `scale` | `true` | `"both"`: the scale in letters too ("la scala scrivila anche in nero", 14 December 2026): the `1:1000` in Braille and then in smaller letters, on a row of its own between the name and the scale bar, and the distance of the bar after its Braille, where it fits. `false`: the scale only in Braille, after the name |
| `legend_max_width_mm` | `170` | the legend's title in letters wraps at this width (a 180 mm printer bed). With `"both"`, in the legend each name in letters and in Braille, one above the other, beside a sample as tall as both, so the sample touches both ("il simbolo è attaccato al braille, ma distante dalla scritta in nero", blind readers, 6 December 2026; the letters at the right of the Braille were `legend_layout = "beside"` until 17 December 2026) |
| `legend_first` | `"letters"` | `"both"`: which writing is above in the legend, for its title and every name, `"letters"` or `"braille"`; the other is under it ("la prima riga in nero, la seconda braille", blind readers, 6 December 2026; Braille above until 0.8.6). The American signs have the Braille under the letters too. On the plate nothing changes: the title in letters stays at the right of its Braille |
| `legend_height_mm` | `7` | the capitals of the legend, smaller than on the plate ("ridurre un po' l'altezza del font nero"); strokes and line spacing in proportion, the strokes at least two nozzles. At 10 mm a legend in letters is wider than a 180 mm bed |
| `edge_layers` | `1` | the top edge of each letter rounded by this many printed layers ("smussare leggermente i bordi del font (un layer sarebbe abbastanza)"); not the whole stroke, so an N stays an N. `0` = sharp |

What is written in letters:

| | Braille | Both | Letters |
|---|---|---|---|
| title (name of the map) | Braille | Braille, and the name in letters at its right (under it if it does not fit) | letters, with the scale |
| legend | Braille | letters, and the Braille under them (`legend_first`) | letters |
| the scale bar's distance | Braille | Braille, and the letters after it where they fit | letters |

With both, the short labels stay in Braille: there is room for one writing. A 10 mm line takes
3.5 mm more of the top margin than one of Braille: on a plate of fixed size the map is that much
shorter (9 mm on the detailed plate, whose Braille title with the scale leaves no room beside it).
The letters can be printed in another colour from the plate, like the QR code, for readers
with some sight.

### `[[symbol]]` rules

Which PDF paint operation becomes which class. These belong in the config file, not in
settings files: copy `config/default.toml` and edit the rules for a map with other
colours (see the README, step 3). Two decisions in the rules are worth knowing:

- paper with nothing printed on it counts as **forest** (white is forest in ISOM);
- the first rule that matches wins, so the order of the black rules matters
  (crosses, then footpath dashes, dotted lines, walls, outlines);
- some maps draw the north lines in the same blue as water. A rule with
  `vertical = true` matches only lines that are straight and within 3 degrees of the
  page's vertical (maps are printed with north up), so the default rules tell a north
  line (long, thin, straight, upright) from a stream or a canal;
- white shapes painted after the whole map, when a course overprint is drawn on top
  of it, are halos of the overprint (around control numbers), not white forest.

**Maps from other programs.** Each program that draws orienteering maps writes its colours
its own way: the same building is grey `#8a8c8e` in a map exported by OCAD and `#666666` in
one exported by OpenOrienteering Mapper. A rule with `maker = "OpenOrienteering Mapper"` is
used only on PDFs made by that program: its name is in the PDF's Creator or Producer (case
ignored). On every other PDF the rule does not exist, not even as a nearest colour, so it
cannot change those maps. `build_notes.txt` says when such rules were used, and `report.json`
has the PDF's maker (`recognition.maker`).

The rules for OpenOrienteering Mapper (its ISSprOM 2019 symbol set: sprint and town maps)
come first in `config/default.toml` (6 December 2026). They were learnt on three town maps of
Bologna; rules whose `isom` starts with `?` are guesses to check on other Mapper maps. The
rules with `maker = "OpenOrienteeringMap"` are for the website of that name (maps drawn from
OpenStreetMap), another program: their colours are those of its public style files.

To teach the program another program's colours: open one of its maps in the app, tell page 2
what each unknown colour is, then copy the answers (`[recognition] known` in the map's
settings) into `[[symbol]]` rules with that program's `maker`. What these rules cannot do yet,
and what to work on next: [ARCHITECTURE.md](ARCHITECTURE.md), "Maps from other programs".

| Key | Default | What it does |
|---|---|---|
| `class` | (needed) | the class the symbol becomes |
| `isom` | `"?"` | which map symbol the rule stands for (`?` = to be checked); shown in `symbols.csv` |
| `kind` | `"any"` | `"fill"`, `"stroke"`, `"dots"` (a dot screen), `"pattern"` (an area the PDF fills with a repeated tile; the colour is that of its lines or dots, `min_width_mm` tells lines from dots), `"x"` (two short lines crossing in an X, found by `recognition.objects_by_shape`: without such a rule it is a man-made object) or `"any"` (all but patterns) |
| `rgb` | (needed) | the colour, `[r, g, b]` |
| `rgb_tol` | `3` | how far each of r, g and b may be from `rgb` |
| `min_width_mm`, `max_width_mm` | none | strokes only this wide (mm on the PDF page, times `recognition.size_scale`) |
| `min_extent_mm`, `max_extent_mm` | none | only paths whose bounding box is this large |
| `dot_mm`, `pitch_mm` | none | dot screens with dots this large and this far apart (within 15 %) |
| `vertical` | `false` | only straight lines within 3 degrees of the page's vertical (north lines) |
| `dashed` | none | strokes: `true` only those the PDF draws in dashes, `false` only whole ones |
| `marks_mm` | none | strokes: only lines with marks this wide on them (within 15 %): short strokes of the same colour, painted just before the line. A power line on OpenOrienteeringMap is as wide as a wall, and has its masts |
| `maker` | `""` | only on PDFs made by this program (Creator or Producer); `""` = every PDF |

A misspelt key is an error, as in every other section.

