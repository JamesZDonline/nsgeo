"""Time-zero correction: the row it lands on reads 0 ns.

Rows above the pick are cropped and the clock is relabelled: `t0_ns` becomes 0
(but see `zero_crossing` below) and `zero_ns` records the radar-clock time of
the pick, so every kept row keeps its radar time.

The `zero_crossing` mode (#210) puts 0 ns at the zero crossing into the direct
wave's first strong lobe, the edge the hyperbola tracer marks on a reflection
(`nsgeo.hyperbola_trace`; the rule both share is in `nsgeo._lobes`), so traced
fits and the clock share one rule. That crossing falls between samples:
`zero_ns` is the crossing itself, and the row just before it is kept, so the
first row reads a little before 0 ns (`-dt_ns < t0_ns <= 0`) and a second such
step finds the same crossing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np

from nsgeo._lobes import _dominant_period_ns, _first_strong_lobe
from nsgeo.processing.base import ParamSpec, Radargram, register

TIME_BASE_TIME_ZERO = "time_zero"
TIME_BASE_RADAR = "radar"

#: The fraction of the peak average |amplitude| that marks the first break:
#: Time zero's default threshold, and how its `zero_crossing` mode tells which
#: arrival is the direct wave.
_FIRST_BREAK_THRESHOLD = 0.2


def first_break_row(rg: Radargram, threshold: float = _FIRST_BREAK_THRESHOLD) -> int:
    """Row of the first arrival: the first where the average |amplitude| across
    traces reaches `threshold` of its peak. 0 when there is no signal.

    NaN and inf are left out of each row's average, so one bad sample does not
    move the pick (#42)."""
    row = first_break_row_or_none(rg, threshold)
    return 0 if row is None else row


def first_break_row_or_none(rg: Radargram, threshold: float = _FIRST_BREAK_THRESHOLD) -> int | None:
    """`first_break_row`, but None when there is no signal (no row holds a
    finite sample, or every finite sample is zero), so a caller can tell
    "row 0" from "nothing found"."""
    # Averaging across traces first means leading all-zero traces (recording
    # before the cart moves) dilute rather than dominate the pick.
    return _first_row_reaching(_average_trace(rg.data, absolute=True), threshold)


def _average_trace(data: np.ndarray, absolute: bool) -> np.ndarray:
    """Each row's average across traces, of |amplitude| or signed, over its
    finite samples only: one NaN would otherwise spoil its row, and one inf
    make its row the peak. NaN on a row with no finite sample."""
    finite = np.isfinite(data)
    values = np.abs(data) if absolute else data
    total = np.where(finite, values, 0.0).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return total / finite.sum(axis=1)


def _first_row_reaching(abs_average_trace: np.ndarray, threshold: float) -> int | None:
    """The first row where `abs_average_trace` reaches `threshold` of its
    peak, skipping rows with no finite sample (NaN). None when no row has one,
    or the peak is 0."""
    has_data = np.isfinite(abs_average_trace)
    if not has_data.any():
        return None
    peak = abs_average_trace[has_data].max()
    if peak <= 0:
        return None
    above = np.flatnonzero(has_data & (abs_average_trace >= threshold * peak))
    return int(above[0]) if above.size else 0


def _why_no_first_arrival(data: np.ndarray) -> str:
    finite = np.isfinite(data)
    if finite.all():
        return "every sample on this line is zero"
    if not finite.any():
        return "no sample on this line is a finite number"
    return "every sample on this line is zero or not a finite number"


def first_break_ns(rg: Radargram, threshold: float = _FIRST_BREAK_THRESHOLD) -> float:
    """Time of the first arrival (the row `first_break_row` picks) on `rg`'s own
    axis: radar time only when `rg.zero_ns == 0`."""
    return float(rg.t0_ns + first_break_row(rg, threshold) * rg.dt_ns)


#: A trace counts as clipped when this many neighbouring samples in a row sit
#: at the largest |amplitude| around the direct wave: the recorder's limit,
#: cut flat.
_CLIP_RUN = 2
#: The direct wave is clipped when at least this fraction of the traces that
#: carry it are.
_CLIPPED_TRACES = 0.1
#: The traces must agree on the direct wave: its peak on their signed average
#: must reach this fraction of the peak of their average |amplitude|.
_COHERENT = 0.5
#: The direct wave's peak is sought this many dominant periods after its first
#: break; a deeper arrival is not the direct wave.
_DIRECT_WAVE_PERIODS = 2.0

_CLIPPED_DIRECT_WAVE = (
    "Time zero cannot read the zero crossing: the direct wave is clipped (cut flat "
    "at the recorder's limit), so its strong lobe cannot be told from the faint "
    "one ahead of it. Use first_break, or set the row."
)
_NO_CLEAR_DIRECT_WAVE = (
    "Time zero found no clear direct wave: the traces do not agree on a strong lobe "
    "to read the zero crossing into. Use first_break, or set the row."
)


def _clipped_fraction(data: np.ndarray) -> float:
    """The fraction of the traces carrying signal that hold ``_CLIP_RUN``
    neighbouring samples at the largest |amplitude| in `data` (the rows
    around the direct wave)."""
    magnitude = np.abs(np.where(np.isfinite(data), data, 0.0))
    at_top = magnitude >= magnitude.max()
    n = data.shape[0] - _CLIP_RUN + 1
    run = np.logical_and.reduce([at_top[k : k + n] for k in range(_CLIP_RUN)])
    carrying = magnitude.max(axis=0) > 0
    return float(run.any(axis=0)[carrying].mean()) if carrying.any() else 0.0


def zero_crossing_ns(rg: Radargram) -> float:
    """Time, on `rg`'s own axis, of the zero crossing into the direct wave's
    first strong lobe: where the `zero_crossing` mode puts 0 ns. Read on the
    signed average trace, between samples, with the hyperbola tracer's rule
    (``nsgeo._lobes._STRONG_LOBE`` of the peak). Raises ``ValueError`` saying
    why when the line has no direct wave to read, or a weak or clipped one.

    The direct wave is the arrival `first_break` finds at its default
    threshold, so the two modes agree on which arrival it is. Its peak is
    sought only within ``_DIRECT_WAVE_PERIODS`` after that: a flat reflector
    stronger than the direct wave, or gain ahead of Time zero, otherwise put
    0 ns tens of nanoseconds down the record."""
    data = rg.data
    abs_average_trace = _average_trace(data, absolute=True)
    first_break = _first_row_reaching(abs_average_trace, _FIRST_BREAK_THRESHOLD)
    if first_break is None:
        raise ValueError(f"Time zero found no direct wave: {_why_no_first_arrival(data)}.")
    # Rows with no finite sample read 0 from here on.
    has_data = np.isfinite(abs_average_trace)
    abs_average_trace = np.where(has_data, abs_average_trace, 0.0)
    signed_average_trace = np.where(has_data, _average_trace(data, absolute=False), 0.0)

    period_ns = _dominant_period_ns(signed_average_trace[:, None], rg.dt_ns)
    window_start = max(0, first_break - int(np.ceil(period_ns / rg.dt_ns)))
    window_end = min(
        rg.n_samples, first_break + int(np.ceil(_DIRECT_WAVE_PERIODS * period_ns / rg.dt_ns)) + 1
    )
    if _clipped_fraction(data[window_start:window_end]) >= _CLIPPED_TRACES:
        raise ValueError(_CLIPPED_DIRECT_WAVE)
    below_break = signed_average_trace[first_break:window_end]
    if np.abs(below_break).max() < _COHERENT * abs_average_trace[first_break:window_end].max():
        raise ValueError(_NO_CLEAR_DIRECT_WAVE)

    times = rg.times_ns()
    peak_row = first_break + int(np.argmax(np.abs(below_break)))
    # The lobe rule is shared with the hyperbola tracer, which reads times
    # relative to a curve: give it times relative to the peak, and add the
    # peak's time back to its answer.
    lobe = _first_strong_lobe(times - times[peak_row], signed_average_trace, period_ns)
    if lobe is None:
        raise ValueError(_NO_CLEAR_DIRECT_WAVE)
    crossing_before_peak_ns, _polarity = lobe
    return float(times[peak_row] + crossing_before_peak_ns)


def zero_crossing_row(rg: Radargram) -> int:
    """The row nearest the zero crossing (`zero_crossing_ns`), for a front end
    that seeds a row from it. Raises as `zero_crossing_ns` does."""
    row = int(round((zero_crossing_ns(rg) - rg.t0_ns) / rg.dt_ns))
    return int(np.clip(row, 0, rg.n_samples - 1))


def sets_time_zero(steps: Iterable[Mapping[str, Any]]) -> bool:
    """Whether any entry is an enabled `time_zero` (a missing `enabled` counts
    as enabled)."""
    return any(d.get("step") == "time_zero" and d.get("enabled", True) for d in steps)


def time_base_of(steps: Iterable[Mapping[str, Any]]) -> str:
    return TIME_BASE_TIME_ZERO if sets_time_zero(steps) else TIME_BASE_RADAR


#: Time zero's modes, in the order the dialog offers them.
_MODES = ("first_break", "zero_crossing", "sample")


@register
class TimeZero:
    name = "time_zero"
    title = "Time zero"
    group = "Time"
    order = 1

    def __init__(
        self, mode: str = "first_break", sample: int = 0, threshold: float = _FIRST_BREAK_THRESHOLD
    ) -> None:
        self.mode = mode
        self.sample = sample
        self.threshold = threshold

    @property
    def params(self) -> dict[str, Any]:
        return {"mode": self.mode, "sample": self.sample, "threshold": self.threshold}

    @classmethod
    def schema(cls) -> tuple[ParamSpec, ...]:
        return (
            ParamSpec(
                name="mode",
                kind="choice",
                label="Mode",
                default="first_break",
                choices=_MODES,
                help=(
                    "Where 0 ns goes. first_break: where the average |amplitude| across "
                    "traces first reaches the threshold. zero_crossing: the zero crossing "
                    "into the direct wave's first strong lobe; choose it so the clock starts "
                    "at the edge the hyperbola tracer and your clicks mark, and fitted "
                    "velocities read true. sample: the row you give."
                ),
            ),
            ParamSpec(
                name="sample",
                kind="row",
                label="Sample",
                default=0,
                min=0,
                when=("mode", ("sample",)),
                help="The row that becomes 0 ns. Drag its line on the profile, or type it.",
            ),
            ParamSpec(
                name="threshold",
                kind="float",
                label="Threshold",
                default=_FIRST_BREAK_THRESHOLD,
                min=0.0,
                max=1.0,
                when=("mode", ("first_break",)),
                help="Fraction of the peak average |amplitude| across traces.",
            ),
        )

    def apply(self, rg: Radargram) -> Radargram:
        if self.mode == "zero_crossing":
            zero_at_ns = zero_crossing_ns(rg)
            # The crossing falls between rows: keep the row just before it, so a
            # second such step finds the same crossing.
            k = int(np.clip(np.floor((zero_at_ns - rg.t0_ns) / rg.dt_ns), 0, rg.n_samples - 1))
            return _crop(rg, k, zero_at_ns)
        if self.mode == "first_break":
            row = first_break_row_or_none(rg, self.threshold)
            if row is None:
                # Cropping nothing would pass silently for a time zero.
                raise ValueError(
                    f"Time zero found no first arrival: {_why_no_first_arrival(rg.data)}."
                )
            k = row
        elif self.mode == "sample":
            k = int(self.sample)
            if k >= rg.n_samples:
                raise ValueError(
                    f"time_zero at sample {k} would leave no samples (radargram has {rg.n_samples})"
                )
        else:
            *rest, last = (repr(m) for m in _MODES)
            raise ValueError(
                f"unknown time_zero mode {self.mode!r}; use {', '.join(rest)} or {last}"
            )
        return _crop(rg, k, rg.t0_ns + k * rg.dt_ns)


def _crop(rg: Radargram, k: int, zero_at_ns: float) -> Radargram:
    """`rg` from row `k` down, with 0 ns at `zero_at_ns` (a time on `rg`'s own
    axis, at or below row `k`'s). Every kept row keeps its radar time:
    `zero_ns` gains `zero_at_ns`, and row `k` reads its distance from it, 0
    when the zero is on the row itself."""
    return rg.replace(
        data=rg.data[k:, :].copy(),
        t0_ns=rg.t0_ns + k * rg.dt_ns - zero_at_ns,
        zero_ns=rg.zero_ns + zero_at_ns,
        zero_set=True,
    )
