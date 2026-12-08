"""The measuring axis against the real GPS surveys (#262; gitignored, skips when absent).

Assertions are trace numbers, steps and metres along a line only: never a coordinate.
"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry.track import track_from_log
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.model import Line

from tests.dzg_data import local_xy
from tests.real_data import GRID2_LINES


def _gps_line(lines, stem) -> Line:
    """The line `stem` of `lines`, placed by its DZG on True distance."""
    (dzt,) = [p for p in lines if p.stem == stem]
    header = read_header(dzt)
    dzg = dzg_for(dzt)
    assert dzg is not None, f"no DZG beside {dzt.name}"
    log = read_dzg(dzg, trace_count(dzt, header))
    first = next(f for f in log.fixes if f.quality == 4)
    return Line.open(dzt, track_from_log(log, local_xy(first.lat, first.lon), "LOCAL"))


@pytest.mark.skipif(not GRID2_LINES, reason="no grid2 survey")
def test_file034_is_measured_by_the_wheel():
    line = _gps_line(GRID2_LINES, "FILE__034")
    tpm = line.header.traces_per_metre
    a, b = 1204, 1365  # two fixes 161 traces apart, where the GPS lags the wheel
    gps = line.distance_along()
    axis = line.measuring_axis()
    np.testing.assert_allclose(np.diff(axis.metres)[a:b], 1.0 / tpm, rtol=0, atol=1e-9)
    assert not axis.carries[a:b].any()
    wheel = (b - a) / tpm
    assert wheel == pytest.approx(2.68, abs=0.01)
    assert (axis.metres[b] - axis.metres[a]) / wheel == pytest.approx(1.0, abs=1e-9)
    assert gps[b] - gps[a] == pytest.approx(1.07, abs=0.01)
    assert (gps[b] - gps[a]) / wheel < 0.5
