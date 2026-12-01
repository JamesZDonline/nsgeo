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
