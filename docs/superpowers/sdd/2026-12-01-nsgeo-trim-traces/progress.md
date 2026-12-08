# SDD ledger — plan: docs/superpowers/plans/2026-12-01-nsgeo-trim-traces.md

Spec: docs/superpowers/specs/2026-12-01-nsgeo-trim-traces-design.md (approved by the user 2026-12-01).
Branch `nsgeo-m17c-trim-traces`, worktree `.worktrees/nsgeo-m17c-trim-traces`.
Plan A (PR #260, still open) is merged in at 0c8c9a49. The docs commit is e4ec1224.
Execution is subagent-driven, chosen by the user 2026-12-01: sonnet implementers, opus reviewers.
Review packages live in `.superpowers/sdd/2026-12-01-nsgeo-trim-traces/` (git-ignored).
Briefs, reports and this ledger live here.

## Pre-flight scan

| Tasks | Shared file / interface | Found |
|---|---|---|
| 1 → 2, 3, 5, 7 | `Trim`, `Line.trims/kept`, `Line.kept_index()` | consistent |
| 2 → 3 | `kept_radargram(line, profile, …)` must be called with a loaded profile, but Task 3's invariant test bans `.load(` outside `gate.py`/`survey.py`/`io`/`loader.py`. The slices worker, `line_zero`, `_zero_of` and `destagger_job` would all have to call `line.load()` themselves. | **conflict → R1** |
| 2 ↔ 3 | `session.source_radargram` keeps the M17c `trace_x_m`/`gap_m` rules in the plugin, while the gate in core needs them for callers without a profile | **folded into R1** |
| 3 → 4 | Task 3 routes `source_radargram` with `gap_m`; Task 4 removes `gap_m`. `_trace_box` drops `left_out` in Task 3, before Task 4 deletes `left_out`. | order consistent |
| 3 ↔ 5 | `Radargram.expanded` (2) is used by 5; `profile_dock._render` is touched by both (3 only `_trace_box`) | consistent |
| 4 → 6 | `spacing.squeezed` is kept by 4 and consumed by 6 | consistent |
| 4 → 7 | `TrackEdit.gap_m` is removed by 4; 7's test uses a travel-shift edit only | consistent |
| 5 ↔ 8 | 5 hatches at drawn width; 8 removes the `TraceAxis` while Trim is on (drawing only) | consistent |
| 7 → 8, 9 | `Session.trim/keep/undo_*`, `SuggestionService`, `trims_changed`, `ready` | consistent |
| 8 → 9 | `trim_mode_changed(bool)` | consistent |
| 10 | "walkthrough checks per the SDD convention": walkthrough pages are claude.ai artifacts the controller publishes | **R2** |

Per task, the text agrees with itself:
- **1, 2, 4, 6, 7, 9:** yes.
- **3:** the invariant's allowed list vs the routing steps; see R1.
- **5:** "render.py or wherever `RadargramImage` lives". The implementer finds it, which is fine.
- **8:** yes.
- **10:** see R2.

## Rulings

- **R1** (pre-flight): Task 2's gate also loads.
  - It adds `line_record(line: Line, profile: Profile | None = None, channel: int = 0) -> Radargram`
    to `nsgeo/model/gate.py`. When `profile` is None it loads `line.load()[channel]`.
  - It applies the M17c rules, moved here from `session.source_radargram`:
    - a GPS line that is not `even` gets `trace_x_m = line.distance_along()` and
      `gap_m = placement.gap_m`;
    - a line with trims and no `trace_x_m` gets the wheel distance;
    - then it compacts.
  - `kept_radargram` stays as the plan names it: `line_record` calls it.
  - `session.source_radargram(line, profile)` becomes a one-line wrapper around
    `line_record(line, profile)`, so every existing caller keeps working.
  - In Task 3, the slices worker, `line_zero`, `_zero_of` and `destagger_job` call
    `line_record(line, channel=…)` instead of `line.load()`. The invariant's allowed list stays as
    planned.
  - Why: the plan's invariant and its routing steps can't both hold without the gate owning the load.
    Moving the M17c rules into core keeps them in one place. Cost if wrong: one helper's signature;
    trivial to adjust.
- **R2** (pre-flight): Task 10 writes the walkthrough checks as `walkthrough-checks.md` in this
  folder. The controller publishes the walkthrough page itself after the final review. Why: pages
  are published with the Artifact tool, which implementers don't have. Cost: none.

## Tasks
- Task 1: dispatched (sonnet), BASE 7ae472cd
- Task 1: implemented ca134ab1 (sonnet). Review: spec ❌ / Needs fixes. 1 Important: `mostly_covered` double-counts overlapping kept rows, and the docstrings wrongly say kept rows never overlap.
- Task 1: minor (deferred): `_load_trims` accepts overlapping trims from a hand-edited file (could fold the loaded rows through `add_trim`)
- Task 1: minor (deferred): `Trim.from_dict` coerces silently (2.7→2, True→1); other loaders reject bools
- Task 1: minor (deferred): the load note reads "1 trims row(s)"
- Task 1: minor (deferred): the clip-on-load test only checks that some note contains "trim"
- Task 1: minor (deferred): `trace_coords_kept` has no test
- Task 1: fix round 1/5 (1 addressed, 0 open — mostly_covered counts the union; commits ca134ab1..7a883769)
- Task 1: minor (deferred): `mostly_covered` raises on `last < first` (old code returned a bool); no valid caller passes that
- Task 1: complete (commits 7ae472cd..7a883769, review clean)
- Task 2: dispatched (sonnet), BASE 7a883769
- Task 2: implemented c04059b1 (sonnet), DONE_WITH_CONCERNS. The plugin boundary test bans `nsgeo.model.gate` imports, so the gate is exported from `nsgeo.model`, and **Task 3 imports `line_record` from `nsgeo.model`**. README rows were added for Trim/TRIM_KINDS too. `trace_x_m` stays None when `dx_m` is None.
- Task 2: review Approved. Spec ✅.
- Task 2: minor (deferred): `kept_radargram` runs `from_profile` twice on a trimmed line (gate.py:31,33); build once and `replace(trace_x_m=…)`
- Task 2: minor (deferred): `Radargram.compact` silently accepts a bool mask (base.py:228)
- Task 2: minor (deferred): `expanded` forces float64 (base.py:240)
- Task 2: minor (deferred): the channel test doesn't use a 2-channel file (test_gate.py:131)
- Task 2: minor (deferred): `profile: Any` where R1 says `Profile | None` (gate.py:21,40)
- Task 2: note for the final review: run the full core+pure suite once (the last full run predates the re-export/README fix)
- Task 2: complete (commits 7a883769..c04059b1, review clean)
- Task 3: dispatched (sonnet), BASE c04059b1. Carried: import `line_record` from `nsgeo.model`; the slices worker pairs a compacted record with full-length coords until this task fixes it.
- Task 3: implemented 63961030 (sonnet), DONE_WITH_CONCERNS.
  - `cut_record(profile)` was added to the gate for the cut fallback.
  - The left-out velocity-box test was deleted, so **Task 4 should not look for it**.
  - Spies and read-counters in existing tests were edited.
  - A trimmed line's profile shows the compacted record until Task 5.
  - The zero memo, the Edit lines envelope cache and the slices fingerprint include trims.
  - Core+pure was not re-run in full after the last fixes.
- Task 3: review Needs fixes, spec ❌. There are 4 Important:
  - (1) 3-D picks: `pick_depths` ignores trims.
  - (2) The invariant misses `line_for_key(k).load()` and other `.load()` shapes. This is partly plan-mandated.
  - (3) No test of the tracer's trim mapping in `_trace_box`.
  - (4) Surfaces don't go stale on a trim (`surfaces.py:413` hash).
- Task 3: Ruling (I2, plan-mandated): flag every zero-argument `.load()` outside the allowed list. The brief's narrow receiver rule is weaker than the constraint "a test enforces it", and the spec binds. Cost if wrong: one test's strictness.
- Task 3: Ruling (I4, the plan is silent): fix it in Task 3. A trim changes a product's inputs like a move does; append trims to the surface source hash only when present. Cost: none for untrimmed lines.
- Task 3: carry to Task 5: `_trace_box` assumes `_shown_radargram` is COMPACTED, so Task 5 must keep it compacted and expand only for the image.
- Task 3: minor (deferred): a trimmed pick is reported as WHY_NO_DEPTH in surfaces (surfaces.py:680); "their traces are trimmed" would be truer
- Task 3: minor (deferred): `test_gate` migration-gap test doesn't prove `gap_after` is passed (asserts shape only)
- Task 3: minor (deferred): the line_zero test asserts only "closer", not `<= dt`
- Task 3: minor (deferred): no direct `_measure_axis` test with `trace_index`
- Task 3: minor (deferred): `MigrateFk`'s fallback (growth >4×, or `trace_x_m` None) migrates the compacted record as contiguous: wrong geometry across a cut, no leak
- Task 3: minor (deferred): the fingerprint includes `Trim.kind`, so a relabel re-prepares needlessly (slices_engine.py:1274)
- Task 3: minor (deferred): `PreparedLine` takes `trace_index` from the source, not `result` (slices_engine.py:983)
- Task 2 note: its review missed the `counting_from_profile(**kwargs)` test failure, which Task 3 fixed
- Task 3: fix round 1/5 (4 addressed, 0 open; commits 63961030..7889b171)
- Task 3: minor (deferred): `pick_depths`' `_kept_numbers` calls `kept_index()` once per pick row (no per-key cache)
- Task 3: complete (commits c04059b1..7889b171, review clean)
- Task 4: dispatched (sonnet), BASE 7889b171. Carried: Task 3 already deleted the left-out velocity-box test and dropped `left_out` from `_trace_box`.
- Task 4: implemented 53439942 + report 4c4522f7/982c2106 (sonnet).
  - FILE__016: one carry, 354–363.
  - FILE__028: 4 windows, including (842, 856), the spin traces spread after the first carry.
  - Grid2 lines with a gap went from 3 to 7 (walkthrough check).
  - QGIS absence tests were written after the removal, not seen red.
- Task 4: review Needs fixes. Spec compliant. 1 Important: `resample_even` still drops a trace with gap steps on both sides, which `TraceAxis` now draws. On FILE__028 trace 1270, migration zeroes a drawn trace.
- Task 4: minor (deferred): stale "left-out" wording (view_transform.py:364, spacing.py:151,179)
- Task 4: minor (deferred): no off-axis or backwards carry test
- Task 4: minor (deferred): `carry_windows` signature is loose (`Sequence[float]` cast to int; `bridged` length unchecked)
- Task 4: minor (deferred): no comment on the zero-length and same-point window guards
- Task 4: minor (deferred): `_place_carries` calls `bridges()` on every `positions()` call
- Task 4: minor (deferred): the QGIS absence tests were never seen red
- Task 4: fix round 1/5 (1 addressed, 0 open; commits 982c2106..0ffb225a)
- Task 4: minor (deferred): `drawn = np.arange` in `resample_even` is now a dead variable
- Task 4: complete (commits 7889b171..0ffb225a, review clean)
- Task 5: dispatched (sonnet), BASE 0ffb225a. Carried: keep `_shown_radargram` COMPACTED, since `_trace_box` relies on it; expand only for the image.
- Task 5: implemented f5738b13 (sonnet).
  - **Carry to Task 7 and 8:** nothing re-renders the profile on a trim change; call `dock._render()` after re-attaching.
  - Core `refit` and `fit_at_zero` gained `left_out`.
  - Unsaved working velocity points are not greyed.
- Task 5: review Needs fixes. There are 2 Important:
  - (1) The view's trims are set only on `_render`'s success path. On an all-trimmed line a click picks; cuts and loading lines get stale hatch.
  - (2) Trimmed saved-fit points still reach the dialog and Apply (`fit_at_zero` callers).
- Task 5: Ruling: the reviewer's Minor 2 is raised to the loop. A Velocity-mode click or box on a trimmed column adds a working point that reaches a fit, so it breaks "no trimmed value reaches any product". Cost: small.
- Task 5: Ruling: on Minor 1 (saved-fit dots now drawn on every line), "lines without trims behave exactly as before" binds. Draw a saved fit's clicked point only when it is on a trimmed trace, in grey; otherwise draw nothing new. The brief's "the fit's other points still draw" is read as the curve still draws. Cost: if the user wants all fit points shown, that's a later choice.
- Task 5: minor (deferred): the read-out test uses `endswith`, not exact
- Task 5: minor (deferred): the display-gain test passed at RED (the gate already drops the sentinel)
- Task 5: minor (deferred): no core tests for `refit`/`fit_at_zero` `left_out`
- Task 5: minor (deferred): `_show_all_trimmed` leaves a stale `self.image` (headroom push)
- Task 5: minor (deferred): `_trimmed_spans` binds `lo`/`hi` conditionally (readability)
- Task 5: minor (deferred): the duplicate `_retrim`/`_retrim_with` test helpers
- Task 5: fix round 1/5 (4 addressed, 0 open; commits f5738b13..a393644a). The box path on a trimmed column is covered by Task 3's `test_a_velocity_box_on_a_trimmed_line_traces_kept_columns_by_original_number` (kept columns only, and a box inside a trim raises).
- Task 5: minor (deferred): `fits_at_line_zero` calls `trimmed_traces()` inside the per-fit loop
- Task 5: complete (commits 0ffb225a..a393644a, review clean)
- Task 6: dispatched (sonnet), BASE a393644a
- Task 6: implemented d5105ac4 (sonnet), DONE_WITH_CONCERNS.
  - FILE__016: 355–421 (marks 354/421).
  - FILE__028: 842–921. Its second spin is found only as the GPS squeeze, 1282–1353.
  - FILE__011: 31–41, not 31–42. Skip rows below break+10 add a false run on FILE__028.
  - Snapping: the start snaps to mark+1, the end to the mark.
- Task 6: review Needs fixes. 1 Important: a snapped edge can lie outside the line (a mark beyond `n_traces`).
- Task 6: Ruling: accept FILE__011 31–41 (break+10 skip). The spec's 31–42 came from a fixed skip of 40, which adds a false run on FILE__028. Cost: one trace on a pause. Update the spec §1 table in the final docs.
- Task 6: Ruling: accept the asymmetric snap. A mark just before a run means the spin starts after it (start = mark+1); a mark at the end is the last spin trace (end = mark). This matches FILE__016's marks 354/421 bracketing 355–421. Cost: on FILE__028 trace 842 is included; the user can drag it.
- Task 6: minor (deferred): a squeeze touching (not overlapping) a repeat isn't merged (suggest.py:260)
- Task 6: minor (deferred): overlap is checked before snapping, so results can share a trace (`add_trim` clips anyway)
- Task 6: minor (deferred): squeeze-only suggestions never snap to marks
- Task 6: minor (deferred): a merged suggestion's "near-identical" count includes squeeze traces
- Task 6: minor (deferred): `_quiet_runs` duplicates the run loop in `spacing.squeezed`
- Task 6: minor (deferred): no tests for a flat record with n≥2 or a squeeze touching a repeat
- Task 6: fix round 1/5 (1 addressed, 0 open; commits ce68bc7f..37bcadee)
- Task 6: complete (commits a393644a..37bcadee, review clean)
- Task 7: dispatched (sonnet), BASE 37bcadee. Carried: Task 5's note that nothing re-renders the profile on a trim change.
- Task 7: implemented a814d73d (sonnet). It wrote the implementation before the tests (no RED).
  - The raw-record accessor `raw_record(line, channel=0)` is in the gate.
  - It reuses `refine.Refiner` with its own instance.
  - **Carry to Task 8:** remove `trims_changed`/`ready` from KNOWN_UNCONSUMED in `test_no_orphan_signals.py` once connected; call `SuggestionService.close()` on site close; `_render()` on `trims_changed`.
  - The cache ignores placement (travel shift won't refresh GPS squeeze suggestions).
- Task 7: review Needs fixes. 6 Important:
  - I-1: a trimmed suggestion reappears after an edge drag (the filter needs all traces trimmed).
  - I-2: no-op edits dirty the site, because `Line` equality is identity; `undo_trim`'s IndexError claim is false.
  - I-3: each `request()` restarts the Refiner and the open line queues last.
  - I-4: the Review Focus 2 test is vacuous, and there's no test that a trim re-attaches `stack.source`.
  - I-5: one bad file stalls the batch at "not computed".
  - I-6 (plan-mandated): the cache key ignores placement, so squeezes go stale.
- Task 7: Ruling (I-6): the cache key adds `repr(line.placement)` for `TrackPlacement` lines. Squeezes depend on placement; tape lines keep the file-only key. Cost: one recompute after a GPS placement edit.
- Task 7: minor (deferred): `keep` appends without sorting or dedup (index drift after reopen)
- Task 7: minor (deferred): undo by index; the docstrings should say "index into the current tuple"
- Task 7: minor (deferred): trims aren't checked against `n_traces` in the session
- Task 7: minor (deferred): background measuring evicts the shared profile cache (16 entries); `raw_record` could bypass the cache
- Task 7: minor (deferred): `close()` blocks until the running `find_repeats` finishes
- Task 7: minor (deferred): a removed line can still get `ready` (Task 8 must tolerate it)
- Task 7: minor (deferred): `ready` is emitted synchronously inside `request` for cached lines (re-entrancy)
- Task 7: minor (deferred): `raw_record` is public; the invariant could restrict callers to suggestions.py
- Task 7: minor (deferred): `SuggestionService.__init__`'s `session` is untyped
- Task 7: fix round 1/5 (6 addressed, 0 open; commits a814d73d..a6ac8b8b)
- Task 7: minor (deferred): `request` skips a key that is running even when its signature changed mid-job (GPS placement edit); compare the signature, not the key
- Task 7: minor (deferred): duplicate `ready` emit for a cached key still in `_order`
- Task 7: minor (deferred): the I-6 test has no tape-line half; the I-3 ordering bound tolerates one job ahead
- Task 7: complete (commits 37bcadee..a6ac8b8b, review clean)
- Task 8: dispatched (opus: broad UI judgement), BASE after this ledger commit
- Task 8: implemented 78feb628 and report 1f3d14bf (opus), DONE_WITH_CONCERNS.
  - **For the user:** the Profile bar's minimum width rose from 900 to 960 px; the test bound was edited.
  - A suggestion dragged to ≤ half and then trimmed is offered again.
  - No copy shows while suggestions are being computed.
  - It exposes `trim_mode_changed` and `ProfileDock.suggestion_service` for Task 9.
- Task 8: review Needs fixes. Spec compliant. 1 Important: the Profile bar width bound was loosened from 900 to 960 with 2 px of slack; CI fonts run about 6% wider.
- Task 8: Ruling (width): keep the user's 900 px minimum from the M7 walkthrough. Restore `<= 900` in a font-independent form and make room in the bar (Fit button minimum, colormap combo or slider width) without removing a control or changing copy. Report what gave way. Why: an existing user requirement outranks this task's convenience, and the loose bound will fail on CI. Cost: one control a little narrower; the user hears about it at the end.
- Task 8: Ruling (narrowed suggestion reoffered, reviewer Minor 1, raised): a suggestion that overlaps any `spin`-kind trim is decided and hidden; only spin trims come from suggestions. Why: a workflow trap on the main path. Cost: a separate suggestion partly overlapping a spin trim is also hidden (rare).
- Task 8: minor (deferred): `TRIM_TIP` tooltip copy isn't in the copy list
- Task 8: minor (deferred): an edge drag stops at kept and suggested rows too (spec: at trims)
- Task 8: minor (deferred): the chip text, solid selected outline and 8 px handles aren't asserted; `_orange_pixels` samples every 25 px
- Task 8: minor (deferred): no Time zero drag test while trimming
- Task 8: minor (deferred): a closed `SuggestionService` isn't `deleteLater`'d
- Task 8: minor (deferred): no count copy while measuring (user to judge)
- Task 8: minor (deferred): dragged edges are dropped before `session.trim` succeeds
- Task 8: minor (deferred): `request([key])` is called on every refresh for an unreadable file
- Task 8: fix round 1/5 (2 addressed, 0 open; commits 1f3d14bf..5a8d43b6). Under squeeze the colormap combo goes 170→125, the Fit button shrinks to its current label, and the gain slider goes 120→64. The minimum is 797 px opened.
- Task 8: minor (deferred): at +6% font with Fit height picked the bar is 890 px (10 px of slack)
- Task 8: minor (deferred): the Fit button's policy changed from Fixed to Preferred; "identical with room" is pinned only by the 1361 px test
- Task 8: complete (commits 9e546ce9..5a8d43b6, review clean)
- Task 9: dispatched (sonnet), BASE after this ledger commit
- Task 9: implemented c0ad41f6 (sonnet). Review Approved, spec compliant.
- Task 9: minor (deferred): the overlays restore as empty memory layers from a saved QGIS project and won't be caught by #78's fix. Tag them (`nsgeo/overlay`) and add a flags test like scene3d's.
- Task 9: minor (deferred): `_drop_overlays()` runs before `_commit_pending_edits()` in `detach` (layers.py:569-571)
- Task 9: minor (deferred): the map refills more often than needed (ignores the `suggestions_ready` key; rebuilds every line's trims on any change)
- Task 9: minor (deferred): the circle layer is removed and re-added whenever it empties (legend churn, project-modified flag, may land at root)
- Task 9: minor (deferred): `SiteLayers` duck-types into the profile dock; `follow_trim` isn't idempotent
- Task 9: minor (deferred): the URI has `crs=` with an empty authority ID (scene3d omits it)
- Task 9: minor (deferred): test gaps (own trim with nothing suggested; n>1 trimmed; Keep; a line imported while Trim is on; `Line.end_runs` has no core test)
- Task 9: minor (deferred): the redundant `is_cut_key` filter; could use `keys_on_grid`
- Task 9: minor (deferred): the dashes sit close to the rtk_gaps style; eye check at the walkthrough. The overlay is drawn over the line's own dash.
- Task 9: note for the user: trims are dashed on every line on the map, not only the open one; the circle is a solid midpoint ring, not dashed
- Task 9: complete (commits c729e8f2..c0ad41f6, review clean)
- Task 10: dispatched (sonnet), BASE c0ad41f6. Carried: update the spec §1/§7.1 tables to 31–41 per the Task 6 ruling; walkthrough-checks.md per R2.
- Task 10: implemented 25223bd1 (sonnet). Review Approved with 1 Important: the spec still says FILE__028 843–921 (§1, §7.1), while the code and T11 say 842.
- Task 10: minor (deferred): README "built here and awaiting its walkthrough" is branch-relative and reads oddly after "Planning…"
- Task 10: minor (deferred): T24 names no grid2 lines
- Task 10: minor (deferred): the guide's "trimming rebuilds that line's grid", the T30 0.4.0 refusal and T26's narrower controls are unverified in the code
- Task 10: minor (deferred): T1 "(gap)" vs code "{m} m along (gap)"
- Task 10: fix round 1/5 (1 addressed; commits 25223bd1..3664d3cb). The controller checked the 2-line spec diff directly instead of dispatching a re-review subagent: both 843 occurrences now read 842 with the note.
- Task 10: complete (commits c0ad41f6..3664d3cb, review clean)
- All tasks complete. Final whole-branch review next (base 0c8c9a49, the Plan A merge).

## Final review (opus, 0c8c9a49..6d8515d0): With fixes
- Controller runs at 6d8515d0:
  - core+pure: 2354 passed, 11 skipped, 3 xfailed; ruff/format/mypy clean;
  - the 14 touched QGIS test files: 770 passed, and 19 passed in their real_data tier.
- The review found:
  - C1: a trim edit never re-prepares the slices. `trims_changed` reaches no `SliceEngine`, surface or slices-dock listener, so the cube, exports, ParaView and placed picks keep trimmed values. Confirmed by a scratch test.
  - I1: the Add step dialog raises on a trimmed line (its probe keeps a full-length `trace_index`).
  - I2: `_show_all_trimmed` keeps a stale `self.image`, so a display change redraws the untrimmed picture and feeds the gain strip.
  - M1: a suggestion's Trim keeps only the longer clipped piece.
  - M2: an applied velocity doesn't follow a later trim.
  - M3: the guide says only the open line is dashed on the map.
  - M4: no grey "n trimmed" badge on lines whose suggestions aren't computed.
  - M5: long lines over-hatch.
- Ruling: the single fix wave takes C1, I1, I2, M1, M3 and M4, plus the deferred Task 8 minor "an edge drag stops at kept and suggested rows" (a spec deviation). M2 and M5 and the other deferred minors become follow-up issues. Why: C1/I1/I2 break the anti-goal or core use; M1/M3/M4/edge-drag are small and on the main path. Cost: one larger fix diff.
- Fix wave: commits 6d8515d0..dca2e386 (opus). C1, I1, I2, M1, M3, M4 and E1 fixed.
  - QGIS: 1487 passed / 2 skipped over 21 files; real_data 34 passed.
  - core+pure: 2357 passed. ruff and mypy are clean.
- Fix-wave re-review (opus): all addressed, no new Critical/Important breakage.
- Parked — opening a line whose every trace is already trimmed may show "This line's steps can't run" instead of "Every trace on this line is trimmed" (profile_dock `_show_line` ~1153, `_on_line_loaded` ~1354 call `_show_steps_refused` when image is None). Ruling: real and pre-existing in shape, found by reading, not reproduced. There is no second fix wave; it goes to the user as a fix before the walkthrough. Cost: a misleading message on a rare state.
- Parked — the spec text: §4.1 still says only the open line is dashed (code and guide: every line); §5.1 doesn't mention that a drag across a trim splits into two rows. Ruling: the spec is updated at the user's review of these calls. Cost: none to behaviour.
- Parked — each trim re-prepares the whole grid with a synchronous cancel-and-wait; quick successive trims may stutter. Ruling: measure at the walkthrough; a debounce is a follow-up. Cost: responsiveness only.
- Branch complete at dca2e386.

## Walkthrough, 2026-12-02 (PR #261)

- #260 merged 697234c6; main merged into the branch (tree unchanged); parked all-trimmed message fixed (13cc0e85).
- Walk: 25 pass, T3 fail (page error), T30 skipped, T12/T15/T24 notes. Results in the walk page's db.
- Walk fixes F1–F4 (brief walk-fixes-brief.md, report walk-fixes-report.md): 461a6adf..9dca5cb4; wording 0ff23e27; review fix round 1 8b299658; round 2 c9ca5a75. Review clean after round 2 (one minor, fixed).
- Ruling: strip capped at half the image, rows scroll — the reviewer's design call; a short panel must keep handles reachable. Cost: a long list scrolls sooner.
- Ruling: time zero with fewer than ~5 kept traces left as is (author: "not even sure it needs handling"); the step already names why.
- Filed #262 (velocity fits and migration measure with the wheel; author chose option B, separate branch after #261) and #263 (Not a carry).
- Round 2 walk: R1, R3, R4 pass; R2 (thin carry lines) rejected — the author wanted the gaps kept in the Trim traces view. F3 redo e2c1010c: wheel layout with carries as true-length gaps. Review fix round 21bf7710: trace window kept across a toggle, held windows in true metres (guard for Plan B: GPS lines have no ruler today, reviewer withdrew the Important), exact gap flags, show_traces keeps metres. Review clean.
- Parked: show_traces calls ViewTransform._walk_window (cosmetic). The ruler tests patch _ruler_for; rerun against real GPS rulers when Plan B lands.
- Author on R3: leave the 30-trace minimum while they try it on other data.

## Walkthrough round 3 (2026-12-02)

- R5 (carries as gaps with Trim traces on) passed; the author: "this is much better ... I think it passes its walk".
- CI on 84856f0c: plugin-qgis failed both images on `test_the_strip_is_at_most_half_the_image_and_its_rows_scroll` and `test_a_capped_list_still_shows_the_selected_row`. Cause: the tests assumed 4 rows overflow a 360 px view; the CI container's smaller fonts let them fit (reproduced locally with `QT_FONT_DPI=48`). Fixed by sizing the view from the strip's own height, one row short. Controller fix, test-only.
- Also once on 3.44 only: `test_plugin_site_scope.py::test_a_real_site_export_touches_no_live_engine_or_session_off_the_gui_thread` timed out preparing grid C (60 s) in a slow run; passes 6/6 locally in ~6 s. Ruling: CI flake — watch the next run — if it recurs, investigate the engine's trims path.
- README: Plan C marked walked ([#261]).
