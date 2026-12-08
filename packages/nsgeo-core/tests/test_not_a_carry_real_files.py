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


def _rejecting(line: Line, rows) -> Line:
    windows = tuple(w for c in rows for w in c.windows)
    return dataclasses.replace(
        line, placement=dataclasses.replace(line.placement, not_carries=windows)
    )


@pytest.mark.skipif(not GRID2_LINES, reason="no grid2 survey")
def test_file_026_has_three_rows_and_rejecting_them_closes_every_gap():
    grid, lines = _survey(GRID2_LINES)
    (plain,) = [ln for ln in lines if ln.path.stem == "FILE__026"]
    rows = plain.carries()
    assert [(c.first, c.last) for c in rows] == [(1493, 1495), (1495, 1498), (1498, 1500)]
    assert [c.windows for c in rows][1] == ((1495, 1497), (1497, 1498))
    assert [round(c.gps_m, 2) for c in rows][0] == 0.52
    before = plain.gap_flags()[1480:1510]
    assert before.any()
    np.testing.assert_array_equal(plain.ruled(grid).carries[1480:1510], before)
    line = _rejecting(plain, rows)
    assert gap_steps(line.distance_along())[1480:1510].any()
    assert not line.gap_flags()[1480:1510].any()
    assert not line.measuring_axis().carries[1480:1510].any()
    assert not line.ruled(grid).carries[1480:1510].any()
    assert all(c.rejected for c in line.carries())
    assert plain.measuring_axis().carries[1480:1510].any()


@pytest.mark.skipif(not GRID2_LINES, reason="no grid2 survey")
def test_file_050_has_one_row_over_its_carry_and_the_steps_beyond():
    _, lines = _survey(GRID2_LINES)
    (plain,) = [ln for ln in lines if ln.path.stem == "FILE__050"]
    rows = [c for c in plain.carries() if c.first == 270]
    assert len(rows) == 1
    assert rows[0].windows == ((270, 273), (273, 275), (275, 276))
    assert plain.gap_flags()[260:290].any()
    assert not _rejecting(plain, rows).gap_flags()[260:290].any()


@pytest.mark.skipif(not (GPS_LINES and GRID2_LINES), reason="no real GPS surveys")
def test_on_every_line_the_rows_are_the_hatches_and_rejecting_them_closes_them():
    for _, lines in (_survey(GPS_LINES), _survey(GRID2_LINES)):
        for line in lines:
            rows = line.carries()
            covered = {k for c in rows for i, j in c.windows for k in range(i, j)}
            covered = {k for k in covered if 0 <= k < line.n_traces - 1}
            hatched = set(np.flatnonzero(gap_steps(line.distance_along())).tolist())
            # every hatched step is in a row, and every row holds a hatched step; a window
            # may also hold steps that are not hatched, so the row's steps are the hatched
            # ones inside its windows
            assert hatched <= covered, line.path.name
            for c in rows:
                steps = {k for i, j in c.windows for k in range(i, j)}
                assert hatched & steps, (line.path.name, c.first)
            assert not _rejecting(line, rows).gap_flags().any(), line.path.name
