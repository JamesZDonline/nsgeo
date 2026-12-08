from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line, Profile, Site, clear_profile_cache
from nsgeo.velocity_fit import StoredFit

from tests.synthetic import write_dzt


@pytest.fixture(autouse=True)
def _clean_cache():
    clear_profile_cache()
    yield
    clear_profile_cache()


@pytest.fixture
def grid():
    return Grid(
        id="G",
        origin=(0.0, 0.0),
        azimuth=0.0,
        size_x=20.0,
        size_y=20.0,
        crs="EPSG:32616",
        default_spacing=0.5,
    )


def _line(tmp_path, name="a.DZT", n_traces=120, n_channels=1, offset=0.5):
    p = tmp_path / name
    if n_channels == 1:
        data = np.zeros((512, n_traces), dtype=np.int32)
    else:
        data = np.zeros((n_channels, 512, n_traces), dtype=np.int32)
    write_dzt(p, data, n_channels=n_channels)
    return Line.open(p, GridPlacement(grid_id="G", axis="y", offset=offset))


def test_open_reads_header_and_trace_count_without_samples(tmp_path):
    line = _line(tmp_path, n_traces=137)
    assert line.n_traces == 137
    assert line.header.n_samples == 512


def test_load_returns_one_profile_per_channel(tmp_path):
    line = _line(tmp_path, n_channels=3)
    profiles = line.load()
    assert len(profiles) == 3
    assert all(p.n_traces == 120 for p in profiles)
    assert all(p.n_samples == 512 for p in profiles)


def test_all_channels_share_a_trace_count(tmp_path):
    """The invariant that makes trace index a valid join."""
    line = _line(tmp_path, n_channels=2)
    counts = {p.n_traces for p in line.load()}
    assert len(counts) == 1


def test_load_is_cached(tmp_path):
    line = _line(tmp_path)
    assert line.load()[0].data is line.load()[0].data


def test_cache_is_bounded(tmp_path):
    from nsgeo.model.survey import _load_profiles

    for i in range(_load_profiles.cache_parameters()["maxsize"] + 3):
        _line(tmp_path, name=f"f{i}.DZT", n_traces=8).load()
    info = _load_profiles.cache_info()
    assert info.currsize <= info.maxsize


def test_distance_along_uses_the_placement(tmp_path):
    line = _line(tmp_path, n_traces=120)
    d = line.distance_along()
    assert len(d) == 120
    assert d[60] == pytest.approx(1.0)


def test_trace_coords_join_data_by_index(tmp_path, grid):
    """Profile.data[:, i] and trace_coords()[i] are the same trace."""
    line = _line(tmp_path, n_traces=60, offset=2.0)
    xy = line.trace_coords({"G": grid})
    profile = line.load()[0]
    assert xy.shape[0] == profile.data.shape[1] == line.n_traces


def test_profile_data_is_read_only(tmp_path):
    """Raw data is never mutated."""
    line = _line(tmp_path)
    with pytest.raises(ValueError):
        line.load()[0].data[0, 0] = 1


def test_site_frames_maps_id_to_grid(grid):
    site = Site(grids=[grid], lines=[])
    assert site.frames["G"] is grid


def test_site_validate_rejects_dangling_grid_id(tmp_path, grid):
    line = Line.open(
        _line(tmp_path).path,
        GridPlacement(grid_id="NOPE", axis="y", offset=0.0),
    )
    site = Site(grids=[grid], lines=[line])
    with pytest.raises(ValueError, match="NOPE"):
        site.validate()


def test_site_validate_rejects_duplicate_grid_ids(grid):
    site = Site(grids=[grid, grid], lines=[])
    with pytest.raises(ValueError, match="duplicate"):
        site.validate()


def test_site_accepts_cross_hatched_lines_in_one_grid(tmp_path, grid):
    a = _line(tmp_path, name="y.DZT")
    b = Line.open(
        _line(tmp_path, name="x.DZT").path, GridPlacement(grid_id="G", axis="x", offset=0.5)
    )
    site = Site(grids=[grid], lines=[a, b])
    site.validate()


def test_profile_is_hashable_with_identity_equality(tmp_path):
    """Frozen dataclasses over ndarrays cannot use field equality (ambiguous
    truth value) — eq=False gives identity semantics and a working hash."""
    line = _line(tmp_path)
    a = line.load()[0]
    assert a == a
    assert hash(a) == hash(a)
    assert a != Profile(data=a.data, header=a.header)
    assert len({a, a}) == 1


def _fit():
    return StoredFit(
        t0_ns=18.4,
        v_m_ns=0.0984,
        v_stderr_m_ns=0.0041,
        rms_ns=0.31,
        apex_trace=412,
        points=((389, 21.2), (412, 18.6), (437, 21.9)),
        fitted_at="2026-11-12T00:00:00Z",
    )


def test_a_line_with_stored_fits_is_hashable_with_identity_equality(tmp_path):
    """#89: the fits dict made the generated hash raise, and a placement holding
    arrays would make the generated equality raise. A line is the object itself."""
    line = dataclasses.replace(_line(tmp_path), velocity_fits={"fit-1": _fit()})
    assert line == line
    assert hash(line) == hash(line)
    assert len({line, line}) == 1
    assert {line: "x"}[line] == "x"
    assert line != dataclasses.replace(line)  # the same fields, another object


def test_index_finds_the_line_it_is_given_not_an_equal_copy(tmp_path):
    line = _line(tmp_path)
    copy = dataclasses.replace(line)
    site = Site(lines=[copy, line])
    assert site.lines.index(line) == 1


def _mag_grid(grid_id="M"):
    return Grid(grid_id, (0.0, 0.0), 0.0, 30.0, 30.0, "EPSG:32616", 0.5, instrument="mag")


def _mag_file(tmp_path, grid_id="M", name="m.dat"):
    from nsgeo.mag import MagFile, MagSetup

    from tests.mag_data import write_grad601

    return MagFile.open(write_grad601(tmp_path / name, np.ones((2, 8))), grid_id, MagSetup())


def test_a_line_on_a_mag_grid_fails_validate(tmp_path):
    line = _line(tmp_path)
    placed = dataclasses.replace(line, placement=GridPlacement("M", "y", 0.5))
    with pytest.raises(ValueError, match="line a.DZT is on grid 'M', which is a magnetometer grid"):
        Site(grids=[_mag_grid()], lines=[placed]).validate()


def test_a_cut_on_a_mag_grid_fails_validate():
    from nsgeo.model import Cut

    cut = Cut("c1", "north", "M", ((0.0, 0.0), (1.0, 1.0)))
    with pytest.raises(
        ValueError, match="cut 'north' is on grid 'M', which is a magnetometer grid"
    ):
        Site(grids=[_mag_grid()], cuts=[cut]).validate()


def test_a_mag_file_on_a_gpr_grid_fails_validate(tmp_path, grid):
    with pytest.raises(ValueError, match="mag file m.dat is on grid 'G', which is a GPR grid"):
        Site(grids=[grid], mag_files=[_mag_file(tmp_path, "G")]).validate()


def test_two_mag_files_on_one_grid_fail_validate(tmp_path):
    files = [_mag_file(tmp_path, "M", "a.dat"), _mag_file(tmp_path, "M", "b.dat")]
    with pytest.raises(ValueError, match="grid 'M' holds 2 mag files; a mag grid holds one"):
        Site(grids=[_mag_grid()], mag_files=files).validate()


def test_a_mag_file_on_an_unknown_grid_fails_validate(tmp_path):
    with pytest.raises(ValueError, match="mag file m.dat references unknown grid 'Z'"):
        Site(grids=[_mag_grid()], mag_files=[_mag_file(tmp_path, "Z")]).validate()


def test_a_valid_mag_site_passes_validate(tmp_path):
    site = Site(grids=[_mag_grid()], mag_files=[_mag_file(tmp_path)])
    site.validate()
    assert site.mag_setup is None
    assert site.mag_view == {}


def _gps_line(tmp_path, crs):
    from nsgeo.geometry.track import TrackFix, TrackPlacement

    line = _line(tmp_path, name="gps.DZT")
    fixes = (
        TrackFix(0, 0.0, 0.0, 45.2, 10.5),
        TrackFix(line.n_traces - 1, 0.0, 5.0, 45.2, 10.5),
    )
    return Line.open(line.path, TrackPlacement(fixes=fixes, crs=crs))


def test_a_gps_line_in_another_crs_is_refused_by_validate(tmp_path):
    site = Site(lines=[_gps_line(tmp_path, "EPSG:32632")], crs="EPSG:32616")
    with pytest.raises(
        ValueError, match=r"line gps.DZT is placed in EPSG:32632, but the site is in EPSG:32616"
    ):
        site.validate()


def test_validate_compares_a_gps_line_with_the_first_grids_crs_when_the_site_has_none(
    tmp_path, grid
):
    line = _gps_line(tmp_path, "EPSG:32632")
    with pytest.raises(ValueError, match=f"but the site is in {grid.crs}"):
        Site(grids=[grid], lines=[line]).validate()
    Site(grids=[dataclasses.replace(grid, crs="EPSG:32632")], lines=[line]).validate()


def test_a_gps_line_with_no_site_crs_at_all_is_refused(tmp_path):
    site = Site(lines=[_gps_line(tmp_path, "EPSG:32632")])
    with pytest.raises(
        ValueError, match="line gps.DZT is placed in EPSG:32632, but the site has no CRS"
    ):
        site.validate()


def test_a_gps_line_in_the_sites_crs_validates(tmp_path):
    Site(lines=[_gps_line(tmp_path, "EPSG:32632")], crs="EPSG:32632").validate()


# -- a rejected carry is no gap (#263) ---------------------------------------------


def _anchored_line(tmp_path, anchors, n_traces, **kw):
    from nsgeo.geometry.track import TrackFix, TrackPlacement

    p = tmp_path / "carry.DZT"
    write_dzt(p, np.zeros((64, n_traces), dtype=np.int32), traces_per_metre=60.0)
    fixes = tuple(TrackFix(trace=t, x=x, y=0.0, lat=45.2, lon=10.5, quality=4) for t, x in anchors)
    return Line.open(p, TrackPlacement(fixes=fixes, crs="LOCAL", **kw))


def _carry_line(tmp_path, **kw):
    """Anchors at traces 0, 20, 28, 48 at 60 traces/m: window 20-28 holds 8 traces over 2.1 m."""
    anchors = [(0, 0.0), (20, 0.34), (28, 2.44), (48, 2.78)]
    return _anchored_line(tmp_path, anchors, 49, **kw)


def test_gap_flags_clear_a_rejected_carry_even_when_its_steps_stay_long(tmp_path):
    from nsgeo.geometry.spacing import gap_steps

    plain = _carry_line(tmp_path)
    np.testing.assert_array_equal(plain.gap_flags(), gap_steps(plain.distance_along()))
    assert plain.gap_flags()[27]
    assert plain.gap_flags().shape == (48,)

    rejected = _carry_line(tmp_path, not_carries=((20, 28),))
    assert not rejected.gap_flags().any()
    steps = np.diff(rejected.distance_along())
    assert gap_steps(rejected.distance_along())[20:28].all()
    assert steps[20:28].min() > 0.25 and np.median(steps) < 0.02


def test_rejecting_one_of_two_carries_in_a_row_clears_only_its_own_steps(tmp_path):
    anchors = [(0, 0.0), (20, 0.34), (22, 1.34), (24, 2.34), (44, 2.34 + 20 / 60)]
    line = _anchored_line(tmp_path, anchors, 45, not_carries=((20, 22),))
    flags = line.gap_flags()
    assert not flags[20] and not flags[21]
    assert flags[23]


def test_rejecting_the_middle_of_three_carries_in_a_row_keeps_its_neighbours(tmp_path):
    # carries 20-22, 22-24 and 24-26, each 2 traces over 1.0 m; the long step of each is its last
    anchors = [(0, 0.0), (20, 0.34), (22, 1.34), (24, 2.34), (26, 3.34), (46, 3.34 + 20 / 60)]

    def line(**kw):
        return _anchored_line(tmp_path, anchors, 47, **kw)

    assert np.flatnonzero(line().gap_flags()).tolist() == [21, 23, 25]
    rejected = line(not_carries=((22, 24),))
    assert np.flatnonzero(rejected.gap_flags()).tolist() == [21, 25]
    assert np.flatnonzero(rejected.measuring_axis().carries).tolist() == [21, 25]


def test_a_pair_that_is_not_an_anchor_window_changes_nothing(tmp_path):
    plain = _carry_line(tmp_path)
    saved = _carry_line(tmp_path, not_carries=((0, 20), (20, 24)))
    # (0, 20) is a window, but of no hatch; (20, 24) is no window at all
    np.testing.assert_array_equal(saved.distance_along(), plain.distance_along())
    np.testing.assert_array_equal(saved.gap_flags(), plain.gap_flags())
    assert [c.windows for c in saved.carries()] == [c.windows for c in plain.carries()]
    assert not any(c.rejected for c in saved.carries())


def test_a_saved_pair_over_no_carry_keeps_the_gap_flags(tmp_path):
    plain = _carry_line(tmp_path).gap_flags()
    saved = _carry_line(tmp_path, not_carries=((0, 20),)).gap_flags()
    np.testing.assert_array_equal(saved, plain)
    assert plain.any()


def test_gap_flags_of_a_line_with_no_gps_are_all_false(tmp_path):
    line = _line(tmp_path)
    flags = line.gap_flags()
    assert flags.shape == (line.n_traces - 1,) and not flags.any()


def test_a_short_long_step_between_two_rejected_carries_is_no_gap(tmp_path):
    from nsgeo.geometry.spacing import gap_steps

    # carries 20-22 and 23-25 (2 traces over 1.0 m each); step 22 is one trace over 0.45 m
    anchors = [(0, 0.0), (20, 0.34), (22, 1.34), (23, 1.79), (25, 2.79), (45, 2.79 + 20 / 60)]

    def line(**kw):
        return _anchored_line(tmp_path, anchors, 46, **kw)

    plain = line()
    np.testing.assert_array_equal(plain.gap_flags(), gap_steps(plain.distance_along()))
    assert plain.gap_flags()[22]  # the 0.45 m step rides in the carries' run
    both = line(not_carries=((20, 22), (23, 25)))
    assert not both.gap_flags()[20:25].any()
    # the 0.45 m step joins the first carry's hatch: one row of two windows, then the second
    assert [c.windows for c in plain.carries()] == [((20, 22), (22, 23)), ((23, 25),)]
    # the first row has a window left unsaved, so it still reads as a carry
    assert [c.rejected for c in both.carries()] == [False, True]


# -- carry rows are hatches (#263) ----------------------------------------------------


def _hatch_line(tmp_path, **kw):
    """Anchors 20 and 22 are 2 traces and 0.52 m apart: a hatch that misses the carry rule."""
    anchors = [(0, 0.0), (20, 0.34), (22, 0.86), (42, 0.86 + 20 / 60)]
    return _anchored_line(tmp_path, anchors, 43, **kw)


def _carry_and_step_line(tmp_path, **kw):
    """A carry window 20-28, then a 1-trace window 28-29 of 0.46 m: one hatch."""
    anchors = [(0, 0.0), (20, 0.34), (28, 2.44), (29, 2.90), (49, 2.90 + 20 / 60)]
    return _anchored_line(tmp_path, anchors, 50, **kw)


def test_a_hatch_with_no_carry_is_a_row(tmp_path):
    line = _hatch_line(tmp_path)
    assert line.gap_flags()[20:22].all()
    (row,) = line.carries()
    assert (row.first, row.last, row.windows) == (20, 22, ((20, 22),))
    assert row.gps_m == pytest.approx(0.52)
    assert row.wheel_m == pytest.approx(2 / 60)
    assert not row.rejected and not row.real


def test_a_hatch_over_a_carry_and_the_long_step_after_it_is_one_row(tmp_path):
    line = _carry_and_step_line(tmp_path)
    (row,) = line.carries()
    assert (row.first, row.last) == (20, 29)
    assert row.windows == ((20, 28), (28, 29))
    assert row.gps_m == pytest.approx(2.10 + 0.46)
    assert row.wheel_m == pytest.approx(9 / 60)


def test_not_a_carry_on_a_row_closes_its_whole_hatch(tmp_path):
    plain = _carry_and_step_line(tmp_path)
    (row,) = plain.carries()
    line = _carry_and_step_line(tmp_path, not_carries=row.windows)
    assert plain.gap_flags().any() and not line.gap_flags().any()
    steps = np.diff(line.distance_along())
    np.testing.assert_allclose(steps[20:28], 2.1 / 8, atol=1e-9)  # the carry window, even
    (rejected,) = line.carries()
    assert rejected.rejected and not rejected.real
    assert (rejected.first, rejected.last, rejected.windows) == (20, 29, row.windows)


def _bridge_line(tmp_path, **kw):
    """RTK anchors at 20 and 24 with a non-RTK fix at 22 between them (a bridge): 4 traces over
    1.0 m by the GPS, a hatch."""
    from nsgeo.geometry.track import TrackFix, TrackPlacement

    p = tmp_path / "bridge.DZT"
    write_dzt(p, np.zeros((64, 45), dtype=np.int32), traces_per_metre=60.0)
    marks = [(0, 0.0, 4), (20, 0.34, 4), (22, 0.60, 1), (24, 1.34, 4), (44, 1.34 + 20 / 60, 4)]
    fixes = tuple(TrackFix(trace=t, x=x, y=0.0, lat=45.2, lon=10.5, quality=q) for t, x, q in marks)
    return Line.open(p, TrackPlacement(fixes=fixes, crs="LOCAL", **kw))


def test_a_bridges_hatch_is_a_row_like_any_other(tmp_path):
    line = _bridge_line(tmp_path)
    (bridge,) = line.placement.bridges()
    assert (bridge.first_trace, bridge.last_trace) == (20, 24)
    (row,) = line.carries()
    assert (row.first, row.last) == (20, 24)
    assert (20, 24) in row.windows
    assert not row.rejected
    closed = _bridge_line(tmp_path, not_carries=row.windows)
    (rejected,) = closed.carries()
    assert rejected.rejected and rejected.windows == row.windows
    assert not closed.gap_flags()[20:24].any()


def test_a_row_with_some_windows_saved_is_not_rejected(tmp_path):
    line = _carry_and_step_line(tmp_path, not_carries=((28, 29),))
    (row,) = line.carries()
    assert not row.rejected
    # the saved window is ordinary, so the hatch's other steps still gap
    assert not line.gap_flags()[28] and line.gap_flags()[27]


def test_real_carries_mark_a_row_real_and_change_nothing_else(tmp_path):
    plain = _carry_and_step_line(tmp_path)
    windows = plain.carries()[0].windows
    part = dataclasses.replace(plain, real_carries=windows[:1])
    assert not part.carries()[0].real
    line = dataclasses.replace(plain, real_carries=windows)
    (row,) = line.carries()
    assert row.real and not row.rejected
    np.testing.assert_array_equal(line.distance_along(), plain.distance_along())
    np.testing.assert_array_equal(line.gap_flags(), plain.gap_flags())
    # a pair that is no window is ignored; a row in both lists reads rejected, not real
    odd = dataclasses.replace(plain, real_carries=((20, 24),))
    assert not odd.carries()[0].real
    both = dataclasses.replace(
        _carry_and_step_line(tmp_path, not_carries=windows), real_carries=windows
    )
    assert both.carries()[0].rejected and not both.carries()[0].real


def test_a_track_without_rtk_has_no_rows(tmp_path):
    # fixes that scatter by metres are no carries (M21d); a saved pair changes nothing
    line = _carry_line(tmp_path, anchor_on="all", not_carries=((20, 28),))
    assert line.carries() == ()
    assert line.gap_flags().shape == (48,)
    plain = _carry_line(tmp_path, anchor_on="all")
    np.testing.assert_array_equal(line.gap_flags(), plain.gap_flags())


def test_a_line_with_no_wheel_or_no_gps_has_no_rows(tmp_path):
    from nsgeo.geometry.track import TrackFix, TrackPlacement

    assert _line(tmp_path).carries() == ()
    p = tmp_path / "nowheel.DZT"
    write_dzt(p, np.zeros((64, 49), dtype=np.int32), traces_per_metre=0.0)
    fixes = tuple(
        TrackFix(trace=t, x=x, y=0.0, lat=45.2, lon=10.5, quality=4)
        for t, x in [(0, 0.0), (20, 0.34), (28, 2.44), (48, 2.78)]
    )
    line = Line.open(p, TrackPlacement(fixes=fixes, crs="LOCAL", not_carries=((20, 28),)))
    assert line.carries() == ()
    # a pair saved on a line with no wheel changes nothing: its gap stays
    unsaved = Line.open(p, TrackPlacement(fixes=fixes, crs="LOCAL"))
    assert unsaved.gap_flags().any()
    np.testing.assert_array_equal(line.gap_flags(), unsaved.gap_flags())


def test_rejecting_every_row_closes_every_hatch(tmp_path):
    for line in (_carry_line(tmp_path), _hatch_line(tmp_path), _carry_and_step_line(tmp_path)):
        hatched = np.flatnonzero(line.gap_flags()).tolist()
        covered = sorted({k for c in line.carries() for i, j in c.windows for k in range(i, j)})
        assert set(hatched) <= set(covered)
        everything = tuple(w for c in line.carries() for w in c.windows)
        closed = dataclasses.replace(
            line, placement=dataclasses.replace(line.placement, not_carries=everything)
        )
        assert not closed.gap_flags().any()
