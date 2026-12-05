"""Amplitude-to-colour mapping. Display gain is not a processing step: these
functions change how numbers become pixels, never the numbers."""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from nsgeo import render
from nsgeo.io.dzt import read_samples
from nsgeo.render import (
    DEFAULT_COLORMAP,
    FixedRange,
    PercentileClip,
    colormap,
    colormap_names,
    decimate_columns,
    row_envelope,
    to_index8,
    to_rgb8,
)

from tests.real_data import CAMPUS_LINES


def test_zero_maps_to_mid_grey_and_extremes_to_black_and_white():
    lut = colormap(DEFAULT_COLORMAP)
    idx = to_index8(np.array([[-2.0, -1.0, 0.0, 1.0, 2.0]]), limit=1.0)
    assert idx.tolist() == [[0, 0, 128, 255, 255]]
    rgb = lut[idx]
    assert rgb[0, 0].tolist() == [255, 255, 255]  # strong negative: white
    assert rgb[0, 4].tolist() == [0, 0, 0]  # strong positive: black
    assert 120 <= rgb[0, 2, 0] <= 135  # zero: mid grey


def test_index_is_symmetric_about_zero():
    idx = to_index8(np.array([[-0.5, 0.5]]), limit=1.0)
    assert int(idx[0, 0]) + int(idx[0, 1]) == 255


def test_to_rgb8_shape_dtype_and_contiguity():
    rgb = to_rgb8(np.zeros((4, 7)), limit=1.0, lut=colormap(DEFAULT_COLORMAP))
    assert rgb.shape == (4, 7, 3)
    assert rgb.dtype == np.uint8
    assert rgb.flags["C_CONTIGUOUS"]


def test_to_rgb8_matches_fancy_indexing():
    """Pins `lut.take(idx, axis=0)` to the same result as the plain
    `lut[idx]` fancy indexing it replaced for speed."""
    data = np.linspace(-3.0, 3.0, 30).reshape(5, 6)
    limit = 2.0
    lut = colormap("seismic")
    idx = to_index8(data, limit)
    fast = to_rgb8(data, limit, lut)
    naive = lut[idx]
    np.testing.assert_array_equal(fast, naive)
    assert fast.flags["C_CONTIGUOUS"]


def test_non_positive_limit_is_rejected():
    with pytest.raises(ValueError, match="limit"):
        to_index8(np.zeros((2, 2)), limit=0.0)


def test_to_index8_nan_is_neutral_not_a_reflector():
    """A NaN amplitude (e.g. an AGC divide-by-zero on an all-zero leading
    trace: rms=0, target/max(0, eps=0)=inf, 0*inf=NaN) must render as
    neutral mid-grey, not white -- indistinguishable from a strong negative
    reflector -- and must not raise a warning doing it."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        idx = to_index8(np.array([[np.nan, -5.0, 5.0]]), limit=1.0)
    assert idx.tolist() == [[128, 0, 255]]


def test_to_index8_does_not_mutate_its_input():
    data = np.array([[-2.0, -1.0, 0.0, 1.0, 2.0]])
    original = data.copy()
    to_index8(data, limit=1.0)
    np.testing.assert_array_equal(data, original)


def test_to_index8_matches_the_reference_formula():
    """Pins the in-place, reused-buffer implementation to the same result as
    the straightforward one-expression formula it replaced for speed."""
    rng = np.random.default_rng(4)
    data = rng.normal(scale=5.0, size=(40, 55))
    limit = 3.7
    fast = to_index8(data, limit)
    naive = np.round(np.clip((data / limit + 1.0) * 127.5, 0.0, 255.0)).astype(np.uint8)
    np.testing.assert_array_equal(fast, naive)


def test_every_colormap_is_a_256_by_3_uint8_table():
    assert DEFAULT_COLORMAP in colormap_names()
    for name in colormap_names():
        lut = colormap(name)
        assert lut.shape == (256, 3) and lut.dtype == np.uint8


def test_seismic_is_blue_white_red():
    lut = colormap("seismic")
    assert lut[0].tolist() == [0, 0, 255]
    assert lut[128].tolist() == [255, 255, 255]
    assert lut[255].tolist() == [255, 0, 0]


def test_unknown_colormap_names_the_options():
    with pytest.raises(KeyError, match="grey_black_high"):
        colormap("viridis")


def test_colormap_returns_a_copy():
    a = colormap(DEFAULT_COLORMAP)
    a[:] = 0
    assert colormap(DEFAULT_COLORMAP)[0, 0] == 255


def test_percentile_clip_is_symmetric_and_ignores_sign():
    data = np.concatenate([np.linspace(-10, 0, 500), np.linspace(0, 5, 500)]).reshape(10, 100)
    lim = PercentileClip(percentile=100.0).limit(data)
    assert lim == pytest.approx(10.0)


def test_percentile_clip_on_all_zero_data_returns_one():
    assert PercentileClip().limit(np.zeros((8, 8))) == 1.0


def test_percentile_clip_ignores_non_finite_samples():
    """A NaN or inf sample (e.g. an AGC divide-by-zero) must not be able to
    collapse the limit to the all-zero fallback: the limit is computed from
    the finite samples, same as if the non-finite ones were never there."""
    finite = np.array([1.0, 2.0, 3.0, 4.0])
    with_nan = np.concatenate([finite, [np.nan, np.inf, -np.inf]])
    lim_finite = PercentileClip(percentile=100.0).limit(finite)
    lim_with_nan = PercentileClip(percentile=100.0).limit(with_nan)
    assert lim_with_nan == lim_finite
    assert lim_with_nan != 1.0


def test_percentile_clip_on_all_nan_data_returns_one_without_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        lim = PercentileClip().limit(np.full((8, 8), np.nan))
    assert lim == 1.0


def test_percentile_clip_subsamples_large_arrays_deterministically():
    rng = np.random.default_rng(1)
    data = rng.normal(size=(512, 3000))
    clip = PercentileClip(percentile=99.0, max_samples=10_000)
    lim = clip.limit(data)
    step = int(np.ceil(data.size / 10_000))
    expected = float(np.percentile(np.abs(data.ravel()[::step]), 99.0))
    assert lim == expected
    full = float(np.percentile(np.abs(data), 99.0))
    assert abs(lim - full) / full < 0.05


def test_percentile_clip_validates_its_arguments():
    with pytest.raises(ValueError):
        PercentileClip(percentile=0.0)
    with pytest.raises(ValueError):
        PercentileClip(max_samples=0)


def test_fixed_range_is_a_drop_in_normalizer():
    assert FixedRange(3.5).limit(np.ones((2, 2))) == 3.5
    with pytest.raises(ValueError):
        FixedRange(0.0)


def test_decimate_columns_block_means_and_is_a_no_op_when_narrow():
    data = np.arange(20, dtype=float).reshape(1, 20)
    out = decimate_columns(data, max_width=5)
    assert out.shape == (1, 5)
    np.testing.assert_allclose(out[0], [1.5, 5.5, 9.5, 13.5, 17.5])
    same = decimate_columns(data, max_width=20)
    assert same is data


def test_decimate_columns_handles_a_ragged_last_block():
    data = np.arange(7, dtype=float).reshape(1, 7)
    out = decimate_columns(data, max_width=3)  # block of 3 -> widths 3, 3, 1
    np.testing.assert_allclose(out[0], [1.0, 4.0, 6.0])


def test_decimate_columns_does_not_mutate_its_input():
    data = np.arange(20, dtype=float).reshape(1, 20)
    original = data.copy()
    decimate_columns(data, max_width=5)
    np.testing.assert_array_equal(data, original)


def test_decimate_columns_matches_the_reference_nan_padded_mean():
    """Pins the full-blocks-plus-one-tail implementation to the same result
    as NaN-padding the whole array and taking nanmean throughout -- the
    slower, more obviously correct approach it replaced for speed."""
    rng = np.random.default_rng(5)
    data = rng.normal(size=(4, 37))
    max_width = 9
    fast = decimate_columns(data, max_width)

    block = int(np.ceil(data.shape[1] / max_width))
    n_blocks = int(np.ceil(data.shape[1] / block))
    padded = np.full((data.shape[0], n_blocks * block), np.nan)
    padded[:, : data.shape[1]] = data
    naive = np.nanmean(padded.reshape(data.shape[0], n_blocks, block), axis=2)

    np.testing.assert_allclose(fast, naive)


@pytest.mark.skipif(not CAMPUS_LINES, reason="no real DZT files in tests/data/local")
def test_real_file_renders_with_both_extremes_present():
    """The direct wave clips at 99 %, so a real raw render must reach both
    ends of the table; a render that does not is a broken normaliser."""
    data = read_samples(CAMPUS_LINES[0])[0].astype(float)
    idx = to_index8(data, PercentileClip().limit(data))
    assert idx.shape == data.shape
    assert idx.min() == 0 and idx.max() == 255
    rgb = to_rgb8(data, PercentileClip().limit(data), colormap(DEFAULT_COLORMAP))
    assert rgb.shape == data.shape + (3,)


def test_unipolar_index_puts_zero_at_the_bottom_not_the_middle():
    """The whole point: a bipolar table would floor an |A| slice at grey."""
    out = render.to_index8_unipolar(np.array([[0.0, 0.5, 1.0]]), limit=1.0)
    assert list(out[0]) == [0, 128, 255]


def test_unipolar_index_clips_above_the_limit():
    out = render.to_index8_unipolar(np.array([[2.0, -1.0]]), limit=1.0)
    assert list(out[0]) == [255, 0]


def test_unipolar_clip_uses_the_percentile_of_the_values_themselves():
    """Not of their magnitudes: the data is already non-negative, so a
    percentile over |x| would be the same number computed twice."""
    data = np.concatenate([np.zeros(99), [100.0]])[None, :]
    assert render.UnipolarClip(percentile=100.0).limit(data) == pytest.approx(100.0)
    assert render.UnipolarClip(percentile=90.0).limit(data) == 1.0  # median is 0 -> fallback


def test_unipolar_clip_ignores_nan_nodata():
    data = np.array([[1.0, np.nan, 3.0]])
    assert render.UnipolarClip(percentile=100.0).limit(data) == pytest.approx(3.0)


def test_unipolar_clip_falls_back_when_everything_is_nodata():
    assert render.UnipolarClip().limit(np.full((4, 4), np.nan)) == 1.0


def test_unipolar_clip_validates_its_arguments():
    """Mirrors test_percentile_clip_validates_its_arguments: UnipolarClip
    passed all four of its other tests with __post_init__ deleted, so
    validation itself was untested."""
    with pytest.raises(ValueError):
        render.UnipolarClip(percentile=0.0)
    with pytest.raises(ValueError):
        render.UnipolarClip(max_samples=0)


def test_unipolar_clip_subsamples_large_arrays_deterministically():
    """Mirrors test_percentile_clip_subsamples_large_arrays_deterministically:
    the max_samples stride branch runs on every real slice (a resident
    cube's mean is exactly this shape) but was never exercised by a test."""
    rng = np.random.default_rng(1)
    data = rng.random(size=(512, 3000))  # non-negative, unlike PercentileClip's normal draw
    clip = render.UnipolarClip(percentile=99.0, max_samples=10_000)
    lim = clip.limit(data)
    step = int(np.ceil(data.size / 10_000))
    expected = float(np.percentile(data.ravel()[::step], 99.0))
    assert lim == expected
    full = float(np.percentile(data, 99.0))
    assert abs(lim - full) / full < 0.05


def test_rgba_makes_nodata_transparent_and_data_opaque():
    """A slice cell with no traces under it must not paint as a value."""
    data = np.array([[0.0, np.nan]])
    lut = render.colormap("amp_black_high")
    out = render.to_rgba8(data, limit=1.0, lut=lut, unipolar=True)
    assert out.shape == (1, 2, 4)
    assert out[0, 0, 3] == 255
    assert out[0, 1, 3] == 0


def test_rgba_bipolar_path_matches_the_existing_rgb_mapping():
    data = np.array([[-1.0, 0.0, 1.0]])
    lut = render.colormap("seismic")
    rgba = render.to_rgba8(data, limit=1.0, lut=lut, unipolar=False)
    rgb = render.to_rgb8(data, limit=1.0, lut=lut)
    np.testing.assert_array_equal(rgba[..., :3], rgb)
    assert (rgba[..., 3] == 255).all()


def test_rgba_bipolar_path_is_opaque_even_where_the_input_is_nan():
    """A radargram has no nodata: `to_index8` maps NaN to the neutral
    middle of the table so an AGC divide-by-zero artifact never reads as a
    reflector, and making that pixel transparent would punch a see-through
    stripe through the radargram instead -- worse than the neutral grey it
    paints today. Alpha must stay opaque there, and the RGB must still
    match `to_rgb8`."""
    data = np.array([[-1.0, np.nan, 1.0]])
    lut = render.colormap("seismic")
    rgba = render.to_rgba8(data, limit=1.0, lut=lut, unipolar=False)
    rgb = render.to_rgb8(data, limit=1.0, lut=lut)
    np.testing.assert_array_equal(rgba[..., :3], rgb)
    assert (rgba[..., 3] == 255).all()


def test_unipolar_colormaps_are_listed_separately():
    assert set(render.colormap_names(unipolar=True)) == set(render.UNIPOLAR_COLORMAPS)
    assert "seismic" not in render.colormap_names(unipolar=True)
    assert "amp_heat" not in render.colormap_names(unipolar=False)
    assert set(render.colormap_names()) >= set(render.UNIPOLAR_COLORMAPS)


def test_amp_black_high_runs_white_to_black():
    lut = render.colormap("amp_black_high")
    assert tuple(lut[0]) == (255, 255, 255)
    assert tuple(lut[255]) == (0, 0, 0)


def test_amp_heat_runs_black_through_red_and_orange_to_white():
    """Endpoints alone do not pin this table: at t=0 every channel formula
    clips to 0 and at t=1 every channel formula clips to 1, regardless of
    which channel each formula was assigned to -- a version with its
    channels permuted (blue -> cyan -> white instead of black -> red ->
    orange -> white) would still land on black at index 0 and white at
    index 255. The midpoint is what tells them apart: on the real table
    it is a saturated orange-red (red already maxed, blue still zero),
    which a blue-first permutation would report as the mirror image."""
    lut = render.colormap("amp_heat")
    assert tuple(lut[0]) == (0, 0, 0)
    assert tuple(lut[255]) == (255, 255, 255)
    r, g, b = (int(v) for v in lut[128])
    assert r == 255
    assert b == 0
    assert 100 <= g <= 160


def test_row_envelope_is_the_per_row_percentile_of_magnitudes():
    x = np.random.default_rng(0).normal(size=(6, 50))
    np.testing.assert_array_equal(row_envelope(x, 90.0), np.percentile(np.abs(x), 90.0, axis=1))


def test_row_envelope_subsamples_wide_data_deterministically():
    x = np.random.default_rng(1).normal(size=(4, 5000))
    got = row_envelope(x, 99.0, max_traces=1000)
    np.testing.assert_array_equal(got, np.percentile(np.abs(x[:, ::5]), 99.0, axis=1))


def test_row_envelope_ignores_non_finite_samples_without_warning():
    x = np.ones((3, 4))
    x[0, 0], x[1, :] = np.inf, np.nan
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        got = row_envelope(x, 50.0)
    np.testing.assert_array_equal(got, [1.0, 0.0, 1.0])


@pytest.mark.parametrize("kwargs", [{"percentile": 0.0}, {"percentile": 100.5}, {"max_traces": 0}])
def test_row_envelope_validates_its_arguments(kwargs):
    with pytest.raises(ValueError):
        row_envelope(np.ones((2, 3)), **{"percentile": 50.0, **kwargs})


def test_row_envelope_of_a_zero_trace_array_is_zeros():
    np.testing.assert_array_equal(row_envelope(np.empty((3, 0)), 90.0), np.zeros(3))


@pytest.mark.parametrize("unipolar", [True, False])
def test_section_rgba8_makes_blanks_transparent_in_both_polarities(unipolar):
    lut = colormap("amp_black_high" if unipolar else DEFAULT_COLORMAP)
    values = np.array([[1.0, np.nan], [0.5, 2.0]])
    rgba = render.section_rgba8(values, 99.0, lut, unipolar=unipolar)
    assert rgba.shape == (2, 2, 4) and rgba.dtype == np.uint8
    assert rgba[0, 1, 3] == 0
    assert (rgba[..., 3][[0, 1, 1], [0, 0, 1]] == 255).all()
    assert (
        render.section_rgba8(np.full((2, 3), np.nan), 99.0, lut, unipolar=unipolar)[..., 3] == 0
    ).all()
    assert render.section_rgba8(np.zeros((2, 3)), 99.0, lut, unipolar=unipolar).shape == (2, 3, 4)


# ---- #180: a slice coloured with QGIS's own symbology --------------------------------


@pytest.mark.parametrize("name", colormap_names())
def test_gradient_stops_reproduce_every_table_within_tolerance(name):
    lut = colormap(name)
    stops = render.gradient_stops(lut, tolerance=1.0)
    positions = np.array([p for p, _ in stops])
    colours = np.array([c for _, c in stops], dtype=float)
    assert positions[0] == 0.0 and positions[-1] == 1.0
    assert (np.diff(positions) > 0).all()
    rebuilt = np.stack(
        [np.interp(np.arange(256) / 255.0, positions, colours[:, k]) for k in range(3)], axis=1
    )
    assert np.abs(rebuilt - lut).max() <= 1.0


def test_gradient_stops_keep_a_straight_table_to_its_two_ends():
    stops = render.gradient_stops(colormap("grey_white_high"))
    assert stops == [(0.0, (0, 0, 0)), (1.0, (255, 255, 255))]


def test_gradient_stops_keep_the_bends_of_a_curved_table():
    # amp_heat bends where each channel saturates: a third and two thirds.
    stops = render.gradient_stops(colormap("amp_heat"))
    assert 3 <= len(stops) <= 8
    seismic = render.gradient_stops(colormap("seismic"))
    assert (128 / 255.0, (255, 255, 255)) in seismic


def test_gradient_stops_validate_the_table():
    with pytest.raises(ValueError):
        render.gradient_stops(np.zeros((10, 3), dtype=np.uint8))


# ---- #183: a ramp refitted to a chosen number of stops -----------------------------------


def _rebuilt(stops):
    positions = np.array([p for p, _ in stops])
    colours = np.array([c for _, c in stops], dtype=float)
    return np.stack(
        [np.interp(np.arange(256) / 255.0, positions, colours[:, k]) for k in range(3)], axis=1
    )


def test_fitted_stops_are_the_count_asked_for_from_end_to_end():
    for count in (2, 5, 7, 12):
        stops = render.fitted_stops(colormap("seismic"), count)
        positions = [p for p, _ in stops]
        assert len(stops) == count
        assert positions[0] == 0.0 and positions[-1] == 1.0
        assert (np.diff(positions) > 0).all()


def test_fitted_stops_do_at_least_as_well_as_the_tolerance_walk():
    """The fit is the best for its count: never worse than `gradient_stops`
    given the same number of stops, and better than it on a curved table."""
    lut = colormap("amp_heat").astype(float)
    for tolerance in (8.0, 16.0, 32.0):
        walked = render.gradient_stops(lut, tolerance)
        fitted = render.fitted_stops(lut, len(walked))
        assert np.abs(_rebuilt(fitted) - lut).max() <= np.abs(_rebuilt(walked) - lut).max() + 1.0


def test_fitted_stops_put_one_at_each_bend():
    # A tent: black up to white at the middle and back down. Three stops
    # redraw it exactly, with the middle one on the peak.
    up = np.linspace(0, 255, 128)
    tent = np.repeat(np.concatenate([up, up[::-1]])[:, None], 3, axis=1)
    stops = render.fitted_stops(tent, 3)
    assert stops[1][0] == pytest.approx(127 / 255.0, abs=1.5 / 255)
    assert np.abs(_rebuilt(stops) - tent).max() <= 2.0


def test_fitted_stops_refuse_a_count_below_two_or_above_the_table():
    lut = colormap("seismic")
    for count in (0, 1, 257):
        with pytest.raises(ValueError):
            render.fitted_stops(lut, count)
    assert len(render.fitted_stops(lut, 256)) == 256


def test_display_range_minimum_maximum_ignores_nodata():
    values = np.array([[np.nan, -2.0], [5.0, np.inf]])
    assert render.display_range(values, "minimum_maximum") == (-2.0, 5.0)


def test_display_range_cumulative_cut_takes_the_percentiles():
    values = np.arange(101, dtype=float)
    lo, hi = render.display_range(values, "cumulative_cut", lower=0.02, upper=0.98)
    assert (lo, hi) == pytest.approx((2.0, 98.0))


def test_display_range_std_dev_is_mean_plus_minus_the_factor():
    values = np.array([1.0, 3.0, 1.0, 3.0, np.nan])
    assert render.display_range(values, "std_dev", sd_factor=2.0) == pytest.approx((0.0, 4.0))


def test_display_range_estimate_samples_large_arrays_deterministically():
    values = np.random.default_rng(3).normal(size=1_000_000)
    first = render.display_range(values, "cumulative_cut", max_samples=250_000)
    again = render.display_range(values, "cumulative_cut", max_samples=250_000)
    exact = render.display_range(values, "cumulative_cut")
    assert first == again
    assert first == pytest.approx(exact, abs=0.02)


@pytest.mark.parametrize(
    "values", [np.array([]), np.full((3, 3), np.nan), np.full(4, 2.5)], ids=["empty", "nan", "flat"]
)
def test_display_range_is_none_when_there_is_no_range_to_fit(values):
    assert render.display_range(values, "minimum_maximum") is None


def test_display_range_refuses_an_unknown_kind():
    with pytest.raises(ValueError, match="kind"):
        render.display_range(np.ones(3), "histogram")


def test_range_histogram_counts_inside_and_says_what_falls_outside():
    values = np.array([[-2.0, -0.5, 0.0], [0.5, 0.9, 3.0], [np.nan, np.inf, 1.0]])
    shown = render.range_histogram(values, -1.0, 1.0, 4)
    assert shown.counts.tolist() == [0, 1, 1, 3]  # 1.0 itself is in the last bin
    assert shown.below == pytest.approx(1 / 7)  # -2.0; nan and inf not counted
    assert shown.above == pytest.approx(1 / 7)  # 3.0


def test_range_histogram_of_nothing_finite_is_empty():
    shown = render.range_histogram(np.full((3, 3), np.nan), -1.0, 1.0, 8)
    assert shown.counts.tolist() == [0] * 8
    assert (shown.below, shown.above) == (0.0, 0.0)


def test_range_histogram_with_no_width_is_empty():
    shown = render.range_histogram(np.arange(9.0).reshape(3, 3), 2.0, 2.0, 5)
    assert shown.counts.tolist() == [0] * 5
    assert (shown.below, shown.above) == (0.0, 0.0)


def test_range_histogram_of_values_known_finite_counts_the_same():
    values = np.array([-2.0, -0.5, 0.0, 0.5, 0.9, 3.0, 1.0])
    known = render.range_histogram(values, -1.0, 1.0, 4, finite=True)
    checked = render.range_histogram(values, -1.0, 1.0, 4)
    assert known.counts.tolist() == checked.counts.tolist()
    assert (known.below, known.above) == (checked.below, checked.above)
