# Trim traces: cutting spin filler out of a line, and drawing a GPS carry where it happened

Status: designed with the user in chat and on a Lavish mockup page, 2026-12-01. Branch
`nsgeo-m17c-trim-traces`, worktree `.worktrees/nsgeo-m17c-trim-traces`, from origin/main 1a65bcb6.
Builds on **M17c Plan A** (true-distance GPS profiles, PR #260), which must be merged first.

Issues: #241 (drop a stretch of a profile), #134 (GPS lines). Proposed name: **M17c Plan C**, because it
reworks Plan A's gaps (§6). M17c's Plan B, shared rulers and Measure for GPS lines, is still to come and
is independent of this.

Paths below are under `packages/nsgeo-qgis/nsgeo_qgis/` (written `qgis/`) or
`packages/nsgeo-core/src/nsgeo/` (written `core/`).

**Changed at the walkthrough (2026-12-02).** The sections below still read as designed; these win:

- **F1. A spin is at least as long as the shortest carry.** Every suggestion, a repeat or a GPS
  squeeze, spans at least `ceil(MIN_GAP_M × traces_per_metre)` traces (30 at 60 traces/m), judged on
  its final edges; never fewer than `REPEAT_MIN_TRACES`, which is also the whole rule on a line with
  no usable traces per metre (`core/suggest.py`, `min_spin_traces`). The author kept every 11–19
  trace suggestion; every real spin was 67–80 traces.
- **F2. The strip floats over the profile.** It covers the bottom of the image instead of taking room
  in the panel's layout, so turning Trim traces on or off never changes the view's size or scale.
- **F3. Carries stay gaps while trimming** (changes D5). A GPS line on True distance is drawn on a
  "wheel with carries" axis: trace i sits at i / traces_per_metre plus the length of every carry
  before it, where a carry is a gap step of its true-distance drawing (`gap_steps`) at its
  true-distance length. Spin stretches spread out one trace per wheel step, and each carry is the
  same hatched gap as at true distance. Tape, Even and cut drawings, a line with no usable traces
  per metre, and one whose true-distance axis cannot be built stay one column per trace. (A first
  build drew thin lines at the carries instead; the author found them hard to see and unclear.)
- **F4. Wording.** The **Keep** button is **Not filler**, and a kept row reads **Not filler · Spin
  filler**. Tooltips: Trim "Trim these traces: leave them out of everything"; Not filler "These
  traces are real data: keep them and stop suggesting them". Code and saved-file names (`kept`,
  `keep`) are unchanged.

## 1. Why

The radar records by the wheel. FILE__016's header gives 60 traces per metre. When a crew meets an obstacle, they:

1. **carry** the cart past it with the wheel off the ground, so nothing is recorded;
2. then **spin** the wheel in place for about the carried distance, so the wheel's distance is right for
   the rest of the line.

The GPR has no way to insert dummy data, which the magnetometer can, so this is the workaround. The spin
traces are filler: the same patch of ground recorded over and over. Today nsgeo shows them as real data.

- **On a tape line** the wheel places traces, so the spin traces are laid over the ground the cart was
  carried across. They look like ground, as flat, unchanging bands.
- **On a GPS line** nsgeo spreads the traces between two GPS fixes evenly by trace number
  (`TrackPlacement.positions`, `np.interp`). Call the fix before the carry A and the first fix after it
  B. Whatever was recorded between A and B is stretched across the carry: walked traces and the first
  spin traces. The spin traces after B pile up at the landing spot.
- Plan A's automatic rules do something about the second case, but they are a best guess:
  - Gap over leaves out traces with a long step on both sides.
  - The red band marks squeezed stretches.
  - In both, the GPS fixes, which come only every 14–25 traces, set the edges.
  - Left-out traces are still binned into the slices, so the filler reaches every slice and export.

The user wants (their words): fake data not displayed as real; to judge it **line by line on the profile**,
with nsgeo suggesting where; and nothing extra on screen when they're not trimming.

Measured on the real survey (§7.1), the spin traces are easy to find by content: consecutive traces
barely change. Operator marks (DZX) usually bracket them:

| Line | Traces that repeat | Operator marks | Plan A said |
|---|---|---|---|
| FILE__016 | 355–421, unbroken but for one step at 398 | 354, 421 | 355–362 left out; 363–420 squeezed |
| FILE__028, first carry | 842–921 (the mark at 841 starts it: the start snaps to the mark plus one) | 836, 841 | gap at step 841; squeezed from 856 |
| FILE__028, second carry | patchy, 1283–1352 (the wheel may have crept) | 1264, 1360 | gap steps 1267–1275; squeezed 1282–1354 |
| FILE__011 | 31–41 (a pause near the start; skip rows = first break + 10); none after the gap at its mark 652 | 652 | left out 652–653 |

So on FILE__016, the traces Plan A left out (355–362) are spin traces, not walked ones.

## 2. Decisions taken with the user (2026-12-01)

| # | Question | Decision |
|---|---|---|
| D1 | Review suggestions line by line, or step through the whole site? | **Line by line.** A badge in the Survey panel counts each line's undecided suggestions, so a line isn't missed. |
| D2 | Where does the tool go? | **A checkable "Trim traces" button in the Profile panel's own bar**, after **1:1**. Not on the nsgeo toolbar. |
| D3 | When do suggestions show? | **Only while Trim traces is on.** With it off, the profile, map and Survey panel show nothing about suggestions, and there is no separate switch. Trimmed traces always show as hatch. |
| D4 | Where do trimmed traces go? | **Out of everything**: profile, slices, sections (cuts), 3-D view, ParaView export, surfaces, migration. The user's words: "so we don't have fake data displayed as real". |
| D5 | Drawing while trimming | **While Trim traces is on, a GPS line is drawn one column per trace**, whatever its Spacing, so spin traces can be seen and their edges dragged. Turning it off restores the line's Spacing. **Only the drawing changes** (my call): processing, including migration, stays as the line's Spacing says, so the processed picture the user is judging doesn't change when they toggle. The axis is separated from processing for this; Plan A's `even` flag changes both. |
| D6 | Where suggestions come from | **Traces that repeat.** This works on tape lines too, which have no GPS. Operator marks and GPS squeezes help place the edges. |
| D7 | A pick on trimmed traces | **Kept, greyed, and left out of surfaces, the ParaView picks and the 3-D view**, so Undo brings it back as it was. |
| D8 | A GPS carry with Trim traces off | **Drawn empty by itself, with nothing left out automatically** (§6). Where the GPS moved much further between two fixes than the wheel turned, the traces are placed by the wheel from the fix before. The rest of the distance is a gap. Only trimming removes data. |
| D9 | What trimming means | **Cutting the repeating spin traces**, on both kinds of line. The user's rule for a tape line: "look for the places where the data is repeating continually and cut them out". |
| D10 | How it is built | **Approach A: one gate** (§5). Every consumer gets a line's traces through one core function that leaves trimmed traces out. Trace numbers never change. |
| D11 | Field practice (the user's, not software) | **Wait about 15 s before and after a carry**, so there is a GPS fix at each end with little or no data between. Spin traces then all come after the landing fix. |

## 3. Goals, non-goals, anti-goals

**Goals**
- A user can open a line, turn on Trim traces, see nsgeo's suggested spin stretches, adjust their edges
  to the trace, and trim or keep each one. They can also mark a stretch of their own by dragging.
- Trimmed traces leave every product. Trace numbers stay as recorded everywhere the user sees them.
- A GPS carry is drawn empty where it happened, without the user doing anything.
- Undo puts trimmed traces back, and the DZT file is never changed.

**Non-goals**
- A site-wide review pass ("next suggestion" across lines). D1 chose line by line.
- Trimming automatically. Suggestions never take effect until the user clicks Trim.
- Trimming time (Time cutoff does that) or channels.
- Dummy data for GPR, as the magnetometer has. That's a field-practice question.

**Anti-goals**: a build that technically works but fails the user.
- Any product shows a trimmed trace's values. This includes processing steps that average across
  traces, such as background removal, the time-zero first break, destagger and migration.
- Trace numbers shift after a trim, so picks, marks or saved velocity fits point at the wrong trace.
- Suggestion clutter on screen while the user isn't trimming.

## 4. What the user sees

The mockup was reviewed with the user in Lavish:
`docs/superpowers/specs/2026-12-01-nsgeo-trim-traces-mockup.html` (open it in a browser). Its GPS/tape toggle and four steps are the
reference for this section.

### 4.1 Trim traces off (normal use)
- **The profile** looks as it does after Plan A, with two changes.
  - A GPS carry is drawn per §6.
  - Trimmed traces are drawn as the profile's no-data hatch. The read-out over them says
    `(trimmed: traces a–b)` (en dash; 0-based trace numbers as the read-out already prints them).
    On a GPS line at true distance, spin traces sat at one spot, so trimming them usually removes a
    sliver and the carry gap shows as before.
- **Removed:** Plan A's red squeezed band and its ` · squeezed:` read-out. They were suggestions, and
  D3 keeps suggestions out of normal use. The gap read-out `(gap)` stays. Plan A's
  `(gap; traces a–b left out)` goes, because nothing is left out (§6).
- **The map**: every line is drawn dashed over its trimmed stretches, not only the open one (my call:
  C7; changed in the build so a site's trims can be seen at a glance).
- **The Survey panel**: unchanged.

### 4.2 Trim traces on
- **The button** is checked. It is enabled whenever a line (not a cut) is open.
- **Other modes** (my call): Trim traces, Pick and Velocity are exclusive. Turning one on turns the others off, so drags never clash. While Trim is on, a plain drag marks a stretch instead of setting the selection. The Time zero and Time cutoff lines still drag when their step is selected, because they are grabbed on the line itself. The trim strip takes the velocity strip's place, and the two are never shown together.
- **The profile** shows a GPS line one column per trace (D5). Tape lines are already drawn this way.
- **Suggestions** are drawn as dashed orange outlines over the profile, the full record height, each
  with a chip at the top: `spin? a–b`. Clicking one selects it. A selected outline is solid, with drag
  handles on both edges that snap to whole traces.
- **Your own stretch**: dragging across the profile where there is no outline **trims those traces at
  once** (my call: it's already your decision), listed in the strip as `Trimmed · Yours`, with Undo.
- **The strip** sits under the profile, where the velocity strip goes. It is titled "Traces to trim on
  this line" and has one row per stretch:
  - a swatch: dashed orange for suggested, hatch for trimmed, white for kept;
  - its state and kind: `Suggested · Spin filler`, `Yours`, `Trimmed · …`, `Kept · …`;
  - its trace range;
  - a short reason, e.g. `62 near-identical traces at the landing; operator marks at 354 and 421`;
  - buttons **Trim** and **Keep** for an undecided row, or **Undo** for a decided one.
  - The header counts undecided rows (`2 to check`, or `all decided`).
  - Selecting a row selects its outline and scrolls the profile to it.
  - The foot says: "Drag across the profile to mark traces of your own. Drag an outline's edge to
    move it; it snaps to whole traces."
- **Kept** means the user looked and said no. The suggestion isn't offered again (C4).
- **The Survey panel** shows a badge on every line with undecided suggestions, counting them. A line
  with trims and nothing undecided shows `n trimmed` in grey.
- **The map** circles each suggestion on the open line.
- **The read-out** adds ` · suggested: spin filler` over a suggestion's traces.

### 4.3 Wording
In the UI the verb is **trim** and the stretches are **trimmed**. In this document, "trim" means a
user-confirmed trimmed range and "suggestion" means one nsgeo proposed.

## 5. The gate (approach A)

### 5.1 The model (core)
- **Saved with the line.** `Line` gains `trims: tuple[Trim, ...]` and `kept: tuple[Trim, ...]`
  (rejected suggestions). Each `Trim` is its own row and is never merged with another, so Undo removes
  exactly one, and the strip can show each row's kind and reason after a reopen:
  - `first`, `last`: inclusive, 0-based, original trace numbers;
  - `kind`: `spin` (from a suggestion) or `yours` (dragged by hand);
  - `reason`: the suggestion's reason text, empty for `yours`.
- **No overlaps.** Trims never overlap one another. An edge drag stops at a neighbouring trim, and a
  new drag over an existing trim extends nothing: the overlap is clipped off the new row. A drag
  across an existing trim leaves two pieces, one either side, and each becomes its own row. Kept rows
  may overlap anything.
- **Saved in the site file** on the line, beside its placement, and written only when non-empty.
  Schema 4 (GPS lines) is unreleased per the README, so there is no new schema number. If a release
  happens first, or schema 5 (M19) lands first, the builder adds the fields to whichever schema is
  current, unreleased (C1).
- **One function, `Line.kept_index() -> np.ndarray[int]`**: the original trace numbers not trimmed,
  in order. Everything below derives from it.
- **Undecided suggestions are not saved.** They are recomputed (§7.2). Only decisions are saved.

### 5.2 One gate, two shapes
The inventory (§10) shows two kinds of consumer:

1. **Data products** take values across traces: processing stacks, slices and everything built from
   the cube, ParaView, surfaces, migration, time zero, destagger, the hyperbola tracer.
   - They get the line **compacted**: only kept traces, their values, their positions or distances, and
     a `trace_index` array of original numbers.
   - Processing runs on the compacted record. Background removal's mean trace, the first break and
     migration's resampling therefore never see a trimmed trace.
2. **Index-keyed views** address traces by original number: the profile's columns, the cursor and
   selection, picks, operator marks, the map line's vertices, saved velocity fits.
   - They keep original numbering.
   - They map compacted results back through `trace_index`. Trimmed columns are hatch: no values exist
     to draw.

The gate is the compacted form. In core:
- `Line.load()` stays the raw read.
- A new `Line.load_kept()` returns the compacted record, or equivalently `Radargram` gains
  `trace_index`.
- `Line.trace_coords_kept()` / `distance_along_kept()` return the matching positions.

In the plugin, `session.source_radargram` builds from the gate, so every stack source is compacted, and
`Radargram.trace_index` travels with it. The builder chooses the exact API (C2). The invariant is fixed:
**no code outside the gate calls `Line.load()` or `read_samples` to feed a product**, and a test enforces
it (§9).

### 5.3 Routing every consumer (from the inventory)
- **`source_radargram`** (`qgis/session.py:121`): build from the gate. This covers the profile, preview,
  difference view, gain strip, Add-step probe and step inputs, and through `SliceEngine._start_task`
  every slice, section, export, ParaView and surface product.
- **Slices** (`qgis/slices_engine.py:899` and `:957–980`): data and coordinates are read separately, on
  different threads. Both must come from the gate for the same `trims`, so the counts match in
  `PreparedLine`. A line's trims become part of the placement fingerprint
  (`_placements`/`_without_label`), so a trim edit re-prepares that line's grid.
- **Picks into ParaView and surfaces** (`qgis/paraview_export.py:223 place_picks`): index
  `PreparedLine.coords` through `trace_index`, not by the raw pick trace. A pick on a trimmed trace is
  left out (D7).
- **Bypasses to route through the gate:**
  - `session.line_zero(load=True)` (`qgis/session.py:1304`);
  - `paraview_export._zero_of` (`:522–534`);
  - `destagger_job.run` (`qgis/destagger_job.py:72`) and `destagger/measure.py:211`;
  - `profile_dock._trace_box` (`:1576–1602`), which drops Plan A's `left_out` itself. It becomes the
    gate's `trace_index`.
- **Index-keyed code that assumes `len == line.n_traces`:**
  - `profile_dock._render` (`:2324`) and `ProfileView.set_axes`;
  - session clamps (`set_trace`, `set_selection`, `set_preview`, `add_pick`);
  - the map line layer and `map_link` (vertex index = trace index);
  - `refill_marks`, `refill_rtk_gaps`, `_clamped`, `_pick_distance`;
  - velocity fits (`StoredFit.points`, `apex_trace`).

  These keep full-length positions in original numbering. Only the radargram they draw is compacted and
  expanded by `trace_index`. The profile's axis already supports zero-width columns, via Plan A's
  `TraceAxis`. Trimmed columns get the same treatment, drawn as hatch, on GPS **and** tape lines.
- **Cuts:** sections sample the cube, so they follow by construction.
- **Migration**: runs on kept traces. A trimmed stretch is a gap in `resample_even` (zeros inside),
  exactly as Plan A treats a gap.

## 6. A GPS carry, drawn by itself (replaces Plan A's left-out traces)

- **The rule.** In a GPS line's anchor window (consecutive anchors at traces i < j, with no RTK
  bridge between them), compare:
  - the GPS distance between the two anchors;
  - the wheel's distance for the traces between them: `(j − i) / traces_per_metre`.

  When the GPS distance exceeds the wheel distance by at least `MIN_GAP_M` (0.5 m, Plan A's minimum)
  **and** is at least twice the wheel distance, the window is a **carry** (my call). The ratio keeps a
  long window from turning a few percent of wheel slip into a fake gap.
  - **Excluded:** RTK bridges (`TrackPlacement.bridges()`), which are drawn as today, and lines with no
    wheel (`traces_per_metre <= 0`, e.g. time-triggered formats from M21), which are left as today.
  - **Not found:** when fixes are so sparse that a whole spin falls inside the carry's window, the
    excess cancels. Those traces stay spread as today, and trimming the repeats is still the remedy.
    The user's new field practice (D11) avoids this. Its traces are placed by the wheel from anchor i, along the segment toward
  j. The remainder up to j is empty.
- **Where it applies.** In `TrackPlacement.positions`, so the map line, slices, picks and the profile
  all get the same positions.
- **The gap is then one long step.** Plan A's `gap_steps` draws it as a gap. No trace has gaps on both
  sides, so `left_out` is empty and goes.
- **Shrinks.** `gap_steps`'s automatic factor and the typed **Gap over** remain only for drawing
  ordinary long steps (wheel slips). I'd remove the Gap over column and `gap_m` too, since a carry no
  longer needs a threshold (C3).
- **Spacing** (True distance / Even) stays as it is.

## 7. Suggestions

### 7.1 Finding repeats (core, pure numpy)
- **The measure.** Over the raw record, with the mean trace removed and the rows above the direct wave
  dropped, compute each step's change:
  `‖xᵢ₊₁ − xᵢ‖ / ‖xᵢ‖`.
  A step is **quiet** when its change is under `REPEAT_FACTOR × the line's median change`.
- **The stretches.** A suggestion is a run of at least `REPEAT_MIN_TRACES` quiet steps. Runs separated
  by up to `REPEAT_BRIDGE` loud steps merge.
- **Edges and reasons.**
  - An edge within `MARK_SNAP` traces of an operator mark snaps to it, using `nsgeo.io.read_dzx` marks.
  - Plan A's `squeezed()` stretches that overlap a suggestion merge into it. On their own they are a
    suggestion too, with the reason "squeezed by the GPS".
- **The starting values** were measured (scratch script; the builder re-measures and pins them in
  real-data tests):
  - `REPEAT_FACTOR = 0.35`, `REPEAT_MIN_TRACES = 10`, `REPEAT_BRIDGE = 2`, `MARK_SNAP = 3`.
  - With those, FILE__016 gives 355–421, FILE__028 gives 842–921 (the operator mark at 841 starts it: the start snaps to the mark plus one), and FILE__011 gives 31–41 (the rows skipped are the first break + 10, which fixes the end at 41, not 42).
  - FILE__028's second spin (1283–1352) is patchy, and a looser bridge may be needed. Report what it
    gives, and leave the user's drag to fix it.
- **Independent of processing.** It works from the raw record, so suggestions don't change with
  presets or steps.

### 7.2 When it runs
- **When.** Suggestions are computed when Trim traces turns on: for the open line at once, and for the
  other lines of the open line's grid (or site) in the background, so the Survey badges fill in.
- **Cache.** Results are cached per file path, size and mtime, for the session (C5).
- **Kept.** A kept range hides any suggestion it covers by more than half (C4).

## 8. Approaches considered

- **A. One gate (chosen, D10).** Every consumer reads a line through one core function that leaves out
  trimmed traces.
  - For: nothing can leak, and new features inherit it.
  - Against: about 25 call sites to route (§5.3), and code that assumed `len == n_traces` must map
    through `trace_index`.
- **B. Flag and skip.** Keep every trace and pass a mask that each consumer honours.
  - For: index-stable, and less churn.
  - Against: every consumer must remember. One that forgets shows fake data as real, which is the
    anti-goal. Today's left-out traces already leak into slices this way.
- **C. Extend Plan A's left-out traces.** Hand trims would join `left_out`.
  - Against: `left_out` reaches only the profile, migration and the tracer, and not tape lines. It
    would need most of A's work anyway.

## 9. Testing and the walkthrough

- **Core.**
  - `TraceRange` merging.
  - `kept_index`.
  - Compacted load and positions agree in length and `trace_index`.
  - The carry rule: a synthetic track with a 2 m carry and 8 traces between anchors places them by
    the wheel and leaves one long step. FILE__016 and FILE__028 carries, real data; indices and
    counts only, never a coordinate.
  - The repeat finder: synthetic repeats with boundaries at 9/10 traces and at the bridge. Real-data
    ranges from §7.1.
  - Save and reopen keeps trims and kept ranges.
- **The gate invariant.** A test greps the plugin and core (outside the gate module) for `Line.load(`,
  `.load()` on a line, `read_samples(` and bare `Radargram.from_profile(` feeding products, and fails
  on any new caller. The allowed list is the gate itself and the loader that feeds it.
- **The anti-goal, tested directly.** On a real line, fill the trimmed traces with a sentinel value in
  a test double of the raw read. Assert the sentinel appears in no product: profile image, slices
  cube, a section, ParaView volume, picks/surfaces, migration output, first-break time zero, destagger
  bins.
- **QGIS.**
  - Trim traces checks and unchecks; a GPS line goes one column per trace and back.
  - Outlines and the strip appear only while it is on. Trim, Keep and Undo work. Edge drag snaps.
    Drag-to-mark works.
  - Badges appear and count.
  - Read-out strings, verbatim.
  - Picks on trimmed traces are greyed and left out of the ParaView picks.
  - A trim edit re-prepares slices.
  - Plan A's squeezed band is gone.
  - Run only the touched files plus their `-m real_data` tier, never the whole QGIS tier.
- **Walkthrough** (the author, on survey 1):
  - FILE__016: a carry drawn empty, then 355–421 suggested, adjusted and trimmed. Check a slice
    across it before and after.
  - FILE__028: both carries.
  - FILE__011: the gap at 652 needs no trim, and the 31–41 pause is suggested.
  - A tape line: the builder looks for one with repeats in the ten tape lines. If none has any, it
    builds a synthetic case for tests and the walkthrough says so.
  - Picks on a trimmed stretch.
  - Undo.

## 10. Inventory used for §5.3

Made 2026-12-01 on the M17c Plan A branch at a2561ea. Line numbers will drift after merge, so the
builder re-checks them. The summary:

- **Choke points:**
  - `session.source_radargram` (most data);
  - `Line.load` / `Line.distance_along` / `Line.trace_coords` (raw reads);
  - `SliceEngine.prepared_lines()` (everything from the cube).
- **Bypasses:**
  - `line_zero(load=True)`, `paraview_export._zero_of`, `destagger_job.run`, `destagger/measure.py`;
  - the map layer's `distance_along`/`end_runs` calls;
  - `slices_engine.set_source`'s separate coordinate read;
  - `profile_dock._trace_box`'s own left-out subsetting.
- **Index assumptions:** the map line layer and `map_link`, marks, picks, session clamps,
  `profile_dock._render`'s length check, `ProfileView.set_axes`, velocity fits.

## 11. My calls, for the user to check

- **C1.** Trims and kept rows are saved in the current unreleased schema, with no bump.
- **C9.** The carry rule needs a 0.5 m excess *and* GPS ≥ 2× wheel, and skips RTK bridges and wheel-less lines (§6).
- **C10.** Trim, Pick and Velocity are exclusive. A drag with Trim on trims at once, as `Yours`. One-column-per-trace is drawing only (D5, §4.2).
- **C2.** The exact gate API (`load_kept` vs `Radargram.trace_index`) is the builder's choice. The
  invariant and its test are fixed.
- **C3.** Remove Plan A's **Gap over** column and `gap_m` (read and ignored if present), and its
  `left_out` read-out. The automatic gap factor stays for drawing wheel slips.
- **C4.** Kept suggestions are remembered per line, so they aren't suggested again. "Undo" on a kept
  row brings the suggestion back.
- **C5.** Suggestions are computed only while Trim traces is on, cached per file for the session, and
  never saved to the site file.
- **C6.** Plan A's red squeezed band is removed (D3). Squeezes feed suggestions instead.
- **C7.** The map line is drawn dashed over trimmed stretches, and the open line's suggestions are
  circled while Trim traces is on. These are the easiest to drop if the map gets busy.
- **C8.** Name: M17c Plan C, ahead of or after Plan B as the user prefers. They don't touch the same
  code much: Plan B is rulers and Measure.

## 12. Order with other unmerged work

- **M21** (MALÅ and SEG-Y) replaces `nsgeo.io.dzt.read_samples` and `DztHeader` with `nsgeo.io.formats`
  and `RadarHeader` in `model/survey.py`.
- **M19** (magnetometer) adds schema 5.

Both are on unmerged branches. The gate wraps whichever read path is on main when this is planned, and
its grep test names that path. The repeat finder works on any radar format. Snapping to operator marks
only applies where a DZX sidecar exists. The carry rule only applies where there is a wheel.

## 13. Left to the builder
- The exact Qt widgets for the strip and outlines, following the velocity strip and Plan A's
  overlays.
- Keyboard shortcuts, if any.
- How background suggestion jobs share the existing loader or job runner.
- The constants in §7.1, measured on the real files.
- Undo granularity, per row as specified. Whether nsgeo's site-level undo, if any, should also cover
  trims.
