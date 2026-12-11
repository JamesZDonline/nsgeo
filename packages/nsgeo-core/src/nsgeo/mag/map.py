"""Magnetometer maps: a grid's readings binned and filled, and grids mosaicked.

The finishing (`plan_fill`, `finish_slice`) and the site lattice are the GPR
slice maths in `nsgeo.slices`, reused unchanged: a mag grid is a slice whose
cells are the mean of the readings that fall in them.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from nsgeo.geometry.grid import Grid
from nsgeo.mag.file import MagFile
from nsgeo.slices import (
    CubeFrame,
    FinishSettings,
    SiteLattice,
    bilinear_taps,
    compose_footprints,
    finish_slice,
    fitting_lattice,
    footprint,
    plan_fill,
    slice_extent,
)

#: The default cell, an eighth of a metre: one reading interval at 8 readings per metre.
DEFAULT_CELL_M = 0.125


def _mean_per_cell(ids: np.ndarray, values: np.ndarray, frame: CubeFrame) -> np.ndarray:
    """float32 `(ny, nx)` mean of `values` by flat cell id; ids below 0 are dropped."""
    keep = ids >= 0
    total = np.bincount(ids[keep], weights=values[keep], minlength=frame.n_cells)
    count = np.bincount(ids[keep], minlength=frame.n_cells)
    out = np.full(frame.n_cells, np.nan, dtype=np.float32)
    np.divide(total, count, out=out, where=count > 0, casting="unsafe")
    return out.reshape(frame.ny, frame.nx)


def bin_readings(frame: CubeFrame, world: np.ndarray, values: np.ndarray) -> np.ndarray:
    """float32 `(ny, nx)`: the mean of the readings in each cell, NaN where none.

    Readings outside the frame are dropped.
    """
    world = np.asarray(world, dtype=float).reshape(-1, 2)
    return _mean_per_cell(frame.cell_index(world), np.asarray(values, dtype=float), frame)


def missing_mask(frame: CubeFrame, boxes: np.ndarray, cell: float) -> np.ndarray:
    """bool `(ny, nx)`: True where a cell's centre lies in any half-open grid-local box.

    Boxes are marked one at a time over their own cell range, so a file with
    thousands of missing readings costs no more than its boxes' area.
    """
    mask = np.zeros((frame.ny, frame.nx), dtype=bool)

    def first_at_or_after(edge: float) -> int:
        # Cell k's centre is (k + 0.5) * cell. The tolerance keeps a centre
        # that sits on an edge from flipping sides with rounding.
        return math.ceil(edge / cell - 0.5 - 1e-9)

    for x0, y0, x1, y1 in np.asarray(boxes, dtype=float).reshape(-1, 4):
        # Keep x0 <= centre < x1, and the same in y.
        c0 = max(0, first_at_or_after(x0))
        c1 = min(frame.nx, first_at_or_after(x1))
        r0 = max(0, first_at_or_after(y0))
        r1 = min(frame.ny, first_at_or_after(y1))
        if c0 < c1 and r0 < r1:
            mask[r0:r1, c0:c1] = True
    return mask


def grid_map(
    mag: MagFile,
    grid: Grid,
    cell: float,
    settings: FinishSettings,
    readings: np.ndarray | None = None,
) -> tuple[CubeFrame, np.ndarray]:
    """The frame over `grid` and its finished float32 `(ny, nx)` map.

    Readings are binned in grid-local metres, never through world coordinates:
    traverses sit exactly on cell boundaries, and the round trip through a
    rotated, far-from-zero world position adds noise that scatters them.
    `readings` draws a processed copy of the file's readings (the cleaned
    map); None draws the file's own. Where a reading is missing stays missing.
    """
    frame = CubeFrame.for_grid(grid, cell)
    local, values = mag.local_points(grid, readings)
    cols = np.floor(local[:, 0] / cell).astype(np.int64)
    rows = np.floor(local[:, 1] / cell).astype(np.int64)
    inside = (cols >= 0) & (cols < frame.nx) & (rows >= 0) & (rows < frame.ny)
    ids = np.where(inside, rows * frame.nx + cols, -1)
    binned = _mean_per_cell(ids, values, frame)
    weights = plan_fill(
        np.isfinite(binned),
        cell,
        settings.method,
        settings.max_distance_m,
        settings.search_radius_m,
    )
    finished = finish_slice(binned, weights, cell, settings)
    # Missing readings are never filled: neither the fill nor the smoothing
    # may put a value where the instrument logged nothing (mag plan B, Q13).
    finished[missing_mask(frame, mag.missing_footprints(grid), cell)] = np.nan
    return frame, finished


def mosaic(
    maps: Sequence[tuple[CubeFrame, np.ndarray]],
    cell: float,
    crs: str,
    *,
    max_pixels: int,
    max_covered: int,
) -> tuple[SiteLattice, np.ndarray]:
    """The maps on one north-up lattice in `crs`, overlaps averaged, NaN off every grid."""
    if not maps:
        raise ValueError("a mosaic needs at least one map")
    for frame, _ in maps:
        if frame.crs != crs:
            raise ValueError(f"a map in {frame.crs} cannot join a mosaic in {crs}")
    extents = [slice_extent(frame) for frame, _ in maps]
    lattice = fitting_lattice(extents, cell, crs, max_pixels, max_covered)
    layers = []
    for (frame, values), (xmin, ymin, xmax, ymax) in zip(maps, extents):
        # The lattice pixels around the frame's box, one more on every side so
        # an edge pixel whose centre is just outside still gets a tap.
        pixel = lattice.pixel
        col0 = max(0, math.floor((xmin - lattice.x0) / pixel) - 1)
        col1 = min(lattice.width, math.ceil((xmax - lattice.x0) / pixel) + 1)
        row0 = max(0, math.floor((lattice.y1 - ymax) / pixel) - 1)
        row1 = min(lattice.height, math.ceil((lattice.y1 - ymin) / pixel) + 1)
        rows, cols = row1 - row0, col1 - col0
        xs = lattice.x0 + (np.arange(col0, col1, dtype=float) + 0.5) * pixel
        ys = lattice.y1 - (np.arange(row0, row1, dtype=float) + 0.5) * pixel
        grid_x, grid_y = np.meshgrid(xs, ys)
        world = np.column_stack([grid_x.ravel(), grid_y.ravel()])
        taps = bilinear_taps(frame, world)
        layers.append((footprint(taps, rows, cols, row0, col0), values))
    return lattice, compose_footprints(lattice, layers)


def display_centre(values: np.ndarray) -> float:
    """The median of the finite values, 0.0 when there are none."""
    finite = np.asarray(values, dtype=float)
    finite = finite[np.isfinite(finite)]
    return float(np.median(finite)) if finite.size else 0.0
