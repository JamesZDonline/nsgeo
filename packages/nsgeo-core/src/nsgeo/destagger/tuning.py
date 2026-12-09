"""The numbers Measure was tuned with, one set per kind of instrument (M19b Plan B).

Measure's comparison is shared by every instrument (M19 spec, call 4, §11), but the
numbers it was tuned with are not: a radar line and a magnetometer traverse differ in
how much of each end is unreliable, in the length of their features, and in how well
neighbours match. Each set is a `Tuning`. This module imports nothing from `nsgeo`, so
the steps that read a tuning can import it without a cycle.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

__all__ = ["GPR_TUNING", "MAG_TUNING", "Tuning"]


@dataclass(frozen=True)
class Tuning:
    """The numbers Measure was tuned with for one kind of instrument.

    `end_trim_m`, `lowpass_m` and `highpass_m` shape each profile (`profiles.line_profiles`);
    `min_correlation` and `clear_ratio` say when a peak is clear (`profiles.is_clear`); the
    rest are the per-line thresholds (`per_line`), whose comments say what each one does.
    """

    end_trim_m: float
    lowpass_m: float
    highpass_m: float
    min_correlation: float
    clear_ratio: float
    min_own_m: float
    agree_m: float
    agree_fraction: float
    change_m: float
    decisive_ratio: float
    own_gain: float


#: Measure's numbers for GPR lines, tuned on the GPS survey's Grids 1 and 2 (2026-11-11).
#: Why each has its value is written beside its alias in `profiles` and `per_line`.
GPR_TUNING = Tuning(
    end_trim_m=2.0,
    lowpass_m=0.15,
    highpass_m=3.0,
    min_correlation=0.10,
    clear_ratio=0.8,
    min_own_m=0.15,
    agree_m=0.15,
    agree_fraction=0.3,
    change_m=0.30,
    decisive_ratio=0.6,
    own_gain=0.02,
)

#: Measure's numbers for magnetometer traverses: the radar values with a 0.5 m end trim,
#: until tuned on real grids.
MAG_TUNING = replace(GPR_TUNING, end_trim_m=0.5)
