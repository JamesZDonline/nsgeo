"""Rejecting a carry against the real GPS surveys (#263; gitignored, skips when absent).

Assertions are file names, trace numbers and flags only: never a coordinate.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.spacing import gap_steps
from nsgeo.geometry.track import track_from_log
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.model import Line

from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES, GRID2_LINES
from tests.test_ruled_real_files import _survey


def _gps_line(dzt) -> Line:
    header = read_header(dzt)
    dzg = dzg_for(dzt)
    assert dzg is not None, f"no DZG beside {dzt.name}"
    log = read_dzg(dzg, trace_count(dzt, header))
    first = next(f for f in log.fixes if f.quality == 4)
    return Line.open(dzt, track_from_log(log, local_xy(first.lat, first.lon), "LOCAL"))


@pytest.mark.skipif(not (GPS_LINES and GRID2_LINES), reason="no real GPS surveys")
def test_every_line_without_rejections_keeps_its_gap_flags():
    for dzt in [*GPS_LINES, *GRID2_LINES]:
        line = _gps_line(dzt)
        np.testing.assert_array_equal(
            line.gap_flags(), gap_steps(line.distance_along()), err_msg=dzt.name
        )


@pytest.mark.skipif(not GRID2_LINES, reason="no grid2 survey")
def test_rejecting_file_026s_two_carries_closes_both_gaps():
    grid, lines = _survey(GRID2_LINES)
    (plain,) = [ln for ln in lines if ln.path.stem == "FILE__026"]
    windows = [(c.first, c.last) for c in plain.placement.carries(plain.header)]
    assert (1495, 1497) in windows and (1498, 1500) in windows
    before = plain.gap_flags()[1495:1500]
    assert before.any()
    np.testing.assert_array_equal(plain.ruled(grid).carries[1495:1500], before)
    line = dataclasses.replace(
        plain,
        placement=dataclasses.replace(plain.placement, not_carries=((1495, 1497), (1498, 1500))),
    )
    assert gap_steps(line.distance_along())[1495:1500].any()
    assert not line.gap_flags()[1495:1500].any()
    assert not line.measuring_axis().carries[1495:1500].any()
    assert not line.ruled(grid).carries[1495:1500].any()
    assert plain.measuring_axis().carries[1495:1500].any()
