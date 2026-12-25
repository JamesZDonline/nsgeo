"""Working the ground under each trace out: sampling, filling and smoothing.

Numpy only, and it never sees a raster file: whoever reads one hands the core
plain numbers. What is stored from the result is `nsgeo.elevation`'s.
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "GPS_REACH_M",
    "RASTER_REACH_M",
    "bilinear",
    "nearest_within",
    "smooth_ground",
]

#: How far either side of a trace the smoothing fit reaches, in meters: GPS
#: altitude is noisier than a raster, so it reaches farther.
RASTER_REACH_M = 1.0
GPS_REACH_M = 2.0

#: The smoothing fit is worked out this often along a line and joined by
#: straight lines between.
_STEP_M = 0.1
#: How many points `nearest_within` searches for at once.
_CHUNK = 512


def bilinear(cells: np.ndarray, cols: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """The raster `cells` at points given in cells, 0 at the center of the first.

    A weighted blend of the four cell centers around each point. NaN where the
    cell the point lies in has no data (NaN) or the point is outside the
    raster; another of the four without data leaves its share to the rest.
    """
    cells = np.asarray(cells, dtype=float)
    cols = np.asarray(cols, dtype=float)
    rows = np.asarray(rows, dtype=float)
    n_rows, n_cols = cells.shape
    inside = (cols >= -0.5) & (cols < n_cols - 0.5) & (rows >= -0.5) & (rows < n_rows - 0.5)
    out = np.full(cols.shape, np.nan)
    col, row = cols[inside], rows[inside]
    own = cells[np.floor(row + 0.5).astype(int), np.floor(col + 0.5).astype(int)]
    left, top = np.floor(col).astype(int), np.floor(row).astype(int)
    fx, fy = col - left, row - top
    total = np.zeros(col.size)
    weights = np.zeros(col.size)
    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        c, r = left + dx, top + dy
        held = (c >= 0) & (c < n_cols) & (r >= 0) & (r < n_rows)
        value = np.where(held, cells[np.clip(r, 0, n_rows - 1), np.clip(c, 0, n_cols - 1)], np.nan)
        good = np.isfinite(value)
        w = np.where(good, (fx if dx else 1.0 - fx) * (fy if dy else 1.0 - fy), 0.0)
        total += w * np.where(good, value, 0.0)
        weights += w
    # The own cell is one of the four with at least a quarter of the weight, so
    # wherever it has data there is something to divide by.
    good = np.isfinite(own)
    out[inside] = np.where(good, total / np.where(good, weights, 1.0), np.nan)
    return out


def nearest_within(
    points: np.ndarray, sources: np.ndarray, values: np.ndarray, limit_m: float
) -> np.ndarray:
    """For each of `points` (n, 2), the value of the nearest of `sources`
    (m, 2), or NaN when none is within `limit_m`."""
    points = np.asarray(points, dtype=float)
    sources = np.asarray(sources, dtype=float)
    values = np.asarray(values, dtype=float)
    out = np.full(len(points), np.nan)
    limit = limit_m + 1e-9  # a source exactly at the limit counts
    for start in range(0, len(points), _CHUNK):
        chunk = points[start : start + _CHUNK]
        here = np.flatnonzero(np.isfinite(chunk).all(axis=1))
        if not here.size:
            continue
        chunk = chunk[here]
        low, high = chunk.min(axis=0) - limit, chunk.max(axis=0) + limit
        near = np.flatnonzero(((sources >= low) & (sources <= high)).all(axis=1))
        if not near.size:
            continue
        dx = chunk[:, None, 0] - sources[None, near, 0]
        dy = chunk[:, None, 1] - sources[None, near, 1]
        distance = dx * dx + dy * dy
        best = np.argmin(distance, axis=1)
        within = distance[np.arange(here.size), best] <= limit * limit
        out[start + here[within]] = values[near[best[within]]]
    return out


def smooth_ground(distance_m: np.ndarray, ground_m: np.ndarray, reach_m: float) -> np.ndarray:
    """The ground along a line, smoothed: at each trace, the value of a straight
    line fitted to the ground within `reach_m` either side, weighted toward the
    trace. A steady slope stays exact, up to both ends. NaN stays NaN and takes
    no part.
    """
    distance = np.asarray(distance_m, dtype=float)
    ground = np.asarray(ground_m, dtype=float)
    out = np.full(ground.shape, np.nan)
    known = np.isfinite(ground) & np.isfinite(distance)
    if not known.any():
        return out
    order = np.argsort(distance[known], kind="stable")
    at, g = distance[known][order], ground[known][order]
    points = np.append(np.arange(at[0], at[-1], _STEP_M), at[-1])
    first = np.searchsorted(at, points - reach_m, side="right")
    last = np.searchsorted(at, points + reach_m, side="left")
    values = np.full(points.size, np.nan)
    for i in np.flatnonzero(last > first):
        u = at[first[i] : last[i]] - points[i]
        near = g[first[i] : last[i]]
        w = (1.0 - np.abs(u / reach_m) ** 3) ** 3
        sw, su, suu = w.sum(), (w * u).sum(), (w * u * u).sum()
        sg, sug = (w * near).sum(), (w * u * near).sum()
        det = sw * suu - su * su
        values[i] = sg / sw if det <= 1e-9 * sw * sw else (suu * sg - su * sug) / det
    used = np.isfinite(values)
    out[known] = np.interp(distance[known], points[used], values[used])
    return out
