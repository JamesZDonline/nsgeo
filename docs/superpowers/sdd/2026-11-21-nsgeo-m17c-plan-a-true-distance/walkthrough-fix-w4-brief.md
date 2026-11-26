# M17c walkthrough fix W4: a gap is 0.5 m or more, squeezed stretches are marked, and a per-line Spacing switch

Branch `nsgeo-m17c`, worktree `.worktrees/nsgeo-m17c`. Head before this fix: `6fea203`.
Read `global-constraints.md` beside this brief for the project's rules, privacy, and the exact test,
lint and type commands (use them as written; `-p no:xonsh` matters). Real survey data is symlinked
into `packages/nsgeo-core/tests/data/local/` (`with-dzg/` works; `grid2/` holds broken links on
this machine, so its real-data tests fail or skip here, and that is the baseline, not a regression).

## Why

At the walkthrough (check W4, FILE__011), the author:

- agreed the bigger FILE__011 gap is real (the operator put a DZX mark at trace 652) but doubted
  the two small ones;
- could not find the "squeezed together" traces (traces drawn at a fraction of a usual step where
  the GPS barely moved while the wheel turned), so could not judge whether nsgeo had read a slip
  correctly or was hiding real data;
- asked for gap and slip handling to be something the user can turn off.

Measured on the real lines (metres along the line; step = distance between neighbouring traces;
usual step about 1.7 cm, so 6× is about 10 cm):

| Line | Run of gap steps | Total | Operator mark? |
|---|---|---|---|
| FILE__011 | steps 28–29 (15.2 cm each) | 0.30 m | no |
| FILE__011 | steps 651–653 | 0.91 m | yes (trace 652) |
| FILE__011 | step 675 | 0.20 m | no |
| FILE__016 | steps 354–362 (23.2 cm each) | 2.09 m | yes (354) |
| FILE__028 | step 841 | 1.54 m | yes (836, 841) |
| FILE__028 | steps 1267–1275 | 2.81 m | yes (1264) |
| FILE__028 | step 1359 | 0.14 m | no |

Squeezed runs (steps each under a quarter of the usual step, 10 traces or more): FILE__011 none;
FILE__016 traces 363–420 (57 traces in about 4 cm, right after its lift); FILE__028 traces 856–922
(66 in about 3 cm) and 1282–1354 (just after its second lift; may come out as two runs).

The author chose (2026-11-25): **a gap must add up to at least 0.5 m**; **a per-line Spacing switch
in Edit lines** (true distance / even); squeezed stretches are **marked on the profile**. Drawing
regions to drop is a separate issue (#241), not this fix.

Do the three parts in order, **one commit each** (message style as in `git log`, ending with the
`(#134)` tag and the `Co-Authored-By` line used on this branch).

## Part 1: the gap rule (core, `packages/nsgeo-core/src/nsgeo/geometry/spacing.py`)

1. New constant `MIN_GAP_M: float = 0.5`. A **gap** is now a run of consecutive steps, each longer
   than Gap over (`>`, as today; typed or automatic 6× usual), whose lengths add up to **at least**
   `MIN_GAP_M` (`>=`). A run that adds up to less is not a gap: its steps are ordinary steps (its
   traces are drawn stretched, halfway to each neighbour) and nothing in it is left out. This applies
   whether Gap over is typed or automatic.
2. `gap_steps` returns the steps that belong to such runs; `left_out` keeps its rule (gaps on both
   sides; never the first or last trace) on top of the new `gap_steps`. Everything that already goes
   through these two (`TraceAxis`, `resample_even`, the velocity-box tracer in `profile_dock.py`,
   migration's `_needs_resample`) then follows by construction. Check each of them: none may keep
   its own copy of the old rule. `_needs_resample` in `processing/migration.py` decides whether a
   line needs resampling; make sure a line whose only long steps are sub-0.5 m runs still migrates
   correctly (resampled is fine; check what it does today and say which you chose).
3. Update the module docstring's plain-words rule, and `GAP_TIP` in
   `packages/nsgeo-qgis/nsgeo_qgis/ui/edit_lines_dialog.py`, verbatim:
   "On a GPS line, a stretch of steps each longer than this, 0.5 m or more in all, is drawn as a gap,
   and traces with a gap on both sides (lifted over an obstacle) are left out of the profile. Empty
   means automatic: 6× the line's usual step."
4. Export `MIN_GAP_M` from `nsgeo.geometry` beside the other spacing names (and the README row, as
   Task 3 did for the others).
5. Tests (TDD: write each failing test first and see it fail):
   - `tests/test_spacing.py`: a run of long steps totalling 0.49 m is no gap and leaves nothing out;
     exactly 0.50 m is a gap; a single step of 0.6 m is a gap; two sub-0.5 m runs separated by
     ordinary steps stay two non-gaps even though together they exceed 0.5 m; typed Gap over obeys
     the same minimum; a falling distance gives the same result as its reverse.
   - `tests/test_spacing_real_files.py` (real data, skips when absent): FILE__011's only gap steps
     are 651–653 and its left-out traces are exactly 652 and 653 (not 29); FILE__028 step 1359 is not
     a gap, steps 841 and 1267–1275 are; FILE__016 unchanged (355–362 left out). The existing
     `with_gap == 19` count spans `GPS_LINES` and `GRID2_LINES` and cannot run here: split it so the
     `GPS_LINES` count (measure it under the new rule, here) is its own test, and leave the grid2 count
     in a separate test whose number you mark `# re-measure on the desktop` and record in your report
     as unverified. Never assert a coordinate.
   - Fix any existing test whose geometry relied on sub-0.5 m gaps (several synthetic ones likely use
     steps of a few cm). Prefer changing the synthetic geometry to make the gap 0.5 m or more over
     changing what the test asserts; name each one in your report.

## Part 2: squeezed stretches marked on the profile

1. Core, in `spacing.py`: `SQUEEZE_FACTOR: float = 0.25`, `SQUEEZE_MIN_TRACES: int = 10`, and
   `squeezed(distance) -> list[tuple[int, int]]`: each `(first, last)` trace (inclusive) of a run of
   consecutive steps each **shorter than** `SQUEEZE_FACTOR × usual step`, holding at least
   `SQUEEZE_MIN_TRACES` traces. Empty for a line with no usual step. Independent of Gap over. Export
   it like the others. Tests in `test_spacing.py` (boundaries at 9/10 traces and at exactly 0.25×) and
   a real-data test: FILE__011 has none; FILE__016 has one starting at trace 363 with at least 50
   traces; FILE__028 has one starting at 856.
2. `TraceAxis` (`packages/nsgeo-qgis/nsgeo_qgis/ui/trace_axis.py`) exposes the squeezed stretches,
   each with its walk-metre extent (`lo` of its first trace to `hi` of its last, from `drawn()`), its
   trace count and its length in metres.
3. The profile view (`ui/profile_view.py`) marks each squeezed stretch on a GPS line: a band along
   the **top edge** of the profile over the stretch's drawn extent, **at least 8 px wide** on screen
   (centred on the stretch when it is narrower, which at Fit width it always is), in a colour that
   reads in both themes and is distinct from the gap hatch, the slice band and the cursor. It follows
   zoom, pan and mirroring like everything else on the axis. Tape lines, cuts and even-spaced GPS
   lines (Part 3) never draw it (no `TraceAxis`, by construction).
4. The read-out: when the pointer is over a squeezed stretch's drawn columns or its marker band, the
   usual read-out gains ` · squeezed: {n} traces in {cm:.0f} cm` (e.g. ` · squeezed: 57 traces in 4
   cm`). Elsewhere the read-out is unchanged. Keep the existing gap read-out verbatim.
5. QGIS tests in `tests/qgis/test_plugin_profile_view.py` / `test_plugin_profile_true_distance.py`
   (follow the existing GPS helpers): the band is painted at the stretch (sample pixels at the top
   edge), is at least 8 px wide at Fit width, is absent on a tape line, and the read-out text over it;
   a real-data test that FILE__016 opens with one squeezed stretch next to its lift.

## Part 3: a per-line Spacing switch

1. `TrackPlacement` gains `even: bool = False` (core, `geometry/track.py`). Saved in the track dict as
   `"even": true` only when True (`project.py`, as `gap_m`); read with a default of False. Schema 4 is
   unreleased; no new schema number. Round-trip test in `tests/test_project.py`.
2. When `even` is True the line is drawn and processed **exactly as before M17c**, by construction:
   `ProfileDock._trace_axis_for` returns None (one column per trace; no gaps, no left-out traces, no
   squeezed band); `session.source_radargram` passes no `trace_x_m` (migration at the even `dx`); the
   velocity-box tracer leaves nothing out. Slices and the line's place on the map do not change.
3. `TrackEdit` (`line_edit.py`) gains `even: bool | None = None` (None: unchanged), applied in
   `placed` and compared in `changes`. Session `apply_edits` re-attaches GPS sources when `even`
   changes, as it does for `travel_shift` and `gap_m` (look at the condition near
   `session.py:992`, and `set_travel_shift`); slices need no re-prepare (placement on the map is
   unchanged), but check `slices_engine.placements_changed` and say what it does.
4. Edit lines (`ui/edit_lines_dialog.py`): a new column **Spacing**, right after **Gap over (m)**,
   with a drop-down **True distance** / **Even** on GPS rows; tape rows read `—` with `SPACING_TIP`
   as their tooltip and cannot be edited. Header tooltip `SPACING_TIP`, verbatim: "True distance draws
   each trace at its distance along the GPS track, with gaps where the cart was lifted. Even draws one
   column per trace, as before, so every trace can be seen." On an Even row the Gap over cell is
   greyed and not editable, keeping its value. A changed Spacing cell is marked as changed like the
   other columns. The bulk area gains a **Spacing** row under Gap over with buttons **True
   distance** and **Even**, GPS-only with `TAPE_SKIP`-style status (reuse `gps_only=True`; the
   message names Spacing, verbatim: "Left {n} tape line(s) alone: Spacing applies to GPS lines
   only.").
5. QGIS tests in `tests/qgis/test_plugin_edit_lines_gps.py` and the profile tests: switching a GPS
   line to Even gives it no trace axis and migration at `dx`; back to True distance restores both; the
   bulk buttons; tape rows untouched; save and reopen keeps Even.

## The guide

`docs/guide/getting-started.md` around lines 365–380 (Edit lines' Gap over): state the 0.5 m minimum,
the squeezed marker (what it means: the GPS barely moved while the wheel turned, so those traces are
drawn in a sliver; switch the line to Even to see them one per column), and the Spacing column and
its bulk row. Plain words, the guide's own style; no internal names.

## Report

Write `walkthrough-fix-w4-report.md` beside this brief: what you built per part, the commits, every
existing test you changed and why, test/lint/type results (core+pure; the QGIS files you touched;
the real-data tier for the files you touched), anything unverified (the grid2 count), and concerns.
Do not push. Do not touch any other worktree.
