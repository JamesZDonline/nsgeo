# Walk fixes for Trim traces (PR #261): report

Branch `nsgeo-m17c-trim-traces`, 2026-12-02. Four items from `walk-fixes-brief.md`, tests written
first for each one (RED, then GREEN). Nothing pushed.

## Commits

| Commit | Item |
|---|---|
| `461a6adf` | F1. A spin suggestion spans at least half a metre of the wheel's traces |
| `6cad9959` | F2. The trim strip floats over the profile instead of shrinking it |
| `e2c68467` | F3. Carries stay marked while Trim traces is on |
| `8eaa44f2` | F4. Keep becomes Not filler; guide and spec catch up with the walkthrough |
| `9dca5cb4` | F1 follow-up. The core README names `min_spin_traces` (the public-API test wants it) |

## F1. A spin is at least as long as the shortest carry

- `packages/nsgeo-core/src/nsgeo/suggest.py`: new public `min_spin_traces(traces_per_metre)`,
  which is `max(REPEAT_MIN_TRACES, ceil(MIN_GAP_M * traces_per_metre))`. `MIN_GAP_M` is imported
  from `nsgeo.geometry.spacing`, not copied. A tpm that is zero, negative, NaN or infinite gives
  `REPEAT_MIN_TRACES` (10). `find_repeats` takes a new keyword `traces_per_metre` (default 0.0, so
  old callers keep today's behaviour). Every suggestion, a repeat or a lone squeeze, is judged on
  its final edges, after squeezes fold in and edges snap to marks. The module docstring and the
  `REPEAT_MIN_TRACES` docstring describe the rule.
- `packages/nsgeo-qgis/nsgeo_qgis/suggestions.py`: `SuggestionJob` passes
  `line.header.traces_per_metre`. **Cache key unchanged.** The header comes from the DZT, which the
  key already covers through its size and mtime. The module docstring now says so.
- `packages/nsgeo-core/README.md`: `min_spin_traces` added to the `nsgeo.suggest` table.
- Tests:
  - `packages/nsgeo-core/tests/test_suggest.py`: 7 new tests covering the 30-trace rule at 60/m,
    ceil at 61/m, the floor for unusable tpm and for 10/m, repeats of 29 and 30 traces, lone
    squeezes of 29 and 30, a short repeat that a squeeze lengthens to 30, and a span judged after
    the snap.
  - `packages/nsgeo-core/tests/test_suggest_real_files.py` now passes the header's tpm.
    - Before this change, FILE__011 was suggested at 31–41. It now has no suggestion.
    - New test: the campus tape FILE__008, suggested at 39–49 before, now has none.
    - Still suggested: FILE__016 355–421, FILE__028 842–921, and FILE__028's squeeze 1282–1353.
  - `test_plugin_trim_session.py`: new test that the service hands the finder the line's tpm.

Measured across survey 1 (60 traces/m everywhere) with the old rule, content only:
- Of the 60 lines, 52 had suggestions. 47 of those had at least one of 11–29 traces, 97 such
  stretches in all. All 97 are now dropped.
- Still offered: FILE__002 792–828, gps FILE__008 68–100, FILE__016, FILE__017 1367–1423,
  FILE__024 1556–1632, FILE__025 33–62, FILE__027 4–60, FILE__028, FILE__031 58–93,
  FILE__034 1732–1775, FILE__036 158–243, FILE__038 1743–1777, FILE__039 4–37, FILE__040,
  FILE__041 4–41, FILE__042 1736–1772, FILE__043 27–57, FILE__048 1487–1543, FILE__059 32–81.
  Several of these sit at a line's start or end (see Concerns).

## F2. The strip doesn't resize the profile

- `ui/profile_view.py`: new `set_bottom_overlay(widget)`, `place_overlay()` and
  `covered_height()`.
  - The overlay becomes the view's child. Its geometry is `image_rect()`'s left and width, and its
    bottom is the image's bottom. Its height is its size hint, capped at the image's height.
  - It is placed again on the view's resize, on the overlay's Show and LayoutRequest, and on the
    view's own LayoutRequest.
  - A selected outline's edge handles now sit in the middle of the part of the image the strip
    leaves uncovered.
  - The pointer entering the strip clears the read-out, so it does not go stale.
- `ui/trim_strip.py`:
  - `autoFillBackground` is on.
  - `WA_NoMousePropagation` is on. Without it, a click on a row passed through to the view and
    deselected the row; an existing test caught this.
  - `_fit_height` calls the frame's `updateGeometry()`, so the strip's size hint is correct at
    once.
- `ui/profile_dock.py`: the strip is built on `self.view` and handed to `set_bottom_overlay`,
  instead of being added to the panel's layout. `_refresh_trim_rows` calls `view.place_overlay()`
  after `set_rows`, so the height follows the rows. Module docstring updated.
- **Interpretation (please check):** "full width" is the image's width, between the two time axes,
  and the strip sits above the distance axis, not over it.
  - All three axes stay visible.
  - The axis strips still answer a click with the unit menu.
  - The read-out is at the top, so the strip never covers it.
  - The profile has no scrollbars; panning and zooming are unchanged.
- Tests in `test_plugin_trim_mode.py`:
  - With a tape line, the view's size and transform stay equal when Trim traces turns on and off.
    The test also checks the strip's parent, geometry and background.
  - With a GPS line, the view's size and the transform's pixel size are unchanged.
  - The strip grows with a second row and follows a dock resize.
  - The read-out clears when the pointer enters the strip.
  - The Profile bar's 900 px test in `test_plugin_profile_dock.py` still passes.

## F3. Carries stay marked while Trim traces is on

- `ui/profile_dock.py`: new `_carry_marks_for(line, distance, n_traces)`. While Trim traces is on,
  for a `TrackPlacement` line that is not Even, it returns `i + 1` for each `gap_steps(distance)`
  step `i`, the same steps the true-distance drawing leaves empty. Tape lines, Even lines and cuts
  get `[]`. `_set_axes_holding`, the only place axes are set, passes the result to the view right
  after `set_axes`.
- `ui/profile_view.py`:
  - `set_carry_marks` and `carry_marks`.
  - `set_axes` clears the marks, as it clears `_trimmed`.
  - `_paint_carry_marks` draws a 1.5 px line (`CARRY_MARK_PX`) in `NO_DATA_HATCH` at
    `x_of_trace(b)`, the full image height, inside the image clip. It is drawn under the slice
    band, selection, outlines and picks.
- Tests in `test_plugin_trim_mode.py`:
  - A synthetic GPS line carried between traces 39 and 40 is marked at boundary 40, in the hatch
    colour at three heights, and only about 1.5 px wide. With Trim traces off it has no marks.
  - A tape line and an Even GPS line get no marks.
  - Real data: FILE__028 has marks at [842, 856, 1270, 1271, 1276] while trimming and none
    otherwise.
  - I also checked a screenshot of FILE__028 zoomed to traces 1240–1300 by eye. The lines read
    clearly over the grey colour table.

## F4. Wording

- `ui/trim_strip.py`:
  - The button text is **Not filler**, and a kept row reads **Not filler · Spin filler**.
  - Tooltips: Trim "Trim these traces: leave them out of everything"; Not filler "These traces are
    real data: keep them and stop suggesting them". Undo has no tooltip, as before.
  - The button names are constants (`TRIM_BUTTON`, `KEEP_BUTTON`, `UNDO_BUTTON`). The signal is
    still `keep_requested`, and the saved names `kept`/`keep` are unchanged.
- `docs/guide/getting-started.md`, "Trimming traces":
  - Every **Keep** and **Kept** for the button or row is now **Not filler**.
  - Trimmed stretches on the map are "drawn grey, in short dashes over the line (the survey line's
    own dash is long)".
  - One sentence each for F1's minimum length and F3's markers.
  - The strip bullet says it covers the bottom of the picture rather than shrinking it.
- `docs/superpowers/specs/2026-12-01-nsgeo-trim-traces-design.md`: a "Changed at the walkthrough
  (2026-12-02)" note after the header, listing F1–F4.
- Tests: the copy and keep tests in `test_plugin_trim_mode.py` use the new text and check both
  tooltips.

## Test commands and results

All commands were run from the worktree root.

- Core + pure, before the README fix:
  `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  gave **1 failed, 2364 passed, 11 skipped, 3 xfailed**. The failure was
  `test_public_api.py::test_the_readme_names_every_public_name_in_its_own_module_table`, which
  `9dca5cb4` fixes.
- After the README fix:
  - `test_public_api.py`, `test_suggest.py` and `test_suggest_real_files.py`: **50 passed**.
  - Full core + pure rerun: **2365 passed, 11 skipped, 3 xfailed**.
- QGIS, trim-related and touched files: `test_plugin_trim_mode.py`, `test_plugin_trim_map.py`,
  `test_plugin_trim_products.py`, `test_plugin_trim_session.py`, `test_plugin_profile_trims.py`,
  `test_plugin_gain_strip.py`, `test_plugin_profile_dock.py` and
  `test_plugin_profile_true_distance.py`, through `packages/nsgeo-qgis/scripts/qgis_tests.sh ... -q -p no:cacheprovider`:
  - **365 passed**. The real data is present, so this count includes the real-data tests.
  - The same files with `-m real_data`: **17 passed, 348 deselected**.
- Lint: `.venv-tools/bin/ruff check .` reported "All checks passed!", and `ruff format --check .`
  reported "342 files already formatted".
- Types: mypy reported "Success: no issues found in 60 source files".

## Concerns and calls to check

1. **F1 floor.** I used `max(REPEAT_MIN_TRACES, ceil(...))`, so 10 is a floor on every line, not
   only on a line with no usable tpm. At 60 traces/m this makes no difference. It only matters
   below 20 traces/m, where a pure half-metre rule would allow 5-trace suggestions, which is noise.
2. **F1 leftovers at the line ends.** Of the stretches still suggested on survey 1, several are 30
   or more traces at a line's start or end, for example FILE__027 4–60, FILE__039 4–37, FILE__041
   4–41 and FILE__059 32–81. They look like standing still at the start, not spins. The author may
   still want to mark them Not filler. I did not change anything for this.
3. **F2 geometry.** The strip covers the image only: it stops at the time axes on the sides and
   sits above the distance axis. It does not cover the full panel width. The strip's height is
   capped at the image's height. In a very short panel the rows clip; they do not get their own
   scrollbar beyond the existing four-row scroll.
4. **F2 wheel.** A wheel over the strip no longer zooms the profile, because of
   `WA_NoMousePropagation`. When the strip has more than four rows, the wheel scrolls its list.
5. **F3 colour.** The marker uses `NO_DATA_HATCH` as the brief asks. On a very light colour table
   a light grey line will be faint. At fit zoom on a 1800-trace line, a 1.5 px line covers about
   three or four columns. That is unavoidable at that zoom.
6. **Not updated:** `global-constraints.md` still lists `Keep` and `Kept · Spin filler` in its
   verbatim copy. The brief and the spec note now win. Tell me if you want it edited.
7. A comment in the dock's code (line ~522, "a Trim, a Keep or an Undo") still says Keep. It is
   code, not user-facing, so I left it.

## Fix round 1 (review: one important, three minor)

Commit `8b299658`, on top of the coordinator's `0ff23e27`. Every new test was run against the
pre-fix `trim_strip.py`, `profile_view.py` and `profile_dock.py`. Six failed there: the wheel, the
middle drag, the foot at 400 and at 1400, the half cap, and the carry with no axis. Two guard tests
passed on both the old and the new code: a left press stays on the strip, and a long list keeps
the wheel. With the fix, all of them pass.

**IMPORTANT 1. Wheel and middle-button pan over the strip** (`ui/trim_strip.py`).
- `WA_NoMousePropagation` is dropped.
- `mousePressEvent`, `mouseReleaseEvent`, `mouseDoubleClickEvent` and `mouseMoveEvent` accept the
  event, unless the middle button is involved. In that case they ignore it, so it carries on to the
  view and the view pans. Your fix said to accept; I let the middle button through because the
  finding names middle-button pan.
- **The wheel is handed on explicitly.** A new `wheelEvent` on the strip sends a `QWheelEvent` to
  the view at the mapped position, and returns the view's accept.
  - Why not plain propagation: Qt 5's `QApplication::notify` propagates only spontaneous wheel
    events. A test cannot make one in PyQt5, which has no `QTest` wheel.
  - In real use, a wheel the labels, frame or scrollbar did not use reaches the strip by normal
    propagation, and the strip hands it to the view.
  - A list long enough to scroll keeps the wheel, because the scroll area accepts it.
- Tests:
  - A wheel at the title's position on a one-row strip zooms both spans, and the trace under the
    pointer stays under it.
  - A middle press, move and release on the title label pans the view.
  - A left press and release on the foot leaves the selected outline selected.
  - With six rows, a wheel on the list's viewport scrolls the list and leaves the transform object
    untouched.

**MINOR 1 and 2. The strip's height** (`ui/profile_view.py` `place_overlay`, `ui/trim_strip.py`
`height_for`).
- The cap is `image_rect().height() // 2`.
- The strip's new `height_for(width, cap)` takes its height-for-width (falling back to its size hint)
  for the image's width. It subtracts the list's current height to get the rest. If the rows do not
  fit under the cap, it shrinks the list, to one row at the least.
- `_set_list_height` does nothing when the height is unchanged, so placing the strip on a
  LayoutRequest cannot loop.
- A widget without `height_for` gets `min(heightForWidth or sizeHint, cap)`.
- Tests on a bare `ProfileView` with a `TrimStrip`:
  - At 400 and at 1400 px wide, the foot gets at least its height-for-width, and the strip is no
    taller than its own height-for-width plus 1.
  - At 900×360 with four rows, the strip is at most half the image. The foot is whole, the list
    shows at least one row, and its scrollbar has range.
- I checked a screenshot with six rows in a 380 px dock by eye. The strip covers half the picture,
  two rows show, the list scrolls, and the foot is whole.

**MINOR 3. Carry markers follow the drawing's axis** (`ui/profile_dock.py`).
- `_trace_axis_for` is replaced by `_true_distance_axis(line, distance)`. It builds the true-distance
  `TraceAxis` whether or not Trim traces is on, and returns None (logged) for a tape line, an Even
  line, no distance, or a distance that cannot make one.
- `_set_axes_holding` builds that axis once.
  - Drawing: `None` while trimming (D5), otherwise the axis.
  - Markers: `_carry_marks_for(true_axis, n_traces)` uses `gap_steps(axis.distance)`, so no axis
    means no markers.
- Test: with `TraceAxis.from_distance` patched to raise `ValueError`, the carried line draws with no
  axis, and has no markers while trimming.

**Commands and results after the fix:**
- QGIS: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`
  on `test_plugin_trim_mode.py`, `test_plugin_trim_map.py`, `test_plugin_trim_products.py`,
  `test_plugin_trim_session.py`, `test_plugin_profile_trims.py`, `test_plugin_gain_strip.py`,
  `test_plugin_profile_dock.py`, `test_plugin_profile_true_distance.py` and
  `test_plugin_profile_view.py`:
  - **532 passed**.
  - The same files with `-m real_data`: **18 passed, 514 deselected**.
- Lint: ruff check reported "All checks passed!", and format --check reported "342 files already
  formatted".
- Types: mypy reported "Success: no issues found in 60 source files".
- Core + pure was not rerun: nothing in core changed this round.

**Concerns:**
- The wheel fix is a hand-off, not plain propagation, so that it can be tested. Without the strip's
  `wheelEvent`, real wheels would still reach the view, but no test could show it.
- In a panel whose image is under about 200 px, one row, the title and the foot do not fit in half
  the image, so the strip clips at the cap. The cap holds; the foot is cut there.

## Fix round 2 (re-review: the selected row in a capped list)

Commit `c9ca5a75`.

**The cause had two parts:**
- The order of calls. `set_rows` scrolled to the selected row at the list's full height. Then
  `place_overlay` → `height_for` shrank the list to the cap, and nothing scrolled again.
- Hidden rows. A row added to a visible list is shown only on Qt's queued
  `_q_showIfNotHidden`. Until then it is hidden, so the list's layout gives it no room. Even when
  something did scroll after the shrink, the list was still 77 px with a scroll range of 0, so
  `ensureWidgetVisible` could not move. I found this with an offscreen probe:
  `scratchpad/sel_dbg.py`, built from the reviewer's `sel_probe.py`.

**The fix, all in `ui/trim_strip.py`, so every caller gets it:**
- `set_rows` calls `show()` on each new row as it is inserted.
- New `_reveal_selected()`:
  - It brings the strip's, the frame's and the list's layouts up to date, then calls
    `ensureWidgetVisible` on the selected row.
  - `set_rows` calls it in place of its old `ensureWidgetVisible`.
  - `_set_list_height` calls it whenever the list's height actually changes, which includes
    `height_for` shrinking the list to the cap.

**What I tried and dropped:**
- Sending a LayoutRequest to the scroll area by hand.
- A `resizeEvent` override on the strip.

Neither was needed once the rows are shown at once. A resize that leaves the list's fixed height
alone does not change its viewport.

**Test:** `test_a_capped_list_still_shows_the_selected_row`, on a 900×360 view with 4 rows. It
rebuilds the rows with row 3 selected (row 0 now trimmed), as the dock does after a Trim, Undo or
edge drag, then calls `place_overlay` and processes events. It asserts the list is capped and row
3 lies wholly inside the viewport.
- Before the fix it failed: the row's top was 99 px down in a 77 px viewport.
- After the fix the row's top is 44 px, it is 33 px tall, and the scroll value is 55 of 55.

**Commands and results:**
- QGIS: the same nine files as fix round 1 (`test_plugin_trim_mode.py`, `test_plugin_trim_map.py`,
  `test_plugin_trim_products.py`, `test_plugin_trim_session.py`, `test_plugin_profile_trims.py`,
  `test_plugin_gain_strip.py`, `test_plugin_profile_dock.py`, `test_plugin_profile_true_distance.py`
  and `test_plugin_profile_view.py`):
  - **533 passed**.
  - With `-m real_data`: **18 passed, 515 deselected**.
  - After a lint-only edit to the new test (`0 <= top` became `top >= 0`),
    `test_plugin_trim_mode.py` alone: 37 passed.
- Lint: ruff check reported "All checks passed!", and format --check reported "342 files already
  formatted".
- Types: mypy reported "Success: no issues found in 60 source files".

**Concerns:**
- `_set_list_height` runs inside `_fit_height` before `set_rows` stores the new selection. Its
  reveal can scroll to the previous selection's index. That is harmless: `set_rows` reveals the
  new selection straight after.
- The layout `activate()` calls in `_reveal_selected` were not needed in the probe once rows are
  shown at once. I kept them as a cheap guard against other orders of calls.

## F3 redo: carries as gaps on the wheel (2026-12-02 re-walk)

Commit `e2c1010c`. It replaces F3's thin markers. The author found them hard to see and unclear,
and wanted the gaps.

**The drawing:**
- `ui/trace_axis.py` has a new `wheel_with_carries(distance, traces_per_metre)`.
  - Every step is `1/tpm`, except the gap steps of `gap_steps(distance)`, which keep their length
    in `distance`.
  - It starts at `distance[0]` and runs the same way, so falling lines stay mirrored.
  - It returns None for an unusable tpm (zero, negative, NaN, inf), fewer than 2 traces, or a
    distance that is not finite.
- `ui/profile_dock.py`, `_set_axes_holding`, while trimming: if the line's true-distance axis can
  be built (`_true_distance_axis`), the view gets `TraceAxis.from_distance(wheel)` and the wheel
  array as its distance. If the wheel or its axis cannot be made, the line is drawn one column per
  trace (axis None), as before. The existing hatching then draws each carry as a gap.
  - Tape, Even and cut lines get no axis.
  - So do lines with no usable tpm and lines whose true-distance axis fails.
- `_ruler_for` adds the shown line's wheel distance while trimming. A spin makes the wheel longer
  than the true distance, and without this the ruler's bounds would clamp the line's end out of
  reach. `_true_distance_axis` takes `log=False` there, so a bad distance logs once.
- `ProfileView.show_traces` no longer returns early on an axis. It works in trace units, so
  selecting a strip row scrolls the profile to it on a carried line too.
- The marker code is gone: `set_carry_marks`, `carry_marks`, `_paint_carry_marks`,
  `CARRY_MARK_PX` and `_carry_marks_for`.

**Distance labels and read-out.** Trim mode already showed metres: along the grid with the
ruler, along the line without one. It now shows **wheel-with-carries metres**, and so does the
read-out's "m along". Over a carry the read-out says "… m along (gap)", from the existing axis
path.

**Gap flags on the wheel array.** `TraceAxis` re-derives gaps with `gap_steps` on the wheel
array. On FILE__028 they are exactly the true-distance gap steps: 841, 855, 1269, 1270, 1275.
Trace 1270 sits alone between the two gaps at steps 1269 and 1270.
- The pure tests check the same on synthetic lines: a carry, a falling line, and two adjacent gap
  steps.
- See the concern below for when this could differ.

**Tests (QGIS ones written first; all failed on the marker build):**
- `test_trimming_draws_a_carry_as_a_gap_on_the_wheel`. A synthetic line is spun over traces 10–25
  (GPS steps under 0.01 m) and carried about 2.1 m between traces 39 and 40, at 10 traces/m.
  - Off: the axis is the true distance.
  - On, steps: every step is 0.1 m except step 39, which is the carry's true length, and
    `gap_steps` flags only step 39.
  - On, screen: trace centres are evenly spaced at px/m ÷ tpm, the spin included. The carry's
    centre-to-centre width is carry × px/m, and its hatched width is (carry − 0.1) × px/m, as at
    true distance.
  - On, gap: no trace sits under its middle, and only the hatch's two colours show there. The
    read-out ends " m along (gap)".
  - Off again: back to the true distance.
- `test_a_drag_across_a_carry_trims_only_real_traces`: a drag from trace 37 to 42 trims 37–42, and
  a drag from inside the gap to trace 44 trims 40–44.
- `test_no_carry_gaps_on_a_tape_line_or_an_even_one`: no axis while trimming.
- `test_no_carry_gaps_when_the_line_has_no_trace_axis`: this converts the round-1 test. With
  `TraceAxis.from_distance` patched to raise, there is no axis on or off.
- `test_selecting_a_row_scrolls_a_carried_line_to_it`: this passed on the old build too, because
  there was no axis then. It now guards `show_traces` on an axis.
- `test_a_gps_line_is_laid_out_by_the_wheel_while_on`: this replaces the
  one-column-per-trace test. The axis steps are all 0.1 m, and processing's `trace_x_m` is
  unchanged.
- Real data, FILE__028 (`test_file028s_carries_are_gaps_while_trimming`):
  - The trim-mode gap steps equal the true-distance ones, [841, 855, 1269, 1270, 1275].
  - Those steps keep their true lengths, and every other step is 1/tpm.
- Real data, FILE__016: the trim-mode axis has its one carry gap, at step 362.
- `tests/pure/test_pure_trace_axis.py`: 6 cases for `wheel_with_carries` (one function and a
  4-value parametrize: wheel steps, falling line, two adjacent gaps, unusable tpm, short or
  non-finite distance). **These were written after the implementation, not first.**

I checked screenshots of FILE__028 by eye. In the full view and zoomed to traces 1230–1380, the
carries are hatched gaps, the lone trace 1270 shows between two gaps, and spin 1282–1353 is spread
out.

**Commands and results:**
- QGIS: the trim, strip and suggest files (`test_plugin_trim_mode.py`, `test_plugin_trim_map.py`,
  `test_plugin_trim_products.py`, `test_plugin_trim_session.py`, `test_plugin_profile_trims.py`,
  `test_plugin_gain_strip.py`) plus `test_plugin_profile_dock.py`,
  `test_plugin_profile_true_distance.py` and `test_plugin_profile_view.py`:
  - **535 passed**.
  - With `-m real_data`: **18 passed, 517 deselected**.
- The pure tier (`packages/nsgeo-qgis/tests/pure`): **533 passed, 4 skipped**.
- Lint: ruff check reported "All checks passed!", and format --check reported "342 files already
  formatted".
- Types: mypy reported "Success: no issues found in 60 source files".

**Concerns:**
1. **Gap flags could differ.** `gap_steps` on the wheel array flags exactly the true gaps only
   while each gap step is more than 10 wheel steps (0.167 m at 60/m) and the usual step stays 1/tpm.
   A true gap step between 10× the true usual step and 10/tpm would be flagged at true distance but
   not on the wheel. That is possible only if the GPS's usual step is well under the wheel's. It
   holds on FILE__028 and the synthetic cases. To make it exact by construction, `TraceAxis` would
   have to accept gap flags from outside, which I did not do.
2. **Metres in trim mode are wheel metres.** Toggling Trim traces keeps the held zoom in metres
   along the grid, so a window past a spin shifts a little between the two scales. The read-out's
   "m along" in trim mode is also wheel-with-carries metres, not true metres.
3. A suggestion that spans a carry (FILE__028 842–921 holds the gap at step 855) is one outline
   with a hatched gap inside it. That is correct, but it may look odd.

## F3 redo, fix round

Commit `21bf7710`.
- The new QGIS tests were run against `e2c1010c`'s `profile_dock.py`, `profile_view.py` and
  `trace_axis.py`. Four failed there: toggle, held window, row scroll and ruler. All pass now.
- The two new pure tests could not run against the old code: they need the `gaps` argument, which
  did not exist.
- The edge-drag test passed on both, so it is a guard.

**IMPORTANT 1: the window across a toggle and between lines** (`ui/profile_dock.py`).
- **Finding on reach.** On today's code, GPS lines have no ruler. `_ruler_for` reads
  `placement.axis`, which only a `GridPlacement` has. Only GPS lines get the wheel layout, so the
  held-window branch never meets one. A same-line toggle already kept the trace window through the
  existing rule 2, because the bounds are None both ways. I checked this directly: on a GPS line
  with a `grid_id`, the ruler was None, and a toggle at traces 30–50 kept 30–50 both ways.
- **Why fix it anyway.** The jump the review describes happens as soon as a GPS line gets a ruler,
  which is M17c Plan B. So I made the fix, and the tests stand a ruler in by patching
  `ProfileDock._ruler_for`.
- **New rule after rule 1:** same key, not header-only, not a cut, the same trace count, `dt` and
  mirroring, and Trim traces changed since the axes were last set (`_axes_trim`). The dock keeps
  the old trace window, with the time window carried as before. If the old window showed the
  whole line, it takes the new fit.
- **Held windows are filed and applied in true metres.**
  - Filing uses the new `_window_true_m()`, which goes through `_axes_distance`, the shown line's
    true distance kept by `_set_axes_holding`. It falls back to `view.window_m()`.
  - `_apply_held(held, distance)` puts metres on the new line with `trace_units_at` on its true
    distance. It falls back to `set_window_m` without one.
  - `_shows_whole_line` is shared by `_file_window` and the new rule.
- **Tests, on the patched ruler:**
  - A spun line zoomed to traces 42–55, past the spin, keeps 42–55 with Trim traces on and again
    off.
  - With Trim traces on, a spun line at traces 27–37 opens the next line, which has no spin, on
    the same true metres. I chose 27–37 because it is past the spin but before the carry. A window
    that falls in the next line's carry is widened to the 4-trace minimum, which is not a bug.

**MINOR 1: exact gaps** (`ui/trace_axis.py`).
- `TraceAxis` has an optional `gaps` field, and `from_distance(distance, gaps=None)` takes it.
  Flags of the wrong length raise `ValueError`.
- `wheel_with_carries` now returns `(wheel, flags)`, the flags being the true distance's
  `gap_steps`. The dock builds the axis with them.
- `_same_axis` also compares drawn extents.
- Pure test: a run of 0.6 m and 0.1 m true gap steps, with a GPS usual step of 0.005 m, at
  50 traces/m.
  - Re-deriving gaps on the wheel would flag only step 20.
  - With the flags, the lone trace 21 and trace 22 each keep one wheel step of width.
- Pure test: flags of the wrong length are refused.

**MINOR 2: scrolling to a row on a wheel axis** (`ui/profile_view.py` `show_traces`).
- On an axis it now works in walk metres. It reads the row's drawn extent; if that is in the
  window it does nothing.
- Otherwise it keeps the window's width in metres (widened to 1.2× the row when the row is
  wider), centres on the row, and calls `with_walk_window`.
- Test: a window across the carry (traces 35–45) scrolled to row 2–6. The row is then in sight,
  and the width in metres is the same.

**MINOR 3** (`_ruler_for`): the wheel is built only when `_trim_mode` is on. Test: with Trim traces
off, `_ruler_for` on a ruled tape line never calls `_true_distance_axis`.

**Review's missing test:** `test_dragging_an_edge_into_a_carry_stops_at_its_boundary`.
- The last edge of trim 30–35, dragged to 10 %, 50 % and 90 % into the gap, gives 30–39.
- The first edge of 45–50, dragged into the gap, gives 40–50.

**Commands and results:**
- QGIS: the same nine files as before:
  - **540 passed**.
  - With `-m real_data`: **18 passed, 522 deselected**.
- The pure tier: **535 passed, 4 skipped**.
- Lint: ruff check reported "All checks passed!", and format --check reported "342 files already
  formatted".
- Types: mypy reported "Success: no issues found in 60 source files".

**Concerns:**
- IMPORTANT 1 is not reachable today, because GPS lines are not ruled. Its tests patch
  `_ruler_for` to stand in for Plan B. When Plan B rules GPS lines, they should be rerun with the
  real ruler.
- `_ruler_for` widens the ruler by the wheel length while trimming. That code is also inert until
  GPS lines are ruled.
