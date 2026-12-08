"""track_fit against the real GPS surveys (gitignored; skips when absent).

Assertions are counts, spacings, angles and fractions only: never a coordinate.
Every line of a survey is projected about ONE shared origin, the first file's
first RTK fix, read at run time.
"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry.track import track_from_log
from nsgeo.geometry.track_fit import fit_frame, main_direction, measure_spacing
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.slices import CubeFrame, covered_cells

from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES, GRID2_LINES


def survey_tracks(dzts):
    to_xy = None
    tracks = []
    for dzt in dzts:
        header = read_header(dzt)
        n = trace_count(dzt, header)
        dzg = dzg_for(dzt)
        assert dzg is not None, f"no DZG beside {dzt.name}"
        log = read_dzg(dzg, n)
        if to_xy is None:
            first = next(f for f in log.fixes if f.quality == 4)
            to_xy = local_xy(first.lat, first.lon)
        tracks.append(track_from_log(log, to_xy, "LOCAL").trace_coords(n, header, {}))
    return tracks


def every_trace_inside(grid, tracks, tol=1e-6):
    """Every finite trace lies in `grid`, to `tol` m (the edge sits on the outermost one)."""
    local = np.vstack([grid.to_local(t) for t in tracks])
    local = local[np.isfinite(local).all(axis=1)]
    return bool(
        (local[:, 0] >= -tol).all()
        and (local[:, 0] <= grid.size_x + tol).all()
        and (local[:, 1] >= -tol).all()
        and (local[:, 1] <= grid.size_y + tol).all()
    )


def cube_cell_count(cube):
    return cube.nx * cube.ny


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS survey in tests/data/local")
def test_the_first_survey_fits_along_its_sixty_lines():
    tracks = survey_tracks(GPS_LINES)
    assert len(tracks) == 60
    assert main_direction(tracks) == pytest.approx(3.8, abs=0.5)  # spec §2: bearing 3.8°
    s = measure_spacing(tracks)
    assert s == pytest.approx(0.496, abs=0.01)  # spec §2: 0.496 m by GPS
    frame = fit_frame(tracks, s)
    assert frame.lined_up and frame.size_x == pytest.approx(60 * s, abs=0.3)
    grid = frame.as_grid("G", "LOCAL", s)
    # Walkthrough W3: the outer line by FILE__060 wanders past the half-spacing margin,
    # and the grid grows to hold it rather than leave its traces out of the slices.
    assert every_trace_inside(grid, tracks)
    cube = CubeFrame.for_grid(grid, s)
    # Measured 0.85: real lines wander and their gaps run 0.13-0.86 m, so some cell columns
    # and the start/end rows are part-empty even with a correct frame.
    assert covered_cells(cube, tracks) / cube_cell_count(cube) >= 0.8


@pytest.mark.skipif(not GRID2_LINES, reason="no real second survey in tests/data/local")
def test_the_second_survey_fits_too():
    tracks = survey_tracks(GRID2_LINES)
    assert main_direction(tracks) is not None
    s = measure_spacing(tracks)
    assert s is not None and 0.45 < s < 0.55
    frame = fit_frame(tracks, s)
    assert frame.lined_up
    grid = frame.as_grid("G", "LOCAL", s)
    assert every_trace_inside(grid, tracks)


@pytest.mark.parametrize("files", [GPS_LINES, GRID2_LINES], ids=["with-dzg", "grid2"])
def test_file_one_runs_up_the_fitted_grid(files):
    if not files:
        pytest.skip("no real survey in tests/data/local")
    tracks = survey_tracks(files)
    s = measure_spacing(tracks)
    grid = fit_frame(tracks, s).as_grid("G", "LOCAL", s)
    first = grid.to_local(tracks[0])
    first = first[np.isfinite(first).all(axis=1)]
    assert first[-1, 1] > first[0, 1]
