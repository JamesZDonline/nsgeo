"""The tracer's lobe rule, shared by the hyperbola tracer and Time zero (#210).

"The edge" of a band is the zero crossing into its first strong lobe, read
between samples (spec §4.2 of the hyperbola tracer). The tracer reads it on a
reflection (`nsgeo.hyperbola_trace`); Time zero's `zero_crossing` mode reads it
on the direct wave (`nsgeo.processing.timezero`). Numpy only, and importing
nothing else of nsgeo, so both can use it.
"""

from __future__ import annotations

import numpy as np

#: The first strong lobe is the earliest lobe on the stack, within a period
#: before its peak, that reaches this fraction of that peak. On the stacks
#: near the apex (``_APEX_STACK_PERIODS`` in ``hyperbola_trace``) of the
#: boxes around the author's hand fits, the lobe whose crossing lies nearest
#: their hand curve reaches 0.43-1.00 of the peak (0.63 or more on all but
#: one) and the lobes ahead of it 0.11-0.61: no ratio parts them, and 0.5
#: takes that lobe on 15 of the 20 the scan finds. The measured wavelet's
#: precursor is 0.21 and its first strong lobe 0.69 (tests/planted.py,
#: REAL_WAVELET).
_STRONG_LOBE = 0.5


def _zero_at(seg: np.ndarray, times: np.ndarray, j: int) -> float:
    """Where the signal crosses zero between samples j - 1 and j, read by
    linear interpolation."""
    a0, a1 = float(seg[j - 1]), float(seg[j])
    return float(times[j - 1] + a0 / (a0 - a1) * (times[j] - times[j - 1]))


def _dominant_period_ns(box: np.ndarray, dt_ns: float) -> float:
    """Period at the peak of the box's mean amplitude spectrum (DC excluded)."""
    seg = box - box.mean(axis=0, keepdims=True)
    seg = seg * np.hanning(seg.shape[0])[:, None]
    n_fft = 4 * seg.shape[0]
    spectrum = np.abs(np.fft.rfft(seg, n=n_fft, axis=0)).mean(axis=1)
    freq = np.fft.rfftfreq(n_fft, dt_ns)
    lo, hi = 1.0 / (40.0 * dt_ns), 1.0 / (4.0 * dt_ns)
    band = (freq >= lo) & (freq <= hi)
    if not band.any() or spectrum[band].max() <= 0.0:
        return 10.0 * dt_ns
    return float(1.0 / freq[band][int(np.argmax(spectrum[band]))])


def _first_strong_lobe(
    lags: np.ndarray, stack: np.ndarray, period_ns: float
) -> tuple[float, float] | None:
    """(lag, sign) of the zero crossing into the first strong lobe on the
    stack: the earliest lobe, within a period before the stack's peak near the
    curve, that reaches ``_STRONG_LOBE`` of that peak. None when no such lobe
    starts with a crossing."""
    near = np.flatnonzero(np.abs(lags) <= 0.5 * period_ns)
    if near.size == 0:
        return None
    top = int(near[int(np.argmax(np.abs(stack[near])))])
    sign = np.sign(stack)
    starts = np.flatnonzero((sign[1:] != sign[:-1]) & (sign[1:] != 0.0)) + 1
    ends = [*starts[1:], stack.size]
    for j, k in zip(starts, ends):
        peak = j + int(np.argmax(np.abs(stack[j:k])))
        if lags[peak] < lags[top] - period_ns:
            continue
        if lags[peak] > lags[top]:
            break
        if abs(stack[peak]) >= _STRONG_LOBE * abs(stack[top]):
            return _zero_at(stack, lags, int(j)), float(sign[peak])
    return None
