"""The wavelength's frequency on real campus lines (#315).

The files are gitignored (see tests/real_data.py), so this skips on CI.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from nsgeo.io.dzt import read_header, read_samples
from nsgeo.processing import Radargram, StepStack, build_step
from nsgeo.wavelength import dominant_frequency_mhz, measured_radargram

from tests.real_data import CAMPUS_LINES

pytestmark = pytest.mark.skipif(not CAMPUS_LINES, reason="no real DZT files in tests/data/local")


def _processed(path: Path) -> StepStack:
    """The full stack `test_real_files.test_a_full_stack_runs_on_a_real_profile` runs."""
    header = read_header(path)
    stack = StepStack()
    stack.source = Radargram(
        data=read_samples(path)[0].astype(float), dt_ns=header.dt_ns, t0_ns=header.position_ns
    )
    stack.append(build_step("time_zero", mode="first_break", threshold=0.25))
    stack.append(build_step("dewow", window_ns=4.0))
    stack.append(build_step("bandpass", low_mhz=100.0, high_mhz=700.0))
    stack.append(build_step("background_sliding", window_traces=200))
    stack.append(build_step("gain_agc", window_ns=20.0))
    return stack


@pytest.mark.parametrize("path", CAMPUS_LINES, ids=lambda p: p.name)
def test_a_campus_line_measures_its_antenna_not_the_interference(path: Path) -> None:
    """Measured 2026-12-11 on 30 lines of three surveys: 298-428 MHz before AGC,
    180-189 MHz (broadcast interference lifted by AGC) after it."""
    stack = _processed(path)
    f = dominant_frequency_mhz(measured_radargram(stack))
    assert f is not None and 280.0 <= f <= 450.0
    after_agc = dominant_frequency_mhz(stack.result())
    assert after_agc is not None and after_agc < 200.0
