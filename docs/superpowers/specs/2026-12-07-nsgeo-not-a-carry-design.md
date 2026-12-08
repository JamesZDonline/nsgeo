# Not a carry: rejecting a carry the GPS invented (#263)

Approved by the author on 2026-12-07 ("the design for this looks right"). A small change, the last
follow-up of M17c (#134). It builds on Trim traces (Plan C, `2026-12-01-nsgeo-trim-traces-design.md`
§6, the carry rule), the wheel as the ruler (Plan D, `2026-12-02-nsgeo-wheel-ruler-design.md`) and
shared rulers (Plan B, `2026-12-03-nsgeo-gps-shared-rulers-design.md`).

## Why

A GPS carry is an anchor window (two consecutive RTK-fixed fixes at traces i < j, no RTK bridge
between them) where the GPS moved at least 0.5 m more than the wheel turned and at least twice as
far (`spacing.carry_windows`). Its traces are placed by the wheel from fix i, and the rest of the
window is one long step that every drawing shows as a gap.

On the second survey, single GPS steps of about 0.5 m and 0.7 m make such gaps where the data shows
no break. A real carry on the first survey, confirmed by an operator mark, is also 0.7 m. No
threshold separates them, so the author decides each one. The author: "if it puts a gap in where one
shouldn't be it really changes data quite a bit, on the other hand, if it doesn't put one in where
one should be then the data is wrong." Since Plan D a carry also stops a fit or a tracer box crossing
it and splits migration, and since Plan B destagger's Measure treats it as a break, so a false one
costs more than a hatched stretch.

## Goals

- While Trim traces is on, every carry of the working GPS line is a row in the trim strip, with the
  GPS and wheel distances, so the author can judge it against the profile.
- **Not a carry** on a row rejects that carry. **Undo** on a rejected row puts it back.
- A rejected carry is gone everywhere at once: the map line, slices, picks, the profile at true
  distance and while trimming, the grid's ruler (Plan B), fits, the tracer and migration (Plan D)
  and Measure.
- The choice is saved with the line.

## Non-goals

- Marking a carry the rule missed (my call, agreed with the design). The trim spec's remedy for a
  missed carry, trimming the spin, stays.
- Changing the carry rule or its thresholds.
- Rejecting a gap that is not a carry window: a long step from a bridge or a wheel slip stays as the
  gap rule draws it, and gets no row.

## Behaviour

- **What rejecting does.** The window's traces are placed evenly between its two fixes, by trace
  number, as M17a placed every window (`np.interp` in `TrackPlacement.positions`), instead of by the
  wheel from fix i with the remainder empty.
- **No gap is left.** No step inside a rejected window is a gap, whatever its length. This is needed,
  not a refinement: most false carries hold only 1 to 3 traces between their fixes. On the second
  survey, FILE__026's two carries each span 2 traces; spread evenly, their steps are 0.28 m and 0.40 m
  against a usual step of 0.017 m, which the gap rule (`gap_steps`: steps over 10 usual steps adding
  up to 0.5 m) would still draw as a gap. So the line's gap flags are worked out once, as the gap rule
  over the walked distance with every step inside a rejected window cleared, and every consumer reads
  those flags instead of running the gap rule on its own distance. A rejected short window is drawn
  as a few wide traces across the GPS distance: that is what placing them by the GPS means.
- **The strip.**
  - A carry row reads **Carry · GPS**, a rejected one **Not a carry · GPS**. Its range is the two
    fixes' traces, "traces i–j", and its reason gives both distances, e.g. "GPS 0.7 m, wheel 0.2 m".
  - A carry row's button is **Not a carry** (tooltip: "The cart was not carried here: place these
    traces by the GPS, with no gap"). A rejected row's button is **Undo**.
  - Rows are sorted by first trace with the trim rows. Carry rows are not counted in the header's
    count of suggestions to decide: a carry stands until it is rejected.
  - Selecting a carry row scrolls the profile to its traces, as a trim row does. Carry rows draw no
    outline on the profile and cannot be dragged (my call: the hatched gap shows a carry, and an
    outline would invite dragging).
  - The swatch of a carry row is the profile's no-data hatch; a rejected row's is plain.
  - Rows show whatever the line's Spacing: on Even the profile has no gaps, but the carry still
    places the traces on the map and in slices.
- **Saved.** On the line's GPS placement, beside its destagger and Spacing, as the anchor-trace pairs
  `(i, j)` of the rejected windows. The site file's track entry gains `not_carries: [[i, j], ...]`,
  written only when there is one, in the schema GPS lines already save in (4); no schema bump, since no
  released nsgeo reads schema 4. A saved pair that is not a carry window of the line any more changes
  nothing. An ill-formed entry is refused as other bad track fields are.
- **What follows a change.** It is an edit of the line's placement, as a destagger change is: one
  dirty mark, the GPS source re-attached, `lines_changed`. Picks on the line move with their traces;
  the line's spin suggestions are worked out again (their key carries the placement); the ruler
  cache drops the line; saved velocity fits are measured again under Plan D's rule (an applied
  velocity is never rewritten, only flagged where a fit now gives another value).

## Approaches considered

1. **The flag on the GPS placement, one source of gap flags on the line (chosen).** Positions and
   gaps both come from the placement, so every view follows without its own switch.
2. **The flag on the line beside its trims.** Trims are per trace and never move a trace; a carry
   decides positions, which only the placement computes, so the flag would have to be threaded into
   `TrackPlacement.positions` from outside.
3. **Spreading only, keeping each consumer's own gap rule.** Fails the short windows above: the gap
   would stay.

## Left to the builder

- Names: the placement field, the line's gap-flag method, the carry listing and the session call.
- How the strip's row kinds are told apart in the dock.

## Walkthrough

On the second survey: FILE__026's two short carries rejected, the gap gone on the profile at true
distance and while trimming, the map line and a slice, a fit drawn across where the gap was; Undo
brings the gap back; save, reopen, still rejected. A longer carry (FILE__025 or FILE__034) rejected.
On the first survey, the real carry confirmed by the operator mark left as a carry. Picks on a line
whose carry is rejected move with their traces.

## After the walk (2026-12-08)

The walk passed, but its notes changed three things. These supersede the sections above where they
disagree.

- N2: "hard to tell which carry row belongs to which gap". FILE__026 shows three hatches and had two
  rows.
- N3: "Why is there a gap that is not a carry? I don't understand the distinction." The hatch and
  the carry row came from two rules:
  - The gap rule looks at traces.
  - The carry rule looks at fixes: GPS at least 0.5 m past the wheel, and at least twice it.
  - FILE__026's fixes 1493–1495 have GPS 0.52 m against a wheel of 0.03 m. They miss the carry rule
    by 1 cm, yet they are hatched.
  - The profile's fit and box messages already call every hatch "a carry, where the cart was lifted".
- N13: "we may want a way of marking in the surveyor panel that there are things to check there".

### 1. One row per hatch

- **A row is a hatch, not a carry window.** A row is a run of gap steps (`gap_steps`) over the
  line's walked distance, as the line is placed with no carry rejected.
  - Each row spans the anchor windows its steps fall in: the pairs of consecutive anchors.
  - Its range is the fixes either side, "traces i–j": the first window's first anchor to the last
    window's last anchor.
  - GPS is the sum of the straight distances between those anchors. The wheel is `(j − i)` over
    the traces per metre.
  - On the two surveys, rows match carries except in three places, each now a single row:
    - FILE__026 1493–1495 (no carry before);
    - FILE__026 1495–1498 (its first carry and the 0.46 m step after it);
    - survey 1's FILE__017 around 1329–1331.
  - FILE__050's row now spans its carry and the 0.70 m beyond it.
- **Not a carry rejects every window of the row.** They are saved in `not_carries` in the same
  `[[i, j], ...]` form.
  - A rejected window that is a carry window is placed evenly, as before.
  - Every step of a rejected window is an ordinary step in `Line.gap_flags()`, whether the window
    is a carry window or not. This replaces "every step of a rejected carry".
  - So the whole hatch closes, and nothing else changes.
  - **Undo** removes the row's windows.
  - A row reads rejected only when all its windows are saved. A file from before this change may
    hold some windows of a row: that row reads as a carry, Not a carry adds the rest, and Undo
    removes them all.
- **A saved pair that is not an anchor window of the line changes nothing.** This replaces "not a
  carry window".
- **No rows** on a tape line, a GPS line with no wheel, or a track without RTK. The M21 rule stays:
  a pair saved on such a track changes nothing.
- **Still "Carry · GPS".** To the author every hatch is a carry, and the profile already says so.
- **A bridge's hatch is a row like any other** (my call: the non-goal on bridges is dropped; the
  author judges it).

### 2. The selected row is outlined

- While a carry row is selected in the strip, the profile outlines its range, fix to fix. Any state
  of row counts.
- The outline is drawn as a selected trim's is, solid orange, but it has no handles and is not a
  hit target. A press in a hatch still starts a trim drag, and the view's outlines and their index
  mapping are unchanged.

### 3. Real carry, and counting what is left to check

- **Each carry row has a second button, Real carry.** Its tooltip: "The cart was carried here:
  keep the gap and stop asking".
  - After Real carry, the row reads **Real carry · GPS**, keeps the hatch swatch, and has **Undo**.
  - Nothing is drawn or placed differently.
- **Undecided rows count.** A carry row still to judge (neither real nor rejected) counts in the
  strip's "{n} to check" with the suggestions. It also counts in the Survey panel's badge, which
  shows only while Trim traces is on, as now. This replaces "Carry rows are not counted".
- **Where Real carry is saved.** It goes on the line, not the placement, as the row's windows:
  `real_carries: [[i, j], ...]` in the line entry, written only when there is one, with no schema
  bump.
  - On the placement, it would change the spin suggestions' key and re-place the line for nothing.
  - A pair that is no longer an anchor window is ignored.
  - A row in both lists reads Not a carry.
- **No heavy redraw.** Real carry marks the site dirty and emits a new session signal,
  `carries_changed(key)`, which the strip and the Survey panel follow. Not a carry emits it too,
  after `lines_changed`. Real carry re-places nothing, re-attaches nothing, and does not emit
  `trims_changed`, which rebuilds slices.

### Still not in scope

- The carry rule's thresholds. The two windows the author would reject, FILE__025 and FILE__034,
  have GPS 2.9 and 2.5 times the wheel; every other carry is 4.5 or more. This goes in an issue.
- Rows on a track without RTK.
- Clicking a hatch on the profile to select its row.
