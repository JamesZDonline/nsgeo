# Code map

Where a feature lives, for a person new to the code. Paths are under
`packages/nsgeo-qgis/nsgeo_qgis/` unless they start with `packages/`.

"The big pieces" covers the whole code. The sections after it have one
line per module, saying what it holds and when you would open it. They
grow one area at a time, as the readability run (`docs/readability/plan.md`)
finishes splitting each big file. So far they cover the plugin's area
and the open site's.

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
- **The open site, `session.py` and `session_parts/`.** `SiteSession` is
  the one place survey state lives. Every panel reads from it and follows
  its signals. Panels never talk to each other directly. Picks, trims, a
  line's velocity, the Slices page's choices, grids' elevation and
  everything magnetometer are the session's parts, in `session_parts/`,
  reached through it (`session.picks`, `session.mag`).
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
  → the part below that handles a button; the modes switch the Profile
  panel (`ui/profile_dock.py`).
- `plugin_parts/__init__.py`: what a part is, and `Reporter`, the one
  thing a part calls back on the plugin (`message`). → `plugin.py`'s
  `initGui` builds each part.

### Opening and saving a site

- `plugin_parts/site_files.py`: New site…, Open site…, Save site and the
  save prompt; Find moved data files; moving the map onto a site.
  → `session.py`'s `new_site`, `open_site` and `save`; moved files go
  through `ui/relocate_dialog.py` and the core's `relocate.py`.

### Laying out and steering the panels

- `plugin_parts/panel_layout.py`: the Panels menu, its layouts, tabbing
  Map and Surfaces onto Processing once. → the five panels in `ui/`
  (`survey_dock.py`, `profile_dock.py`, `processing_dock.py`,
  `map_dock.py`, `surfaces_dock.py`).
- `plugin_parts/survey_clicks.py`: what a click in Survey turns the Map
  and Processing panels to. → `ui/map_dock.py` turns its page;
  `session.mag`'s `open_mag_grid` and `leave_mag_grid` set what
  Processing shows.
- `plugin_parts/map_drawing.py`: the Map panel's slice and mag map drawn
  on their QGIS layers; own colours, Symbology, the live Ramp.
  → `slice_layer.py` is the layer; the slices come from
  `ui/slices_dock.py` and the mag map from `ui/mag_dock.py`'s
  `draw_mag_layer`; the Ramp is `ui/live_ramp.py`.

### The Profile panel's links to the session

- `plugin_parts/gain_curve_link.py`: the gain strip kept on the curve
  step selected in Processing; drags and Reset written back.
  → `ui/profile_dock.py` (the strip) and `ui/processing_dock.py` (the
  step); a drag is written with the session's `replace_step`.
- `plugin_parts/profile_picks.py`: picks the Profile panel asks to add,
  delete or undo, put into the session. → `session.picks`
  (`session_parts/picks.py`); a cut pick takes its distance from
  `cut_sections.py`.

### Tools on the map

- `plugin_parts/map_instruction.py`: the one message bar instruction
  while a map pick or the Cut tool runs. → asked for by
  `corner_picks.py`, `grid_dialog_flow.py` and `cut_drawing.py`.
- `plugin_parts/corner_picks.py`: picking a grid dialog's corners or
  polygon on the map. → `maptools/pick_tool.py` is the map tool; the
  points go back into `ui/grid_dialog.py`.
- `plugin_parts/cut_drawing.py`: the toolbar's Cut tool; cut mode
  following the current layer. → `maptools/cut_tool.py` draws the cut;
  the session's `add_cut` keeps it and `open_line` opens it.

### Grids, data and lines (the toolbar's and Survey's menus)

- `plugin_parts/grid_dialog_flow.py`: Add grid…, Edit grid…, Fit a grid
  to tracks; what the grid dialog's OK writes. → `ui/grid_dialog.py`;
  OK writes with the session's `add_grid` or `replace_grid`; the fit is
  the core's `geometry/` (`fit_frame`).
- `plugin_parts/add_data_flow.py`: Add data ▸ GPR… and Magnetometer…,
  mag Change setup…. → `ui/add_data_dialog.py` (GPR),
  `ui/mag_import_dialog.py` and `ui/mag_setup_dialog.py`.
- `plugin_parts/line_edits_flow.py`: Edit lines…, Move to grid, Set
  destagger…. → `ui/edit_lines_dialog.py`, which writes with the
  session's `edit_lines`; Move to grid is the session's `move_lines`, and
  Set destagger… is `session.line_corrections`.
- `plugin_parts/velocity_flow.py`: Set velocity… for a grid or a line
  (fit shown on the profile), and for N lines. → `ui/velocity_dialog.py`;
  the answer is written with the session's `apply_grid_velocity` or
  through `session.line_velocity`.

### Slices and export

- `plugin_parts/line_choice_flow.py`: the Slices page's Choose… lines
  dialog. → `ui/line_choice_dialog.py`; the lines chosen go back to
  `ui/slices_dock.py`.
- `plugin_parts/slice_export_flow.py`: the Slices page's Save cube… and
  Export GeoTIFF… (This grid or Whole site), up to starting the task.
  → `ui/export_dialog.py`, then `export_task.py`'s `ExportTask` with a
  writer from `slice_export.py` (This grid) or `site_export.py` (Whole
  site); `export_finish.py` takes over when it ends.
- `plugin_parts/export_finish.py`: when a Slices export ends: its layers
  added, replaced ones put back; cancel on site close or unload.
  → `exported_layers.py` adds the files to the map.
- `plugin_parts/exported_layers.py`: band times and the Temporal
  Controller for any GeoTIFF added; an export's file added as a layer.
  → `slice_layer.py` places the layer; `slice_export.py` restores its
  band times.
- `plugin_parts/mag_export_flow.py`: the Mag panel's Export GeoTIFF…,
  written at once. → `mag_export.py` writes the file;
  `exported_layers.py` adds it.

### 3D Analysis

- `plugin_parts/analysis3d_flow.py`: the 3D Analysis menu: Surface from
  picks… and building surfaces, the 3D view, Export for ParaView….
  → `surfaces.py` builds surfaces and `surface_layers.py` shows them;
  `scene3d.py` is the 3D view; `paraview_export.py` writes for ParaView.

## The open site: the session and its parts

Start in `session.py`'s module docstring. It lists the parts and says
what stays on `SiteSession`. `SiteSession.__init__` builds each part and
keeps it as an attribute, and a caller reaches the part through it
(`session.picks.add_pick(…)`). The signals all stay on the session, and a
part emits the session's own.

- `session.py`: `SiteSession` and its 24 signals; opening, saving and
  closing a site; looking up keys, lines and grids, and the site's CRS;
  grids, adding and removing lines, Edit lines… and Move to grid; cuts,
  and which velocity a line or a cut uses; processing stacks, presets and
  cubes; the working line, its loaded samples and their memory budget
  (#32), the trace cursor, the selection and the preview. → the core's
  `project.py` reads and writes the site file; `layers.py` and the panels
  in `ui/` follow the signals.
- `session_parts/__init__.py`: what a session part is, and the three
  conventions every part follows.

### Opening a site

- `session_parts/geopackage_file.py`: which file is the site's
  GeoPackage, and adopting one named before I5 when that is safe.
  → `layers.py`'s `SiteLayers` makes the package's tables and writes into
  it.

### What you do on a profile: picks, trims, velocity

- `session_parts/picks.py` (`session.picks`): the `Pick` record; adding a
  pick on a line or a cut, deleting one, Ctrl+Z; a line's picks read
  back. → the picks are stored by `layers.py`'s `SiteLayers`; the
  requests come from `plugin_parts/profile_picks.py`.
- `session_parts/line_corrections.py` (`session.line_corrections`): a
  line's trims and kept rows, its GPS carry rows (Not a carry, Real
  carry), a GPS line's destagger. → asked for by `ui/profile_dock.py`
  (Trim mode) and `plugin_parts/line_edits_flow.py` (Set destagger…); the
  trim arithmetic is the core's `model/trim.py`.
- `session_parts/line_velocity.py` (`session.line_velocity`): a line's
  velocity and where it came from, its stored hyperbola fits, its antenna
  separation; which velocity a line then uses stays on the session
  (`resolved_velocity`). → `ui/velocity_dialog.py` lists the fits; the
  fit is the core's `velocity_fit.py`.

### What the Slices page remembers

- `session_parts/slice_choices.py` (`session.slice_choices`): each
  grid's slice preset, lines, resolution, 3-D settings, depth stretch and
  gain; Whole site's grids, transform, normalisation and resolution; each
  scope's colours; the preset an import starts on. → `ui/slices_dock.py`
  (This grid) and `ui/site_scope.py` (Whole site).

### Elevation

- `session_parts/elevation.py` (`session.elevation`): each grid's
  elevation setting and the ground stored under its lines; whether that
  ground still belongs to a line, and reading it again when lines move.
  → `elevation_rasters.py` lists and reads the QGIS project's rasters,
  handed in by `plugin.py`; the ground is worked out in the core's
  `ground.py`.

### Magnetometer

- `session_parts/mag_grids.py` (`session.mag`): mag grids and their
  files, a file's setup and traverses, mag steps and presets, and the
  Processing panel's mag target. → `ui/mag_dock.py`, then
  `ui/mag_steps_page.py`; the readings and steps are the core's `mag/`.
