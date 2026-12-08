"""`check` and `report`, the stop-and-report helpers every plan and solve uses (#236)."""

from __future__ import annotations

import pytest
from nsgeo.slices import SolveStopped
from nsgeo.slices.stopping import check, report


def test_check_raises_only_when_asked():
    check(None)
    check(lambda: False)
    with pytest.raises(SolveStopped):
        check(lambda: True)


def test_report_hands_the_fraction_on_when_there_is_a_listener():
    seen: list[float] = []
    report(None, 0.5)
    report(seen.append, 0.25)
    assert seen == [0.25]
