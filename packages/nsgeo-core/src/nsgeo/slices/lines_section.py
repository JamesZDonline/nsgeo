"""A cut's section read from the lines it crosses, not from the slice cube (#215).

A cube cut reads the Slices panel's cube, so it inherits what is meant for map
slices: an amplitude transform (energy, with no wiggle and no polarity), AGC
(which evens out strength), and an interpolation across lines that blends a
dipping reflector into streaks. A lines section is built the way crossline
sections made by hand read best:

* **Signed amplitude.** The slice preset runs without its display steps
  (`DISPLAY_STEPS`: AGC and the amplitude transforms), wherever they sit, and
  every other step keeps its place (`without_display_steps`). Time zero is never
  left out, so the section is on the cube's clock.
* **One column per line.** Where the cut crosses a line (`crossings`, on the
  line's placed trace positions), the column is the mean of the line's traces
  lying within `WINDOW_M` of the cut: within `WINDOW_M / sin(angle)` of the
  crossing along the line, capped at half the line spacing (`window_m`). A
  window with no trace in it takes the nearest trace. Two kept traces either
  side of a trimmed run are never joined, so no crossing is found inside it.
* **A shared smooth gain.** At each time, the RMS amplitude over every trace of
  every line given, smoothed with a `GAIN_SMOOTH_NS` running mean
  (`shared_gain`). Every column is divided by the same gain, so relative
  strength survives, between lines and along them.
* **Blended only for drawing.** The columns are blended linearly, by distance
  along the cut, onto the drawn columns (`blend_columns`); the first and last
  column reach half a line spacing past their crossings, and nothing is drawn
  further out.

Times are resampled onto the section's axis with the cube's own linear rule
(`resample_onto`; `binning.plan_line`), and are blank outside a line's record.

numpy only.
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from nsgeo.slices.frame import ZAxis

#: The steps a lines section leaves out of the slice preset: they change how strength reads
#: (AGC evens it out; the transforms drop the sign), not where reflectors are.
DISPLAY_STEPS: frozenset[str] = frozenset({"gain_agc", "amp_abs", "amp_square", "amp_envelope"})
#: How far from the cut a line's traces are averaged into its column, in metres.
WINDOW_M: float = 0.05
#: The running mean that smooths the shared gain, in ns.
GAIN_SMOOTH_NS: float = 4.0

#: Two crossings of one line closer than this along the cut are one (a cut vertex on the line).
_SAME_POINT_M = 1e-7
#: Slack on segment parameters and window edges, so a point exactly on an end is not lost.
_SLACK = 1e-9


def without_display_steps(
    steps: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """(the steps kept, in order, as copies; the names of the steps left out, in order).

    A display step turned off never ran, so it is dropped and not named as left out.
    """
    kept: list[dict[str, Any]] = []
    left_out: list[str] = []
    for step in steps:
        if step["step"] in DISPLAY_STEPS:
            if step.get("enabled", True):
                left_out.append(str(step["step"]))
        else:
            kept.append(dict(step))
    return kept, left_out


@dataclass(frozen=True)
class Crossing:
    """Where a cut crosses a line."""

    line: int  # index into the tracks given
    distance_m: float  # along the cut
    along_m: float  # along the line's track (`track_along`)
    sin_angle: float  # of the angle between the cut and the line there


def track_along(track: np.ndarray) -> np.ndarray:
    """(n,) the running distance along a line's trace positions, from its first."""
    track = np.asarray(track, dtype=float)
    if track.shape[0] == 0:
        return np.empty(0)
    steps = np.hypot(*np.diff(track, axis=0).T) if track.shape[0] > 1 else np.empty(0)
    return np.concatenate([[0.0], np.cumsum(steps)])


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def crossings(
    path_local: np.ndarray,
    tracks: Sequence[np.ndarray],
    trace_indices: Sequence[np.ndarray | None] | None = None,
) -> list[Crossing]:
    """Every crossing of the cut `path_local` with the lines' `tracks`, sorted along the cut.

    `tracks` are `(n, 2)` trace positions in the cut's frame (grid-local metres),
    one array per line. `trace_indices`, when given, holds each line's original
    trace numbers (`PreparedLine.trace_index`, None for every trace in order):
    two kept traces whose numbers are not consecutive are not joined. A cut
    running along a line, parallel to it, does not cross it.
    """
    path = np.asarray(path_local, dtype=float)
    if path.ndim != 2 or path.shape[0] < 2 or path.shape[1] != 2:
        raise ValueError(f"a cut path needs at least two (x, y) points, got {path.shape}")
    seg_start = path[:-1]
    seg_vec = np.diff(path, axis=0)
    seg_len = np.hypot(seg_vec[:, 0], seg_vec[:, 1])
    seg_from = np.concatenate([[0.0], np.cumsum(seg_len)])[:-1]
    found: list[Crossing] = []
    for line, track in enumerate(tracks):
        q = np.asarray(track, dtype=float)
        if q.shape[0] < 2:
            continue
        along = track_along(q)
        q0 = q[:-1]
        dq = np.diff(q, axis=0)
        dq_len = np.hypot(dq[:, 0], dq[:, 1])
        joined = dq_len > 0.0
        index = None if trace_indices is None else trace_indices[line]
        if index is not None:
            joined &= np.diff(np.asarray(index)) == 1
        for k in range(seg_start.shape[0]):
            if seg_len[k] == 0.0:
                continue
            p0, dp = seg_start[k], seg_vec[k]
            denom = _cross(dp, dq)
            ok = joined & (np.abs(denom) > _SLACK * seg_len[k] * np.maximum(dq_len, 1e-300))
            if not ok.any():
                continue
            rel = q0[ok] - p0
            s = _cross(rel, dq[ok]) / denom[ok]
            t = _cross(rel, dp) / denom[ok]
            hit = (s >= -_SLACK) & (s <= 1.0 + _SLACK) & (t >= -_SLACK) & (t <= 1.0 + _SLACK)
            if not hit.any():
                continue
            rows = np.flatnonzero(ok)[hit]
            s, t = np.clip(s[hit], 0.0, 1.0), np.clip(t[hit], 0.0, 1.0)
            sin = np.abs(denom[rows]) / (seg_len[k] * dq_len[rows])
            for row, sk, tk, sn in zip(rows, s, t, sin):
                found.append(
                    Crossing(
                        line=line,
                        distance_m=float(seg_from[k] + sk * seg_len[k]),
                        along_m=float(along[row] + tk * dq_len[row]),
                        sin_angle=float(min(sn, 1.0)),
                    )
                )
    found.sort(key=lambda c: (c.distance_m, c.line))
    kept: list[Crossing] = []
    for crossing in found:
        if not _seen(kept, crossing):
            kept.append(crossing)
    return kept


def _seen(kept: list[Crossing], crossing: Crossing) -> bool:
    """Whether `kept` (sorted along the cut) already holds this crossing: the same line at the
    same point, found again by the next segment of the cut or of the line."""
    for other in reversed(kept):
        if crossing.distance_m - other.distance_m >= _SAME_POINT_M:
            return False
        if other.line == crossing.line:
            return True
    return False


def window_m(sin_angle: float, spacing_m: float) -> float:
    """How far along the line, either side of a crossing, traces are averaged: `WINDOW_M`
    from the cut (`WINDOW_M / sin_angle`), never more than half the line spacing."""
    cap = spacing_m / 2.0
    if not sin_angle > 0.0:
        return cap
    return min(WINDOW_M / sin_angle, cap)


def resample_onto(data: np.ndarray, t0_ns: float, dt_ns: float, z: ZAxis) -> np.ndarray:
    """(z.nz, n_traces) float32: a line's samples, linear in time onto `z`, as a cube bins
    them (`binning.plan_line`); NaN at levels outside the line's record."""
    data = np.asarray(data, dtype=np.float32)
    n_samples = data.shape[0]
    if n_samples < 2:
        raise ValueError(f"a line needs at least 2 samples, got {n_samples}")
    position = (z.times_ns() - t0_ns) / dt_ns
    index = np.clip(np.floor(position).astype(np.intp), 0, n_samples - 2)
    weight = (position - index).astype(np.float32)[:, None]
    out = data[index] * (1.0 - weight) + data[index + 1] * weight
    outside = (position < -_SLACK) | (position > n_samples - 1 + _SLACK)
    out[outside] = np.nan
    return out.astype(np.float32, copy=False)


def crossing_column(
    resampled: np.ndarray, along: np.ndarray, at_m: float, half_window_m: float
) -> np.ndarray:
    """(nz,) the mean of the traces within `half_window_m` of `at_m` along the line, level by
    level and leaving out blank samples; the nearest trace when the window holds none."""
    along = np.asarray(along, dtype=float)
    near = np.flatnonzero(np.abs(along - at_m) <= half_window_m + _SLACK)
    if near.size == 0:
        near = np.array([int(np.argmin(np.abs(along - at_m)))])
    block = np.asarray(resampled[:, near], dtype=float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a level blank in every trace
        return np.nanmean(block, axis=1)


def shared_gain(
    resampled_lines: Sequence[np.ndarray], dz_ns: float, smooth_ns: float = GAIN_SMOOTH_NS
) -> np.ndarray:
    """(nz,) the RMS amplitude over every finite sample of every line at each level, smoothed
    with a centred running mean of `smooth_ns` (at least one level). 0 where there is none."""
    if not resampled_lines:
        raise ValueError("a shared gain needs at least one line")
    nz = resampled_lines[0].shape[0]
    total = np.zeros(nz)
    count = np.zeros(nz)
    for data in resampled_lines:
        values = np.asarray(data, dtype=float)
        finite = np.isfinite(values)
        total += np.where(finite, values * values, 0.0).sum(axis=1)
        count += finite.sum(axis=1)
    rms = np.sqrt(np.divide(total, count, out=np.zeros(nz), where=count > 0))
    width = max(1, int(round(smooth_ns / dz_ns)))
    width += 1 - width % 2  # odd, so the mean is centred on its level
    if width == 1 or nz == 1:
        return rms
    kernel = np.ones(width)
    return np.convolve(rms, kernel, mode="same") / np.convolve(np.ones(nz), kernel, mode="same")


def _apply_gain(columns: np.ndarray, gain: np.ndarray) -> np.ndarray:
    """Every column divided by the gain; 0 where the gain is 0, blank where the column is."""
    gain = np.asarray(gain, dtype=float)[:, None]
    scaled = np.divide(columns, gain, out=np.zeros_like(columns), where=gain > 0.0)
    scaled[np.isnan(columns)] = np.nan
    return scaled


def blend_columns(
    distances: np.ndarray, columns: np.ndarray, drawn: np.ndarray, reach_m: float
) -> np.ndarray:
    """(nz, n_drawn) float32: the columns at `distances` along the cut, blended linearly onto
    the `drawn` distances. A drawn column within `reach_m` before the first or after the last
    crossing takes that end column; further out it is blank. Columns at one distance are
    averaged first."""
    distances = np.asarray(distances, dtype=float)
    columns = np.asarray(columns, dtype=float)
    drawn = np.asarray(drawn, dtype=float)
    nz = columns.shape[0]
    out = np.full((nz, drawn.size), np.nan, dtype=np.float32)
    if distances.size == 0:
        return out
    order = np.argsort(distances, kind="stable")
    d = distances[order]
    c = columns[:, order]
    starts = np.flatnonzero(np.concatenate([[True], np.diff(d) > _SAME_POINT_M]))
    finite = np.isfinite(c)
    sums = np.add.reduceat(np.where(finite, c, 0.0), starts, axis=1)
    counts = np.add.reduceat(finite.astype(int), starts, axis=1)
    c = np.divide(sums, counts, out=np.full(sums.shape, np.nan), where=counts > 0)
    d = d[starts]
    first, last = d[0], d[-1]
    before = (drawn >= first - reach_m - _SLACK) & (drawn < first)
    after = (drawn > last) & (drawn <= last + reach_m + _SLACK)
    out[:, before] = c[:, :1]
    out[:, after] = c[:, -1:]
    if d.size == 1:
        out[:, np.abs(drawn - first) <= reach_m + _SLACK] = c[:, :1]
        return out
    inside = (drawn >= first) & (drawn <= last)
    at = drawn[inside]
    i = np.clip(np.searchsorted(d, at, side="right") - 1, 0, d.size - 2)
    t = (at - d[i]) / (d[i + 1] - d[i])
    lo, hi = c[:, i], c[:, i + 1]
    with np.errstate(invalid="ignore"):
        mixed = lo * (1.0 - t) + hi * t
    mixed = np.where(t <= 0.0, lo, np.where(t >= 1.0, hi, mixed))
    out[:, inside] = mixed
    return out


@dataclass(frozen=True, eq=False)
class LinesSection:
    """A section read from the lines a cut crosses."""

    values: np.ndarray  # (nz, n_drawn) float32, signed, NaN where nothing is drawn
    crossings: tuple[Crossing, ...]  # sorted along the cut
    crossed: tuple[int, ...]  # the indices of the lines crossed, ascending


def lines_section(
    path_local: np.ndarray,
    drawn_distances: np.ndarray,
    tracks: Sequence[np.ndarray],
    trace_indices: Sequence[np.ndarray | None],
    resampled: Sequence[np.ndarray],
    gain: np.ndarray,
    spacing_m: float,
) -> LinesSection:
    """The section along `path_local` from the lines given, drawn at `drawn_distances`.

    For each line: its placed trace positions in the cut's frame (`tracks`), its
    original trace numbers (`trace_indices`, None for every trace) and its
    samples already resampled onto the section's axis (`resampled`, `(nz, n)`).
    `gain` is the shared gain (`shared_gain`), and `spacing_m` the grid's line
    spacing, which caps the window and sets how far the end columns reach. A
    cut that crosses no line gives a blank section and no crossings.
    """
    if not resampled:
        raise ValueError("a lines section needs at least one line")
    found = crossings(path_local, tracks, trace_indices)
    nz = resampled[0].shape[0]
    columns = np.empty((nz, len(found)))
    alongs: dict[int, np.ndarray] = {}
    for j, crossing in enumerate(found):
        along = alongs.get(crossing.line)
        if along is None:
            along = alongs[crossing.line] = track_along(tracks[crossing.line])
        columns[:, j] = crossing_column(
            resampled[crossing.line],
            along,
            crossing.along_m,
            window_m(crossing.sin_angle, spacing_m),
        )
    columns = _apply_gain(columns, gain)
    values = blend_columns(
        np.array([c.distance_m for c in found]), columns, drawn_distances, spacing_m / 2.0
    )
    return LinesSection(
        values=values,
        crossings=tuple(found),
        crossed=tuple(sorted({c.line for c in found})),
    )
