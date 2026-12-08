# M18: GPR slices binned in grid-local metres (#269)

## The check

A grid rotated 17 degrees at UTM coordinates, 20 m square, lines every 0.25 m
or 0.5 m (each offset a whole number of cells), cells of 0.05, 0.1 and 0.125 m.
Each line is placed by `GridPlacement`, taken to world coordinates by
`Grid.to_world`, and binned by `CubeFrame.cell_index`, which takes it back to
frame-local metres. Count the cell rows each line lands in.

Result before the fix: 39 of 40 lines (79 of 80 at 0.25 m) fall in two rows,
at every cell size tried. The one that does not is the line at offset 0, which
`cell_index`'s outer-edge tolerance keeps. Small coordinates split too (17
degrees at the origin: 39 of 40), so it is the rotation's round-off on an exact
boundary, made worse but not caused by the UTM magnitude.

## The fix

The M19a magnetometer map's approach (`nsgeo.mag.map.grid_map`): bin in
grid-local metres and never go through world coordinates.

1. `CubeFrame.local_cell_index(local)`: flat cell ids from frame-local metres,
   with `cell_index`'s finiteness guard and outer-edge rule (a point on the far
   edge stays in the last cell). `cell_index` becomes `to_local` then this.
2. `GridPlacement.trace_local(n_traces, header)`: the grid-local metres
   `trace_coords` already computes before `to_world`. `Line.trace_local_kept()`:
   those for the kept traces, or None when the line is not placed in a grid
   (a GPS line has only world coordinates, and they carry no exact boundary).
3. `PreparedLine` gains `local` (grid-local metres, one row per trace) and
   `local_grid` (the `(origin, azimuth)` they are measured from). `plan_line`
   bins `local` when `local_grid` is the frame's own origin and azimuth, and
   `coords` otherwise. A frame from `CubeFrame.for_grid` copies both from the
   grid exactly, so the comparison is exact.
4. `covered_cells` takes prepared lines as well as coordinate arrays, and counts
   a prepared line the way `plan_line` bins it, so the memory estimate still
   equals the cube built. The engine and the export pipeline pass their lines.
5. `SliceEngine` fills `local` and `local_grid` beside `trace_coords_kept`.

The exports (`export_pipeline`, `paraview_export`) bin through `plan_line` with
the engine's prepared lines, so they follow without a change of their own.

## Tests

- Core: a line on a cell boundary of a rotated UTM grid bins into one row
  through `plan_line` and `stream_slice` (fails before, passes after); a line
  whose `local_grid` is not the frame's falls back to `coords`;
  `local_cell_index` keeps the far edge and drops NaN; `Line.trace_local_kept`.
- QGIS tier: the engine, on a rotated grid at UTM coordinates with lines on
  cell boundaries, fills each line's cells in one row at a fine cell.

## Left alone

- The Slices dock's pre-preparation estimate (`slices_dock.py`) still counts
  world coordinates from the unprepared lines: an estimate shown before the
  lines are prepared, which may count a few cells more on a rotated grid.
- `paraview_export._write_lines` and `_record` read `frame.to_local(coords)`
  to draw lines and to describe their spread: nothing is binned there.

## An existing test that leaned on the split

`test_plugin_slice_export.py::test_a_rotated_export_is_at_the_cell_and_keeps_every_cell`
(a 30 degree grid, 4 lines 1 m apart, 0.25 m cell, no fill) wants a finite
pixel for at least 90% of the covered cells. Before the fix each line split
into two columns: 32 cells covered, 31 finite. After it, 16 covered, 14
finite. The export blanks a pixel whose nearest cell is empty
(`resample.sample`), so a rotated lattice at the same pitch misses about 1 in
8 isolated one-cell-wide cells; the split's two-wide strips hid that.
Decided (firstmate, option A): keep the 90% guard, put the test's lines a cell
apart so their strips touch, and leave the export alone. The isolated-cell
loss is a follow-up, not part of #269.
