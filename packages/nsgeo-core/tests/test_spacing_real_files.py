"""The gap rule against the real GPS surveys (gitignored; skips when absent).

Assertions are trace numbers, steps and counts only: never a coordinate.
"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry.spacing import gap_steps, left_out, squeezed
from nsgeo.geometry.track import track_from_log
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count

from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES, GRID2_LINES


def _distance(dzt) -> np.ndarray:
    header = read_header(dzt)
    n = trace_count(dzt, header)
    dzg = dzg_for(dzt)
    assert dzg is not None, f"no DZG beside {dzt.name}"
    log = read_dzg(dzg, n)
    first = next(f for f in log.fixes if f.quality == 4)
    track = track_from_log(log, local_xy(first.lat, first.lon), "LOCAL")
    return track.distance_along(n, header)


def _named(lines, stem):
    (found,) = [p for p in lines if p.stem == stem]
    return found


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_the_gps_surveys_lifts_are_gaps_and_their_slips_are_not():
    d28 = _distance(_named(GPS_LINES, "FILE__028"))
    g28 = gap_steps(d28)
    assert g28[841]  # trace 841 -> 842
    assert not g28[1359]  # 0.14 m: under the 0.5 m minimum
    assert g28[1267:1271].all()  # the second lift leaves out 3 traces, 1268-1270
    assert not g28[1271]

    out = left_out(_distance(_named(GPS_LINES, "FILE__016")))
    assert out[355:363].all()
    assert not out[354] and not out[363]
    assert np.flatnonzero(left_out(_distance(_named(GPS_LINES, "FILE__028")))).tolist() == [
        1268,
        1269,
        1270,
    ]


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_a_stretch_under_half_a_metre_is_not_a_gap():
    d11 = _distance(_named(GPS_LINES, "FILE__011"))
    assert np.flatnonzero(gap_steps(d11)).tolist() == [651, 652, 653]
    assert np.flatnonzero(left_out(d11)).tolist() == [652, 653]  # not 29


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_the_gps_lines_with_a_gap_count():
    with_gap = sum(bool(gap_steps(_distance(dzt)).any()) for dzt in GPS_LINES)
    assert with_gap == 8


@pytest.mark.skipif(not GRID2_LINES, reason="no grid2 survey")
def test_the_grid2_lines_with_a_gap_count():
    with_gap = sum(bool(gap_steps(_distance(dzt)).any()) for dzt in GRID2_LINES)
    assert with_gap == 3  # measured under the 10x rule, 0.5 m minimum


@pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")
def test_squeezed_stretches_on_the_real_lines():
    assert squeezed(_distance(_named(GPS_LINES, "FILE__011"))) == []
    s16 = squeezed(_distance(_named(GPS_LINES, "FILE__016")))
    assert len(s16) == 1 and s16[0][0] == 363 and s16[0][1] - s16[0][0] + 1 >= 50
    s28 = squeezed(_distance(_named(GPS_LINES, "FILE__028")))
    assert 856 in [a for a, _ in s28]
