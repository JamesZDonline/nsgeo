"""Measure the destagger a grid's lines need, from the lines themselves (#159), and a
magnetometer grid's from its traverses (M19b Plan B)."""

from __future__ import annotations

from nsgeo.destagger.mag import traverse_lines
from nsgeo.destagger.measure import (
    AXIS_FAILED,
    GPS,
    NO_NEIGHBOUR,
    TAPE,
    AxisResult,
    DestaggerResult,
    LineResult,
    LineStatus,
    MagLine,
    MeasureLine,
    MeasureStopped,
    measure_destagger,
    measure_mag,
    one_way_result,
)
from nsgeo.destagger.prepare import EnvelopeBins, envelope_bins
from nsgeo.destagger.tuning import GPR_TUNING, MAG_TUNING, Tuning

__all__ = [
    "AXIS_FAILED",
    "AxisResult",
    "DestaggerResult",
    "EnvelopeBins",
    "GPR_TUNING",
    "GPS",
    "LineResult",
    "LineStatus",
    "MAG_TUNING",
    "MagLine",
    "MeasureLine",
    "MeasureStopped",
    "NO_NEIGHBOUR",
    "TAPE",
    "Tuning",
    "envelope_bins",
    "measure_destagger",
    "measure_mag",
    "one_way_result",
    "traverse_lines",
]
