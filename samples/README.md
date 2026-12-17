# Sample maps

Three orienteering maps of Bologna from **Night-BO**, the night orienteering series of
Bologna, with their course, as Night-BO publishes them for everyone at
https://nightbo.blogspot.com/. They are here to try the program.
They are not under the program's licence: they belong to who made them.

Each file name ends with what a reader needs to start (`geo.name_parts`):

- the scale of the printed map: `1-4000` is 1:4000, since a colon cannot be in a Windows
  file name (`output.scale_from_name`);
- the coordinate of the middle of the map, as a web map copies it: the app fills in
  "Middle of the map" with it (`app.centre_from_name`), so a person who does not see the
  map only types where they are.

Name your own maps the same way to send them with their scale and coordinate. The title on
the plate and the list of maps leave both out ("Navile").

| File | Printed at | Notes |
|---|---|---|
| `Navile 1-5000 44.53571, 11.34964.pdf` | 1:5000 | sprint map (ISSprOM) exported from OCAD, included with the permission of the club that made it. The symbol rules in `config/default.toml` are calibrated on it, and the tests run on it, on a 50 x 37 mm window of the page (`tests/sample_map.py`). Its middle was measured against the buildings of OpenStreetMap: about 19 m off; its north is 2 degrees east of true north (`position.north_deg`) |
| `Santa Viola 1-4000 44.504955, 11.298010.pdf` | 1:4000 | its middle given by the user (5 December 2026); its north not measured |
| `Casteldebole 1-4000 44.502564, 11.282761.pdf` | 1:4000 | its middle given by the user (17 December 2026); its north not measured. Its page does not write the scale in letters the program can read: the name gives it |

Try the Navile on the tests' window. The print size is suggested from the map's details
(1:900, or `--scale 1000` to fit a 256 mm bed):

```
pdf-map-to-stl build "samples\Navile 1-5000 44.53571, 11.34964.pdf" --crop 70,190,120.058,226.926
```

or choose another part with `pdf-map-to-stl pick "samples\Navile 1-5000 44.53571, 11.34964.pdf"`.
