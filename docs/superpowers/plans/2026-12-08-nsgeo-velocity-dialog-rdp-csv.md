# Velocity dialog: RDP column, Apex, three decimals, Export CSV — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The velocity dialog shows each fit's RDP, says "Apex" for the hyperbola's top, writes velocities to 3 decimals (as everywhere else in the plugin), and exports its table to CSV.

**Architecture:** One precision, from `nsgeo.velocity_display` (`VELOCITY_DECIMALS` 3, `RDP_DECIMALS` 1), gains four small helpers that every velocity readout and every "same velocity?" check uses. The dialog builds its table and its CSV rows from the same numbers; the CSV text is made by a pure plugin module so it is tested without QGIS.

**Tech Stack:** Python (3.9-compatible: QGIS on macOS), `qgis.PyQt`, numpy, stdlib `csv`; pytest; ruff; mypy.

**Spec:** `docs/superpowers/specs/2026-12-08-nsgeo-velocity-dialog-rdp-csv-design.md`

## Global Constraints

- Work in `/home/jameszd/Documents/GitHub/nsgeo/.worktrees/nsgeo-velocity-dialog-rdp-csv` (branch `nsgeo-velocity-dialog-rdp-csv`). The venvs live in the main checkout: `V=/home/jameszd/Documents/GitHub/nsgeo`.
- Core tests: `cd packages/nsgeo-core && PYTHONPATH=src $V/.venv/bin/python -m pytest -q tests/test_velocity.py <files>` — list `tests/test_velocity.py` first: `tests/test_velocity_fit.py` alone fails to collect on main too (a circular import that a prior `nsgeo` import avoids).
- Plugin tests, from the worktree root: `QT_QPA_PLATFORM=offscreen $V/.venv-qgis/bin/python -m pytest -q -p no:cacheprovider <files>` (the velocity dialog suites take about 4 minutes).
- Lint: `$V/.venv/bin/ruff check . && $V/.venv/bin/ruff format --check .`.
- Python 3.9: `from __future__ import annotations` in every new module; no `Path.write_text(newline=...)`, no `match`.
- The plugin imports Qt only through `qgis.PyQt`, and from the core only names in a module's `__all__` (`tests/pure/test_plugin_boundary.py`). New core names go in `__all__` and in `packages/nsgeo-core/README.md`'s `nsgeo.velocity_display` table.
- Every Qt slot body sits in `try: … except Exception:  # noqa: BLE001 -- a slot must not raise into Qt` and logs with `QgsMessageLog.logMessage(traceback.format_exc(), "nsgeo", Qgis.MessageLevel.Critical)`, as the dialog's other slots do.
- Exact copy: header `"Apex (ns)"`, header `"RDP ± σ"`, button `"Export CSV…"` (one `…` character), average `"<v> ± <σ> m/ns · RDP <r> ± <σr>"`, meta `"<n> fit[s][ on <m> line[s]] · apex <t> ns"` / `"… · apex from <a> to <b> ns"`.
- Stored data does not change: `StoredFit.t0_ns` keeps its name; only text shown to the user says "apex". The Migration step's own parameter box (the add-step form's `velocity_m_ns`) is not touched.

## Review Focus

1. A grid or line velocity stored with more than 3 decimals (an applied average, e.g. 0.08012345678): opening either dialog and pressing Apply/OK untouched must keep it to the last digit with its record — Task 2 and Task 3 tests.
2. A fit whose points lie either side of a carry: "—" in the RDP column as in v and rms, blanks in the CSV — Task 2 and Task 4 tests.
3. Export from a dialog with a line that has no distance calibration (`Line.measuring_axis()` raises `ValueError`): `apex_distance_m` is blank, no error — Task 4 test.
4. A line label holding characters a file name cannot (`"L 1/2"`): the offered file name is `L_1_2-velocity-fits.csv` — Task 4 test.
5. A write that fails (the chosen path is a folder): a warning box naming the path, the dialog stays open, nothing else changes — Task 4 test.

---

### Task 1: Core — one precision for every velocity readout

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_display.py`
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_fit.py` (`applied_fit_note`, end of file)
- Modify: `packages/nsgeo-core/README.md` (the `nsgeo.velocity_display` table, and `VELOCITY_DECIMALS`' row: "every velocity readout in the plugin (3)")
- Test: `packages/nsgeo-core/tests/test_velocity_display.py`, `packages/nsgeo-core/tests/test_velocity_fit.py`

**Interfaces:**
- Produces, in `nsgeo.velocity_display` and its `__all__`:
  - `velocity_number(v_m_ns: float) -> str` — `f"{v:.{VELOCITY_DECIMALS}f}"`, e.g. `"0.117"`.
  - `rdp_number(rdp: float) -> str` — `f"{rdp:.{RDP_DECIMALS}f}"`, e.g. `"6.6"`.
  - `rdp_sigma(v_m_ns: float, sigma_m_ns: float) -> float` — `2 * rdp_from_velocity(v) * sigma / v`; raises `ValueError` as `rdp_from_velocity` does.
  - `same_velocity(a_m_ns: float, b_m_ns: float) -> bool` — equal when both round to the same `VELOCITY_DECIMALS` places.
- Changes: `applied_fit_note(applied_v, current_v)` is `""` when `same_velocity`, else `f"applied {velocity_number(applied_v)}; now measures {velocity_number(current_v)}"`.

- [ ] **Step 1: Write the failing tests** (in `test_velocity_display.py`)

```python
def test_numbers_at_the_display_precision():
    assert velocity_number(0.11695) == "0.117"
    assert velocity_number(0.1) == "0.100"
    assert rdp_number(6.5678) == "6.6"

def test_rdp_sigma_is_first_order():
    v, s = 0.1, 0.002
    assert rdp_sigma(v, s) == pytest.approx(2 * rdp_from_velocity(v) * s / v)
    assert rdp_number(rdp_from_velocity(v)) == "9.0" and rdp_number(rdp_sigma(v, s)) == "0.4"

def test_rdp_sigma_refuses_what_rdp_refuses():
    with pytest.raises(ValueError):
        rdp_sigma(0.0, 0.001)

def test_same_velocity_at_three_decimals():
    assert same_velocity(0.08012345678, 0.0801)
    assert same_velocity(0.1004, 0.1)
    assert not same_velocity(0.0812, 0.0801)
```

and replace `test_applied_fit_note_is_quiet_when_the_velocities_agree_at_4dp` in `test_velocity_fit.py` with:

```python
def test_applied_fit_note_is_quiet_when_the_velocities_agree_at_3dp():
    assert applied_fit_note(0.07031, 0.07034) == ""
    assert applied_fit_note(0.0703, 0.0704) == ""
    assert applied_fit_note(0.0703, 0.0712) == "applied 0.070; now measures 0.071"
```

- [ ] **Step 2: Run them to see them fail** — core command (Global Constraints) with `tests/test_velocity_display.py tests/test_velocity_fit.py`. Expected: ImportError on the new names; the note test fails on `0.0703`.

- [ ] **Step 3: Implement the four helpers**, refactor `velocity_fit_text` to use `rdp_sigma`, change `applied_fit_note`. Update the module docstring: the one precision now rules every velocity readout in the plugin, the dialogs and panels included (drop "The Survey panel's dialogs and the Slices panel write their own"). Update `applied_fit_note`'s docstring ("agree at 3 dp").

- [ ] **Step 4: Run the core tests** — `tests/test_velocity.py tests/test_velocity_display.py tests/test_velocity_fit.py tests/test_velocity_source.py`. Expected: all pass.

- [ ] **Step 5: Update the core README table** (four new rows, `VELOCITY_DECIMALS`' wording); `ruff check`, `ruff format --check`; commit: `feat(core): velocity_display gives the one precision -- velocity_number, rdp_number, rdp_sigma, same_velocity`.

---

### Task 2: The velocity dialog — Apex, an RDP column, three decimals

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
- Modify: `docs/guide/getting-started.md` (the example `applied 0.0950; now measures 0.0998` → `applied 0.095; now measures 0.100`; `L12's fit at 18.0 ns now gives 0.0912` → `… now gives 0.091`; in the "**Set velocity…** on a grid's right-click menu" paragraph, one sentence: each fit is listed with its apex time, its velocity and its relative permittivity (RDP), each with its ±)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_grid_velocity_dialog.py`

**Interfaces:**
- Consumes: Task 1's `velocity_number`, `rdp_number`, `rdp_sigma`, `same_velocity`, plus `rdp_from_velocity`, `VELOCITY_DECIMALS`.
- Produces: column kinds `_LINE_COLUMNS = ("tick", "apex", "v", "rdp", "rms", "points", "flag")`, `_GRID_COLUMNS = ("tick", "line", "apex", "v", "rdp", "rms", "points", "flag")`; `_HEADER_TEXT["apex"] == "Apex (ns)"`, `_HEADER_TEXT["rdp"] == "RDP ± σ"`. The line dialog's default sort kind is `"apex"`. Column indices of tick, line, apex and v are unchanged (v stays at 2 in a line's dialog, 3 in a grid's).

- [ ] **Step 1: Write the failing tests** (line dialog file unless noted; use the file's `_stored`, `_dialog`, `_save_three`, `_apply` helpers)
  - `test_the_columns_say_apex_and_rdp`: headers of a line's dialog are `["", "Apex (ns)", "v ± σ (m/ns)", "RDP ± σ", "rms (ns)", "points", ""]`; grid file: `["", "Line", "Apex (ns)", "v ± σ (m/ns)", "RDP ± σ", "rms (ns)", "points", ""]`.
  - `test_a_fit_shows_its_velocity_and_rdp_at_display_precision`: a saved `_stored(20.0, 0.1, 0.002)` → v cell `"0.100 ± 0.002"`, RDP cell `"9.0 ± 0.4"`, apex cell `"20.0"`.
  - `test_a_header_click_sorts_by_rdp`: three fits with v 0.08, 0.10, 0.09; click the RDP header (`horizontalHeader().sectionClicked.emit(3)`) → rows in v order 0.10, 0.09, 0.08 (RDP ascending).
  - In the existing carry test (near line 1761): also `dialog.table.item(a, 3).text() == "—"`.
  - Rewrite `test_the_spin_box_is_a_four_decimal_velocity_…` as `test_the_spin_box_is_a_three_decimal_velocity_bounded_at_the_speed_of_light_in_air` (decimals `3`).
  - `test_a_picked_fit_is_applied_unrounded_at_three_decimals`: save `_stored(20.0, 0.10234, 0.002)`, select its row → `spin.value() == pytest.approx(0.102)`; `velocity().surface_velocity == pytest.approx(0.10234, abs=1e-6)` (the fit's own number, not the box's 0.102) and `chosen_source()`'s one member is that fit.
  - `test_an_untouched_apply_keeps_a_velocity_with_more_decimals_than_the_box`: line velocity `VelocityModel.constant(0.08012345678)` with a record; open, Apply untouched → the same model and record (to the last digit).
  - `test_the_average_shows_rdp_too`: `average_text() == f"{velocity_number(v)} ± {velocity_number(sg)} m/ns · RDP {rdp_number(rdp_from_velocity(v))} ± {rdp_number(rdp_sigma(v, sg))}"` for `_expected_mean()`.
  - Update every existing expectation that pins 4 decimals (`:.4f` → `velocity_number(...)` or `:.3f`; `startswith("0.0900")` → `"0.090"`) and every `"· t0 "` meta text → `"· apex "` in both test files.

- [ ] **Step 2: Run the two dialog test files** — expected: the new tests and the rewritten expectations fail.

- [ ] **Step 3: Implement in `velocity_dialog.py`:**
  - Columns and headers as in Interfaces; `_sorted_refs` gains `"apex"` (was `"t0"`) and `"rdp": lambda r: rdp_from_velocity(self._by_ref[r].v_m_ns)`.
  - Cells: `"apex": f"{fit.t0_ns:.1f}"`, `"v": f"{velocity_number(v)} ± {velocity_number(σ)}"`, `"rdp": f"{rdp_number(rdp)} ± {rdp_number(rdp_sigma(v, σ))}"`; across a carry v, rdp and rms are `"—"`.
  - `self.spin.setDecimals(VELOCITY_DECIMALS)`.
  - Every `round(…, 4) == round(…, 4)` / `!=` becomes `same_velocity(…)` (in `selected_fit_id`, `_outcome`, `_note`); every `:.4f` of a velocity becomes `velocity_number(…)` (`_note`, `_starred`, `_on_delete`).
  - Average: `f"{velocity_number(v)} ± {velocity_number(sigma)} m/ns · RDP {rdp_number(rdp_from_velocity(v))} ± {rdp_number(rdp_sigma(v, sigma))}"`; meta `"apex {t:.1f} ns"` / `"apex from {a:.1f} to {b:.1f} ns"`.
  - Docstring and comments: "then by t0" → "then by apex time"; "the box shows 4 dp" → "the box shows `VELOCITY_DECIMALS`".

- [ ] **Step 4: Run both dialog test files, then `tests/qgis/test_plugin_survey_dock.py` and `tests/pure/`** — expected: all pass (the Survey tooltip still at 4 dp here; Task 3 changes it).

- [ ] **Step 5: Guide edits, lint, commit:** `feat(velocity dialog): Apex for t0, an RDP column, velocities to three decimals`.

---

### Task 3: Three decimals in the grid dialog, the Survey panel and the Processing panel

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/grid_dialog.py` (velocity `_spin(0.0, 0.3, VELOCITY_DECIMALS, 0.001)` near line 240; `velocity_unchanged` and `_result_velocity` comparisons near 1442 and 1453 → `same_velocity`; the header hint near 1475 → `f"header ε {epsr:g} ≈ {velocity_number(v)} m/ns"`; docstrings "four decimals" → "the box's decimals")
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/survey_dock.py:369` → `f"\n  apex {f.t0_ns:.1f} ns · {velocity_number(f.v_m_ns)} ± {velocity_number(f.v_stderr_m_ns)} m/ns"`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/processing_dock.py:524,535` → `velocity_number(velocity)`, `velocity_number(resolved)`
- Modify: `docs/guide/getting-started.md` (`header ε 14 ≈ 0.0801 m/ns` → `header ε 14 ≈ 0.080 m/ns`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_grid_dialog.py`, `test_plugin_survey_dock.py`, `test_plugin_processing_dock.py`

**Interfaces:**
- Consumes: Task 1's `velocity_number`, `same_velocity`, `VELOCITY_DECIMALS`.

- [ ] **Step 1: Update the tests to the new copy and precision**
  - Grid dialog: rename `test_velocity_unchanged_compares_the_box_to_its_opening_value_to_four_places` → `…_to_three_places`; it opens on `0.08012345678`, `setValue(0.081)` → not unchanged, `setValue(0.080)` → unchanged. Add `assert d.velocity.decimals() == 3`. The hint tests (lines 219, 234) expect `velocity_number(v)`.
  - Add `test_ok_untouched_keeps_a_grid_velocity_with_more_decimals_than_the_box`: grid velocity `0.08012345678`; `_result_velocity()` returns that same model.
  - Survey: tooltip lines become `"  apex 15.6 ns · 0.090 ± 0.003 m/ns"` etc. (lines 169–180).
  - Processing: `"0.073 m/ns"`, `"this line says 0.080"`, `"0.081 m/ns"` (lines 574–587).

- [ ] **Step 2: Run the three files** — expected: the updated expectations fail.

- [ ] **Step 3: Implement** the edits listed under Files.

- [ ] **Step 4: Run the three files plus `tests/qgis/test_plugin_velocity_dialog.py -k "not slow"` and `tests/pure/`** — expected: all pass. Then `grep -rn "\.4f" packages/nsgeo-qgis/nsgeo_qgis` shows no velocity left at 4 decimals (Edit lines' Scale, lookup's scale and surface_plan's coordinates stay).

- [ ] **Step 5: Guide edit, lint, commit:** `feat: velocities to three decimals in the grid dialog, the Survey tooltip and the Migration row`.

---

### Task 4: Export CSV…

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/velocity_csv.py` (pure: no Qt, no QGIS)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
- Modify: `.github/workflows/ci.yml` (add `packages/nsgeo-qgis/nsgeo_qgis/velocity_csv.py \` to the mypy list)
- Modify: `docs/guide/getting-started.md` (after "A line's **Set velocity override…** has the same ticks…": "**Export CSV…** saves the table, one row per fit, for a spreadsheet: the line, the fit, its apex time, trace and distance, v, RDP, rms, points and the flag.")
- Test: `packages/nsgeo-qgis/tests/pure/test_pure_velocity_csv.py`, `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py`

**Interfaces:**
- Produces, in `nsgeo_qgis.velocity_csv`:

```python
@dataclass(frozen=True)
class FitRow:
    line: str                      # the label, never starred
    fit_id: str
    apex_ns: float
    apex_trace: int
    apex_distance_m: float | None  # None: the line has no distance calibration
    v_m_ns: float | None           # None (with sigma and rms): the fit crosses a carry
    v_sigma_m_ns: float | None
    rms_ns: float | None
    points: int
    flag: str

CSV_HEADER: tuple[str, ...] = ("line", "fit", "apex_ns", "apex_trace", "apex_distance_m",
    "v_m_ns", "v_sigma_m_ns", "rdp", "rdp_sigma", "rms_ns", "points", "flag")

def fits_csv(rows: Iterable[FitRow]) -> str: ...      # header + one line per row, csv module
def csv_file_name(name: str) -> str: ...              # "<name>-velocity-fits.csv"
```

  Numbers: `apex_ns` 1 decimal, `apex_distance_m` 2, `v_m_ns`/`v_sigma_m_ns` via `velocity_number`, `rdp`/`rdp_sigma` via `rdp_number(rdp_from_velocity(v))`/`rdp_number(rdp_sigma(v, σ))`, `rms_ns` 2; `None` → empty field. `csv_file_name` replaces every character matching `[^\w.-]` with `_`.
- Produces, on `VelocityDialog`: `export_button: QPushButton` (`"Export CSV…"`, beside Delete fit, enabled iff the dialog lists a fit, refreshed after Delete); `export_rows() -> list[FitRow]` (every listed fit, in table order); slot `_on_export_csv()`.

- [ ] **Step 1: Write the failing pure tests** (`test_pure_velocity_csv.py`)
  - `test_the_header_row`: first line of `fits_csv([])` is `",".join(CSV_HEADER)`.
  - `test_a_row_at_display_precision`: `FitRow("L1", "fit-2", 20.04, 30, 7.456, 0.10234, 0.00217, 0.1234, 4, "")` → `["L1", "fit-2", "20.0", "30", "7.46", "0.102", "0.002", "8.6", "0.4", "0.12", "4", ""]` (parse with `csv.reader`).
  - `test_a_fit_across_a_carry_has_blank_numbers`: `v_m_ns=v_sigma_m_ns=rms_ns=None` → `v_m_ns, v_sigma_m_ns, rdp, rdp_sigma, rms_ns` fields are `""`; flag text kept.
  - `test_no_distance_calibration_leaves_the_distance_blank`: `apex_distance_m=None` → `""`.
  - `test_a_flag_with_a_comma_survives`: flag `"disagrees with another fit; applied 0.095, now 0.100"` round-trips through `csv.reader`.
  - `test_file_names`: `csv_file_name("FILE__001") == "FILE__001-velocity-fits.csv"`, `csv_file_name("L 1/2") == "L_1_2-velocity-fits.csv"`, `csv_file_name("A") == "A-velocity-fits.csv"`.

- [ ] **Step 2: Run** `tests/pure/test_pure_velocity_csv.py` — expected: ImportError.

- [ ] **Step 3: Implement `velocity_csv.py`** (`csv.writer` into `io.StringIO`, default dialect). Run the pure tests — expected: pass.

- [ ] **Step 4: Write the failing dialog tests** (use `answer_modal(QFileDialog, "getSaveFileName", (str(path), "CSV (*.csv)"))`)
  - `test_export_writes_every_fit_in_table_order`: three saved fits, one unticked, table sorted by v (header click) → the file parses to a header plus three rows whose `fit` column follows the table's order and whose `v_m_ns` equals the table cell's text before `" ± "`; `apex_distance_m == f"{synthetic_metres()[apex_trace]:.2f}"`.
  - `test_export_offers_the_line_name_in_the_site_folder`: the `getSaveFileName` call's default path is `session.root / "FILE__001-velocity-fits.csv"`; grid file: `session.root / "A-velocity-fits.csv"`, and a starred line's `line` field has no `*`.
  - `test_export_adds_csv_to_a_bare_name`: answer `tmp_path / "fits"` → `tmp_path / "fits.csv"` is written.
  - `test_export_changes_nothing`: after export, the line's velocity, record and fits are as before and the dialog is still open (`isVisible()` unchanged, `result()` unchanged).
  - `test_export_cancelled_writes_nothing`: answer `("", "")` → no file in `session.root` ending `.csv`.
  - `test_a_failed_export_says_why`: answer the path `tmp_path` (a folder); `answer_modal(QMessageBox, "warning", QMessageBox.StandardButton.Ok)` records one call whose text contains `str(tmp_path)`.
  - `test_export_needs_a_fit`: no fits → `export_button.isEnabled()` is False; save one, reopen → True; delete it → False.
  - `test_export_with_no_distance_calibration_leaves_distance_blank`: in the `gps_site` fixture or with a line whose `measuring_axis()` raises (monkeypatch `Line.measuring_axis` to raise `ValueError`) → `apex_distance_m` field `""`, no error logged.
  - Carry: in the carry test's dialog, `export_rows()` for the carry fit has `v_m_ns is None`.

- [ ] **Step 5: Run them** — expected: fail (no `export_button`).

- [ ] **Step 6: Implement in the dialog.**
  - `export_rows()`: for each ref in `self._refs`, a `FitRow` from `self._by_ref[ref]` (at its line's zero), `self._labels[key]`, `flags` text as the flag column holds it, `None` numbers when `self._crosses_carry(ref)`; distance from `self.session.line_for_key(key).measuring_axis().metres[clamped apex_trace]`, `None` when `measuring_axis()` raises `ValueError` (read each line's axis once per export).
  - `_on_export_csv()`: name is `self.grid_id` or `self._labels[self.key]`; `QFileDialog.getSaveFileName(self, "Export CSV", str(self.session.root / csv_file_name(name)), "CSV (*.csv)")`; empty → return; no suffix → add `.csv`; write `fits_csv(self.export_rows())` with `open(path, "w", encoding="utf-8", newline="")`; on `OSError` → `QMessageBox.warning(self, "Export CSV", f"Could not write {path}: {exc.strerror or exc}")`.
  - The button's enabled state is set wherever Delete's row refresh happens (`_fill_table`).

- [ ] **Step 7: Run** the pure test, both dialog files, `tests/pure/test_plugin_boundary.py` and `tests/pure/test_no_orphan_signals.py`; run the CI mypy command with the new file. Expected: all pass, mypy clean.

- [ ] **Step 8: Guide sentence, CI mypy line, lint, commit:** `feat(velocity dialog): Export CSV… writes the table's fits`.

---

### Finish

- [ ] Full plugin suite once (`packages/nsgeo-qgis/tests`) and the core velocity tests; note any failure that also fails on main.
- [ ] Hand to the owner for a walkthrough (a page and a QGIS profile linked to this worktree, as for earlier walks).
