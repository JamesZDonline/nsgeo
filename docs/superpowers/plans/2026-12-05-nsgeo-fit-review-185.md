# Fit review on the profile (#185) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every code task is written test-first with superpowers:test-driven-development: the failing test is run and seen to fail before any production code is written.

**Goal:** Selecting a fit's row in the grid's or a line's velocity dialog shows that fit's line in the Profile panel, as a preview when it is not the working line, with the saved hyperbola drawn bold and the view framed on it at 1:1 for the fit's velocity. Closing the dialog puts the working line back as it was.

**Architecture:** A pure function, `fit_frame_window` in `ui/view_transform.py`, computes the framed window. The Profile panel learns to draw a reviewed line's saved fits on a preview (map hover stays as it is), to frame the reviewed fit once its picture is drawn, and to put the working view back when the review ends. A small controller, `FitReview` in the new `ui/fit_review.py`, sits between the dialog's existing `fit_highlighted` signal and the session and dock: it sets the session preview after the selection settles (250 ms), and ends the review when the dialog closes. `plugin._run_velocity_dialog` uses it in place of today's `light`.

**Tech Stack:** Python 3, numpy; PyQt through `qgis.PyQt`; pytest on two tiers (pure in `.venv`, QGIS in `.venv-qgis` via `packages/nsgeo-qgis/scripts/qgis_tests.sh`).

**Issue:** #185. Related: #127 (the grid velocity dialog), #86, #32 / PR #285 (line memory budget).

## Design (decided 2026-12-05; the owner's answers in `data/fit-review/decisions-1.md`)

1. **A preview, not the working line.** Selecting a fit on a line other than the working line shows that line through the session's preview (`SiteSession.set_preview(key, apex_trace)`), the one map hover uses: "PREVIEW: <line>" in the title, the map marker at the apex, the Processing panel naming the line, nothing written. Unlike a map-hover preview, the dialog's preview draws that line's saved curves and their clicked points, with the selected fit bold. When the dialog closes (Apply, Cancel, Clear), the preview is cleared and the working line comes back with its unsaved velocity points untouched.
2. **Wait 250 ms before switching lines.** A selection on a line other than the one shown waits until the selection has stayed put for 250 ms (`REVIEW_SETTLE_MS = 250`). A fit on the line already shown lights and frames at once. Clicks and arrow keys follow the same rule.
3. **Framing: fill the height, then 1:1 at the fit's velocity.** Down: from the top of the record to a bit past the fit's deepest clicked point. Across: the width that makes a metre along the line as long on screen as a metre down at the fit's own velocity (ns per metre = 2 / v), centred on the apex. The owner's words: "zoom to fill the vertical direction and then set the display to 1:1 at the fits velocity". Closing the dialog puts the working line's view back as it was before the dialog opened, including when the reviewed fit was on the working line.
4. **The fit selected on open is shown at once.** When the dialog opens with the applied fit's row selected, that fit is reviewed straight away, with no wait.

The two cases the owner asked the plan to cover:

- **No usable velocity.** A fit flagged "crosses a carry", or one that can no longer be measured, has no velocity to frame by. It is framed down the same way, from its stored clicked points, and across at 1:1 for the line's velocity in force (what the toolbar's 1:1 uses). When there is no line velocity or no metres along the line either, the current zoom across is kept and the window is centred on the apex. Its clicked points are drawn, and no curve.
- **1:1 shows less than the clicked points' span.** The window is widened to the points' span, with 10% of that span added on each side. It is widened in both directions together, so the display stays 1:1 (the time window grows down from the top). Only when the whole record is shown and the window is still too narrow does the width grow alone. Then the points are all in view and the display is no longer 1:1.

Calls made while writing this plan. Check these:

- **"A bit past the deepest point"** is 25% of the depth from the record's top to the deepest clicked point (on the shown clock), and at least 10 samples. Clamped to the record's end.
- **The apex is centred unless the line ends.** Near either end of the line, the window slides to stay on the line (as every window does in `with_window`). The apex is then off centre, and the clicked points are still covered.
- **No selection leaves the view alone.** When the table has no selected row (after a delete with no applied fit, say), the curve is unlit and the profile stays on whatever it shows.
- **The view comes back only when it can.** The saved working view is put back when the working line, its sample count, time axis, bounds, mirroring and drawn axis are what they were when the review began. Otherwise the view is left as `_exit_preview` puts it. Nothing in a modal dialog changes those, so in practice it always comes back.
- **The Profile panel is not opened or raised.** If it is closed or tabbed behind another panel, it stays so.
- **Map hover is unchanged.** A preview that a review did not start still draws no saved curves.
- **PR #285.** It protects the previewed line from being dropped from memory. A review previews through the session, so once #285 merges the reviewed line is protected with no change here. This branch does not depend on #285.

## Global Constraints

- Every Qt slot and virtual override catches `Exception` and logs it, never raising into Qt (the project's slot-guard policy, `tests/qgis/test_plugin_slot_guards.py`).
- A preview is never a write target: nothing in the review calls `open_line`, `stack_for(..., insert=True)`, `set_channel`, or any store write.
- Settle delay: `REVIEW_SETTLE_MS = 250`. Depth margin: 25% and at least 10 samples. Points margin: 10% of the points' span each side.
- No change to the dialog's table, box, average or Apply behaviour. `VelocityDialog.fit_highlighted` keeps its meaning and its timing (it fires at once on every selection change).

## Review Focus

1. **Holding the down arrow on a large grid.** Expect one line shown, the last, after the key is released; no read queued per row passed. Pinned in Task 3 (`test_stepping_rows_shows_only_the_row_it_settles_on`).
2. **A reviewed line that is still loading.** Expect the framing to land once the picture is drawn, not on the header-only axes first and then lost to the load's render. Pinned in Task 2 (`test_review_frames_a_line_once_its_load_lands`).
3. **Unsaved velocity points on the working line.** Expect them hidden during the preview and back, unchanged, after the dialog closes. Pinned in Task 3 (`test_working_velocity_points_survive_a_review`).
4. **Deleting the reviewed fit from the dialog.** Expect the curve gone, the next selection (the applied fit, or none) reviewed, and no exception. Pinned in Task 3 (`test_deleting_the_reviewed_fit_moves_the_review_on`).
5. **A GPS line drawn by the wheel (trim mode).** Expect 1:1 measured in the drawn metres. Pinned in Task 1 (`test_fit_frame_is_one_to_one_on_an_uneven_walk_axis`).

---

### Task 1: The framed window, a pure function

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/view_transform.py` (new function after `true_scale_window`)
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_view_transform.py`

**Interfaces:**
- Produces:
  ```python
  def fit_frame_window(
      t: ViewTransform,
      apex_unit: float,
      keep_units: tuple[float, float],
      deepest_ns: float,
      ns_per_metre: float | None,
      metres_at: Callable[[float], float] | None,
      units_at: Callable[[float], float] | None,
  ) -> ViewTransform
  ```
  `apex_unit` and `keep_units` are in trace units (column centres, as `_centres` draws them). `deepest_ns` is on the view's clock. `metres_at` and `units_at` map trace units to metres along the drawn line and back: `axis.walk_at` and `axis.units_at_walk` on a trace axis, the view's `metres_at_trace_units` and `trace_units_at_metres` otherwise, `None` for no metres. With `ns_per_metre` or `metres_at` None, the window keeps `t`'s trace span (still widened to `keep_units`).

The tests use `ViewTransform.fit(1000, 1000, 0.0, 0.1, 800, 400)` (100 ns record) and 0.05 m per trace unit (`metres_at=lambda u: 0.05 * u`, `units_at=lambda m: m / 0.05`) unless they say otherwise. Velocity 0.1 m/ns gives `ns_per_metre = 20`.

- [ ] **Step 1: Write the failing tests**

```python
def test_fit_frame_fills_the_height_from_the_top_to_past_the_deepest_point():
    w = fit_frame_window(t, 300, (295, 305), 40.0, 20.0, m_at, u_at)
    assert (w.time_lo, w.time_hi) == pytest.approx((0.0, 50.0))  # 40 + 25%

def test_fit_frame_depth_margin_is_at_least_ten_samples():
    w = fit_frame_window(t, 300, (299, 301), 2.0, 20.0, m_at, u_at)
    assert w.time_hi == pytest.approx(3.0)  # 2 + max(0.5, 10 * 0.1)

def test_fit_frame_is_one_to_one_at_the_given_velocity():
    w = fit_frame_window(t, 300, (295, 305), 40.0, 20.0, m_at, u_at)
    # 50 ns at 20 ns/m is 2.5 m down in 400 px: 160 px/m, so 800 px is 5 m = 100 units
    assert (w.trace_lo, w.trace_hi) == pytest.approx((250.0, 350.0))

def test_fit_frame_widens_both_ways_to_keep_the_clicked_points():
    w = fit_frame_window(t, 300, (250, 370), 40.0, 20.0, m_at, u_at)
    # points 120 units + 12 each side = 144 units (7.2 m); 1:1 kept: 72 ns down
    assert (w.trace_lo, w.trace_hi) == pytest.approx((238.0, 382.0))
    assert (w.time_lo, w.time_hi) == pytest.approx((0.0, 72.0))

def test_fit_frame_gives_up_one_to_one_only_when_the_record_runs_out():
    w = fit_frame_window(t, 300, (200, 400), 40.0, 20.0, m_at, u_at)
    assert (w.time_lo, w.time_hi) == pytest.approx((0.0, 100.0))  # the whole record
    assert (w.trace_lo, w.trace_hi) == pytest.approx((180.0, 420.0))  # every point, +10%

def test_fit_frame_without_a_velocity_keeps_the_span_and_centres_the_apex():
    z = t.with_window(0, 200, 0, 100)
    w = fit_frame_window(z, 300, (295, 305), 40.0, None, m_at, u_at)
    assert (w.trace_lo, w.trace_hi) == pytest.approx((200.0, 400.0))
    assert (w.time_lo, w.time_hi) == pytest.approx((0.0, 50.0))
    assert fit_frame_window(z, 300, (295, 305), 40.0, 20.0, None, None).trace_hi == pytest.approx(400.0)

def test_fit_frame_near_the_line_end_slides_to_stay_on_the_line():
    w = fit_frame_window(t, 20, (15, 25), 40.0, 20.0, m_at, u_at)
    assert (w.trace_lo, w.trace_hi) == pytest.approx((0.0, 100.0))

def test_fit_frame_keeps_a_mirrored_transform_mirrored():
    m = ViewTransform.fit(1000, 1000, 0.0, 0.1, 800, 400, mirrored=True)
    w = fit_frame_window(m, 300, (295, 305), 40.0, 20.0, m_at, u_at)
    assert w.mirrored and (w.trace_lo, w.trace_hi) == pytest.approx((250.0, 350.0))

def test_fit_frame_is_one_to_one_on_an_uneven_walk_axis():
    # 0.05 m/trace for the first 500 traces, 0.1 m/trace after; apex at 700
    axis = TraceAxis.from_distance(distance)
    a = ViewTransform.fit(1000, 1000, 0.0, 0.1, 800, 400, axis=axis)
    w = fit_frame_window(a, 700, (695, 705), 40.0, 20.0, axis.walk_at, axis.units_at_walk)
    lo, hi = sorted(w._walk_window())
    assert hi - lo == pytest.approx(5.0)
    assert (lo + hi) / 2 == pytest.approx(float(axis.walk_at(700)))
```

- [ ] **Step 2: Run the tests and see them fail**

Run: `/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure/test_pure_view_transform.py -k fit_frame -q`
Expected: FAIL, `ImportError: cannot import name 'fit_frame_window'`.

- [ ] **Step 3: Implement `fit_frame_window` in `view_transform.py`**

Order of work: time window `(t.t0_ns, deepest + margin)`; metres across from the 1:1 rule `width * time_span / (height * ns_per_metre)`; the needed metres for `keep_units` plus 10% each side; if too narrow, scale time span and metres together, capped at the whole record, then widen metres alone; centre on the apex's metres, shift to cover the needed span, map back through `units_at`, sort the ends (mirrored or a negative walk sign) and finish with `with_window` for the clamps. Without metres, do the same in trace units with `t`'s span. Docstring states the two fallback rules from the Design section.

- [ ] **Step 4: Run the tests and see them pass**

Run: the command from Step 2. Expected: all `fit_frame` tests PASS. Then the whole file: `... pytest packages/nsgeo-qgis/tests/pure/test_pure_view_transform.py -q`, PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/nsgeo-qgis/nsgeo_qgis/ui/view_transform.py packages/nsgeo-qgis/tests/pure/test_pure_view_transform.py
git commit -m "Fit review: the framed window, 1:1 at the fit's velocity (#185)"
```

### Task 2: The Profile panel reviews a fit

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py` (`frame_fit`, `put_transform`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (saved-fit helpers take a key; `review_fit`, `end_review`; framing after a render)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_fit_review.py` (new)

**Interfaces:**
- Consumes: `fit_frame_window` (Task 1).
- Produces:
  - `ProfileView.frame_fit(apex_unit: float, keep_units: tuple[float, float], deepest_ns: float, v_m_ns: float | None) -> None`: picks `metres_at`/`units_at` from the transform's axis or the view's distance; `ns_per_metre` is `2 / v_m_ns`, else the slope `_true_scale_inputs` would use at the framed window's middle time, else None. Emits `view_changed`.
  - `ProfileView.put_transform(t: ViewTransform) -> None`: sets the transform, emits `view_changed`, repaints.
  - `ProfileDock.review_fit(key: str, fit_id: str) -> None`: the line `key` must be the one shown (working or previewed). Marks the review, lights the fit, draws `key`'s saved curves and points even on a preview, and frames the fit now if its picture is drawn, else after the next render of `key` that draws one. The first call of a review snapshots the working view.
  - `ProfileDock.end_review() -> None`: unlights, stops drawing saved curves on a preview, and puts the snapshot back under the rule in the Design section's calls.
  - `ProfileDock.shown_key() -> str | None`: the key displayed (`self._key`, made public).
  - The existing `highlight_saved_fit(key, fit_id)` stays, for the curve alone.

Implementation notes. `_velocity_axis`, `_line_zero`, `_curve_traces`, `_remeasured_fits`, `_saved_velocity_curves`, `_saved_fit_points` and `_highlighted_index` take a `key` parameter (default: the working key), so the working fit's paths are unchanged. In `_update_velocity_fit`, the saved-fit branch draws for `_saved_fits_key()`: the working key with no preview, the preview key when it is the review's key, else nothing. The working points stay hidden on any preview. The framing inputs come from the reviewed fit: the remeasured fit's apex trace and velocity, or the stored fit's apex and `None` when it cannot be measured; `keep_units` and `deepest_ns` come from its clicked points on the shown clock (`retime_ns(t, 0.0, shown_zero)`), each trace + 0.5.

- [ ] **Step 1: Write the failing tests** (fixtures as in `test_plugin_grid_velocity_dialog.py`: `_save_spread` saves fits on grid A's lines with line 1 open; move it to `plugin_testing.py` if both files need it)

```python
def test_a_review_preview_draws_the_lines_saved_fits_with_the_fit_bold(plugin, message_log):
    refs = _save_spread(plugin)
    key, fit_id = refs[2]  # line 2, not the working line
    plugin.session.set_preview(key, 0); _wait_loaded(plugin, key)
    plugin.profile_dock.review_fit(key, fit_id)
    view = plugin.profile_dock.view
    assert len(view._saved_velocity_curves) == len(plugin.session.line_for_key(key).velocity_fits)
    assert view._saved_velocity_highlight == list(plugin.session.line_for_key(key).velocity_fits).index(fit_id)
    assert view._velocity_points == []  # working points never drawn on a preview
    assert message_log == []

def test_a_map_hover_preview_still_draws_no_saved_fits(plugin): ...
    # set_preview on line 2 with no review: view._saved_velocity_curves == []

def test_review_frames_the_fit_one_to_one_at_its_velocity(plugin):
    # after review_fit on line 2's fit: time_lo == the record top,
    # time_hi == deepest + 25%; (metres across / width) == (time span / (2/v) / height) to 1e-6;
    # the apex column centre is the window's middle

def test_review_frames_a_line_once_its_load_lands(plugin):
    # profiles of line 2 dropped (not loaded); set_preview + review_fit at once: no framing yet,
    # then after the loader lands: framed as above

def test_review_of_an_unmeasurable_fit_frames_its_points_with_no_curve(plugin):
    # the carried fixture from test_plugin_grid_velocity_dialog (fit across a carry):
    # curve list holds [] for it, its points are drawn, the window covers them

def test_end_review_puts_the_working_view_back(plugin):
    # zoom the working line, snapshot view.transform; preview + review line 2;
    # clear_preview(); end_review(): view.transform == the snapshot
```

- [ ] **Step 2: Run them and see them fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_fit_review.py -q`
Expected: FAIL, `AttributeError: 'ProfileDock' object has no attribute 'review_fit'`.

- [ ] **Step 3: Implement `frame_fit`, `put_transform`, the key parameters, `review_fit`, `end_review` and `shown_key`**

- [ ] **Step 4: Run them and see them pass**, then the neighbouring files to catch a working-line regression:
`qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_fit_review.py packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_slot_guards.py -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git commit -am "Fit review: the Profile panel draws and frames a reviewed fit, and puts the view back (#185)"
```

### Task 3: The dialogs drive the review

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/fit_review.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`_run_velocity_dialog`)
- Modify: `docs/guide/getting-started.md` (one paragraph where the velocity dialogs are described)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_fit_review.py`, `test_plugin_grid_velocity_dialog.py` (the existing "lights the picked fit's curve when its line is open" test changes: line 2's fit now lights, after the wait)

**Interfaces:**
- Consumes: `ProfileDock.review_fit`, `end_review`, `shown_key`, `highlight_saved_fit` (Task 2); `SiteSession.set_preview`, `clear_preview`, `current_key`.
- Produces:
  ```python
  REVIEW_SETTLE_MS = 250

  class FitReview(QObject):
      def __init__(self, session: SiteSession, dock: ProfileDock | None, parent: QObject | None = None) -> None
      def show(self, ref: Ref | None, *, at_once: bool = False) -> None  # also the slot on fit_highlighted
      def close(self) -> None
  ```
  `show(None)` unlights and stops a pending switch. A ref on `dock.shown_key()` reviews at once. Any other ref lights nothing yet and (re)starts a single-shot 250 ms timer; on timeout, `clear_preview()` when the ref's line is the working line, else `set_preview(key, apex_trace)`, then `dock.review_fit`. `at_once=True` skips the wait (the dialog's opening selection). `close()` stops the timer, clears the preview if the review set it and it is still up, and calls `dock.end_review()`. With `dock` None, it does nothing.

`_run_velocity_dialog` makes one `FitReview`, connects `dialog.fit_highlighted` to `review.show`, calls `review.show(dialog.highlighted_ref(), at_once=True)`, and calls `review.close()` in its `finally` before `deleteLater`.

- [ ] **Step 1: Write the failing tests** (time is driven by waiting on the timer, `QTest.qWait(REVIEW_SETTLE_MS + 50)`, or by calling the timer's slot where a test must not sleep)

```python
def test_grid_dialog_shows_a_picked_fit_on_another_line_after_the_wait(plugin, drive_dialog):
    # select_row(2) (line 2's fit): at once, session.preview_key is None;
    # after the wait, preview_key == line 2, current_key unchanged,
    # highlight index points at fit-1, dock title starts "nsgeo Profile · PREVIEW:"
    # after reject(): preview_key None, highlight None, view back as before

def test_a_fit_on_the_shown_line_lights_at_once(plugin, drive_dialog):
    # select_row(1) (line 1's fit, the working line): highlight set with no wait, no preview

def test_stepping_rows_shows_only_the_row_it_settles_on(plugin, drive_dialog):
    # spy on session.preview_changed; select rows 2, 3, 2, 3 within the wait;
    # after the wait: one preview_changed, for row 3's line; loader asked for that line only

def test_the_dialog_opens_on_the_applied_fits_line(plugin, drive_dialog):
    # grid A's velocity applied from line 2's fit; inside exec, before any wait:
    # preview_key == line 2 and the fit is lit

def test_a_lines_dialog_for_a_line_not_open_previews_it(plugin, drive_dialog):
    # open_velocity_dialog(line 2) while line 1 is open; select its fit; after the wait it is previewed

def test_working_velocity_points_survive_a_review(plugin, drive_dialog):
    # two velocity points clicked on line 1; review line 2's fit; reject();
    # dock._velocity_points unchanged and drawn again

def test_deleting_the_reviewed_fit_moves_the_review_on(plugin, drive_dialog, monkeypatch):
    # review line 2's fit, delete it (QMessageBox.question -> Yes); no exception logged,
    # the deleted fit's curve gone, the selection's new ref (or None) reviewed

def test_a_review_left_open_ends_when_the_dialog_is_accepted(plugin, drive_dialog):
    # Apply with a preview up: preview cleared, the velocity applied as before
```

- [ ] **Step 2: Run them and see them fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_fit_review.py -q`
Expected: FAIL, `ModuleNotFoundError: nsgeo_qgis.ui.fit_review` (and the preview assertions).

- [ ] **Step 3: Implement `FitReview` and the `_run_velocity_dialog` change**; update the existing grid test's second assertion (line 2's fit lights once the wait has passed). Guide: after the paragraph on the velocity dialog, one paragraph: selecting a fit shows its line in the Profile panel, as a preview when it is not the open line, framed at 1:1 for the fit's velocity; closing the dialog returns to the open line.

- [ ] **Step 4: Run them and see them pass**, then the velocity tests and the guards:
`qgis_tests.sh packages/nsgeo-qgis/tests/qgis -k "velocity or fit_review or slot_guards or preview" -q` and the pure tier `/home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure -q` (`test_no_orphan_signals`, `test_plugin_boundary`). Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git commit -am "Fit review: selecting a fit in a velocity dialog shows its line on the profile (#185)"
```

### Task 4: Whole-branch check and the walkthrough

- [ ] **Step 1:** `ruff check` and `ruff format --check` on the changed files; the core tier (`.venv/bin/python -m pytest packages/nsgeo-core -q`), the pure tier, and `qgis_tests.sh full`. Expected: all PASS.
- [ ] **Step 2:** Write `firstmate/data/fit-review/walkthrough.md`: numbered steps on a copy of `~/nsgeo-reference/Sunnyside.orig` (never the original), each with what to do and what to expect: grid dialog, select a fit on another line, arrow through rows, a flagged fit, Cancel restores the working line and its zoom, a line's dialog from the Survey panel.
- [ ] **Step 3:** superpowers:requesting-code-review on the branch; fix what is real.
- [ ] **Step 4:** Push `fm/fit-review`, open the PR ("Fixes #185", what changed, the design answers, how it fits with PR #285), wait for CI green on every required job (QGIS 3.40 and 4.x included).
