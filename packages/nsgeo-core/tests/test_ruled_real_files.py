"""Ruled lines against the real GPS surveys (gitignored; skips when absent).

Assertions are axes, signs, counts and metres along a line only: never a coordinate.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.track import track_from_log
from nsgeo.geometry.track_fit import fit_frame
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.model import Line

from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES, GRID2_LINES


def _survey(dzts):
    """Every line of a survey on one shared origin, and a grid fitted to their tracks."""
    to_xy = None
    lines = []
    for dzt in dzts:
        header = read_header(dzt)
        n = trace_count(dzt, header)
        dzg = dzg_for(dzt)
        assert dzg is not None, f"no DZG beside {dzt.name}"
        log = read_dzg(dzg, n)
        if to_xy is None:
            to_xy = local_xy(*next((f.lat, f.lon) for f in log.fixes if f.quality == 4))
        placement = track_from_log(log, to_xy, "LOCAL")
        lines.append(Line.open(dzt, dataclasses.replace(placement, grid_id="g")))
    tracks = [ln.trace_coords({}) for ln in lines]
    grid = fit_frame(tracks, 0.5).as_grid("g", "LOCAL", 0.5)
    return grid, lines


@pytest.mark.parametrize(
    "dzts",
    [
        pytest.param(
            GPS_LINES, id="with-dzg", marks=pytest.mark.skipif(not GPS_LINES, reason="no survey")
        ),
        pytest.param(
            GRID2_LINES, id="grid2", marks=pytest.mark.skipif(not GRID2_LINES, reason="no survey")
        ),
    ],
)
def test_every_real_gps_line_is_ruled_along_y_without_turning_back(dzts):
    grid, lines = _survey(dzts)
    for line in lines:
        ruled = line.ruled(grid)
        assert ruled is not None, line.path.name
        assert ruled.axis == "y", line.path.name
        assert ruled.distance.shape == (line.n_traces,)
        assert ruled.carries.shape == (line.n_traces - 1,)
        assert np.all(np.diff(ruled.distance) * ruled.direction >= -1e-9), line.path.name
    # Walked zigzag, file 1 up the fitted grid: the lines alternate, starting forward.
    rs = [line.ruled(grid) for line in lines]
    assert [r.direction for r in rs] == [1 if i % 2 == 0 else -1 for i in range(len(rs))]
