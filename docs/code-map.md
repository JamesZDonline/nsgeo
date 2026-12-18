# Code map

Where a feature lives, for a person new to the code. Paths are under
`packages/nsgeo-qgis/nsgeo_qgis/` unless they start with `packages/`.

"The big pieces" covers the whole code. The sections after it have one
line per module, saying what it holds and when you would open it. They
grow one area at a time, as the readability run (`docs/readability/plan.md`)
finishes splitting each big file. So far they cover the plugin's area.

## The big pieces

Two packages. Survey data comes in through the core, lives in the session
while a site is open, and goes out to the panels and the map.

- **The core, `packages/nsgeo-core/src/nsgeo/`.** Python and numpy, no
  QGIS. Reads the radar and magnetometer files (`io/`, `mag/`), holds the
  survey model and coordinate frames (`model/`, `geometry/`), runs the
  processing steps (`processing/`), builds time and depth slices
  (`slices/`), measures destagger (`destagger/`) and maps amplitudes to
  colours (`render.py`). `project.py` reads and writes the site file,
  `survey.nsgeo.json`, which is the source of truth. The core's README
  lists the names the plugin may use, and a test enforces that.
- **The open site, `session.py`.** `SiteSession` is the one place survey
  state lives. Every panel reads from it and follows its signals. Panels
  never talk to each other directly.
- **The site's GeoPackage, `layers.py`.** `SiteLayers` keeps the map
  layers that are rebuilt from the site file (grids, lines, marks and
  others). It also keeps the picks, which you make by hand and which are
  stored only there.
- **The panels, `ui/`, one dock each.**
  - Survey: `survey_dock.py`.
  - Profile: `profile_dock.py`, which draws through `profile_view.py`.
  - Processing: `processing_dock.py`.
  - Map: `map_dock.py`, with its Slices page `slices_dock.py` and its Mag
    page `mag_dock.py`.
  - Surfaces: `surfaces_dock.py`.

  Each panel is a view of the session.
- **Work off the GUI thread.** `loader.py` loads a line's samples.
  `slices_engine.py` (one grid) and `site_engine.py` (the whole site) turn
  lines into slices. `refine.py` and `fill_jobs.py` run the slow fills on
  a worker thread, and `mag_engine.py` makes the mag maps. None of them
  owns a widget.
- **On the map.**
  - `map_link.py` links the map and the profile: the hover point and the
    line selection.
  - `slice_layer.py` is the slice, or the mag map, as a raster layer.
  - `cut_sections.py` is a cut's vertical section.
  - `surfaces.py` builds surfaces, and `scene3d.py` is the 3-D view.
- **The wiring, `plugin.py` and `plugin_parts/`.** These build everything
  above and connect each button and panel request to the code that
  handles it.

## The plugin: the toolbar, and what each button starts

Start in `plugin.py`'s `initGui`. It builds every panel and part, and
connects each button and panel request to the part that handles it.
`unload` takes them down again in order.

- `plugin.py`: `NsgeoPlugin`, QGIS's entry points (`initGui`, `unload`),
  the toolbar and which actions are enabled, the Pick / Velocity / Trim /
  Spectrum modes, `message()`. Its module docstring holds the two rules
  every part follows (slots guard their bodies; dialogs are modeless).
- `plugin_parts/__init__.py`: what a part is, and `Reporter`, the one
  thing a part calls back on the plugin (`message`).

### Opening and saving a site

- `plugin_parts/site_files.py`: New site…, Open site…, Save site and the
  save prompt; Find moved data files; moving the map onto a site.

### Laying out and steering the panels

- `plugin_parts/panel_layout.py`: the Panels menu, its layouts, tabbing
  Map and Surfaces onto Processing once.
- `plugin_parts/survey_clicks.py`: what a click in Survey turns the Map
  and Processing panels to.
- `plugin_parts/map_drawing.py`: the Map panel's slice and mag map drawn
  on their QGIS layers; own colours, Symbology, the live Ramp.

### The Profile panel's links to the session

- `plugin_parts/gain_curve_link.py`: the gain strip kept on the curve
  step selected in Processing; drags and Reset written back.
- `plugin_parts/profile_picks.py`: picks the Profile panel asks to add,
  delete or undo, put into the session.

### Tools on the map

- `plugin_parts/map_instruction.py`: the one message bar instruction
  while a map pick or the Cut tool runs.
- `plugin_parts/corner_picks.py`: picking a grid dialog's corners or
  polygon on the map.
- `plugin_parts/cut_drawing.py`: the toolbar's Cut tool; cut mode
  following the current layer.

### Grids, data and lines (the toolbar's and Survey's menus)

- `plugin_parts/grid_dialog_flow.py`: Add grid…, Edit grid…, Fit a grid
  to tracks; what the grid dialog's OK writes.
- `plugin_parts/add_data_flow.py`: Add data ▸ GPR… and Magnetometer…,
  mag Change setup….
- `plugin_parts/line_edits_flow.py`: Edit lines…, Move to grid, Set
  destagger….
- `plugin_parts/velocity_flow.py`: Set velocity… for a grid or a line
  (fit shown on the profile), and for N lines.

### Slices and export

- `plugin_parts/line_choice_flow.py`: the Slices page's Choose… lines
  dialog.
- `plugin_parts/slice_export_flow.py`: the Slices page's Save cube… and
  Export GeoTIFF… (This grid or Whole site), up to starting the task.
- `plugin_parts/export_finish.py`: when a Slices export ends: its layers
  added, replaced ones put back; cancel on site close or unload.
- `plugin_parts/exported_layers.py`: band times and the Temporal
  Controller for any GeoTIFF added; an export's file added as a layer.
- `plugin_parts/mag_export_flow.py`: the Mag panel's Export GeoTIFF…,
  written at once.

### 3D Analysis

- `plugin_parts/analysis3d_flow.py`: the 3D Analysis menu: Surface from
  picks… and building surfaces, the 3D view, Export for ParaView….
