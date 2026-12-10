"""How much hyperbola fits scatter: a spread, an outlier test and an apex trend.

A fit's own standard error is optimistic, so the velocity dialog reads the
scatter between fits instead: their mean and standard error, which fits sit
far from the rest, and whether velocity changes with apex time.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean, stdev
from typing import TypeVar

__all__ = [
    "ApexTrend",
    "FAR_MIN_FITS",
    "FAR_SIGMAS",
    "Spread",
    "TREND_MIN_FITS",
    "TREND_SIGMAS",
    "apex_trend",
    "far_from_others",
    "fit_spread",
]

K = TypeVar("K", bound=Hashable)

FAR_SIGMAS = 2.0
FAR_MIN_FITS = 5
TREND_SIGMAS = 2.0
TREND_MIN_FITS = 4


@dataclass(frozen=True)
class Spread:
    """Mean, sample SD, standard error and range of some fits' values.

    `sd` and `se` are None for a single value."""

    n: int
    mean: float
    sd: float | None
    se: float | None
    lo: float
    hi: float


def fit_spread(values: Sequence[float]) -> Spread:
    """The `Spread` of `values`. ValueError for none, or one not finite."""
    vals = [float(v) for v in values]
    if not vals:
        raise ValueError("no values")
    if not all(math.isfinite(v) for v in vals):
        raise ValueError("a value is not finite")
    n = len(vals)
    sd = stdev(vals) if n > 1 else None
    se = sd / math.sqrt(n) if sd is not None else None
    return Spread(n, fmean(vals), sd, se, min(vals), max(vals))


def far_from_others(values: Mapping[K, float]) -> frozenset[K]:
    """Keys whose value lies over `FAR_SIGMAS` sample SDs from the mean of the rest.

    Each key is compared with every other entry (excluded by position, so two
    equal values still count as two). When the others have no spread, any
    different value is far. Fewer than `FAR_MIN_FITS` values give nothing."""
    items = list(values.items())
    if len(items) < FAR_MIN_FITS:
        return frozenset()
    far = []
    for i, (key, v) in enumerate(items):
        others = [o for j, (_, o) in enumerate(items) if j != i]
        sd = stdev(others)
        if sd == 0:
            # All others are one value; fmean of equal floats may not return it exactly.
            if v != others[0]:
                far.append(key)
        elif abs(v - fmean(others)) > FAR_SIGMAS * sd:
            far.append(key)
    return frozenset(far)


@dataclass(frozen=True)
class ApexTrend:
    """A least-squares line of velocity against apex time.

    `slope` and `slope_se` are in m/ns per ns; `t_lo` and `t_hi` are the
    shallowest and deepest apex, `v_lo` and `v_hi` the line there."""

    slope: float
    slope_se: float
    t_lo: float
    t_hi: float
    v_lo: float
    v_hi: float

    @property
    def clear(self) -> bool:
        """Whether the slope is more than `TREND_SIGMAS` times its error."""
        return abs(self.slope) > TREND_SIGMAS * self.slope_se


def apex_trend(points: Sequence[tuple[float, float]]) -> ApexTrend | None:
    """Fit `(apex_ns, v)` pairs by least squares.

    None with fewer than `TREND_MIN_FITS` pairs, or when every apex time is
    the same."""
    n = len(points)
    if n < TREND_MIN_FITS:
        return None
    ts = [float(t) for t, _ in points]
    vs = [float(v) for _, v in points]
    t_bar = fmean(ts)
    v_bar = fmean(vs)
    stt = sum((t - t_bar) ** 2 for t in ts)
    if min(ts) == max(ts) or stt == 0:
        return None
    slope = sum((t - t_bar) * (v - v_bar) for t, v in zip(ts, vs)) / stt
    intercept = v_bar - slope * t_bar
    ss_res = sum((v - (intercept + slope * t)) ** 2 for t, v in zip(ts, vs))
    slope_se = math.sqrt(ss_res / (n - 2)) / math.sqrt(stt)
    t_lo, t_hi = min(ts), max(ts)
    return ApexTrend(
        slope,
        slope_se,
        t_lo,
        t_hi,
        intercept + slope * t_lo,
        intercept + slope * t_hi,
    )
