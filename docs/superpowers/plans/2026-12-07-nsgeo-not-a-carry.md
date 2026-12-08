# Not a carry (#263) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In Trim traces, each GPS carry is a row with **Not a carry**; rejecting one places its
traces by the GPS with no gap anywhere, and **Undo** puts the carry back.

**Architecture:**
- **Core placement:** `TrackPlacement` gains `not_carries`, the anchor-trace pairs of rejected
  carries. `positions` skips them when placing carries by the wheel. A new `carries(header)` lists
  every carry window with its distances and whether it is rejected. The site file saves the pairs.
- **Core gaps:** `Line.gap_flags()` is the one source of a line's gap flags: `gap_steps` over the
  walked distance, with the steps of every rejected carry cleared. `measuring_axis`, `ruled` and
  the wheel helpers take those flags instead of running `gap_steps` themselves.
- **Plugin:** `SiteSession.set_not_a_carry` edits the placement as a destagger change does. The
  profile dock draws with `line.gap_flags()`, and the trim strip lists carry rows.

**Tech Stack:** Python 3.9+, numpy (core is numpy-only), PyQt via QGIS for the plugin, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-nsgeo-not-a-carry-design.md` (approved 2026-12-07).
Read it first; this plan argues from it.

## Global Constraints

- **Before Task 1 (controller):**
  - Link every entry of the main checkout's `packages/nsgeo-core/tests/data/local/` into this
    worktree's, or every real-data test silently skips.
  - Make `.venv-tools` (ruff, mypy) as the laptop memory note says. Never commit it or the data
    links.
- **Privacy:** no real coordinate and no site name in any committed file, test, docstring, commit
  message or report. Real-data tests assert only file names, trace numbers, counts and flags.
  Synthetic GPS uses the existing made-up place (`tests/dzg_data.py`, `plugin_testing`).
- **Nothing changes without a rejection.** For every line with no `not_carries`, positions, gap
  flags, measuring axes, ruled lines and drawings are exactly what they are on main.
- **A saved pair that is not a carry window of the line changes nothing** (spec, Saved): not its
  positions, not its gap flags, and it gets no row.
- **No schema bump.** `not_carries` is written only when non-empty, in the track entry, in the
  schema GPS lines already save in.
- **Copy, verbatim:**
  - Row titles: `Carry · GPS`, `Not a carry · GPS` (states `carry`, `not_carry`; kind `gps`).
  - Button: `Not a carry`; tooltip: `The cart was not carried here: place these traces by the GPS, with no gap`.
  - A rejected row's button: `Undo` (the existing one).
  - Reason: `GPS {gps:.2f} m, wheel {wheel:.2f} m` (my call: two decimals, since a false carry's
    wheel distance is often 0.03 m and one decimal would read 0.0 m).
  - Range: the existing `traces {first}–{last}`, with the window's two anchor traces.
  - Session refusals: `{stem} is not a GPS line` (as `set_travel_shift`), and
    `traces {first}–{last} are not a carry of {stem}`.
- **Platforms and tools** (commands from the worktree root):
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`.
    - Add `-m real_data` for that tier.
    - **Never run the whole QGIS tier.**
  - Lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
  - Types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
  - CI runs the QGIS tier under `QT_QPA_PLATFORM=offscreen` with smaller fonts than the laptop.
    Never assert on pixel sizes.
- **Git:**
  - Add files by name. Never bare `git stash`.
  - Commit messages are in the style of `git log`, end with `(#263)`, and carry
    `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Commit with `git -c user.name=JamesZDonline -c user.email=jameszim.dau@gmail.com`.
  - Do not push.

## Review Focus

1. **A saved pair that is not (or no longer) a carry window**, e.g. a hand-edited file or a pair
   over a bridge. Positions, gap flags and rows are as if it were not saved; nothing raises. Tests
   in Tasks 1 and 2.
2. **Carries back to back** (survey 1 has a line with three in a row). Rejecting the middle one
   clears only its own steps; its neighbours stay carries and stay gaps. Test in Task 2.
3. **Carry rows interleaved with trim rows in the strip.** The view's outlines hold trim rows only,
   so a click on an outline, or an edge drag, must reach the right trim, not the row at the same
   index in the strip. Test in Task 4.
4. **A trim inside or beside a rejected window.** Rejecting and undoing the carry leave the line's
   trims and kept rows as they were. Test in Task 3.
5. **A GPS line on Even with a carry.** Rows still show; rejecting moves the traces on the map;
   the profile stays one column per trace. Test in Task 4.

---

### Task 1: Rejected carries on the GPS placement

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/track.py` (`Carry`, `TrackPlacement.not_carries`, `TrackPlacement.carries`, `_place_carries`); export `Carry` from `nsgeo.geometry`
- Modify: `packages/nsgeo-core/src/nsgeo/project.py` (`_placement_to_dict`, `_placement_from_dict`)
- Test: `packages/nsgeo-core/tests/test_track.py`, `packages/nsgeo-core/tests/test_project.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Carry: first: int; last: int; gps_m: float; wheel_m: float; rejected: bool`: one carry window, between the anchors at traces `first` and `last`.
  - `TrackPlacement.not_carries: tuple[tuple[int, int], ...] = ()`, the last field. `__post_init__` stores it sorted with duplicates dropped. It raises `ValueError("a rejected carry needs two trace numbers, the first below the second")` for a pair that is not two ints (bools refused) with first < last.
  - `TrackPlacement.carries(header: DztHeader) -> tuple[Carry, ...]`: every window `carry_windows` marks, in trace order. `gps_m` is the anchor-to-anchor distance and `wheel_m` is `(last - first) / traces_per_metre`. `rejected` is True when `(first, last)` is in `not_carries`. Returns `()` for a line with no wheel.
  - Site file: the track entry's `not_carries: [[first, last], ...]`, written only when non-empty.

- [ ] **Step 1: Write the failing tests** in `test_track.py`, using `_carry_track` (window 20–28: 8 traces, 2.1 m of GPS):
  - `test_carries_lists_each_window_with_its_distances`: `carries(header)` at 60 traces/m is `(Carry(20, 28, ≈2.10, ≈8/60, False),)` (`pytest.approx` on the floats).
  - `test_a_rejected_carry_is_placed_evenly_between_its_fixes`: with `not_carries=((20, 28),)`, `positions(49, header)[k]` is `(0.34 + (k - 20) / 8 * 2.1, 0)` for k in 21..27. `carries(header)[0].rejected` is True. Traces outside 21..27 are where the unrejected track puts them.
  - `test_a_saved_pair_that_is_not_a_carry_changes_nothing`: `not_carries=((0, 20),)` and `((20, 24),)` give the same `positions` as none, and `carries` lists `(20, 28)` unrejected. Repeat on the bridge track of `test_a_bridge_is_never_a_carry` with `((20, 28),)`.
  - `test_not_carries_are_sorted_and_checked`: `((28, 48), (20, 28), (20, 28))` stores `((20, 28), (28, 48))`. `((28, 20),)`, `((20, 20),)`, `((20,),)`, `((20.0, 28),)` and `((True, 28),)` raise the message above.
  - `test_a_wheelless_line_lists_no_carries`: header at 0 traces/m gives `()`.
- [ ] **Step 2: Write the failing tests** in `test_project.py`:
  - `test_not_carries_round_trip_and_are_saved_only_when_set`: after a save and load, a GPS line with `not_carries=((20, 28),)` comes back with it. The saved JSON's track entry holds `"not_carries": [[20, 28]]`. A line with none has no `not_carries` key. Both save at `TRACK_SCHEMA_VERSION`.
  - `test_an_ill_formed_not_carries_entry_refuses_the_file`: `[[28, 20]]` and `[["a", 28]]` in a saved file raise `ProjectError` matching `invalid placement for line`.
- [ ] **Step 3: Run them to see them fail.** Run: core + pure command with `-k "carr or not_carries"`. Expected: FAIL (no `Carry`, unknown field).
- [ ] **Step 4: Implement.**
  - Build `carries` on `carry_windows`, which keeps its signature.
  - `_place_carries` places by the wheel only the carries that are not rejected. A rejected window keeps `np.interp`'s even placement, which `positions` has already set.
  - In `project.py`, write the pairs as lists and read them back as tuples of `int(...)`. Validation stays in `TrackPlacement`, so the existing `except ... ValueError` around `_placement_from_dict` turns a bad entry into `ProjectError`.
- [ ] **Step 5: Run the tests.** Expected: PASS. Then the whole core + pure suite, lint and types: all pass.
- [ ] **Step 6: Commit** `track.py`, `geometry/__init__.py`, `project.py` and both test files: `Not a carry: a GPS placement remembers the carries rejected, and places them by the GPS (#263)`.

### Task 2: One source of a line's gap flags

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line.gap_flags`, `measuring_axis`, `ruled`)
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/spacing.py` (`wheel_with_carries`), `packages/nsgeo-core/src/nsgeo/geometry/ruled.py` (`wheel_on_ruler`)
- Test: `packages/nsgeo-core/tests/test_survey.py`, `test_measuring_axis.py`, `test_ruled.py`, `test_spacing.py`; new `packages/nsgeo-core/tests/test_not_a_carry_real_files.py` (`real_data`)

**Interfaces:**
- Consumes: `TrackPlacement.carries`, `Carry` (Task 1).
- Produces:
  - `Line.gap_flags() -> np.ndarray`: bool, shape `(n_traces - 1,)`.
    - A GPS line: `gap_steps(self.distance_along())`, with `flags[c.first:c.last] = False` for every `c` in `placement.carries(header)` that is `rejected`. Clamp to the array.
    - Any other line: all False.
    - Raises `ValueError` where `distance_along()` does.
  - `wheel_with_carries(distance, traces_per_metre, gaps=None)`. `gaps` is the distance's gap flags; None works them out with `gap_steps`, as today. Raises `ValueError` for flags of the wrong shape.
  - `wheel_on_ruler(walked, ruled, traces_per_metre, gaps=None)`: passes `gaps` through.
  - `measuring_axis()` uses `self.gap_flags()`, both for the wheel and on its `by_gps` branch. `ruled()` takes its carries from `self.gap_flags()` (Even stays all False).

- [ ] **Step 1: Write the failing tests.**
  - `test_survey.py::test_gap_flags_clear_a_rejected_carry_even_when_its_steps_stay_long`: a `Line` on `_carry_track`'s fixes (60 traces/m, 49 traces).
    - Without rejections, `gap_flags()` equals `gap_steps(distance_along())`, and step 27 is a gap.
    - With `((20, 28),)`, `gap_flags()` is all False, though `gap_steps(distance_along())` still flags steps 20–27: each is about 0.26 m against a usual step of about 0.017 m.
  - `test_survey.py::test_rejecting_one_of_two_carries_in_a_row_clears_only_its_own_steps`: anchors at 0, 20, 22, 24, 44 on the x axis.
    - Windows 20–22 and 22–24 each cover 2 traces over 1.0 m; the rest walk 1/60 m a trace.
    - With `((20, 22),)`, steps 20–21 are not gaps and step 23 still is.
  - `test_survey.py::test_a_saved_pair_over_no_carry_keeps_the_gap_flags`: `((0, 20),)` gives the same `gap_flags()` as none.
  - `test_measuring_axis.py::test_a_rejected_carry_is_no_break`: with `((20, 28),)`, `measuring_axis().carries` is all False and its metres step `1/60` throughout.
  - `test_ruled.py::test_a_rejected_carry_is_no_carry_on_the_ruler`: a GPS line in a grid it runs along, with the same carry rejected. `ruled(grid).carries` is all False. Without the rejection, they equal `gap_steps(distance_along())`.
  - `test_spacing.py::test_wheel_with_carries_takes_given_flags`: given all-False flags, every step is `1/tpm`. Flags of length n raise `ValueError`.
  - `test_not_a_carry_real_files.py` (skips without `GRID2_LINES` / `GPS_LINES`):
    - `test_every_line_without_rejections_keeps_its_gap_flags`: for every line of both surveys, `gap_flags()` equals `gap_steps(distance_along())`.
    - `test_rejecting_file_026s_two_carries_closes_both_gaps`:
      - Survey 2's FILE__026 lists carries (1495, 1497) and (1498, 1500).
      - After both are rejected, `gap_flags()[1495:1500]`, `measuring_axis().carries[1495:1500]` and the ruled line's carries there (when it has a ruler) are all False.
      - `gap_steps(distance_along())[1495:1500]` still has a True, which shows the clearing is what closes them.
      - Build the line as `test_spacing_real_files.py` does, with `local_xy`, and set `not_carries` with `dataclasses.replace`.
- [ ] **Step 2: Run them to see them fail.** Core + pure command with `-k "rejected or given_flags or saved_pair or file_026 or without_rejections"`, plus `-m real_data` for the new file. Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces above. Update the docstrings that say carries come from `gap_steps` of the walked distance so they name `gap_flags`.
- [ ] **Step 4: Run the tests**, the whole core + pure suite, the core real-data tier (`-m real_data`), lint and types. Expected: all pass.
- [ ] **Step 5: Commit** the files above: `Not a carry: a line's gap flags leave out its rejected carries, for every drawing and measure (#263)`.

### Task 3: The session's edit, and the profile drawn with the line's flags

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py` (`set_not_a_carry`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (`_true_distance_axis`, `_wheel_distance`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_session.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_mode.py`

**Interfaces:**
- Consumes: `TrackPlacement.not_carries`, `TrackPlacement.carries`, `Line.gap_flags`, `wheel_with_carries(..., gaps)`, `wheel_on_ruler(..., gaps)` (Tasks 1–2).
- Produces: `SiteSession.set_not_a_carry(key: str, first: int, last: int, rejected: bool) -> None`.
  - Unknown key: `KeyError`. A tape line: `ValueError("{stem} is not a GPS line")`.
  - Rejecting a pair that is not a carry of the line: `ValueError("traces {first}–{last} are not a carry of {stem}")`.
  - Un-rejecting a pair that is not saved: a no-op.
  - A no-op emits nothing and leaves the site clean.
  - Otherwise it does what `set_travel_shift` does: replace the placement, mark the site dirty, `_reattach_gps_sources`, then `lines_changed`, then `stack_changed` for each re-attached key.

- [ ] **Step 1: Write the failing tests** in `test_plugin_trim_session.py`. Build the carried line as `test_plugin_trim_mode._carried` does (carry 39–40); move that helper into `plugin_testing` if both files need it.
  - `test_not_a_carry_is_one_change_and_undo_puts_it_back`:
    - `set_not_a_carry(key, 39, 40, True)` emits `lines_changed` once, marks the site dirty, and stores `((39, 40),)`.
    - Called again, it emits nothing.
    - `(..., False)` restores `()`.
  - `test_not_a_carry_refuses_a_tape_line_an_unknown_key_and_a_non_carry`: the three errors above, with the site untouched.
  - `test_not_a_carry_leaves_trims_and_kept_rows_alone`: after a trim at 41–45 and a kept row at 30–38, rejecting and then un-rejecting leaves `line.trims` and `line.kept` equal to before.
  - `test_a_pick_on_a_gps_line_follows_a_rejected_carry`: mirror `test_plugin_session.py::test_a_pick_on_a_gps_line_follows_its_destagger`, with a pick at trace 39. Its `distance_m` changes after the rejection and comes back after the undo.
- [ ] **Step 2: Write the failing test** in `test_plugin_trim_mode.py`, `test_a_rejected_carry_is_drawn_with_no_gap`, on `_carried`:
  - After `set_not_a_carry(key, 39, 40, True)`, the view's `transform.axis.gaps` holds no True at true distance.
  - It holds none with Trim traces on either, where the wheel axis steps `1/TPM` everywhere.
  - Undo brings back the gap at step 39 in both drawings.
- [ ] **Step 3: Run them to see them fail.** QGIS command on the two files. Expected: FAIL.
- [ ] **Step 4: Implement.**
  - `set_not_a_carry` follows `set_travel_shift`'s shape and checks. Find the carry with `placement.carries(line.header)`.
  - In the dock, `_true_distance_axis` builds the off-ruler axis with `gaps=line.gap_flags()`.
  - `_wheel_distance` passes `line.gap_flags()` to `wheel_on_ruler` and to `wheel_with_carries`.
  - On the ruler, the axis already takes `ruled.carries`, which Task 2 made right.
- [ ] **Step 5: Run the two files**, then every QGIS file this task's code reaches, one by one: `test_plugin_trim_products.py`, `test_plugin_profile_trims.py`, `test_plugin_profile_shared_ruler.py`, `test_plugin_session_gps_grids.py`, `test_plugin_edit_lines_gps.py`. Expected: all pass.
- [ ] **Step 6: Commit**: `Not a carry: the session's edit, and the profile drawn with the line's gap flags (#263)`.

### Task 4: Carry rows in the trim strip, and the guide

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/trim_strip.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (`_trim_entries_for`, `_refresh_trim_rows`, the view-index mapping, the new handler, `_on_undo_requested`)
- Modify: `docs/guide/getting-started.md` (Trimming traces)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_mode.py`, and the strip's own tests wherever `StripRow`/`swatch` are tested today

**Interfaces:**
- Consumes: `TrackPlacement.carries`, `SiteSession.set_not_a_carry` (Tasks 1, 3).
- Produces, in `trim_strip.py`:
  - `STATE_NAMES` gains `carry: "Carry"` and `not_carry: "Not a carry"`. `KIND_NAMES` gains `gps: "GPS"`.
  - `NOT_A_CARRY_BUTTON = "Not a carry"`, with its tooltip in `BUTTON_TIPS`.
  - `CARRY_REASON = "GPS {gps:.2f} m, wheel {wheel:.2f} m"`.
  - `TrimStrip.not_a_carry_requested = pyqtSignal(int)`.
  - Row buttons: `carry` gets `(NOT_A_CARRY_BUTTON,)` and `suggested` keeps its two. Every other state, `not_carry` included, gets `Undo`.
  - `swatch("carry")` is drawn as `swatch("trimmed")` (the no-data hatch). `swatch("not_carry")` is plain, as a kept row's.
  - `count_text` is unchanged: it counts only `suggested`.

- [ ] **Step 1: Write the failing tests** in `test_plugin_trim_mode.py`, on `_carried` with Trim traces on:
  - `test_a_carry_is_a_row_with_not_a_carry`: the strip holds a row `Carry · GPS`, `traces 39–40`, with reason `GPS 2.10 m, wheel 0.0x m` (built from `CARRY_REASON` with the line's own values) and one button, `Not a carry`, with the tooltip.
    - The header's count is what it is without the carry row.
    - The view's `set_trim_rows` rows hold no row at 39–40.
  - `test_not_a_carry_then_undo`:
    - Clicking `Not a carry` stores `((39, 40),)`, and the row becomes `Not a carry · GPS` with `Undo`.
    - Clicking `Undo` stores `()`, and the row is `Carry · GPS` again.
  - `test_selecting_a_carry_row_scrolls_to_it_and_outlines_nothing`: after a strip row click on the carry, `view.show_traces` was called with `(39, 40)`, and the view's selected outline is None.
  - `test_outline_clicks_and_drags_reach_the_right_trim_past_a_carry_row`:
    - Trim 41–45 and 50–55 by hand, so the strip reads carry, trim, trim.
    - Clicking the outline of 50–55 selects the strip row 50–55.
    - Dragging that outline's right edge to 57 moves the trim 50–55, not 41–45.
  - `test_an_even_line_lists_its_carry_and_draws_one_column_per_trace`:
    - On `_carried(even=True)`, the carry row shows.
    - After `Not a carry`, `line.trace_coords(...)` for traces 39–40 differ from before.
    - The view's axis is still None (one column per trace).
  - `test_a_tape_line_has_no_carry_rows`.
- [ ] **Step 2: Run them to see them fail.** QGIS command on the file. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `_trim_entries_for` adds an entry per `placement.carries(line.header)` for a GPS line: state `not_carry` if rejected, else `carry`; kind `gps`; `origin=(c.first, c.last)`.
  - `_refresh_trim_rows` gives the view only the trim, kept and suggested entries. It keeps a list mapping each view row to its entry index, and maps the selected entry to its view row (None for a carry row).
  - `_on_trim_row_clicked` and `_on_trim_edge_moved` map the view's index back through that list before `_trim_entry`.
  - Connect `not_a_carry_requested` to a handler that calls `set_not_a_carry(key, *origin, True)` through `_trim_edit`.
  - `_on_undo_requested` on a `not_carry` row calls `set_not_a_carry(key, *origin, False)`.
  - The carry kind's rows never reach `trim`, `keep` or `move_trim`.
- [ ] **Step 4: Update the guide**, in "Trimming traces":
  - A bullet after the states bullet: each GPS carry also has a row, **Carry · GPS**, with the GPS and wheel distances. Use **Not a carry** when the profile shows no break there. The traces are then placed by the GPS between its two fixes, the gap closes on the profile, the map, slices, fits and Measure, and the row reads **Not a carry · GPS** with **Undo**. Carry rows are not counted in the header.
  - Add **Carry · GPS** and **Not a carry · GPS** to the list of states.
- [ ] **Step 5: Run the file**, then `test_plugin_profile_trims.py` and `test_plugin_trim_session.py`. Then the strip's own test file if it is another one, and the whole core + pure suite, lint and types. Expected: all pass.
- [ ] **Step 6: Commit**: `Not a carry: each GPS carry is a row in Trim traces, with Not a carry and Undo (#263)`.
