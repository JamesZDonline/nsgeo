"""The wavelength at a line's own dominant frequency, for the Profile panel's
velocity read-out (#315).

The smallest thing a radargram resolves is, as a rule of thumb, about half a
wavelength, and λ = v / f. The frequency is measured from the line itself, not
taken from the antenna's rated frequency: what decides resolution is the
frequency the processed data carries, so λ moves when a bandpass changes what
is visible.

It is measured over the whole record, on the stack's output just before its
first enabled gain or amplitude step (`MEASURE_BEFORE_STEPS`):

- A gain only rescales a trace over time; it does not change the frequencies
  its reflections carry. What it does change is which part of the record
  dominates the average spectrum. On the real campus, Grid 2 and GPS lines AGC
  lifts the deep record, where the reflections have died out and broadcast
  interference at about 185 MHz remains, until that is the peak (180-189 MHz
  with AGC against 298-428 MHz without, on 30 lines).
- An amplitude step's output is no longer the wave: an envelope has a much
  lower frequency than the wiggle it was taken from.

Stopping at a step's cached input costs no processing: `StepStack` keeps every
step's output. Steps after the first stopping step do not count.

The dominant frequency is the peak of the average amplitude spectrum, taken
with `nsgeo.spectrum.trace_spectra` (the Spectrum view's own maths), over the
traces that have one.
"""

from __future__ import annotations

import math

import numpy as np

from nsgeo.processing import Radargram, StepStack
from nsgeo.spectrum import spectrum_size, trace_spectra

__all__ = [
    "MEASURE_BEFORE_STEPS",
    "dominant_frequency_mhz",
    "measured_radargram",
    "wavelength_m",
    "wavelength_text",
    "wavelength_tip",
]

#: The steps the measurement stops before: the gains and the amplitude transforms.
MEASURE_BEFORE_STEPS: frozenset[str] = frozenset(
    {"gain_agc", "gain_parametric", "gain_curve", "amp_abs", "amp_square", "amp_envelope"}
)


def measured_radargram(stack: StepStack) -> Radargram | None:
    """The record the frequency is measured on: the stack's output just before
    its first enabled step in `MEASURE_BEFORE_STEPS`, the source when that is
    the first step, or `result()` when there is none. None without a source.
    A step it runs that refuses raises its own `ValueError`."""
    if stack.source is None:
        return None
    for i, (step, enabled) in enumerate(stack.entries):
        if enabled and step.name in MEASURE_BEFORE_STEPS:
            return stack.source if i == 0 else stack.intermediate(i - 1)
    return stack.result()


def dominant_frequency_mhz(rg: Radargram) -> float | None:
    """The peak of `rg`'s average amplitude spectrum, in MHz, averaged over the
    traces that have a spectrum. None when no trace has one, when the spectrum
    is flat zero, or when the peak is at 0 MHz (no wavelength to give)."""
    amplitude = trace_spectra(rg.data, rg.dt_ns)
    columns = ~np.isnan(amplitude).all(axis=0)
    if not columns.any():
        return None
    mean = amplitude[:, columns].mean(axis=1)
    row = int(np.argmax(mean))
    if not mean[row] > 0.0 or row == 0:
        return None
    _, df_mhz = spectrum_size(rg.data.shape[0], rg.dt_ns)
    return row * df_mhz


def wavelength_m(v_m_ns: float, f_mhz: float) -> float:
    """λ = v / f in metres, for a velocity in m/ns and a frequency in MHz.
    `ValueError` unless both are finite and positive."""
    for name, value in (("velocity", v_m_ns), ("frequency", f_mhz)):
        if not (math.isfinite(value) and value > 0.0):
            raise ValueError(f"a {name} must be positive and finite, got {value}")
    return 1000.0 * v_m_ns / f_mhz


def wavelength_text(lam_m: float) -> str:
    """`λ 0.27 m`: the read-out beside the velocity."""
    return f"λ {lam_m:.2f} m"


def wavelength_tip(f_mhz: float, lam_m: float) -> str:
    """The tooltip line: the frequency measured and the rule of thumb it serves."""
    return (
        f"Dominant frequency {f_mhz:.0f} MHz (whole line, before gain). "
        f"Smallest you can resolve ≈ λ/2 = {lam_m / 2:.2f} m"
    )
