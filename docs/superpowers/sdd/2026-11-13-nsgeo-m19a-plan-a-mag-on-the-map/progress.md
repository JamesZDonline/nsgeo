# SDD ledger — plan: docs/superpowers/plans/2026-11-13-nsgeo-m19a-plan-a-mag-on-the-map.md

Spec: docs/superpowers/specs/2026-11-12-nsgeo-magnetometer-design.md (approved 2026-11-13).
Branch nsgeo-m19-mag, worktree .worktrees/nsgeo-m19-mag. Plan commit 8fed2a7 (on top of main 5d42b1e).

## Pre-flight
- Roadmap "In progress: M19a Plan A building" on main 69f2a05 (+ whitespace fix 205d370).
- .venv-tools present (ruff 0.17.1, mypy 2.4.0).
- Real data linked into packages/nsgeo-core/tests/data/local/: mag-data/ (plan) plus the campus lines, with-dzg/, grid2/ and the .gpr files.
  Ruling: link all local real data, not only mag-data — so the GPR real-data tests run too and "GPR unchanged" is checked on real files — costs nothing if wrong (symlinks, git-ignored).
- Baselines: core+pure 1524 passed, 5 skipped (361 s); ruff clean; ruff format clean (221 files); mypy clean (53 files). qgis: see baseline-qgis.txt.

## Pre-flight scan

| Rows | Produces → consumes | Found |
|---|---|---|
| T1→T2 | MagSetup, traverses(setup, grid, n_rows, n_readings, scales, shifts), read_grad601, mark_missing → MagFile | consistent; T1 tests build Grid without instrument (T2 adds the field with default "gpr") — fine |
| T1→T2,T3 | tests/real_data.MAG_FILES, test_mag_real_files.py (created T1, extended T2, T3) | sequential, fine |
| T2→T3 | MagFile.points(grid) → grid_map | consistent |
| T2→T4 | Grid.instrument, Site.mag_files/.mag_setup/.mag_view, core _COLOUR_SCOPES "mag" → session API, session COLOUR_SCOPES "mag" | consistent (both scope lists gain "mag") |
| T3→T6 | grid_map(mag, grid, cell, FinishSettings), mosaic(..., max_pixels, max_covered), display_centre, DEFAULT_CELL_M → MagEngine | consistent; engine converts SliceFinish.in_metres(setup.spacing_m) (P15) |
| T4→T5 | session mag API, SurveyDock.mag_import_requested, open_grid_dialog(instrument=), plugin_testing.synthetic_grad601, mag_site fixture → MagImportDialog + wiring + tests | consistent |
| T4→T6 | SurveyDock.mag_grid_selected, mag_changed, mag_site → MagDock | consistent |
| T5→T6 | MagImportDialog.imported → plugin shows Mag panel (T6 wires; T6 test) | consistent |
| T4,T5,T6 share plugin.py | each adds its own wiring | sequential, fine |
| T1 self | tests vs interfaces: stored_along helper uses placement.along; fit copy "{rpm:g}" → "8", "{length:g}" → "30"; default axis y so "across X" | agrees |
| T2 self | mag_view clean vs round-trip test; validate copy vs tests; MagSetup.from_dict({}) tolerant (T1) vs "anything it refuses reads as None" | agrees |
| T3 self | max distance 0.1875 at cell 0.125 fills single empty rows between 0.25 m traverses; layout far_y=True, axis x → offsets descend from 30 | agrees |
| T3 self | test_the_six_real_grids_land_where_the_layout_puts_them compares mosaic with bilinear sample of each grid's own map — partly mirrors the code | Ruling: keep as written — its independent assertions are the NaN block x 0–60, y 0–30 and each grid's window landing at its origin; a reviewer may still raise tautology and it will be adjudicated — costs a weak test if wrong |
| T4 self | mag_site: 8 × 32 readings under MagSetup() = 4 × 4 m, fits 4 × 4 grid | agrees |
| T5 self | summary test row 2 → "traverse 3"; misfit file 60 × 240 on 4 × 4 M2 | agrees |
| T6 self | centre test 4 ± 3; five-panel menu test; another-CRS test needs a third mag grid with a file in the test itself | agrees |
| Global vs tasks | "a site without mag saves exactly as before" pinned in T2; GPR panels filtered in T4; mag_engine.py in mypy list in T6 | agrees |
| Human gate | Checkpoint C1 (import dialog mockup) before T5 | Ruling: build the mockup during T1–T4 so the author can answer without stalling the run; T5 dispatch waits on the answer — costs a pause only if the author has not answered by then |

## Tasks
Task 1: dispatched (BASE 8fed2a7, implementer sonnet)
Task 1: implementer DONE 886f33d (core+pure 1554 passed, 5 skipped); review dispatched (opus) on review-8fed2a7..886f33d.diff
Task 1: review (opus) — spec ❌: 1 Critical (trace_coords lost the traces_per_metre > 0 guard; 3 QGIS layers tests fail, inf geometry in GPKG). Fix round 1 sent to implementer.
Task 1: minor (deferred): read_grad601 skips blank lines anywhere — an interior blank line silently shifts later traverses; refuse interior blanks
Task 1: minor (deferred): float() accepts nan/inf/1_000 tokens; refuse non-finite values
Task 1: minor (deferred): sensor_separation_m unchecked (NaN/negative) when sensors == 1; check finite > 0 always
Task 1: minor (deferred): corner/axis mapping not pinned (far_x-only case for axis y; an axis="x" fit_problems sentence)
Task 1: minor (deferred): "{field} must be" copy matched loosely in test_other_fields_are_checked
Task 1: minor (deferred): setup round-trip test leaves several fields at defaults
Task 1: minor (deferred): short scales/shifts give a bare IndexError in traverses(); check length
Baseline qgis: 2309 passed, 0 skipped, 1 warning (24 min; run overlapped Task 1's edits, modules imported before them)
Task 1: fix round 1 done ca40c85 (guard shared via _per_metre; +1 core test; layers -k unplaceable 4 passed; core+pure 1555 passed 5 skipped); re-review dispatched (sonnet)
Task 1: fix round 1/5 (1 addressed, 0 open; commits 886f33d..ca40c85)
Task 1: complete (commits 8fed2a7..ca40c85, review clean after 1 fix round; ⚠️ trailer/push/real-data checked by controller)
Task 2: dispatched (BASE ca40c85, implementer sonnet)
Task 2: implementer DONE_WITH_CONCERNS 384ce54 (core+pure 1586+1 README fix; QGIS session+grid dialog 262 passed; concerns: TDD partly not red-first for Grid/MagFile/Site tests; test_rejects_future_schema_version 3→4; mag_setup/mag_view written without schema bump per P8); review dispatched (opus)
Task 2: review (opus) — spec ✅; 1 Important (MagFile.points walked order and traverses() corrections unguarded; two mutants survive). Fix round 1 sent to implementer.
Task 2: minor (deferred): missing/malformed "setup" in a mag_files entry loads silently as MagSetup(); unknown correction keys ignored; "1"/"01" rows collapse
Task 2: minor (deferred): OverflowError from a huge integer in MagSetup.from_dict escapes the tolerant mag_setup load and the mag file load (project.py:480, :673)
Task 2: minor (deferred): grid mismatches at load surface as ValueError from validate(), not ProjectError (matches existing line behaviour)
Task 2: minor (deferred): _mag_site test helper returns an unused MagSetup class; imports inside test functions
Task 2: carry-forward → Task 4: grid_dialog result_grid must carry instrument (editing a mag grid today would make it GPR) — already in Task 4's brief (P13), restate in dispatch
Task 2: carry-forward → Task 6: the Mag panel must not write mag_view on a site that has never had mag (keeps "no mag_* keys" for GPR-only sites)
Task 2: fix round 1 done 9e48571 (two tests, each fails against its mutant); re-review dispatched (sonnet)
Task 2: fix round 1/5 (1 addressed, 0 open; commits 384ce54..9e48571)
Task 2: complete (commits ca40c85..9e48571, review clean after 1 fix round; ⚠️ ruff/mypy re-checked by controller)
Task 3: dispatched (BASE 9e48571, implementer sonnet)
Task 3: implementer DONE 359e964 (core+pure 1600 passed, 5 skipped; real: ex1 100% finite, ex3 50.9%; seams r 0.924/0.947/0.939); review dispatched (opus)
Task 3: review (opus) — spec ❌: coverage test lacks "far side blank"; coverage test used the layout setup, not MagSetup(). Minor 4 (rotated UTM grids split each traverse across two cell rows; 118 rows/116 partial at az 17°).
Task 3: Ruling: raise Minor 4 to must-fix — the author's real grids are rotated at UTM coordinates, so every walkthrough grid would show the split; fix by binning in grid-local metres (MagFile.local_points; points derived from it; shared mean-per-cell helper) — costs a small interface addition (local_points) if wrong
Task 3: fix round 1 sent (far-side assertion, MagSetup() for coverage, local binning + rotated-UTM test)
Task 3: minor (deferred): layout test's `both` mask hides pixels NaN in the mosaic but finite in the grid map; use equal_nan exact comparison
Task 3: minor (deferred, plan-mandated): window maths copied a third time (site_engine._gather, export_pipeline._window_of, mag map); a lattice_window helper in slices/site.py could serve all three
Task 3: minor (deferred): DEFAULT_CELL_M lacks `: float`; lambdas need noqa E731; _six() builds maps twice (module fixture)
Task 3: follow-up to file: GPR slices have the same boundary-split hazard when line offsets are multiples of the cell (e.g. 0.25 m offsets at 0.05 m cells) on rotated UTM grids — check and file an issue at the end
Task 3: fix round 1 done c91e563 (far side 0.149/0.871; MagSetup() coverage; local binning, rotated test RED 16 cols → GREEN 8; seams unchanged; core+pure 1601 passed 5 skipped); re-review dispatched (sonnet)
Task 3: fix round 1/5 (3 addressed, 0 open; commits 359e964..c91e563)
Task 3: complete (commits 9e48571..c91e563, review clean after 1 fix round)
Task 4: dispatched (BASE c91e563, implementer sonnet)
Task 4: implementer DONE_WITH_CONCERNS 495e1fa (10 QGIS files 900 passed + 1 order-dependent pre-existing failure test_the_feature_list_follows_the_layer_list_not_its_signal when run with edit_lines/survey/grid dialog files — passes alone; core+pure orphan-signal fix, pure 301 passed)
Task 4: carry-forward → Tasks 5/6: remove mag_import_requested (T5) and mag_grid_selected (T6) from KNOWN_UNCONSUMED in tests/pure/test_no_orphan_signals.py once connected
Task 4: note: layers.py still takes the layer CRS from site.grids[0] and draws mag grids in the Grids layer (outline drawn the same — intended, plan said outlines unaffected)
Task 4: review dispatched (opus)
Task 4: review (opus) — spec ✅; 1 Important (instrument switch after a corner Fit / "Use these" overwrites the measured size with 30×30 or 10×10, no hint). Fix round 1 sent. Stash stack checked: empty, tree clean.
Task 4: minor (deferred, plan-mandated): test_a_new_mag_grid_starts_at_the_usual_setup's spacing check is vacuous (GPR default spacing is already 0.5)
Task 4: minor (deferred): a typed spacing is overwritten on an instrument switch (only sizes are tracked as typed)
Task 4: minor (deferred): "is a mag grid" decided in several places with literal "mag" (session.py:737, survey_dock.py:192, _is_mag_grid, GridDialog); GPR_GRID_SIZE_M repeats the spin default
Task 4: minor (deferred): _site_crs docstring stale (site_engine.py:757); layers.py still uses grids[0].crs; mag outlines drawn in the GPR Grids layer — decide in Plan B/Task 6
Task 4: minor (deferred): _selected_targets docstring omits mag files; preference lines > cuts > mag files
Task 4: minor (deferred): session.move_lines and add_cut do not refuse a mag grid (UI filters protect; validate would refuse saves)
Task 4: minor (deferred): polish — MAG_GRID_REMOVAL_TEXT under the cut-prompts comment; constants split _FORM_LABELS comment; _velocity_label width; _mag_items docstring
Task 4: follow-up to file: pre-existing order-dependent failure test_the_feature_list_follows_the_layer_list_not_its_signal (a leaked 'grids' ogr layer becomes currentLayer) when edit_lines + survey + grid dialog files run together — reproduced at c91e563 by the reviewer
Task 4: fix round 1 done 60241ab (early return on _measured; test RED (30,30)≠(20,20) → GREEN; grid dialog 148 passed); re-review dispatched (sonnet)
Task 4: fix round 1/5 (1 addressed, 0 open; commits 495e1fa..60241ab)
Task 4: minor (deferred): _measured not cleared when a single corner row is edited/removed or the corners' CRS changes, so a later instrument switch keeps the old size (conservative); a Fit measuring (None, None) still counts as measured
Task 4: complete (commits c91e563..60241ab, review clean after 1 fix round)
Ruling: Checkpoint C1 (import dialog mockup) is unanswered after Task 4, so Task 6 is built before Task 5 — Task 6 depends on Task 5 only for MagImportDialog.imported → show the Mag panel; that wiring and test_importing_shows_the_mag_panel_on_the_imported_grid move into Task 5 — costs a re-plumb only if Task 5's dialog changes its signal
Ruling: the guide's "Step 10: Magnetometer grids" moves from Task 6 to Task 5, so it is written against the import dialog as built after C1 — costs nothing if wrong (docs only)
Task 6: dispatched (BASE 60241ab, implementer sonnet; built before Task 5 per ruling)
Task 6: implementer DONE cbe4075 (pure 310 passed 1 skipped; QGIS 6 files 342 passed; real test ran; whole site six real grids 0.8 s kriging / 1.3 s min-curv; orphan-signal test pins edited beyond brief); review dispatched (opus)
Task 6: review (opus) — spec ❌: guide says a Survey click opens the Mag panel, it does not (and the hidden click dirties the site via mag_view). Fix round 1 sent with 4 items.
Ruling: a Survey click on a mag grid/file row shows the Mag panel on that grid (connect mag_grid_selected → show_mag_panel, as a line click opens the Profile); navigation (show_grid) never writes mag_view — only changes made in the Mag panel are remembered — costs a panel popping open on a click if the author dislikes it (walkthrough)
Ruling: raise Minor 2 (Colours combo writes slice_colours["mag"] on a GPR-only site) to must-fix — violates "a site without mag saves exactly as before"
Ruling: raise Minor 3 (show_grid unguarded slot) to must-fix — violates the slot-guard constraint
Ruling: raise Minor 4 (plugin mag wiring never runs in a test) to must-fix — the delivered drawing path needs one plugin-level test
Task 6: minor (deferred): test_a_replaced_file_is_mapped_afresh asserts only object identity, not new values; empty-grid test calls refresh() by hand, so mag_changed-alone redraw is unpinned
Task 6: minor (deferred): repeated work — every grids_changed (even a GPR edit) re-composites and writes a GeoTIFF while visible; remove_grid on a mag grid draws twice; median computed twice per draw
Task 6: minor (deferred): status after close depends on timing (debounced refresh blanks it)
Task 6: minor (deferred, pre-existing code): SliceLayer.update_north_up swallows draw errors and logs "could not draw the slice layer" for the mag layer too
Task 6: ⚠️ walkthrough checks: QGIS saved window state at real start-up (P14 hidden); Mag panel splits the right dock area rather than tabbing with Processing/Slices
Checkpoint C1: author answered in chat 2026-11-13 — (1) "First traverse starts" as drawn, the list plus the picture: "Fine for now"; (2) walking pattern (2 sensors 1 m apart, 0.5 m, zigzag → 1&3 out, 2&4 back, 5&7 out…): "Yes, that is how I walk" (confirms P6); (3) no other changes. Lavish session ended by the agent.
Ruling: Task 5 builds the setup picture the author accepted in C1 (grid square with origin, chosen start corner, first 8 traverses as arrows coloured walked-out / walked-back, redrawn live), modelled on .lavish/m19-mag-import.html — costs one small painting widget if the author later drops it
Checkpoint C1: (3) author in chat: "its good" — no other changes. C1 passed.
Task 6: fix round 1 done 6785359 (4 items; RED/GREEN reported; 117 passed covering, pure 310/1 skipped); re-review dispatched (sonnet)
Task 6: fix round 1/5 (4 addressed, 0 open; commits cbe4075..6785359)
Task 6: minor (deferred): no test that the Colours combo re-enables on the first mag import; show_mag_panel docstring says only "an import calls this"
Task 6: complete (commits 60241ab..6785359, review clean after 1 fix round)
Task 5: dispatched (BASE 6785359, implementer sonnet; amended: C1 picture widget, imported → show_mag_panel + moved test, guide Step 10 + toolbar row, KNOWN_UNCONSUMED cleanup)
Task 5: implementer DONE_WITH_CONCERNS fbbaa63 (new dialog tests 23 passed; related QGIS files all passed; pure 310/1 skipped; core 1609/5 skipped; concerns: partial import if set_mag_file raises mid-loop; extra status 'Add a file to import.'; corner combo stores far_x+2*far_y; plugin fixture flushes deleted widgets); review dispatched (opus)
Task 5: review (opus) — spec ❌: 1 Important (a file already on another grid → partial import + remembered setup; refusal not atomic). Fix round 1 sent.
Ruling: add_files leaves out files already on a mag grid ("Already on the site, left out: {names}."); accept() pre-checks the batch before any write ("{name} is already on grid {id}; nothing was imported."); re-importing an imported file with a new setup is Plan B's Change setup… — costs two new copy lines the author has not seen (walkthrough)
Ruling: raise Minor 10 (unguarded lambda for New mag grid…; useless try around emit) to must-fix — slot-guard constraint
Ruling: accept()'s noqa comment brought to the "-- a slot …" form (constraint wording)
Ruling: keep the extra status "Add a file to import." — sensible for an empty list; on the author's walkthrough list — costs one copy line if the author wants Import disabled instead
Task 5: minor (deferred): arrows() hand-computes end points/axis mapping instead of pl.local(n, rpm)[[0, -1]] (numerically identical; P2 "by construction")
Task 5: minor (deferred): arrows overflow the picture for spacing > ~1.4 m; paintEvent swallows exceptions silently; invalid-setup message shown three times
Task 5: minor (deferred): no-fit prompt counts files by splitting on ": "; only the last unreadable file is named; a targeted full grid wins the default from the toolbar path
Task 5: minor (deferred): test gaps — unassigned row takes a grid added later; row whose grid is removed; same file added twice; dialog stays open after No in the no-fit test; second dialog not deleted in the setup test
Task 5: ⚠️ walkthrough/final review: root cause of two interpreter-exit crashes hidden by the fixture flushing deleted widgets; guide heading/intro wording now that Mag is listed
Task 5: fix round 1 done b285763 (add_files leaves out on-site files; batch pre-check; guarded _new_mag_grid; noqa wording; 3 new tests RED→GREEN; dialog file 26 passed); re-review dispatched (sonnet)
Task 5: fix round 1/5 (3 addressed, 0 open; commits fbbaa63..b285763)
Task 5: minor (deferred): pre-check compares resolved paths rather than session.mag_key (conservative); import still not atomic if set_mag_file raises for another reason mid-loop
Task 5: complete (commits 6785359..b285763, review clean after 1 fix round)
Final review: dispatched (opus) on review-8fed2a7..b285763.diff; full QGIS tier running on fbbaa63 (bux4xhzb7)
Final review (opus): With fixes — I1 GPR slice re-created under the mag layer (no stacking rule); I2 closed Mag panel leaves a stale/orphaned mag map after grid edits/removals/replacing imports; I3 Cell spin reaches 0.025 m (kriging 53 s per grid, GUI thread). Minors M1 half-cell offset (leave, same rule as GPR), M2 guide gaps, M3 README Not-built line (at merge), M4 stale comment in test_no_orphan_signals.py.
Ruling: I1 — the mag layer always sits at the bottom of the site group and the GPR slice layer is always placed above it, also when re-created — costs nothing if wrong (the author can still reorder by hand until the next redraw)
Ruling: I2 — while the Mag panel is hidden, a change that touches what the layer shows (a drawn grid moved/resized/removed, a drawn file replaced or removed) redraws the layer (clears it when nothing is left); GPR-only changes cost nothing — costs a redraw while hidden, which P14 tried to avoid, only on deliberate edits
Ruling: I3 — the Cell spin's minimum is the reading interval of the shown files (1 / readings_per_metre, the finest among them; 0.125 m for the author's setup; 0.125 when nothing is shown): finer cells only upsample, which spec §8 lists as a non-goal — costs the author a finer cell they might want; walkthrough checks
Ruling: fold into the fix wave from the deferred list — the exact equal_nan layout comparison (Task 3), a test that a mag change alone redraws (Task 6), naming every unreadable file (Task 5), OverflowError in the two tolerant setup excepts (Task 2); plus M2 guide gaps and M4 stale comment. M1 left (documented by this ledger); M3 README line done by the controller at merge.
Final fix wave: dispatched (BASE b285763, one implementer, sonnet)
Full QGIS tier on fbbaa63: 2383 passed, 0 skipped, 1 warning (same pre-existing warning as baseline 2309); the order-dependent grid-dialog failure did not occur in full-tier order
Final fix wave: DONE_WITH_CONCERNS 2482b79..32b477f (QGIS 5 files 280 passed; core+pure 1611/5 skipped; concerns: remembered cell 0.05 stays in session until next edit; mag_dock imports private _grid_key; mag layer bottom only by append order — later group additions sit below it); scoped re-review dispatched (sonnet)
Final fix wave: scoped re-review — all findings addressed (I1, I2, I3, folded minors a–e); no new Critical/Important. Concern verdicts: remembered 0.05 written back until next edit — harmless; private _grid_key import — cosmetic.
Final: parked — Plugin._add_exported_layer (plugin.py ~2613) appends GPR GeoTIFF exports at the bottom of the site group, under the opaque mag layer — Ruling: real, deferred to Plan B, whose mag Export GeoTIFF… goes through the same path; place exports above the mag layer there (one line, the SliceLayer anchor); on the walkthrough list meanwhile — costs a hidden GPR export on mag sites until Plan B (the user can drag it up)
Ruling: keep this plan's SDD workspace until Task 7's walkthrough ends, then retire the ledger into a committed decision record (as #159 did) before deleting it — costs nothing
Task 7: deployed to QGIS3 profile ns_geo_mag (cp -a ns_geo; dev_link → this worktree)
Full QGIS tier on 32b477f: 2396 passed, 0 failed, 0 skipped, 1 pre-existing warning (baseline 2309). CI on 32b477f: all jobs green except two macOS test jobs cancelled (not failed; likely the known intermittent CI hang, #166) — rerun requested.
Task 7: walkthrough Artifact published https://claude.ai/artifact/5QakUkLfsbvqD1LtCjTEMX (db collection "checks", 19 checks; functional pass: list of "checks" empty as expected). Roadmap: "Plan A built, awaiting its walkthrough" on main. Waiting for the author's results. Merging asks first.
Carry-forward → main merge (before Plan B Task 1): schema-number clash with main's #186 (VELOCITY_SOURCE_SCHEMA_VERSION = 3, same as MAG_SCHEMA_VERSION here); reported by the velocity-fits session 2026-11-13; resolution (MAG = 4, readable lists 4, writer picks highest feature, both-features test, two == 3 asserts → 4) written into Plan B's pre-flight. Trial merge conflicts: grid.py, project.py, plugin.py, grid_dialog.py, survey_dock.py, plugin_testing.py.
Main merged in 2026-11-20 at the author's request, before the walkthrough (db empty): 3d5456e (main 86f4016). Schema 5; Add data ▸ Magnetometer…; mag grids kept out of both Add data pages, Move to grid, Fit-to-tracks proposals and session.edit_lines. Local: core 1767 + pure 421 green, touched QGIS files green (order-dependent feature-list test failed once in the mixed run, passes alone — pre-existing), QGIS real_data 53 passed, ruff/mypy clean. Walkthrough page v2 republished with the new names. Plan B pre-flight updated (501b5f4).

Retired 2026-12-04 after #267 merged (cb2b4643). The record keeps the ledger, the shared context, and each task's brief and report. The review diffs and test logs were left out, since git holds the commits. The walkthrough results are folded into Plan B's plan (Pre-flight and Task 4). Plan B's own ledger was kept on the laptop it was built on, and is retired there. Follow-ups filed: #268 (G4, G5), #269 (GPR boundary split to check), #270 (order-dependent test).
