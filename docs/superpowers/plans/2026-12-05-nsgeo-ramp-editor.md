# Slice ramp editor: histogram and live Min/Max (#239, #240) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the live Ramp… dialog (#183), show the slice's histogram above QGIS's stop strip on an amplitude axis (#239), and add Min and Max boxes that recolour the slice as they change (#240).

**Architecture:** QGIS's own Select Color Ramp dialog stays the host, as #183 left it. nsgeo puts three things into it, as it already puts Fewer stops: a range row (Min, Max, Log counts), a status line with **Follow each depth again**, and a histogram panel directly above the stop strip (`mStopEditor`), inset so that its left edge is the strip's 0 and its right edge the strip's 1. The histogram's axis is therefore the colour range, Min to Max. Counting is pure numpy in nsgeo-core; reading and changing the style's min/max rule lives in `own_colours`; the slice layer keeps the array it last drew so the dialog can count it.

**Tech Stack:** Python, numpy, PyQt via `qgis.PyQt`, QGIS 3.40 to 4.x; pytest tiers: core, pure, QGIS (`packages/nsgeo-qgis/scripts/qgis_tests.sh`).

**Spec:** the owner's answers to the nine design calls, `/home/jameszd/Documents/GitHub/firstmate/data/ramp-editor/design-questions.md` (all recommendations taken). In short:

1. Extend QGIS's dialog: histogram above the stop strip, axis = the colour range, values outside it given as a percentage at each end.
2. The histogram counts the whole slice on screen.
3. It is counted again for each new depth while the dialog is open.
4. A **Log counts** checkbox, ticked by default, remembered for the session only (not saved with the survey).
5. Min and Max are two number boxes; their arrows step by 1 % of the current range.
6. Changing an end switches the range to "User defined". A status line says what the range does now; when the dialog opened on a computed range and an end has since been changed, **Follow each depth again** puts that rule back and works the range out for the slice on screen.
7. The controls sit in the Ramp… dialog.
8. Cancel puts back the ramp, the range and its rule as they were when the dialog opened. OK keeps everything.
9. Out of scope: a symmetric-about-zero lock, the histogram for nsgeo colours, grey renderers.

The worker's own calls, accepted by the owner: about 2 px a bin; a thin zero line when 0 is inside the range; nodata not counted; the histogram panel about 120 px tall; Fewer stops stays; the title still gives the two end amplitudes.

## Global Constraints

- QGIS 3.40 is the oldest supported; enum members are read through `own_colours._member` where QGIS 3.42 renamed them.
- Every Qt slot guards its own body and never raises (`plugin.py`'s module docstring); log through `nsgeo_qgis.log.log`.
- GUI thread only for everything touching a layer.
- No new dependency: numpy and Qt painting only (as `ui/gain_strip.py`, `ui/trim_strip.py` do).
- The dialog stays modeless: the map keeps drawing while it is open.
- User-facing text in plain words, as the guide writes it: "Follow each depth again", "Log counts", "8 % below", "2 % above".
- Status line copy, exactly:
  - computed: `Range: min/max, worked out again for each depth` · `Range: cumulative cut 2–98 %, worked out again for each depth` (the style's own percentages, `:g`) · `Range: mean ± 2 SD, worked out again for each depth` (the style's factor, `:g`)
  - Updated canvas: `Range: fitted to the map view as it draws`
  - typed: `Range: typed, the same at every depth`

## Review Focus

1. **Min typed above Max (or equal).** The slice must not be recoloured over an empty or reversed range: the edit is refused (the box goes back to its last good value) and nothing is logged as an error. Test in Task 4.
2. **A slice with no finite value (all nodata), or a range with no width.** The histogram draws empty with no exception, and the boxes stay usable. Tests in Tasks 1 and 3.
3. **The boxes echoing back.** A range change from the dialog reaches the layer, comes back through `own_style_changed` → `_follow_live_ramp` → `LiveRamp.follow`, which sets the boxes again; that must not set the range a second time or switch a computed rule to typed. Test in Task 4 (a depth change under a computed rule leaves the rule computed).
4. **Cancel after the depth moved under a computed rule.** Cancel puts back the computed rule and works it out for the slice now on screen, not the range of the depth where the dialog opened. Test in Task 4.
5. **QGIS moves its stop strip's margins.** The histogram's 0 and 1 must stay under the strip's 0 and 1 on QGIS 3.40 and 4.x. Test in Task 3 measures the strip itself.

---

### Task 1: Count a slice over a colour range (nsgeo-core)

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/render.py` (next to `display_range`)
- Test: `packages/nsgeo-core/tests/test_render.py`

**Interfaces:**
- Produces: `RangeHistogram` (frozen dataclass: `counts: np.ndarray` of int, length `bins`; `below: float`; `above: float`, fractions 0–1 of the finite values) and `range_histogram(values: np.ndarray, lo: float, hi: float, bins: int) -> RangeHistogram`.

- [ ] **Step 1: Write the failing tests**

```python
def test_range_histogram_counts_inside_and_says_what_falls_outside():
    values = np.array([[-2.0, -0.5, 0.0], [0.5, 0.9, 3.0], [np.nan, np.inf, 1.0]])
    h = range_histogram(values, -1.0, 1.0, 4)
    assert h.counts.tolist() == [0, 1, 1, 3]      # 1.0 itself is in the last bin
    assert h.below == pytest.approx(1 / 7)         # -2.0; nan and inf not counted
    assert h.above == pytest.approx(1 / 7)         # 3.0

def test_range_histogram_of_nothing_finite_is_empty():
    h = range_histogram(np.full((3, 3), np.nan), -1.0, 1.0, 8)
    assert h.counts.tolist() == [0] * 8 and h.below == 0.0 and h.above == 0.0

def test_range_histogram_with_no_width_is_empty():
    h = range_histogram(np.arange(9.0).reshape(3, 3), 2.0, 2.0, 5)
    assert h.counts.tolist() == [0] * 5
```

- [ ] **Step 2: Run them, see them fail**

Run: `( cd /home/jameszd/.treehouse/nsgeo-38c840/2/nsgeo && PYTHONPATH=packages/nsgeo-core/src /home/jameszd/Documents/GitHub/nsgeo/.venv/bin/python -m pytest packages/nsgeo-core/tests/test_render.py -k range_histogram -q )`. The shared `.venv` has nsgeo installed editable from the main checkout, so `PYTHONPATH` must put this worktree's core source first.
Expected: FAIL, `range_histogram` cannot be imported.

- [ ] **Step 3: Implement `range_histogram` in `nsgeo/render.py`**

Finite values only (`np.isfinite`); `np.histogram(finite, bins=bins, range=(lo, hi))` for the counts; `below`/`above` are the shares of finite values `< lo` and `> hi`. `bins < 1`, `hi <= lo` or no finite value: zero counts of length `max(bins, 0)`, shares 0.0. Add both names to the module's public names if it keeps a list.

- [ ] **Step 4: Run the tests, see them pass**; also run the whole core tier's `test_render.py`.

- [ ] **Step 5: Commit** — `feat(core): count a slice over a colour range for the ramp editor (#239)`

---

### Task 2: The style's min/max rule, and the array the slice layer drew

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/own_colours.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/slice_layer.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_own_colours.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_slice_layer.py`

**Interfaces:**
- Produces, in `own_colours`:
  - `range_rule(layer: QgsRasterLayer | None) -> QgsRasterMinMaxOrigin | None` — a copy of the style's min/max settings, None when the renderer has none.
  - `set_range_rule(layer: QgsRasterLayer, rule: QgsRasterMinMaxOrigin) -> bool` — puts `rule` on a clone of the renderer (range and colours unchanged); False when the renderer has no min/max.
  - `set_typed_range(layer: QgsRasterLayer, lo: float, hi: float) -> bool` — `set_range`, then the rule's limits become `LIMIT_TYPED` ("User defined"), in one `setRenderer` so a single style signal fires. False when `set_range` is.
  - `follows_each_slice(layer: QgsRasterLayer | None) -> bool` — the rule is computed (in `_KINDS`) and its extent is not `EXTENT_UPDATED`.
  - `range_rule_text(layer: QgsRasterLayer | None) -> str` — the status line copy in Global Constraints.
- Produces, on `SliceLayer`:
  - `shown_array() -> np.ndarray | None` — the north-up array the layer reads now (kept by `update_north_up`; None after `clear()` and before the first draw).
  - `refit_own() -> bool` — `own_colours.refit` over that array, its geotransform and `self._view()`; not inside `self._busy`, so a change is reported through `own_style_changed` like a user's edit. False with no array or no own colours.

- [ ] **Step 1: Write the failing tests** (in `test_plugin_own_colours.py`, using its `layer` fixture, `_set_origin` and `own_colours.seed_style(layer, "seismic", 4.0, False)` to start)

```python
def test_typing_a_range_switches_a_computed_rule_to_user_defined(layer):
    _set_origin(layer, own_colours.LIMIT_CUT, lower=0.02, upper=0.98)
    assert own_colours.follows_each_slice(layer)
    assert own_colours.set_typed_range(layer, -1.5, 2.5)
    assert own_colours.style_range(layer) == pytest.approx((-1.5, 2.5))
    assert layer.renderer().minMaxOrigin().limits() == own_colours.LIMIT_TYPED
    assert not own_colours.follows_each_slice(layer)

def test_a_rule_read_and_put_back_works_out_again(layer):
    _set_origin(layer, own_colours.LIMIT_MIN_MAX)
    rule = own_colours.range_rule(layer)
    own_colours.set_typed_range(layer, -1.0, 1.0)
    assert own_colours.set_range_rule(layer, rule)
    assert own_colours.style_range(layer) == pytest.approx((-1.0, 1.0)), "the rule alone moves no end"
    assert own_colours.refit(layer, _ramp_values(), GT)
    assert own_colours.style_range(layer) == pytest.approx((-4.0, 6.0))

@pytest.mark.parametrize(("limits", "kwargs", "text"), [
    ("LIMIT_MIN_MAX", {}, "Range: min/max, worked out again for each depth"),
    ("LIMIT_CUT", {"lower": 0.02, "upper": 0.98}, "Range: cumulative cut 2–98 %, worked out again for each depth"),
    ("LIMIT_STD_DEV", {"factor": 1.5}, "Range: mean ± 1.5 SD, worked out again for each depth"),
    ("LIMIT_TYPED", {}, "Range: typed, the same at every depth"),
])
def test_the_status_line_says_what_the_range_does(layer, limits, kwargs, text):
    _set_origin(layer, getattr(own_colours, limits), **kwargs)
    assert own_colours.range_rule_text(layer) == text

def test_the_status_line_for_updated_canvas(layer):
    _set_origin(layer, own_colours.LIMIT_MIN_MAX, extent=own_colours.EXTENT_UPDATED)
    assert own_colours.range_rule_text(layer) == "Range: fitted to the map view as it draws"
    assert not own_colours.follows_each_slice(layer)
```

In `test_plugin_slice_layer.py` (its existing fixtures for a drawn layer):
`test_the_layer_keeps_the_array_it_draws_and_forgets_it_on_clear` (after `update_north_up(array, …)`, `shown_array()` equals `array`; after `clear()`, None) and `test_refit_own_works_a_computed_rule_out_again_and_reports_it` (own colours on, rule set to min/max over a typed range, `refit_own()` is True, the range is the array's min and max, and `own_style_changed` fired once).

- [ ] **Step 2: Run them, see them fail** — `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_own_colours.py packages/nsgeo-qgis/tests/qgis/test_plugin_slice_layer.py -q` (run from the worktree root with `NSGEO_QGIS_PYTHON=/home/jameszd/Documents/GitHub/nsgeo/.venv-qgis/bin/python`). Expected: FAIL on the missing names.

- [ ] **Step 3: Implement** the five `own_colours` functions and the two `SliceLayer` methods with the signatures above. `range_rule` copies through `QgsRasterMinMaxOrigin(origin)` if the binding has a copy constructor on QGIS 3.40, else by reading the origin back from `renderer.clone()`. `range_rule_text` reads the percentages as `origin.cumulativeCutLower() * 100` and `cumulativeCutUpper() * 100`. Keep the module docstring's list of what `own_colours` does up to date (one bullet for the rule).

- [ ] **Step 4: Run the two files, see them pass**

- [ ] **Step 5: Commit** — `feat: read, type and put back a slice style's min/max rule; the slice layer keeps what it drew (#240)`

---

### Task 3: The histogram panel

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/ramp_histogram.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_ramp_histogram.py`

**Interfaces:**
- Consumes: `nsgeo.render.range_histogram` (Task 1); `nsgeo_qgis.ui.view_transform.nice_ticks` for the axis.
- Produces: `class RampHistogram(QWidget)` with
  - `STRIP_INSET = 7` (module constant): px from each side of the widget to the stop strip's 0 and 1 (measured on QGIS 3.44: `QgsGradientStopEditor` paints the gradient from x = 7 to width − 7).
  - `set_values(values: np.ndarray | None) -> None`, `set_range(lo: float, hi: float) -> None`, `set_log(on: bool) -> None` — each recounts as needed and repaints.
  - `x_of(value: float) -> float` — the widget x of an amplitude (STRIP_INSET at `lo`, `width() - STRIP_INSET` at `hi`).
  - `histogram() -> RangeHistogram | None` — what is drawn now (for tests).
  - `edge_text() -> tuple[str, str]` — the two end notes, `("8 % below", "2 % above")`; an empty string for 0 %; under 1 % but not 0 shown as `"<1 % below"`.
  - Fixed height 120 px; bins = `max(8, (width() - 2 * STRIP_INSET) // 2)`; counts drawn as `log1p(count)` when log is on, scaled to the tallest bin; a thin zero line when `lo < 0 < hi`; tick labels from `nice_ticks(lo, hi, 5)` along the bottom, formatted `:g`.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_histogram_counts_the_slice_over_the_range(qgis_app):
    w = RampHistogram(); w.resize(300, 120)
    w.set_values(np.array([[-2.0, -0.5, 0.5, 0.6, 3.0]])); w.set_range(-1.0, 1.0)
    h = w.histogram()
    assert h.counts.sum() == 3
    assert w.edge_text() == ("20 % below", "20 % above")

def test_log_counts_raise_the_tails(qgis_app):
    # one tall bin and one short: the short bar is taller under log
    ...  # grab the widget with log on and off; the short bar's painted height is greater with log

def test_an_empty_slice_draws_without_bars(qgis_app):
    w = RampHistogram(); w.resize(300, 120)
    w.set_values(np.full((4, 4), np.nan)); w.set_range(-1.0, 1.0)
    w.grab()  # paints without raising
    assert w.histogram().counts.sum() == 0 and w.edge_text() == ("", "")

def test_the_histogram_lines_up_with_qgis_stop_strip(qgis_app):
    # A QgsGradientStopEditor and a RampHistogram at the same width (300 and 501):
    # grab the editor with a red→blue ramp and a green stop at 0.5, find the
    # columns where the gradient starts and ends and the green column, and
    # assert x_of(lo), x_of(hi) and x_of(mid) are each within 1 px of them.
```

- [ ] **Step 2: Run, see them fail** (module missing).
- [ ] **Step 3: Implement `RampHistogram`** as specified. Recount only when values, range or width change (cache the finite values per `set_values` so a range drag does not re-filter the slice). Palette colours from the widget's `palette()` so it reads in dark themes.
- [ ] **Step 4: Run, see them pass.**
- [ ] **Step 5: Commit** — `feat: a histogram panel that lines up with QGIS's stop strip (#239)`

---

### Task 4: Put it into the live ramp, with Min, Max, Log counts, the status line and the new Cancel

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/live_ramp.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`LiveRamp(...)` construction near line 600; `_follow_live_ramp`)
- Modify: `docs/guide/getting-started.md` (the Ramp… paragraph, around line 862); `README.md` only if its Ramp… line is now wrong
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_site_scope.py` (next to the #183 live ramp tests, reusing `_open_ramp`, `_stops`, `_range`, `_with_white_at`, `_events`)

**Interfaces:**
- Consumes: Task 2's `own_colours` functions and `SliceLayer.shown_array` / `refit_own`; Task 3's `RampHistogram`.
- Produces: `LiveRamp(layer, parent=None, *, values: Callable[[], np.ndarray | None] = lambda: None, refit: Callable[[], bool] = lambda: False)`; while open, attributes `histogram: RampHistogram`, `min_box`, `max_box: QDoubleSpinBox`, `log_check: QCheckBox`, `rule_label: QLabel`, `follow_button: QPushButton` (all None when closed, as `stops_spin` is). `follow()` now also refreshes the boxes (signals blocked), the histogram's values and range, the status line, and whether Follow each depth again shows. An instance attribute `log_counts = True` on the plugin's one `LiveRamp` (built once in `initGui`, so it lives as long as the QGIS session) carries the Log counts choice; a class attribute would leak from one test's plugin to the next.

Layout inside QGIS's dialog, top to bottom around `mStopEditor`: the range row (`Min [box]`, stretch, `Log counts`, stretch, `Max [box]`), the status row (`rule_label`, stretch, `follow_button`), the histogram, then QGIS's stop strip, then Fewer stops as today. Boxes: `setDecimals` enough for 4 significant figures of the range, `setKeyboardTracking(False)` so typing applies on Enter or leaving the box while arrows and wheel apply at once, single step = 1 % of `hi - lo` at the time the dialog opens or follows.

Behaviour:
- A box change: if the new `lo >= hi`, put the box back to the style's value and do nothing else. Otherwise `own_colours.set_typed_range(layer, lo, hi)` and repaint; the histogram takes the new range.
- `follow_button` is visible only when the rule the dialog opened with `follows_each_slice` and the layer's rule now does not. Clicking it: `set_range_rule(layer, opening rule)`, then `refit()`, then `follow()`.
- Open: keep the opening ramp (as today), the opening rule (`range_rule`) and range (`style_range`).
- Cancel (`_on_rejected`): `set_ramp(opening ramp)`, `set_range_rule(opening rule)`, `set_range(opening range)`, then, if the opening rule `follows_each_slice`, `refit()`; repaint.
- The plugin passes `values=lambda: self.slice_layer.shown_array() if self.slice_layer else None` and `refit=lambda: bool(self.slice_layer and self.slice_layer.refit_own())`.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_ramp_shows_the_slices_histogram_over_its_range(plugin):
    dialog = _open_ramp(plugin)
    live = plugin._live_ramp
    lo, hi = _range(plugin)
    assert (live.min_box.value(), live.max_box.value()) == pytest.approx((lo, hi), rel=1e-3)
    h = live.histogram.histogram()
    assert h is not None and h.counts.sum() > 0
    assert live.log_check.isChecked(), "log counts to start"
    editor = dialog.findChild(QWidget, "mStopEditor")
    assert live.histogram.width() == editor.width()
    assert live.histogram.geometry().bottom() < editor.geometry().top(), "directly above the strip"

def test_changing_max_recolours_at_once_and_switches_to_typed_numbers(plugin):
    # rule set to cumulative cut first (as the #183 depth test does with min/max)
    # live.max_box.setValue(hi / 2): _range(plugin)[1] == hi / 2 before OK;
    # limits are LIMIT_TYPED; rule_label.text() == "Range: typed, the same at every depth";
    # follow_button is visible; the session's remembered style equals style_text(layer)

def test_a_reversed_range_is_refused(plugin):
    # live.min_box.setValue(live.max_box.value() + 1): the range is unchanged and the box is back

def test_follow_each_depth_again_puts_the_rule_back(plugin):
    # cumulative cut, change Max, click follow_button: limits are LIMIT_CUT again,
    # the range is display_range of the slice on screen, follow_button hidden,
    # rule_label is the cumulative cut copy

def test_the_histogram_and_boxes_follow_the_depth_under_a_computed_rule(plugin):
    # min/max rule; move dock.slice_slider to 3 then 9: the boxes equal _range(plugin)
    # at each depth, the histogram's counts differ between the two depths,
    # and the rule is still min/max (the boxes' echo did not switch it to typed)

def test_cancel_puts_back_the_ramp_the_range_and_its_rule(plugin):
    # cumulative cut; open; move a stop; change Max; move the depth slider;
    # dialog.reject(): stops as before, limits LIMIT_CUT, the range is the cut of
    # the slice now on screen (not the opening depth's)

def test_cancel_puts_back_a_typed_range(plugin):
    # typed rule (the seed); open; change Min; reject: the opening range exactly

def test_log_counts_is_kept_for_the_session(plugin):
    # untick log_check, close with OK, open again: log_check unticked
```

- [ ] **Step 2: Run them, see them fail** — `qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_site_scope.py -k "ramp or cancel or log_counts or follow_each" -q`
- [ ] **Step 3: Implement** in `live_ramp.py` and wire in `plugin.py`, as specified above; update the module docstring (what the dialog now holds; what Cancel puts back). Keep `_on_finished` clearing every new attribute.
- [ ] **Step 4: Run them and the existing #183 live ramp tests, see all pass**; then `test_plugin_slices_dock.py -k ramp` and `tests/pure/test_no_orphan_signals.py`.
- [ ] **Step 5: Guide** — rewrite the Ramp… paragraph of `docs/guide/getting-started.md`: the histogram above the stops and what its two end notes mean, Log counts, Min and Max and that changing one makes the range typed, Follow each depth again, and Cancel now putting back the range too. Check the README's Ramp… mention and correct it only if it is now wrong.
- [ ] **Step 6: Commit** — `feat: the slice histogram and live Min/Max in Ramp… (#239, #240)`

---

## Finish

- [ ] Run the core tier, the pure tier, and the QGIS tier files touched (`test_plugin_own_colours.py`, `test_plugin_slice_layer.py`, `test_plugin_ramp_histogram.py`, `test_plugin_site_scope.py`, `test_plugin_slices_dock.py`), plus `ruff check` and `ruff format --check` from the worktree root.
- [ ] Whole-branch review (superpowers:requesting-code-review), fix what it finds.
- [ ] Walkthrough for the owner on the Sunnyside site: `/home/jameszd/Documents/GitHub/firstmate/data/ramp-editor/walkthrough.md`.
- [ ] PR: "Fixes #239", "Fixes #240", what changed, the design answers it follows.
