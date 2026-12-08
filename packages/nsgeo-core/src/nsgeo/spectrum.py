"""Each trace's amplitude spectrum, for the Profile panel's Spectrum view (#34).

The view is for choosing a bandpass and for seeing radio interference, so the
choices here are the ones that keep a spectrum honest without settings:

- Each trace has its mean removed first, so a DC offset does not swamp 0 MHz.
- Its first and last `TAPER_FRAC` of samples are faded with a cosine (a Tukey
  window). Cut off sharply, a trace's ends spread energy across every
  frequency; a full Hann window would also fade the direct wave at the top.
- It is zero-padded to the Bandpass step's length (`1 << (2n - 1).bit_length()`),
  so the frequency rows are close together and the two agree on the grid.

Strength is shown in dB against the strongest finite amplitude in the whole
record (`to_db`), so traces stay comparable: a run of traces near a noise source
reads brighter than the rest. A trace holding any non-finite sample (a trimmed
column, an AGC divide-by-zero) has no spectrum: its column is NaN.
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "OPEN_FLOOR_DB",
    "TAPER_FRAC",
    "open_extent_mhz",
    "spectrum_size",
    "to_db",
    "trace_spectra",
]

#: The fraction of a trace faded at each end before the transform.
TAPER_FRAC = 0.1
#: How far below its peak the average spectrum may fall and still be in the opening view.
OPEN_FLOOR_DB = 60.0
#: The opening view is never narrower than this many frequency rows.
_MIN_OPEN_BINS = 4


def _n_fft(n_samples: int) -> int:
    return 1 << (2 * n_samples - 1).bit_length()


def spectrum_size(n_samples: int, dt_ns: float) -> tuple[int, float]:
    """(number of frequency rows, MHz between rows) for traces of `n_samples` at `dt_ns`."""
    if n_samples < 1:
        raise ValueError(f"a spectrum needs at least one sample, got {n_samples}")
    if not dt_ns > 0:
        raise ValueError(f"dt_ns must be positive, got {dt_ns}")
    n_fft = _n_fft(n_samples)
    return n_fft // 2 + 1, 1000.0 / (n_fft * dt_ns)


def _tukey(n: int, taper_frac: float) -> np.ndarray:
    window = np.ones(n)
    m = min(int(round(taper_frac * n)), n // 2)
    if m > 0:
        ramp = 0.5 * (1.0 - np.cos(np.pi * np.arange(m) / m))
        window[:m] = ramp
        window[n - m :] = ramp[::-1]
    return window


def trace_spectra(data: np.ndarray, dt_ns: float, taper_frac: float = TAPER_FRAC) -> np.ndarray:
    """(n_freq, n_traces) linear amplitude, `|rfft|` of each demeaned, tapered,
    zero-padded trace. A column with any non-finite sample is all NaN."""
    data = np.asarray(data, dtype=float)
    if data.ndim != 2:
        raise ValueError(f"data must be 2-D (samples, traces), got shape {data.shape}")
    n, n_traces = data.shape
    n_freq, _ = spectrum_size(n, dt_ns)
    out = np.full((n_freq, n_traces), np.nan)
    good = np.isfinite(data).all(axis=0)
    if good.any():
        traces = data[:, good]
        traces = traces - traces.mean(axis=0)
        traces = traces * _tukey(n, taper_frac)[:, None]
        out[:, good] = np.abs(np.fft.rfft(traces, n=_n_fft(n), axis=0))
    return out


def to_db(amplitude: np.ndarray) -> np.ndarray:
    """`20 log10(a / max finite a)`: 0 dB at the strongest, -inf at zero, NaN kept.
    All NaN when there is no finite positive amplitude to measure against."""
    amplitude = np.asarray(amplitude, dtype=float)
    finite = amplitude[np.isfinite(amplitude)]
    peak = float(finite.max()) if finite.size else 0.0
    if not peak > 0.0:
        return np.full(amplitude.shape, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        return 20.0 * np.log10(amplitude / peak)


def open_extent_mhz(db: np.ndarray, df_mhz: float, floor_db: float = OPEN_FLOOR_DB) -> float:
    """The frequency the view first opens down to: the highest row where the average
    over traces (of linear amplitude) is no more than `floor_db` below its own peak.
    Never under four rows; the whole range (Nyquist) when no trace has a spectrum."""
    db = np.asarray(db, dtype=float)
    n_freq = db.shape[0]
    nyquist = (n_freq - 1) * df_mhz
    columns = ~np.isnan(db).all(axis=0)
    if not columns.any():
        return nyquist
    with np.errstate(invalid="ignore"):
        mean = np.nanmean(10.0 ** (db[:, columns] / 20.0), axis=1)
    peak = float(np.nanmax(mean)) if np.isfinite(mean).any() else 0.0
    if not peak > 0.0:
        return nyquist
    with np.errstate(divide="ignore"):
        mean_db = 20.0 * np.log10(mean / peak)
    above = np.flatnonzero(mean_db >= -floor_db)
    top = int(above[-1]) if above.size else 0
    return max(top, _MIN_OPEN_BINS) * df_mhz
