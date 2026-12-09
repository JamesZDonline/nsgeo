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

# Measure's numbers for magnetometer traverses, tuned on the six Grad601 example grids
# (60 traverses of 240 readings, 30 x 30 m, two sensors, zigzag) on 2026-12-08, against
# `tests/test_destagger_mag_real_files.py`: each grid's value, its neighbour lag, unrelated
# traverses, orientation, injected moves of +0.30 and -0.50 m, two adjacent +0.30 m moves
# and a 0.02 m/traverse skew. Each field was varied alone with the rest at the radar values
# (end trim 0.5); the range given is where every one of those tests still passes. Within
# it, the value with the fewest "changes partway along" and "no clear match" notes on the
# six grids was taken, unless it was no better than the radar value by more than the
# notes' scatter (about 7 of 107): those picks together gave 30 notes against 24 for
# `change_m` alone, so the radar value is kept.
#
# A reading has one bin, so a traverse's shallow and deep halves are inert: only its first
# and second halves along it confirm or count against an own value. Real traverses sit off
# their neighbours by up to about 0.3 m along part of their length (a walker's pace is not
# even), so halves often disagree by 0.3 to 0.4 m where GPR's disagree by 0.05 to 0.09.
#
#   end_trim_m      0.5   works 0 to 2.0. Notes scatter (100 to 111) with no trend; 0.5
#                         keeps example3's near half (56 traverses used; 52 at 2.0).
#   lowpass_m       0.15  works 0.15 to 0.5; notes 106 to 113, no gain. Radar value.
#   highpass_m      3.0   works 3 to 5; at 6 and above the skew creates and removes own
#                         values. 4 gives 97 notes alone but 28 with change_m 0.6. Radar.
#   min_correlation 0.10  works 0.05 to 0.3; above 0.15 "changes" notes turn into "no clear
#                         match", the total barely moves (102 to 109). Unrelated traverses
#                         (example1 with example2) peak at 0.034, the real grids at 0.35 to
#                         0.61. Radar value.
#   clear_ratio     0.8   works 0.6 to 0.9, changes nothing. Radar value.
#   min_own_m       0.15  works 0.15 to 0.30; at 0.12 the skew removes own values
#                         (example1 traverses 43 and 45). Own values fall from 53 to 17 at
#                         0.30, notes unchanged. Radar value.
#   agree_m         0.12  works 0.10 to 0.15 (and at 0.25); at 0.18 and 0.20 the skew flips
#                         own values. With change_m 0.6, 0.10 to 0.15 all give 24 notes; 0.12
#                         is the middle of the range, with 45 own values against 53 at 0.15.
#   agree_fraction  0.3   works 0.2 to 0.5; notes 104 to 107. Radar value.
#   change_m        0.6   works 0.25 to 0.6 (the range tried); notes fall from 146 to 24
#                         across it, as halves that disagree by 0.3 to 0.6 m stop being
#                         named. The cost: a traverse that really changes partway along by
#                         less than about 0.6 m keeps the grid value with no note. On
#                         example1, a second half moved 0.8 m is named (tested); moved 0.3 or
#                         0.5 m it is not, and nor is 1.2 m (its halves then match nothing).
#                         0.45 names the 0.5 m move, with about 48 notes. At 1.0 even 0.8 m
#                         goes unnamed.
#   decisive_ratio  0.6   works 0.5 to 0.8; notes 105 to 109. Radar value.
#   own_gain        0.02  works 0 to 0.05, changes nothing. Radar value.
#
# With these values (grid value, its 95% half-width, traverses used; then own values,
# changes partway along and no clear match; then the median signed neighbour lag, which
# is 0.375 to 0.69 m at destagger 0):
#
#   example1  -0.254 +-0.025  60   4  4  0   +0.000
#   example2  -0.165 +-0.025  60   9  0  0   +0.063
#   example3  -0.280 +-0.045  56   8  4  1   -0.063
#   example4  -0.292 +-0.024  60   5  1  0   +0.125
#   example5  -0.335 +-0.030  60  10  4  0   +0.000
#   example6  -0.263 +-0.045  60   9 10  0   +0.000
#
# Clipped readings (about +-100 nT, example5's dipole) are kept: clipping at +-50 nT moves
# no grid value by more than 0.002 m (example5's by 0.0002 m).

#: Measure's numbers for magnetometer traverses, tuned on six Grad601 grids (above).
MAG_TUNING = replace(GPR_TUNING, end_trim_m=0.5, agree_m=0.12, change_m=0.6)
