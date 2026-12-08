"""A section from the lines a cut crosses (#215): crossings, columns, shared gain, blend."""

from __future__ import annotations

import math

import numpy as np
import pytest
from nsgeo.slices import (
    DISPLAY_STEPS,
    GAIN_SMOOTH_NS,
    WINDOW_M,
    CubeFrame,
    PreparedLine,
    ZAxis,
    blend_columns,
    crossing_column,
    crossings,
    lines_section,
    plan_line,
    resample_onto,
    shared_gain,
    track_along,
    window_m,
    without_display_steps,
)
from nsgeo.slices.binning import resample_window

SPACING = 0.5


def _step(name: str, enabled: bool = True, **params: object) -> dict[str, object]:
    return {"step": name, "params": params, "enabled": enabled}


def _line_along_y(x: float, y0: float = 0.0, y1: float = 4.0, n: int = 81) -> np.ndarray:
    """A straight line's trace positions along +y at `x`, in grid-local metres."""
    return np.column_stack([np.full(n, x), np.linspace(y0, y1, n)])


# ---- the steps left out ---------------------------------------------------------------------
def test_display_steps_are_agc_and_the_amplitude_transforms():
    assert {"gain_agc", "amp_abs", "amp_square", "amp_envelope"} == DISPLAY_STEPS
    assert WINDOW_M == 0.05
    assert GAIN_SMOOTH_NS == 4.0


def test_without_display_steps_keeps_order_and_names_what_it_left_out():
    steps = [
        _step("time_zero"),
        _step("bandpass", low_mhz=150.0, high_mhz=700.0),
        _step("gain_agc", window_ns=10.0),
        _step("background_mean"),
        _step("amp_square"),
    ]
    kept, left_out = without_display_steps(steps)
    assert [s["step"] for s in kept] == ["time_zero", "bandpass", "background_mean"]
    assert kept[1] == steps[1]
    assert left_out == ["gain_agc", "amp_square"]


def test_a_display_step_turned_off_is_not_said_to_be_left_out():
    """It never ran, so the section is not missing it: it is dropped, and not named."""
    steps = [
        {"step": "dewow", "params": {}, "enabled": True},
        {"step": "gain_agc", "params": {"window_ns": 5.0}, "enabled": False},
        {"step": "amp_abs", "params": {}, "enabled": True},
    ]
    kept, left_out = without_display_steps(steps)
    assert [s["step"] for s in kept] == ["dewow"]
    assert left_out == ["amp_abs"]


def test_without_display_steps_keeps_the_time_gains_and_does_not_touch_its_input():
    steps = [_step("gain_parametric"), _step("gain_curve", points=[[0.0, 1.0]]), _step("amp_abs")]
    before = [dict(s) for s in steps]
    kept, left_out = without_display_steps(steps)
    assert [s["step"] for s in kept] == ["gain_parametric", "gain_curve"]
    assert left_out == ["amp_abs"]
    assert steps == before


# ---- crossings ------------------------------------------------------------------------------
def test_a_perpendicular_cut_crosses_each_line_once_at_its_distance():
    tracks = [_line_along_y(1.0 + SPACING * i) for i in range(3)]
    found = crossings(np.array([[0.0, 2.0], [4.0, 2.0]]), tracks)
    assert [c.line for c in found] == [0, 1, 2]
    assert [c.distance_m for c in found] == pytest.approx([1.0, 1.5, 2.0])
    assert [c.along_m for c in found] == pytest.approx([2.0, 2.0, 2.0])
    assert [c.sin_angle for c in found] == pytest.approx([1.0, 1.0, 1.0])


def test_crossings_are_sorted_along_the_cut_whatever_the_line_order():
    tracks = [_line_along_y(2.0), _line_along_y(1.0)]
    found = crossings(np.array([[0.0, 1.0], [4.0, 1.0]]), tracks)
    assert [c.line for c in found] == [1, 0]
    assert [c.distance_m for c in found] == pytest.approx([1.0, 2.0])


def test_a_slanted_cut_crosses_at_its_angle():
    track = _line_along_y(1.0)
    angle = math.radians(30.0)
    end = np.array([math.cos(angle), math.sin(angle)]) * 4.0
    found = crossings(np.array([[0.0, 0.0], end]), [track])
    assert len(found) == 1
    # The cut runs at 30 degrees to x, so 60 degrees to a line along y.
    assert found[0].sin_angle == pytest.approx(math.sin(math.radians(60.0)))
    assert found[0].distance_m == pytest.approx(1.0 / math.cos(angle))
    assert found[0].along_m == pytest.approx(math.tan(angle))


def test_a_cut_along_a_line_crosses_nothing():
    tracks = [_line_along_y(1.0), _line_along_y(1.5)]
    assert crossings(np.array([[1.25, 0.0], [1.25, 4.0]]), tracks) == []
    # Exactly on a line, parallel to it: no crossing either.
    assert crossings(np.array([[1.0, 0.5], [1.0, 3.5]]), tracks) == []


def test_a_cut_that_stops_short_of_a_line_does_not_cross_it():
    tracks = [_line_along_y(1.0), _line_along_y(3.0)]
    found = crossings(np.array([[0.0, 2.0], [2.0, 2.0]]), tracks)
    assert [c.line for c in found] == [0]


def test_a_polyline_vertex_on_a_line_counts_once():
    track = _line_along_y(1.0)
    found = crossings(np.array([[0.0, 1.0], [1.0, 2.0], [2.0, 1.0]]), [track])
    assert len(found) == 1
    assert found[0].distance_m == pytest.approx(math.sqrt(2.0))


def test_a_cut_through_a_trace_position_counts_once():
    track = _line_along_y(1.0, 0.0, 4.0, n=5)  # traces at y = 0, 1, 2, 3, 4
    found = crossings(np.array([[0.0, 2.0], [2.0, 2.0]]), [track])
    assert len(found) == 1
    assert found[0].along_m == pytest.approx(2.0)


def test_a_polyline_crossing_one_line_twice_gives_two_crossings():
    track = _line_along_y(1.0)
    found = crossings(np.array([[0.0, 1.0], [2.0, 1.0], [2.0, 3.0], [0.0, 3.0]]), [track])
    assert [c.distance_m for c in found] == pytest.approx([1.0, 5.0])
    assert [c.along_m for c in found] == pytest.approx([1.0, 3.0])


def test_no_crossing_inside_a_trimmed_run():
    full = _line_along_y(1.0, 0.0, 3.9, n=40)  # 0.1 m apart
    kept = np.r_[0:10, 30:40]
    track = full[kept]
    # y = 2.0 is trace 20, trimmed out: no crossing there.
    assert crossings(np.array([[0.0, 2.0], [2.0, 2.0]]), [track], [kept]) == []
    # y = 0.45 is between kept traces 4 and 5: crossed.
    assert len(crossings(np.array([[0.0, 0.45], [2.0, 0.45]]), [track], [kept])) == 1
    # Without the trace numbers the join across the trim would be crossed.
    assert len(crossings(np.array([[0.0, 2.0], [2.0, 2.0]]), [track])) == 1


def test_track_along_is_the_running_distance_between_traces():
    track = np.array([[0.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    assert track_along(track) == pytest.approx([0.0, 1.0, 2.0])


# ---- the window and the column --------------------------------------------------------------
def test_the_window_follows_the_angle_and_stops_at_half_a_spacing():
    assert window_m(1.0, SPACING) == pytest.approx(0.05)
    assert window_m(math.sin(math.radians(30.0)), SPACING) == pytest.approx(0.10)
    assert window_m(math.sin(math.radians(3.0)), SPACING) == pytest.approx(0.25)
    assert window_m(0.0, SPACING) == pytest.approx(0.25)


def test_the_column_averages_the_window_or_takes_the_nearest_trace():
    along = np.array([0.0, 0.03, 0.06, 0.09, 0.12, 0.30])
    resampled = np.tile(np.arange(6, dtype=np.float32), (3, 1))  # trace j holds j
    # Within 0.05 of 0.06: traces at 0.03, 0.06, 0.09.
    assert crossing_column(resampled, along, 0.06, 0.05) == pytest.approx([2.0, 2.0, 2.0])
    # Nothing within 0.05 of 0.21: the nearest trace (0.30, trace 5; 0.12 is further).
    assert crossing_column(resampled, along, 0.22, 0.05) == pytest.approx([5.0, 5.0, 5.0])


def test_a_column_skips_levels_a_trace_does_not_reach():
    along = np.array([0.0, 0.02])
    resampled = np.array([[1.0, 3.0], [np.nan, 4.0]], dtype=np.float32)
    assert crossing_column(resampled, along, 0.01, 0.05) == pytest.approx([2.0, 4.0])


# ---- resampling onto the section's axis -----------------------------------------------------
def test_resample_onto_matches_the_cubes_rule():
    rng = np.random.default_rng(3)
    data = rng.standard_normal((50, 7)).astype(np.float32)
    z = ZAxis(t0_ns=2.3, dz_ns=0.7, nz=40)
    coords = np.column_stack([np.full(7, 0.5), np.linspace(0.1, 0.9, 7)])
    line = PreparedLine(key="a", data=data, dt_ns=0.8, t0_ns=1.0, coords=coords)
    frame = CubeFrame(origin=(0.0, 0.0), azimuth=0.0, cell=0.1, nx=10, ny=10, crs="EPSG:32617")
    plan = plan_line(line, frame, z)
    expected = np.empty_like(resample_window(line, plan, 0, z.nz))
    expected[:, plan.order] = resample_window(line, plan, 0, z.nz)
    got = resample_onto(data, 1.0, 0.8, z)
    assert got.dtype == np.float32
    np.testing.assert_allclose(got, expected, rtol=1e-6, atol=1e-6)


def test_resample_onto_is_blank_outside_the_record():
    data = np.ones((10, 2), dtype=np.float32)  # 0 .. 9 ns
    got = resample_onto(data, 0.0, 1.0, ZAxis(t0_ns=-2.0, dz_ns=1.0, nz=14))  # -2 .. 11 ns
    assert np.isnan(got[:2]).all()
    assert np.isnan(got[-2:]).all()
    assert (got[2:12] == 1.0).all()


# ---- the shared gain ------------------------------------------------------------------------
def test_a_constant_rms_comes_out_one_after_the_gain():
    rng = np.random.default_rng(5)
    a = rng.choice([-2.0, 2.0], size=(30, 40)).astype(np.float32)
    gain = shared_gain([a], dz_ns=0.5)
    assert gain == pytest.approx(np.full(30, 2.0))


def test_the_shared_gain_keeps_relative_strength():
    rng = np.random.default_rng(7)
    shape = np.exp(-np.linspace(0.0, 3.0, 60))[:, None]  # decays with time
    weak = (rng.standard_normal((60, 50)) * shape).astype(np.float32)
    strong = 2.0 * weak
    gain = shared_gain([weak, strong], dz_ns=0.25)
    ratio = (strong / gain[:, None]) / (weak / gain[:, None])
    assert ratio[np.isfinite(ratio)] == pytest.approx(2.0)
    # And the decay against time is evened out: early and late levels balance.
    balanced = np.sqrt(np.mean((np.hstack([weak, strong]) / gain[:, None]) ** 2, axis=1))
    assert balanced[20:40] == pytest.approx(np.ones(20), rel=0.3)


def test_the_gain_is_a_running_mean_of_the_rms_over_four_ns():
    rms = np.ones(21)
    rms[10] = 9.0  # one loud level
    data = np.tile(rms[:, None], (1, 4)).astype(np.float32)
    gain = shared_gain([data], dz_ns=1.0, smooth_ns=4.0)  # 4 levels: rounds to a window of 4
    assert gain.max() < 9.0
    assert gain[0] == pytest.approx(1.0)
    assert gain[-1] == pytest.approx(1.0)
    assert gain.sum() == pytest.approx(rms.sum(), rel=0.05)


def test_the_gain_is_centred_on_each_level():
    """An even number of levels in 4 ns takes one more, so the mean sits on its level."""
    rms = np.ones(21)
    rms[10] = 9.0
    data = np.tile(rms[:, None], (1, 4)).astype(np.float32)
    gain = shared_gain([data], dz_ns=1.0, smooth_ns=4.0)
    np.testing.assert_allclose(gain, gain[::-1])
    assert gain[8] == gain[12] == gain.max() > gain[7]  # five levels, 8 to 12, around 10


def test_the_gain_leaves_out_samples_a_line_does_not_reach():
    a = np.full((4, 2), 3.0, dtype=np.float32)
    b = np.full((4, 2), np.nan, dtype=np.float32)
    assert shared_gain([a, b], dz_ns=10.0) == pytest.approx(np.full(4, 3.0))


def test_a_level_with_no_energy_gives_zero_not_nan():
    data = np.zeros((6, 3), dtype=np.float32)
    data[:3] = 1.0
    gain = shared_gain([data], dz_ns=10.0)  # no smoothing at a 10 ns step
    assert gain[3:] == pytest.approx(0.0)
    tracks = [_line_along_y(1.0)]
    resampled = [np.tile(data[:, :1], (1, 81))]
    section = lines_section(
        np.array([[0.0, 2.0], [2.0, 2.0]]),
        np.linspace(0.0, 2.0, 5),
        tracks,
        [None],
        resampled,
        gain,
        SPACING,
    )
    column = section.values[:, 2]
    assert column[:3] == pytest.approx(1.0)
    assert column[3:] == pytest.approx(0.0)


# ---- the blend onto the drawn columns -------------------------------------------------------
def test_blend_is_linear_between_crossings_and_held_half_a_spacing_past_the_ends():
    columns = np.array([[0.0, 10.0]])
    drawn = np.array([0.0, 0.7, 0.8, 1.0, 1.5, 2.0, 2.2, 2.3, 3.0])
    got = blend_columns(np.array([1.0, 2.0]), columns, drawn, 0.25)[0]
    assert np.isnan(got[0]) and np.isnan(got[1])
    assert got[2] == pytest.approx(0.0)  # 0.2 before the first crossing: held
    assert got[3] == pytest.approx(0.0)
    assert got[4] == pytest.approx(5.0)
    assert got[5] == pytest.approx(10.0)
    assert got[6] == pytest.approx(10.0)  # 0.2 past the last: held
    assert np.isnan(got[7]) and np.isnan(got[8])


def test_one_crossing_draws_one_column_half_a_spacing_wide():
    got = blend_columns(np.array([1.0]), np.array([[3.0], [4.0]]), np.linspace(0.0, 2.0, 21), 0.25)
    drawn = np.linspace(0.0, 2.0, 21)
    inside = np.abs(drawn - 1.0) <= 0.25 + 1e-12
    assert np.isnan(got[:, ~inside]).all()
    assert got[0, inside] == pytest.approx(3.0)
    assert got[1, inside] == pytest.approx(4.0)


def test_no_crossing_blends_to_nothing():
    got = blend_columns(np.empty(0), np.empty((3, 0)), np.linspace(0.0, 1.0, 4), 0.25)
    assert got.shape == (3, 4)
    assert np.isnan(got).all()


def test_crossings_at_one_distance_are_averaged():
    got = blend_columns(
        np.array([1.0, 1.0, 2.0]), np.array([[2.0, 4.0, 6.0]]), np.array([1.0, 1.5, 2.0]), 0.25
    )[0]
    assert got == pytest.approx([3.0, 4.5, 6.0])


def test_uneven_crossings_blend_by_distance():
    distances = np.array([0.0, 0.1, 3.0])  # two bunched, then one far off
    columns = np.array([[0.0, 1.0, 30.0]])
    got = blend_columns(distances, columns, np.array([0.05, 1.55, 3.0]), 0.25)[0]
    assert got == pytest.approx([0.5, 15.5, 30.0])


def test_a_level_blank_in_one_column_is_blank_between_it_and_its_neighbours_only():
    columns = np.array([[1.0, np.nan, 3.0]])
    got = blend_columns(np.array([0.0, 1.0, 2.0]), columns, np.array([0.5, 1.0, 1.5, 2.0]), 0.25)[0]
    assert np.isnan(got[:3]).all()
    assert got[3] == pytest.approx(3.0)


# ---- the whole section ----------------------------------------------------------------------
def test_lines_section_puts_each_lines_column_at_its_crossing():
    z = ZAxis(t0_ns=0.0, dz_ns=1.0, nz=4)
    tracks = [_line_along_y(1.0 + SPACING * i) for i in range(3)]
    # Line i holds i + 1 everywhere, trace j adds j / 1000 so the window is visible.
    resampled = [
        np.tile((i + 1.0 + np.arange(81) / 1000.0).astype(np.float32), (z.nz, 1)) for i in range(3)
    ]
    gain = np.ones(z.nz)
    drawn = np.linspace(0.0, 4.0, 81)  # 0.05 m apart
    section = lines_section(
        np.array([[0.0, 2.0], [4.0, 2.0]]), drawn, tracks, [None] * 3, resampled, gain, SPACING
    )
    assert section.values.shape == (z.nz, drawn.size)
    assert section.values.dtype == np.float32
    assert section.crossed == (0, 1, 2)
    assert [c.distance_m for c in section.crossings] == pytest.approx([1.0, 1.5, 2.0])
    # y = 2.0 is trace 40; +-0.05 m holds traces 39, 40 and 41, whose mean is trace 40.
    at = {d: k for k, d in enumerate(np.round(drawn, 6))}
    assert section.values[:, at[1.0]] == pytest.approx(1.040)
    assert section.values[:, at[1.5]] == pytest.approx(2.040)
    assert section.values[:, at[1.25]] == pytest.approx(1.540)
    assert section.values[:, at[2.25]] == pytest.approx(3.040)  # held half a spacing past
    assert np.isnan(section.values[:, at[0.7]]).all()
    assert np.isnan(section.values[:, at[2.3]]).all()


def test_lines_section_divides_every_column_by_the_gain():
    tracks = [_line_along_y(1.0)]
    resampled = [np.full((3, 81), 6.0, dtype=np.float32)]
    gain = np.array([1.0, 2.0, 3.0])
    section = lines_section(
        np.array([[0.0, 2.0], [2.0, 2.0]]),
        np.array([1.0]),
        tracks,
        [None],
        resampled,
        gain,
        SPACING,
    )
    assert section.values[:, 0] == pytest.approx([6.0, 3.0, 2.0])


def test_lines_section_with_no_crossing_is_blank_and_says_so():
    tracks = [_line_along_y(1.0)]
    section = lines_section(
        np.array([[2.0, 0.0], [2.0, 4.0]]),
        np.linspace(0.0, 4.0, 9),
        tracks,
        [None],
        [np.ones((5, 81), dtype=np.float32)],
        np.ones(5),
        SPACING,
    )
    assert section.crossed == ()
    assert section.crossings == ()
    assert section.values.shape == (5, 9)
    assert np.isnan(section.values).all()


def test_a_shallow_crossing_averages_a_longer_stretch_of_the_line():
    track = _line_along_y(1.0)  # traces 0.05 m apart
    values = np.arange(81, dtype=np.float32)
    resampled = [np.tile(values, (2, 1))]
    angle = math.radians(10.0)  # cut at 80 degrees to x: 10 degrees to the line
    direction = np.array([math.sin(angle), math.cos(angle)])
    start = np.array([1.0, 2.0]) - direction * 1.0
    path = np.array([start, start + direction * 2.0])
    section = lines_section(path, np.array([1.0]), [track], [None], resampled, np.ones(2), SPACING)
    crossing = section.crossings[0]
    assert crossing.sin_angle == pytest.approx(math.sin(angle))
    # The window is capped at 0.25 m: traces 35..45 around trace 40, mean 40.
    assert section.values[0, 0] == pytest.approx(40.0)
