# SDD ledger — plan: docs/superpowers/plans/2026-12-04-nsgeo-m19b-plan-a-mag-cleanup.md

Spec: docs/superpowers/specs/2026-11-12-nsgeo-magnetometer-design.md (reachable). Branch nsgeo-m19b, worktree .worktrees/nsgeo-m19b, from main 7cb7ab55; plan 3442b58f, Q1 change 930c4f32 (an ordinary reorderable stack, at the author's question). Execution: subagent-driven (author, 2026-12-04). Real data linked into packages/nsgeo-core/tests/data/local (symlinks, gitignored). Follow-up issue for later mag steps: #272.

## Pre-flight scan

| Rows | Produces → consumes | Finding |
|---|---|---|
| T1 → T2 | MagReadings, default_mag_stack, step_instrument, grouped_steps(instrument) → _repair_steps(instrument), session API, engine | consistent |
| T1 → T3 | grouped_steps("mag"), MAG_STEPS → page Add step menu | consistent |
| T2 → T3 | session mag-step API + mag_steps_changed → MagStepsPage; both edit session.py | sequential, consistent |
| T2 → T4 | MagEngine.grid_map(difference=) → MagDock.set_difference | T2 gives grid_map(difference=) but mosaic() takes no difference; T4 must draw one grid's difference. See R2 |
| T3 → T4 | MagStepsPage.difference_toggled(int), diff_button → plugin/MagDock | consistent; both use test_plugin_mag_steps_page.py |
| T1 vs GPR UI | registering mag steps makes them visible to every registry consumer | plugin consumers (processing_dock Add step, slices_plan Transform) both call grouped_steps(), which defaults to "gpr" after T1, so no interim leak. But QGIS/pure tests that sweep available_steps() may apply a mag step to a Radargram. See R1 |
| T1 self | Step 1 tests use Despike defaults that Step 5 sets | the synthetic tests must hold at the final defaults; implementer picks provisional defaults, tunes in Step 5, reruns Step 1 tests |
| T2 self | test_add_step_lists_no_mag_step passes as soon as T1 lands (grouped_steps default) | acceptable: it pins behaviour; not a RED test. File list omits test_plugin_processing_dock.py: covered by the test list |
| T3 self | page tests vs interfaces; open_line early-return branch named | consistent |
| T4 self | tests vs set_difference | consistent |

Ruling R1: Task 1 also restricts any QGIS or pure test that sweeps every registered step to GPR steps (test_plugin_processing_dock.py, test_plugin_param_form.py, pure/test_pure_slices_plan.py, and any other hit for available_steps or grouped_steps in tests), and runs them. — The global constraint holds at every commit, not only after T2. — Costs a few test edits in T1 if wrong.
Ruling R2: Task 4 may extend MagEngine.mosaic with an optional single-grid difference, or compose one map through nsgeo.mag.map.mosaic directly; its report records which. — The plan names grid_map(difference=) only. — Costs a small API reshuffle if wrong.

## Tasks
Task 1: dispatched implementer (sonnet), BASE 930c4f32
Task 1: implementer DONE_WITH_CONCERNS bea9e94f. Despike defaults: window 0.625 m, threshold 6, giving 2,1,1,1,0,2 replaced over ex1..ex6 (7 in all), with the peaks and the dipole spared. 0.375 m never gave 1..10.
Ruling R3: accept the dipole test at 4 m with threshold 1.5. At threshold 6 no window up to 6 m removes example5's dipole, because the dipole's flanks inflate the window MAD. Spec call 12, "widening the window is how the author suppresses iron", was Claude's assumption, and the real files contradict it. Iron needs a lower threshold or Clip (#272). Raise this at the walkthrough: ask whether Clip should join M19b. If wrong, Clip moves forward from #272.
Task 1 note: there is no recorded RED for the import failure, because steps.py was written first. The synthetic despike test did fail at the provisional threshold 4 before Step 5. Accepted.
Task 1: review dispatched (opus), package review-930c4f32..bea9e94f.diff; implementer agent a99772f852126dd87 (resume for fix rounds 1-3)
Task 1: review (opus): spec ❌ (StepStack.zero_ns unguarded); Important 2 (zero_ns crash on a mag stack; the dipole test hides that 4 m at threshold 1.5 replaces 1588/14400 = 11% of example5); quality Needs fixes.
Task 1: minor (deferred): Destripe note counts empty groups ("4 groups moved …; 1 left alone"), and says "1 groups"
Task 1: minor (deferred): at window w=3 a traverse-end reading can never be despiked (two-reading window); document it or reflect-pad
Task 1: minor (deferred): window_m has no maximum; a huge window means a slow nanmedian path. Cap it at the traverse length
Task 1: minor (deferred): the synthetic PEAK is W-shaped, not §3's single trough
Task 1: minor (deferred): the glitch test checks abs < 1, not equality with its window median
Task 1: minor (deferred): mag titles and labels are unpinned in test_step_titles
Task 1: minor (deferred): warnings.catch_warnings in _nanmedian is process-global, and steps run on worker threads; use a mask-based median
Task 1: minor (deferred): processing/__init__ docstring claims every built-in step registers there; mag steps register via nsgeo.mag
Task 1: fix round 1 dispatched (resume) -> 74cf2969; re-review dispatched (sonnet), package review-bea9e94f..74cf2969.diff
Task 1: fix round 1/5 (2 addressed, 0 open — zero_ns guard; dipole cost pinned at 1554 outside the dipole, strict xfail at the default threshold; commits bea9e94..74cf296)
Task 1: complete (commits 930c4f3..74cf296, review clean after 1 fix round)
Task 2: dispatched implementer (sonnet) adf9a8e43a64a7c73, BASE 74cf2969
Task 2: implementer DONE 1936be57
Task 2: review dispatched (opus), package review-74cf2969..1936be57.diff
Task 2: review (opus): spec ✅ (one gap: the line-stack case is untested), quality Approved, no Important.
Task 2: minor (deferred): test_a_step_of_the_other_instrument_is_left_out_with_a_note lacks mag_zero in a line's stack, and its [0]== check is weak
Task 2: minor (deferred): test_add_step_lists_no_mag_step duplicates test_plugin_processing_dock.py:83-89
Task 2: minor (deferred): mag_stack_for returns a shared mutable stack; an in-place mutation desyncs the session from the engine. Document it read-only, and Task 3 must change steps only through set_mag_* (carried into the Task 3 dispatch)
Task 2: minor (deferred): the live stack re-attaches only on a new file object, not when the file changes on disk
Task 2: minor (deferred): the engine re-runs the whole stack on each cache miss (a cell or finish change); add a processed-readings cache
Task 2: minor (deferred): MagDock._on_steps_changed redraws when the changed grid isn't drawn, and N times for apply_mag_steps_to; it also repeats _on_sources_changed's tail
Task 2: minor (deferred): stale docs: _drawn comment (mag_dock.py:107), _drawn_changed docstring, the mag_engine module docstring
Task 2: minor (deferred): mag_steps naming an unknown grid raises "is not a magnetometer grid"; word the unknown-grid case separately
Task 2: minor (deferred): type: ignore on stack.source = MagReadings in session and engine; widen StepStack.source's type
Task 2: minor (deferred): session.py at 2455 lines; the mag step API is a candidate for its own module later
Task 2: complete (commits 74cf296..1936be5, review clean)
Task 3: dispatching implementer (sonnet), BASE 1936be57
Task 3: implementer DONE_WITH_CONCERNS 98eb2d67. Concerns (observations): no tooltip on a greyed Apply when the grid has no file of its own; the whole page is disabled then (Review Focus 5), so no ruling needed. Each rebuild reruns the stack to read the notes, as specified. close_site and remove_grid reset current_mag_grid (extra, sensible). SHADOWED difference_toggled is {declared 2, connects 1}, and Task 4 must raise connects to 2. Shared helpers moved to ui/step_list.py. The RED was recorded by moving the module away, after implementing.
Task 3: review dispatched (opus), package review-1936be57..98eb2d67.diff; implementer a4c9388eca5517e31
Task 3: review (opus): spec ❌ (Review Focus 5: Add step and Presets stay on for a no-file grid, mag_steps_page.py:196-197; the test leaves them out). Correction to my earlier note: the page was NOT fully disabled. Important 1; quality Needs fixes.
Task 3: minor (deferred): a missing or unreadable .dat leaves a stale label and buttons (mag_stack_for reads the file in _rebuild before the label and buttons); build rows from mag_steps dicts instead
Task 3: minor (deferred): refusal formatting, ⛔ row marking, preset overwrite and move_selected are near-copies of processing_dock; add shared helpers in step_list.py
Task 3: minor (deferred): step_list.REFUSAL_TEXT is line-only wording in a module meant to be shared; rename it LINE_REFUSAL_TEXT or keep it in processing_dock
Task 3: minor (deferred): test asserts session.grid("G1") is gpr_before, which proves nothing; assert G1's line stacks are unchanged
Task 3: minor (deferred): the map redraw is pinned only for Add; no page test for the grid removed while shown, or the site closed on page 1
Task 3: minor (deferred): rows below the selection lose their notes while Difference is on (last = diff_row); check against Task 4
Task 3: minor (deferred): test reads private warnings._entries; comment typo "One persistent submenus"; a greyed Apply on a no-file grid has no tooltip
Task 3: fix round 1 dispatched (resume) -> 2c3721b9
Task 3: fix round 1/5 (1 addressed, 0 open — Add step and Presets gated on has_file, with asserts; commits 98eb2d6..2c3721b)
Task 3: complete (commits 1936be5..2c3721b, review clean after 1 fix round)
Task 4: dispatching implementer (sonnet), BASE 2c3721b9
Task 4: implementer af85f9fa085763217 running
Task 4: implementer DONE b67e054e (R2: MagEngine.mosaic gained difference; MagMosaic.zero_centred)
Task 4: review dispatched (opus), package review-2c3721b9..b67e054e.diff
Task 4: review (opus): spec ❌. Important 1: with own colours on, Difference is drawn in the user's style, not grey and centred on 0, and can save a difference-derived style as the user's mag colours (mag_dock.py:81-82). Quality: Needs fixes.
Ruling R4: "the step list changing under the selection" (plan T4 Step 3; my dispatch wording) means a change that makes the selected row a different step, i.e. add, remove or move on the current grid. A parameter edit or an on/off toggle on the current grid redraws the difference and keeps it on. A change to another grid (Apply to mag grids, other grids' edits) leaves it alone. — The implementer turned it off on every mag_steps_changed, which rules out tweak-and-watch (Difference's main use: see what Despike removes as the threshold changes), and GPR's ProfileDock follows its step. — Costs a small rework if the author wants it off on every change. Folded into fix round 1 with Important 1.
Task 4: minor (deferred): turning Difference off while the Mag panel is closed and was never drawn draws the panel's combo grid; clear the layer instead if nothing was drawn before
Task 4: minor (deferred): removing a grid's file while Difference is on drops it silently, and diff_button stays ticked but disabled
Task 4: minor (deferred): Export while Difference is on writes the panel's view, though the tooltip says "the map shown"; disable it, or say so on the status
Task 4: minor (deferred): tests: test 4 asserts the private _difference; the plugin untick test covers only mag_steps_changed; there is no own-colours, not-remembered or export-while-difference test; test 2's location check is a proxy
Task 4: fix round 1 -> 33dbc0a6 (pushed by controller after the implementer's network failure); concern: swapping two same-name steps is not seen as a move (page and map both stay on row i, so they agree; minor)
Task 4: fix round 1/5 (2 addressed, 0 open — own colours kept out of Difference; R4 edit/toggle keeps it on, add/remove/move ends it, other grids ignored; commits b67e054..33dbc0a)
Task 4: minor (deferred): swapping two same-name steps is not seen as a move (names-only compare, mag_dock.py:173); _difference_names is not reset on off (harmless)
Task 4: complete (commits 2c3721b..33dbc0a, review clean after 1 fix round)
Final review dispatched (opus), package review-7cb7ab55..33dbc0a6.diff; CI on 33dbc0a6 in progress (earlier runs cancelled by newer pushes)
Final review (opus): Ready to merge with fixes. No Critical. Important: Despike window unbounded (raised from a T1 minor). It triaged the deferred list into: fix before merge; file as issues; stay deferred; moot (the unknown-grid wording; the same-name swap).
Ruling R5: Export GeoTIFF… is turned off while Difference is on, with the tooltip "Turn Difference off to export the map." — the export writes the cleaned map, not the difference, and the tooltip promised "the map shown". — Costs a small change if the author wants a difference export.
Final fix wave: dispatching one fixer (sonnet) with final-fix-brief.md, base 33dbc0a6.
Follow-ups to file after the walkthrough (as one combined M19b issue, plus a comment on #272): catch_warnings is process-global (for M19c off-thread); the live stack goes stale when the .dat changes on disk; a stale label for a missing .dat mid-session; engine perf (re-running the stack per cache miss, N redraws for Apply); a refusal blanks the mosaic (comment on #272); the near-copied processing_dock helpers and REFUSAL_TEXT wording; type: ignore on stack.source; session.py size. Walkthrough items: R3/Clip, Q8 range vs per-group offsets, notes below the selection lost under Difference.
Final fix wave: DONE a90bbaf8
Final fix wave re-review (sonnet): all 8 addressed, no new Critical/Important breakage (commits 33dbc0a..a90bbaf). Out-of-scope minors: a fixed 10 m max even on a short traverse (harmless); the export button state is set in _set_map only (tested on the toggle path).
CI: 33dbc0a6 run cancelled by the a90bbaf8 push (plugin-qgis 3.44 had passed; 4.2 was cancelled). Waiting on run 47296875656 for a90bbaf8.
Deploy: pgrep showed only QGIS --profile ns_geo (pid 91803). Profile ns_geo_m19b copied from ns_geo, with nsgeo_qgis linked to this worktree.
CI a90bbaf8: every job green except test (macos-26, 3.9): test_despike_window_is_capped_at_the_traverse's wall-clock bound (<1 s; took 1.13 s). A quick fix (haiku) replaces it with a deterministic check of the window used. QGIS 3.44 and 4.2 green.
CI 86d2a758 (run 47300257937): all green. Walkthrough go given.

2026-12-08: ledger retired here from the desktop so the session on the other machine has it (briefs, reports and the final fix; the review diffs are left out, since git regenerates them). The walkthrough was done on the other machine (4501dc1a, fix e3564b70); its results are not recorded in this ledger.
