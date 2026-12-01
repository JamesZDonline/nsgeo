# M17c walkthrough fix 2: before merge — a 10× threshold, a red band, tape cells greyed, the gap read-out names its left-out traces

Branch `nsgeo-m17c`, worktree `.worktrees/nsgeo-m17c`. Head before this fix: `5ed8638`.
Read `global-constraints.md` beside this brief (rules, privacy, exact commands) and
`walkthrough-fix-w4-brief.md` / `walkthrough-fix-w4-report.md` for the previous round. Real survey data
is symlinked under `packages/nsgeo-core/tests/data/local/`; **both `with-dzg/` and `grid2/` are real now**
(the second survey was copied to this machine), so no real-data test should fail for missing data.

## Why

The walkthrough is finished (2026-12-01). Every check passed except W4 and W4c, which carry notes, and
the author chose (2026-12-01) to **merge Plan A with automatic gaps as a starting point** and to design a
profile-based gap/filler editor next (with #241). Before merging, these small fixes from the notes:

- W8: "6× is too small". Measured on the 60 survey1 lines with the 0.5 m minimum: 6×, 8× and 10× give
  the same 8 lines with gaps (10× only trims run edges, e.g. FILE__028's second lift leaves 3 traces out
  instead of 8); 15× loses the marked lifts on FILE__016 (its carry steps are 13.8× usual) and FILE__002.
  **Ruling R16: `GAP_FACTOR = 10.0`** — the largest round factor that keeps every lift the author marked.
- W4a: the squeezed band was easy to miss: **make it red**.
- W9: Gap over on tape lines should be **greyed and not editable** (today it reads `—` and ignores typing,
  but does not look disabled). Same for the Spacing cell on tape rows.
- W4: "how would I know traces 652 and 653 are left out?" The profile never says which traces a gap
  dropped. **The gap read-out names them.**

## What to build

1. **Threshold.** `GAP_FACTOR = 10.0` in `packages/nsgeo-core/src/nsgeo/geometry/spacing.py`; module
   docstring, `GAP_TIP` ("Empty means automatic: 10× the line's usual step.") and the guide follow. Update
   `global-constraints.md`'s "Exact values" line (`GAP_FACTOR = 10.0`, ruling R16) — that file is the
   branch's contract, so change only that value and say so in the report. Tests that encode 6 (synthetic
   geometry, `auto 0.10` copy, real-data trace sets) change with it: prefer adjusting geometry, re-measure
   real-data expectations on the real files (indices and counts only), and name every changed test.
   `auto {v:.2f}` copy stays; the value it shows changes (about `auto 0.17` on survey1).
2. **Grid2 count.** `test_the_grid2_lines_with_a_gap_count` asserts 9 with `# re-measure on the desktop`.
   The data is here now: measure it under the final rule (10×, 0.5 m minimum), assert the measured number,
   and drop the comment. Also run the whole `test_spacing_real_files.py` and any other real-data file that
   touches gaps (`-m real_data` for the QGIS ones) on both surveys.
3. **Red band.** `SQUEEZE_COLOUR` in `ui/profile_view.py` becomes a clear red that reads on the profile's
   background in both light and dark QGIS themes, and is distinct from `PICK_COLOUR` (224, 66, 27, an
   orange-red used for pick dots) and `CURSOR_COLOUR`: e.g. a crimson around (210, 20, 50). Keep the band
   geometry as is. If a test pins the old green, change it and name it.
4. **Tape cells greyed.** In `ui/edit_lines_dialog.py`, on tape rows the Gap over and Spacing cells are shown
   disabled (greyed text and not selectable for editing, the way the dialog already shows other non-editable
   cells, if it has such a style; otherwise `Qt.ItemFlag` without `ItemIsEditable`/`ItemIsEnabled` and the
   tooltip kept). The `—` text and tooltips stay. Rows moved with the row buttons keep the right state
   (the previous round's bug class). Test it.
5. **Gap read-out names its left-out traces.** Over a gap, the read-out is today `{m:.2f} m along (gap)`.
   When the gap the pointer is in has left-out traces, it becomes
   `{m:.2f} m along (gap; traces {a}–{b} left out)` (en dash, trace numbers as the read-out already prints
   them, 0-based `trace {i}`), or `(gap; trace {a} left out)` for one. A gap with none left out keeps
   `(gap)` verbatim. "The gap the pointer is in" = the run of left-out traces between the two drawn traces
   either side of the pointer; take it from `TraceAxis` (add a small query there; no Qt) rather than
   recomputing the rule. Pure test for the query, QGIS test for both read-out forms, and a real-data test on
   FILE__011 (pointer at about 13.1 m along: `traces 652–653 left out`).
6. **Guide** (`docs/guide/getting-started.md`, the Gap over / squeezed / Spacing passage): automatic gaps
   and squeezed stretches are nsgeo's **best guess from the GPS**, which reports a position only every
   20 or so traces, so their edges can be off by several traces; the threshold is 10×; the band is red; the
   read-out over a gap names the traces it left out. Plain words, no internal names. One sentence may say
   that marking gaps by hand on the profile is planned — no issue numbers or dates.

## Tests, commits, report

TDD: each new behaviour's test seen failing first. One commit per numbered item, or group 1+2 and 3+4 if
that is cleaner; commit style as in `git log`, ending `(#134)` and your Co-Authored-By line. Run only the
files you touch while iterating; at the end run the full core+pure suite once (about 11 minutes; expect no
data failures now) and the QGIS files you touched plus their `-m real_data` tier. **Do not run the whole
QGIS tier**, and leave no test process running when you report. Known failure here, not yours:
`test_plugin_cut_sections.py::test_an_open_cut_shows_the_message_when_its_engine_goes_away`.

Write `walkthrough-fix-2-report.md` beside this brief (what changed, commits, every changed test and why,
results with numbers, the measured grid2 count, concerns) and commit it. Do not push. Do not merge main.
Do not touch any other worktree; never `git stash`; add files by name (never `.venv-tools`).
