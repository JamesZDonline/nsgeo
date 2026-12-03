"""The gate: a line's record, compacted to its kept traces (trim spec §5.2)."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry import GridPlacement, TrackPlacement
from nsgeo.geometry.track import TrackFix
from nsgeo.model import Line, Trim
from nsgeo.model.gate import kept_radargram, line_record
from nsgeo.processing import Radargram, available_steps, build_step, default_params, required_params

from tests.synthetic import write_dzt
from tests.test_measuring_axis import CARRY_AT
from tests.test_measuring_axis import _gps as _lagging_gps
from tests.test_measuring_axis import _line as _axis_line

N = 30


#: A value for every parameter a step makes the user choose.
REQUIRED_VALUES = {
    "low_mhz": 100.0,
    "high_mhz": 400.0,
    "points": [[0.0, 1.0], [10.0, 2.0]],
    "velocity_m_ns": 0.1,
    "end_ns": 20.0,
}


def _rg(n_traces: int = 6) -> Radargram:
    data = np.arange(3 * n_traces, dtype=float).reshape(3, n_traces)
    return Radargram(data=data, dt_ns=0.5, t0_ns=0.0, dx_m=0.1)


def _line(tmp_path, placement, trims=()):
    p = tmp_path / "L0.DZT"
    rng = np.random.default_rng(3)
    write_dzt(p, rng.integers(-1000, 1000, (512, N)).astype(np.int32), traces_per_metre=10.0)
    return dataclasses.replace(Line.open(p, placement), trims=tuple(trims))


def _tape():
    return GridPlacement(grid_id="G1", axis="y", offset=0.0, start_along=0.0)


def _gps(**kw):
    fixes = tuple(
        TrackFix(trace=t, x=x, y=0.0, lat=45.2, lon=10.5, quality=4)
        for t, x in ((0, 0.0), (14, 1.4), (15, 3.0), (29, 4.4))
    )
    return TrackPlacement(fixes=fixes, crs="LOCAL", **kw)


def test_compact_keeps_original_numbers():
    rg = _rg()
    out = rg.compact(np.array([0, 1, 4, 5]))
    np.testing.assert_array_equal(out.trace_index, [0, 1, 4, 5])
    np.testing.assert_array_equal(out.data, rg.data[:, [0, 1, 4, 5]])


def test_compact_twice_composes():
    once = _rg().compact(np.array([0, 1, 4, 5]))
    twice = once.compact(np.array([1, 2, 3]))
    np.testing.assert_array_equal(twice.trace_index, [1, 4, 5])
    np.testing.assert_array_equal(twice.data, _rg().data[:, [1, 4, 5]])


def test_compact_takes_trace_x_m_along():
    rg = dataclasses.replace(_rg(), trace_x_m=np.arange(6) * 2.0)
    out = rg.compact(np.array([1, 5]))
    np.testing.assert_array_equal(out.trace_x_m, [2.0, 10.0])


def test_expanded_puts_nan_in_trimmed_columns():
    rg = _rg()
    out = rg.compact(np.array([0, 1, 4, 5])).expanded(6)
    assert out.data.shape == (3, 6)
    assert np.all(np.isnan(out.data[:, 2:4]))
    np.testing.assert_array_equal(out.data[:, [0, 1, 4, 5]], rg.data[:, [0, 1, 4, 5]])
    assert out.trace_x_m is None
    assert out.trace_index is None


def test_trace_index_length_is_checked():
    with pytest.raises(ValueError):
        dataclasses.replace(_rg(), trace_index=np.arange(5))


def test_kept_radargram_without_trims_is_today(tmp_path):
    line = _line(tmp_path, _tape())
    profile = line.load()[0]
    rg = kept_radargram(line, profile)
    assert rg.trace_index is None
    assert rg.trace_x_m is None
    np.testing.assert_array_equal(rg.data, Radargram.from_profile(profile).data)


def test_kept_radargram_with_every_trace_trimmed(tmp_path):
    line = _line(tmp_path, _tape(), trims=[Trim(0, N - 1)])
    rg = kept_radargram(line, line.load()[0])
    assert rg.n_traces == 0
    out = rg.expanded(N)
    assert out.data.shape[1] == N
    assert np.all(np.isnan(out.data))


def test_kept_radargram_tape_line_gets_wheel_distance(tmp_path):
    line = _line(tmp_path, _tape(), trims=[Trim(5, 9)])
    rg = kept_radargram(line, line.load()[0])
    np.testing.assert_allclose(rg.trace_x_m, line.kept_index() * rg.dx_m)
    np.testing.assert_array_equal(rg.trace_index, line.kept_index())


def test_line_record_tape_is_plain(tmp_path):
    line = _line(tmp_path, _tape())
    rg = line_record(line)
    assert rg.trace_x_m is None and rg.trace_index is None
    assert rg.n_traces == N


def test_line_record_tape_with_trims(tmp_path):
    line = _line(tmp_path, _tape(), trims=[Trim(5, 9)])
    rg = line_record(line)
    assert rg.n_traces == N - 5
    np.testing.assert_allclose(rg.trace_x_m, line.kept_index() * rg.dx_m)


def test_line_record_gps_not_even_carries_the_measuring_axis(tmp_path):
    # The squeezed GPS differs from the wheel, so the record cannot match by coincidence.
    line = _axis_line(tmp_path, _lagging_gps())
    assert not np.allclose(line.distance_along(), line.measuring_axis().metres)
    rg = line_record(line, line.load()[0])
    np.testing.assert_allclose(rg.trace_x_m, line.measuring_axis().metres)
    assert rg.trace_index is None


def test_line_record_gps_even_is_plain(tmp_path):
    line = _line(tmp_path, _gps(even=True))
    rg = line_record(line)
    assert rg.trace_x_m is None


def test_a_gps_line_record_carries_the_wheel_and_its_carries(tmp_path):
    line = _axis_line(tmp_path, _lagging_gps())
    axis = line.measuring_axis()
    assert axis.carries.any()
    rg = line_record(line)
    np.testing.assert_array_equal(rg.trace_x_m, axis.metres)
    np.testing.assert_array_equal(rg.gap_after, axis.carries)
    assert rg.trace_index is None


def test_an_even_gps_line_record_is_as_before(tmp_path):
    line = _axis_line(tmp_path, _lagging_gps(even=True))
    rg = line_record(line)
    assert rg.trace_x_m is None
    assert rg.gap_after is None


def test_a_trimmed_gps_line_record_keeps_its_carry_beside_the_trim(tmp_path):
    # The carry is the step 300 -> 301; traces 298-300 are trimmed out of the line.
    line = dataclasses.replace(_axis_line(tmp_path, _lagging_gps()), trims=(Trim(298, CARRY_AT),))
    axis = line.measuring_axis()
    rg = line_record(line)
    keep = line.kept_index()
    np.testing.assert_array_equal(rg.trace_index, keep)
    np.testing.assert_array_equal(rg.trace_x_m, axis.metres[keep])
    # The step between kept traces 297 and 301 carries both the trim and the carry.
    assert np.flatnonzero(rg.gap_after).tolist() == [int(np.flatnonzero(keep == 297)[0])]


def test_kept_radargram_takes_gap_after_along(tmp_path):
    line = _line(tmp_path, _tape(), trims=[Trim(5, 9)])
    flags = np.zeros(N - 1, dtype=bool)
    flags[[2, 7, 20]] = True
    rg = kept_radargram(line, line.load()[0], gap_after=flags)
    assert np.flatnonzero(rg.gap_after).tolist() == [2, 4, 15]


def test_line_record_gps_with_trims_compacts_the_wheel(tmp_path):
    # Traces 150-159 are trimmed out of the squeeze, where the GPS lags the wheel.
    line = dataclasses.replace(_axis_line(tmp_path, _lagging_gps()), trims=(Trim(150, 159),))
    keep = line.kept_index()
    assert not np.allclose(line.distance_along()[keep], line.measuring_axis().metres[keep])
    rg = line_record(line)
    np.testing.assert_allclose(rg.trace_x_m, line.measuring_axis().metres[keep])
    np.testing.assert_array_equal(rg.trace_index, keep)


def test_line_record_channel_loads_that_channel(tmp_path):
    line = _line(tmp_path, _tape())
    np.testing.assert_array_equal(
        line_record(line, channel=0).data, Radargram.from_profile(line.load()[0]).data
    )


def test_every_step_preserves_trace_index():
    rng = np.random.default_rng(1)
    base = Radargram(data=rng.normal(size=(64, 12)), dt_ns=0.5, t0_ns=0.0, dx_m=0.1)
    rg = base.compact(np.array([0, 1, 2, 5, 6, 9, 10, 11]))
    want = rg.trace_index
    for name in available_steps():
        assert set(required_params(name)) <= set(REQUIRED_VALUES), name
        params = {p: REQUIRED_VALUES[p] for p in required_params(name)}
        step = build_step(name, **{**default_params(name), **params})
        out = step.apply(rg)
        np.testing.assert_array_equal(out.trace_index, want, err_msg=name)


def test_migration_treats_a_trim_as_a_gap_and_stays_on_the_kept_traces():
    """A compacted record's trace_index marks where traces were cut out; the
    migration puts nothing across the cut, and the result keeps the record's shape."""
    rng = np.random.default_rng(1)
    n = 40
    rg = Radargram(data=rng.normal(size=(64, n)), dt_ns=0.5, t0_ns=0.0, dx_m=0.05)
    rg = rg.replace(trace_x_m=np.arange(n) * 0.05).compact(np.r_[0:15, 21:n])
    out = build_step("migrate_fk", velocity_m_ns=0.1).apply(rg)
    assert out.data.shape == rg.data.shape
    np.testing.assert_array_equal(out.trace_index, rg.trace_index)
    assert np.isfinite(out.data).all()
