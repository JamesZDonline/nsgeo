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


def first_break_row(rg: Radargram, threshold: float = 0.2) -> int:
    """Row of the first arrival: the first where the trace-mean absolute
    amplitude reaches `threshold` of its peak. 0 when there is no signal.

    NaN and inf are left out of each row's mean, so one bad sample does not
    move the pick (#42)."""
    row = _first_break_or_none(rg, threshold)
    return 0 if row is None else row


def first_break_row_or_none(rg: Radargram, threshold: float = 0.2) -> int | None:
    """`first_break_row`, but None when there is no signal, so a front end can
    tell "row 0" from "nothing found"."""
    return _first_break_or_none(rg, threshold)


def _first_break_or_none(rg: Radargram, threshold: float) -> int | None:
    """`first_break_row`, but None when there is no signal: no row holds a
    finite sample, or every finite sample is zero."""
    # Averaging across traces first means leading all-zero traces (recording
    # before the cart moves) dilute rather than dominate the pick. Each row's
    # mean is over its finite samples only: one NaN used to make the peak NaN
    # and cancel the crop, and one inf made its own row the peak.
    finite = np.isfinite(rg.data)
    total = np.where(finite, np.abs(rg.data), 0.0).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        envelope = total / finite.sum(axis=1)  # NaN on a row with no finite sample
    usable = np.isfinite(envelope)
    if not usable.any():
        return None
    peak = envelope[usable].max()
    if peak <= 0:
        return None
    above = np.flatnonzero(usable & (envelope >= threshold * peak))
    return int(above[0]) if above.size else 0


def _why_no_first_arrival(data: np.ndarray) -> str:
    finite = np.isfinite(data)
    if finite.all():
        return "every sample on this line is zero"
    if not finite.any():
        return "no sample on this line is a finite number"
    return "every sample on this line is zero or not a finite number"


def first_break_ns(rg: Radargram, threshold: float = 0.2) -> float:
    """Time of the first arrival (the row `first_break_row` picks) on `rg`'s own
    axis: radar time only when `rg.zero_ns == 0`."""
    return float(rg.t0_ns + first_break_row(rg, threshold) * rg.dt_ns)


#: A trace counts as clipped when this many neighbouring samples in a row sit
#: at the line's largest |amplitude|: the recorder's limit, cut flat.
_CLIP_RUN = 2
#: The direct wave is clipped when at least this fraction of the traces that
#: carry it are. No real line measured on 2026-12-04 (the campus, GPS, Grid 2
#: and Sunnyside lines) had a single such trace.
_CLIPPED_TRACES = 0.1
#: The traces must agree on the direct wave: its peak on their mean (signed)
#: must reach this fraction of the peak of their mean |amplitude|. On every real
#: line measured on 2026-12-04 it is 0.99-1.00; traces of random polarity give
#: about 1/sqrt(n_traces).
_COHERENT = 0.5
#: The direct wave's peak is sought this many dominant periods after its first
#: break. On every real line measured on 2026-12-04 it lies 0.43-1.07 periods
#: after; a deeper arrival is not the direct wave.
_DIRECT_WAVE_PERIODS = 2.0


def _mean_trace(data: np.ndarray, absolute: bool) -> np.ndarray:
    """The mean across traces of each row's finite samples (NaN on a row with
    none), signed or of |amplitude|."""
    finite = np.isfinite(data)
    values = np.abs(data) if absolute else data
    total = np.where(finite, values, 0.0).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return total / finite.sum(axis=1)


def _clipped_fraction(data: np.ndarray) -> float:
    """The fraction of the traces carrying signal that hold ``_CLIP_RUN``
    neighbouring samples at the largest |amplitude| in `data`."""
    magnitude = np.abs(np.where(np.isfinite(data), data, 0.0))
    at_top = magnitude >= magnitude.max()
    n = data.shape[0] - _CLIP_RUN + 1
    run = np.logical_and.reduce([at_top[k : k + n] for k in range(_CLIP_RUN)])
    carrying = magnitude.max(axis=0) > 0
    return float(run.any(axis=0)[carrying].mean()) if carrying.any() else 0.0


def _zero_crossing_or_reason(rg: Radargram) -> tuple[float | None, str]:
    """(time on `rg`'s own axis of the zero crossing into the direct wave's
    first strong lobe, ""), or (None, why there is none).

    The direct wave is the arrival `first_break` finds (0.2 of the peak mean
    |amplitude|), so the two modes agree on which arrival it is. Its peak is
    sought only within ``_DIRECT_WAVE_PERIODS`` after that: a flat reflector
    stronger than the direct wave, or gain ahead of Time zero, otherwise put
    0 ns tens of nanoseconds down the record."""
    data = rg.data
    fb = _first_break_or_none(rg, 0.2)
    if fb is None:
        return None, f"Time zero found no direct wave: {_why_no_first_arrival(data)}."
    finite = np.isfinite(_mean_trace(data, absolute=True))
    stack = np.where(finite, _mean_trace(data, absolute=False), 0.0)
    envelope = np.where(finite, _mean_trace(data, absolute=True), 0.0)
    period = _dominant_period_ns(stack[:, None], rg.dt_ns)
    reach = int(np.ceil(_DIRECT_WAVE_PERIODS * period / rg.dt_ns))
    lo = max(0, fb - int(np.ceil(period / rg.dt_ns)))
    hi = min(rg.n_samples, fb + reach + 1)
    if _clipped_fraction(data[lo:hi]) >= _CLIPPED_TRACES:
        return None, (
            "Time zero cannot read the zero crossing: the direct wave is clipped (cut flat "
            "at the recorder's limit), so its strong lobe cannot be told from the faint "
            "one ahead of it. Use first_break, or set the row."
        )
    if np.abs(stack[fb:hi]).max() < _COHERENT * envelope[fb:hi].max():
        return None, _NO_CLEAR_DIRECT_WAVE
    times = rg.times_ns()
    top = fb + int(np.argmax(np.abs(stack[fb:hi])))
    lobe = _first_strong_lobe(times - times[top], stack, period)
    if lobe is None:
        return None, _NO_CLEAR_DIRECT_WAVE
    return float(times[top] + lobe[0]), ""


_NO_CLEAR_DIRECT_WAVE = (
    "Time zero found no clear direct wave: the traces do not agree on a strong lobe "
    "to read the zero crossing into. Use first_break, or set the row."
)


def zero_crossing_ns(rg: Radargram) -> float:
    """Time, on `rg`'s own axis, of the zero crossing into the direct wave's
    first strong lobe: where the `zero_crossing` mode puts 0 ns. Read on the
    mean of the traces, between samples, with the hyperbola tracer's rule
    (``nsgeo._lobes._STRONG_LOBE`` of the peak). Raises ``ValueError`` saying why when the
    line has no direct wave to read, or a weak or clipped one."""
    edge, why = _zero_crossing_or_reason(rg)
    if edge is None:
        raise ValueError(why)
    return edge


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


@register
class TimeZero:
    name = "time_zero"
    title = "Time zero"
    group = "Time"
    order = 1

    def __init__(self, mode: str = "first_break", sample: int = 0, threshold: float = 0.2) -> None:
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
                choices=("first_break", "zero_crossing", "sample"),
                help=(
                    "Where 0 ns goes. first_break: where the mean amplitude first reaches "
                    "the threshold. zero_crossing: the zero crossing into the direct wave's "
                    "first strong lobe; choose it so the clock starts at the edge the "
                    "hyperbola tracer and your clicks mark, and fitted velocities read "
                    "true. sample: the row you give."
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
                default=0.2,
                min=0.0,
                max=1.0,
                when=("mode", ("first_break",)),
                help="Fraction of the peak mean amplitude.",
            ),
        )

    def _pick(self, rg: Radargram) -> int:
        if self.mode == "sample":
            return int(self.sample)
        if self.mode == "first_break":
            row = _first_break_or_none(rg, self.threshold)
            if row is None:
                # Cropping nothing would pass silently for a time zero.
                raise ValueError(
                    f"Time zero found no first arrival: {_why_no_first_arrival(rg.data)}."
                )
            return row
        raise ValueError(
            f"unknown time_zero mode {self.mode!r}; use 'first_break', 'zero_crossing' or 'sample'"
        )

    def apply(self, rg: Radargram) -> Radargram:
        if self.mode == "zero_crossing":
            return self._at_crossing(rg)
        k = self._pick(rg)
        if k >= rg.n_samples:
            raise ValueError(
                f"time_zero at sample {k} would leave no samples (radargram has {rg.n_samples})"
            )
        return rg.replace(
            data=rg.data[k:, :].copy(),
            t0_ns=0.0,
            zero_ns=rg.zero_ns + rg.t0_ns + k * rg.dt_ns,
            zero_set=True,
        )

    def _at_crossing(self, rg: Radargram) -> Radargram:
        """0 ns at the crossing itself; the row just before it is kept, so a
        second such step finds the same crossing."""
        edge = zero_crossing_ns(rg)
        k = int(np.clip(np.floor((edge - rg.t0_ns) / rg.dt_ns), 0, rg.n_samples - 1))
        return rg.replace(
            data=rg.data[k:, :].copy(),
            t0_ns=rg.t0_ns + k * rg.dt_ns - edge,
            zero_ns=rg.zero_ns + edge,
            zero_set=True,
        )
