# nsgeo M19b Plan B, part 1: Measure on a magnetometer grid — design

Approved by the author on 2026-12-08. Short design: the M19 spec already covers this part
(`2026-11-12-nsgeo-magnetometer-design.md` §6.4, call 4, §10, §11). This note records what that
spec left open and what the author confirmed. Branch `nsgeo-m19b-plan-b`, from main 680a6177.

## Intent

The aim is to find a magnetometer grid's destagger the way a GPR grid's is found. Today, on a
mag grid, the author types a destagger into **Edit lines** and judges the map by eye. The
M19a Plan B walkthrough (D2) asked for Measure on mag. On a GPR grid, Measure compares each line
with its neighbours walked the other way and fills in the value.

## Goals

- **Edit lines on a mag grid shows Measure.** Select traverses, press Measure, and the
  selected rows' **Destagger** is filled. The button works as on a GPR grid: Stop, the
  summary line, and the per-row notes (own value, changes partway along, no clear match, not
  measured and why).
- **On the six real Grad601 example files**, each grid finds a destagger near ±0.25 m. On
  example1 it is −0.25 m, the sign M19a's test found
  (`test_a_quarter_metre_destagger_lines_up_real_neighbours`). With that value applied, the
  best lag between neighbouring traverses falls to about 0 (spec §10).

## Non-goals

- **Levelling across grids.** This is part 2 of Plan B. It is built after M22's Map panel
  (#244) lands, because both change the Mag panel.
- Measuring every mag grid of the site at once. Measure works per grid in Edit lines, as for
  GPR.
- Any change to GPR Measure's results.

## Anti-goals

- **A second copy of Measure's maths for mag.** The spec requires it shared (call 4, §11).
- **A value that depends on the grid's cleanup steps.** GPR Measure ignores the display
  stack (C2), and mag Measure ignores Zero, Destripe and Despike in the same way.
- **Reading across a gap.** No comparison runs across missing readings.
- **A value from an unclear match.** As on GPR (C10), Measure says why it could not
  measure instead of guessing.

## Constraints

- **GPR is unchanged.** GPR Measure's existing tests pass unchanged, and they pin its
  numbers.
- **The core stays plain.** `nsgeo-core` stays numpy-only and Qt-free, and the plugin uses Qt
  only through `qgis.PyQt`.
- **Real files stay local.** They are read only from `packages/nsgeo-core/tests/data/local/mag-data/`,
  linked into the worktree and gitignored. Real-data tests are confirmed to run, not skip.

## Approaches

1. **One Measure, with a mag input and its own tuning** (chosen). The comparison
   (`pair_curves`, `line_curves`, `grid_peak`, `per_line_values`) is shared. A mag traverse
   enters as one along-traverse profile of readings, with no time bins, no time window and no
   per-bin gain. The numbers tuned for radar become settings per instrument, so GPR keeps its
   own values.
2. **Dressing mag readings as one-bin radar data**, with a stand-in radar header and time
   settings. Rejected: the header fields would be meaningless, the time-settings and wheel
   checks would pass by accident, and the thresholds would still need splitting.
3. **A copy of Measure for mag.** Rejected by the spec.

## Decided

- **What Measure reads:** the file's readings (`MagFile.readings()`), in walked order, on
  the grid's ruler at destagger 0 (C1). Pressing Measure twice gives the same numbers, and a
  typed destagger is ignored. The grid's cleanup steps are never applied.
- **Missing readings** (NaN runs) are breaks, as carries and trimmed traces are for GPR.
  Each stretch between gaps is profiled on its own, so example3 is measured on the near half
  that has readings.
- **Neighbours** are the adjacent traverses walked the other way. With the Grad601's two
  sensors and zigzag walking, adjacent rows come from opposite passes (spec §3), so the
  existing rule applies unchanged.
- **The radar-tuned numbers are re-tuned on the six files:** end trim (2 m for GPR), the
  high-pass (3 m) and low-pass (0.15 m) lengths, the minimum correlation (0.10), the clear-peak
  ratio, and the per-line thresholds. The values chosen and the counts seen on each file are
  recorded in the code, as Despike's defaults were.
- **The Edit lines user interface** is the GPR one: the Measure button, selection, Stop, the
  summary and the notes. Mag traverses are the rows. The guide's "Measure on a magnetometer
  grid is not built yet" is replaced by how to use it.

## Left to the builder

- How the mag input is expressed in `nsgeo.destagger`: a generalised `MeasureLine`, or a
  second input type that both front ends reduce to. One comparison path is required.
- Whether mag Measure runs on the existing background job (`MeasureJob`, with Stop) or
  directly. A 60 × 240 grid is small, but the button should behave as on GPR.
- **Clipped readings** (about ±100 nT, example5's dipole): kept, clipped or treated as
  breaks, whichever the six files show measures best. Record the choice.
- **The inferred six-grid layout** (spec §3) does not affect per-grid Measure. If one file
  measures far from ±0.25 m, report it with its numbers rather than tune until it passes.

## Testing

- **Real files:** each of the six grids measures near ±0.25 m (sign and spread per file
  recorded), and example1 gives −0.25 m. Applying the measured value brings the median best
  neighbour lag to about 0.
- **Synthetic data:** a zigzag mag grid with a known stagger recovers it. A one-way
  (parallel) grid reports that there is no stagger to measure. A gap splits a traverse into
  stretches.
- **GPR:** the existing Measure tests are unchanged and green.
- **QGIS:** on a mag grid, Measure shows, fills the selected rows' Destagger, and shows the
  summary and notes. Stop works.
- **Walkthrough:** on a fresh profile, before any merge. Use the six example grids, plus the
  Copley Mound site if the Seagate drive is at hand.
