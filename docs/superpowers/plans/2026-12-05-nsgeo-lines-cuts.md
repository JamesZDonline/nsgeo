# Lines cuts (#215) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every code task is written test-first with superpowers:test-driven-development: the failing test is run and seen to fail before any production code is written.

**Goal:** A cut shows, by default, the signed section read from the lines it crosses: one column per crossing, the slice preset without its display steps, and a smooth gain shared by every line of the grid's slice source. What the slice shows stays available as a second mode.

**Architecture:** The core gains a numpy-only module, `nsgeo.slices.lines_section`, that builds such a section from processed lines and a cut path: crossings, the column at each one, the shared gain, and the blend onto the drawn columns. The plugin gains `cut_lines.py`, which holds one grid's source lines processed without the display steps, together with their gain. `CutSections` gets a mode, `"lines"` or `"slice"`. In lines mode it builds the section from those lines instead of the cube, and it has nothing to solve. The Profile panel gets one toolbar toggle, *Section from: Lines | Slice*, and draws a lines cut the way it draws a line.

**Tech Stack:** Python 3, numpy (core); PyQt through `qgis.PyQt` (plugin); pytest on two tiers (core and pure in `.venv`, QGIS in `.venv-qgis`).

**Issue:** #215. The follow-up for per-cut processing is #281.

## Design (decided 2026-12-05; the owner's answers to the design batch)

What the issue asks for. A cut reads the lines it crosses, not the slice cube:

- signed amplitude;
- the slice preset's steps without AGC and the amplitude transforms;
- a shared smooth gain;
- a column at each crossing, blended between lines only for drawing.

The slice cube stays available as a second mode.

The owner's answers:

1. **The averaging window follows the angle.** A column averages the line's traces lying within 5 cm of the cut. At crossing angle θ, that is the traces within ±5 cm / sin θ of the crossing, measured along the line. The window is capped at half the grid's line spacing (`grid.default_spacing / 2`). A window holding no trace takes the trace nearest the crossing.
2. **Always blend between neighbouring crossings**, whatever the gap between them. The profile title says how many lines the cut crosses. Tick marks at the crossings are not in this PR.
3. **A cut that crosses no lines** shows a message in place of the section, pointing to Slice mode. Nothing falls back to the cube on its own. A cut crossing one line draws that one column. The first and last columns always reach half a line spacing past their crossings.
4. **Display steps left out:** `gain_agc`, `amp_abs`, `amp_square` and `amp_envelope`, wherever they sit in the preset. Every other step is kept, in its order. The Slices panel's Transform is ignored, so a lines cut is always signed. The steps used, and the steps left out, are written into the section's provenance, and so into every pick made on it.
5. **The shared gain** is computed over every line in the grid's slice source, meaning the lines the Slices panel's engine prepared for that grid. At each time on the section's axis, it is the RMS amplitude over all traces of those lines, smoothed with a 4 ns running mean. Every column is divided by it. The 4 ns smoothing and the 5 cm window are fixed constants, with no setting.
6. **A lines cut is drawn like a line.** It uses the Profile panel's own colour table and its Display gain (percentile) slider. The colour table combo is enabled for a lines cut. There is no fixed ±3 clip.
7. **The mode:** one toggle on the Profile panel's toolbar, *Section from: Lines | Slice*. It is shown only while a cut is on screen, applies to every cut, and is remembered between sessions the way "Show slice band" is. **Lines** is the default.
8. **A hover preview never processes lines**, just as it never builds a cube. Until a grid's lines are held, a preview says "Select {name} to read {grid}'s lines for it."
9. **No per-cut processing** in this PR (#281). The lines section is built as a plain `(nz, n)` array of signed values on the section's time axis, so that #281 can hand it to `cut_record` and a stack without reworking it.

Calls made while writing this plan. Check these:

- **The source rule does not change.** A lines cut reads the slice source of its grid as the Slices panel shows it (`CutSections.source_for`): the engine's preset, its prepared lines and its time axis `engine.z`. A cut on a grid the panel does not show still says "Show {grid} in the Slices panel". Whole site scope reads the grid's own engine, as cube mode does. Lines mode needs the engine prepared, but it never builds or holds a cube, so `TOO_BIG_TEXT` and the cube holding do not apply to it.
- **Drawn columns are cube mode's columns.** The section's `columns` are `section_columns(frame, path)`, half a cell apart, exactly as in cube mode. So `column_at`, `columns_at`, picks, the cursor and the map link work unchanged. Each drawn column is the linear blend, by distance along the cut, of the two crossing columns around it.
- **Where the lines are placed.** Crossings are found on each prepared line's own `coords` (`line.trace_coords_kept(frames)`, taken by the engine at preparation), converted to grid-local metres with `frame.to_local`. Those coordinates already carry placement, stretch-to-edges, destagger and trims (#3, #47, #159). Two kept traces either side of a trimmed run (`trace_index` jumps by more than one) are not joined, so a crossing is never found inside a trimmed stretch.
- **Clock.** Each processed line is resampled from its own time axis onto `engine.z`, with the same linear rule as `plan_line`. Time zero is never left out, so a lines section is on the same clock as the cube (`time_base_of(kept steps) == time_base_of(preset steps)`). Picks keep their times when the mode changes, and each column uses its own line's time zero. A level outside a line's record is NaN for that line, and is left out of the gain's RMS.
- **Reuse.** When the preset has no left-out step and the Transform is "none", the engine's prepared lines already are the lines this mode needs. They are used as they are, and nothing is processed again.
- **Held lines.** `cut_lines` holds one grid's processed lines at a time, keyed by `(id(engine), engine.preparation_generation, engine.choice, engine.z, kept steps)`. The engine moves `preparation_generation` on every re-preparation, including placement, trim and grid edits. The held lines are dropped when another grid's lines are read, when the key no longer holds, and when the site closes. They are processed on the GUI thread under a wait cursor when a lines cut is opened, as the cube build is now. Measured at about 40 ms a line, that is about 1 s for 24 lines.
- **Crossing angle** is taken between the cut's segment and the line's local segment at the crossing. A crossing found twice (on a cut vertex, by the two segments that meet there) is kept once. Crossings at the same distance from different lines (only possible for lines that cross each other, such as GPS lines) are averaged into one column.
- **Gain floor.** A level where the shared RMS is 0 (for example below a time cutoff) gives 0 in every column, never a division by zero.
- **Velocity.** Changing the velocity relabels a lines section and never rebuilds it, as in cube mode. `_relabel` writes the velocity into the block of the provenance that names the mode.

## Global Constraints

- The core stays numpy-only, with no Qt imports. `packages/nsgeo-core/tests/test_boundary.py` and `packages/nsgeo-qgis/tests/pure/test_plugin_boundary.py` must stay green.
- The plugin imports Qt only through `qgis.PyQt`.
- New public core names go into `nsgeo.slices.__all__`; `test_public_api.py` reads the public modules from the source (`tests/public_modules.py`), so nothing else lists them.
- Every slot connected to a signal, and every Qt-invoked override, guards its own body and reports through `_log`, never raises. Read the module docstrings of `cut_sections.py`, `profile_dock.py` and `slices_engine.py` before touching them.
- Module globals are patched where they are read (`cut_sections.py`'s docstring).
- A new `pyqtSignal` needs a `connect` in the package (`tests/pure/test_no_orphan_signals.py`).
- ruff and mypy as pinned in CI.

## Verification commands

- core + pure: `PYTHONDONTWRITEBYTECODE=1 <venv>/bin/python -m pytest packages/nsgeo-qgis/tests/pure packages/nsgeo-core/tests -q`
- qgis, narrow: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_cut_lines.py` (with `NSGEO_QGIS_PYTHON` set to the `.venv-qgis` interpreter when the worktree has none)
- qgis, cuts and profile: every `tests/qgis/test_*cut*.py` and `test_plugin_profile_dock*.py`; the whole tier runs on CI (QGIS 3.40, 3.44 and 4.x).
- lint: `ruff check . && ruff format --check .`; types: mypy as CI runs it.

Check the skip count: a real-data test that skips has validated nothing.

## Review Focus

1. **A cut at a shallow angle, and a near-parallel cut.** The window grows as 1 / sin θ and stops at half the line spacing. A cut parallel to the lines crosses none and says so (Task 1: `test_the_window_follows_the_angle_and_stops_at_half_a_spacing`; `test_a_cut_along_a_line_crosses_nothing`).
2. **Trimmed traces.** A cut through a trimmed stretch of a line finds no crossing there (Task 1: `test_no_crossing_inside_a_trimmed_run`).
3. **Placement.** A destaggered or stretched line is crossed where it is placed, not at its raw distance (Task 2: `test_a_moved_line_is_crossed_where_it_is_placed`).
4. **Clock and picks.** A pick made in Slice mode is drawn at the same time in Lines mode, and a lines pick records `"mode": "lines"` and its steps (Task 2: `test_a_pick_keeps_its_time_across_modes`).
5. **Relative strength survives.** Two lines of different strength keep their ratio after the shared gain, between lines and along them (Task 1: `test_the_shared_gain_keeps_relative_strength`).

---

### Task 1: The core: a section from lines at their crossings (`nsgeo.slices.lines_section`)

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/slices/lines_section.py`
- Modify: `packages/nsgeo-core/src/nsgeo/slices/__init__.py` (exports)
- Test: `packages/nsgeo-core/tests/test_slices_lines_section.py`

Public names, all pure numpy:

- `DISPLAY_STEPS: frozenset[str] = {"gain_agc", "amp_abs", "amp_square", "amp_envelope"}`, `WINDOW_M = 0.05`, `GAIN_SMOOTH_NS = 4.0`.
- `without_display_steps(steps) -> tuple[list[dict], list[str]]`: the kept step dicts in order, and the names left out in order.
- `@dataclass(frozen=True) Crossing`: `line: int` (index into the lines given), `distance_m` (along the cut), `trace: float` (fractional index into the line's kept traces), `along_m` (distance along the line's track), `sin_angle`.
- `crossings(path_local, tracks_local, trace_index=None) -> list[Crossing]`, sorted by distance. `tracks_local` is one `(n, 2)` array per line. A segment is not formed across a `trace_index` jump. Duplicates at a cut vertex are dropped.
- `window_m(sin_angle, spacing_m) -> float`: `min(WINDOW_M / sin_angle, spacing_m / 2)`, and `spacing_m / 2` at `sin_angle == 0`.
- `resample_onto(data, t0_ns, dt_ns, z) -> ndarray`: `(z.nz, n_traces)` float32, linear in time as `plan_line` does, NaN outside the record.
- `crossing_column(resampled, along_m_per_trace, crossing, half_window_m) -> ndarray`: `(nz,)`, the mean of the traces within the window, else the nearest trace.
- `shared_gain(resampled_lines, dz_ns, smooth_ns=GAIN_SMOOTH_NS) -> ndarray`: `(nz,)`. The RMS over every finite sample of every line at each level, then a centred running mean over `max(1, round(smooth_ns / dz_ns))` levels, normalised at the ends.
- `blend_columns(crossing_distances, columns, drawn_distances, reach_m) -> ndarray`: `(nz, n_drawn)`. Linear between neighbouring crossings. The end column is held out to `reach_m` past the first and last crossing. NaN beyond that. Crossings at one distance are averaged first.
- `lines_section(path_local, drawn_distances, lines, z, spacing_m) -> LinesSection`, where `lines` are `(local track, trace_index, resampled data)` triples on `z` and the gain comes from the caller. Returns `values` `(nz, n_drawn)`, `crossings`, `crossed` (line indices), and `gain`. It raises nothing for zero crossings: `crossed` is empty and `values` is all NaN.

Steps:

- [ ] Write the failing tests and run them (they fail on import):
  - `test_without_display_steps_keeps_order_and_names_what_it_left_out`: a preset `[time_zero, bandpass, gain_agc, background_mean, amp_square]` keeps `[time_zero, bandpass, background_mean]` and names `["gain_agc", "amp_square"]`.
  - `test_a_perpendicular_cut_crosses_each_line_once_at_its_distance`: three straight lines 0.5 m apart along y, and a cut along x, give three crossings at the right distances with `sin_angle == 1`.
  - `test_the_window_follows_the_angle_and_stops_at_half_a_spacing`: 90° gives 0.05, 30° gives 0.10, 3° gives 0.25 at a 0.5 m spacing.
  - `test_a_cut_along_a_line_crosses_nothing`, and `test_a_polyline_vertex_on_a_line_counts_once`.
  - `test_no_crossing_inside_a_trimmed_run`: a line with `trace_index` `[0..9, 30..39]` crossed at trace 20 finds nothing.
  - `test_the_column_averages_the_window_or_takes_the_nearest_trace`.
  - `test_resample_onto_matches_the_cubes_rule`: the same values as `plan_line` and `resample_window` for one line, and NaN outside the record.
  - `test_the_shared_gain_keeps_relative_strength`: two lines, one at twice the amplitude of the other. After division by the shared gain the ratio is still 2, and every level of a constant-RMS input comes out with RMS 1.
  - `test_a_level_with_no_energy_gives_zero_not_nan`.
  - `test_blend_is_linear_between_crossings_and_held_half_a_spacing_past_the_ends`, `test_one_crossing_draws_one_column_half_a_spacing_wide`, and `test_crossings_at_one_distance_are_averaged`.
  - `test_uneven_crossings_blend_by_distance` (bunched and far-apart crossings on one cut).
- [ ] Implement `lines_section.py` and the exports. Run the core and pure tiers green, then ruff and mypy.
- [ ] Commit: `Core: a section from lines at their crossings, with a shared gain (#215)`.

### Task 2: Lines mode in `CutSections` (`cut_lines.py`)

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/cut_lines.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/cut_sections.py`, `cut_section_data.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_cut_lines.py`; existing cut tests that check cube behaviour pin Slice mode.

What changes:

- `cut_section_data.CutSection` gains `mode: str = "slice"` and `crossed: int = 0`. Lines sections set `mode="lines"`, `method="lines"`, `standing_in=False`, `solved=(nz, nz)`, and `source.unipolar=False`.
- `cut_lines.LinesHolding` processes and holds one grid's lines:
  - `lines_for(engine, *, read: bool) -> HeldLines | None | str`. It returns None when nothing is held and `read` is False (a preview), and a reason string when processing failed.
  - Each source line is read with `line_record`, run through `StepStack.from_dicts(kept)`, and resampled onto `engine.z`. The engine's prepared lines are reused when nothing is left out.
  - It keeps each line's local track and `trace_index`, the shared gain, the kept and left-out step names, and the key described in the Design.
  - `drop()` lets go of the held lines.
- `CutSections` gains `MODES = ("lines", "slice")`, a `mode` attribute (constructor default `"lines"`) and `set_mode(mode)`. `set_mode` drops the cache, stops a solve and announces every cached or waiting cut.
  - `section()` branches after `source_for`: lines mode calls `_lines_section`, and slice mode is today's path unchanged.
  - The lines fingerprint is `("lines", id(engine), engine.preparation_generation, engine.choice, engine.frame, engine.z, kept steps, cut vertices, grid geometry)`. The slice finish settings and `cube_generation` are not in it, so a change of interpolation does not redraw a lines cut.
  - `_on_inputs_changed` handles waiting reasons `"lines"` (a preview with nothing held) and `"lines_failed"` with the same announce-when-ready rule as `"cube"` and `"failed"`. It drops the held lines when the site closes or their key no longer holds.
- New texts: `NO_LINES_TEXT = "Select {name} to read {grid}'s lines for it."`, `NO_CROSSING_TEXT = "{name} crosses none of {grid}'s lines. Choose Slice in Section from to see what the slice shows."` (it gives no reason: a cut past the lines' ends crosses none either, review of the PR) and `LINES_FAILED_TEXT = "{grid}'s lines could not be read for this cut: {reason}"`.
- Provenance for a lines section: `{"kind": "cut", "mode": "lines", "cut_id", "cut_name", "grid_id", "scope", "lines": {"preset", "steps": kept, "left_out": [titles], "crossed": [line keys], "window_m": 0.05, "gain": {"kind": "shared_rms", "over": "slice source", "lines": N, "smooth_ns": 4.0}, "velocity"}, "time_base", "resolution": {"cell", "dz_ns"}}`. Slice provenance gains `"mode": "slice"`, and nothing else in it changes.

Steps:

- [ ] Write the failing tests (`test_plugin_cut_lines.py`, using the `shown` fixtures of `test_plugin_cut_sections.py`) and run them:
  - `test_lines_is_the_default_mode_and_builds_no_cube`
  - `test_a_lines_section_matches_the_core_on_the_prepared_lines`
  - `test_display_steps_and_the_transform_are_left_out`: with a preset ending in AGC and an envelope Transform, the values are signed and equal the core built on the AGC-free preset.
  - `test_a_cut_across_no_line_says_so`
  - `test_a_preview_never_reads_lines_and_is_announced_once_they_are_held`
  - `test_a_moved_line_is_crossed_where_it_is_placed` (a destagger edit re-prepares, and the crossing moves)
  - `test_a_pick_keeps_its_time_across_modes`, `test_lines_provenance_names_the_steps_left_out_and_the_gain`
  - `test_set_mode_redraws_open_cuts_and_stops_a_solve`
  - `test_interpolation_changes_do_not_redraw_a_lines_cut`
  - `test_held_lines_go_with_the_site_and_when_another_grid_is_read`
  - `test_a_line_that_cannot_be_processed_says_why_and_logs_it`
- [ ] Pin Slice mode where existing tests check cube behaviour. `test_plugin_cut_sections.py` and `test_plugin_cut_refine.py` construct `CutSections(..., mode="slice")`. Plugin-level cut tests pin it through the profile settings door. Then run all of them green with no other change.
- [ ] Implement. Run the cut and profile tests green, then ruff and mypy.
- [ ] Commit: `Cuts: a lines mode reading the lines a cut crosses, the default (#215)`.

### Task 3: The Profile panel: the *Section from* toggle and drawing a lines cut like a line

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`, `plugin.py` (wiring only, if needed)
- Modify: `docs/guide/getting-started.md` (its cuts section), and the README's roadmap and feature lines
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_cut.py` (extend)

What changes:

- A `QComboBox` or two-button group *Section from: Lines | Slice* on the toolbar, visible only while a cut is on screen. It is remembered as `CUT_MODE_KEY` through `profile_settings()`, defaults to Lines, and a stored value that is not one of the two reads as Lines. `set_cut_sections` applies the remembered mode, and a change calls `sections.set_mode` and stores it.
- `_draw_cut` draws a lines section with `self.colormap_name` and `unipolar=False`. `_set_cut_chrome` enables the colour table combo for a lines cut, and the palette tip applies to Slice mode only. A colour table change redraws an open lines cut.
- The title for a lines cut reads `… · {length} m · lines, {n} crossed`, from `section.crossed`.

Steps:

- [ ] Write the failing tests and run them:
  - `test_the_toggle_shows_only_for_a_cut_and_defaults_to_lines`
  - `test_the_mode_is_remembered`
  - `test_switching_to_slice_redraws_the_open_cut_from_the_cube`
  - `test_a_lines_cut_uses_the_profiles_colour_table_and_display_gain`
  - `test_the_title_counts_the_lines_crossed`
  - `test_a_slice_cut_still_uses_the_slices_palette`
- [ ] Implement. Update the user guide's cuts section: the two modes, what Lines does and leaves out, and the no-crossing message. Run the profile and cut tests green.
- [ ] Commit: `Profile: Section from Lines or Slice, and a lines cut drawn like a line (#215)`.

### Task 4: Verification, walkthrough notes and the PR (human gate on the walkthrough)

- [ ] Run the core and pure tiers, and the QGIS tier for cuts, profile, map link and picks, locally. Record the counts and skips.
- [ ] Measure the first lines-cut open on Sunnyside G1 (lines processed, gain) and a repeat open, offscreen, and record both in `cut_lines.py`'s docstring as the cut modules do.
- [ ] Write `/home/jameszd/Documents/GitHub/firstmate/data/cut-wiggle/walkthrough.md`: numbered steps on a copy of `~/nsgeo-pr259-walk/Sunnyside.orig` (G1/G2, lines 0.5 m apart) comparing a lines cut with Slice mode, each with what to do and what to expect.
- [ ] Open the PR: "Fixes #215", what changed, and the design answers it follows. CI must be green on every required job, including QGIS 3.40 and 4.x.

## Follow-ups (not in this plan)

- #281: a lines cut has its own processing steps (per-cut processing).
- Tick marks on a lines section at each crossing (owner's Q1 answer: not in this PR).
- #178: each line processed with its own steps. When it lands, a lines cut can take each column from its own line's steps.
- #169: a lines cut skips the minimum-curvature wait, but Slice mode's solve is unchanged.
