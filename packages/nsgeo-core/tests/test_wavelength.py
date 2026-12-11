"""The wavelength at a line's own dominant frequency (#315)."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo import wavelength
from nsgeo.processing import Radargram, StepStack, available_steps, build_step
from nsgeo.spectrum import spectrum_size
from nsgeo.wavelength import (
    MEASURE_BEFORE_STEPS,
    dominant_frequency_mhz,
    measured_radargram,
    wavelength_m,
    wavelength_text,
    wavelength_tip,
)

DT_NS = 0.2

#: What each stopping step needs beyond its defaults.
STOP_PARAMS: dict[str, dict] = {"gain_curve": {"points": [[0.0, 0.0], [50.0, 20.0]]}}


def _sine(freq_mhz: float, n: int, dt_ns: float, n_traces: int = 3) -> np.ndarray:
    t_s = np.arange(n) * dt_ns * 1e-9
    trace = np.sin(2 * np.pi * freq_mhz * 1e6 * t_s)
    return np.repeat(trace[:, None], n_traces, axis=1)


def _rg(data: np.ndarray) -> Radargram:
    return Radargram(data=data, dt_ns=DT_NS, t0_ns=0.0)


def _stack(*steps: object) -> StepStack:
    stack = StepStack()
    stack.source = _rg(_sine(300.0, 512, DT_NS))
    for step in steps:
        stack.append(step)
    return stack


def _dewow() -> object:
    return build_step("dewow", window_ns=4.0)


def _agc() -> object:
    return build_step("gain_agc", window_ns=20.0)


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
    assert wavelength_tip(300.0, 1 / 3) == (
        "Dominant frequency 300 MHz (whole line, before gain). "
        "Smallest you can resolve ≈ λ/2 = 0.17 m"
    )


def test_a_sine_line_peaks_at_its_frequency() -> None:
    _, df = spectrum_size(512, DT_NS)
    assert abs(dominant_frequency_mhz(_rg(_sine(300.0, 512, DT_NS))) - 300.0) <= df


def test_traces_that_are_not_finite_are_left_out() -> None:
    data = _sine(300.0, 512, DT_NS, n_traces=4)
    data[:, 1] = np.nan
    _, df = spectrum_size(512, DT_NS)
    assert abs(dominant_frequency_mhz(_rg(data)) - 300.0) <= df
    assert dominant_frequency_mhz(_rg(np.full((512, 3), np.nan))) is None


def test_a_flat_record_has_no_frequency() -> None:
    assert dominant_frequency_mhz(_rg(np.zeros((512, 3)))) is None


def test_a_peak_at_zero_mhz_gives_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        wavelength, "trace_spectra", lambda data, dt: np.array([[5.0], [1.0], [0.5]])
    )
    assert dominant_frequency_mhz(_rg(_sine(300.0, 512, DT_NS))) is None


def test_the_stopping_steps_are_the_gains_and_amplitude_transforms() -> None:
    assert {
        "gain_agc",
        "gain_parametric",
        "gain_curve",
        "amp_abs",
        "amp_square",
        "amp_envelope",
    } == MEASURE_BEFORE_STEPS
    assert set(available_steps()) >= MEASURE_BEFORE_STEPS


def test_no_source_means_nothing_to_measure() -> None:
    assert measured_radargram(StepStack()) is None


def test_no_stopping_step_measures_the_result() -> None:
    stack = _stack(_dewow())
    assert measured_radargram(stack) is stack.result()


def test_the_output_before_the_first_gain_is_measured() -> None:
    stack = _stack(_dewow(), _agc(), build_step("bandpass", low_mhz=100.0, high_mhz=700.0))
    assert measured_radargram(stack) is stack.intermediate(0)


def test_two_gains_stop_it_at_the_first() -> None:
    """AGC then a gain curve (or a gain then an envelope) is a real stack: measuring
    before the second would put the AGC-lifted interference back on the peak."""
    stack = _stack(
        _dewow(),
        _agc(),
        build_step("bandpass", low_mhz=100.0, high_mhz=700.0),
        build_step("gain_curve", **STOP_PARAMS["gain_curve"]),
    )
    assert measured_radargram(stack) is stack.intermediate(0)


def test_a_gain_first_measures_the_source() -> None:
    stack = _stack(_agc(), _dewow())
    assert measured_radargram(stack) is stack.source


@pytest.mark.parametrize("name", sorted(MEASURE_BEFORE_STEPS))
def test_every_stopping_step_stops_it(name: str) -> None:
    stack = _stack(_dewow(), build_step(name, **STOP_PARAMS.get(name, {})))
    assert measured_radargram(stack) is stack.intermediate(0)


def test_a_disabled_gain_step_does_not_stop_it() -> None:
    stack = _stack(_dewow(), _agc(), build_step("bandpass", low_mhz=100.0, high_mhz=700.0))
    stack.set_enabled(1, False)
    assert measured_radargram(stack) is stack.result()


def test_a_refusing_step_before_the_gain_raises() -> None:
    # 5000 MHz is past the 2500 MHz Nyquist of a 0.2 ns sample interval.
    stack = _stack(build_step("bandpass", low_mhz=100.0, high_mhz=5000.0), _agc())
    with pytest.raises(ValueError):
        measured_radargram(stack)
