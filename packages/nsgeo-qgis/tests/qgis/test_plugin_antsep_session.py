"""`LineVelocity.set_antenna_sep` (#296): sets the antenna separation of the
lines named, in one change, and refuses a value a fit cannot take."""

from __future__ import annotations

import json

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo_qgis.session import SiteSession
from plugin_testing import synthetic_dzt


@pytest.fixture
def session(qgis_app, tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.set_site_crs("EPSG:32632")
    s.add_grid(Grid("A", (500.0, 700.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5))
    lines = [
        Line.open(
            synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT"),
            GridPlacement("A", "y", 0.5 * i, 0.0, 1, f"L{i}"),
        )
        for i in (1, 2, 3)
    ]
    s.add_lines(lines)
    s._set_dirty(False)
    return s


def _changes(session) -> list[None]:
    seen: list[None] = []
    session.lines_changed.connect(lambda: seen.append(None))
    return seen


def test_setting_the_separation_of_several_lines_is_one_change(session):
    a, b, c = session.keys()
    seen = _changes(session)
    session.line_velocity.set_antenna_sep([a, b], 0.23)
    assert session.line_for_key(a).antenna_sep_m == 0.23
    assert session.line_for_key(b).antenna_sep_m == 0.23
    assert session.line_for_key(c).antenna_sep_m is None
    assert len(seen) == 1
    assert session.dirty


def test_setting_the_same_value_changes_nothing(session):
    a, *_ = session.keys()
    session.line_velocity.set_antenna_sep([a], 0.23)
    session._set_dirty(False)
    seen = _changes(session)
    session.line_velocity.set_antenna_sep([a], 0.23)
    assert seen == []
    assert not session.dirty


def test_none_unsets_a_line(session):
    a, *_ = session.keys()
    session.line_velocity.set_antenna_sep([a], 0.23)
    session.line_velocity.set_antenna_sep([a], None)
    assert session.line_for_key(a).antenna_sep_m is None
    assert session.line_for_key(a).fit_antsep_m == 0.0


def test_an_explicit_zero_is_kept_apart_from_unset(session):
    a, *_ = session.keys()
    session.line_velocity.set_antenna_sep([a], 0.0)
    assert session.line_for_key(a).antenna_sep_m == 0.0


@pytest.mark.parametrize("bad", [-0.01, 5.01, float("nan"), float("inf")])
def test_a_value_a_fit_cannot_take_is_refused_and_nothing_changes(session, bad):
    a, b, _ = session.keys()
    seen = _changes(session)
    with pytest.raises(ValueError, match="antenna separation"):
        session.line_velocity.set_antenna_sep([a, b], bad)
    assert session.line_for_key(a).antenna_sep_m is None
    assert seen == []


def test_an_unknown_key_is_refused_and_nothing_changes(session):
    a, *_ = session.keys()
    with pytest.raises(KeyError):
        session.line_velocity.set_antenna_sep([a, "nope.DZT"], 0.23)
    assert session.line_for_key(a).antenna_sep_m is None


def test_the_separation_is_saved_with_the_site(session, tmp_path):
    a, *_ = session.keys()
    session.line_velocity.set_antenna_sep([a], 0.23)
    session.save()
    doc = json.loads(session.json_path.read_text())
    (entry,) = [e for e in doc["lines"] if e.get("antenna_sep_m") is not None]
    assert entry["antenna_sep_m"] == 0.23
    assert doc["schema_version"] == 8
