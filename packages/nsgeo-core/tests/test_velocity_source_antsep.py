"""A velocity record's members note the separation and lead their numbers
were measured with (#296), and a record without one saves as before."""

from __future__ import annotations

import pytest
from nsgeo.velocity_fit import StoredFit
from nsgeo.velocity_source import SourceFit

TODAYS_KEYS = {
    "line_key",
    "fit_id",
    "fitted_at",
    "line_label",
    "t0_ns",
    "v_m_ns",
    "v_stderr_m_ns",
    "zero_ns",
}


def _fit(**model: float) -> StoredFit:
    return StoredFit(
        t0_ns=2.0,
        v_m_ns=0.12,
        v_stderr_m_ns=0.004,
        rms_ns=0.05,
        apex_trace=10,
        points=((8, 2.4), (10, 2.0), (12, 2.4)),
        fitted_at="2026-12-07T00:00:00+00:00",
        zero_ns=0.58,
        **model,
    )


def test_a_member_without_separation_saves_todays_keys():
    member = SourceFit.of("L1.DZT", "fit-1", "L1", _fit())
    assert (member.antsep_m, member.lead_ns) == (0.0, 0.0)
    assert set(member.to_dict()) == TODAYS_KEYS
    assert SourceFit.from_dict(member.to_dict()) == member


def test_a_member_copies_the_fits_model_and_round_trips():
    member = SourceFit.of("L1.DZT", "fit-1", "L1", _fit(antsep_m=0.23, lead_ns=0.767))
    assert (member.antsep_m, member.lead_ns) == (0.23, 0.767)
    doc = member.to_dict()
    assert (doc["antsep_m"], doc["lead_ns"]) == (0.23, 0.767)
    assert SourceFit.from_dict(doc) == member


@pytest.mark.parametrize("bad", ["x", float("nan"), None, True])
def test_a_member_with_a_bad_separation_is_refused(bad):
    doc = SourceFit.of("L1.DZT", "fit-1", "L1", _fit(antsep_m=0.23)).to_dict()
    doc["antsep_m"] = bad
    with pytest.raises(ValueError):
        SourceFit.from_dict(doc)
