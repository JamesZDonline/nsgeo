# SDD ledger — plan: docs/superpowers/plans/2026-11-13-nsgeo-m19a-plan-b-mag-finish.md

Spec: docs/superpowers/specs/2026-11-12-nsgeo-magnetometer-design.md (approved 2026-11-13).
Branch: nsgeo-m19-mag (worktree .worktrees/nsgeo-m19-mag). Controller: Claude Opus 5.5, 2026-11-26.

## Setup (2026-11-26)

- Real-data links were missing from this worktree (every real-data test had been skipping). Linked each
  entry of the main checkout's packages/nsgeo-core/tests/data/local/ in. mag-data is real; grid2 is broken
  reparse-point links on this laptop (see memory laptop-walkthrough-data).
- .venv-tools recreated without pip (python3 -m venv --without-pip, filled by ~/anaconda3 pip): ruff 0.17.1, mypy 2.4.0.
- Roadmap on main updated: 7bf6e834.

## Baselines (at 75e13936, Task 0 included)

- core + pure: 2151 passed, 14 skipped, 3 xfailed, **9 failed + 9 errors**, all grid2 / second-survey
  real-data tests (broken links on this laptop). Not a regression; any other failure is.
- lint: clean. types: clean (69 files).
- qgis full tier: see baseline-qgis.txt in this directory (run in background from 75e13936).

## Task 0 (done inline by the controller before SDD began)

Task 0: complete (commits 67527924..75e13936, inline, not task-reviewed). Covered by the final whole-branch review.

## Pre-flight scan

| Pair / task | Produces → consumes | Found |
|---|---|---|
| T0 × T1 | T0 `missing_footprints` reads each traverse's placement (shift, scale) → T1 writes shifts/scales | Consistent: a typed destagger moves the blank (T0 test pins it). |
| T1 × T2: survey_dock.py | T1 grid menu + file row `Edit lines…`; T2 file row `Change setup…` | Copy orders the file row `Edit lines…`, `Change setup…`, `Remove file from site`. Ruling R1. |
| T1 × T2: session.py | `edit_traverses` / `change_mag_setup`, both via `set_mag_file` | Independent; T2 keeps scales/shifts (C20). Clean. |
| T1 × T2 × T3: getting-started.md Step 10 | each adds a paragraph; T3 drops "not built yet" for export and destagger | T1 makes destagger real before T3 runs. Ruling R2. |
| T2 × T3: mag_dock.py, plugin.py | T2 Change setup… button on File row + `setup_requested`; T3 Export button + `export_requested` | Different widgets/signals. Clean. |
| T0 × T3 | T0 NaN in `grid_map` → T3 export values "equal export_map().array with NaN preserved" | Consistent. |
| T1 alone | 8 rows/32 traces/Length 4.00 vs mag_site M1 (4 × 4 m, MagSetup(), synthetic file) | Consistent with 0.5 m spacing, 8/m. Real-data test: Q5 asserts ≥0.375 and ≤0.125 medians; failure reported, not loosened. Clean. |
| T1 alone: drift vs main (M17b TrackEdit, session D bulk) | plan names start_spin/Set/Snap, offset Shift, Flip, grid_combo, Move, ↑/↓, Fit, Measure | All exist in edit_lines_dialog.py today; GPS rows are TrackEdit, not used by mag. No drift. |
| T2 alone | far_x test: traverse 1 offset 4 − 0.25 on axis "y" | Matches traverses(): across = x for axis y. Clean. |
| T3 alone | `mosaic` gains keyword limits defaulting to today's | Clean. |

Rulings:
- R1: Task 1 builds the file row menu as `Edit lines…`, `Remove file from site`; Task 2 inserts `Change setup…` between them. — The Copy is the end state; Task 1 must not add an unwired entry. — Cost if wrong: one menu reorder.
- R2: Task 1 rewrites Step 10's closing sentence so only exporting (and Measure on mag) are "not built yet"; Task 3 then removes export from it. — Keeps the guide true after each commit. — Cost if wrong: one sentence.

## Tasks

- Task 1: dispatched (sonnet), BASE 75e13936, brief task-1-brief.md, report task-1-report.md.
- Task 1: implementer DONE, bdcadb0f. Q5 sign: -0.25 won (median |lag| 0.5 unshifted, 1.0 at +0.25, 0.125 at -0.25). Guide section is Step 11 on this branch (brief said Step 10). Concerns logged in task-1-report.md (code before first test run, RED re-created by tagged stash; extra mag Scale tooltip; Note column judges scale only on mag).
- Task 1: review dispatched (sonnet) on review-75e13936..bdcadb0f.diff.
- Task 1: review ✅ spec, Approved. 0 Critical, 0 Important, 7 Minor parked for the final review: (1) session.py:238 placed() before changes() early-out, frames fetched 3x; (2) session.py:221 repeated `if mag is not None` guards, and no test for REMOVED when the grid holds no file; (3) edit_lines_dialog ~354 `for key in [] if self._mag else ...` cryptic; (4) ~1105 mag accept duplicates GPR tail; (5) mag _note, status text, Scale tooltip, duplicate-key ValueError untested; (6) print() and inner import in the Q5 test; (7) process note: RED re-created after code.
Task 1: complete (commits 75e1393..bdcadb0, review clean)
- Task 2: dispatched (sonnet), BASE bdcadb0f, brief task-2-brief.md, report task-2-report.md. Told: guide section is Step 11; insert Change setup… per R1.
- Task 2: implementer DONE, 648eaa4a. Concerns: test_no_orphan_signals SHADOWED["changed"] 2/2 -> 3/4 (MagSetupForm.changed); extra tooltip on Change setup… button; guide Survey bullet edited; MagSetupDialog.every_file attribute added.
- Task 2: review ✅ spec, Approved. 0 Critical, 0 Important. ⚠️ orphan-signals pin unconfirmed in report -> controller ran tests/pure/test_no_orphan_signals.py + test_plugin_boundary.py: 9 passed. Minor parked: (1) every-file mode fit-prompts only this dialog's file; other files may not fit (walkthrough question); (2) `dialog.isVisible() is False` asserts nothing in the site-replaced test; (3) plugin.open_mag_setup_dialog `name` holds a MagFile; (4) dialog __init__ _refresh unguarded (plugin catches); (5) orphan pin counts only.
Task 2: complete (commits bdcadb0..648eaa4, review clean)
- Task 3: dispatched (sonnet), BASE 648eaa4a, brief task-3-brief.md, report task-3-report.md. Told: guide Step 11 closing sentence -> only Measure not built; README line 69 first sentence only; no roadmap edits on the branch.
- Task 3: implementer DONE_WITH_CONCERNS, 6a2dc3e5. Concerns: (1) export_requested pinned in SHADOWED; (2) NSGEO_MAX_DISTANCE_M from first file's spacing only; (3) replace removes old layer before write, lost if write fails; (4) README item placed under "What it does".
- Ruling R3: NSGEO_MAX_DISTANCE_M is per grid: one number when all equal, else comma-joined in NSGEO_GRIDS order. — Metadata must describe what was drawn; mixed-spacing sites are possible. — Cost if wrong: one metadata format change. Sent back to the implementer before review.
- Ruling R4: concern 3 accepted. Q12 mandates removing the layer before the write (Windows file locks); the failure message must be posted. — Cost if wrong: a user re-adds a layer after a failed overwrite.
- Task 3: R3 fix ad274bf3 (per-grid NSGEO_MAX_DISTANCE_M via finish.in_metres(spacing), two tests). Core + pure to completion: 2174 passed, 11 skipped, 3 xfailed, 0 failed. Note: the main checkout's tests/data/local/grid2 now holds real files (dir mtime 2026-11-26 00:00, not this branch's doing) and with-dzg exists, so the grid2 baseline failures are gone. New baseline: 0 failed.
- Task 3: review ✅ spec, Approved. 0 Critical, 0 Important. Minor parked: (1) plugin.py:411-421 old layer removed before the "no mag file" spacings check; move the removal next to the write; (2) no test for R4 (Yes, then write fails: message posted, partial file unlinked); (3) test_pure_mag_engine constant==literal check, mid-function import; (4) mag_dock module import kept for monkeypatch, uncommented; (5) docstring/README line wrapping; (6) busy_cursor entered twice.
Task 3: complete (commits 648eaa4..ad274bf, review clean)
- Task 4: final whole-branch review dispatched (opus) on review-86f4016c..ad274bf3.diff (Plans A+B). Full QGIS tier on HEAD to follow the baseline run.
- QGIS baseline (started at 75e13936; files changed during the run; grid2 data restored mid-run): 3271 passed, 5 failed: 4 grid2/second-survey real-data + test_plugin_site_scope::test_editing_a_grid_in_site_scope_never_overlaps_preparations.
- Final review (opus): Ready to merge "With fixes". 0 Critical; Important: (1) a mag export hides a later live GPR slice; (2) a mag export covers the live Mag layer, so panel changes look dead; (3) every-file Change setup fit-checks one file (§6.1.4). Minor: guide menu bullet lacks Edit lines…, duplicate "Measure not available", §4 slices row; remove_grid "line(s)"; mag _note; README wrap. Parked triage: only Task 2 #1 must fix before merge (= Important 3); Task 3 #1, #2 optional in the fix wave; the rest later.
- Ruling R5: layer order top→bottom: live GPR slice (above every nsgeo raster), GPR exports, Mag live layer, mag exports (directly below Mag). — Keeps P3's fix, keeps the slice visible after a mag export, keeps Mag panel changes visible. Changes plan Q11 for mag exports. — Cost if wrong: a layer-order tweak; the author may prefer the mag export on top.
- Ruling R6: every-file Change setup gathers fit_problems for every target file and asks once; status counts other misfits. — Spec §6.1.4 forbids silent misfits. — Cost if wrong: one extra prompt.
- Ruling R7: fix wave = F1–F6 in final-fix-brief.md (R5, R6, guide accuracy, export removal before write + R4 test, README wrap). All other parked minors deferred. Stale full-QGIS run on ad274bf3 stopped; full tier runs once after the fix wave.
- Fix wave: 47564277 (F1–F6). core+pure 2174 passed, 0 failed; 455 QGIS passed. Concerns: (1) _restore re-adds a mag export above Mag; (2) top_of_exports treats any raster directly above Mag as a GPR export; (3) multi-file wording when only this file misfits in every-file mode.
- Ruling R8: concern 1 is fixed in the same wave; mag-ness is read from the layer (NSGEO_INSTRUMENT=mag). — R5 must hold on every path. — Cost if wrong: none beyond the extra commit.
- Ruling R9: concerns 2 and 3 accepted. A user raster above Mag going under the live slice is harmless; the wording is only cosmetic. — Cost if wrong: a cosmetic follow-up.
- Fix wave follow-up d97b67fb (R8). Controller checks: full mypy list clean, ruff clean; RED confirmed for test_a_restored_mag_export_goes_back_under_the_mag_layer on 47564277 (5 == 6+1). Full QGIS tier running on d97b67fb.
- Fix-wave re-review (sonnet): findings 1–7 all ADDRESSED, no new breakage. Minor: Change setup's "n files" count is by file name (same-named files in different folders count once). Parked.
- Final review: clean after one fix wave (commits ad274bf..d97b67f).
- Full QGIS tier on d97b67fb: 3320 passed, 0 failed, 1 warning (pre-existing GDAL FutureWarning in test_plugin_band_times_on_add, also in baseline). core + pure: 2174 passed, 0 failed. Lint, full-list types clean.
- Deploy: the ns_geo_mag profile links nsgeo_qgis to this worktree and the core is found through that link; a QGIS restart picks up d97b67fb.
- Walkthrough published: https://claude.ai/artifact/NjbMqVJ9SudhDz4JBSENGM (db collection "checks", 16 checks). Waiting on the author's results (human gate). Then: roadmap/memory, merge asks first, retire ledgers into docs/superpowers/sdd/, file Plan A follow-ups.

## Retired (2026-12-04)

Walkthrough and merge were finished on the desktop: Plan B walked, fixes landed (e.g. 4c979685, walkthrough C3),
and M19a merged to main as #267 (cb2b4643). Plan A's record was retired in 7fc1944a.
This record keeps the ledger, the shared globals, the task briefs and reports, and the final fix wave's brief and
report. The review packages (`review-*.diff`) and test logs (`baseline-qgis.txt`, `qgis-head.txt`) named above
were scratch files and are not kept: each review range can be regenerated with `git diff <base>..<head>`.
