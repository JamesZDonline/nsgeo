# Code map

Where a feature lives, for a person new to the code. One line per module:
what it holds and when you would open it. Paths are under
`packages/nsgeo-qgis/nsgeo_qgis/`.

The map grows one area at a time, as the readability run
(`docs/readability/plan.md`) finishes splitting each big file. So far it
covers plugin.py's area; the other files in the plan's table come next.

## The plugin: the toolbar, and what each button starts

Start in `plugin.py`'s `initGui`: it builds every panel and part and
connects each button and panel request to the part that handles it.
`unload` takes them down again in order.

- `plugin.py`: `NsgeoPlugin`, QGIS's entry points (`initGui`, `unload`),
  the toolbar and which actions are enabled, the Pick / Velocity / Trim /
  Spectrum modes, `message()`. Its module docstring holds the two rules
  every part follows (slots guard their bodies; dialogs are modeless).
- `plugin_parts/__init__.py`: what a part is, and `Reporter`, the one
  thing a part calls back on the plugin (`message`).

Opening and saving a site

- `plugin_parts/site_files.py`: New site…, Open site…, Save site and the
  save prompt; Find moved data files; moving the map onto a site.

Laying out and steering the panels

- `plugin_parts/panel_layout.py`: the Panels menu, its layouts, tabbing
  Map and Surfaces onto Processing once.
- `plugin_parts/survey_clicks.py`: what a click in Survey turns the Map
  and Processing panels to.
- `plugin_parts/map_drawing.py`: the Map panel's slice and mag map drawn
  on their QGIS layers; own colours, Symbology, the live Ramp.

The Profile panel's links to the session

- `plugin_parts/gain_curve_link.py`: the gain strip kept on the curve
  step selected in Processing; drags and Reset written back.
- `plugin_parts/profile_picks.py`: picks the Profile panel asks to add,
  delete or undo, put into the session.

Tools on the map

- `plugin_parts/map_instruction.py`: the one message bar instruction
  while a map pick or the Cut tool runs.
- `plugin_parts/corner_picks.py`: picking a grid dialog's corners or
  polygon on the map.
- `plugin_parts/cut_drawing.py`: the toolbar's Cut tool; cut mode
  following the current layer.

Grids, data and lines (the toolbar's and Survey's menus)

- `plugin_parts/grid_dialog_flow.py`: Add grid…, Edit grid…, Fit a grid
  to tracks; what the grid dialog's OK writes.
- `plugin_parts/add_data_flow.py`: Add data ▸ GPR… and Magnetometer…,
  mag Change setup….
- `plugin_parts/line_edits_flow.py`: Edit lines…, Move to grid, Set
  destagger….
- `plugin_parts/velocity_flow.py`: Set velocity… for a grid or a line
  (fit shown on the profile), and for N lines.

Slices and export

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

3D Analysis

- `plugin_parts/analysis3d_flow.py`: the 3D Analysis menu: Surface from
  picks… and building surfaces, the 3D view, Export for ParaView….
