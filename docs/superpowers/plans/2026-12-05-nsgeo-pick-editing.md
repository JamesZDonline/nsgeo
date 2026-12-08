# Deleting and undoing picks on the profile (#36) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Right-click (or Shift+right-click) deletes a pick on the profile, and Ctrl+Z on the profile undoes this session's pick actions, so a misplaced pick is fixed without leaving the profile.

**Architecture:** The pick store (`SiteLayers`) gains three provider-level operations: `write_pick` returns the new fid, `take_pick` deletes a row and returns a snapshot of it, and `put_back` writes a snapshot back. `SiteSession` owns the undo history. It records each add and delete, then undoes them newest first, refusing what it cannot honour. `ProfileView` hit-tests and outlines a marker and emits an index. `ProfileDock` maps that index to a fid and owns the Undo key. `plugin.py` relays both to the session and puts the result on the message bar.

**Tech Stack:** Python 3, PyQt via `qgis.PyQt`, QGIS data providers, pytest (QGIS tier offscreen).

**Spec:** `docs/superpowers/specs/2026-12-05-nsgeo-pick-editing-design.md`

## Global Constraints

- Grab distance: `PICK_GRAB_PX = 10.0`, measured in screen pixels from the pick's point (the marker's tip, `_pick_positions`). The nearest pick wins.
- A pick can be deleted with a right-click in Pick mode, or with Shift+right-click in any mode. A plain right-click in Velocity mode keeps discarding fit points.
- There is no confirmation dialog and no redo. The history is cleared on `close_site`, which every site open also runs through.
- The delete message: `Deleted the pick at trace {trace}, {time_ns:.1f} ns on {key}. Ctrl+Z in the profile puts it back.` On a cut the position reads `at {distance_m:.2f} m, {time_ns:.1f} ns on cut {cut.name}` instead.
- The refusal for unsaved map edits: `this pick has unsaved edits on the map; save or discard the picks layer's edits first`.
- The refusal on a preview: `picks are deleted on the working line; this is a preview — select the line on the map to work on it`.
- The message when there is nothing to undo: `Nothing to undo: no pick has been made or deleted in the profile since the site was opened.`
- Every Qt slot and virtual guards its own body (module docstrings, `test_plugin_slot_guards.py`). The session raises, and `plugin.py` catches and reports on the message bar.
- A signal that carries a fid is declared `"qint64"`, never `int` (see `pick_tool.py`'s docstring: wrap past 2**31).

## Review Focus

1. A right-click during a left drag-select must neither commit nor clear that selection (Plan 2 defect I4). The test goes in Task 3.
2. A pick with an unsaved attribute change in the edit buffer is refused, and the row is untouched on disk. The test goes in Task 2.
3. Delete, then undo, then undo again must undo the original add through the restored row's new fid, not the dead one. The test goes in Task 2.
4. Two markers within reach of one click: the nearest is deleted, not the first in the list. The test goes in Task 3.
5. A cut with a pick on another clock, so it is not drawn, keeps the view index and the fid aligned, and right-click deletes the pick that was clicked. The test goes in Task 4.

---

### Task 1: Store operations — fids, take and put back

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/layers.py` (`write_pick` ~2162, `picks_for` ~2252, new methods beside them, new `PickSnapshot` beside `PickRow` ~200)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_pick_editing.py` (new; reuse `populated`, `KEY1` and `_loaded_pick` by importing them from `test_plugin_layers`)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class PickSnapshot: fid: int; pick: Pick; attributes: dict[str, Any]; geometry_wkb: bytes | None`. The attributes are keyed by field name, every field except `fid`, read raw from the provider.
  - `SiteLayers.write_pick(pick: Pick) -> int` returns the fid the provider assigned (from `addFeatures`' returned features).
  - `SiteLayers.pick_ids_for(key: str) -> list[tuple[int, Pick]]` lists committed and buffered rows as `picks_for` reads them, in the same (trace, time) order. `picks_for` becomes `[p for _, p in pick_ids_for(key)]`.
  - `SiteLayers.take_pick(fid: int) -> PickSnapshot` reads the committed row from the provider, deletes it through the provider, deselects it, and triggers a repaint. It raises `KeyError` if no committed row has that fid, and `RuntimeError` naming the provider's reason if the delete fails.
  - `SiteLayers.put_back(snapshot: PickSnapshot) -> int` adds one feature with `snapshot.attributes` set by name (only names the layer still has). Geometry comes from `_pick_point(snapshot.pick)` when that gives a point, and otherwise from `geometry_wkb`. It returns the new fid. It raises `RuntimeError` on a failed write, and applies the same CRS guard as `write_pick` (factor that guard out and share it).

- [ ] **Step 1: Write the failing tests**

```python
def test_write_pick_returns_the_fid_of_the_new_row(populated):
    session, layers, _ = populated
    pick = _loaded_pick(session)
    [(fid, got)] = layers.pick_ids_for(KEY1)
    assert got == pick and fid >= 0

def test_take_pick_deletes_the_row_and_put_back_restores_every_attribute(populated):
    session, layers, _ = populated
    _loaded_pick(session)
    [(fid, _)] = layers.pick_ids_for(KEY1)
    layer = layers.layers["picks"]
    layer.dataProvider().changeAttributeValues(
        {fid: {layer.fields().indexOf("note"): "kept", layer.fields().indexOf("feature_id"): "s1"}}
    )
    before = {f.name(): next(layer.getFeatures())[f.name()] for f in layer.fields() if f.name() != "fid"}
    layer.selectByIds([fid])
    snap = layers.take_pick(fid)
    assert layers.pick_ids_for(KEY1) == []
    assert fid not in layer.selectedFeatureIds()
    new = layers.put_back(snap)
    row = next(layer.getFeatures())
    assert new != fid and row.id() == new
    assert {n: row[n] for n in before} == before  # note, feature_id, created... all verbatim
    assert not row.geometry().isNull()

def test_take_pick_of_an_unknown_fid_raises_key_error(populated):
    session, layers, _ = populated
    with pytest.raises(KeyError):
        layers.take_pick(9999)

def test_put_back_places_the_pick_on_the_lines_current_geometry(populated):
    session, layers, _ = populated
    _loaded_pick(session)
    [(fid, _)] = layers.pick_ids_for(KEY1)
    snap = layers.take_pick(fid)
    moved = dataclasses.replace(session.grid("A"), origin=(510.0, 700.0))
    session.replace_grid("A", moved)
    new = layers.put_back(snap)
    point = next(layers.layers["picks"].getFeatures()).geometry().asPoint()
    expected = layers._pick_point(snap.pick)
    assert (point.x(), point.y()) == pytest.approx((expected.x(), expected.y()))
```

(Check the field name of `Grid`'s origin and the `replace_grid` signature against `session.py` when writing the test. The assertion is what is fixed: the point is the current `_pick_point`, not the snapshot's old WKB.)

- [ ] **Step 2: Run them and see them fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_pick_editing.py -q`
Expected: FAIL (`pick_ids_for` / `take_pick` / `put_back` not defined).

- [ ] **Step 3: Implement the interfaces above in `layers.py`**

- [ ] **Step 4: Run them, plus the existing pick tests, and see them pass**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_pick_editing.py packages/nsgeo-qgis/tests/qgis/test_plugin_layers.py packages/nsgeo-qgis/tests/qgis/test_plugin_cut_picks.py -q`
Expected: PASS

- [ ] **Step 5: Commit** — `git commit -m "Picks: the store returns fids and can take a row out and put it back (#36)"`

### Task 2: Session — delete, history, undo

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py` (`add_pick`, `add_cut_pick`, `close_site`, new methods after `picks_for`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_pick_editing.py`

**Interfaces:**
- Consumes: Task 1's `write_pick -> int`, `pick_ids_for`, `take_pick`, `put_back`, `PickSnapshot`, and the existing `SiteLayers.unsaved_among(fids) -> set[int]` and `pick_rows(fids) -> list[PickRow]`.
- Produces:
  - `SiteSession.picks_with_ids(key: str) -> list[tuple[int, Pick]]` returns `[]` when no store is attached, as `picks_for` does.
  - `SiteSession.delete_pick(key: str, fid: int) -> str` returns the delete message from Global Constraints. It raises `ValueError` if `key != current_key`, with the same wording style as `add_pick`. It raises `RuntimeError` if no store is attached. It raises `ValueError` with the unsaved-edits refusal if `fid in store.unsaved_among([fid])`. It raises `KeyError` if `fid` is not one of `key`'s rows. It emits `picks_changed` after the delete.
  - `SiteSession.undo_pick() -> str` undoes the newest history entry and returns the message for the bar. It does not raise when the history is empty: it returns the nothing-to-undo message. It emits `picks_changed` when it changed the table.
  - History: `self._pick_history: list[_PickAction]`, with a private frozen dataclass `_PickAction(kind: Literal["added", "deleted"], fid: int, pick: Pick, snapshot: PickSnapshot | None)`. `add_pick` and `add_cut_pick` append `added`, and `delete_pick` appends `deleted`. `close_site` clears it.
- Undo rules, newest entry first, and the entry is always popped:
  - `deleted`: `put_back(snapshot)` gives a new fid. Every older entry whose `fid` is the old fid gets the new one. The message reads `Put back the pick at … on {key}.`, with the same position wording as the delete message.
  - `added`: if the fid is not among the committed rows (`pick_rows([fid])` is empty), the message is `The pick at … on {key} was already removed; nothing to undo for it.` If the fid has unsaved map edits, or the row's `note` or `feature_id` differ from those recorded, the row is left in place and the message is `The pick at … on {key} has been changed since it was made, so it was left in place; right-click it to delete it.` Otherwise `take_pick(fid)` runs and the message is `Removed the pick at … on {key}.`

- [ ] **Step 1: Write the failing tests**

```python
def test_delete_pick_removes_the_row_and_says_how_to_get_it_back(populated):
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    [(fid, _)] = session.picks_with_ids(KEY1)
    seen = []
    session.picks_changed.connect(lambda: seen.append(1))
    text = session.delete_pick(KEY1, fid)
    assert text == f"Deleted the pick at trace 30, 20.0 ns on {KEY1}. Ctrl+Z in the profile puts it back."
    assert session.picks_for(KEY1) == [] and seen == [1]

def test_delete_pick_refuses_a_line_that_is_not_the_working_one(populated):
    # pick on KEY1, then open KEY2: delete_pick(KEY1, fid) raises ValueError; the row stays

def test_delete_pick_refuses_a_pick_with_unsaved_map_edits(populated):
    session, layers, _ = populated
    _loaded_pick(session)
    [(fid, _)] = session.picks_with_ids(KEY1)
    layer = layers.layers["picks"]
    layer.startEditing()
    layer.changeAttributeValue(fid, layer.fields().indexOf("note"), "typing")
    with pytest.raises(ValueError, match="unsaved edits on the map"):
        session.delete_pick(KEY1, fid)
    assert [r.fid for r in layers.pick_rows([fid])] == [fid]  # still on disk
    layer.rollBack()

def test_undo_after_a_delete_puts_the_pick_back_exactly(populated):
    # note + feature_id set through the provider, delete, undo: the row is back with both,
    # the message starts "Put back the pick at trace 30, 20.0 ns"

def test_undo_after_a_pick_removes_it(populated):
    # _loaded_pick, undo_pick() == f"Removed the pick at trace 30, 20.0 ns on {KEY1}."; no rows

def test_undo_walks_back_through_a_delete_to_the_original_add(populated):
    session, layers, _ = populated
    _loaded_pick(session)
    [(fid, _)] = session.picks_with_ids(KEY1)
    session.delete_pick(KEY1, fid)
    session.undo_pick()                     # back, under a new fid
    assert len(session.picks_for(KEY1)) == 1
    assert session.undo_pick().startswith("Removed the pick")  # follows the new fid
    assert session.picks_for(KEY1) == []

def test_undo_leaves_a_pick_that_gained_a_note_and_drops_the_entry(populated):
    # pick, set note via provider: undo_pick() says "has been changed since it was made";
    # the row stays; a second undo_pick() returns the nothing-to-undo message

def test_undo_of_a_pick_removed_on_the_map_says_so(populated):
    # pick, provider.deleteFeatures([fid]): undo_pick() says "was already removed"

def test_undo_acts_on_another_line_and_names_it(populated):
    # pick on KEY1, open KEY2 (load its profiles), undo_pick() names KEY1 and removes its pick

def test_nothing_to_undo_and_closing_the_site_clears_the_history(populated):
    # empty: undo_pick() == the nothing-to-undo message; pick, close_site(): history is empty
    # (assert through undo_pick() after reopening returns the nothing-to-undo message)
```

Write the bodies left as comments in the style of the full ones, with the assertions named in each comment.

- [ ] **Step 2: Run them and see them fail** (same command as Task 1). Expected: FAIL, `delete_pick` / `undo_pick` / `picks_with_ids` not defined.

- [ ] **Step 3: Implement the interfaces and undo rules above in `session.py`**

The position wording is one private helper, `_pick_place(pick: Pick) -> str`. It returns `at trace {trace}, {time:.1f} ns on {key}` for a line and `at {distance:.2f} m, {time:.1f} ns on cut {name}` for a cut. When the cut is gone, it falls back to the key.

- [ ] **Step 4: Run Task 1's command and see it pass**

- [ ] **Step 5: Commit** — `git commit -m "Picks: the session deletes a pick and undoes this session's pick actions (#36)"`

### Task 3: View — hit test, outline, right-click

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_view.py` (constants ~110, signals ~179, `set_picks` ~773, `_paint_picks` ~1368, `_handle_mouse_press` ~1608, `_handle_mouse_move`, `leaveEvent`, `event`, a new `keyPressEvent`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_profile_view.py` (the `view` fixture)

**Interfaces:**
- Produces:
  - `PICK_GRAB_PX = 10.0`
  - `pick_delete_requested = pyqtSignal(int)` carries an index into the list last given to `set_picks`.
  - `undo_requested = pyqtSignal()`
  - `ProfileView.pick_at(x: float, y: float) -> int | None` takes local coordinates. It returns the nearest pick within `PICK_GRAB_PX` in screen space, or `None`.
  - `ProfileView.hovered_pick() -> int | None` returns the outlined marker's index.
  - Delete is armed when `shift or self._pick_mode`. On a right press, after the axis-strip check and before the Velocity discard: if delete is armed, the press is inside the image and `pick_at` hits, emit `pick_delete_requested` and return. A Shift+right press that misses returns, so it does not discard a fit point. Otherwise the existing path runs unchanged. The right press touches no left-gesture state.
  - Outline: on a button-less move, `_hover_pick = pick_at(x, y)` while armed (the move event's modifiers), and `None` otherwise. Repaint only when it changes. It is cleared by `set_picks`, `clear` and `leaveEvent`. `_paint_picks` draws the hovered marker with a 2 px pen in `CURSOR_COLOUR` instead of the 1 px white one.
  - Undo key: `event()` accepts a `ShortcutOverride` whose key event `matches(QKeySequence.StandardKey.Undo)`, so QGIS's own Undo action does not take it while the view has focus. `keyPressEvent` emits `undo_requested` for that key and passes every other key to `super()`. `setFocusPolicy(Qt.FocusPolicy.ClickFocus)` in `__init__`, if the view has no focus policy yet.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_right_click_in_pick_mode_deletes_the_nearest_pick(view):
    v = view
    v.set_picks([(100, 10.0), (101, 10.0)])
    (x1, y1), (x2, y2) = v._pick_positions(v.transform)
    assert 0 < x2 - x1 < 10  # both in reach
    got = []
    v.pick_delete_requested.connect(got.append)
    v.set_pick_mode(True)
    _right_click(v, x2 - 1, y2)
    assert got == [1]

def test_a_right_click_deletes_only_within_ten_pixels(view):
    # one pick; pick mode on; right-click at dx=12 emits nothing, at dx=8 emits [0]

def test_a_plain_right_click_with_pick_off_deletes_nothing_and_shift_does(view):
    # pick mode off: plain right-click on the marker -> []; Shift+right-click -> [0]

def test_shift_right_click_in_velocity_mode_deletes_a_pick_not_a_fit_point(view):
    # velocity mode on, one pick and one velocity point at the same place:
    # Shift+right-click emits pick_delete_requested and not velocity_point_discarded;
    # a plain right-click emits velocity_point_discarded and not pick_delete_requested

def test_a_right_click_during_a_drag_select_leaves_the_drag_alone(view):
    # pick mode off; left press at x=100, move to x=300 (send_move_while_pressed), Shift+right
    # click on a pick, left release: range_selected fired once with the drag's span, and
    # selection_cleared never fired

def test_the_marker_under_the_pointer_is_outlined_only_while_delete_is_armed(view):
    # pick mode on, move over the marker: hovered_pick() == 0; move away: None;
    # pick mode off, plain move over it: None; set_picks([]) clears it

def test_ctrl_z_on_the_view_asks_for_undo(view):
    got = []
    v = view
    v.undo_requested.connect(lambda: got.append(1))
    QTest.keyClick(v, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert got == [1]
```

`_right_click(v, x, y, mods=NO_MOD)` is a local helper that sends a QTest right `mouseClick` at `image_rect().topLeft() + (x, y)`, rounded. Write the commented bodies with the assertions their comments name.

- [ ] **Step 2: Run them and see them fail**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_view.py -q -k "right_click or outlined or ctrl_z"`
Expected: FAIL (no `pick_delete_requested` / `undo_requested` / `hovered_pick`).

- [ ] **Step 3: Implement the interfaces above in `profile_view.py`**

- [ ] **Step 4: Run the whole view file and the velocity-fit file (right-click discard must be unchanged), and see them pass**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_profile_view.py packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_fit.py packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_box.py -q`
Expected: PASS

- [ ] **Step 5: Commit** — `git commit -m "Profile: right-click deletes the pick under the pointer, Ctrl+Z asks for undo (#36)"`

### Task 4: Dock and plugin — wire it end to end

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (signals ~495, connections ~777, `_refresh_picks` ~1547, `_cut_pick_points` ~1588, a new slot beside `_pick`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (connections ~496, new slots beside `_on_pick_requested` ~2949)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_pick_editing.py` (a `plugin` fixture built as in `test_plugin_velocity_fit.py`, and the cut `opened` fixture pattern from `test_plugin_cut_picks.py`)

**Interfaces:**
- Consumes: Task 2's `picks_with_ids`, `delete_pick`, `undo_pick`, and Task 3's `pick_delete_requested(int)` and `undo_requested`.
- Produces:
  - `ProfileDock.pick_delete_requested = pyqtSignal(str, "qint64")`, carrying the displayed key and the fid.
  - `ProfileDock.pick_undo_requested = pyqtSignal()`
  - `ProfileDock._pick_ids: list[int]` stays parallel to what `_refresh_picks` gives `view.set_picks`. For a cut, `_cut_pick_points` returns `(points, ids, other)`, and a pick skipped for its clock or for having no distance is skipped from both lists. It is `[]` whenever the picks are.
  - `ProfileDock._on_pick_delete_requested(index: int)`: on a preview, emit `error` with the preview refusal. Otherwise emit `pick_delete_requested(self._key, self._pick_ids[index])`. It is guarded like `_pick`, and an index out of range is logged, not raised.
  - `view.undo_requested` is re-emitted as `pick_undo_requested`, through a guarded slot.
  - `plugin._on_pick_delete_requested(key: str, fid: int)` shows `session.delete_pick(key, fid)`'s text with `self.message(text, Qgis.MessageLevel.Info)`. On any exception it shows `could not delete the pick: {exc}` at `Warning`.
  - `plugin._on_pick_undo_requested()` shows `session.undo_pick()`'s text at `Info`, and on an exception `could not undo: {exc}` at `Warning`.

- [ ] **Step 1: Write the failing tests**

```python
def test_right_click_on_a_pick_in_the_profile_deletes_it_from_the_layer(plugin):
    v = plugin.profile_dock.view
    _check(plugin.act_pick)
    _click(v, 40, 30)                                   # make a pick
    assert len(_rows(plugin)) == 1
    (p,) = v._pick_positions(v.transform)
    _right_click(v, *p)
    assert _rows(plugin) == [] and v._picks == []
    assert "Ctrl+Z in the profile puts it back" in _last_message(plugin)

def test_ctrl_z_in_the_profile_puts_the_deleted_pick_back(plugin):
    # as above, then QTest.keyClick(v, Key_Z, Ctrl): one row again, one marker again

def test_ctrl_z_after_a_pick_removes_it(plugin):
    # _click to pick, Ctrl+Z on the view: no rows, no markers

def test_right_click_on_a_preview_deletes_nothing_and_says_why(plugin):
    # pick on line 1, preview line 2... (use session.set_preview on the line with the pick
    # while line 2 is working), Shift+right-click on its marker: row stays,
    # the error text says "this is a preview"

def test_a_cut_pick_on_another_clock_does_not_shift_which_pick_is_deleted(opened):
    # two cut picks: write the first with a provenance on another time base so it is not drawn,
    # the second normally; right-click the one drawn marker in pick mode: exactly the second
    # row is gone, the first remains
```

`_check`, `_click`, `_right_click`, `_rows` and `_last_message` are local helpers. `_last_message` reads the text of the last `fake_iface.messageBar()` push, whichever way the `fake_iface` fixture records them (see `conftest.py`). Write the commented bodies with the assertions their comments name.

- [ ] **Step 2: Run them and see them fail** (Task 1's command). Expected: FAIL (nothing is wired).

- [ ] **Step 3: Implement the dock and plugin interfaces above**

- [ ] **Step 4: Run the touched tiers and see them pass**

Run: `packages/nsgeo-qgis/scripts/qgis_tests.sh packages/nsgeo-qgis/tests/qgis/test_plugin_pick_editing.py packages/nsgeo-qgis/tests/qgis/test_plugin_profile_dock.py packages/nsgeo-qgis/tests/qgis/test_plugin_cut_picks.py packages/nsgeo-qgis/tests/qgis/test_plugin_slot_guards.py -q` and `python -m pytest packages/nsgeo-qgis/tests/pure -q` (this includes `test_no_orphan_signals`)
Expected: PASS

- [ ] **Step 5: Commit** — `git commit -m "Profile: deleting and undoing picks reach the session and the message bar (#36)"`

### Task 5: Documentation and the whole run

**Files:**
- Modify: `docs/guide/getting-started.md` (Step 6, "Make a pick", ~650-667)
- Modify: `packages/nsgeo-qgis/README.md` ("Picking")
- Outside the repo: `/home/jameszd/Documents/GitHub/firstmate/data/pick-edit/walkthrough.md`

- [ ] **Step 1: Guide.** Add a bullet to Step 6 saying that a right-click on a pick with **Pick** on deletes it, Shift+right-click deletes it with **Pick** off, and the marker under the pointer is outlined first. Add a bullet saying that Ctrl+Z (Cmd+Z on a Mac) in the profile undoes the last pick you made or deleted there, and earlier ones in turn, until the site is closed. Add a bullet saying that a pick with unsaved edits on the map cannot be deleted from the profile until those edits are saved or discarded. Change "To move a pick along its line, delete it and pick again on the profile" to say the delete can be done on the profile. Also correct the README's "Picking" paragraph that says deleting is done "with the ordinary tools".
- [ ] **Step 2: The whole run.** Run `ruff check` and `ruff format --check` at the repo root, the pure tier (`python -m pytest packages/nsgeo-qgis/tests/pure packages/nsgeo-core/tests -q`, using the venv as the README's Tests section says), and `packages/nsgeo-qgis/scripts/qgis_tests.sh full`. Expected: all pass.
- [ ] **Step 3: Write the walkthrough.** Copy `~/nsgeo-reference/Sunnyside.orig` to a scratch folder and open it in QGIS. Make picks, right-click to delete one, use Ctrl+Z twice, try a preview, try a pick with unsaved map edits, and try the same on a cut. Each numbered step says what to do and what to expect.
- [ ] **Step 4: Commit** — `git commit -m "Guide: deleting and undoing picks on the profile (#36)"`
