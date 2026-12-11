"""Writing Grad601 grid files for tests, and reading how well a grid's traverses line up."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
from nsgeo.geometry.grid import Grid
from nsgeo.mag import MagFile


def write_grad601(path: Path, values: np.ndarray) -> Path:
    """Write `values` as a Grad601 file: tab-separated, 2 decimals, CRLF line ends."""
    rows = ["\t".join(f"{v:.2f}" for v in row) for row in np.asarray(values, dtype=float)]
    path.write_bytes(("\r\n".join(rows) + "\r\n").encode("ascii"))
    return path


def neighbour_lag(mag: MagFile, grid: Grid, shift: float, signed: bool) -> float:
    """The median lag (m), over neighbouring traverse pairs, that best lines the two up,
    with every traverse at destagger `shift`: both placed along positions are put on a
    0.0625 m axis and correlated, over lags of up to 1 m.

    Unsigned, the median |lag|. Signed, each pair's lag is taken in the first traverse's
    direction of travel, so a walker's lag that alternates from pass to pass adds up
    instead of cancelling."""
    mag = dataclasses.replace(mag, shifts=(shift,) * mag.n_rows)
    readings = mag.readings()
    per_metre = mag.setup.readings_per_metre
    along, series, directions = [], [], []
    for t in mag.traverses(grid):
        pos = t.placement.along(mag.n_readings, per_metre)
        row = t.walked(readings[t.row])
        order = np.argsort(pos)
        along.append(pos[order])
        series.append(row[order])
        directions.append(t.placement.direction)
    step = 0.0625
    length = grid.size_y if mag.setup.axis == "y" else grid.size_x
    axis = np.arange(0.0, length, step)
    lags = np.arange(-int(1.0 / step), int(1.0 / step) + 1)
    found = []
    for a, b in zip(range(len(series) - 1), range(1, len(series))):
        x = np.interp(axis, along[a], np.nan_to_num(series[a]))
        y = np.interp(axis, along[b], np.nan_to_num(series[b]))
        x, y = x - x.mean(), y - y.mean()
        best = max(
            lags,
            key=lambda k: np.corrcoef(
                x[max(0, k) : len(x) + min(0, k)], y[max(0, -k) : len(y) - max(0, k)]
            )[0, 1],
        )
        found.append(best * step * directions[a] if signed else abs(best) * step)
    return float(np.median(found))
