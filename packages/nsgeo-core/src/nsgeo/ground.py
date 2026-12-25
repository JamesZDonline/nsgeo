"""Working the ground under each trace out: sampling, filling and smoothing.

Numpy only, and it never sees a raster file: whoever reads one hands the core a
function that returns heights at points (`RasterReader`). What is stored from
the result is `nsgeo.elevation`'s.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

import numpy as np

from nsgeo.elevation import GPS, UNITS, ElevationSetting
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.geometry.track import TrackFix, TrackPlacement
from nsgeo.io.dzg import RTK_FIXED
from nsgeo.model.survey import Line

__all__ = [
    "GPS_REACH_M",
    "GroundRead",
    "RASTER_REACH_M",
    "RasterReader",
    "bilinear",
    "gps_problem",
    "nearest_within",
    "read_grounds",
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
#: GPS ground that fills other traces is thinned to one source this often.
_SOURCE_STEP_M = 0.05

#: (n, 2) points, their CRS and the fill distance -> heights in the raster's own unit
#: (NaN where none) and which of them came from a neighboring cell.
RasterReader = Callable[[np.ndarray, str, float], "tuple[np.ndarray, np.ndarray]"]


@dataclass(frozen=True, eq=False)
class GroundRead:
    """One line's ground as read, one value per trace."""

    values: np.ndarray  # smoothed, meters; NaN where the trace has none
    filled: np.ndarray  # bool: the ground is a neighbor's

    @property
    def covered(self) -> bool:
        """Some trace has a ground."""
        return bool(np.isfinite(self.values).any())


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


def _nothing(n_traces: int) -> GroundRead:
    return GroundRead(np.full(n_traces, np.nan), np.zeros(n_traces, dtype=bool))


def _positions(line: Line, frames: Mapping[str, Grid]) -> np.ndarray | None:
    """The line's traces in its CRS, or None for a line with no distance axis."""
    try:
        return line.trace_coords(frames)
    except ValueError:
        return None


def _running_length(xy: np.ndarray) -> np.ndarray:
    """Metres along the placed traces: what smoothing measures by, carries included."""
    steps = np.hypot(*np.diff(xy, axis=0).T)
    return np.concatenate([[0.0], np.cumsum(steps)])[: len(xy)]


def _altitudes(placement: TrackPlacement, n_traces: int) -> list[TrackFix]:
    """The fixes whose altitude is used: RTK-fixed ones, because others can be
    wrong by meters vertically."""
    return [
        f
        for f in placement.fixes
        if f.quality == RTK_FIXED
        and f.alt_m is not None
        and np.isfinite(f.alt_m)
        and 0 <= f.trace < n_traces
    ]


def gps_problem(lines: Iterable[Line]) -> str:
    """Why GPS altitude cannot give these lines a ground; "" when it can."""
    tracks = [(ln.placement, ln.n_traces) for ln in lines]
    counts = [len(_altitudes(p, n)) for p, n in tracks if isinstance(p, TrackPlacement)]
    if not counts:
        return "no GPS lines on this grid"
    if max(counts) < 2:
        return "no line has two or more RTK-fixed altitudes"
    return ""


def read_grounds(
    lines: Mapping[str, Line],
    frames: Mapping[str, Grid],
    setting: ElevationSetting,
    raster: RasterReader | None = None,
) -> dict[str, GroundRead]:
    """The ground under every trace of one grid's `lines`, by line key.

    From `raster` or from GPS altitude, as `setting.source` says. A line with
    no distance axis gets none.
    """
    if setting.source == GPS:
        return _gps_grounds(lines, frames, setting)
    if raster is None:
        raise ValueError("a raster setting needs a raster reader")
    out = {}
    for key, line in lines.items():
        xy = _positions(line, frames)
        if xy is None:
            out[key] = _nothing(line.n_traces)
            continue
        placement = line.placement
        if isinstance(placement, GridPlacement):
            crs = frames[placement.grid_id].crs
        else:
            assert isinstance(placement, TrackPlacement)
            crs = placement.crs
        heights, filled = raster(xy, crs, setting.fill_m)
        meters = np.asarray(heights, dtype=float) * UNITS[setting.unit]
        values = smooth_ground(_running_length(xy), meters, RASTER_REACH_M)
        out[key] = GroundRead(values, np.asarray(filled, dtype=bool) & np.isfinite(values))
    return out


def _own_gps_ground(
    line: Line, xy: np.ndarray, setting: ElevationSetting
) -> tuple[np.ndarray, np.ndarray]:
    """A GPS line's ground from its own altitudes, smoothed, and which of its
    traces lie in a long dropout: between its first and last altitude, and
    farther than the fill distance along the walk from every one."""
    values = np.full(line.n_traces, np.nan)
    dropout = np.zeros(line.n_traces, dtype=bool)
    placement = line.placement
    if not isinstance(placement, TrackPlacement):
        return values, dropout
    fixes = _altitudes(placement, line.n_traces)
    if not fixes:
        return values, dropout
    # A fix belongs where it was recorded; a trace's ground to where it is placed.
    at = placement.walked(line.n_traces, line.header)[[f.trace for f in fixes]]
    placed = placement.distance_along(line.n_traces, line.header)
    after = np.clip(np.searchsorted(at, placed), 0, at.size - 1)
    nearest = np.minimum(np.abs(placed - at[after]), np.abs(placed - at[np.maximum(after - 1, 0)]))
    between = (placed >= at[0] - 1e-9) & (placed <= at[-1] + 1e-9)
    near = nearest <= setting.fill_m + 1e-9
    own = between & near
    altitude = np.array([f.alt_m for f in fixes], dtype=float) - setting.antenna_m
    values[own] = np.interp(placed[own], at, altitude)
    return smooth_ground(_running_length(xy), values, GPS_REACH_M), between & ~near


def _gps_grounds(
    lines: Mapping[str, Line], frames: Mapping[str, Grid], setting: ElevationSetting
) -> dict[str, GroundRead]:
    """Each line's own GPS ground, then every other trace from the nearest of
    that ground within the fill distance, not smoothed again."""
    placed = {}
    sources = {}  # line key -> (xy, heights) of its own ground, thinned
    for key, line in lines.items():
        xy = _positions(line, frames)
        if xy is None:
            continue
        values, dropout = _own_gps_ground(line, xy, setting)
        placed[key] = (xy, values, dropout)
        known = np.flatnonzero(np.isfinite(values))
        step = np.floor(_running_length(xy)[known] / _SOURCE_STEP_M)
        kept = known[np.unique(step, return_index=True)[1]]
        sources[key] = (xy[kept], values[kept])
    out = {key: _nothing(line.n_traces) for key, line in lines.items()}
    for key, (xy, values, dropout) in placed.items():
        filled = np.zeros(values.size, dtype=bool)
        missing = ~np.isfinite(values)
        # A long dropout gets no ground invented from the line's own ends, only
        # what other lines measured there.
        for traces, skip in ((missing & ~dropout, None), (missing & dropout, key)):
            use = [v for k, v in sources.items() if k != skip]
            if not traces.any() or not use:
                continue
            found = nearest_within(
                xy[traces],
                np.concatenate([p for p, _ in use]),
                np.concatenate([h for _, h in use]),
                setting.fill_m,
            )
            values[traces] = found
            filled[traces] = np.isfinite(found)
        out[key] = GroundRead(values, filled)
    return out
