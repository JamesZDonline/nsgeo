# Trim traces Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user trim the spin traces out of a line on its profile, from suggestions nsgeo makes while
Trim traces is on, and have trimmed traces leave every product. Also draw a GPS carry empty by itself.

**Architecture:**
- **The gate.** A line's trims are saved on the `Line`. One core gate compacts a line's record to its
  kept traces, carrying their original numbers in `Radargram.trace_index`. Every data product reads
  through it.
- **Original numbering.** Index-keyed views keep it, and the profile expands the compacted result back
  to full width with trimmed columns hatched.
- **Carries and suggestions.** The GPS carry rule lives in `TrackPlacement.positions`. Suggestions
  come from a pure-numpy repeat finder over the raw record.

**Tech Stack:** Python 3.9–3.13, numpy (core only), QGIS 3.44 (PyQt5) and 4.2 (PyQt6) through
`nsgeo_qgis.qtcompat`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-nsgeo-trim-traces-design.md`, and the mockup beside it.
Executors read both. Section numbers below (§n) are the spec's.

## Global Constraints

- **Before Task 1.** This builds on M17c Plan A (PR #260). After #260 merges, run
  `git merge origin/main` in this worktree. Then link every entry of the main checkout's
  `packages/nsgeo-core/tests/data/local/` into this worktree's, or every real-data test silently
  skips. Line numbers in the spec's §10 are from the Plan A branch; re-check them.
- **Privacy:** "I'm fine with it as long as there are no coordinates and the site name isn't added."
  - No real coordinate and no site name in any committed file, test, docstring, commit message or
    report.
  - Real-data tests read `tests/data/local/` (gitignored) and assert only on trace indices, counts,
    steps and metres along a line.
  - Synthetic GPS uses the existing made-up place (lat 45.2, lon 10.5, EPSG:32632).
- **Trace numbers never change.** Every user-visible trace number is the original 0-based number:
  picks, marks, read-out, strip rows and velocity fits.
- **No trimmed value reaches any product** (spec §3 anti-goals): profile image, slices cube, sections,
  ParaView volume and picks, surfaces, the 3-D view, migration, first-break time zero, destagger,
  the hyperbola tracer.
- **The gate invariant:** outside `nsgeo/model/gate.py` and the loader that feeds the profile, no
  code calls `Line.load()`, `read_samples(` or `Radargram.from_profile(` to feed a product. A test
  enforces it (Task 3).
- **Copy, verbatim:**
  - Button `Trim traces`.
  - Strip title `Traces to trim on this line`; strip count `{n} to check` or `all decided`.
  - Row states `Suggested · Spin filler`, `Trimmed · Spin filler`, `Trimmed · Yours`,
    `Kept · Spin filler`.
  - Buttons `Trim`, `Keep`, `Undo`.
  - Strip foot: "Drag across the profile to mark traces of your own. Drag an outline's edge to move
    it; it snaps to whole traces."
  - Chip `spin? {a}–{b}`.
  - Read-out over trimmed traces `(trimmed: traces {a}–{b})`, or `(trimmed: trace {a})` for one. The
    suggestion read-out suffix is ` · suggested: spin filler`.
  - Survey badge: `{n}` for undecided, `{n} trimmed` grey when all are decided.
  - En dashes in ranges.
- **Exact values (spec §6, §7.1):**
  - `MIN_GAP_M = 0.5` (Plan A's).
  - `CARRY_RATIO = 2.0`: a carry needs GPS ≥ 2 × wheel distance as well as ≥ 0.5 m more.
  - `REPEAT_FACTOR = 0.35`, `REPEAT_MIN_TRACES = 10`, `REPEAT_BRIDGE = 2`, `MARK_SNAP = 3`. These
    are starting values: re-measure them, and report any change.
- **Schema:** trims are saved in the current unreleased schema. A site with any trims or kept rows
  saves as at least `TRACK_SCHEMA_VERSION`, so an older nsgeo refuses it rather than silently showing
  trimmed traces. If M19's schema 5 is on main first, use that instead.
- **Platforms and tools:** commands from the worktree root.
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`. Add `-m real_data` for that tier. **Never run the whole QGIS tier.**
  - Lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`. Use the
    worktree's `.venv-tools` only. If it is missing, make it as the laptop memory note says.
  - Types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
  - Core stays numpy-only.
- **Git:** add files by name, never `.venv-tools`. Never bare `git stash`. Commit messages are in the
  style of `git log`, end with `(#241)`, and carry the Co-Authored-By line.

## Review Focus

1. **Every trace trimmed, or the first or last trace trimmed.** If `kept_index()` is empty:
   - the profile shows the message `Every trace on this line is trimmed`;
   - slices skip the line, naming it;
   - nothing raises.

   Tests in Task 2 (gate), Task 3 (slices) and Task 5 (profile).
2. **A trim, then a change to the line's processing preset or its placement** (Edit lines travel
   shift, Move to grid, Spacing). Trims survive the edit, and the slices re-prepare with no trimmed
   trace. Tests in Task 1 (`dataclasses.replace` keeps trims; `TrackEdit` keeps them) and Task 3
   (fingerprint).
3. **A pick or a velocity-fit point on a trimmed trace, then Undo.**
   - While trimmed: greyed, left out of surfaces, ParaView and 3-D. A click on a trimmed column
     picks nothing.
   - After Undo: back exactly as before.

   Tests in Task 3 (`place_picks`) and Task 5.
4. **A DZT shorter than the saved trims say** (file replaced). The trims are clipped to the file
   on load, and a trim wholly beyond the end is dropped with a log line. Test in Task 1.
5. **A tape-only site with trims, saved.** It writes `TRACK_SCHEMA_VERSION`, not 1, so 0.4.0
   refuses it. Test in Task 1.

---

### Task 1: The trim model and saving it

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/model/trim.py`
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line`), `packages/nsgeo-core/src/nsgeo/model/__init__.py` (export), `packages/nsgeo-core/src/nsgeo/project.py` (`save_site` line entry and version choice; `load_site`)
- Test: `packages/nsgeo-core/tests/test_trim.py` (new), `packages/nsgeo-core/tests/test_project.py`

**Interfaces:**
- Produces:
  - `TRIM_KINDS = ("spin", "yours")`
  - `@dataclass(frozen=True) class Trim: first: int; last: int; kind: str = "yours"; reason: str = ""`
    - Validates `0 <= first <= last` and `kind in TRIM_KINDS`.
    - `n -> int`; `to_dict() -> dict` (keys `first`, `last`, `kind`, `reason`; `reason` only when
      non-empty); `Trim.from_dict(d) -> Trim`.
  - `add_trim(trims: tuple[Trim, ...], new: Trim) -> tuple[Trim, ...]`
    - Clips `new` against existing trims.
    - If the clip splits it in two, keeps the longer part.
    - If nothing is left, returns `trims` unchanged.
    - The result is sorted by `first`.
  - `move_trim(trims, index: int, first: int, last: int) -> tuple[Trim, ...]`: clamps the new edges
    to the neighbours, so there is no overlap.
  - `remove_trim(trims, index: int) -> tuple[Trim, ...]`
  - `kept_index(n_traces: int, trims) -> np.ndarray` (int, ascending)
  - `clip_trims(trims, n_traces: int) -> tuple[tuple[Trim, ...], int]`: the clipped trims and how many
    were dropped.
  - `mostly_covered(first: int, last: int, rows: tuple[Trim, ...]) -> bool`: more than half of
    `first..last` is inside `rows`.
  - On `Line`:
    - fields `trims: tuple[Trim, ...] = ()`, `kept: tuple[Trim, ...] = ()`;
    - `kept_index() -> np.ndarray`;
    - `distance_along_kept() -> np.ndarray`;
    - `trace_coords_kept(frames) -> np.ndarray`, each the full-length array indexed by
      `kept_index()`.

- [ ] **Step 1: Write the failing tests** in `test_trim.py`.
  - `test_add_trim_clips_an_overlap_off_the_new_row`: `add_trim((Trim(10, 20),), Trim(15, 30))` →
    `(Trim(10, 20), Trim(21, 30))`.
  - `test_add_trim_wholly_inside_changes_nothing`: `Trim(12, 18)` into `(Trim(10, 20),)` gives the
    same tuple.
  - `test_add_trim_split_keeps_the_longer_part`: `Trim(0, 40)` over `(Trim(10, 12),)` gives
    `Trim(13, 40)` beside it.
  - `test_move_trim_stops_at_a_neighbour`: `move_trim((Trim(0, 5), Trim(10, 20)), 1, 3, 20)` → the
    second row is `Trim(6, 20)`.
  - `test_kept_index_skips_trimmed`: `kept_index(10, (Trim(2, 4),))` equals `[0, 1, 5, 6, 7, 8, 9]`.
    Also an empty case: `kept_index(3, (Trim(0, 2),)).size == 0`.
  - `test_clip_trims_to_a_shorter_file`: `clip_trims((Trim(5, 15), Trim(20, 30)), 12)` →
    `((Trim(5, 11),), 1)`.
  - `test_mostly_covered`: `(10, 19)` against `(Trim(10, 15),)` is True (6 of 10). Against
    `(Trim(10, 14),)` it is False.
  - `test_trim_rejects_bad_ranges`: `Trim(5, 4)`, `Trim(-1, 2)` and `Trim(0, 1, kind="x")` raise
    `ValueError`.
  - `test_line_replace_keeps_trims`: `dataclasses.replace(line, placement=...)` keeps `trims` and
    `kept`. Uses the existing synthetic-line helper in core tests.

  In `test_project.py`:
  - `test_trims_round_trip`: save and load a site with one line carrying two trims (one with a
    reason) and one kept row. They compare equal field by field.
  - `test_trims_on_a_tape_only_site_save_as_the_track_schema`: `schema_version ==
    TRACK_SCHEMA_VERSION`.
  - `test_trims_past_the_end_are_clipped_on_load`: an edited JSON with a trim beyond `n_traces`
    loads clipped, and doesn't raise.
  - `test_no_trims_writes_no_key`: an entry without trims has no `"trims"` or `"kept"` key.
- [ ] **Step 2: Run them and see them fail.** Core command, `-k "trim"`. Expected: an ImportError,
  then failures.
- [ ] **Step 3: Implement** `trim.py`, then the `Line` fields and methods, then persistence.
  - `save_site`: `entry["trims"]` and `entry["kept"]` lists, written only when non-empty. The version
    rule becomes `has_gps or has_trims` → `TRACK_SCHEMA_VERSION`.
  - `load_site`: after `Line.open`, run `clip_trims` on both. Log a dropped count through the
    module's existing warning path. Pass the results through `dataclasses.replace`.
- [ ] **Step 4: Run them and see them pass.** Also run the whole `test_project.py`.
- [ ] **Step 5: Commit.** `feat(trim): a line's trims and kept rows, saved with the site (#241)`

### Task 2: The gate in core

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/model/gate.py`
- Modify: `packages/nsgeo-core/src/nsgeo/processing/base.py` (`Radargram`)
- Test: `packages/nsgeo-core/tests/test_gate.py` (new)

**Interfaces:**
- Consumes: `Line.kept_index()` (Task 1).
- Produces:
  - `Radargram.trace_index: np.ndarray | None = None`: the original trace number of each column.
    None means every trace, in order. It is validated to `shape == (n_traces,)` like `trace_x_m`.
  - `Radargram.compact(keep: np.ndarray) -> Radargram`: takes the columns `keep` (positions in the
    current record) from `data` and, when present, from `trace_x_m` and `trace_index`. It sets
    `trace_index` to the original numbers.
  - `Radargram.expanded(n_traces: int) -> Radargram`: full width, with `np.nan` in columns with no
    kept trace. `trace_x_m` is None, and `trace_index` is None.
  - `kept_radargram(line, profile, *, trace_x_m: np.ndarray | None = None, gap_m: float | None = None) -> Radargram`
    in `gate.py`:
    - `Radargram.from_profile(profile, trace_x_m=..., gap_m=...)`, then `.compact(line.kept_index())`.
    - When the line has trims and `trace_x_m` is None, it passes
      `trace_x_m = arange(n_traces) * dx_m` (the wheel's distance), so migration sees the trimmed
      stretch (Task 3).
    - For a line without trims, `trace_index` stays None, so a line without trims takes exactly
      today's path.

- [ ] **Step 1: Write the failing tests.**
  - `test_compact_keeps_original_numbers`: a 3×6 record, keep `[0, 1, 4, 5]` →
    `trace_index == [0, 1, 4, 5]`, and `data` columns match.
  - `test_compact_twice_composes`: compacting a compacted record keeps the original numbers.
  - `test_expanded_puts_nan_in_trimmed_columns`: the round trip `compact`→`expanded(6)` has NaN in
    columns 2–3 and the data elsewhere.
  - `test_trace_index_length_is_checked`: a mismatched length raises `ValueError`.
  - `test_kept_radargram_without_trims_is_today`: a line with no trims gives `trace_index is None`
    and the same data as `Radargram.from_profile`.
  - `test_kept_radargram_with_every_trace_trimmed`: `n_traces == 0` and no raise. `expanded` gives
    an all-NaN record.
  - `test_kept_radargram_tape_line_gets_wheel_distance`: a tape line with a trim has `trace_x_m`
    equal to `kept_index * dx_m`.
  - `test_every_step_preserves_trace_index`:
    - Run each registered step (`nsgeo.processing` registry) at its defaults on a compacted
      synthetic record with a velocity where needed.
    - Assert `out.trace_index` equals the input's. Steps keep the trace count (the `trace_stack`
      docstring says so); this pins it.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** If a step builds a new `Radargram` rather than `replace()`, make it keep
  `trace_index` (the last test finds any).
- [ ] **Step 4: Run them and see them pass.** Then run the whole core+pure suite once (about 11
  minutes).
- [ ] **Step 5: Commit.** `feat(trim): the gate: a line's record compacted to its kept traces (#241)`

### Task 3: Route every data product through the gate

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/session.py`: `source_radargram`, `line_zero`.
  - `packages/nsgeo-qgis/nsgeo_qgis/paraview_export.py`: `_zero_of`, `place_picks`.
  - `packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py`: `run`.
  - `packages/nsgeo-core/src/nsgeo/destagger/measure.py`: `_measure_axis`.
  - `packages/nsgeo-qgis/nsgeo_qgis/slices_engine.py`: `set_source` coordinates; `_start_task.work`;
    the placement fingerprint in `_placements` / `_without_label`.
  - `packages/nsgeo-core/src/nsgeo/slices/binning.py`: `PreparedLine` gains `trace_index`.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`: `_trace_box`.
  - `packages/nsgeo-core/src/nsgeo/processing/migration.py` and
    `packages/nsgeo-core/src/nsgeo/geometry/spacing.py`: `resample_even` takes forced gaps.
  - `packages/nsgeo-qgis/nsgeo_qgis/surfaces.py`: picks into surfaces, through `place_picks`.
- Test:
  - `packages/nsgeo-core/tests/test_spacing.py`, `test_gate.py`;
  - `packages/nsgeo-qgis/tests/pure/test_pure_gate_invariant.py` (new);
  - `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_products.py` (new; with a `real_data` part).

**Interfaces:**
- Consumes: `kept_radargram`, `Radargram.trace_index`, `Line.trace_coords_kept`,
  `Line.distance_along_kept`.
- Produces:
  - `PreparedLine.trace_index: np.ndarray | None = None`: original numbers per column.
  - `place_picks` maps `pick.trace` → column through it, and a pick on a trimmed trace is left out.
  - `resample_even(data, x_m, gap_m=None, *, gap_after: np.ndarray | None = None)`: `gap_after[i]`
    True forces step i→i+1 to be a gap whatever its length. `MigrateFk.apply` passes
    `np.diff(rg.trace_index) > 1` when `trace_index` is set.

- [ ] **Step 1: Write the failing tests.**
  - `test_pure_gate_invariant.py::test_no_product_reads_a_line_around_the_gate`:
    - Walk `nsgeo_qgis/` and `nsgeo/` source with `ast`. Find calls to `.load(` on a name or
      attribute ending in `line`, `read_samples(` and `Radargram.from_profile(`.
    - The allowed list is `nsgeo/model/gate.py`, `nsgeo/model/survey.py`, `nsgeo/io/`, and
      `nsgeo_qgis/loader.py` (the profile's background load, which hands its profiles to
      `session.set_profiles` → `source_radargram`).
    - It fails with the file:line of any other.
  - `test_spacing.py::test_resample_even_forced_gap`: two traces 1.7 cm apart with `gap_after=[True]`
    → zeros between, as for a long gap.
  - `test_plugin_trim_products.py`:
    - `test_source_radargram_is_compacted`: a line with `Trim(2, 4)` →
      `source_radargram(...).trace_index` lacks 2–4.
    - `test_slices_leave_out_trimmed_traces`: a two-line synthetic grid with a sentinel value
      (`1e9`) written in the trimmed columns of the raw record via the existing fake-profile helper.
      Assert `np.nanmax(cube) < 1e8`, with the same check on one section and one ParaView volume
      written to `tmp_path`.
    - `test_a_trim_edit_reprepares_slices`: changing a line's trims makes `placements_changed` true
      for its grid.
    - `test_place_picks_leaves_out_a_pick_on_a_trimmed_trace` and
      `test_place_picks_maps_through_trace_index` (the pick at trace 6 lands on `coords` of original
      trace 6).
    - `test_line_zero_ignores_trimmed_traces`: the sentinel columns don't move the first break.
    - `test_destagger_measure_ignores_trimmed_traces`.
    - `test_every_trace_trimmed_skips_the_line_in_slices`: the report names the line, and nothing
      raises.
    - `real_data`: `test_file016_trim_leaves_slices_without_spin_traces`.
      - Trim 355–421 on FILE__016.
      - Prepare its grid.
      - Assert the prepared line has `1714 - 67` columns and that its `trace_index` lacks 355–421.
- [ ] **Step 2: Run them and see them fail.** The invariant test should list today's bypasses:
  `line_zero`, `_zero_of`, `destagger_job`, the slices worker's `line.load()`. Paste that list into
  the report.
- [ ] **Step 3: Implement.**
  - `source_radargram` calls `kept_radargram`, with today's `trace_x_m`/`gap_m` rules.
  - Each bypass reads through the gate.
  - `set_source` uses `trace_coords_kept`; the worker builds `PreparedLine(trace_index=...)`.
  - The fingerprint includes `line.trims`.
  - `_trace_box` drops its own `left_out` subsetting and maps through `trace_index`.
  - Destagger measures on kept traces and kept distances.
- [ ] **Step 4: Run them and see them pass.** Run the touched QGIS files and their `-m real_data`
  tier, plus `test_plugin_slices_engine.py`, `test_plugin_paraview_export.py` and
  `test_plugin_surfaces.py`.
- [ ] **Step 5: Commit.** `feat(trim): every product reads a line through the gate (#241)`

### Task 4: A GPS carry, drawn by itself; Gap over, left-out traces and the squeezed band go

**Files:**
- Modify:
  - `packages/nsgeo-core/src/nsgeo/geometry/track.py`: `positions`. `gap_m` is read and ignored.
  - `packages/nsgeo-core/src/nsgeo/geometry/spacing.py`: `left_out` and `gap_m` go; `CARRY_RATIO`;
    `squeezed` stays for Task 6.
  - `packages/nsgeo-core/src/nsgeo/project.py`: `gap_m` is read and ignored, never written.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/trace_axis.py`: no `left_out`, no `left_out_between`.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py`: no squeezed band and no
    `(gap; traces … left out)` read-out. `(gap)` stays.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`: no Gap over column or bulk row.
    Spacing stays.
  - `packages/nsgeo-qgis/nsgeo_qgis/line_edit.py`: `TrackEdit` has no `gap_m`.
  - `packages/nsgeo-qgis/nsgeo_qgis/session.py`: `source_radargram` passes no `gap_m`.
  - `docs/guide/getting-started.md`: the Gap over and squeezed passage.
- Test:
  - `packages/nsgeo-core/tests/test_track.py`, `test_spacing.py`, `test_spacing_real_files.py`,
    `test_project.py`;
  - the QGIS files that test Gap over, left-out traces and the squeezed band:
    `test_plugin_edit_lines_gps.py`, `test_plugin_profile_true_distance.py`,
    `test_plugin_profile_view.py`.

**Interfaces:**
- Produces:
  - `TrackPlacement.positions` places a carry window's traces by the wheel from its first anchor.
  - `spacing.CARRY_RATIO = 2.0`.
  - `spacing.carry_windows(anchor_traces, anchor_xy, traces_per_metre, bridged) -> list[tuple[int, int]]`
    returns the (i, j) anchor-trace pairs that are carries (§6).
  - `gap_steps(distance, gap_m=None)` keeps its automatic factor for wheel slips. `left_out` and
    `TraceAxis.left_out_between` are deleted.

- [ ] **Step 1: Write the failing tests.**
  - `test_track.py::test_a_carry_window_is_placed_by_the_wheel`:
    - Synthetic anchors at traces 0, 20 (0.34 m on), 28 (2.44 m on: 8 traces over 2.1 m) and 48, at
      60 traces/m.
    - Traces 21–27 sit 1/60 m apart past trace 20, toward 28.
    - The step 27→28 is about 2.0 m, and it is the line's only `gap_steps` step.
  - `test_a_long_window_with_slip_is_not_a_carry`: a 20 m window whose wheel distance is 3% short is
    not a carry (ratio < 2).
  - `test_a_bridge_is_never_a_carry`: the same geometry across an RTK bridge is placed as today.
  - `test_a_wheelless_line_is_never_a_carry`: `traces_per_metre = 0` places as today.
  - `test_spacing_real_files.py`, real data, indices and counts only:
    - `test_file016_carry_places_its_traces_by_the_wheel`: no trace between anchors either side of
      trace 354 is more than 3 cm from its neighbour except one step ≥ 1.5 m.
    - Likewise `test_file028_both_carries`.
    - Re-measure and replace each existing left-out and gap-count test. Name each one in the report.
  - `test_project.py::test_gap_m_in_an_old_file_is_ignored`: it loads and isn't written back.
  - QGIS:
    - `test_profile_has_no_squeezed_band`;
    - `test_gap_readout_is_plain` (`{m:.2f} m along (gap)` over a carry);
    - `test_edit_lines_has_no_gap_over_column` (the column headers equal today's minus `Gap over (m)`).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - In `positions`, after the anchor interpolation, for each carry window from `carry_windows`:
    trace k in (i, j) sits at `anchor_i + (k − i) / tpm × unit(anchor_j − anchor_i)`.
  - Delete the Plan A pieces listed above, and their tests that no longer mean anything. List each
    deleted test in the report with a one-line reason.
  - The guide: a GPS carry is drawn empty where the cart was carried. The Gap over and squeezed text
    goes, and a sentence points to Trim traces for the spin.
- [ ] **Step 4: Run them and see them pass.** Run core+pure, plus the touched QGIS files and their
  `real_data` tier.
- [ ] **Step 5: Commit.** `feat(trim): a GPS carry is drawn empty by itself; Gap over and left-out traces go (#241, #134)`

### Task 5: The profile draws trims

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`: `_render` expands the compacted result.
    Picks on trimmed traces are greyed, and a click on a trimmed column picks nothing.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py`: `set_trimmed`, hatch, read-out.
  - `packages/nsgeo-core/src/nsgeo/render.py` or wherever `RadargramImage` lives: NaN-safe
    percentile; NaN pixels are transparent.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_trims.py` (new)

**Interfaces:**
- Consumes: `Radargram.expanded`, `Line.trims`.
- Produces: `ProfileView.set_trimmed(ranges: Sequence[tuple[int, int]]) -> None`. It paints
  `NO_DATA_HATCH` (`BDiagPattern`) over those trace columns at their drawn width, on tape and GPS
  lines alike, and drives the read-out text.

- [ ] **Step 1: Write the failing tests.**
  - `test_trimmed_columns_are_hatched_on_a_tape_line`: sample pixels in a trimmed column match the
    hatch colours, and pixels outside don't.
  - `test_trimmed_columns_are_hatched_on_a_gps_line`.
  - `test_readout_over_trimmed_traces`: exactly `(trimmed: traces 2–4)`, and `(trimmed: trace 7)`
    for a one-trace trim.
  - `test_display_gain_ignores_trimmed_traces`: the sentinel `1e9` in trimmed columns leaves the
    percentile limit unchanged.
  - `test_a_click_on_a_trimmed_column_picks_nothing` (pick mode on).
  - `test_a_pick_on_a_trimmed_trace_is_drawn_grey_and_comes_back_on_undo`: remove the trim, and the
    colour is back.
  - `test_every_trace_trimmed_shows_the_message`: `Every trace on this line is trimmed`.
  - `test_a_saved_velocity_fit_point_on_a_trimmed_trace_is_greyed_and_left_out_of_a_refit`: the
    fit's other points still draw. Undo restores it.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** `_render`:
  - `rg.expanded(line.n_traces)` when `rg.trace_index is not None`;
  - the distance check compares against `line.n_traces` after expansion;
  - `view.set_trimmed([(t.first, t.last) for t in line.trims])`.
- [ ] **Step 4: Run them and see them pass.** Also run `test_plugin_profile_view.py`,
  `test_plugin_profile_dock.py` and `test_plugin_profile_true_distance.py`.
- [ ] **Step 5: Commit.** `feat(trim): trimmed traces are hatched on the profile (#241)`

### Task 6: Finding the spin traces (core)

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/suggest.py`
- Test: `packages/nsgeo-core/tests/test_suggest.py`, `packages/nsgeo-core/tests/test_suggest_real_files.py`

**Interfaces:**
- Consumes: `nsgeo.io.read_dzx` marks (`DzxMark.scan`), `nsgeo.geometry.spacing.squeezed`.
- Produces:
  - `REPEAT_FACTOR = 0.35`, `REPEAT_MIN_TRACES = 10`, `REPEAT_BRIDGE = 2`, `MARK_SNAP = 3`.
  - `@dataclass(frozen=True) class Suggestion: first: int; last: int; reason: str`
  - `step_change(data: np.ndarray, skip_rows: int) -> np.ndarray`: per step i→i+1,
    `‖xᵢ₊₁ − xᵢ‖ / ‖xᵢ‖` on `data[skip_rows:]` with the mean trace removed. Its length is
    `n_traces − 1`.
  - `find_repeats(data: np.ndarray, *, skip_rows: int, marks: Sequence[int] = (), squeezed: Sequence[tuple[int, int]] = ()) -> list[Suggestion]`
  - The reasons are fixed copy:
    - `"{n} near-identical traces"`;
    - `"; operator marks at {a} and {b}"` or `"; operator mark at {a}"` when snapped;
    - `"squeezed by the GPS"` for a squeeze-only suggestion.
  - Trace ranges are the run's traces: a run of quiet steps i..j gives traces i..j+1.

- [ ] **Step 1: Write the failing tests.**
  - Synthetic, with a random field per trace plus a repeated block:
    - `test_ten_repeated_traces_are_found` and `test_nine_are_not` (`REPEAT_MIN_TRACES` boundary);
    - `test_a_bridge_of_two_loud_steps_merges` and `test_three_do_not`;
    - `test_edges_snap_to_a_mark_within_three` and `test_not_from_four_away`;
    - `test_a_squeeze_overlapping_merges_in`;
    - `test_a_squeeze_alone_is_its_own_suggestion`.
  - Real data, indices only:
    - `test_file016_spin` == `Suggestion(355, 421, ...)`, with a reason naming marks 354 and 421;
    - `test_file028_first_spin` covers 843–921;
    - `test_file011_pause` covers 31–42;
    - `test_file028_second_spin_reported`: assert only that at least one suggestion lies inside
      1264–1360, and record what it gives in the report.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - `skip_rows`: the caller passes the raw first break's row plus 10. A pure helper for that sits in
    the same module, from the existing first-break code.
  - Use the scratch measure in the spec §7.1 as the reference.
- [ ] **Step 4: Run them and see them pass.** If a constant has to change for the real tests to pass,
  change it in the module and in this plan's Global Constraints, and say so in the report.
- [ ] **Step 5: Commit.** `feat(trim): find repeating spin traces in a raw record (#241)`

### Task 7: Session trim edits and the suggestion service

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py`
- Create: `packages/nsgeo-qgis/nsgeo_qgis/suggestions.py` (background jobs and cache)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_session.py`

**Interfaces:**
- Consumes: Tasks 1, 2 and 6.
- Produces:
  - `Session.trim(key: str, trim: Trim) -> None`, `Session.keep(key: str, row: Trim) -> None`,
    `Session.undo_trim(key: str, index: int) -> None`, `Session.undo_keep(key: str, index: int) -> None`,
    `Session.move_trim(key: str, index: int, first: int, last: int) -> None`.
    - Each replaces the `Line` (`dataclasses.replace`), marks the site dirty and re-attaches the
      line's sources the way `set_travel_shift` does.
    - Each emits `trims_changed(key)` (new signal). The slice engine sees the fingerprint change from
      Task 3.
  - `SuggestionService(session)` with:
    - `request(keys: Sequence[str]) -> None`, run in the background;
    - `suggestions(key) -> list[Suggestion] | None`: None means not computed yet. It excludes ranges
      already trimmed and any `mostly_covered` by `line.kept`;
    - signal `ready(key)`.
  - The cache key is `(path, size, mtime_ns)`. The service never writes to the site.

- [ ] **Step 1: Write the failing tests.**
  - `test_trim_then_undo_restores_the_line`.
  - `test_keep_hides_a_suggestion_it_mostly_covers`.
  - `test_trim_marks_the_site_dirty_and_emits`.
  - `test_trims_survive_edit_lines`: a travel shift edit and Move to grid keep trims.
  - `test_suggestions_exclude_trimmed_ranges`.
  - `test_suggestions_are_cached_per_file`: a second request doesn't recompute (count calls through
    a patched `find_repeats`).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Reuse the plugin's existing background job runner, the one the loader
  and `stretch_jobs` use. Name the one you choose in the report.
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit.** `feat(trim): session trim edits and background suggestions (#241)`

### Task 8: Trim traces on the profile

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`: the button, the strip, one column per trace
    while on.
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py`: outlines, chips, handles, drag gestures, the
    read-out suffix.
  - `packages/nsgeo-qgis/nsgeo_qgis/plugin.py`: exclusivity with Pick and Velocity.
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/trim_strip.py` (the strip widget, after the velocity
  strip)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_mode.py`

**Interfaces:**
- Consumes: Task 7's session methods and `SuggestionService`; Task 5's `set_trimmed`.
- Produces:
  - `ProfileDock.trim_button` (checkable; enabled when a line, not a cut, is open);
  - `ProfileDock.trim_mode_changed(bool)` signal;
  - `ProfileView.set_trim_rows(rows: Sequence[TrimRow], selected: int | None)`, where
    `TrimRow(first, last, state)` and `state` is one of `suggested`, `trimmed` or `kept`;
  - signals `trim_dragged(first: int, last: int)` and
    `trim_edge_moved(index: int, first: int, last: int)`.

- [ ] **Step 1: Write the failing tests.**
  - `test_trim_traces_turns_pick_and_velocity_off`, and the reverse.
  - `test_a_gps_line_is_one_column_per_trace_while_on`:
    - while on, the axis has no `TraceAxis`;
    - after, it is restored;
    - `source_radargram(...).trace_x_m` is unchanged throughout. This is drawing only (D5).
  - `test_outlines_show_only_while_on`.
  - `test_strip_rows_and_copy`: the title, row states, buttons and foot text, verbatim; the count is
    `1 to check`, then `all decided`.
  - `test_trim_button_trims_and_undo_restores`.
  - `test_keep_moves_the_row_to_kept`.
  - `test_drag_on_clean_profile_trims_as_yours` (`Trimmed · Yours`).
  - `test_edge_drag_snaps_to_whole_traces_and_stops_at_a_neighbour`.
  - `test_selecting_a_row_scrolls_the_profile_to_it`.
  - `test_readout_suffix_over_a_suggestion`.
  - `test_time_cutoff_line_still_drags_while_trimming`.
  - `test_button_disabled_on_a_cut`.
  - `real_data`: `test_file016_suggestion_appears_and_trims`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - The strip sits where the velocity strip sits. The two never show together.
  - Outlines are dashed orange `#e08a00`, solid when selected, with 8 px handles. They are at least
    8 px wide on screen, as Plan A's band was.
- [ ] **Step 4: Run them and see them pass.** Also run `test_plugin_profile_dock.py`,
  `test_plugin_profile_view.py` and `test_plugin_velocity*.py`.
- [ ] **Step 5: Commit.** `feat(trim): Trim traces on the profile: suggestions, the strip, drags (#241)`

### Task 9: Survey badges and the map

**Files:**
- Modify:
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/survey_dock.py`: badges while trim mode is on.
  - `packages/nsgeo-qgis/nsgeo_qgis/layers.py`: the line layer is dashed over trims; a suggestion
    layer, or symbols, circles the open line's suggestions while on. Route `refill_lines`' and
    `refill_rtk_gaps`' `distance_along`/`end_runs` calls through `Line` (the inventory's bypass).
  - `packages/nsgeo-qgis/nsgeo_qgis/map_link.py`, only if vertex indexing changes. It must not: the
    line layer keeps one vertex per original trace.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_map.py`

**Interfaces:**
- Consumes: `trim_mode_changed`, `SuggestionService.ready`, `trims_changed`.

- [ ] **Step 1: Write the failing tests.**
  - `test_badges_count_undecided_while_on_and_vanish_when_off`.
  - `test_badge_reads_n_trimmed_when_all_decided`.
  - `test_badges_fill_in_for_the_grid_in_the_background`.
  - `test_trimmed_stretch_is_dashed_on_the_map`: the layer has a feature or part for 355–421 with
    the dashed style.
  - `test_suggestions_circled_only_while_on`.
  - `test_map_vertex_index_is_still_the_trace_index`: clicking the map at trace 600 sets the cursor
    to 600.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them and see them pass.** Also run `test_plugin_layers*.py`,
  `test_plugin_map_link*.py` and `test_plugin_survey_dock.py`.
- [ ] **Step 5: Commit.** `feat(trim): Survey badges and trims on the map (#241)`

### Task 10: The guide, the README and the walkthrough page

**Files:**
- Modify:
  - `docs/guide/getting-started.md`: a "Trimming traces" section after the Profile panel, in the
    guide's own plain style. It says what spin filler is, how to turn on Trim traces, read the
    outlines, use Trim, Keep and Undo and drag, what leaves where (the spec §5 table in words), and
    the field tip (wait about 15 s at each end of a carry; mark set-down and spin end).
  - `README.md`: the roadmap entry for M17c Plan C.
- Create: the walkthrough checks, per the SDD convention, from the spec §9's walkthrough list.

- [ ] **Step 1:** Write the guide section and the README row. No internal names.
- [ ] **Step 2:** Run the lint command. Then run core+pure once, and every QGIS file touched by Tasks
  3–9 with their `-m real_data` tier.
- [ ] **Step 3: Commit.** `docs(trim): the guide's Trimming traces section and the roadmap (#241)`
