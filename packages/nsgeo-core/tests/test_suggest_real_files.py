"""The spin finder against the real GPS surveys (gitignored; skips when absent).

Assertions are trace numbers and counts only: never a coordinate.
"""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.geometry.spacing import squeezed
from nsgeo.geometry.track import track_from_log
from nsgeo.io import dzg_for, read_dzg, read_dzx, read_header, read_samples, trace_count
from nsgeo.suggest import Suggestion, find_repeats, skip_rows_for

from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES

pytestmark = pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")


def _named(stem):
    (found,) = [p for p in GPS_LINES if p.stem == stem]
    return found


def _raw(dzt):
    return read_samples(dzt, read_header(dzt))[0]


def _marks(dzt):
    dzx = read_dzx(dzt)
    return [m.scan for m in dzx.marks] if dzx else []


def _distance(dzt) -> np.ndarray:
    header = read_header(dzt)
    n = trace_count(dzt, header)
    log = read_dzg(dzg_for(dzt), n)
    first = next(f for f in log.fixes if f.quality == 4)
    track = track_from_log(log, local_xy(first.lat, first.lon), "LOCAL")
    return track.distance_along(n, header)


def _find(stem, *, with_squeezed=False):
    dzt = _named(stem)
    data = _raw(dzt)
    return find_repeats(
        data,
        skip_rows=skip_rows_for(data),
        marks=_marks(dzt),
        squeezed=squeezed(_distance(dzt)) if with_squeezed else (),
    )


def test_file016_spin() -> None:
    (s,) = _find("FILE__016")
    assert s == Suggestion(355, 421, s.reason)
    assert s.reason == "67 near-identical traces; operator marks at 354 and 421"


def test_file028_first_spin() -> None:
    got = [s for s in _find("FILE__028") if s.first <= 843 and s.last >= 921]
    assert len(got) == 1
    assert (got[0].first, got[0].last) == (842, 921)  # the mark at 841 starts it


def test_file028_has_no_other_repeat_found_by_content() -> None:
    assert len(_find("FILE__028")) == 1


def test_file011_pause() -> None:
    # Measured 31-41 (31-42 when the rows above the direct wave are cut at 40).
    (s,) = _find("FILE__011")
    assert (s.first, s.last) == (31, 41)


def test_file028_second_spin_reported() -> None:
    # Too patchy for the content test at 0.35; the GPS squeeze finds it.
    got = [s for s in _find("FILE__028", with_squeezed=True) if s.first >= 1264 and s.last <= 1360]
    assert [(s.first, s.last) for s in got] == [(1282, 1353)]
    assert got[0].reason == "squeezed by the GPS"
