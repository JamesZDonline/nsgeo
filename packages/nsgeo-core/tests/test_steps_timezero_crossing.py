"""Time zero's `zero_crossing` mode (#210): 0 ns at the zero crossing into the
direct wave's first strong lobe, the edge the hyperbola tracer marks."""

from __future__ import annotations

import re

import nsgeo.processing.timezero  # noqa: F401  (registers the step)
import numpy as np
import pytest
from nsgeo._lobes import _STRONG_LOBE
from nsgeo.processing.base import Radargram, build_step, get_step
from nsgeo.processing.timezero import TimeZero, first_break_ns, zero_crossing_ns

from tests.planted import REAL_DT_NS, STRONG_LOBE, wavelet_at, wavelet_edge_ns
from tests.real_data import CAMPUS_LINES, DATA, real_radargram

#: Where the planted wavelet's first sample sits on the radar clock, chosen
#: off the sample grid so the crossing falls between samples.
_ONSET_NS = 3.07


def _direct_wave(
    n_samples: int = 160, n_traces: int = 30, t0_ns: float = -2.0, scale: float = 1.0
) -> Radargram:
    """A line whose every trace carries the measured wavelet (`REAL_WAVELET`)
    as its direct wave, starting at `_ONSET_NS`, and nothing else."""
    times = t0_ns + np.arange(n_samples) * REAL_DT_NS
    trace = scale * wavelet_at(times - _ONSET_NS)
    data = np.repeat(trace[:, None], n_traces, axis=1)
    return Radargram(data=data, dt_ns=REAL_DT_NS, t0_ns=t0_ns)


def _planted_edge_ns() -> float:
    return _ONSET_NS + wavelet_edge_ns()


def test_the_rule_is_the_tracers():
    """One definition of "strong": the tracer's, which the planted wavelet's
    edge is also read with."""
    assert STRONG_LOBE == _STRONG_LOBE


def test_the_mode_is_offered_and_first_break_stays_the_default():
    spec = next(s for s in get_step("time_zero").schema() if s.name == "mode")
    assert spec.choices == ("first_break", "zero_crossing", "sample")
    assert spec.default == "first_break"
    assert build_step("time_zero").params["mode"] == "first_break"
    assert "zero_crossing" in spec.help


def test_zero_lands_on_the_crossing_into_the_first_strong_lobe_between_samples():
    rg = _direct_wave()
    out = build_step("time_zero", mode="zero_crossing").apply(rg)
    edge = _planted_edge_ns()
    assert out.zero_ns == pytest.approx(edge, abs=0.02)
    assert zero_crossing_ns(rg) == pytest.approx(out.zero_ns)
    # Between samples: not on the grid of the line's rows.
    off_grid = (edge - rg.t0_ns) / rg.dt_ns % 1.0
    assert 0.1 < off_grid < 0.9
    assert out.zero_set is True


def test_the_row_before_the_crossing_is_kept_so_the_first_row_reads_just_before_zero():
    rg = _direct_wave()
    out = build_step("time_zero", mode="zero_crossing").apply(rg)
    assert -rg.dt_ns < out.t0_ns <= 0.0
    # Every kept row keeps its radar time.
    k = rg.n_samples - out.n_samples
    np.testing.assert_allclose(out.to_radar_ns(out.times_ns()), rg.to_radar_ns(rg.times_ns())[k:])
    # The crossing lies between the first two kept rows.
    assert out.times_ns()[0] <= 0.0 < out.times_ns()[1]


def test_zero_is_not_the_faint_precursor_nor_the_first_break():
    rg = _direct_wave()
    out = build_step("time_zero", mode="zero_crossing").apply(rg)
    assert out.zero_ns > first_break_ns(rg) + 0.5


def test_a_second_zero_crossing_time_zero_changes_nothing():
    once = build_step("time_zero", mode="zero_crossing").apply(_direct_wave())
    twice = build_step("time_zero", mode="zero_crossing").apply(once)
    assert twice.n_samples == once.n_samples
    assert twice.zero_ns == pytest.approx(once.zero_ns, abs=1e-9)
    assert twice.t0_ns == pytest.approx(once.t0_ns, abs=1e-9)


def test_the_edge_does_not_depend_on_how_bright_the_line_is():
    dim = build_step("time_zero", mode="zero_crossing").apply(_direct_wave(scale=0.01))
    bright = build_step("time_zero", mode="zero_crossing").apply(_direct_wave(scale=100.0))
    assert dim.zero_ns == pytest.approx(bright.zero_ns, abs=1e-9)


def test_leading_blank_traces_and_a_bad_sample_do_not_move_the_edge():
    rg = _direct_wave()
    data = rg.data.copy()
    data[:, :5] = 0.0
    data[40, 10] = np.nan
    data[41, 11] = np.inf
    out = build_step("time_zero", mode="zero_crossing").apply(rg.replace(data=data))
    assert out.zero_ns == pytest.approx(_planted_edge_ns(), abs=0.02)


def test_an_all_zero_line_is_refused_by_name():
    rg = Radargram(data=np.zeros((100, 20)), dt_ns=0.2, t0_ns=0.0)
    with pytest.raises(
        ValueError,
        match=re.escape("Time zero found no direct wave: every sample on this line is zero."),
    ):
        build_step("time_zero", mode="zero_crossing").apply(rg)


def test_a_weak_direct_wave_is_refused_by_name():
    """Traces that do not agree on the direct wave (here, half of them flipped)
    leave no direct wave on their mean: nothing to read an edge on."""
    rng = np.random.default_rng(210)
    rg = _direct_wave()
    data = rg.data * rng.choice([-1.0, 1.0], size=rg.n_traces)[None, :]
    data += 0.05 * rng.standard_normal(data.shape)
    with pytest.raises(ValueError, match=re.escape("Time zero found no clear direct wave")):
        build_step("time_zero", mode="zero_crossing").apply(rg.replace(data=data))


def test_a_clipped_direct_wave_is_refused_by_name():
    """A direct wave cut flat at the recorder's limit has lost the peak that
    "strong" is measured against."""
    rg = _direct_wave(scale=3.0)
    clipped = rg.replace(data=np.clip(rg.data, -1.0, 1.0))
    with pytest.raises(ValueError, match=re.escape("the direct wave is clipped")):
        build_step("time_zero", mode="zero_crossing").apply(clipped)
    # first_break still runs on it, as before.
    build_step("time_zero").apply(clipped)


def test_an_unknown_mode_names_all_three():
    """`build_step` refuses it first; the step built directly still says which
    modes there are."""
    with pytest.raises(ValueError, match="'first_break', 'zero_crossing' or 'sample'"):
        TimeZero(mode="vibes").apply(_direct_wave())


@pytest.mark.skipif(not CAMPUS_LINES, reason="no real DZT files in tests/data/local")
def test_on_a_campus_line_zero_sits_about_four_samples_after_the_first_break():
    # Measured 2026-12-04: first break -0.476 ns, zero crossing 0.418 ns on the
    # radar clock (dt 0.2165 ns).
    rg = real_radargram(DATA / "FILE__007.DZT")
    out = build_step("time_zero", mode="zero_crossing").apply(rg)
    assert out.zero_ns == pytest.approx(0.418, abs=0.005)
    assert out.zero_ns - first_break_ns(rg) == pytest.approx(0.894, abs=0.005)
