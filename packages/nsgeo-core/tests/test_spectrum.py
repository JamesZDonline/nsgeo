"""Per-trace amplitude spectra for the Profile panel's Spectrum view (#34)."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.spectrum import open_extent_mhz, spectrum_size, to_db, trace_spectra


def _sine(freq_mhz: float, n: int, dt_ns: float, n_traces: int = 3) -> np.ndarray:
    t_s = np.arange(n) * dt_ns * 1e-9
    trace = np.sin(2 * np.pi * freq_mhz * 1e6 * t_s)
    return np.repeat(trace[:, None], n_traces, axis=1)


def test_spectrum_size_matches_bandpass_padding() -> None:
    n_freq, df = spectrum_size(512, 0.2165)
    assert n_freq == 513
    assert df == pytest.approx(1000.0 / (1024 * 0.2165))
    assert spectrum_size(195, 0.2)[0] == 257


@pytest.mark.parametrize(("n", "dt"), [(0, 0.2), (10, 0.0), (10, -1.0)])
def test_spectrum_size_refuses_nonsense(n: int, dt: float) -> None:
    with pytest.raises(ValueError):
        spectrum_size(n, dt)


def test_sine_peaks_at_its_frequency() -> None:
    data = _sine(300.0, 512, 0.2)
    amp = trace_spectra(data, 0.2)
    n_freq, df = spectrum_size(512, 0.2)
    assert amp.shape == (n_freq, 3)
    for col in range(3):
        assert abs(int(np.argmax(amp[:, col])) * df - 300.0) <= df


def test_dc_offset_is_removed() -> None:
    # An offset 1000 times the signal changes nothing: without demeaning it would
    # put the strongest value at 0 MHz.
    data = _sine(300.0, 512, 0.2)
    plain = to_db(trace_spectra(data, 0.2))
    offset = to_db(trace_spectra(data + 1000.0, 0.2))
    np.testing.assert_allclose(offset, plain, atol=1e-6)
    assert np.all(offset[0] < -30.0)


def test_taper_suppresses_edge_leakage() -> None:
    # 300 MHz over 512 x 0.2 ns is 30.72 periods: the record's ends do not meet.
    data = _sine(300.0, 512, 0.2)
    _, df = spectrum_size(512, 0.2)
    band = slice(int(1500 / df), int(2000 / df))
    tapered = to_db(trace_spectra(data, 0.2, taper_frac=0.1))[band].mean()
    bare = to_db(trace_spectra(data, 0.2, taper_frac=0.0))[band].mean()
    assert tapered <= bare - 15.0


def test_non_finite_trace_is_a_nan_column() -> None:
    data = _sine(300.0, 128, 0.2)
    data[5, 1] = np.nan
    amp = trace_spectra(data, 0.2)
    assert np.isnan(amp[:, 1]).all()
    assert np.isfinite(amp[:, [0, 2]]).all()
    db = to_db(amp)
    assert np.nanmax(db) == pytest.approx(0.0)
    assert np.isnan(db[:, 1]).all()


def test_to_db_all_zero_is_all_nan() -> None:
    assert np.isnan(to_db(np.zeros((5, 3)))).all()


def test_to_db_zero_amplitude_is_minus_infinity() -> None:
    db = to_db(np.array([[2.0, 0.0], [1.0, np.nan]]))
    assert db[0, 0] == pytest.approx(0.0)
    assert db[1, 0] == pytest.approx(20 * np.log10(0.5))
    assert db[0, 1] == -np.inf
    assert np.isnan(db[1, 1])


def test_open_extent_finds_the_60db_edge() -> None:
    falling = np.repeat((-10.0 * np.arange(20))[:, None], 4, axis=1)
    assert open_extent_mhz(falling, 5.0) == pytest.approx(30.0)


def test_open_extent_flat_or_blank_is_nyquist() -> None:
    assert open_extent_mhz(np.zeros((20, 4)), 5.0) == pytest.approx(95.0)
    assert open_extent_mhz(np.full((20, 4), np.nan), 5.0) == pytest.approx(95.0)


def test_open_extent_is_never_under_four_bins() -> None:
    lone = np.full((20, 4), -np.inf)
    lone[0] = 0.0
    assert open_extent_mhz(lone, 5.0) == pytest.approx(20.0)
