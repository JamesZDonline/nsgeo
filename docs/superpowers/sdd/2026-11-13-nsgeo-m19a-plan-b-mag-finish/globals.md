# Plan B globals (extracted from docs/superpowers/plans/2026-11-13-nsgeo-m19a-plan-b-mag-finish.md)

## Plan calls (Claude's; check while reading)

- **Q1 — When this is built.**
  - Plan A's walkthrough comes first. Its results are folded into this plan before Task 1 is dispatched, and any Plan A fixes land on `nsgeo-m19-mag` first.
  - The walkthrough can change the setup form, the import dialog, and the Mag panel's defaults and colours. Those changes reach Tasks 2 and 3 here.
  - Plan B is built on `nsgeo-m19-mag`, so M19a merges as one.
  - Task 1 depends least on the walkthrough. If the author wants it early, it can be built on a stacked branch `nsgeo-m19-mag-b` in its own worktree, since the `ns_geo_mag` profile runs the Plan A worktree, then merged back.
- **Q2 — Edit lines decides mag itself.** It checks `session.grid(grid_id).instrument == "mag"`. The plugin's `open_edit_lines_dialog` and the Survey panel's `edit_lines_requested` stay as they are; the Survey panel only gains the menu entries.
- **Q3 — A mag row is a traverse.**
  - Its key is `f"{session.mag_key(mag)}#{row + 1}"` (`traverse_key`). It is parsed back only by `traverse_row(key) -> int`.
  - It is `LineEdit(key, seen=traverse.placement)`.
  - Traces = `mag.n_readings`, per metre = `mag.setup.readings_per_metre`, picks = 0.
  - The label is the placement's own `traverse {n}`.
- **Q4 — In mag mode only Scale and Destagger can be edited**, by typing in the cell or through the bulk Set buttons.
  - Hidden: the start row (spin, Set, Snap), the offset row, Flip, the Grid combo and Move, ↑/↓, **Fit to grid edges**, and **Measure**.
  - Measure on mag is M19b. Fit to grid edges is left out because a return traverse's start sits at the far end, so fitting would also move its start (C4 asks only for a typed stretch).
  - The Grid column shows the grid id as read-only text.
- **Q5 — A typed destagger keeps GPR's meaning.** `travel_shift` moves a traverse along its own walk, so one grid value moves outbound and return traverses opposite ways (spec §6.4).
  - The real-data check: on example1, a typed ±0.25 m (one sign or the other) removes most of the ±0.5 m lag between neighbours (Task 1). Which sign is reported, not asserted.
- **Q6 — `session.edit_traverses(grid_id, edits) -> EditOutcome`** sits beside `set_mag_file`. It skips an edit whose `seen` no longer matches the traverse with `CHANGED_ELSEWHERE`, and an edit for a file no longer on the grid with `REMOVED`, both as `line_edit` words them. It swaps the file once, through `set_mag_file`, only when a value changed. `EditOutcome.message()` is reused, so it still says "line(s)".
- **Q7 — The setup form is shared.** `MagSetupForm(QGroupBox)` in `ui/mag_setup_form.py` holds the setup widgets and `MagSetupPicture`, moved from `MagImportDialog` without behaviour change. The import dialog keeps `setup()` and `set_setup()` as thin delegates. Tests that touch its widgets move to `dialog.setup_form.<widget>`.
- **Q8 — Change setup… is per file, with an every-file option.**
  - It changes one file's setup and keeps each traverse's scale and shift (C20).
  - A checkbox applies the same setup to every mag file on the site, each keeping its own corrections, and makes it the setup the next import starts from. The usual reason to change the setup is a wrong start corner or axis, which is wrong for every grid of a morning.
  - Without the checkbox, the remembered import setup is untouched.
- **Q9 — Where Change setup… is reached:** the Mag panel's Source group, as a button beside File (D13), and the Survey panel's mag file row menu. Both call `Plugin.open_mag_setup_dialog(grid_id)`. The dialog is modal: a short, single decision.
- **Q10 — What Export GeoTIFF… writes.**
  - It writes what the Mag panel shows: the This grid or Whole site mosaic at the panel's cell. The mosaic comes from `MagEngine.mosaic(..., max_pixels=MAG_EXPORT_MAX_PIXELS, max_covered=MAG_EXPORT_MAX_PIXELS)` with `MAG_EXPORT_MAX_PIXELS = 100_000_000`. If the lattice still comes back coarser than the cell, the export is refused.
  - It is one float32 band, NaN nodata, in the mosaic's CRS, written through `slice_export.write_north_up`.
  - The style file uses the user's own colours when they are on, otherwise the panel's palette, centre and limit.
  - It is written on the GUI thread under the busy cursor: one band of at most a few million pixels.
- **Q11 — Exported layers go directly above the Mag (live preview) layer** when it is in the site group, otherwise at the bottom as before.
  - This covers GPR exports too, fixing Plan A's parked finding.
  - The placement is one helper, `insert_above(group, layer, anchor)` in `slice_layer.py`. `SliceLayer`'s own anchoring uses it as well, so the rule is written once.
- **Q12 — Replacing an export.**
  - If a project layer already reads the chosen file, Export asks once.
  - On yes, that layer is removed before the file is written, because Windows refuses to overwrite a file a layer holds open, and the new layer takes its place.
  - On no, nothing is written.
- **Q13 — Missing readings are never filled** (the author's ruling after Plan A's walkthrough, 2026-11-26).
  - Plan A's map fills a missing run from its neighbours like any other empty cell. With the default kriging at 0.75 spacings (0.375 m), a 1.5 m run on one traverse keeps only its middle 0.75 m, one 0.125 m cell wide. On example4 and example6 that is 12 cells per grid, too small to see (walkthrough check M1).
  - The rule: a cell is left blank (NaN) when its centre lies in a missing reading's **footprint**, a rectangle centred on the reading, half a traverse spacing either side across and half a reading interval (times the traverse's scale) either side along, half-open `[-h, +h)` on both axes. The mask is applied **after** `finish_slice`, so neither the fill nor the smoothing can reach into it. Normal gaps between good traverses are filled as before.
  - The footprint uses the traverse's placement (shift and scale included), so a typed destagger or stretch from Task 1 moves the blank with its traverse.
  - It holds for every interpolation method, None included, and reaches Whole site through each grid's map, unchanged by `mosaic`.
  - Measured on the real files with the inferred layout and default finish: example4 and example6 each go from 12 blank cells to **96 at 0.125 m** (24 at 0.25 m, 6 at 0.5 m), 1.5 m² in total at every cell size, two 1.5 × 0.5 m blocks. example3's blank far side stops being filled about 0.375 m in along its edge.

## Global Constraints

- **Core:** numpy only; Python 3.9 runtime rules; `from __future__ import annotations` in new files.
- **Plugin:**
  - Qt only through `qgis.PyQt`. `tests/pure/test_plugin_boundary.py` and `test_no_orphan_signals.py` stay green.
  - Every Qt slot guards its own body: `except Exception as exc:  # noqa: BLE001 -- a slot …`. It reports through the dialog's status line, the dock's `error` signal or `plugin.message`, and never raises.
  - `nsgeo_qgis/mag_engine.py` stays Qt-free.
- **GPR is unchanged.**
  - Edit lines on a GPR grid behaves exactly as before; its existing tests pass untouched.
  - A site without mag saves exactly as before.
  - The slice export's files and styles are byte-for-byte what they were, because `centre` defaults to 0.0.
- **Raw files are never written** (C18). Change setup… and Edit lines change only the survey file.
- **Never commit site data.** `tests/data/local/` is gitignored; never `git add -f`; no coordinates or pictures of real data.
- **Shared-worktree safety.** Reviewers never edit the worktree. Use `PYTHONDONTWRITEBYTECODE=1` for every run, and never a bare `git stash`.
- **Commits.** End each with a `Co-Authored-By:` line naming the model. Push each to the branch as it is made.

### Copy (exact)

- **Survey panel.**
  - The mag grid menu becomes `Edit grid…`, `Edit lines…` (enabled when the grid holds a file), `Add magnetometer data…`, a separator, then `Remove grid`.
  - The mag file row menu becomes `Edit lines…`, `Change setup…`, then `Remove file from site`.
- **Edit lines, mag mode.**
  - The title is `f"Edit lines · {grid_id} · magnetometer"`.
  - The Destagger tooltip adds this sentence after GPR's: `"On a magnetometer grid each traverse moves along the way it was walked, so outbound and return traverses move opposite ways."`
- **Mag panel.** The Source group gains a `Change setup…` button on the File row, disabled when no file is shown, and the dock gains `Export GeoTIFF…` below Display, disabled when nothing is drawn.
- **Change setup dialog.**
  - Window title `f"Change setup · {file name}"`. The form group is `Setup`.
  - The checkbox reads `Use this setup for every magnetometer file on the site`. The buttons are `Apply` and `Cancel`.
  - Live status: the file's `missing_summary` under the form's setup, then any `fit_problems`, one per line.
  - Prompt `File does not fit its grid`: `"{name} does not fit grid {id} with this setup:\n{problems}\nApply anyway? Nothing is cropped or stretched."`
  - Site gone or replaced: `"The site changed; nothing was changed."`
  - The plugin's message after Apply is `"{name}: setup changed."`, or `"Setup changed for {n} magnetometer files."` with the checkbox on.
- **Export.**
  - Save dialog title `Export the mag map`, filter `"GeoTIFF (*.tif)"`.
  - Default file: `mag-{grid_id}.tif` for This grid, `mag-site.tif` for Whole site, in the site folder.
  - The band description is `Magnetic gradient (nT)`.
  - Dataset metadata: `NSGEO_INSTRUMENT=mag`, `NSGEO_UNITS=nT`, `NSGEO_GRIDS` (grid ids joined with `,`), `NSGEO_CELL_M`, `NSGEO_INTERPOLATION`, `NSGEO_MAX_DISTANCE_M`, `NSGEO_SMOOTH_X_M`, `NSGEO_SMOOTH_Y_M`.
  - Prompt `Replace export`: `"{name} is shown in the project. Replace it and its layer?"`
  - Too big: `"The mag map is too large to export at {cell:g} m. Choose a coarser cell."`
  - Done: `"Exported {name}."` Failure: `"Could not export the mag map: {message}"`.
- **README.** The "Not built yet" line (README.md:68) becomes `"Not built yet: instruments other than GPR and the Bartington Grad601 magnetometer."`. The "Ready to use" list gains a short **Magnetometer grids** item in its style.

## Verification commands (exactly these, from the worktree root)

These are as in Plan A: the same virtualenvs, `.venv-tools`, and real data linked under `packages/nsgeo-core/tests/data/local/`. A real-data test that skips has validated nothing.

- **core + pure:** `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider`
- **qgis:** `PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv-qgis/bin/python -m pytest packages/nsgeo-qgis/tests/qgis -q -p no:cacheprovider -p no:xonsh`. It takes 20+ minutes, so implementers run the named files and the coordinator runs the full tier.
- **lint:** `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
- **types:** the Plan A command, unchanged, including `mag_engine.py`.


## Types command (exact)

.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo packages/nsgeo-qgis/nsgeo_qgis/lookup.py packages/nsgeo-qgis/nsgeo_qgis/ui/view_transform.py packages/nsgeo-qgis/nsgeo_qgis/ui/ruler.py packages/nsgeo-qgis/nsgeo_qgis/slices_plan.py packages/nsgeo-qgis/nsgeo_qgis/line_edit.py packages/nsgeo-qgis/nsgeo_qgis/export_pipeline.py packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py packages/nsgeo-qgis/nsgeo_qgis/mag_engine.py

## Laptop baseline

core + pure: 9 failed + 9 errors, all grid2 / second-survey real-data tests (broken data links on this laptop). Any other failure is a regression.
