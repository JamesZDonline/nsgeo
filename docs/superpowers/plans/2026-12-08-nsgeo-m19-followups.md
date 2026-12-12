# M19 follow-ups (#306) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix #306's Behaviour items 1–4, Code health items 5–8 and the smaller M19a leftovers, in one PR.

**Architecture:** Item 8 first, as a pure move of the magnetometer API out of `session.py` into a mixin, so every later change reads against the new module. Then the core (`StepStack` typing, the mask-based median), then the session and the Processing page (on-disk changes, a missing file, shared helpers), then the engine and the Mag panel (a refused grid left out, the cleaned-readings cache, fewer redraws), then the M19a leftovers.

**Tech Stack:** Python 3.9+, numpy, PyQt via `qgis.PyQt`, pytest; the QGIS tier through `packages/nsgeo-qgis/scripts/qgis_tests.sh`.

**Spec:** issue #306 (read with `gh-axi issue view 306 -R JamesZDonline/nsgeo --full`), the design note `docs/superpowers/specs/2026-12-08-nsgeo-m19-followups-design.md`, and the ledgers `docs/superpowers/sdd/2026-11-13-nsgeo-m19a-plan-b-mag-finish/progress.md` and `docs/superpowers/sdd/2026-12-04-nsgeo-m19b-plan-a-mag-cleanup/progress.md`.

## Global Constraints

- Missing readings (NaN) are never filled or moved; `.dat` files are never changed (M19a Q13, M19b).
- The map and the export give exactly the readings they give today (item 4).
- Item 8 is a pure move with no behaviour change, in its own commit.
- The three "Decisions to make" in #306 are the owner's: do not build any of them until firstmate relays the answers.
- "Accepted as cosmetic (M19a R9)" items stay as they are. "Minor (deferred)" items stay out unless they are in code this plan changes.
- A slot never raises: it catches, logs and reports on a status line.
- The core imports no `qgis` and no Qt; the plugin does no signal processing.
- Never write the private site names the owner listed in the brief anywhere in the repo or on GitHub.
- Real files only from `packages/nsgeo-core/tests/data/local/mag-data/` (gitignored links).

## Review Focus

1. A `.dat` replaced on disk by a file of another shape (more or fewer traverses): the map must say why it cannot draw, not crash a slot. Pinned in Task 4.
2. Whole site where every grid refuses: an error naming a step, not an empty map with no word. Pinned in Task 7.
3. Apply to mag grids while Difference is on: the difference stays on its grid, and the other grids' changes do not end it. Pinned in Task 8.
4. A file removed while the Processing page shows it: the label, rows and buttons are the grid's, and the status says the file could not be read. Pinned in Task 5.
5. A cached cleaned map after the file's setup changes (Change setup…): the map must re-run the steps with the new setup (Destripe's groups depend on it). Pinned in Task 8.

---

### Task 1: Move the magnetometer API into `session_mag.py` (item 8)

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/session_mag.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py` (the "magnetometer grids and files" section, `current_mag_grid` / `open_mag_grid` / `_leave_mag_grid`, and the "mag steps (M19b)" section)

**Interfaces:**
- Produces: `class MagSessionMixin` in `nsgeo_qgis.session_mag`; `class SiteSession(MagSessionMixin, QObject)`. Every public name keeps its signature.

- [ ] **Step 1:** Cut the three blocks verbatim into `MagSessionMixin`, with the imports they need. The mixin has no `__init__` and declares no signals; give it a docstring saying `SiteSession` supplies the signals, `_mag_live`, `_current_mag_grid`, `_require_site`, `grid`, `_set_dirty` and `root`.
- [ ] **Step 2:** Run `ruff check`, `ruff format --check`, the pure tier and the QGIS-tier mag files (`test_plugin_session_mag.py test_plugin_mag_*.py test_plugin_edit_lines_mag.py`) and `tests/pure/test_no_orphan_signals.py`. Expected: all pass, unchanged.
- [ ] **Step 3:** Commit `refactor(session): move the magnetometer API into session_mag.py (#306 item 8, a pure move)`. Check `git show --color-moved=zebra --stat` shows moved lines only.

### Task 2: `StepStack` generic over its record (item 7)

**Files:** `packages/nsgeo-core/src/nsgeo/processing/stack.py`, `nsgeo_qgis/session_mag.py`, `nsgeo_qgis/mag_engine.py`, `nsgeo_qgis/ui/mag_steps_page.py`; test `packages/nsgeo-core/tests/test_stack.py`.

**Interfaces:**
- Produces: `R = TypeVar("R")`; `class StepStack(Generic[R])` with `source: R | None`, `result() -> R`, `intermediate(i) -> R`, `difference(i) -> R`, `result_bypassing(...) -> R`, `held_records() -> list[R]`; `from_dicts(...) -> StepStack[Any]`.

- [ ] **Step 1:** Test `test_a_stack_holds_any_record_type`: a `StepStack[MagReadings]` from `default_mag_stack()` with a `MagReadings` source gives `result().notes` and `.data` (shows the API works for a non-Radargram record at runtime; mypy is the real check).
- [ ] **Step 2:** Make the class generic; annotate `mag_stack_for -> StepStack[MagReadings]`; delete every `type: ignore` on `stack.source = MagReadings(...)` and on `.notes`.
- [ ] **Step 3:** Run CI's exact mypy command (from `.github/workflows/ci.yml`) and the core tests. Expected: no errors, no unused-ignore warnings.
- [ ] **Step 4:** Commit.

### Task 3: A mask-based median in the mag steps (item 5)

**Files:** `packages/nsgeo-core/src/nsgeo/mag/steps.py`; test `packages/nsgeo-core/tests/test_mag_steps.py`.

**Interfaces:** Produces `_nanmedian(a, axis=None)` with the same results, never touching `warnings`.

- [ ] **Step 1:** Tests:
  - `test_the_median_matches_numpys_and_is_quiet`: random data with NaNs, all-NaN rows and windows; `np.testing.assert_array_equal(_nanmedian(a, axis=-1), np.nanmedian(a, axis=-1))` (computed under a local `catch_warnings` in the test), and for `axis=None`; run under `warnings.simplefilter("error")`.
  - `test_the_steps_never_touch_the_warnings_filters`: monkeypatch `warnings.catch_warnings` and `warnings.simplefilter` to raise; Zero, Destripe (both modes) and Despike run on readings with an all-NaN traverse.
- [ ] **Step 2:** Run; expect the second test to FAIL.
- [ ] **Step 3:** Implement by sorting along the axis (NaN sorts last), counting the finite values per slice, and averaging the two middle values (`(lo + hi) / 2`), NaN where there are none. Drop the module docstring's warning.
- [ ] **Step 4:** Run `test_mag_steps.py` and `test_mag_real_files.py` (real data must run, not skip). Commit.

### Task 4: A `.dat` changed on disk is picked up (item 1)

**Files:** `nsgeo_qgis/session_mag.py` (`mag_stack_for`); test `tests/qgis/test_plugin_session_mag.py`.

- [ ] **Step 1:** Test `test_the_live_stack_follows_the_file_on_disk`: take `mag_stack_for("M1").result()`; rewrite `m1.dat` with other values (`synthetic_grad601(..., value=...)` and an `os.utime` forward); a second `mag_stack_for("M1")` gives the new readings' result (`notes[-1]` differs, and `source.data` equals the new file's readings). Also `test_a_reshaped_file_says_why`: a file rewritten with another traverse count makes the Mag panel's status start "Could not draw the mag map:" and name the shapes, with no exception out of the slot.
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Key `_mag_live` on `(file object, size, mtime_ns, steps json)`; a missing file keeps no live source (the stat raises; let it, the callers guard).
- [ ] **Step 4:** Run, commit.

### Task 5: A missing `.dat` leaves the page right (item 2)

**Files:** `nsgeo_qgis/ui/mag_steps_page.py` (`_rebuild`); test `tests/qgis/test_plugin_mag_steps_page.py`.

- [ ] **Step 1:** Test `test_a_file_gone_from_disk_keeps_the_grids_rows`: show M1, then show M2 with a file, delete M2's file on disk, show M2 again (`open_mag_grid`): label is M2's `LABEL_TEXT`, rows are M2's step titles from `mag_steps`, `add_button` enabled, and `page.status.text()` starts "Could not read" and names the file.
- [ ] **Step 2:** Run; expect FAIL (label still M1's).
- [ ] **Step 3:** Build rows from `session.mag_steps(grid_id)` (title from `step_title`, enabled from the dict); set the label and buttons before any file read; the notes painting stays guarded and, on `OSError`, sets the status `Could not read {file}: {reason}`.
- [ ] **Step 4:** Run the page tests, commit.

### Task 6: Shared step-list helpers (item 6)

**Files:** `nsgeo_qgis/ui/step_list.py`, `nsgeo_qgis/ui/processing_dock.py`, `nsgeo_qgis/ui/mag_steps_page.py`; tests `tests/qgis/test_plugin_step_list.py` (new), `test_plugin_processing_dock.py` (import).

**Interfaces (in `step_list`):**
- `refusal_note(template: str, refusal: StepRefused) -> str` (adds the closing full stop).
- `mark_row(item: QListWidgetItem, label: str, name: str, refused: bool, note: str) -> None` (⛔ prefix, colour, tooltip).
- `confirm_overwrite(parent: QWidget, name: str, existing: Iterable[str], what: str) -> bool` (True when the name is new or the author says Yes; `what` is "stack" or "steps").
- `move_selected(view: QListWidget, delta: int, move: Callable[[int, int], None]) -> None`.
- `REFUSAL_TEXT` leaves `step_list` and becomes `processing_dock.REFUSAL_TEXT` (line wording, used only there); the mag page keeps its own.

- [ ] **Step 1:** Tests for each helper: `refusal_note` with and without a trailing full stop; `mark_row` refused and not; `confirm_overwrite` with a new name (no dialog: monkeypatch `QMessageBox.question` to fail if called) and an existing one (Yes / No); `move_selected` at the ends does nothing, in the middle calls `move(row, row+delta)` and selects `row+delta`.
- [ ] **Step 2:** Run; FAIL (no such names).
- [ ] **Step 3:** Implement; switch both pages to them. The pages' visible text is unchanged.
- [ ] **Step 4:** Run step_list, processing dock and mag page tests; commit.

### Task 7: A refusing grid is left out of Whole site (item 3)

**Files:** `nsgeo_qgis/mag_engine.py` (`MagMosaic`, `mosaic`), `nsgeo_qgis/ui/mag_dock.py` (`_compute`); tests `tests/pure/test_pure_mag_engine.py`, `tests/qgis/test_plugin_mag_dock.py`.

**Interfaces:** `MagMosaic.refused: tuple[tuple[str, StepRefused], ...] = ()` (grid id, refusal), in site order. `mosaic()` leaves a grid whose steps raise `StepRefused` out and records it; if no grid is drawn and one refused, it re-raises the first refusal (This grid keeps today's message).

- [ ] **Step 1:** Tests, with `monkeypatch.setattr(Destripe, "apply", refuse)` where `refuse` raises `ValueError("no good")`, and Destripe enabled on M2 only:
  - pure: `test_a_refusing_grid_is_left_out_and_named` (`grids == ("M1",)`, `refused[0][0] == "M2"`, the array equals M1 alone); `test_every_grid_refusing_raises_the_first_refusal` (`pytest.raises(StepRefused)`).
  - QGIS: `test_whole_site_leaves_a_refusing_grid_out_and_names_it`: status is `Left out of the whole site, a step can't run: M2 (Destripe).`; the map draws M1; `world.errors == []`. And in This grid on M2, the status still starts "Could not draw the mag map:".
- [ ] **Step 2:** Run; FAIL.
- [ ] **Step 3:** Implement; the CRS sentence and this one join with a space when both apply. `_drawn` records drawn grids only.
- [ ] **Step 4:** Run, commit.

### Task 8: Speed: cleaned readings cached, fewer redraws (item 4)

**Files:** `nsgeo_qgis/mag_engine.py`, `nsgeo_qgis/ui/mag_dock.py`; tests `tests/pure/test_pure_mag_engine.py`, `tests/qgis/test_plugin_mag_dock.py`.

**Interfaces:** `MagEngine.cleaned(mag: MagFile, steps: str, difference: int | None) -> np.ndarray` (read-only), keyed by `(str(mag.path), size, mtime_ns, mag.setup, steps, difference)`, bounded by `max_entries`, cleared by `clear()`. `MagDock._needs_redraw(grid_id) -> bool`.

- [ ] **Step 1:** Pure tests:
  - `test_cleaned_readings_equal_an_uncached_run`: for steps with all three on, and for `difference=1`: the cached `grid_map` array equals a fresh `MagEngine()`'s (`assert_array_equal`, NaN equal) and equals `StepStack.from_dicts(...)` run by hand then `grid_map(..., readings)`.
  - `test_a_cell_change_or_a_moved_grid_does_not_rerun_the_steps`: count `ZeroGrid.apply` calls via monkeypatch; a second cell and a moved grid add 0 calls.
  - `test_a_step_file_or_setup_change_reruns_the_steps`: each of: other steps JSON, file rewritten (new mtime), `dataclasses.replace(mag, setup=...)`, adds one run and changes the result where it should.
  - `test_nan_stays_where_the_file_has_it`: the cleaned array's NaN mask equals `mag.readings()`'s.
- [ ] **Step 2:** QGIS tests:
  - `test_apply_to_mag_grids_redraws_once`: Whole site, a third grid with a file; count `map_changed`; `apply_mag_steps_to("M1", ["M2", "M3"])` → 1.
  - `test_a_step_change_on_an_undrawn_grid_does_not_redraw`: This grid on M1; change M2's steps → 0 `map_changed`.
  - `test_apply_to_other_grids_leaves_difference_on`: Difference on M1 step 0; apply M1's steps to M2 → difference still on M1, 0 redraws.
- [ ] **Step 3:** Run; FAIL.
- [ ] **Step 4:** Implement the cache in `grid_map`; in `_on_steps_changed` (non-difference branch) redraw only when `_needs_redraw(grid_id)`: the grid is in the scope's items and either was not drawn or its steps differ from `_drawn`'s. Update the engine and dock docstrings (the M19b minor about stale `_drawn` docs is in this code).
- [ ] **Step 5:** Run the engine, dock and mag page tests; commit.

### Task 9: M19a's smaller leftovers

**Files:** `nsgeo_qgis/session.py` (`remove_grid`), `nsgeo_qgis/ui/edit_lines_dialog.py`, `nsgeo_qgis/ui/mag_setup_dialog.py`; tests `test_plugin_session_mag.py`, `test_plugin_edit_lines_mag.py`, `test_plugin_mag_setup_dialog.py`, `packages/nsgeo-core/tests/test_mag_real_files.py`.

- [ ] **Step 1:** Tests:
  - `test_removing_a_mag_grid_with_its_file_names_the_file`: `pytest.raises(ValueError, match="still has its magnetometer file")`.
  - Edit lines on mag: `test_a_mag_row_notes_only_its_scale` (scale 1 → empty Note; scale 2 → the Note `placement_note` gives for that scale), `test_the_mag_status_counts_traverses` (one edit → "1 traverse changed", two → "2 traverses changed"), `test_the_mag_scale_header_has_its_own_tip` (`== MAG_SCALE_TIP`), `test_edit_traverses_refuses_a_traverse_twice` (`match="only once per change"`).
  - Change setup: `test_other_files_are_counted_by_path_not_name`: two files both named `m.dat` in different folders on M2 and M3, every-file box ticked, a setup neither fits → "2 other file(s) would not fit…", and the Apply prompt counts 3 files.
  - `test_apply_after_the_site_was_replaced_changes_nothing`: show the dialog first; after `accept()` it is still visible and `result() != Accepted`.
  - Q5 real-data test: no `print`, no inner import; the numbers go in the assert messages.
- [ ] **Step 2:** Run; FAIL where behaviour changes (remove_grid message, count by path).
- [ ] **Step 3:** Implement: the mag message; in Edit lines build the GPR rows in an `else` branch and give OK one path (`edit_traverses` or `edit_lines`, then one `super().accept()`); `_other_misfits` returns `(path, line)` pairs so both counts use paths.
- [ ] **Step 4:** Run, commit.

### Task 10: Docs, walkthrough, verification

- [ ] README roadmap line for #306 under Done (in the style of the M19b Plan A row).
- [ ] Walkthrough at `firstmate/data/m19-followups/walkthrough.md` (outside the repo).
- [ ] Every local tier, with counts: ruff check, ruff format --check, mypy (CI's list); core + pure; the whole QGIS tier (`qgis_tests.sh full`).
- [ ] Privacy greps; push; PR; CI.
