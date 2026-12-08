# Shared rulers for GPS lines, and Measure on a GPS grid

Status: designed with the author in chat, 2026-12-03. Branch `nsgeo-m17c-plan-b`, worktree
`.worktrees/nsgeo-m17c-plan-b`, from origin/main e3cac37f.

Issue: #134 (GPS lines). This is **M17c Plan B**, the last piece of M17c. Plans A (#260), C (#261)
and D (#264, #262) are merged. It implements the GPS lines spec's decision 8 and C8, and the
Measure half of §15 (`docs/superpowers/specs/2026-11-06-nsgeo-gps-lines-design.md`). #263 (Not a
carry) and M17d come after it and are independent of it.

Paths below are under `packages/nsgeo-qgis/nsgeo_qgis/` (written `qgis/`) or
`packages/nsgeo-core/src/nsgeo/` (written `core/`).

## 1. Why

At the M17b walkthrough (W11), on zigzag GPS lines, every profile was drawn left to right in the
direction it was walked, so neighbouring profiles ran opposite ways. The author: "It makes
interpretation much harder when lines aren't consistent like that." Tape lines don't have this
problem. Since #67 every tape line in a grid is drawn on the grid's ruler (metres along the grid's
axis), so a feature sits at the same place on neighbouring profiles, and a line walked toward the
grid's low end is mirrored.

Destagger was prioritised because of the GPS lines' stagger (W8). The stagger spike measured about
−48 cm between neighbouring GPS lines (`docs/superpowers/notes/2026-11-06-stagger-spike.md`), and
Measure (#159) refuses GPS rows today ("applies to tape lines only").

**Success:**
- On a zigzag GPS grid, neighbouring profiles run the same way and a feature sits at about the
  same metre on each.
- After Measure, the remaining offset between neighbours is about what it is on a tape grid.
- Measure gives the GPS grid a destagger, and the slices move with it.

## 2. Goals, non-goals, anti-goals

Goals:
- A GPS line in a grid, running within `ALONG_DEG` (20°) of one of the grid's axes, is drawn on
  that grid's ruler for that axis. Each trace is at its position along the axis. A line walked
  toward the low end is mirrored, exactly as a reversed tape line is.
- Tape and GPS lines on the same grid and axis share one ruler, and one held zoom (`Ruler.key`).
- Measure works on GPS lines in a grid. Its result goes into the line's destagger
  (`TrackPlacement.travel_shift`).
- New grids fitted to GPS tracks put line 1 forward (§4.5).

Non-goals:
- **Measurements.** Velocity fits, the tracer and migration still measure by the wheel
  (`Line.measuring_axis()`, Plan D). Nothing in this plan changes a number they produce.
- **Where traces are on the map and in the slices.** That is unchanged, except through a
  destagger the author applies.
- **Walked distance where it is used today:**
  - lengths (`length_m`, the Survey panel);
  - finding carries (`gap_steps` on walked distance);
  - squeezes (`suggestions.py`);
  - the Edit lines table's walked figures.
- **Existing grids' frames.** A grid is never flipped, because that would move its slices.
- **Lag that varies along a line** (#262's stretches). Measure finds one destagger per grid, and
  its per-line values, as for tape. A destagger corrects a constant lag only.
- Lines at more than 20° to the grid, and lines in no grid: they keep walked distance.

Anti-goals:
- A profile that disagrees with the slice. A trace is drawn at the metre where the slice puts it.
- A trace that disappears from the drawing. Every trace is still drawn, including in a backward
  step.
- Measure reading data across a carry or a trimmed stretch as if it were there.
- Any change to how a tape line is drawn. Measure's numbers on tape lines change only for a line
  with trimmed traces in its middle (§4.4).

## 3. Approaches

How a GPS trace's position on the ruler is worked out. Compared on both GPS surveys in
`tests/data/local/` (with-dzg and grid2, 60 lines each, about 30 m long):

- **A. Project each trace's map position onto the grid axis (chosen).**
  - Every trace is where the map and the slices put it.
  - In places the projection steps backwards where the operator, or the GPS, did:
    - with-dzg: one line in ten steps back more than 3 cm, and the worst is 0.40 m;
    - grid2: the worst is 0.22 m.
  - These backward steps are filled (§4.2).
- **B. Walked distance, started at the projected start and run along the axis.**
  - Ruled out. GPS jitter makes walked distance longer than the straight run, so the far end
    overshoots the projected end:
    - with-dzg: 10 cm on a typical line, more than 0.5 m on one line in ten, 2.5 m at worst;
    - grid2: 11 cm, 0.6 m, and 1.0 m.
  - Far ends would not line up, and lining them up is the point.
- **C. Walked distance stretched so both ends match the projection.**
  - Ruled out. The ends are right, but positions along the line drift from the map, because the
    jitter is not spread evenly:
    - the worst point on a typical line is 2–3 cm off;
    - on one line in ten it is 0.3–0.4 m off;
    - at worst it is 1.1 m off.

Which way the axis points on a new fitted grid (the author chose B):
- **A. The axis as it is.** File 1 runs toward −Y on both surveys, so every odd file is mirrored.
- **B. Fit to these tracks points the axis the way the first line was walked (chosen).** New
  fits get line 1 forward, as on a tape grid. Existing grids keep their frame.

## 4. Design

### 4.1 Which GPS lines are on a ruler

A GPS line is on a ruler when all of these hold:
- its `TrackPlacement.grid_id` names a grid of the site;
- its overall direction is within `ALONG_DEG` of one of the grid's axes;
- it has at least two traces.

A GPS line recorded on a timer (no traces per metre) still has GPS positions, and goes on a ruler
like any other (my call). It has no wheel, so with Trim traces on it is drawn as today, one column
per trace (`wheel_with_carries` gives None). Measure measures it (§4.4).

The overall direction is the step from its first to its last placed trace in grid-local
coordinates. Below `MIN_VOTE_M` it has no direction. This is the rule `gps_import._placed_line`
already uses to guess tape rows. Move it into the core, so the import, the profile and Measure
share one rule.

This gives:
- the line's **axis**;
- its **direction**: +1 when its along coordinate rises from first trace to last, else −1;
- its **offset**: the mean of its cross coordinate.

Each is worked out from the placement with its destagger applied, as the map places it. The
exception is Measure, which works at `travel_shift = 0` (§4.4).

### 4.2 The ruled distance

For a GPS line on a ruler:
- **ruled distance:** each trace's along coordinate, projected onto the axis, made monotonic in the
  line's direction;
- **carries:** the gap flags of its walked distance (`gap_steps(distance_along())`), kept with it.

The carry flags are taken from walked distance, not re-derived from the ruled distance. That way a
carry is the same carry in the drawing, in Trim traces and in the measurements. It also follows
`wheel_with_carries`'s rule: keep the flags with the positions.

**Monotonic.** In the line's direction, work on `w = direction × along`:
- A trace is *behind* when `w` is not above the running maximum of the traces before it.
- A run of behind traces is a backward step. Spread it evenly, by trace number, between the last
  trace before it and the first trace after it that is ahead of that maximum.
- A backward step at the very end of the line has no trace after it. Spread it from the running
  maximum at the line's usual step (`usual_step` of the ruled distance), so it runs on past the
  maximum as the wheel would.
- Equal neighbouring values count as behind, so the result rises strictly. The only exception is
  where the projection itself is flat for the whole line, and such a line has no direction
  (§4.1).
- The result must satisfy `TraceAxis` ("never turns back").
- A carry step that would come out backwards is the builder's to handle. The constraint: the step
  stays flagged, and nothing turns back.

**Even lines.** A GPS line set to Even spacing is drawn one trace per step. On a ruler it gets
equal steps from its ruled start to its ruled end, with no gaps. Until now it was drawn at index
positions.

**Where it lives.** In the core, as one function from the line, its grid and its walked distance
to the ruler fields (axis, direction, offset, ruled distance, carries). One plausible shape is a
`Line` method taking the grid, returning `None` off a ruler. The profile dock and Measure both call
it. For a tape line it returns the existing fields and `distance_along()` unchanged, so callers
need no branch.

Do **not** change `Line.distance_along()` for GPS lines. Carries, squeezes, lengths, the wheel and
`measuring_axis()` all read walked distance from it.

### 4.3 The profile view

`ProfileDock._ruler_for` and the axes it builds take a GPS line's axis and distance from §4.2,
where today they read `placement.axis` and `distance_along()`:

- **The ruler.** The ruler for `(grid, axis)` widens to take in every line on that grid and axis,
  tape and GPS. Each line counts with the distance it is drawn at.
- **True distance.** The view draws the ruled distance with its carry flags, as
  `TraceAxis.from_distance(ruled, gaps=carries)`. A reversed line is mirrored: `is_reversed` reads
  the ruled distance, and it falls.
- **Trim traces on.** The line is drawn by the wheel with carries (Plan C's F3). The wheel view
  starts at the ruled start and runs in the ruled direction:
  - steps are `1 / traces_per_metre`;
  - carry steps keep their length from `wheel_with_carries(walked)`.

  So it is mirrored as well, and the ruler widens to take in its length, as now.
- **Read-outs.** The hover read-out's "m along" and the "X m selected" read-out show metres on the
  ruler, as for tape lines. They already read the drawn distance.
- **Off a ruler.** The line is drawn as today: walked distance, never mirrored.

**Picks.** A pick's `distance_m` on a GPS line on a ruler is its ruled distance, the metre on the
grid's ruler, as for a tape line. This is my call. The pick keeps its trace number, time and map
position.

**Velocity fits and the tracer.** They draw their dots and curves on the view as now, but measure
by the wheel. Nothing changes for them except that the picture can be mirrored. They must draw
correctly on a mirrored GPS line, as they already do on a mirrored tape line.

### 4.4 Measure

**Table rows.** In Edit lines, Measure takes GPS rows as well as tape rows:
- GPS rows on the grid the dialog is editing, and on a ruler (§4.1), are measured.
- A GPS row at an angle to the grid is left alone, with the reason "runs at an angle to the grid's
  axes".
- `GPS_SKIP` for Measure goes. The other tape-only actions keep it.

**Core.** `MeasureLine` today carries a `GridPlacement`, and reads `axis`, `offset`, `direction`
and `distance_along()` from it at `travel_shift = 0`. Give it those values directly instead, plus
per-step breaks:
- **a tape line:** from its `GridPlacement` at `travel_shift = 0`, exactly as now, with no breaks.
- **a GPS line:** from §4.2 at `travel_shift = 0`, with its carries as breaks.
  - It always uses the projected positions, whether the line is set to Even or not, because Even
    only changes the drawing.
  - Trimmed traces stay out, as today (`trace_index`).

`one_way_result` reads the same values.

**Breaks are left out.** `line_profiles` interpolates each line onto the common along axis.
Points of that axis inside a break are not valid, as the line's own ends are not. A break is:
- a carry;
- a step between two kept columns that skips trimmed traces.

The second one also changes tape lines, which until now were interpolated across a trimmed middle.

How far a break reaches (my call, the cautious reading): each stretch between breaks is treated as
a line of its own. It is interpolated and filtered on its own, so the filters never run across a
break, and it loses `END_TRIM_M` at each end, as a line's own ends do. Then the brightness after the
cart is set down, if any, is never read as a feature. A stretch too short to keep anything adds
nothing. A line is `TOO_SHORT` when its stretches together leave less than `MIN_USABLE_M`. Carries
are rare on these surveys (a few lines per grid), so little data is lost. If the walkthrough shows
there's no brightness at a set-down, the margin can be relaxed later.

**Timer-triggered GPS lines.** `NO_DISTANCE` stays for tape lines only. A GPS line has positions
without a wheel.

**Kinds measured apart.** In a grid with both tape and GPS lines, each axis is measured once for
its tape lines and once for its GPS lines:
- The lags differ: about −48 cm between GPS neighbours against −30 cm on the tape control.
- A tape line's neighbour is the nearest tape line, and a GPS line's the nearest GPS line.
- The summary names each value with its kind, for example "y, GPS lines".

The builder picks the exact words. They follow the existing `measure_summary` style.

**Results.** Each measured GPS row's value goes into its `TrackEdit.travel_shift`, rounded as for
tape (`_measure_landed`). Applying the table applies it.

`TrackPlacement.travel_shift` already moves every trace forward along the walked path. So the map,
the slices and the ruled distance all follow it, and it has the same sign and meaning as on a tape
line. The spike's −48 cm between neighbours should come out as about +0.24 m in Measure's sign
(spec C9).

`box_value` and the destagger spin box take the GPS value when only GPS rows were measured. When
both kinds were measured, they take whatever the builder judges least surprising, stated in the
summary.

**Snapshot.** The snapshot `_measure_landed` compares must include GPS rows. A GPS row moved to
another grid, or edited in a way that changes its ruler fields, then discards a stale result, as
for tape (P6).

### 4.5 Fit to these tracks: line 1 forward

`track_fit.fit_frame` folds the main direction into (−90°, 90°], so +Y can point either way along
the lines. Change it: when the tracks have a main direction, +Y points the way the **first** track
that runs along it was walked (first in the order given). If that track runs toward −Y after the
fold, add 180° to the azimuth.

- The rest of the frame (extents, origin, size) is built as now, from the new azimuth.
- The grid stays right-handed, so line 1's cross position may now be at the far side. Which side it
  was on was already arbitrary.
- A frame with no main direction (the smallest-rectangle fallback) is unchanged.

Both callers pass tracks in the lines' Survey panel order, so "first" means file 1:
`plugin.fit_tracks` and `gps_import_dialog`. The builder checks that each caller does, and sorts
the keys if one passes them in selection order.

Existing grids are never changed.

### 4.6 Spec corrections

In the GPS lines spec:
- §17's Plan B paragraph says the velocity fit and migration "keep the walked distance". Since
  Plan D they measure by the wheel. Correct the line, and point to this document.
- §9's M17c paragraph says "The velocity fit uses each trace's true distance". Add a note that
  Plan D changed this.

## 5. Constraints

- **Privacy:** no real coordinates or site names in any committed file, test, docstring, commit
  message or issue. Tests build synthetic tracks. Real-data tests read `tests/data/local/` and
  skip when it is missing, as existing ones do.
- **No new schema.** Nothing new is saved:
  - the ruled distance is worked out each time;
  - the destagger is the existing `travel_shift`;
  - a fitted grid is an ordinary grid.
- **Speed.** The ruled distance is worked out for every line on the grid and axis whenever a
  ruler is built (`_ruler_for` loops over them). On a 60-line grid it must not make moving between
  lines noticeably slower. Cache it per line and placement if a profile shows it matters.
- **Tape lines:** their drawing, ruler and read-outs are unchanged. Their Measure numbers change
  only for a line with trimmed traces in its middle.

## 6. Tests the builder should include

- **The monotonic fill (§4.2):**
  - a synthetic track with a backward step mid-line;
  - one ending in a backward step;
  - one with a flat stretch;
  - one with a carry.

  Each result never turns back, keeps every trace, has the carry flags of the walked distance,
  and equals the projection wherever the projection was already rising.
- **Two zigzag synthetic GPS lines on one grid:**
  - the same ruler key;
  - the second is mirrored;
  - a point feature at the same map position draws at the same ruler metre on both.
- **A tape line and a GPS line on the same grid and axis share a ruler** whose extent covers both.
- **A GPS line at 30° to the grid, and one in no grid:** no ruler, drawn at walked distance as
  today.
- **Trim traces on a reversed GPS line on a ruler:** the wheel view is mirrored and starts at the
  ruled start.
- **Measure on synthetic zigzag GPS lines with a known lag** gives the lag within the tape tests'
  tolerance. With a carry in one line, the result is the same as without it.
- **Measure on a grid with tape and GPS lines** gives two values per axis, and neighbours of only
  their own kind.
- **A tape line with a trimmed middle:** Measure leaves the trimmed stretch out.
- **`fit_frame` with the first track walked toward the folded −Y** returns the azimuth turned by
  180°, and the same extents.
- **Real data, skipped without it:** on with-dzg, every line ends up on the `y` ruler of a fitted
  grid. Odd and even files are mirrored opposite ways, and file 1 is not mirrored.

## 7. Walkthrough

On both GPS surveys and the tape control:
- zigzag profiles run the same way, and a feature lines up on neighbouring profiles;
- file 1 is forward on a newly fitted grid;
- an existing GPS grid keeps its frame;
- Measure on the GPS grid, then the profiles and a slice before and after applying it;
- a tape line looks unchanged;
- Trim traces on a reversed GPS line;
- a pick's `distance_m` on a GPS line.

## 8. Left to the builder

- The names and the module of the core function in §4.2, and how `MeasureLine` carries its new
  fields.
- Handling a carry step that comes out backwards on the projection (§4.2), within its constraint.
- The summary wording for kinds measured apart, and what the destagger spin box shows when both
  kinds are measured (§4.4).
- Caching the ruled distance, if needed (§5).
- Whether a stretch between breaks is filtered as its own array or masked within the line's, as
  long as no filter runs across a break (§4.4).
