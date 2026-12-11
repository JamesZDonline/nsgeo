"""Measure's tuned numbers as a setting per instrument (M19b Plan B).

The radar tuning must hold exactly the numbers Measure has always used, and every step
that used one of those numbers must read it from the tuning it is given.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from nsgeo.destagger import GPR_TUNING, LineStatus, Tuning, measure_destagger, per_line, profiles
from nsgeo.destagger.profiles import STEP_M, grid_peak, line_profiles, usable_m

from tests.destagger_data import GRID1_LENGTH, lines_for, needs_grid1
from tests.real_data import GPS_LINES


@pytest.fixture(scope="module")
def grid1_lines():
    return lines_for(GPS_LINES, GRID1_LENGTH)


def test_the_radar_tuning_holds_the_numbers_measure_always_used():
    assert Tuning(2.0, 0.15, 3.0, 0.10, 0.8, 0.15, 0.15, 0.3, 0.30, 0.6, 0.02) == GPR_TUNING
    assert (profiles.END_TRIM_M, profiles.LOWPASS_M, profiles.HIGHPASS_M) == (2.0, 0.15, 3.0)
    assert (profiles.MIN_CORRELATION, profiles.CLEAR_RATIO) == (0.10, 0.8)
    assert (per_line.MIN_OWN_M, per_line.CHANGE_M, per_line.OWN_GAIN) == (0.15, 0.30, 0.02)
    assert (per_line.AGREE_M, per_line.AGREE_FRACTION, per_line.DECISIVE_RATIO) == (
        0.15,
        0.3,
        0.6,
    )


def test_usable_m_trims_what_the_tuning_says():
    along = np.arange(0.0, 10.0 + 1e-9, 0.125)
    assert usable_m(along, None) == pytest.approx(6.0)
    assert usable_m(along, None, replace(GPR_TUNING, end_trim_m=0.5)) == pytest.approx(9.0)


def test_line_profiles_keep_all_but_the_tunings_end_trim():
    along = np.arange(80) / 8.0  # 0 to 9.875 m
    data = np.random.default_rng(0).normal(size=(1, 80))
    axis = np.arange(0.0, 9.875 + 1e-9, STEP_M)
    _, valid = line_profiles(
        data, along, axis, np.ones(1), np.arange(1), None, replace(GPR_TUNING, end_trim_m=0.5)
    )
    assert axis[valid].min() == pytest.approx(0.5, abs=STEP_M)
    assert axis[valid].max() == pytest.approx(9.375, abs=STEP_M)


def test_grid_peak_judges_clear_with_the_tunings_minimum_correlation():
    lags = np.arange(-50, 51)
    curves = np.tile(0.3 * np.exp(-((lags * STEP_M / 0.1) ** 2)), (6, 1))
    assert grid_peak(curves, curves, 50).clear
    assert not grid_peak(curves, curves, 50, tuning=replace(GPR_TUNING, min_correlation=0.5)).clear


@needs_grid1
def test_per_line_reads_its_thresholds_from_the_tuning(grid1_lines):
    assert any(r.status is LineStatus.OWN for r in measure_destagger(grid1_lines).lines.values())
    strict = measure_destagger(grid1_lines, tuning=replace(GPR_TUNING, min_own_m=1.0))
    assert not any(r.status is LineStatus.OWN for r in strict.lines.values())
