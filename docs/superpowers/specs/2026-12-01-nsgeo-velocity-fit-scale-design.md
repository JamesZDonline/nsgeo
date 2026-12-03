# Saved velocity fits follow the line's Scale (#161)

## The bug

A saved fit (`StoredFit`) keeps its clicked points as trace indices, but its velocity was
fitted at the line's placed distance, which depends on the line's **Scale** (grid metres per
recorded metre). Scale changes in four places: the Edit lines table, **Fit to grid edges**, a
change to the grid's length (a fitted line stays fitted), and fitting at import. Nothing
recorded the scale a fit was measured at, and `fit_at_zero` returned the stored fit unchanged
whenever the time zero had not moved. So after a ×1.05 scale change the fit still showed and
applied its old velocity, about 5% off, and its curve no longer sat on its points.

## Decision (firstmate, 2026-12-01: option A, "mirror time zero")

The issue suggested rewriting the fits at each scale change and updating an applied velocity.
That conflicts with the time-zero design (2026-11-10, decisions 3 and 6). Firstmate chose to
handle scale the same way as time zero:

1. **The stored record is never rewritten.**
2. **Everything that shows or uses a fit measures it at the line's current spacing**: the
   profile curve, the velocity dialogs' lists, Apply, Use average and the strip's read-out.
3. **Applied velocities stay put.** A velocity applied from a fit is a value. The velocity
   dialog flags it beside the fit, and clicking the fit and Apply takes the new value.
4. **The guide's advice to fit lines before measuring velocity, and to refit afterwards, is
   removed.**

Not chosen: (B) updating an applied single-fit velocity automatically on a scale change, and
(C) rewriting the stored fits at each scale change.

## How it is met (2026-12-03, after #264)

The first version of this change (PR #256 before its rebase) recorded the Scale on each fit
and multiplied velocity and error by the ratio, with notes naming the cause ("measured at the
current scale", "(scale changed)"). #264 (M17c Plan D, #262) then landed on main with a broader
rule that meets the decision without either:

- `fit_at_zero` always refits a saved fit from its clicked points on the line's measuring axis
  (`Line.measuring_axis()`, which for a grid line is `distance_along()` and so carries the
  Scale). A Scale change therefore reaches every fit with no record of the old Scale.
- The notes are neutral about the cause, since a fit can move for a new zero, a new ruler or a
  trim: *"applied 0.0950; now measures 0.0998"* beside the fit, *"L1's fit at 20.0 ns now gives
  0.0998"* in the record's note, *"cannot be measured: …"* for one that fails.

So the rebased change keeps only what #264 did not cover: tests that pin #161's behaviour on a
Scale change (the dialog list, the drawn curve, the applied flag and re-Apply, the strip's
read-out and both Applies, a fit saved on a rescaled line not stretched twice, and the core
stretch: velocity × k, t0 and apex unchanged), and the guide paragraph. Use average and the
grid dialog's list go through the same `fit_at_zero` and are not tested for Scale separately.
The stretch is close, not exact: the apex is searched on a grid of fixed metres around the
first click, which does not stretch with k (about 1.5e-4 relative at k = 1.03).
`StoredFit.scale`, `SourceFit.scale` and `SourceFit.moved` are dropped: with every fit refitted
and no cause named, nothing reads them.

## Unchanged limits

- Migration still takes its trace spacing from the file header, not the Scale (#134).
- With a line's time zero unknown (it has a Time zero step and its file cannot be read or
  its stack fails), the dialog lists the stored fits as they are, as #264 left it; they follow
  the Scale again once the line is read.
