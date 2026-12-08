## Plan calls (Claude's; check while reading)

- **P1 — M19a is two plans.** The spec sizes M19a as L, and plans here are 3–6 tasks.
  - **Plan A (this plan)** gets mag from the file onto the map: the core package, the survey file, grids apart by instrument, the Survey panel, import, and the Mag panel with its layer.
  - **Plan B** adds:
    - **Export GeoTIFF…** (§6.2);
    - Edit lines on a mag grid, with typed destagger and stretch (C4, §6.4's first bullet);
    - **Change setup…** (C20);
    - the README's *Not built yet* line (§9).

  Plan B is written once Plan A is built, against Plan A's real interfaces. Plan A gets its own walkthrough.
- **P2 — The placement maths is shared** (C2). `GridPlacement` gains `along(n, per_metre)` and `local(n, per_metre)`, and `distance_along` and `trace_coords` call them. Every traverse is a `GridPlacement`, so no stagger or stretch maths is written twice.
- **P3 — A reading sits in the middle of its interval.** Reading `j` of a traverse is `(j + 0.5) / readings_per_metre` from the edge where the traverse starts. Measured from the edge itself, the two walking directions would sit one reading interval (0.125 m) apart before any destagger, which would look like stagger.
- **P4 — Readings are kept in the order walked.** When the download has flipped a return traverse (`flipped`), its stored row is reversed (`Traverse.reversed`). Then `start_along + direction * (scale * j / rpm + travel_shift)` means for mag exactly what it means for GPR, so Plan B's destagger works unchanged.
- **P5 — The setup is grid-local.** Its fields and defaults, exactly, are the author's setup (D3):
  - `axis="y"`, the grid axis the traverses run along;
  - `far_x=False` and `far_y=False`: the first traverse starts at `x = size_x` when `far_x`, otherwise at `x = 0`, and likewise for y;
  - `spacing_m=0.5` and `first_offset_m=0.25`;
  - `readings_per_metre=8.0`;
  - `sensors=2` and `sensor_separation_m=1.0`;
  - `zigzag=True` and `flipped=True`;
  - `missing_run=4` (C6).

  The defaults for axis and corner are arbitrary. The setup is remembered after the first import (C5).
- **P6 — The walking pattern comes from the setup.** `k = sensor_separation_m / spacing_m` must be a whole number (one sensor: `k = 1`). One pass logs `sensors` rows that are `k` apart. Zigzag alternates direction from pass to pass. For the author's setup that gives rows `i` and `i + 2` for one pass, as §3 measured:

  ```python
  block = setup.sensors * k
  pass_index = (row // block) * k + (row % block) % k
  return 1 if (not setup.zigzag or pass_index % 2 == 0) else -1
  ```
- **P7 — `MagFile` lives in `nsgeo.mag`, not `nsgeo.model`,** so `nsgeo.mag` never imports `nsgeo.model`. It is `eq=False`, as `Line` is (#89).
  - Per-traverse `scales` and `shifts` are in the model and the survey file from now on, so the file's shape is settled once (C20). Only Plan B edits them.
- **P8 — The survey file.**
  - A site with any mag grid or mag file saves as `MAG_SCHEMA_VERSION = 3`. Otherwise it saves as before, and a site without mag gains no new keys (C17).
  - `mag_files` entries look like `{"path", "grid_id", "setup", "corrections"}`. `corrections` is keyed by the 0-based row as a string, and holds only rows with a non-default `scale` or `travel_shift`.
  - `mag_setup` (C5) and `mag_view` (C21) are remembered choices. They are read tolerantly: a damaged one reads as unset.
- **P9 — One colours scope, `"mag"`,** serves both the This grid and Whole site buttons. It is the same field in nT either way, unlike GPR's per-scope stretch. It goes through #180's `slice_colours`.
- **P10 — Maps are drawn on the GUI thread, under the busy cursor,** and cached per grid.
  - Measured on a 30 m grid at 0.125 m: kriging takes 0.15 s per grid and minimum curvature 0.7 s.
  - So Whole site with minimum curvature on six grids takes about 4 s. That is accepted for Plan A.
  - The walkthrough judges it. If it is too slow, a follow-up moves the solve onto the `Refiner` thread.
- **P11 — Whole site is every mag grid that holds a file,** with no checklist (D13), mosaicked in the CRS of the first such grid in site order. A grid in another CRS is left out, and the panel names it.
- **P12 — The default look.**
  - The palette is `grey_black_high`, so positive readings show black, a common convention for mag plots. The walkthrough checks it against what the author is used to.
  - The range is centred on the median of the readings shown (§6.2).
  - Its half-width is the 95th percentile of `|value − centre|` (`MAG_STRETCH_PERCENTILE = 95.0`). Measured on the six files, that is ±3.7 to ±7.8 nT.
  - #180's own colours replace all of this when the author chooses them.
- **P13 — A grid's instrument is fixed once the grid exists.**
  - In the grid dialog, a new mag grid starts at 30 × 30 m with a 0.5 m spacing (D3).
  - The Velocity row is hidden for a mag grid.
  - The session refuses to change an instrument.
- **P14 — When the Mag panel shows and draws.**
  - It is hidden at start-up.
  - An import shows it, on the grid just imported.
  - It draws only while it is visible. Closing it leaves the layer as last drawn, and closing the site clears the layer.
- **P15 — Finish defaults.**
  - Cell 0.125 m (`DEFAULT_CELL_M`).
  - Kriging, with a max distance of 0.75 × the file's traverse spacing and no smoothing.
  - The spacing is `setup.spacing_m`, not `grid.default_spacing`. `SliceFinish.in_metres(setup.spacing_m)` converts.
- **P16 — The import dialog.**
  - It takes several files at once.
  - Each row's grid defaults to the first mag grid in site order that has no file and is not chosen by another row.
  - Its layout is shown to the author as a lavish mockup before Task 5 (Checkpoint C1).

## Global Constraints

- **Core:** numpy only (no scipy). The runtime is Python 3.9, so: no `zip(strict=)`, no `match`, and no PEP 604 unions outside annotations. `from __future__ import annotations` heads every new file.
- **Plugin:**
  - `nsgeo_qgis/mag_engine.py` imports no Qt and no `qgis`. Add it to the mypy list in `.github/workflows/ci.yml` and to the types command below.
  - Qt is used only through `qgis.PyQt`. `tests/pure/test_plugin_boundary.py` and `test_no_orphan_signals.py` stay green.
  - Every Qt slot guards its own body: `except Exception as exc:  # noqa: BLE001 -- a slot …`. It reports through the dock's `error` signal or `plugin.message`, never by raising (the plugin module docstring's rule).
- **GPR is unchanged.**
  - A site without mag saves exactly as before: schema 1 or 2, with no `instrument` and no `mag_*` keys.
  - The GPR panels never list a mag grid, and the Mag panel never lists a GPR grid (spec §8 anti-goal).
- **Raw files are never written** (C18).
- **Never commit site data.**
  - `tests/data/local/` is gitignored, and nothing from it is ever added with `git add -f`.
  - The real `.dat` files reach the worktree only by symlink.
  - No coordinates, screenshots or mockups made from real data are committed.
- **Shared-worktree safety:** reviewers and any mutation probes work on a scratch copy, never on this worktree. Set `PYTHONDONTWRITEBYTECODE=1` for every run.
- **Commits:** end each message with a `Co-Authored-By:` line naming the model that wrote it. Push each commit to `origin nsgeo-m19-mag` as it is made. Touch no other worktree.

### Copy (exact)

**Core.** `MagFileError` messages, from `read_grad601`:
- `"{name} holds no readings"`
- `"{name}: row {i} has {n} readings but row 1 has {m}; this does not look like a Grad601 grid file"`
- `"{name}: row {i} holds {token!r}, which is not a number"`

Here `name` is the file name and rows are counted from 1.

**Core.** `missing_summary` lists at most 6 traverses, then `and {k} more`:
- `"No readings are missing data."`
- `"{n} readings are missing data, on traverse {a}."`
- `"{n} readings are missing data, on traverses {a} and {b}."`
- `"{n} readings are missing data, on traverses 1, 2, 3, 4, 5, 6 and {k} more."`

When `n == 1`, `readings are` becomes `reading is`.

**Core.** `fit_problems`. `{A}` and `{B}` are the axes in capitals, the traverse axis and the other one:
- `"{n} readings at {rpm:g} per metre make {length:g} m, but the grid is {size:g} m along {A}."`, when `|n / rpm − size| > 0.5 / rpm`.
- `"{rows} traverses {spacing:g} m apart make {width:g} m, but the grid is {size:g} m across {B}."`, when `|rows × spacing − size| > spacing / 2`.

**Core.** `MagSetup` validation (`ValueError`):
- `"the sensor separation ({sep:g} m) must be a whole number of traverse spacings ({spacing:g} m)"`
- the other fields: `"{field} must be …"`, worded as `GridPlacement.__post_init__` words its checks.

**Core.** `Site.validate` (`ValueError`):
- `"mag file {name} references unknown grid {id!r}"`
- `"mag file {name} is on grid {id!r}, which is a GPR grid"`
- `"grid {id!r} holds {n} mag files; a mag grid holds one"`
- `"line {name} is on grid {id!r}, which is a magnetometer grid"`
- `"cut {name!r} is on grid {id!r}, which is a magnetometer grid"`

**Plugin, toolbar.** `Import mag…`, placed after `Import DZT…`, with the tip `"Imports Bartington Grad601 grid files onto magnetometer grids."` It is greyed out until a site is open.

**Plugin, grid dialog.** The row is `Instrument` and its items are `GPR` and `Magnetometer`.

**Plugin, Survey panel.**
- A mag grid row is `"{id} · {size_x:g} × {size_y:g} m · magnetometer"`, plus `" · empty"` when it has no file.
- A file row is `"{file name} · {rows} traverses × {readings} readings"`, plus `" · {n} missing"` when `n > 0`.
- The mag grid menu is `Edit grid…`, `Import magnetometer file…`, a separator, then `Remove grid`. The file row menu is `Remove file from site`.
- Removing a mag grid that holds a file asks `"Remove grid {id} and its magnetometer file {name}?"`.

**Plugin, import dialog.**
- The title is `Import magnetometer files`.
- The buttons are `Add files…`, `New mag grid…`, `Import` and `Cancel`.
- The file filter is `"Grad601 grid (*.dat *.DAT)"`.
- The table columns are `File`, `Grid`, `Size` (`"{rows} × {readings}"`), `Missing` (the count), and `Fits` (`yes`, or the first problem, with all of them in the tooltip).
- The setup group is `Setup (remembered for this site)`. Its rows are:
  - `Traverses run along` (`X`, `Y`);
  - `First traverse starts` (`At the origin`, `At the far end of X`, `At the far end of Y`, `At the far corner`);
  - `Traverse spacing (m)`;
  - `First traverse offset (m)`;
  - `Readings per metre`;
  - `Sensors`;
  - `Sensor separation (m)`;
  - `Walked` (`Zigzag`, `Parallel`);
  - `Return traverses already flipped by the download`, a checkbox that is disabled when the pattern is Parallel;
  - `Missing data: runs of {spin} or more zeros`.
- Status lines and prompts:
  - Status: `"Choose a mag grid for {name}."`
  - Status: `"{a} and {b} are both on grid {id}; a mag grid holds one file."`
  - Status: `"Could not read {name}: {message}"`. The row is not added.
  - Status: `"The site changed; nothing was imported."`
  - Prompt `Files do not fit their grids`: `"{n} file(s) do not fit their grids:\n{name}: {problem}\n…\nImport anyway? Nothing is cropped or stretched."`
  - Prompt `Replace files`: `"Replace the files already on these grids?\n{id}: {old} → {new}\n…"`
- After an import, the plugin shows one message per file: `"{name}: {missing_summary}"`.

**Plugin, Mag panel.**
- The title is `nsgeo Mag` and the object name `nsgeoMagDock`.
- The buttons are `This grid` and `Whole site`.
- The groups are `Source` (rows `Grid`, `File` and `Missing`), `Resolution` (row `Cell (m)`), `Interpolation` (a `FinishPanel`) and `Display`. Display's rows are `Colours` (`nsgeo colours` / `my own colours`, plus `Symbology…`) and `Palette`.
- Status lines:
  - `"Import a magnetometer file to see it here."`
  - `"Grid {id} has no magnetometer file yet."`
  - `"Left out of the whole site, being in another CRS: {ids}."`
  - `"Could not draw the mag map: {message}"`
- The layer is `Mag (live preview)` (`MAG_LAYER_NAME` in `slice_layer.py`). Its subtitle is `"{grid id} · {file name}"` for This grid, and `"{n} mag grids"` for Whole site.

## Verification commands (exactly these, from the worktree root)

The worktree uses the main checkout's virtualenvs, with the worktree's core on `PYTHONPATH`. A local `.venv-tools` (git-excluded) holds the CI-pinned ruff 0.17.1 and mypy 2.4.0. The real mag files are linked as `packages/nsgeo-core/tests/data/local/mag-data/`. A real-data test that skips has validated nothing, so the skip count must not rise.

- **core + pure:** `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider`
- **qgis:** `PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv-qgis/bin/python -m pytest packages/nsgeo-qgis/tests/qgis -q -p no:cacheprovider -p no:xonsh`. This takes 10+ minutes. Run single files while iterating; the coordinator runs the full tier.
- **lint:** `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
- **types:** `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo packages/nsgeo-qgis/nsgeo_qgis/lookup.py packages/nsgeo-qgis/nsgeo_qgis/ui/view_transform.py packages/nsgeo-qgis/nsgeo_qgis/ui/ruler.py packages/nsgeo-qgis/nsgeo_qgis/slices_plan.py packages/nsgeo-qgis/nsgeo_qgis/line_edit.py packages/nsgeo-qgis/nsgeo_qgis/export_pipeline.py packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py packages/nsgeo-qgis/nsgeo_qgis/mag_engine.py`. This list must match `ci.yml`.

## Review Focus

These are the inputs a person will meet that the spec implies but does not spell out. Each is pinned by a test in its owning task.

1. **A damaged download:** rows of different lengths, a stray word, or an empty file. The file is named with its row and nothing is added. Pinned by Task 1, `test_a_ragged_file_is_refused_with_its_row`, and Task 5, `test_an_unreadable_file_is_named_and_not_added`.
2. **A mag grid moved, rotated or resized after import.** The map follows the grid: traverses are placed from the grid at draw time, and the layer redraws. Pinned by Task 6, `test_editing_a_mag_grid_moves_its_map`.
3. **A mag grid laid out in advance with no file yet,** shown with This grid, or a site with no mag at all. The panel says why and draws nothing, with no error. Pinned by Task 6, `test_an_empty_mag_grid_draws_nothing_and_says_why`.
4. **The site closed or replaced while the import dialog is open.** Import adds nothing and says so. Pinned by Task 5, `test_import_after_the_site_was_replaced_adds_nothing`.
5. **Removing a mag grid that holds a file.** The confirmation names the file, both go, and the save still validates. Pinned by Task 4, `test_removing_a_mag_grid_takes_its_file_after_asking`.

---
