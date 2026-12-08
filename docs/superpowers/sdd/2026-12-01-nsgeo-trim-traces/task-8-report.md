# Task 8 report: Trim traces on the profile

Status: DONE_WITH_CONCERNS. The concern is one edited test bound: the new button widens the Profile bar past 900 px in the offscreen test font. See Concerns.

## What I implemented

### The button
- `ProfileDock.trim_button` is a checkable `QToolButton` named `Trim traces`, placed in the panel's own bar right after **1:1** (D2). It has a tooltip.
- It is enabled only while the working line is a line, not a cut, and a site is open (`_sync_trim_button`). This runs in `_open` once the working key is known and in `_clear_view_only`. When the button is disabled while checked, it is unchecked, so the mode turns off. This happens when a cut is opened, the line is removed, or the site closes.
- `ProfileDock.trim_mode_changed(bool)` is emitted on every toggle. Task 9 can use it. `set_trim_mode(flag)` and the `trim_mode` property are public too.

### Modes (C10)
- Trim traces, Pick and Velocity are exclusive. Inside the dock:
  - `set_pick_mode(True)` and `set_velocity_fit_mode(True)` uncheck Trim traces.
  - Trim on turns velocity mode off and the view's pick mode off.
- `plugin.py` connects `trim_mode_changed` to `_on_trim_mode_changed`. When Trim comes on, it unchecks `act_pick` and `act_velocity` through their own toggles, so the toolbar never claims a mode that is off.
- The Ctrl/Cmd velocity shortcut still works while trimming: it turns Velocity on, which turns Trim off.

### Drawing (D5)
- `_trace_axis_for` returns None while Trim traces is on, so a GPS line is drawn one column per trace. Toggling re-shows the line (`_show_line`), and the held-window rules apply as on any axis change.
- Only the drawing changes. The stack source, `source_radargram(...).trace_x_m`, is untouched, and a test checks this.
- A preview drawn while Trim is on is also one column per trace, but it gets no outlines.

### Outlines (`ProfileView`)
- `TrimRow(first, last, state)` is a NamedTuple, with `state` in `suggested`, `trimmed` or `kept`. It is set with `set_trim_rows(rows, selected)`, and the `trim_rows`, `trim_selected` and `trim_mode` properties read it back.
- Each row is outlined the full record height:
  - A suggestion is a dashed `#e08a00` outline with a light orange fill and a chip `spin? {a}–{b}` at the top.
  - A trim has a thin grey outline over its hatch.
  - A kept row has a dotted grey outline.
- The selected outline is solid `#e08a00` at 2.5 px. A selected suggestion or trim has 8 × 36 px white handles on both edges.
- An outline is widened about its centre to at least 8 px on screen.
- `show_traces(first, last)` scrolls the window to a stretch, keeping its width, or widening it when the stretch is wider. It does nothing when the stretch is already in view.
- The dock sends rows only while Trim is on and only for the working line, so nothing about suggestions shows with Trim off (D3).

### The strip (`nsgeo_qgis/ui/trim_strip.py`, new)
- `TrimStrip` sits in the velocity strip's place in the dock's layout. The two never show together.
- The header has the title `Traces to trim on this line` and the count: `{n} to check`, or `all decided`. The count is empty while the line's suggestions are still being measured.
- Rows are `TrimStripRow`, one per stretch, in trace order. Each row has:
  - a swatch: dashed orange, hatch or white;
  - the state and kind: `Suggested · Spin filler`, `Trimmed · Spin filler`, `Trimmed · Yours` or `Kept · Spin filler`;
  - the range, `traces a–b` or `trace a`;
  - the reason;
  - **Trim** and **Keep** buttons for a suggestion, or **Undo** for a decided row.
- The foot text is verbatim from global-constraints.
- The list scrolls past 4 rows.
- A press on a row selects it. Signals: `trim_row_selected`, `trim_requested`, `keep_requested` and `undo_requested`, each carrying a row index.

### Gestures (view, while Trim traces is on)
- The left-press order is:
  1. the axis strip;
  2. Ctrl, for the velocity shortcut;
  3. Shift, for a pick;
  4. the handle line (Time cutoff or Time zero), which still drags because it is grabbed on the line;
  5. a selected outline's edge;
  6. a click on an outline, which emits `trim_row_clicked(index)`;
  7. clean profile.
- A drag across clean profile shows an orange band and emits `trim_dragged(first, last)` on release. It sets no selection. A plain click on clean profile emits `trim_row_clicked(-1)`, which deselects.
- An edge drag holds still until the pointer has moved past `DRAG_THRESHOLD_PX`. It then snaps to the nearest whole-trace boundary (`round(trace_of_x)`).
- An edge cannot cross its own other edge, nor any stretch lying wholly on that side. On release it emits `trim_edge_moved(index, first, last)` if the edges changed.
- A lost release cancels any of these gestures, as the existing gestures do.
- Over a handle the cursor is `SizeHorCursor`.

### Read-out
- Over a suggestion's traces, the read-out gets the suffix ` · suggested: spin filler`.
- Over trimmed traces it keeps Task 5's `(trimmed: …)`.

### Wiring and edits (dock)
- `_refresh_trim_rows` builds the rows from:
  - `line.trims`;
  - `line.kept`;
  - `SuggestionService.suggestions(key)`, with any edges dragged onto a suggestion applied.
- The rows are sorted and pushed to the view and the strip. The selected row is remembered by its traces, so it survives a Trim, Keep or Undo of itself.
- `_refresh_trim_rows` asks `request([key])` when the suggestions are not computed yet. A `_trim_refreshing` flag guards against re-entry, because `ready` can fire synchronously inside `request`.
- `ready(key)` refreshes only for the working line while Trim is on. A removed line is tolerated: the KeyError is caught.
- `trims_changed(key)` refreshes the strip and outlines.
  - For a loaded line, the session already emits `stack_changed` right after `trims_changed`, having re-attached the source. That re-renders the profile, and the tests show it does. So I do not render twice.
  - For a line whose samples have not arrived, `_on_trims_changed` re-shows the line, so its hatch follows.
- What each action calls:

  | Action | Session call |
  |---|---|
  | Trim | `session.trim(key, Trim(first, last, "spin", reason))`, at the dragged edges |
  | Keep | `session.keep(key, Trim(orig_first, orig_last, "spin", reason))`, on the suggestion's own range, so the kept row covers it and it is not suggested again (C4) |
  | Undo | `undo_trim` or `undo_keep` with the row's index into the current tuple |
  | Drag across clean profile | `session.trim(key, Trim(first, last, "yours"))` |
  | Edge drag on a trim | `session.move_trim`; the selection follows the clamped result from the model's `move_trim` |
  | Edge drag on a suggestion | the new edges are kept in the dock for this session until it is trimmed or kept |

- A preview is never a write target. Gestures and buttons do nothing while a preview is up, and the view shows no outlines for it.

### Close
- `suggestion_service` is created on first use, parented to the dock. Its `ready` is connected then.
- `close_suggestions()` closes it and drops it:
  - on site close (`_clear`, connected to `site_closed`), along with the session-only suggestion edges;
  - from `plugin.unload()`, before the docks are deleted.
- The next site makes a fresh service, because `close()` shuts down the worker for good.

### Orphan signals
- `trims_changed` and `ready` are removed from `KNOWN_UNCONSUMED`.
- The new signal names are each declared by one class only, and each is connected: `trim_mode_changed`, `trim_dragged`, `trim_edge_moved`, `trim_row_clicked`, `trim_row_selected`, `trim_requested`, `keep_requested` and `undo_requested`.

## Results
All commands were run from the worktree root, as global-constraints gives them.

| Run | What | Result |
|---|---|---|
| QGIS files, final run after every edit | `test_plugin_trim_mode.py`, `test_plugin_profile_dock.py`, `test_plugin_profile_view.py`, `test_plugin_velocity*.py` (box, dialog, fit, shortcut), `test_plugin_profile_trims.py`, `test_plugin_trim_session.py`, `test_plugin_profile_cut.py`, `test_plugin_time_cutoff.py`, `test_plugin_time_zero_drag.py`, `test_plugin_profile_true_distance.py`, `test_plugin_loads.py` | **657 passed** in 384 s |
| `-m real_data` tier of the same files | | **19 passed**, 638 deselected |
| Core + pure tiers | | **2354 passed**, 11 skipped, 3 xfailed in 405 s |
| ruff check and format | | clean (341 files) |
| mypy | | no issues in 60 source files |

- The run of the same file set before my last edits had 1 failure, `test_the_toolbar_minimum_width_holds_in_any_font` (`assert 958 <= 900`). See "Existing test edited".
- The known unrelated failure, `test_plugin_cut_sections.py`, is not in this file set.
- The whole QGIS tier was not run.

## TDD evidence
- **RED 1.** Wrote `test_plugin_trim_mode.py` before any code and ran it. Collection failed: `ImportError: cannot import name 'TrimRow' from 'nsgeo_qgis.ui.profile_view'`.
- **RED 2, per test.** I extracted HEAD's `packages/` into the scratchpad (`git archive`) and ran the same test file there, with `TrimRow` stubbed inside that scratch copy only. Result: **17 failed, 1 skipped** (the real-data test, since the scratch copy has no data), plus 15 teardown errors. Every test failed on a missing interface:
  - 15 × `'ProfileDock' object has no attribute 'trim_button'`;
  - 1 × `'trim_mode_changed'`;
  - 1 × `'ProfileView' object has no attribute 'trim_rows'`;
  - the teardown errors were 15 × `'close_suggestions'`.

  I then deleted the scratch copy.
- **GREEN.** The first run after implementing gave 17 passed and 1 failed. The failure was a wrong assumption in my test: a tape line's read-out starts `2.50 m along (trace 25)`, not `trace 25`. I fixed the assertion, and the next run was 18 passed. The real-data test also passed: 1 passed, 17 deselected.
- Afterwards I added `test_a_trim_on_a_line_still_loading_is_hatched`, for the `_on_trims_changed` refinement. It passed: 20 passed together with the width test.

## Files changed
- packages/nsgeo-qgis/nsgeo_qgis/ui/trim_strip.py (new)
- packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py
- packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py
- packages/nsgeo-qgis/nsgeo_qgis/plugin.py
- packages/nsgeo-qgis/tests/qgis/test_plugin_trim_mode.py (new, 19 tests, one of them real data)
- packages/nsgeo-qgis/tests/pure/test_no_orphan_signals.py (two entries removed)
- packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py (one bound edited; see below)

## Existing test edited
- `test_plugin_profile_dock.py::test_the_toolbar_minimum_width_holds_in_any_font`: `assert base <= 900` became `assert base <= 960`, with a comment explaining why.
- In the offscreen test font the bar measured 839 px before this task and 958 px after. The `Trim traces` button alone is 113 px, plus 6 px spacing.
- D2 fixes the button's place, after 1:1 in this bar, and its text is fixed copy. Bringing the row back under 900 would mean narrowing unrelated controls, such as the 170 px colormap combo, the 163 px `Show slice band` checkbox or the Fit button's 110 px minimum. That is a UI decision outside this task, so I did not make it. This is the main concern below.

## Self-review
- Copy checked verbatim against global-constraints:
  - `Trim traces`;
  - the title;
  - `{n} to check` and `all decided`;
  - the four row states;
  - `Trim`, `Keep` and `Undo`;
  - the foot text, which follows global-constraints, not the mockup's older wording;
  - the chip `spin? a–b`;
  - the suffix ` · suggested: spin filler`;
  - en dashes throughout.
- I added one tooltip, `TRIM_TIP`, which is not in the copy list.
- Trace numbers are always the original 0-based numbers. Rows come straight from `Trim` and `Suggestion` values, and the drawn record is expanded to `line.n_traces`.
- D5: `_trace_axis_for` is the only change to drawing. No processing code is touched, and the test asserts that the stack source's `trace_x_m` is identical while Trim is on and after it is off.
- Exclusivity is enforced in both the dock and the plugin, without recursion: Trim off emits `trim_mode_changed(False)`, and the plugin ignores that.
- Every new slot guards its body and logs. Session edits that raise also emit `error`, which the plugin shows on the message bar. The view's new paths run inside the existing guarded press, move and release handlers and `paintEvent`.
- Re-entrancy: `ready` firing inside `request` is absorbed by `_trim_refreshing`. Strip rows are rebuilt with `deleteLater`, so a button deleted mid-click is safe.
- Privacy: the real-data test asserts only trace numbers and counts (355–421, 67 traces, 1714). It has no coordinates and no site name.
- Platforms: only scoped enums are used (`Qt.PenStyle.DashLine`, `QSizePolicy.Policy.Ignored`, `QFrame.Shape.StyledPanel`, and so on), and `event_pos` comes from `qtcompat`. I ran on this machine's QGIS only. CI covers 3.44 and 4.2.

## Concerns
1. **The Profile bar's width.** The bar is now 958 px in the test font, against the 900 px pinned in the walkthrough. I edited that bound; see above. Real desktop fonts are usually narrower than the offscreen one, but I could not measure them here. If the dock really is docked at 900 px, something in the bar should give way. The obvious candidates are the colormap combo or the slice band checkbox. This is the user's call.
2. **A narrowed suggestion that is then trimmed.** If an edge drag shrinks a suggestion to half its length or less and it is then trimmed, `mostly_covered` no longer hides the original suggestion, so it is offered again beside the trim. Keep is not affected, because it records the suggestion's own range. A fix would record the original range somewhere, for example as a kept row or as part of the Trim. That changes the model's meaning, so I left it.
3. **No count while measuring.** The strip shows no count while a line's suggestions are still being measured. No copy exists for "measuring", so I added none. On FILE__016 the measure took well under a second.
4. **Edges dragged onto a suggestion are session-only.** They live in the dock and are dropped on site close. They are not saved (C5).

## Fix round 1

Commit 1fc91151. It addresses the coordinator's two rulings. Commands were run from the worktree root with `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src`, and QGIS files through `packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`.

### 1. Width: the Profile bar is back within 900 px
- **The test.** In `test_the_toolbar_minimum_width_holds_in_any_font`, `assert base <= 900` is restored. The test also builds the dock again with its font 6% larger (CI's QGIS 3.44 measured 723 against 684). It checks `minimumSizeHint().width() <= 900` there, both as opened and with **Fit height**, the widest Fit label, picked.
- **The new test**, `test_squeezed_the_bar_still_names_its_palette_and_fit`, checks:
  - with room, the combo, the Fit button and the slider keep their full widths;
  - Fit holds its widest width across picks;
  - squeezed, the combo keeps at least `grey_bla…`.
- **What gave way.** No control was removed and no copy changed. All three controls keep their old width while the bar has room. Each gives way only when the bar is squeezed toward its minimum:

  | Control | Width with room | Least it gives way to | Saved at the minimum |
  |---|---|---|---|
  | Colormap combo (`_PaletteCombo`) | longest name, 170 px | 8 letters and an ellipsis (`grey_bla…`, `grey_whi…`, `seismic`), 125 px; Qt draws the name elided | 45 px |
  | Fit button (`_FitButton`) | widest label, 110 px, so picking a fit doesn't move the buttons after it | its current label, whole (50 px for `Fit`) | up to 60 px |
  | Gain slider (`_GainSlider`) | 120 px, as before | 64 px | 56 px |

  The Fit button's horizontal policy is now `Preferred`, because a `QToolButton` is `Fixed`, which pinned its minimum to its hint.
- **Minimum widths, offscreen test font (12 pt):**

  | State | Before fix | After fix | 6% wider font |
  |---|---|---|---|
  | As opened (`Fit`) | 958 px | 797 px | 827 px |
  | `Fit height` picked | 958 px | 857 px | 890 px |

  At a 900 px dock in the test font the controls sit at: slider 101, combo 150, Fit 91. At 1361 px they are back to 120, 170 and 110.
- **Trade-off.** At 900 px the Fit button sits between its label and its widest label: 91 px against 110. Picking **Fit height** there can nudge the buttons after it by a few pixels. With room, as in the existing `test_picking_a_fit_does_not_move_the_buttons_after_it` at 1361 px, nothing moves.

### 2. A narrowed suggestion, once trimmed, stays decided
`SuggestionService.suggestions()` now also leaves out any suggestion that overlaps a `kind == "spin"` trim, beside the existing `mostly_covered` filters. A trim of the user's own (`yours`) still hides a suggestion only when it mostly covers it. Tests:
- `test_plugin_trim_mode.py::test_a_narrowed_suggestion_once_trimmed_is_not_offered_again`: narrows 20–29 to 20–22, a third, by an edge drag, then trims it. The strip shows only `Trimmed · Spin filler`, the count reads `all decided`, and the outlines are `[TrimRow(20, 22, "trimmed")]`.
- `test_plugin_trim_session.py::test_a_suggestion_touched_by_a_spin_trim_is_decided`: a `yours` trim of 10–14 leaves 10–29 suggested, and a `spin` trim of 10–14 hides it.

### RED
These four tests were run against the round-0 code:

```
qgis_tests.sh "…/test_plugin_profile_dock.py::test_the_toolbar_minimum_width_holds_in_any_font" \
  "…/test_plugin_profile_dock.py::test_squeezed_the_bar_still_names_its_palette_and_fit" \
  "…/test_plugin_trim_mode.py::test_a_narrowed_suggestion_once_trimmed_is_not_offered_again" \
  "…/test_plugin_trim_session.py::test_a_suggestion_touched_by_a_spin_trim_is_decided" -q -p no:cacheprovider
E       assert 958 <= 900
E       assert 170 < 170            (combo minimumSizeHint == sizeHint)
E       AssertionError: assert ['Trimmed · S... Spin filler'] == ['Trimmed · Spin filler']
E         Left contains one more item: 'Suggested · Spin filler'
E       AssertionError: assert [Suggestion(f...Spin filler')] == []
```

- **First GREEN attempt, combo and Fit `minimumSizeHint` only:** `assert 913 <= 900`, because the Fit button's `Fixed` policy still pinned it at 110. Fixed with `Preferred`, then 6 passed.
- **A second RED, after extending the width test to the Fit height state:** `assert 946 <= 900` at the 6% wider font, and `assert (120 < 120)` for the slider's minimum width. Fixed with `_GainSlider`.

### GREEN

```
qgis_tests.sh …/test_plugin_profile_dock.py …/test_plugin_trim_mode.py …/test_plugin_trim_session.py -q -p no:cacheprovider
228 passed in 31.94s
qgis_tests.sh (same files) -q -p no:cacheprovider -m real_data
7 passed, 221 deselected in 3.12s
qgis_tests.sh …/test_plugin_gain_strip.py …/test_plugin_profile_view.py …/test_plugin_profile_trims.py -q -p no:cacheprovider
254 passed in 47.57s
.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .
All checks passed!  341 files already formatted
.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo
Success: no issues found in 60 source files
```

### Files changed in this round
- packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py
- packages/nsgeo-qgis/nsgeo_qgis/suggestions.py
- packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py (900 restored; one test added)
- packages/nsgeo-qgis/tests/qgis/test_plugin_trim_mode.py (one test)
- packages/nsgeo-qgis/tests/qgis/test_plugin_trim_session.py (one test)

### Concerns after this round
- Concerns 1 and 2 of round 0 are resolved.
- What remains is the small trade-off above: in a squeezed bar the Fit button no longer fully holds its width.
- `progress.md` was already modified in the worktree before this round. It is not mine and I did not commit it.
