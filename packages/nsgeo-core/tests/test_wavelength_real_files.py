"""The wavelength's frequency on real campus lines (#315).

The files are gitignored (see tests/real_data.py), so this skips on CI.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from nsgeo.io.dzt import read_header, read_samples
from nsgeo.processing import Radargram, StepStack, build_step
from nsgeo.wavelength import centre_frequency_mhz, enabled_bandpasses, measured_record

from tests.real_data import CAMPUS_LINES

pytestmark = pytest.mark.skipif(not CAMPUS_LINES, reason="no real DZT files in tests/data/local")


def _processed(path: Path, band: tuple[float, float]) -> StepStack:
    """The full stack `test_real_files.test_a_full_stack_runs_on_a_real_profile`
    runs, with the bandpass given."""
    header = read_header(path)
    stack = StepStack()
    stack.source = Radargram(
        data=read_samples(path)[0].astype(float), dt_ns=header.dt_ns, t0_ns=header.position_ns
    )
    stack.append(build_step("time_zero", mode="first_break", threshold=0.25))
    stack.append(build_step("dewow", window_ns=4.0))
    stack.append(build_step("bandpass", low_mhz=band[0], high_mhz=band[1]))
    stack.append(build_step("background_sliding", window_traces=200))
    stack.append(build_step("gain_agc", window_ns=20.0))
    return stack


@pytest.mark.parametrize("path", CAMPUS_LINES, ids=lambda p: p.name)
def test_a_campus_line_is_centred_near_its_350_mhz_antenna(path: Path) -> None:
    """Measured 2026-12-11 on the ten lines: 358-367 MHz raw, 323-331 through
    100-700 MHz, 285-290 through 100-400 MHz."""
    stack = _processed(path, (100.0, 700.0))
    assert 340.0 <= centre_frequency_mhz(stack.source) <= 390.0
    wide = centre_frequency_mhz(measured_record(stack.source, enabled_bandpasses(stack)))
    assert wide is not None and 305.0 <= wide <= 350.0
    stack = _processed(path, (100.0, 400.0))
    narrow = centre_frequency_mhz(measured_record(stack.source, enabled_bandpasses(stack)))
    assert narrow is not None and 270.0 <= narrow <= 305.0
