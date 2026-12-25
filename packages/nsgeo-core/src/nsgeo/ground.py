"""Working the ground under each trace out: sampling, filling, smoothing and slope.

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
    "Agreement",
    "DISAGREE_M",
    "GPS_REACH_M",
    "GroundRead",
    "RASTER_REACH_M",
    "RasterReader",
    "SLOPE_SPAN_M",
    "STEEP",
    "SteepStretch",
    "bilinear",
    "compare_sources",
    "gps_problem",
    "nearest_within",
    "read_grounds",
    "smooth_ground",
    "steep_stretches",
]

#: How far either side of a trace the smoothing fit reaches, in meters: GPS
#: altitude is noisier than a raster, so it reaches farther.
RASTER_REACH_M = 1.0
GPS_REACH_M = 2.0

#: A gradient above this is steep: hanging traces from it is no longer close.
STEEP = 0.10
#: The slope is measured over about this far, so noise is not read as slope.
SLOPE_SPAN_M = 3.0
#: Two sources whose median difference is above this do not agree.
DISAGREE_M = 0.25

#: The slope is worked out this often along a line, from ground thinned to one
#: source per `_SLOPE_SOURCE_M`; steep parts closer than `_JOIN_M` are one.
_SLOPE_STEP_M = 0.5
_SLOPE_SOURCE_M = 0.1
#: A direction the ground around a point spreads in by less than this (root
#: mean square) is not fitted: the slope across it is not measured.
_SLOPE_SPREAD_M = 0.1
_JOIN_M = 1.0
#: The fewest traces two sources are compared over.
_COMPARE_MIN = 10

#: The smoothing fit is worked out this often along a line and joined by
#: straight lines between.
_STEP_M = 0.1
#: How many points `nearest_within` searches for at once. A chunk's points and
#: the sources near them are all paired up, so a small one keeps that table short.
_CHUNK = 128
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
        # Squared in place: the fewer large arrays made, the quicker the search.
        distance = chunk[:, None, 0] - sources[near, 0]
        distance *= distance
        dy = chunk[:, None, 1] - sources[near, 1]
        dy *= dy
        distance += dy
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


@dataclass(frozen=True)
class SteepStretch:
    """One steep part of a line: where it starts and ends, in the line's own
    meters, and the steepest gradient found in it."""

    first_m: float
    last_m: float
    steepest: float


def steep_stretches(
    xy: Mapping[str, np.ndarray],
    ground: Mapping[str, np.ndarray],
    along_m: Mapping[str, np.ndarray],
    *,
    spacing_m: float,
    gaps: Mapping[str, np.ndarray] | None = None,
) -> dict[str, tuple[SteepStretch, ...]]:
    """Where each line of a grid is steeper than `STEEP`, by line key; a line
    with no steep part is not listed.

    `xy` (n, 2), `ground` and `along_m` are by trace. The slope at a point is
    that of a plane fitted to all the grid's ground around it, so it counts
    between lines as well as along them; a line with no neighbor gives the slope
    along it. The radius is half `SLOPE_SPAN_M`, or 1.25 line spacings where
    that is more.

    `gaps` are each line's gap flags, one per step between traces: a gap has no
    slope, not even at a trace inside it, and always parts two stretches.
    A caller holding `Line` objects passes each line's `gap_flags()`; a line
    without flags has no gaps.
    """
    radius = max(SLOPE_SPAN_M / 2.0, 1.25 * spacing_m)
    known = [np.isfinite(ground[key]) for key in xy]
    points = np.concatenate([xy[key][k] for key, k in zip(xy, known)] or [np.zeros((0, 2))])
    heights = np.concatenate([ground[key][k] for key, k in zip(xy, known)] or [np.zeros(0)])
    if not heights.size:
        return {}
    kept = np.unique(np.floor(points / _SLOPE_SOURCE_M), axis=0, return_index=True)[1]
    points, heights = points[kept], heights[kept]
    out = {}
    for key in xy:
        order = np.argsort(along_m[key], kind="stable")
        if not order.size:
            continue
        flags = (gaps or {}).get(key, np.zeros(order.size - 1, dtype=bool))
        part = np.concatenate([[0], np.cumsum(flags)])[order]
        found: list[SteepStretch] = []
        runs = np.split(order, np.flatnonzero(np.diff(part)) + 1)
        for n, run in enumerate(runs):
            if run.size == 1 and 0 < n < len(runs) - 1:
                continue
            found += _steep_in_run(run, xy[key], ground[key], along_m[key], points, heights, radius)
        if found:
            out[key] = tuple(found)
    return out


def _steep_in_run(
    run: np.ndarray,
    xy: np.ndarray,
    ground: np.ndarray,
    along_m: np.ndarray,
    points: np.ndarray,
    heights: np.ndarray,
    radius: float,
) -> list[SteepStretch]:
    """The steep stretches of the traces `run`, in order along the line and with
    no gap between them."""
    along = np.asarray(along_m, dtype=float)[run]
    count = np.ceil((along[-1] - along[0]) / _SLOPE_STEP_M)
    samples = np.append(along[0] + _SLOPE_STEP_M * np.arange(count), along[-1])
    # The trace at or before each sample stands for it.
    traces = run[np.searchsorted(along, samples + 1e-9, side="right") - 1]
    found: list[SteepStretch] = []
    for metres, i in zip(samples.tolist(), traces.tolist()):
        if not np.isfinite(ground[i]):
            continue
        slope = _slope_at(xy[i], points, heights, radius)
        if slope <= STEEP:
            continue
        if found and metres - found[-1].last_m < _JOIN_M - 1e-9:
            last = found[-1]
            found[-1] = SteepStretch(last.first_m, metres, max(last.steepest, slope))
        else:
            found.append(SteepStretch(metres, metres, slope))
    return found


def _slope_at(at: np.ndarray, points: np.ndarray, heights: np.ndarray, radius: float) -> float:
    """The gradient of the plane fitted to the ground within `radius` of `at`."""
    offset = points - at
    near = np.flatnonzero((offset * offset).sum(axis=1) <= radius * radius)
    if near.size < 2:
        return 0.0
    # The plane through centered points, one principal direction at a time. Only
    # directions the points really spread in are fitted, so a lone line gives the
    # slope along it: across its few centimeters of GPS wander there is only noise.
    spread = offset[near] - offset[near].mean(axis=0)
    u, sizes, _ = np.linalg.svd(spread, full_matrices=False)
    used = sizes / np.sqrt(near.size) >= _SLOPE_SPREAD_M
    rise = u[:, used].T @ (heights[near] - heights[near].mean())
    return float(np.linalg.norm(rise / sizes[used]))


@dataclass(frozen=True)
class Agreement:
    """How GPS altitude reads against a raster: the median of GPS minus raster,
    the median distance from that median, and how many traces were compared."""

    median_m: float
    spread_m: float
    n: int


def compare_sources(
    gps: Mapping[str, GroundRead], raster: Mapping[str, GroundRead]
) -> Agreement | None:
    """GPS minus raster over the traces where both have a ground of their own,
    or None with fewer than 10 of them."""
    differences = [np.zeros(0)]
    for key in gps.keys() & raster.keys():
        a, b = gps[key], raster[key]
        use = np.isfinite(a.values) & np.isfinite(b.values) & ~a.filled & ~b.filled
        differences.append(a.values[use] - b.values[use])
    difference = np.concatenate(differences)
    if difference.size < _COMPARE_MIN:
        return None
    median = float(np.median(difference))
    spread = float(np.median(np.abs(difference - median)))
    return Agreement(median, spread, int(difference.size))
