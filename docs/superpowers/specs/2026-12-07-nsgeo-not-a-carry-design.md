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
