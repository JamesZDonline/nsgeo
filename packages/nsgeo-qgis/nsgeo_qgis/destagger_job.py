"""The background half of Measure in Edit lines (#159).

`MeasureJob` is a `RefineJob` for `nsgeo_qgis.refine.Refiner`: it reads the
lines the dialog has not prepared yet, then measures them. `MagMeasureJob` is its
counterpart for a magnetometer grid's traverses (M19b Plan B). Neither imports Qt
or touches a session, site or widget: the dialog captures everything they need
(paths, headers, placements, each line's place on its grid's ruler) on the GUI
thread when Measure is pressed.
`box_value` and `measure_summary` are the plain functions that turn the result
into the Destagger box and the status line.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import numpy as np
from nsgeo.destagger import (
    AXIS_FAILED,
    NO_NEIGHBOUR,
    AxisResult,
    DestaggerResult,
    EnvelopeBins,
    LineStatus,
    MeasureLine,
    MeasureStopped,
    envelope_bins,
    measure_destagger,
    measure_mag,
    one_way_result,
    traverse_lines,
)
from nsgeo.geometry import Grid, GridPlacement, RuledLine, TrackPlacement
from nsgeo.io import RadarFileError, RadarHeader
from nsgeo.mag import MagFile
from nsgeo.model import Line, line_record

#: Names listed per group in the summary before "and {n} more" (P12).
MAX_NAMES = 6
#: How the summary names a kind of line, when the result holds both.
_KIND_WORDS = {"tape": "tape lines", "gps": "GPS lines"}
#: Said last when the result holds both kinds and the box took one's value (spec §4.4).
BOX_KIND = "The Destagger box holds the {kind} lines' value."
_KIND_NAMES = {"tape": "tape", "gps": "GPS"}


@dataclass(frozen=True)
class JobLine:
    key: str
    label: str
    path: Path
    header: RadarHeader
    placement: GridPlacement | TrackPlacement  # as the table places it at press time
    #: The line on its grid's ruler at travel_shift 0, one place per trace (spec §4.4).
    ruled: RuledLine
    #: The line, for its trims: with it the job reads only the kept traces. Without it
    #: the whole file is read, as for a line with none.
    line: Line | None = None
    kind: str = "tape"  # "tape" or "gps": the kinds are measured apart


def tape_ruled(line: Line, placement: GridPlacement) -> RuledLine:
    """A tape row's place on its grid's ruler, as Measure reads it: `placement` is the
    table's, at travel_shift 0 (C1). A line recorded on a timer has no distance; it is
    given its trace numbers, which Measure never reads: it leaves the line out as
    `NO_DISTANCE` first."""
    try:
        ruled = replace(line, placement=placement).ruled(None)
    except ValueError:
        ruled = None
    if ruled is None:
        n = line.n_traces
        steps = np.zeros(max(n - 1, 0), dtype=bool)
        return RuledLine(
            placement.axis, placement.direction, placement.offset, np.arange(n, dtype=float), steps
        )
    return ruled


class MeasureJob:
    def __init__(self, lines: Sequence[JobLine], cached: Mapping[str, EnvelopeBins]) -> None:
        self._lines = list(lines)
        self.prepared: dict[str, EnvelopeBins] = dict(cached)
        self.unreadable: dict[str, str] = {}
        self.result: DestaggerResult | None = None
        self.stopped = False
        # A grid walked one way cannot be measured whatever its data, so it is not read.
        self._one_way = one_way_result(
            {ln.key: (ln.ruled.axis, ln.kind, ln.ruled.direction) for ln in self._lines}
        )
        todo = sum(1 for ln in self._lines if ln.key not in self.prepared)
        if self._one_way is not None:
            todo = 0
        #: (lines read, lines to read); replaced whole by the worker, read by the GUI.
        self.progress: tuple[int, int] = (0, todo)

    @staticmethod
    def _kept_of(line: JobLine) -> np.ndarray | None:
        """The original numbers of the columns a line's bins hold, or None for every trace."""
        return line.line.kept_index() if line.line is not None and line.line.trims else None

    def run(self, should_stop: Callable[[], bool]) -> None:
        if self._one_way is not None:
            self.result = self._one_way
            return
        todo = [ln for ln in self._lines if ln.key not in self.prepared]
        for i, line in enumerate(todo):
            if should_stop():
                self.stopped = True
                return
            try:
                # P4: the first channel, as the spike measured.
                # Through the gate: a trimmed trace is never measured.
                own = Line.open(line.path, line.placement) if line.line is None else line.line
                record = line_record(replace(own, placement=line.placement), channel=0)
                if record.n_traces == 0:
                    raise ValueError("every trace on this line is trimmed")
                self.prepared[line.key] = envelope_bins(
                    record.data, line.header.dt_ns, line.header.position_ns
                )
            except (OSError, RadarFileError, ValueError) as exc:
                self.unreadable[line.key] = str(exc)
            self.progress = (i + 1, len(todo))
        measured = [
            MeasureLine(
                ln.key, self.prepared[ln.key], ln.ruled, ln.header, self._kept_of(ln), ln.kind
            )
            for ln in self._lines
            if ln.key in self.prepared
        ]
        try:
            self.result = measure_destagger(measured, should_stop)
        except MeasureStopped:
            self.stopped = True


class MagMeasureJob:
    """Measure on a magnetometer grid: every traverse of `mag`, placed as `rows` says.

    `rows` maps each row key to its traverse's row in the file and its placement as the
    table shows it; `traverse_lines` keeps the scale and ignores the destagger (C1). A
    file read whole is quick, so there is nothing to prepare or report progress on. A
    file that cannot be read raises, and the `Refiner` reports it."""

    def __init__(
        self, mag: MagFile, grid: Grid, rows: Mapping[str, tuple[int, GridPlacement]]
    ) -> None:
        self._mag = mag
        self._grid = grid
        self._rows = dict(rows)
        self.prepared: dict[str, EnvelopeBins] = {}  # always empty: nothing is cached
        self.unreadable: dict[str, str] = {}  # always empty: the file is read whole
        self.result: DestaggerResult | None = None
        self.stopped = False
        self.progress: tuple[int, int] = (0, 0)

    def run(self, should_stop: Callable[[], bool]) -> None:
        lines = traverse_lines(self._mag, self._grid, self._rows)
        try:
            self.result = measure_mag(lines, should_stop)
        except MeasureStopped:
            self.stopped = True


def _box_axis(result: DestaggerResult) -> AxisResult | None:
    """The group `box_value` takes its value from, or None when none measured."""
    measured = [a for a in result.axes.values() if a.destagger is not None]
    if not measured:
        return None
    return max(measured, key=lambda a: a.lines_used)


def box_value(result: DestaggerResult) -> float | None:
    """The grid value of the group (axis and kind) with the most lines behind it among
    those that measured (C11, Ruling 14); None only when none measured."""
    chosen = _box_axis(result)
    return None if chosen is None else chosen.destagger


def _names(items: Sequence[str], sep: str, limit: int | None) -> str:
    if limit is None:
        return sep.join(items)
    shown = list(items[:limit])
    if len(items) > limit:
        shown.append(f"and {len(items) - limit} more")
    return sep.join(shown)


def measure_summary(
    result: DestaggerResult,
    filled: Sequence[str],
    unreadable: Mapping[str, str],
    labels: Mapping[str, str],
    limit: int | None = MAX_NAMES,
    noun: str = "lines",
) -> str:
    """The status line after a measure. The groups describe only `filled`, the
    rows that were selected (P6). Each group names at most `limit` lines (P12);
    `None` names them all, for the tooltip (Ruling 15). With tape and GPS lines
    both in the result, each value names its kind, and the last sentence says which
    kind's value went into the Destagger box (spec §4.4). `noun` names what the
    value was measured from: "traverses" on a magnetometer grid."""
    parts: list[str] = []
    axes = list(result.axes.values())
    one = len(axes) == 1
    kinds = len({a.kind for a in axes}) > 1
    if not axes:  # every file was unreadable, so there was nothing to measure
        parts.append("Could not measure: no line could be read. Nothing was changed.")
    for a in axes:
        along = f"Along {a.axis}, {_KIND_WORDS[a.kind]}:" if kinds else f"Along {a.axis}:"
        if a.destagger is not None:
            numbers = f"{a.destagger:+.3f} m from {a.lines_used} {noun} (±{a.spread_m:.3f} m)."
            parts.append(f"Measured {numbers}" if one else f"{along} measured {numbers}")
        elif one:
            parts.append(f"Could not measure: {a.reason}. Nothing was changed.")
        else:
            parts.append(f"{along} could not measure ({a.reason}); nothing changed there.")
    # When every axis failed, the axis reasons already cover the lines that had no
    # neighbour or that went with their grid; the others are still named (Ruling 12).
    all_failed = bool(axes) and all(a.destagger is None for a in axes)
    covered = (NO_NEIGHBOUR, AXIS_FAILED) if all_failed else ()

    own: list[str] = []
    left: list[str] = []
    skipped: list[str] = []
    for key in filled:
        label = labels.get(key, key)
        line = result.lines.get(key)
        if line is None:
            if key in unreadable:
                skipped.append(f"{label} (could not be read: {unreadable[key]})")
        elif line.status is LineStatus.OWN and line.destagger is not None:
            own.append(f"{label} {line.destagger:+.3f}")
        elif line.status is LineStatus.CHANGES:
            left.append(f"{label} changes partway along")
        elif line.status is LineStatus.NO_MATCH:
            left.append(f"{label} has no clear match")
        elif line.status is LineStatus.NOT_MEASURED and line.reason not in covered:
            skipped.append(f"{label} ({line.reason})")
    if own:
        parts.append(f"Own values: {_names(own, ', ', limit)}.")
    if left:
        parts.append(f"Left at the grid value: {_names(left, '; ', limit)}.")
    if skipped:
        parts.append(f"Not measured, left as they were: {_names(skipped, '; ', limit)}.")
    boxed = _box_axis(result)
    if kinds and boxed is not None:
        parts.append(BOX_KIND.format(kind=_KIND_NAMES[boxed.kind]))
    return " ".join(parts)
