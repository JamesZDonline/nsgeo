# Walk fixes for Trim traces (PR #261), from the author's walkthrough of 2026-12-02

Branch `nsgeo-m17c-trim-traces`, worktree `.worktrees/nsgeo-m17c-trim-traces`. Read
`global-constraints.md` beside this file first: test commands, privacy (no real coordinates or site
names anywhere), git rules (add files by name, never `.venv-tools`, never bare `git stash`), commit
style (`(#241)` at the end, `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, commit with
`git -c user.name=JamesZDonline -c user.email=jameszim.dau@gmail.com`). Do NOT push. Do not
dispatch subagents. Test first (RED, then GREEN) for every behaviour change. Never run the whole
QGIS tier; run the files you touch plus the trim-related QGIS files.

The spec is `docs/superpowers/specs/2026-12-01-nsgeo-trim-traces-design.md`; the user guide section is
"Trimming traces" in `docs/guide/getting-started.md`.

## F1. A spin is at least as long as the shortest carry

Evidence from the walk (traces):
- The author marked **Keep** on every suggestion of 11 to 19 traces: survey 1 FILE__011 31–41, 013,
  014, 017 4–20, 019 (×2), 020 (×3), and tape FILE__008 39–49.
- Every real spin was 67 to 80 traces: FILE__016 355–421, FILE__017 1325–1423, FILE__028 842–921.

Rule: a suggestion (content repeats from `nsgeo.suggest.find_repeats`, AND GPS squeezes) must span at
least `ceil(MIN_GAP_M * traces_per_metre)` traces, which is 30 at 60 traces/m. The reasoning: a spin
fills a carry, and nsgeo only calls a carry a gap at `MIN_GAP_M` (0.5 m) or more. Keep
`REPEAT_MIN_TRACES` (10) as the floor for a line with no usable traces per metre. Put the rule in
core (`nsgeo/suggest.py`, reuse `MIN_GAP_M` from `nsgeo.geometry.spacing`; don't copy the number)
and have the plugin's `SuggestionService` (`nsgeo_qgis/suggestions.py`) pass what it needs. Update
the module docstrings and the real-data tests: FILE__011 31–41 and tape FILE__008 39–49 are no longer
suggested; FILE__016 355–421, FILE__028 842–921 and FILE__028's squeeze (about 1282–1353) still are.
The suggestion cache key must change if its inputs change.

## F2. The strip doesn't resize the profile

Today, turning Trim traces on shows the strip (`nsgeo_qgis/ui/trim_strip.py`) in the Profile
panel's layout, so the profile view shrinks and its scale jumps. The author: "it would be better for
the bottom dialog to cover part of the [profile] than to make it change dimensions." Make the strip
float over the bottom of the profile view (a child of the view's area, anchored bottom, full width,
its own background so rows stay readable), so toggling Trim traces never changes the view's size or
its scale. The axis read-outs and scrollbars must stay usable. Pin it with a test: the view's size
and transform are unchanged when Trim traces turns on and off.

## F3. Carries stay marked while Trim traces is on

With Trim traces on, the profile is one column per trace, so the carry gaps (drawn empty with Trim
traces off) vanish, and the author can't tell which traces sit inside a carry (e.g. FILE__028 traces
1271–1272 sit between the carry ending at about 25.6 m and the next long step). While Trim traces is
on, draw a thin vertical marker at each carry, on the column boundary between trace i and i+1 for
each gap step i (the same gap steps the true-distance drawing uses: `nsgeo.geometry.gap_steps` on the
line's distance, or whatever the profile already computes for its hatching; reuse it). Use the
gap hatch colour so it reads as "the gap is here"; full record height; thin (1–2 px) so it never
hides a trace. Only lines whose True-distance drawing has gaps get markers (tape lines, Even lines,
cuts: none). The read-out on a marker isn't needed. Test it.

## F4. Wording

- The **Keep** button becomes **Not filler**, and a kept row reads **Not filler · Spin filler**
  (today "Kept · Spin filler"). Tooltips to match: Trim "Trim these traces: leave them out of
  everything"; Not filler "These traces are real data: keep them and stop suggesting them". Code and
  saved-file names (`kept`, `keep`) stay as they are.
- The guide: on the map, trimmed stretches are drawn **grey, in short dashes over the line**, not just
  "dashed" (the survey lines already have their own long dash). Update every "Keep" in the guide's
  trim section to "Not filler", and describe F1's minimum length and F3's markers in a sentence each.
- The spec: add a short "Changed at the walkthrough (2026-12-02)" note listing F1–F4.

## Report

Write your full report to `walk-fixes-report.md` beside this file: what changed per item, files,
commits, the test commands you ran and their exact pass counts, and anything you were unsure of.
Return only: status, commit list, a one-line test summary, concerns.
