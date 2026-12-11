"""Measure the destagger a grid's lines share, from the lines themselves.

Stagger is a position error that alternates from line to line: lines walked one
way sit a little behind where they were recorded, lines walked back a little
ahead, so anything sharp zig-zags. A line compared with its neighbours walked
the other way (the mean of the two beside it) shows that disagreement; half of
it, with its sign changed, is the destagger every line needs. Because the
comparison is against the neighbours' mean, a feature running across the lines
at an angle, or a baseline that is not square, cancels and is never "corrected".

Each axis of a grid is measured as its own set of lines (design C11), and on
each axis tape lines and GPS lines are measured apart: their lags differ, and a
line's neighbours are the nearest lines of its own kind (M17c Plan B, spec §4.4).
A line is read on its grid's ruler (`RuledLine`), which the caller builds at
`travel_shift = 0`: the destagger already set on a line is ignored (C1), so the
result is a full value, and pressing Measure twice gives the same numbers.

Nothing is read across a break: a carry, or a step that skips trimmed traces.
Each stretch between breaks is profiled as a line of its own and loses its own
ends (`profiles.line_profiles`).

A magnetometer traverse (`MagLine`, M19b Plan B) is measured by the same steps: its
readings are one row in place of time bins, with no time window and a weight of 1, and
missing readings are breaks. `measure_mag` measures traverses with the magnetometer's
`Tuning`; the two kinds of input are never mixed.

A grid value that cannot be measured says why instead of guessing (C10), and a
line that cannot be measured keeps the reason that stopped it. Lines clearly off
on their own then get their own value, and lines that change partway along or
match nothing are named and left at the grid value (`per_line`, design 7.4).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from typing import Callable

import numpy as np

from nsgeo.destagger.per_line import per_line_values
from nsgeo.destagger.prepare import EnvelopeBins
from nsgeo.destagger.profiles import (
    PAIR_LAG_FACTOR,
    STEP_M,
    along_axis,
    bin_medians,
    grid_peak,
    line_curves,
    neighbour_indices,
    pair_curves,
    search_range_m,
    time_window,
    usable_m,
)
from nsgeo.destagger.tuning import GPR_TUNING, MAG_TUNING, Tuning
from nsgeo.geometry import RuledLine
from nsgeo.io.header import RadarHeader

__all__ = [
    "AxisResult",
    "DestaggerResult",
    "LineResult",
    "LineStatus",
    "MagLine",
    "MeasureLine",
    "MeasureStopped",
    "measure_destagger",
    "measure_mag",
    "one_way_result",
]

BOOTSTRAP = 300
MIN_USABLE_M = 2.0
MIN_LINES = 4
TIME_TOLERANCE = 1e-6

NO_DISTANCE = "no distance axis (recorded on a timer)"
TOO_SHORT = "too short to measure"
TIME_SETTINGS = "recorded with different time settings from the rest of the grid"
NO_NEIGHBOUR = "no line walked the other way beside it"
ONE_WAY = "every line was walked the same way, so there is no stagger to measure"
TOO_FEW = "too few lines walked in opposite directions to measure"
UNCLEAR = "no clear match between lines walked in opposite directions"
AXIS_FAILED = "its grid's value could not be measured"
NO_LINES = "none of the grid's lines could be measured"


class LineStatus(Enum):
    GRID = "grid value"
    OWN = "own value"
    CHANGES = "changes partway along"
    NO_MATCH = "no clear match"
    NOT_MEASURED = "not measured"


TAPE = "tape"
GPS = "gps"


@dataclass(frozen=True)
class MeasureLine:
    key: str
    bins: EnvelopeBins
    #: The line on its grid's ruler at travel_shift 0 (C1), one place per original trace.
    #: A GPS line's is built with Even off as well, so it keeps the projected distance and
    #: its carries whatever its Spacing: `replace(line, placement=replace(placement,
    #: travel_shift=0.0, even=False)).ruled(grid)`.
    ruled: RuledLine
    header: RadarHeader
    #: Original trace number of each column of `bins`, when traces were trimmed out of the
    #: line; None means every trace. Trimmed traces have no distance and measure nothing.
    trace_index: np.ndarray | None = None
    kind: str = TAPE  # TAPE or GPS: the kinds are measured apart

    def __post_init__(self) -> None:
        if self.kind not in (TAPE, GPS):
            raise ValueError(f"{self.key}: kind must be {TAPE!r} or {GPS!r}, not {self.kind!r}")
        n = self.ruled.distance.size
        columns = self.bins.data.shape[1]
        if self.trace_index is None:
            if columns != n:
                raise ValueError(f"{self.key}: {columns} columns for {n} traces on the ruler")
        else:
            numbers = np.asarray(self.trace_index)
            if numbers.shape != (columns,) or (
                numbers.size and (numbers.min() < 0 or numbers.max() >= n)
            ):
                raise ValueError(f"{self.key}: trace_index does not match its {n} traces")

    def along(self) -> np.ndarray:
        """Each column's metres on the ruler."""
        if self.trace_index is None:
            return self.ruled.distance
        return self.ruled.distance[np.asarray(self.trace_index, dtype=int)]

    def breaks(self) -> np.ndarray:
        """(columns - 1,) True where the step to the next column is a break: a carry lies
        between their original traces, or trimmed traces were skipped."""
        if self.trace_index is None:
            return self.ruled.carries.copy()
        numbers = np.asarray(self.trace_index, dtype=int)
        carried = np.concatenate(([0], np.cumsum(self.ruled.carries)))
        return (np.diff(numbers) > 1) | (np.diff(carried[numbers]) > 0)


@dataclass(frozen=True, eq=False)
class MagLine:
    """One magnetometer traverse to measure. Equality is identity: it holds arrays.

    `readings` (n,) are in walked order, NaN where missing; `ruled` is the traverse on its
    grid's ruler at travel_shift 0 (C1), one place per reading. Traverses are placed like
    tape lines and measured as one group per axis, so `kind` is always TAPE.
    """

    key: str
    readings: np.ndarray
    ruled: RuledLine

    def __post_init__(self) -> None:
        readings = np.asarray(self.readings, dtype=float)
        places = self.ruled.distance.size
        if readings.ndim != 1 or readings.size != places:
            raise ValueError(
                f"{self.key}: {readings.size} readings for {places} places on the ruler"
            )
        object.__setattr__(self, "readings", readings)

    @property
    def kind(self) -> str:
        return TAPE

    def _kept(self) -> np.ndarray:
        """Indices of the readings that are not missing."""
        return np.flatnonzero(np.isfinite(self.readings))

    def along(self) -> np.ndarray:
        """The ruler metres of the readings that are not missing."""
        return self.ruled.distance[self._kept()]

    def breaks(self) -> np.ndarray:
        """(k - 1,) over the k readings kept, True where missing readings were skipped (or a
        carry lies between two kept readings)."""
        kept = self._kept()
        carried = np.concatenate(([0], np.cumsum(self.ruled.carries)))
        return (np.diff(kept) > 1) | (np.diff(carried[kept]) > 0)

    def columns(self) -> np.ndarray:
        """(1, k): the readings kept, as one row of a line's data."""
        return self.readings[self._kept()][None, :]


@dataclass(frozen=True)
class LineResult:
    key: str
    axis: str
    status: LineStatus
    destagger: float | None  # None exactly when NOT_MEASURED
    reason: str = ""  # set for NOT_MEASURED


@dataclass(frozen=True)
class AxisResult:
    axis: str
    destagger: float | None  # None when the grid value could not be measured (C10)
    spread_m: float  # half the width of the 95% bootstrap interval; nan when destagger is None
    lines_used: int  # lines with an opposite-direction neighbour that were measured
    reason: str = ""  # ONE_WAY, TOO_FEW or UNCLEAR when destagger is None
    kind: str = TAPE  # the kind of line this value is for


@dataclass(frozen=True)
class DestaggerResult:
    #: One per (axis, kind) present among the lines, by axis, tape before GPS.
    axes: dict[tuple[str, str], AxisResult]
    lines: dict[str, LineResult]  # one per input line


def _groups(keys: set[tuple[str, str]]) -> list[tuple[str, str]]:
    """(axis, kind) in summary order: by axis, tape lines first."""
    return sorted(keys, key=lambda g: (g[0], g[1] != TAPE, g[1]))


class MeasureStopped(Exception):
    """`should_stop` returned True."""


def measure_destagger(
    lines: Sequence[MeasureLine],
    should_stop: Callable[[], bool] = lambda: False,
    tuning: Tuning = GPR_TUNING,
) -> DestaggerResult:
    """The grid value for each axis and kind among `lines`, and a result for every line,
    measured with `tuning`'s numbers. Radar lines only: traverses go to `measure_mag`."""
    if any(isinstance(ln, MagLine) for ln in lines):
        raise TypeError("measure_destagger measures radar lines; use measure_mag for traverses")
    return _measure_groups(lines, should_stop, tuning)


def measure_mag(
    lines: Sequence[MagLine],
    should_stop: Callable[[], bool] = lambda: False,
    tuning: Tuning = MAG_TUNING,
) -> DestaggerResult:
    """`measure_destagger` for magnetometer traverses, with the magnetometer's `tuning`."""
    if not all(isinstance(ln, MagLine) for ln in lines):
        raise TypeError("measure_mag measures MagLines only; use measure_destagger for radar")
    return _measure_groups(lines, should_stop, tuning)


def _measure_groups(
    lines: Sequence[MeasureLine] | Sequence[MagLine],
    should_stop: Callable[[], bool],
    tuning: Tuning,
) -> DestaggerResult:
    """Each (axis, kind) group of `lines` measured on its own."""
    axes: dict[tuple[str, str], AxisResult] = {}
    results: dict[str, LineResult] = {}
    for axis, kind in _groups({(ln.ruled.axis, ln.kind) for ln in lines}):
        group = [ln for ln in lines if (ln.ruled.axis, ln.kind) == (axis, kind)]
        axes[(axis, kind)], axis_lines = _measure_axis(axis, kind, group, should_stop, tuning)
        results.update(axis_lines)
    return DestaggerResult(axes, {ln.key: results[ln.key] for ln in lines})


def one_way_result(runs: Mapping[str, tuple[str, str, int]]) -> DestaggerResult | None:
    """What `measure_destagger` gives when no axis and kind among the lines was walked
    both ways, worked out from each line's (axis, kind, direction) alone, so no line need
    be read; None when some group was, and the lines must be read and measured.

    With every line of a group walked the same way, no line has one walked the other
    way beside it: each is NO_NEIGHBOUR and the group ONE_WAY (TOO_FEW for a lone line),
    whatever its data. Reading the files could only name lines that are also too
    short, unreadable or recorded differently, on a grid where nothing can be measured.
    """
    axes: dict[tuple[str, str], AxisResult] = {}
    results: dict[str, LineResult] = {}
    for axis, kind in _groups({(a, k) for a, k, _ in runs.values()}):
        group = [key for key, (a, k, _) in runs.items() if (a, k) == (axis, kind)]
        if len({runs[key][2] for key in group}) > 1:
            return None
        reason = ONE_WAY if len(group) >= 2 else TOO_FEW
        axes[(axis, kind)] = AxisResult(axis, None, math.nan, 0, reason, kind)
        for key in group:
            results[key] = LineResult(key, axis, LineStatus.NOT_MEASURED, None, NO_NEIGHBOUR)
    return DestaggerResult(axes, {key: results[key] for key in runs})


def _check(should_stop: Callable[[], bool]) -> None:
    if should_stop():
        raise MeasureStopped()


def _common_time_settings(lines: Sequence[MeasureLine]) -> tuple[float, float]:
    """The most common (dt_ns, t0_ns) among `lines`; the first seen wins a tie."""

    def same(a: MeasureLine, b: MeasureLine) -> bool:
        return (
            abs(a.bins.dt_ns - b.bins.dt_ns) <= TIME_TOLERANCE
            and abs(a.bins.t0_ns - b.bins.t0_ns) <= TIME_TOLERANCE
        )

    best = max(lines, key=lambda a: sum(same(a, b) for b in lines))
    return best.bins.dt_ns, best.bins.t0_ns


def _times_match(line: MeasureLine, common: tuple[float, float]) -> bool:
    dt, t0 = common
    return (
        abs(line.bins.dt_ns - dt) <= TIME_TOLERANCE and abs(line.bins.t0_ns - t0) <= TIME_TOLERANCE
    )


def _weighted(
    lines: Sequence[MeasureLine | MagLine],
) -> tuple[list[np.ndarray], np.ndarray, np.ndarray]:
    """Each line's data, the per-bin gain and the bins to measure. Radar lines are cut to
    the fewest bins, gained by each bin's median and windowed in time; a traverse is one
    row of readings, with a gain of 1 and nothing to window. A group is all one kind."""
    radar = [ln for ln in lines if isinstance(ln, MeasureLine)]
    if not radar:
        return [ln.columns() for ln in lines if isinstance(ln, MagLine)], np.ones(1), np.arange(1)
    n_bins = min(ln.bins.data.shape[0] for ln in radar)
    datas = [ln.bins.data[:n_bins] for ln in radar]
    cut = [replace(ln.bins, data=d) for ln, d in zip(radar, datas)]
    medians = bin_medians(cut)
    return datas, medians, time_window(cut[0].t_ns, medians)


def _measure_axis(
    axis: str,
    kind: str,
    group: Sequence[MeasureLine | MagLine],
    should_stop: Callable[[], bool],
    tuning: Tuning = GPR_TUNING,
) -> tuple[AxisResult, dict[str, LineResult]]:
    """One axis's lines of one kind: all radar lines or all traverses."""
    out: dict[str, LineResult] = {}
    # The same lines in any order give the same numbers: the bootstrap resamples
    # curve rows, so the rows are always in offset order.
    group = sorted(group, key=lambda ln: (ln.ruled.offset, ln.key))

    def exclude(line: MeasureLine | MagLine, reason: str) -> None:
        out[line.key] = LineResult(line.key, axis, LineStatus.NOT_MEASURED, None, reason)

    # Exclusions, in order: no distance axis, other time settings, too short, no neighbour.
    # A GPS line has positions without a wheel, so only a tape line needs one; a traverse
    # always has its distance, and has no time settings to compare.
    remaining: list[MeasureLine | MagLine] = []
    for line in group:
        _check(should_stop)
        if isinstance(line, MagLine) or line.kind != TAPE or line.header.traces_per_metre > 0:
            remaining.append(line)
        else:
            exclude(line, NO_DISTANCE)
    if remaining:
        radar = [ln for ln in remaining if isinstance(ln, MeasureLine)]
        common = _common_time_settings(radar) if radar else (0.0, 0.0)
        kept: list[MeasureLine | MagLine] = []
        for line in remaining:
            _check(should_stop)
            if isinstance(line, MagLine) or _times_match(line, common):
                kept.append(line)
            else:
                exclude(line, TIME_SETTINGS)
        remaining = kept
    alongs: dict[str, np.ndarray] = {}
    breaks: dict[str, np.ndarray] = {}
    kept = []
    for line in remaining:
        _check(should_stop)
        # Each kept column at the metre its original trace stands at on the ruler.
        along = line.along()
        cuts = line.breaks()
        if along.size == 0 or usable_m(along, cuts, tuning) < MIN_USABLE_M:
            exclude(line, TOO_SHORT)
        else:
            alongs[line.key] = along
            breaks[line.key] = cuts
            kept.append(line)
    remaining = kept

    by_offset = sorted(range(len(remaining)), key=lambda i: remaining[i].ruled.offset)
    directions = [ln.ruled.direction for ln in remaining]
    neighbours = neighbour_indices(by_offset, directions)
    for i, line in enumerate(remaining):
        _check(should_stop)
        if i not in neighbours:
            exclude(line, NO_NEIGHBOUR)
    measured = [remaining[i] for i in sorted(neighbours)]

    def failed(reason: str) -> tuple[AxisResult, dict[str, LineResult]]:
        for line in measured:
            exclude(line, AXIS_FAILED)
        return AxisResult(axis, None, math.nan, len(measured), reason, kind), out

    if not remaining:  # every line was excluded above, each with its own reason
        return failed(NO_LINES)
    if not measured:
        return failed(ONE_WAY if len(remaining) >= 2 else TOO_FEW)
    if len(measured) < MIN_LINES:
        return failed(TOO_FEW)

    # Re-index over the measured lines only (a line with no neighbour is nobody's neighbour).
    local_dirs = [ln.ruled.direction for ln in measured]
    local_order = sorted(range(len(measured)), key=lambda j: measured[j].ruled.offset)
    local_nb = neighbour_indices(local_order, local_dirs)

    datas, medians, window = _weighted(measured)
    along_list = [alongs[ln.key] for ln in measured]
    axis_m = along_axis(along_list)
    longest = max(float(a.max() - a.min()) for a in along_list)
    max_lag = int(round(search_range_m(longest) / STEP_M))

    def check() -> None:
        _check(should_stop)

    pairs = pair_curves(
        datas,
        along_list,
        axis_m,
        medians,
        window,
        local_order,
        local_dirs,
        PAIR_LAG_FACTOR * max_lag,
        check,
        [breaks[ln.key] for ln in measured],
        tuning,
    )
    raw, normalised = line_curves(pairs, local_nb, local_dirs, max_lag, check)
    found = grid_peak(raw, normalised, BOOTSTRAP, tuning=tuning)
    if not found.clear:
        return failed(UNCLEAR)
    grid = float(found.destagger)
    verdicts = per_line_values(
        pairs, local_order, local_dirs, local_nb, grid, max_lag, check, tuning
    )
    for j, line in enumerate(measured):
        if j in verdicts.own:
            out[line.key] = LineResult(line.key, axis, LineStatus.OWN, grid + verdicts.own[j])
        elif j in verdicts.changes:
            out[line.key] = LineResult(line.key, axis, LineStatus.CHANGES, grid)
        elif j in verdicts.no_match:
            out[line.key] = LineResult(line.key, axis, LineStatus.NO_MATCH, grid)
        else:
            out[line.key] = LineResult(line.key, axis, LineStatus.GRID, grid)
    return AxisResult(axis, grid, float(found.spread_m), len(measured), "", kind), out
