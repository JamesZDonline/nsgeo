"""The wavelength at the centre frequency of a line's raw record and its bandpass (#315)."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo import wavelength
from nsgeo.processing import Radargram, StepStack, build_step
from nsgeo.spectrum import spectrum_size
from nsgeo.wavelength import (
    FLOOR_MHZ,
    centre_frequency_mhz,
    enabled_bandpasses,
    measured_record,
    wavelength_m,
    wavelength_text,
    wavelength_tip,
)

DT_NS = 0.2
N = 512


def _sine(freq_mhz: float, amplitude: float = 1.0, n_traces: int = 3) -> np.ndarray:
    t_s = np.arange(N) * DT_NS * 1e-9
    trace = amplitude * np.sin(2 * np.pi * freq_mhz * 1e6 * t_s)
    return np.repeat(trace[:, None], n_traces, axis=1)


def _rg(data: np.ndarray) -> Radargram:
    return Radargram(data=data, dt_ns=DT_NS, t0_ns=0.0)


def _bandpass(low: float, high: float) -> object:
    return build_step("bandpass", low_mhz=low, high_mhz=high)


def _stack(*steps: object) -> StepStack:
    stack = StepStack()
    stack.source = _rg(_sine(300.0) + _sine(600.0, 0.4))
    for step in steps:
        stack.append(step)
    return stack


def test_wavelength_is_velocity_over_frequency() -> None:
    assert wavelength_m(0.1, 300.0) == pytest.approx(1 / 3)
    assert wavelength_m(0.08, 400.0) == pytest.approx(0.2)


@pytest.mark.parametrize(
    ("v", "f"),
    [(0.0, 300.0), (-0.1, 300.0), (0.1, 0.0), (float("nan"), 300.0), (0.1, float("inf"))],
)
def test_wavelength_refuses_nonsense(v: float, f: float) -> None:
    with pytest.raises(ValueError):
        wavelength_m(v, f)


def test_the_texts() -> None:
    assert wavelength_text(1 / 3) == "λ 0.33 m"
    assert wavelength_tip(300.0, 1 / 3, bandpassed=False) == (
        "Centre frequency 300 MHz (raw record). "
        "Smallest you can resolve ≈ λ/2 = 0.17 m, a little more at depth"
    )
    assert wavelength_tip(300.0, 1 / 3, bandpassed=True) == (
        "Centre frequency 300 MHz (raw record + bandpass). "
        "Smallest you can resolve ≈ λ/2 = 0.17 m, a little more at depth"
    )


def test_a_sine_line_is_centred_on_its_frequency() -> None:
    assert centre_frequency_mhz(_rg(_sine(300.0))) == pytest.approx(300.0, abs=2.0)


def test_two_tones_are_weighted_by_their_amplitudes() -> None:
    """The amplitude-weighted centre of 300 MHz at 1 and 600 MHz at 0.4."""
    f = centre_frequency_mhz(_rg(_sine(300.0) + _sine(600.0, 0.4)))
    assert f == pytest.approx((300.0 + 0.4 * 600.0) / 1.4, abs=5.0)


def test_nothing_below_the_floor_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    """A raw record can hold a strong slow drift (the "wow" Dewow removes); the
    floor keeps its main lobe out of the centre."""
    assert FLOOR_MHZ == 50.0
    rows, df = spectrum_size(N, DT_NS)
    low, high = int(FLOOR_MHZ // df) - 1, round(300.0 / df)
    amplitude = np.zeros((rows, 1))
    amplitude[low], amplitude[high] = 100.0, 1.0
    monkeypatch.setattr(wavelength, "trace_spectra", lambda data, dt: amplitude)
    assert centre_frequency_mhz(_rg(_sine(300.0))) == pytest.approx(high * df)


def test_a_strong_drift_barely_moves_it() -> None:
    """10 MHz at three times the signal: its main lobe is below the floor, and
    only what leaks above it (a few percent here) is left."""
    assert centre_frequency_mhz(_rg(_sine(300.0) + _sine(10.0, 3.0))) == pytest.approx(
        300.0, rel=0.1
    )


def test_traces_that_are_not_finite_are_left_out() -> None:
    data = _sine(300.0, n_traces=4)
    data[:, 1] = np.nan
    assert centre_frequency_mhz(_rg(data)) == pytest.approx(300.0, abs=2.0)
    assert centre_frequency_mhz(_rg(np.full((N, 3), np.nan))) is None


def test_a_flat_record_has_no_frequency() -> None:
    assert centre_frequency_mhz(_rg(np.zeros((N, 3)))) is None


def test_only_enabled_bandpasses_count() -> None:
    first, second = _bandpass(100.0, 700.0), _bandpass(200.0, 500.0)
    stack = _stack(
        build_step("dewow", window_ns=4.0),
        first,
        build_step("gain_agc", window_ns=20.0),
        build_step("background_mean"),
        _bandpass(450.0, 750.0),
        second,
    )
    stack.set_enabled(4, False)
    assert enabled_bandpasses(stack) == (first, second)
    assert enabled_bandpasses(_stack(build_step("dewow", window_ns=4.0))) == ()


def test_no_bandpass_measures_the_raw_record_itself() -> None:
    stack = _stack(build_step("dewow", window_ns=4.0), build_step("gain_agc", window_ns=20.0))
    assert measured_record(stack.source, enabled_bandpasses(stack)) is stack.source


def test_a_bandpass_moves_the_centre() -> None:
    """300 MHz at 1 and 600 MHz at 0.4: a 450-750 MHz band leaves the 600."""
    stack = _stack(_bandpass(450.0, 750.0), build_step("gain_agc", window_ns=20.0))
    rg = measured_record(stack.source, enabled_bandpasses(stack))
    assert centre_frequency_mhz(rg) == pytest.approx(600.0, abs=10.0)


def test_bandpasses_run_in_turn_on_the_raw_record() -> None:
    """Steps between them (here a gain and a background removal) are not run."""
    stack = _stack(
        _bandpass(100.0, 700.0),
        build_step("gain_agc", window_ns=20.0),
        build_step("background_mean"),
        _bandpass(450.0, 750.0),
    )
    rg = measured_record(stack.source, enabled_bandpasses(stack))
    expected = _bandpass(450.0, 750.0).apply(_bandpass(100.0, 700.0).apply(stack.source))
    np.testing.assert_allclose(rg.data, expected.data)


def test_a_refusing_bandpass_raises() -> None:
    # 5000 MHz is past the 2500 MHz Nyquist of a 0.2 ns sample interval.
    stack = _stack(_bandpass(100.0, 5000.0))
    with pytest.raises(ValueError):
        measured_record(stack.source, enabled_bandpasses(stack))
