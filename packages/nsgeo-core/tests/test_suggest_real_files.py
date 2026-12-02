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
from tests.real_data import CAMPUS_LINES, GPS_LINES

pytestmark = pytest.mark.skipif(not GPS_LINES, reason="no real GPS surveys")


def _named(stem, lines=GPS_LINES):
    (found,) = [p for p in lines if p.stem == stem]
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


def _find(stem, *, with_squeezed=False, lines=GPS_LINES):
    dzt = _named(stem, lines)
    data = _raw(dzt)
    return find_repeats(
        data,
        skip_rows=skip_rows_for(data),
        marks=_marks(dzt),
        squeezed=squeezed(_distance(dzt)) if with_squeezed else (),
        traces_per_metre=read_header(dzt).traces_per_metre,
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


def test_file011_pause_is_too_short_to_be_a_spin() -> None:
    # A quiet 31-41 (11 traces): the author kept it at the walkthrough. Under
    # half a metre of wheel (30 traces at 60/m), so it is not suggested.
    assert _find("FILE__011") == []


@pytest.mark.skipif(not CAMPUS_LINES, reason="no campus lines")
def test_tape_file008_pause_is_too_short_to_be_a_spin() -> None:
    # The campus tape line's quiet 39-49 (11 traces), kept at the walkthrough.
    assert _find("FILE__008", lines=CAMPUS_LINES) == []


def test_file028_second_spin_reported() -> None:
    # Too patchy for the content test at 0.35; the GPS squeeze finds it.
    got = [s for s in _find("FILE__028", with_squeezed=True) if s.first >= 1264 and s.last <= 1360]
    assert [(s.first, s.last) for s in got] == [(1282, 1353)]
    assert got[0].reason == "squeezed by the GPS"
