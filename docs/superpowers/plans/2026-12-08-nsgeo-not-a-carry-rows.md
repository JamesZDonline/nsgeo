# Not a carry, after the walk (#263) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every hatch of a GPS line is one carry row. A selected row is outlined on the profile. A
row can be marked **Real carry** as well as **Not a carry**, and rows still to judge count in the
strip and in the Survey panel's badge.

**Architecture:**
- **Core rows:** `Line.carries()` works out the rows.
  - It runs the gap rule over the line placed with no carry rejected, and maps each run of gap steps
    to the anchor windows it falls in.
  - `TrackPlacement.carries(header)` goes.
  - `TrackPlacement.windows()` lists the anchor windows. `rejected_windows()` gives the saved ones
    that are anchor windows of an RTK track.
  - `Line.gap_flags()` makes every step of a rejected window ordinary, carry window or not.
  - `Line.real_carries` holds the windows of rows marked real, saved in the line entry.
- **Plugin:**
  - `SiteSession.set_not_a_carry` takes a row's range and edits all its windows.
  - The new `set_real_carry` edits `real_carries`. It emits only the new `carries_changed(key)`.
  - The strip gets a `real_carry` state and a second button, and counts undecided carry rows.
  - The profile view outlines the selected carry row with a separate, inert outline.
  - The Survey panel's badge adds undecided carry rows.

**Tech Stack:** Python 3.9+, numpy (core is numpy-only), PyQt via QGIS for the plugin, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-nsgeo-not-a-carry-design.md`. Read the whole spec, then
its last section, "After the walk (2026-12-08)", which this plan implements and which overrides the
sections before it where they disagree.

## Global Constraints

- **Privacy:**
  - No real coordinate and no site name goes in any committed file, test, docstring, commit
    message or report.
  - Real-data tests assert only file names, trace numbers, counts, distances to 0.01 m and flags.
  - Synthetic GPS uses the existing made-up place (`tests/dzg_data.py`, `plugin_testing`).
- **Nothing changes without a decision.** For every line with no `not_carries`, positions and gap
  flags are exactly what they are now. Measuring axes, ruled lines and drawings follow from them.
- **A saved pair that is not an anchor window of the line changes nothing.** That holds for
  `not_carries` and for `real_carries`. On a track without RTK (`anchor_on` "all"), no pair changes
  anything and there are no rows.
- **No schema bump.**
  - `not_carries` stays in the track entry.
  - `real_carries` goes in the line entry, beside `kept`.
  - Each is written only when non-empty.
  - An ill-formed entry is refused as an ill-formed `not_carries` is.
- **Copy, verbatim:**
  - Row titles: `Carry · GPS`, `Real carry · GPS`, `Not a carry · GPS` (states `carry`,
    `real_carry`, `not_carry`; kind `gps`).
  - Buttons on a `carry` row, in this order:
    - `Real carry`, tooltip `The cart was carried here: keep the gap and stop asking`;
    - `Not a carry`, with its existing tooltip.
  - A decided row's button: `Undo`.
  - Reason: the existing `GPS {gps:.2f} m, wheel {wheel:.2f} m`.
  - Range: the existing `traces {first}–{last}`.
  - Session refusals: `{stem} is not a GPS line`, and `traces {first}–{last} are not a carry of {stem}`.
- **Platforms and tools** (commands from the worktree root):
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`.
    - Add `-m real_data` for that tier.
    - **Never run the whole QGIS tier.**
  - Lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
  - Types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
  - CI runs the QGIS tier under `QT_QPA_PLATFORM=offscreen`, with smaller fonts than the laptop.
    Never assert on pixel sizes.
- **Git:**
  - Add files by name. Never bare `git stash`.
  - Commit messages follow the style of `git log` and end with `(#263)`.
  - They carry `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Commit with `git -c user.name=JamesZDonline -c user.email=jameszim.dau@gmail.com`.
  - Do not push.

## Review Focus

1. **A hatch that spans a carry window and a long step beside it** (FILE__026's 1495–1498). It is
   one row, and Not a carry closes all of it. Tests in Task 1 (synthetic and real).
2. **A file holding only some windows of a row** (saved before this change). The row reads `carry`.
   Not a carry adds the rest, and Undo removes them all. Test in Task 2.
3. **Real carry is light.** It emits `carries_changed` and nothing else: no `lines_changed`, no
   `trims_changed`, no `stack_changed`, and the placement is untouched. Test in Task 2.
4. **The selected carry row's outline does not disturb the trim outlines.**
   - A click on a trim outline still selects that trim, and an edge drag still moves it, with a
     carry row selected and listed before it.
   - A press inside the outlined carry starts a trim drag.
   - Test in Task 2.
5. **Counts before the suggestions are worked out.** Undecided carry rows count at once in the strip
   and the badge. The suggestions add to the count when they arrive. Tests in Tasks 2 and 3.

---

### Task 1: Carry rows from hatches, in the core

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/track.py`:
  - change `Carry`;
  - remove `TrackPlacement.carries`;
  - add `windows`, `rejected_windows`;
  - update the docstrings.
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line.real_carries`, `Line.carries`,
  `Line.gap_flags`).
- Modify: `packages/nsgeo-core/src/nsgeo/project.py` (save and load `real_carries`).
- Modify: `packages/nsgeo-core/README.md` (the TrackPlacement, Carry and Line rows).
- Modify, the two plugin callers of `placement.carries(line.header)`. Change only the call to
  `line.carries()`, keeping each caller's other behaviour; Task 2 reworks them:
  - `packages/nsgeo-qgis/nsgeo_qgis/session.py`;
  - `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py`.
- Test: `packages/nsgeo-core/tests/test_track.py`, `test_survey.py`, `test_project.py`,
  `test_ruled_real_files.py` (or a new `test_carry_rows_real_files.py`).

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Carry: first: int; last: int; gps_m: float; wheel_m: float; windows: tuple[tuple[int, int], ...]; rejected: bool; real: bool`.
    One row: a hatch, from the anchor at `first` to the one at `last`.
    - `windows` are its anchor windows in trace order.
    - `rejected` is True when every window is in `not_carries`.
    - `real` is True when every window is in `Line.real_carries` and the row is not rejected.
  - `TrackPlacement.windows() -> tuple[tuple[int, int], ...]`: consecutive `placed_anchors()`
    traces.
  - `TrackPlacement.rejected_windows() -> tuple[tuple[int, int], ...]`: the `not_carries` that are
    in `windows()`. Empty when `anchor_on` is "all".
  - `Line.real_carries: tuple[tuple[int, int], ...] = ()`: a field after `kept`.
  - `Line.carries() -> tuple[Carry, ...]`: rows in trace order. Empty for a non-GPS line, for a line
    with traces per metre ≤ 0, and for a track whose `anchor_on` is "all".
  - Site file: the line entry has `"real_carries": [[i, j], ...]` when non-empty. Loading refuses
    an entry that is not a list of two ints, the first below the second, with `ProjectError`.

- [ ] **Step 1: Write the failing tests (synthetic).** Add these to `test_track.py` and
  `test_survey.py`, building lines from `_track`/`_carry_track`-style anchors at 60 traces/m:
  - `test_a_hatch_with_no_carry_is_a_row`:
    - Two anchors 2 traces apart, 0.52 m apart by the GPS, with ordinary windows around them.
    - Assert one row, `windows == ((i, j),)`, `gps_m ≈ 0.52`, `wheel_m ≈ 2/60`, not rejected,
      not real.
  - `test_a_hatch_over_a_carry_and_the_long_step_after_it_is_one_row`:
    - A carry window followed by a 1-trace window of 0.46 m.
    - Assert one row spanning both windows, with `gps_m` the sum of the two.
  - `test_not_a_carry_on_a_row_closes_its_whole_hatch`:
    - On the line above, set `not_carries` to the row's windows.
    - `gap_flags()` is all False.
    - The carry window's traces are evenly spaced.
    - The row reads `rejected`.
  - `test_a_row_with_some_windows_saved_is_not_rejected`.
  - `test_a_pair_that_is_not_an_anchor_window_changes_nothing`: positions, gap flags and rows equal
    the unsaved line's. This replaces the old "not a carry window" test.
  - `test_real_carries_mark_a_row_real_and_change_nothing_else`. Also: a row in both lists reads
    rejected, not real.
  - Keep `test_a_track_without_rtk_is_never_a_carry`, rewritten for `Line.carries() == ()` and with
    its saved-pair assertion. Do the same for no wheel.
  - Update every existing test that called `TrackPlacement.carries(header)` to `Line.carries()`.
    Keep what each asserted (three carries in a row, the short step between two rejected carries,
    a trim inside a window, and so on). Where a test's line now has fewer or merged rows, assert
    the new rows and say why in one comment.
- [ ] **Step 2: Run them and see them fail.** Run the core command on those files.
- [ ] **Step 3: Implement.**
  - `Line.carries()`:
    - Take the placement with `not_carries=()` (the same object when already empty) and run
      `gap_steps(placed.distance_along(n_traces, header))`.
    - For each run of True steps `s..e`, the row's windows are the `windows()` with `i <= e` and
      `j > s`. A window's steps are `i..j-1`, clipped to `0..n_traces-2`, since anchors may lie
      outside the file's traces.
    - Skip a run that touches no window, and merge runs that share a window.
    - GPS is the sum of `hypot` between consecutive `placed_anchors()` over the windows. The wheel
      is `(last − first) / traces_per_metre`.
  - `gap_flags()`: `ordinary` is every step of `rejected_windows()`, clipped as above.
  - `_place_carries` keeps skipping carry windows that are in `not_carries`.
- [ ] **Step 4: Add the real-data tests.** Use the second survey, from the `_survey(GRID2_LINES)`
  helper, and skip without data as the other real-data tests do:
  - FILE__026 has exactly three rows, `(1493, 1495)`, `(1495, 1498)`, `(1498, 1500)`. With all three
    rejected, `gap_flags()` has no True step in 1480–1510.
  - FILE__050 has one row starting at 270 that spans windows `(270, 273)`, `(273, 275)` and
    `(275, 276)`. Rejected, no gap is left in 260–290.
  - On every line of both surveys (`GPS_LINES` and `GRID2_LINES`):
    - with nothing saved, the hatched steps are exactly the union of the rows' steps;
    - with every row rejected, `gap_flags()` is all False.
    - If the second fails on a line, do not loosen it: report the line and the step to the
      controller.
- [ ] **Step 5: Save and load `real_carries`.**
  - Write `real_carries` in `project.py` beside `kept`, and read it with validation.
  - Test the round trip and an ill-formed entry, and that a line without it writes no key.
- [ ] **Step 6: Switch the two plugin callers to `line.carries()`.**
  - In `session.set_not_a_carry`, the validity check becomes "a row with this range".
  - In `profile_dock._trim_entries_for`, the rows come from `line.carries()` and the state from
    `c.rejected`.
  - Run `test_plugin_trim_mode.py` and `test_plugin_trim_session.py`: they pass unchanged.
- [ ] **Step 7: Update the docs.** Update the core README rows, and the docstrings of `Carry`,
  `TrackPlacement` (its `not_carries` paragraph) and `gap_flags`.
- [ ] **Step 8: Check everything.** Run the core and pure suites, ruff and mypy, and both QGIS files
  above.
- [ ] **Step 9: Commit:** `Carry rows are hatches: one row per hatch, rejecting a row closes it (#263)`.

### Task 2: Session, strip and outline

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py` (`set_not_a_carry`, `set_real_carry`,
  `carries_changed`).
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/trim_strip.py` (state, buttons, swatch, `count_text`,
  signal `real_carry_requested`).
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py` (`set_carry_outline`, painting).
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (rows, handlers, the outline,
  following `carries_changed`).
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_session.py`, `test_plugin_trim_mode.py`.

**Interfaces:**
- Consumes: `Line.carries()`, `Carry.windows/rejected/real`, `Line.real_carries` (Task 1).
- Produces:
  - `SiteSession.carries_changed = pyqtSignal(str)`.
  - `SiteSession.set_not_a_carry(key, first, last, rejected)`:
    - `(first, last)` is a row's range.
    - Rejecting adds every window of the row to `not_carries`. Restoring removes them all.
    - It refuses a tape line, and rejecting a range that is no row. Restoring a range with nothing
      saved emits nothing.
    - What follows the edit is as now, then `carries_changed(key)` last.
  - `SiteSession.set_real_carry(key, first, last, real)`:
    - It sets or clears every window of the row in `line.real_carries`, sorted and without repeats.
    - It makes the same refusals.
    - If nothing changes, it emits nothing. Otherwise it replaces the line, marks the site dirty
      and emits `carries_changed(key)`, and nothing else.
  - `ProfileView.set_carry_outline(span: tuple[int, int] | None)`:
    - It draws one inert outline, solid `TRIM_OUTLINE` 2.5 px like a selected trim, with no
      handles and no fill.
    - It is not in `trim_rows` and is never hit-tested.
    - Cleared by None and whenever the trim rows are cleared.
  - `TrimStrip.real_carry_requested = pyqtSignal(int)`.

- [ ] **Step 1: Write the failing session tests.** Use `carried_line` and the FILE__026-like
  synthetic needs of Task 1:
  - reject and restore a two-window row;
  - a partly saved row reads `carry` and rejects fully;
  - Real carry then Undo:
    - assert the recorded signals are only `carries_changed`;
    - the placement is the same object;
    - `real_carries` round-trips through save and load;
  - the refusals;
  - the no-op signals.
- [ ] **Step 2: Write the failing strip and dock tests.**
  - A carry row has `Real carry` then `Not a carry`, with the tooltip. A real row reads
    `Real carry · GPS`, with the hatch swatch and `Undo`.
  - `count_text` counts `suggested` and `carry` rows, not `real_carry` or `not_carry`.
  - Selecting a carry row sets the view's carry outline to its range, and selecting a trim row or
    nothing clears it.
  - Review Focus 4: a carry row before a trim row, selected. A click on the trim's outline selects
    the trim, an edge drag moves the trim, and a press inside the carry's outline starts a trim drag.
  - After `set_real_carry` on the working line, the strip's row and count follow.
- [ ] **Step 3: Run them and see them fail.**
- [ ] **Step 4: Implement as the interfaces say.**
  - The dock's carry entries carry `origin=(first, last)` and a state from `real`/`rejected`.
  - `CARRY_STATES` gains `real_carry`.
  - Undo on `real_carry` calls `set_real_carry(..., False)`.
  - The outline is set in `_refresh_trim_rows`, from the selected entry when its state is in
    `CARRY_STATES`.
- [ ] **Step 5: Run the checks.** Run the two QGIS files, then `test_plugin_profile_trims.py` and
  `test_plugin_shared_ruler.py`, then the core and pure suites, ruff and mypy.
- [ ] **Step 6: Commit:** `Trim strip: Real carry, undecided carries counted, the selected carry outlined (#263)`.

### Task 3: The Survey panel's badge, and the guide

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/survey_dock.py` (`_badge_for`, follow
  `carries_changed`).
- Modify: `docs/guide/getting-started.md`: the Trimming traces part on carries, and every sentence
  that says carry rows are not counted, or that only carry windows get rows.
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_survey_dock.py` (or the trim-badge tests
  wherever they live: `grep -rn "_badge_for\|trimmed\"" packages/nsgeo-qgis/tests`).

**Interfaces:**
- Consumes: `Line.carries()` (Task 1), `SiteSession.carries_changed` (Task 2).
- Produces:
  - The badge counts undecided suggestions plus undecided carry rows (neither `rejected` nor
    `real`).
  - When the sum is above 0, the badge is the number. Otherwise the grey "{n} trimmed" shows as now.
  - It is still shown only while Trim traces is on.
  - It counts carry rows even before the line's suggestions are worked out.

- [ ] **Step 1: Write the failing tests.**
  - With Trim traces on, a GPS line with one undecided carry and no suggestions yet shows `1`.
  - After Real carry, it shows nothing, or its grey trims.
  - After Undo, it shows `1` again.
  - A tape line is unchanged.
- [ ] **Step 2: Implement.** Connect `session.carries_changed` to `_show_badge` in `follow_trim`.
- [ ] **Step 3: Update the guide.** Cover:
  - every hatch is a row;
  - **Real carry** and **Not a carry**;
  - **Undo**;
  - the outline of the selected row;
  - undecided rows counted in the strip and in the Survey panel.

  Keep its existing voice and the screenshots' wording.
- [ ] **Step 4: Run the checks.** Run the survey dock's QGIS file, the two trim files, the core and
  pure suites, and ruff.
- [ ] **Step 5: Commit:** `Survey panel: carries still to judge count in the line's badge; guide (#263)`.
