"""Trim traces (#241): the session's trim edits and the background suggestions."""

from __future__ import annotations

import dataclasses

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model import Line, Trim
from nsgeo.suggest import Suggestion
from nsgeo_qgis import suggestions as suggestions_mod
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.suggestions import SuggestionService
from plugin_testing import synthetic_dzt

N = 60


@pytest.fixture
def setup(qgis_app, tmp_path):
    session = SiteSession()
    session.new_site(tmp_path)
    session.set_site_crs("EPSG:32632")
    session.add_grid(Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32632", 0.5))
    path = synthetic_dzt(tmp_path / "raw", "FILE__001.DZT", n_traces=N, traces_per_metre=10.0)
    session.add_lines([Line.open(path, GridPlacement("A", "y", 1.0, 0.0, 1, "one"))])
    key = session.keys()[-1]
    service = SuggestionService(session)
    yield session, key, service
    service.close()


def _wait(service, session, key):
    assert service.settle(20.0)
    return service.suggestions(key)


def test_trim_then_undo_restores_the_line(setup):
    session, key, _ = setup
    before = session.line_for_key(key)
    session._set_dirty(False)
    session.trim(key, Trim(5, 9, "yours"))
    assert session.line_for_key(key).trims == (Trim(5, 9, "yours"),)
    session.undo_trim(key, 0)
    assert (session.line_for_key(key).trims, session.line_for_key(key).kept) == ((), ())
    session.keep(key, Trim(20, 30, "spin", "Spin filler"))
    assert session.line_for_key(key).trims == ()
    session.undo_keep(key, 0)
    assert (session.line_for_key(key).trims, session.line_for_key(key).kept) == ((), ())
    assert session.line_for_key(key).placement == before.placement


def test_trim_marks_the_site_dirty_and_emits(setup):
    session, key, _ = setup
    session._set_dirty(False)
    seen = []
    session.trims_changed.connect(seen.append)
    session.trim(key, Trim(5, 9, "yours"))
    assert session.dirty
    assert seen == [key]
    session.move_trim(key, 0, 6, 10)
    assert session.line_for_key(key).trims == (Trim(6, 10, "yours"),)
    assert seen == [key, key]


def test_trims_survive_edit_lines(setup):
    session, key, _ = setup
    session.trim(key, Trim(5, 9, "yours"))
    line = session.line_for_key(key)
    session._replace_line(key, dataclasses.replace(line, placement=line.placement))
    assert session.line_for_key(key).trims == (Trim(5, 9, "yours"),)


def test_keep_hides_a_suggestion_it_mostly_covers(setup, monkeypatch):
    session, key, service = setup
    monkeypatch.setattr(
        suggestions_mod,
        "find_repeats",
        lambda *a, **k: [Suggestion(10, 29, "Spin filler"), Suggestion(40, 55, "Spin filler")],
    )
    service.request([key])
    found = _wait(service, session, key)
    assert [(s.first, s.last) for s in found] == [(10, 29), (40, 55)]
    session.keep(key, Trim(10, 29, "spin", "Spin filler"))
    assert [(s.first, s.last) for s in service.suggestions(key)] == [(40, 55)]


def test_suggestions_exclude_trimmed_ranges(setup, monkeypatch):
    session, key, service = setup
    monkeypatch.setattr(
        suggestions_mod,
        "find_repeats",
        lambda *a, **k: [Suggestion(10, 29, "Spin filler"), Suggestion(40, 55, "Spin filler")],
    )
    ready = []
    service.ready.connect(ready.append)
    assert service.suggestions(key) is None
    service.request([key])
    _wait(service, session, key)
    assert ready == [key]
    session.trim(key, Trim(10, 29, "spin", "Spin filler"))
    assert [(s.first, s.last) for s in service.suggestions(key)] == [(40, 55)]
    assert session.line_for_key(key).trims == (Trim(10, 29, "spin", "Spin filler"),)


def test_suggestions_are_cached_per_file(setup, monkeypatch):
    session, key, service = setup
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return [Suggestion(10, 29, "Spin filler")]

    monkeypatch.setattr(suggestions_mod, "find_repeats", fake)
    session._set_dirty(False)
    service.request([key])
    _wait(service, session, key)
    ready = []
    service.ready.connect(ready.append)
    service.request([key])
    service.settle(20.0)
    assert len(calls) == 1
    assert ready == [key]
    assert not session.dirty
