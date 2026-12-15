"""The wavelength at a line's centre frequency, for the Profile panel's velocity
read-out (#315).

The smallest thing a radargram resolves is, as a rule of thumb, about half a
wavelength, and λ = v / f. It is a ballpark, so the frequency is measured from
the line itself rather than taken from the antenna's rated frequency, on the
plainest record that answers "what waves is this antenna putting into this
ground": the raw record, put through the line's enabled Bandpass steps and
nothing else.

- The raw record is dominated by the pulse the antenna puts into the ground, so
  its spectrum is steady from line to line and its centre sits near the
  antenna's rated frequency (356-405 MHz over 120 lines of five surveys from a
  350 MHz antenna).
- A bandpass changes which frequencies the picture can show, so it counts.
- The other steps do not change which wavelengths exist; they remove arrivals
  or rescale them. Measured after them the number was worse, not better: once
  background removal takes out the direct wave, what is left is reflections
  mixed with noise, whose spectrum is flat-topped, so its peak hopped by about
  120 MHz between neighbouring lines; AGC lifted broadcast interference at about
  185 MHz to the top on every local line.

Reflections from depth come back somewhat lower in frequency, because the ground
absorbs high frequencies first, so the tooltip says resolution there is a
little coarser.

The centre is the amplitude-weighted mean frequency of the average amplitude
spectrum (`nsgeo.spectrum.trace_spectra`, the Spectrum view's own maths) over
the traces that have one, above `FLOOR_MHZ`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

from nsgeo.processing import Radargram, StepStack
from nsgeo.spectrum import spectrum_size, trace_spectra

__all__ = [
    "FLOOR_MHZ",
    "centre_frequency_mhz",
    "enabled_bandpasses",
    "measured_record",
    "wavelength_m",
    "wavelength_text",
    "wavelength_tip",
]

#: Frequencies below this are left out of the centre. A raw record can hold a
#: strong slow drift (the "wow" Dewow removes): 10 MHz at three times a 300 MHz
#: signal pulls the centre to 104 MHz with no floor, 248 with 25 and 278 with 50.
#: On the local raw lines the floor changes the centre by under 1 MHz. The cost
#: is at the low end: a 100 MHz antenna reads about 5% high, and below that the
#: number is not to be trusted.
FLOOR_MHZ = 50.0


def enabled_bandpasses(stack: StepStack) -> tuple[Any, ...]:
    """The stack's enabled Bandpass steps, in their order."""
    return tuple(step for step, enabled in stack.entries if enabled and step.name == "bandpass")


def measured_record(source: Radargram, bandpasses: Sequence[Any]) -> Radargram:
    """`source` put through each of `bandpasses` in turn: the record the centre
    frequency is measured on. `source` itself when there are none. A bandpass
    that refuses raises its own `ValueError`, as it does in the stack."""
    rg = source
    for step in bandpasses:
        rg = step.apply(rg)
    return rg


def centre_frequency_mhz(rg: Radargram) -> float | None:
    """The amplitude-weighted mean frequency, in MHz, of `rg`'s average
    amplitude spectrum above `FLOOR_MHZ`, averaged over the traces that have a
    spectrum. None when no trace has one or nothing above the floor is left."""
    amplitude = trace_spectra(rg.data, rg.dt_ns)
    columns = ~np.isnan(amplitude).all(axis=0)
    if not columns.any():
        return None
    mean = amplitude[:, columns].mean(axis=1)
    _, df_mhz = spectrum_size(rg.data.shape[0], rg.dt_ns)
    freqs = np.arange(mean.size) * df_mhz
    above = freqs >= FLOOR_MHZ
    weight = float(mean[above].sum())
    if not weight > 0.0:
        return None
    return float((freqs[above] * mean[above]).sum() / weight)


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


def wavelength_tip(f_mhz: float, lam_m: float, *, bandpassed: bool) -> str:
    """The tooltip line: the frequency measured, on what, and the rule of thumb
    it serves."""
    record = "raw record + bandpass" if bandpassed else "raw record"
    return (
        f"Centre frequency {f_mhz:.0f} MHz ({record}). "
        f"Smallest you can resolve ≈ λ/2 = {lam_m / 2:.2f} m, a little more at depth"
    )
