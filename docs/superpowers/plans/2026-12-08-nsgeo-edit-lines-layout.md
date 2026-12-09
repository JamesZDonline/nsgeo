# Edit lines: a tab per job, Apply, Cancel that puts back (#299) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Edit lines dialog opens on its main job (Scale and Destagger). Its controls are
grouped into tabs, one per job, and say which selected lines they will change and what they are
for. Typed values can't be lost to a forgotten Set button. Apply shows the result without
closing the dialog, and Cancel puts back everything applied since the dialog opened.

**Architecture:**
- A new Qt-free module, `nsgeo_qgis/edit_lines_panel.py`, holds the panel's copy and works out
  two things: which selected lines each control reaches, and what a value box shows. It is tested
  in the pure tier.
- A new widget, `ui/value_box.py`, replaces each value spin box and its Set button.
- `EditLinesDialog` keeps its one table. A tab bar decides which columns show, and a stacked
  panel holds each tab's controls.
- Apply writes through `SiteSession.edit_lines` / `edit_traverses`, as OK does, then re-reads
  the rows. Cancel builds edits with `line_edit.put_back` that turn each applied line back into
  its placement from when the dialog opened.

**Tech Stack:** Python 3, PyQt via `qgis.PyQt`, pytest (pure and QGIS tiers).

**Spec:** `docs/superpowers/specs/2026-12-08-nsgeo-edit-lines-layout-design.md`. Read it first:
it is the authority on behaviour, and this plan only adds names, files and tests.

## Global Constraints

- **Copy, verbatim from the spec:**
  - Tab titles, in order: `Line up the grid`, `Fix placement`, `GPS lines`. A tab with a pending
    change gets ` ●` after its title.
  - Group titles:
    - Line up the grid: `① Scale` and `② Destagger`.
    - Fix placement: `Where the lines sit · tape lines` and `Grid and order · all lines`.
    - GPS lines: `GPS lines only`.
    - A mag grid's single box: `Line up the grid`.
  - The order hint: `Scale first, then Destagger: a wheel that reads short looks like stagger,
    so measure after fitting.`
  - After an Apply: `Cancel puts back the values from when you opened Edit lines.`
  - The help lines: spec §4.7's table, one entry per control.
- **Buttons:** Apply, Cancel, OK, in a `QDialogButtonBox`.
- **Writes:** every write goes through `SiteSession.edit_lines` or `edit_traverses`.
- **Slots:** every slot follows the dialog's module docstring. It catches `KeyError` and
  `ProjectError` and says why on the status line. Anything else goes through `_failed`, and
  nothing raises.
- **Window:** the dialog opens no taller than 90% of the screen. The Grid and Spacing combos keep
  `guard_wheel`.
- **Platforms and tools** (commands from the worktree root; never begin a command with `cd`):
  - Pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`
    - **Never run the whole QGIS tier.**
  - Lint: `ruff check . && ruff format --check .`
  - CI runs the QGIS tier offscreen with smaller fonts. Never assert on pixel sizes.
- **Git:**
  - Add files by name. Never use a bare `git stash`.
  - Commit messages follow the style of `git log` and end with `(#299)`.
  - They carry `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Commit with `git -c user.name=JamesZDonline -c user.email=jameszim.dau@gmail.com`.
  - Do not push.

## Review Focus

1. **A value typed in a box, then OK or Apply pressed without Enter.** The value must reach the
   lines. This is the exact trap the owner hit. Tested in Task 3 for OK, Task 6 for Apply.
2. **Enter in a value box.** It must set the value and must not press the dialog's default button
   and close it. Task 3.
3. **Escape.**
   - In a box holding typed text, Escape restores the box and the dialog stays open.
   - Anywhere else after an Apply, Escape is Cancel and puts everything back. Tasks 3 and 6.
4. **A line moved to another grid by Apply, then Cancel.** It goes back to its grid, its place in
   the survey order and the grid's remembered slice lines. Task 6.
5. **A line removed from the site while the dialog is open, then Apply and Cancel.** Its row
   leaves the table and is named, and Cancel does not fail on it. Task 6.

---

### Task 1: The panel's copy, which lines a control reaches, and what a value box shows

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/edit_lines_panel.py` (no Qt, no `qgis`)
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_edit_lines_panel.py`

**Interfaces:**
- Produces:
  - `MAG = "mag"`. Row kinds are `nsgeo.destagger.TAPE` ("tape"), `nsgeo.destagger.GPS` ("gps")
    and `MAG`.
  - `CONTROLS = ("scale", "fit", "destagger", "measure", "start", "snap", "shift", "flip", "move", "order", "spacing", "smooth")`.
  - `ALL, SOME, NONE = "all", "some", "none"`.
  - `@dataclass(frozen=True) class RowFacts`, with fields:
    - `key: str`, `label: str`, `kind: str`;
    - `smoothable: bool = False`;
    - `has_length: bool = True`;
    - `fitted_scale: float | None = None`, the Scale that Fit would give a tape line;
    - `measure_skip: str = ""`.
  - `@dataclass(frozen=True) class Reach: applies: int; selected: int; tone: str; text: str`.
  - `reach(control: str, rows: Sequence[RowFacts], *, compared: int = 0) -> Reach`. It raises
    `ValueError` for a control not in `CONTROLS`.
  - `box_text(values: Sequence[float], decimals: int, *, word: bool = False) -> tuple[str, str]`.
    It returns `(text, placeholder)`.
  - `HELP: dict[str, str]`, keyed by every name in `CONTROLS` plus `"mag_scale"` and
    `"mag_destagger"`. The text is the spec's §4.7, verbatim.
  - `ORDER_HINT: str` and `CANCEL_NOTE: str` (Global Constraints).

- [ ] **Step 1: Write the failing tests**

  Fixture: `SEL7` holds:
  - tape rows `L01`–`L06` (`L05` has `fitted_scale=1.91`, the others `1.03`);
  - one GPS row `FILE__025` (`smoothable=False`).

  `MAG8` holds rows `T01`–`T08` of kind `MAG`.
  ```python
  def test_reach_counts_the_lines_a_control_changes_and_names_the_rest():
      assert reach("scale", SEL7) == Reach(6, 7, SOME, "6 of 7 · skips FILE__025 (GPS)")
      assert reach("destagger", SEL7) == Reach(7, 7, ALL, "7 of 7")
      assert reach("move", SEL7).text == "7 of 7"
      assert reach("spacing", SEL7) == Reach(1, 7, SOME, "1 of 7 · skips 6 lines (tape)")
      assert reach("smooth", SEL7) == Reach(
          0, 7, NONE, "0 of 7 · skips 6 lines (tape), FILE__025 (RTK)"
      )
      assert reach("measure", SEL7, compared=8).text == "fills 7 of 7 · compares all 8 lines"

  def test_fit_names_a_line_it_would_stretch_more_than_a_fifth():
      assert reach("fit", SEL7).text == "6 of 7 · skips FILE__025 (GPS) · L05 would stretch ×1.91"
      # three or more such lines are counted, not named
      # "… · 3 lines would stretch more than 20%"

  def test_fit_skips_a_tape_line_with_no_recorded_length():
      # a tape row with has_length=False → "… skips L01 (no recorded length)"

  def test_measure_skips_a_gps_line_it_cannot_rule():
      # a GPS row with measure_skip="at an angle" → "fills 6 of 7 · compares all 8 lines · skips FILE__025 (at an angle)"

  def test_mag_rows_are_traverses():
      assert reach("scale", MAG8) == Reach(8, 8, ALL, "8 of 8 traverses")

  def test_no_selection_reaches_nothing_and_says_nothing():
      assert reach("scale", []) == Reach(0, 0, NONE, "")

  def test_an_unknown_control_is_refused():  # pytest.raises(ValueError)

  def test_box_text_shows_one_value_or_the_range():
      assert box_text([1.031, 1.031], 4) == ("1.0310", "")
      assert box_text([1.0, 1.034, 1.028], 4) == ("", "1.0000 – 1.0340 (mixed)")
      assert box_text([0.0, 20.0], 3, word=True) == ("", "mixed")
      assert box_text([], 3) == ("", "")

  def test_help_covers_every_control():
      assert set(HELP) == set(CONTROLS) | {"mag_scale", "mag_destagger"}
      assert HELP["measure"] == (
          "Works it out from the data. Most lines get the grid's value; "
          "a line that clearly differs gets its own."
      )
  ```

- [ ] **Step 2: Run them and see them fail** (Pure command plus the file path). Expected: ImportError.

- [ ] **Step 3: Implement the module.**

  Who each control reaches:

  | Control | Reaches | Skip reason in brackets |
  |---|---|---|
  | `scale` | tape, mag | GPS → `GPS` |
  | `fit` | tape with `has_length` | GPS → `GPS`; no length → `no recorded length` |
  | `destagger` | every row | — |
  | `measure` | tape; GPS with `measure_skip == ""` | the row's `measure_skip` |
  | `start`, `snap`, `shift`, `flip` | tape | GPS → `GPS` |
  | `move`, `order` | tape, GPS | — |
  | `spacing` | GPS | tape → `tape` |
  | `smooth` | GPS with `smoothable` | tape → `tape`; GPS → `RTK` |

  How the text is built:
  - It starts `"{applies} of {selected}"`, with ` traverses` added when every row is `MAG`.
  - Measure's text instead starts `"fills {applies} of {selected} · compares all {compared} lines"`.
  - Skipped lines then add `" · skips "` and their reason groups joined by `", "`, in the order
    each reason first appears. Each group is `"{who} ({reason})"`:
    - `who` is the labels joined by `" and "` when there are one or two;
    - otherwise `who` is `"{k} lines"`.
  - Fit adds `" · {label} would stretch ×{fitted_scale:.2f}"` for each row it reaches whose
    `abs(fitted_scale - 1) > line_edit.SCALE_NOTE`. With three or more such rows it adds
    `" · {k} lines would stretch more than 20%"` instead.

  Tone: `ALL` when `applies == selected > 0`, `NONE` when `applies == 0`, otherwise `SOME`.

  `box_text`:
  - Values within `line_edit.SAME_M` of each other count as one value.
  - Numbers are formatted `f"{v:.{decimals}f}"`.
  - The range is `"{lo} – {hi} (mixed)"`, with an en dash, `" – "`.
  - With `word=True`, the placeholder is `"mixed"`.

- [ ] **Step 4: Run them and see them pass.**

- [ ] **Step 5: Commit**: `feat(qgis): what Edit lines' controls reach, and their help, worked out without Qt (#299)`.

---

### Task 2: Putting lines back

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/line_edit.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py` (`edit_lines`)
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_line_edit.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_session.py`

**Interfaces:**
- Produces:
  - `put_back(key: str, seen: GridPlacement | TrackPlacement, opened: GridPlacement | TrackPlacement) -> LineEdit | TrackEdit`.
    It returns the edit, against `seen`, whose `placed(frames)` equals `opened` exactly:
    - for a `GridPlacement`, every `LineEdit` field is set from `opened`, with `start_along` as a
      plain float;
    - for a `TrackPlacement`, `label`, `grid_id`, `travel_shift`, `smooth_m` and `even` are set
      from `opened`.
  - In `LineEdit.placed` and `TrackEdit.placed`, a `label` of `""` now means *no label*: the
    placement's `label` becomes `None`. `put_back` passes `""` when `opened.label is None`. The
    dialog never makes `""`, because a typed label falls back to the key's stem.
  - `EditOutcome.put_back_message() -> str`, built like `message()`:
    - `put {n} line{s} back as they were when Edit lines opened`;
    - `nothing needed putting back` when nothing changed and nothing was skipped;
    - each skip adds `; {label} {reason}, so it was left as it is`.
  - `SiteSession.edit_lines(edits, *, grid_id=None, order=None, slice_lines: Sequence[str] | None = None) -> EditOutcome`.
    With `slice_lines`:
    - when the grid's remembered slice source holds a `lines` list, that list becomes
      `list(slice_lines)` once the edits are done;
    - when the list changed, it marks the site dirty and emits `slice_sources_changed(grid_id)`
      once;
    - it raises `ValueError` without `grid_id`;
    - it leaves a remembered `lines` of `None` ("every line") or no entry alone.

- [ ] **Step 1: Write the failing tests**

  Pure, in `test_pure_line_edit.py`, using its `GRID`/`GB`/`FRAMES`:
  - `test_put_back_undoes_each_kind_of_edit`, parametrized over:
    - `flipped`, `moved_to("B")`, `fitted(14.0)`, `shifted(0.5)`;
    - a label change;
    - a destagger change;
    - all of them together.

    `after = edit.placed(FRAMES)`, then `put_back(key, after, before).placed(FRAMES) == before`.
  - `test_put_back_clears_a_label_the_line_never_had`: `before.label is None`, `after.label == "x"`,
    and the put-back placement's `label is None`.
  - `test_put_back_undoes_a_gps_lines_grid_label_destagger_spacing_and_smoothing`.
  - `test_put_back_message`:
    - `EditOutcome(changed=("a", "b")).put_back_message() == "put 2 lines back as they were when Edit lines opened"`;
    - with one line: `"put 1 line back as they were when Edit lines opened"`;
    - with a `Skipped(k, "L1", CHANGED_ELSEWHERE)`, it ends `"; L1 changed elsewhere while the table was open, so it was left as it is"`;
    - `EditOutcome().put_back_message() == "nothing needed putting back"`.

  QGIS, in `test_plugin_session.py`:
  - `test_edit_lines_puts_back_a_grids_remembered_slice_lines`:
    1. `remember_slice_source(g, preset="raw", lines=tuple(keys))`.
    2. Move `keys[0]` to another grid with `edit_lines`. `slice_source(g)["lines"]` no longer has it.
    3. `edit_lines([put_back(...)], grid_id=g, order=keys, slice_lines=keys)`.
    4. `slice_source(g)["lines"] == keys`, the line is back on `g`, and a spy on
       `slice_sources_changed` saw `(g,)` once.
  - `test_slice_lines_need_a_grid`: `pytest.raises(ValueError)`.
  - `test_slice_lines_leave_every_line_alone`: a remembered `lines=None` stays `None`.

- [ ] **Step 2: Run them and see them fail** (Pure; QGIS with `test_plugin_session.py -k "put_back or slice_lines"`).
- [ ] **Step 3: Implement `put_back`, the empty-label rule, `put_back_message` and `slice_lines`.**
- [ ] **Step 4: Run them and see them pass.** Also run `test_plugin_edit_lines_dialog.py` and
  `test_plugin_edit_lines_gps.py`: nothing there should change.
- [ ] **Step 5: Commit**: `feat(qgis): put a line back as it was, slice lines included (#299)`.

---

### Task 3: Value boxes instead of Set buttons

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/value_box.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/edit_lines_panel.py` (parsers)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/destagger_job.py`
- Modify: `docs/guide/getting-started.md`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_value_box.py` (new)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_{dialog,measure,mag,gps}.py`
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_destagger_job.py`, `test_pure_edit_lines_panel.py`

**Interfaces:**
- Consumes: `box_text` (Task 1).
- Produces:
  - Parsers in `edit_lines_panel.py`: `parse_scale(text) -> float`, `parse_number(text) -> float`
    and `parse_smooth(text) -> float`.
    - They accept `,` as a decimal point.
    - They raise `ValueError` whose message is today's cell refusal, verbatim:
      - `f"{text!r} is not a scale above 0; unchanged"`;
      - `f"{text!r} is not a number; unchanged"`;
      - `f"{text!r} is not a smoothing of 0 m or more; unchanged"`.
    - `_item_changed` uses them, with unchanged behaviour.
  - `class ValueBox(QLineEdit)`:
    - Signals: `committed = pyqtSignal(float)` and `refused = pyqtSignal(str)`.
    - `__init__(self, parse: Callable[[str], float], decimals: int, *, word: bool = False, parent: QWidget | None = None)`.
    - `show_values(values: Sequence[float]) -> None` sets the text and placeholder from
      `box_text` and clears `typed`.
    - `typed() -> bool`: true once the user has edited the text (`textEdited`) since
      `show_values`.
    - `commit() -> None`: when `typed`, parses the text and emits `committed(value)`. If parsing
      fails it emits `refused(message)` and restores the shown text. Either way `typed` ends.
    - `editingFinished` calls `commit()`.
    - Return or Enter calls `commit()` and accepts the event, so it never reaches a default
      button.
    - Escape with `typed` restores the shown text and accepts the event. Escape without `typed`
      is ignored, so it reaches the dialog.
  - `EditLinesDialog`:
    - `start_box` (`parse_number`, 3 decimals, `word=True`), `scale_box` (`parse_scale`, 4) and
      `destagger_box` (`parse_number`, 3) replace `start_spin`/`set_start_button`,
      `scale_spin`/`set_scale_button` and `destagger_spin`/`set_destagger_button`.
    - Each box's `committed` calls `set_start`/`set_scale`/`set_destagger`, and `refused` goes to
      the status line.
    - The boxes show the selected rows that their control reaches:
      - Start and Scale: tape rows (and mag rows for Scale);
      - Destagger: every row.
    - They refresh on a selection change and after every `_refresh`.
    - `accept()` first commits every box.
    - Mag grids keep `MAG_SCALE_TIP` and `MAG_DESTAGGER_TIP` as the boxes' tooltips.
  - Measure no longer touches the Destagger box. Remove `box_value`, `_box_axis` and `BOX_KIND`
    (and its sentence) from `destagger_job.py`. The rest of `measure_summary` is unchanged.

- [ ] **Step 1: Write the failing tests**

  `test_plugin_value_box.py`: the box sits in a bare `QDialog` with an `OK` default button, shown.
  - `test_show_values_shows_one_value_or_a_range`: `text() == "1.0310"`, then `text() == ""` and
    `placeholderText() == "1.0000 – 1.0340 (mixed)"`.
  - `test_enter_commits_and_does_not_reach_the_default_button`: `QTest.keyClicks(box, "0.2")`,
    `keyClick(box, Key_Return)`. Then the committed values are `[0.2]`, the dialog is still
    visible, and `result()` is not `Accepted`.
  - `test_escape_with_typed_text_restores_the_box_and_keeps_the_dialog`.
  - `test_escape_without_typed_text_reaches_the_dialog`: the dialog is rejected.
  - `test_bad_text_is_refused_and_the_box_restored`: refused messages are
    `["'abc' is not a number; unchanged"]` and the shown text is back.
  - `test_leaving_the_box_commits`: `editingFinished.emit()` after typing gives one `committed`.

  `test_plugin_edit_lines_dialog.py`:
  - `test_a_typed_destagger_then_ok_reaches_every_selected_line`:
    1. `select_keys(keys[:3])`.
    2. `QTest.keyClicks(dialog.destagger_box, "0.3")`, with no Enter.
    3. `dialog.accept()`.
    4. The three lines' `travel_shift == 0.3` and the others are unchanged.
  - `test_the_boxes_show_the_selected_lines_value_or_their_range`:
    - every row is selected, so `scale_box.text() == "1.0000"`;
    - after `set_scale(0.97)` on row 0 with rows 0–1 selected, the placeholder is
      `"0.9700 – 1.0000 (mixed)"`;
    - with forward and reversed rows selected, `start_box.placeholderText() == "mixed"`.
  - `test_a_bad_box_value_is_named_and_changes_nothing`.

  Rewrite every test that used the old widgets:
  - `dialog_test:629-632`: type into the boxes and `commit()`.
  - `mag_test:102-103`: `QTest.keyClicks(dlg.destagger_box, "0.25")` and `commit()`.
  - `mag_test:59`: `destagger_box.toolTip()`.
  - The measure and GPS tests' `destagger_spin.value()` assertions: drop them. Where the point
    was the grid's value, assert the status line's `Measured +0.120 m` text instead.
  - `test_pure_destagger_job.py`: drop the `box_value` tests and the `BOX_KIND` sentences from
    the expected summaries.

- [ ] **Step 2: Run them and see them fail** (the QGIS files above; Pure).
- [ ] **Step 3: Implement `ValueBox`, the parsers, the dialog's boxes and the Measure change.**
- [ ] **Step 4: Update the guide.** In `docs/guide/getting-started.md`:
  - "Type a start and press **Set**" and "select all, type an amount, press **Set**" become
    "… press Enter".
  - The Measure paragraph's "The grid's value goes in the Destagger box, and each selected row
    gets its own line's value" becomes: each selected row gets the grid's value, or its own when
    it clearly differs, and the status line gives the grid's value.
  - The GPS section drops "and the status line says which kind's value went into the
    **Destagger** box: the kind with more lines".
  - The mag section's "use the **Set** buttons" becomes "type in the boxes under the table and
    press Enter".
- [ ] **Step 5: Run the tests and see them pass.** Run the QGIS edit-lines files, `test_plugin_value_box.py`, Pure and Lint.
- [ ] **Step 6: Commit**: `feat(qgis): Edit lines' boxes are the selected lines' values; no Set to forget (#299)`.

---

### Task 4: A tab per job

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`
- Modify: `docs/guide/getting-started.md`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_{dialog,gps,mag,smooth,measure}.py`

**Interfaces:**
- Consumes: `ValueBox`, `parse_smooth` (Task 3).
- Produces:
  - Columns in a new order:
    `(COL_LABEL, COL_KIND, COL_OFFSET, COL_DIR, COL_START, COL_GRID, COL_SPACING, COL_SMOOTH, COL_TRACES, COL_LENGTH, COL_SCALE, COL_DESTAGGER, COL_PICKS, COL_NOTE) = range(14)`.
    - `HEADERS` follows, with `"Kind"`.
    - `COL_ALONG` is gone.
    - Kind reads `f"tape · {axis}"` on a tape row, `"GPS"` on a GPS row and `"traverse"` on a
      mag row. It is read-only.
    - Read-only cells (Kind, Traces, Length, Picks, Note, and every cell on a mag row except
      Scale and Destagger) and cells that do not apply to their row get a
      `Qt.GlobalColor.gray` foreground. Today only a tape row's Spacing does. The tooltips that
      say why a cell does not apply stay.
  - `TAB_LINE_UP, TAB_PLACEMENT, TAB_GPS = "lineup", "placement", "gps"`, with `TAB_TITLES` and
    `TAB_DOT = " ●"`.
  - `TAB_COLUMNS: dict[str, tuple[int, ...]]` (the `COL_` prefixes are left off here):
    - lineup: `(LABEL, KIND, DIR, LENGTH, SCALE, DESTAGGER, NOTE)`;
    - placement: `(LABEL, KIND, OFFSET, DIR, START, GRID, TRACES, LENGTH, PICKS, NOTE)`;
    - gps: `(LABEL, KIND, SPACING, SMOOTH, TRACES, LENGTH, NOTE)`.
  - `MAG_COLUMNS = (LABEL, DIR, LENGTH, SCALE, DESTAGGER, NOTE)`.
  - On `EditLinesDialog`:
    - `tabs: QTabBar` (hidden on a mag grid);
    - `tab_names() -> list[str]`;
    - `current_tab() -> str`;
    - `show_tab(name: str) -> None` (`KeyError` for a tab not shown);
    - `panel: QStackedWidget`, one page per tab, which replaces `bulk`;
    - `order_hint: QLabel`;
    - `smooth_box: ValueBox` (`parse_smooth`, 1 decimal);
    - `set_smooth(value: float) -> None`, which sets `smooth_m` on selected GPS rows placed
      without RTK (`seen.anchor_on == ANCHOR_ALL`). Other rows are left alone, and the status
      line says
      `SMOOTH_SKIP = "Left {n} line(s) alone: Smooth applies to GPS lines placed without RTK only."`.

- [ ] **Step 1: Write the failing tests**

  - `test_it_opens_on_line_up_the_grid_with_its_columns`: `current_tab() == TAB_LINE_UP` and the
    visible columns are `list(TAB_COLUMNS[TAB_LINE_UP])`.
  - `test_each_tab_shows_its_columns_and_panel_and_keeps_the_selection`.
  - `test_a_grid_without_gps_lines_has_no_gps_tab`: `tab_names() == [TAB_LINE_UP, TAB_PLACEMENT]`.
    On the `mixed` fixture it also has `TAB_GPS`.
  - `test_a_pending_change_marks_its_tab`:
    - `set_scale` marks only the lineup tab with `TAB_DOT`;
    - `flip`, a label edit and `move_selected` mark placement;
    - `set_spacing` marks gps.
  - `test_selecting_lines_again_keeps_the_tab`: `show_tab(TAB_PLACEMENT)`, `select_keys(...)`,
    still on placement.
  - `test_the_panel_follows_the_selection`: it is disabled with nothing selected, enabled with a
    selection, and still enabled with nothing selected while Measure runs. This replaces the
    `bulk` title test.
  - The `mixed` fixture: Kind reads `"tape · y"` and `"GPS"`. This replaces the `COL_ALONG`
    checks at `gps_test:140-145` and `dialog_test:133`.
  - `test_read_only_and_not_applicable_cells_are_grey`: on the `mixed` fixture, a tape row's
    Traces and a GPS row's Scale have a gray foreground (`item.foreground().color() == QColor(Qt.GlobalColor.gray)`),
    and a tape row's Scale does not.
  - `test_set_smooth_sets_lines_without_rtk_and_names_the_rest` (smooth file, its `site` fixture).
  - Mag:
    - `tabs.isHidden()`;
    - the visible columns are `list(MAG_COLUMNS)`;
    - `order_hint`, `smooth_box`, `start_box` and every placement and GPS widget are hidden, and
      Measure too (spec §4.2);
    - `scale_box` and `destagger_box` are not.
  - `test_gpr_edit_lines_is_unchanged` (mag file) checks its widgets on their tabs.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Build the tabs and pages.**
  - The header line (`header_label`) stays first, then the tab bar, then the one table.
  - Switching tab hides every column not in the tab's tuple and switches `panel`.
  - Pages:
    - **lineup:** `order_hint`, then the two groups side by side:
      - `① Scale`: `scale_box`, `fit_button`;
      - `② Destagger`: `destagger_box`, `measure_button`.
    - **placement:**
      - `Where the lines sit · tape lines`: `start_box` and `snap_button`, `offset_spin` and
        `shift_button`, `flip_button`;
      - `Grid and order · all lines`: `grid_combo` and `move_button`, `up_button` and
        `down_button`.
    - **gps:** `GPS lines only`: `true_spacing_button` and `even_spacing_button`, `smooth_box`.
    - **mag:** one `Line up the grid` group, with `scale_box` and `destagger_box`.
  - Tab dots: lineup when Scale or Destagger differs from `seen`; placement when Label, Offset,
    Dir, Start or Grid differs, or the order differs from the order last read; gps when Spacing
    or Smooth differs.
- [ ] **Step 4: Update the guide.**
  - "Fixing lines after import" describes the three tabs and what each holds.
  - ↑ and ↓ are on **Fix placement**.
  - The GPS section's "The **Spacing** row under **Destagger** …" becomes the **GPS lines** tab,
    with **True distance**, **Even** and **Smooth (m)**.
- [ ] **Step 5: Run the tests and see them pass.** Run every `test_plugin_edit_lines_*.py`, `test_plugin_mag_grids_apart.py`, `test_plugin_slot_guards.py`, `test_plugin_survey_dock.py` and Lint.
- [ ] **Step 6: Commit**: `feat(qgis): Edit lines has a tab per job: line up, fix placement, GPS lines (#299)`.

---

### Task 5: Each control says what it reaches and what it is for

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_{dialog,gps,mag}.py`

**Interfaces:**
- Consumes: `RowFacts`, `reach`, `HELP`, `ALL/SOME/NONE`, `CONTROLS` (Task 1); `fit_scale`,
  `span_m`, `length_along` (`line_edit`).
- Produces:
  - `chips: dict[str, QLabel]` and `help_labels: dict[str, QLabel]`. Both are keyed by each
    control the grid shows: every name in `CONTROLS` on a GPR grid, and `scale` and `destagger`
    on a mag grid. Mag help uses `HELP["mag_scale"]` and `HELP["mag_destagger"]`.
  - Each chip carries the dynamic property `tone` (`ALL`/`SOME`/`NONE`), and one stylesheet
    colours the three.
  - A control whose reach is `NONE` has its box or buttons disabled. Its chip and help stay
    readable.
  - `_gps_measure_skip(key, frames) -> str` returns `""`, `"at an angle"` or `"too short to rule"`.
    It is the test `_measure` already makes, moved into one place that both use.

- [ ] **Step 1: Write the failing tests**

  - The `mixed` fixture with all five selected:
    - `chips["scale"].text() == "3 of 5 · skips G1 and G2 (GPS)"`;
    - `chips["spacing"].text() == "2 of 5 · skips 3 lines (tape)"`;
    - `chips["smooth"].text() == "0 of 5 · skips 3 lines (tape), G1 and G2 (RTK)"`, and
      `not smooth_box.isEnabled()`;
    - `chips["measure"].text() == "fills 5 of 5 · compares all 5 lines"`.
  - With only `T1` selected: the spacing chip's tone is `NONE` and `true_spacing_button` is
    disabled.
  - `test_every_control_has_its_help_on_screen`: `help_labels[c].text() == HELP[c]` for every
    `c`. On a mag grid, `help_labels["scale"].text() == HELP["mag_scale"]`.
  - `test_fit_names_a_line_that_would_stretch`: add a 20-trace tape line to `Grid5` and select
    it. Its label and `"would stretch ×"` appear in `chips["fit"].text()`.
  - `test_the_chips_follow_the_selection`: change the selection and the text changes.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Build each row's `RowFacts`:
  - kind, from its edit type, or mag;
  - `smoothable`, as for the Smooth cell;
  - `has_length`, when `span_m(...) > 0`;
  - `fitted_scale`, from `fit_scale(span, length_along(...))` for the line's current grid and
    axis;
  - `measure_skip`, from `_gps_measure_skip`.

  Cache the facts per row, and rebuild a row's facts when it is re-read. `compared` is the row
  count. Update the chips in `_update_panel`.
- [ ] **Step 4: Run the tests and see them pass.** Run every `test_plugin_edit_lines_*.py`, `test_plugin_slot_guards.py` and Lint.
- [ ] **Step 5: Commit**: `feat(qgis): Edit lines' controls say which lines they change and what they are for (#299)`.

---

### Task 6: Apply, OK, and a Cancel that puts back

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`finished` in `_open_edit_lines_dialog`; `unload`)
- Modify: `docs/guide/getting-started.md`
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_apply.py` (new; reuse the dialog
  test's `_site`/`_lines` shapes and the mag test's `mag_site`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_edit_lines_dialog.py` (the plugin-level test)

**Interfaces:**
- Consumes:
  - `put_back`, `EditOutcome.put_back_message` and `edit_lines(..., slice_lines=)` (Task 2);
  - `CANCEL_NOTE` (Task 1);
  - `ValueBox.typed`/`commit` (Task 3).
- Produces, on `EditLinesDialog`:
  - `apply_button` (the button box's Apply);
  - `apply() -> None` (a guarded slot);
  - `close_keeping() -> None` (`QDialog.reject` without putting back);
  - `put_back_outcome: EditOutcome | None`;
  - `outcome`, which on OK now covers every write since the dialog opened.
- The rules (spec §4.8):
  - **Apply's button.** It is enabled exactly when one of these holds: a row has a pending
    change, the order differs from the last read, or a value box is `typed`.
  - **What Apply does:**
    1. Commit the boxes.
    2. Make the same site, grid and write checks as `_accept`. Write with `edit_lines` (with
       `order=self.keys()`) or `edit_traverses`.
    3. Record the written keys, and whether any of them left this grid.
    4. Re-read every row. Each row's edit becomes a fresh `LineEdit`/`TrackEdit` against its
       current placement. Picks, walked length and facts are refreshed, and the last-read order
       becomes `self.keys()`.
    5. A key no longer on the site leaves the table and is named.
    6. The status line reads `f"Applied: {outcome.message()}."`, then any removal notes
       (`"{label} was removed from the site, so it left the table."`), then a space and
       `CANCEL_NOTE`.
  - **OK:**
    - It commits the boxes and writes anything pending, as Apply does, then closes.
    - `outcome.changed` holds every key changed since the dialog opened, deduplicated in the
      order first written. `reordered` is any write's, and `skipped` is the last write's.
    - With nothing pending and nothing applied, it writes nothing (the mag test
      `test_ok_with_nothing_changed_writes_nothing` keeps passing).
  - **Cancel** (`reject()`: the Cancel button, the window's close button, Escape):
    - If anything was applied and the opened site is still the open one, write the put-back as
      one step:
      - **GPR:** `put_back(key, edit.seen, opened[key])` for each applied key still in the table,
        then `edit_lines(edits, grid_id=self.grid_id, order=opened_order, slice_lines=opened_slice_lines)`.
        Pass `slice_lines` only when the grid remembered a `lines` list at open and an applied
        line left this grid.
      - **Mag:** `edit_traverses(grid_id, edits)`.
    - The write goes to `put_back_outcome`.
    - A `KeyError`, `ProjectError` or `ValueError` from the write leaves `put_back_outcome` as
      `None`, is logged, and the dialog still closes.
    - Unapplied pending edits are dropped, as today.
  - **Plugin.**
    - `finished`: on `Rejected` with a `put_back_outcome`, the message bar says
      `f"Edit lines · {grid_id}: {put_back_outcome.put_back_message()}"`. The level is Warning
      when anything was skipped, otherwise Info.
    - `unload()` calls `close_keeping()` instead of `reject()`.

- [ ] **Step 1: Write the failing tests** (`test_plugin_edit_lines_apply.py`, plus one plugin-level test)

  - `test_apply_writes_and_the_dialog_stays_open`:
    1. Show the dialog, `set_scale(0.97)` on two rows, `apply()`.
    2. The session holds 0.97, `isVisible()`, and no cell has the `CHANGED` background.
    3. `not apply_button.isEnabled()`, and `status.text().endswith(CANCEL_NOTE)`.
  - `test_apply_is_enabled_by_a_typed_box_value_and_writes_it`: `QTest.keyClicks(destagger_box, "0.2")`,
    then `apply_button.isEnabled()`, then `apply()` writes 0.2.
  - `test_cancel_after_apply_puts_every_line_back`:
    1. Flip, move a line to `B`, fit, shift, set a destagger and a label, and `move_selected(1)`.
    2. `apply()`, then `reject()`.
    3. Every placement equals its placement before the dialog opened, `keys_on_grid` equals the
       order before, `put_back_outcome.changed` is non-empty, and `lines_changed` fired once for
       the put-back.
  - `test_cancel_puts_back_a_label_the_line_never_had` (a line opened with `label=None`).
  - `test_cancel_puts_back_the_grids_remembered_slice_lines`, using `remember_slice_source`.
  - `test_a_line_changed_elsewhere_after_apply_is_left_and_named`:
    1. `apply()` a destagger on `keys[0]`.
    2. Change `keys[0]` through `session.edit_lines` from outside the dialog.
    3. `reject()`. The outside value stays, and `put_back_outcome.skipped[0].reason == CHANGED_ELSEWHERE`.
  - `test_apply_rereads_rows_changed_elsewhere`: after a change made elsewhere to `keys[2]`, the
    next `apply()` leaves row 2 showing the new value with no pending edit.
  - `test_a_skipped_edit_is_dropped_after_apply_and_named`.
  - `test_a_removed_line_leaves_the_table_on_apply_and_cancel_still_puts_back_the_rest`, using
    `session.remove_line(key)` between two Applies.
  - `test_ok_after_apply_reports_everything_since_open`: `outcome.changed == (k0, k1, k3)`.
  - `test_cancel_without_apply_changes_nothing`.
  - `test_escape_after_apply_puts_back`: `QTest.keyClick(dialog.table, Key_Escape)`.
  - `test_close_keeping_keeps_what_was_applied`: `put_back_outcome is None`.
  - `test_cancel_after_the_site_closed_just_closes`.
  - `test_cancel_after_apply_on_a_mag_grid_puts_the_traverses_back` (`mag_site`).
  - In `test_plugin_edit_lines_dialog.py`:
    - extend the plugin-level test: open, `apply()` a snap, `plugin.unload()`, and the applied
      Start is still in the session;
    - `test_cancel_after_apply_reports_what_was_put_back`, through `message_log`.

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement Apply, OK's merged outcome, Cancel's put-back, `close_keeping`, and the plugin's message and unload.**
- [ ] **Step 4: Update the guide.** "Nothing changes until you click **OK**, and then everything
  changes as one step" becomes a paragraph on **Apply**, **OK** and **Cancel**. It covers:
  - Apply redraws the map and keeps the table open;
  - OK applies and closes;
  - Cancel after an Apply puts back everything as it was when Edit lines opened;
  - quitting QGIS keeps what was applied, and the save prompt decides.
- [ ] **Step 5: Run the tests and see them pass.** Run every `test_plugin_edit_lines_*.py`, `test_plugin_slot_guards.py`, `test_plugin_session.py`, `test_plugin_survey_dock.py`, `test_plugin_mag_grids_apart.py`, Pure and Lint.
- [ ] **Step 6: Commit**: `feat(qgis): Edit lines' Apply keeps the table open; Cancel puts back what it applied (#299)`.

## After the tasks

- Run a whole-branch review against the spec, especially §4.8's Cancel rules and §7's calls.
- Make a walk-through page for the owner with real data, as for earlier milestones. It needs:
  - a tape grid with a short line;
  - a grid with tape and GPS lines;
  - a mag grid.

  It checks:
  - the tabs and chips;
  - the typed-value trap;
  - Apply, then OK;
  - Apply, then Cancel, including a line moved to another grid.
- Don't push or open a PR without asking.
- After merge: the README roadmap row, the Issue Sessions artifact, and cleanup of the worktree,
  branch and walk folder.
