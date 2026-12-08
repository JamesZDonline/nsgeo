# M19a final-review fix wave — brief

Branch `nsgeo-m19-mag`, head ad274bf3. The whole-branch review (Plans A + B) said "Ready to merge: with fixes".
Fix every item below in this one wave. Controller rulings are binding.

## F1 + F2 — Layer order (Important #1, #2) — Ruling R5

Today (Plan B Q11) every export, mag or GPR, is inserted directly above the Mag (live preview) layer
(`plugin.py` `_add_exported_layer` → `slice_layer.insert_above(group, layer, self.mag_layer.layer)`), and the live
GPR slice layer is also anchored directly above the Mag layer (`slice_layer.py` `_ensure_group_membership`, ~l.533).
Two bugs follow:
- F1: export the mag map, then draw a GPR slice → the slice lands between the Mag layer and the mag export, hidden
  under the opaque export wherever they overlap.
- F2: a mag export has the Mag layer's footprint and sits above it, so later Mag panel changes (cell, interpolation,
  palette, Change setup…, Edit lines) seem to do nothing on the map.

**R5, the order within the site group, top to bottom among nsgeo rasters:**
1. the live GPR slice layer — always above every exported raster and the Mag layer;
2. GPR exports (slice / site exports) — directly above the Mag layer, as Q11 placed them (keeps P3's fix);
3. the Mag (live preview) layer;
4. mag exports — directly **below** the Mag layer.
With no Mag layer in the group, keep today's behaviour (exports at the bottom; the slice where it goes today).

Implement it with the existing single helper (`insert_above`), adding an `insert_below` beside it only if needed, so the
rule stays written once. The live slice must be re-anchored when it is created or rejoins the group, and also when an
export is added after it (an export added while a slice is shown must not cover the slice).

Tests (in the existing files `test_plugin_mag_export.py` / `test_plugin_slice_layer.py`, following their patterns):
- mag export first, then the first slice draw → the slice is above the mag export and above the Mag layer;
- a slice shown, then a GPR export, then a mag export → order is slice, GPR export, Mag layer, mag export;
- a mag export sits directly below the Mag layer; a GPR export directly above it (update Plan B's
  `test_an_export_lands_above_the_mag_layer` for the mag case accordingly).

Update the guide sentence "The layer is added directly above the Mag (live preview) layer" (docs/guide/getting-started.md,
Step 11) to say the mag export is added just under the live Mag layer, so the panel's changes stay visible; hide the
Mag layer to see the export.

## F3 — Every-file Change setup checks every file's fit (Important #3; spec §6.1.4)

`ui/mag_setup_dialog.py` `_apply` / `_problems`: with "Use this setup for every magnetometer file on the site" ticked,
gather `fit_problems` for **each** target file (each against its own grid), and ask once if any don't fit, listing the
problems per file prefixed by the file name — follow the import dialog's multi-file prompt for wording style. The
prompt title stays `File does not fit its grid`; for the single-file case keep the Copy's text exactly. No applies nothing.
The live status line: in every-file mode, after this file's lines, add `"{n} other file(s) would not fit with this setup."`
when n > 0.
Tests in `test_plugin_mag_setup_dialog.py`: every-file with M2's file not fitting → asks, lists M2's file; No changes
neither file; Yes changes both. Status shows the other-files line.

## F4 — Guide accuracy (Minor #1, #2)

docs/guide/getting-started.md:
- Survey panel bullet (~line 140): the mag grid menu also has **Edit lines…** (enabled once a file is imported).
  List it in Copy order: Edit grid…, Edit lines…, Add magnetometer data…, Remove grid.
- Step 11: "Measure is not available for magnetometer grids yet" appears twice; keep one.
- §4 table: the `slices` row says it holds "exported GeoTIFFs unless you save them elsewhere"; add that mag exports
  default to the site folder.

## F5 — Export: remove the old layer right before the write (Task 3 parked 1, 2)

`plugin.py` `_export_mag`: compute everything that can fail (spacings for each grid) **before** removing the replaced
layer, so removal sits immediately before `write_mag_geotiff`. Add the R4 test: Replace answered Yes, then
`write_mag_geotiff` raises (monkeypatch) → `"Could not export the mag map: …"` is posted and no partial file remains.

## F6 — README wrap (Minor #5)

README.md "Not built yet: instruments other than GPR and the Bartington Grad601 magnetometer." — wrap the paragraph at
~80 columns like its neighbours. Text unchanged.

## Not in this wave

All other parked minors stay deferred (see progress.md triage). Don't touch them.

## Verification

From the worktree root, exactly:
- core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider` — expect 0 failed.
- QGIS: the touched files plus `test_plugin_slice_export.py`, `test_plugin_site_export.py`, `test_plugin_mag_dock.py`,
  `test_plugin_slices_dock.py` (if present): `PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv-qgis/bin/python -m pytest <files> -q -p no:cacheprovider -p no:xonsh`. The controller runs the full tier.
- lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
- types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo packages/nsgeo-qgis/nsgeo_qgis/lookup.py packages/nsgeo-qgis/nsgeo_qgis/ui/view_transform.py packages/nsgeo-qgis/nsgeo_qgis/ui/ruler.py packages/nsgeo-qgis/nsgeo_qgis/slices_plan.py packages/nsgeo-qgis/nsgeo_qgis/line_edit.py packages/nsgeo-qgis/nsgeo_qgis/export_pipeline.py packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py packages/nsgeo-qgis/nsgeo_qgis/mag_engine.py`

Constraints: Qt only through `qgis.PyQt`; every Qt slot guards its own body; `mag_engine.py` stays Qt-free; GPR export
files and styles byte-identical; never a bare `git stash`. Commit(s) end with
`Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`; push to origin nsgeo-m19-mag.
