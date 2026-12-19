"""Trim traces (#241): the session's trim edits and the background suggestions."""

from __future__ import annotations

import dataclasses
import json
import math
import time

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model import Line, Trim
from nsgeo.suggest import Suggestion
from nsgeo_qgis import suggestions as suggestions_mod
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.suggestions import SuggestionService
from plugin_testing import CRS, carried_line, synthetic_dzt
from qgis.PyQt.QtCore import QCoreApplication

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


def _until(service, done, seconds=8.0):
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        service.settle(0.2)
        QCoreApplication.processEvents()
    assert done(), "timed out"


def _wait(service, session, key):
    assert service.settle(20.0)
    return service.suggestions(key)


def test_trim_then_undo_restores_the_line(setup):
    session, key, _ = setup
    before = session.line_for_key(key)
    session._set_dirty(False)
    session.line_corrections.trim(key, Trim(5, 9, "yours"))
    assert session.line_for_key(key).trims == (Trim(5, 9, "yours"),)
    session.line_corrections.undo_trim(key, 0)
    assert (session.line_for_key(key).trims, session.line_for_key(key).kept) == ((), ())
    session.line_corrections.keep(key, Trim(20, 30, "spin", "Spin filler"))
    assert session.line_for_key(key).trims == ()
    session.line_corrections.undo_keep(key, 0)
    assert (session.line_for_key(key).trims, session.line_for_key(key).kept) == ((), ())
    assert session.line_for_key(key).placement == before.placement


def test_trim_marks_the_site_dirty_and_emits(setup):
    session, key, _ = setup
    session._set_dirty(False)
    seen = []
    session.trims_changed.connect(seen.append)
    session.line_corrections.trim(key, Trim(5, 9, "yours"))
    assert session.dirty
    assert seen == [key]
    session.line_corrections.move_trim(key, 0, 6, 10)
    assert session.line_for_key(key).trims == (Trim(6, 10, "yours"),)
    assert seen == [key, key]


def test_trims_survive_edit_lines(setup):
    from nsgeo_qgis.line_edit import LineEdit

    session, key, _ = setup
    session.line_corrections.trim(key, Trim(5, 9, "yours"))
    placement = session.line_for_key(key).placement
    session.edit_lines([LineEdit(key, placement, offset=1.75)])  # Move to grid / offset path
    assert session.line_for_key(key).trims == (Trim(5, 9, "yours"),)


def test_trims_survive_a_travel_shift(qgis_app, tmp_path):
    session, key = _gps_site(tmp_path)
    session.line_corrections.trim(key, Trim(5, 9, "yours"))
    session.line_corrections.set_travel_shift([key], 0.3)
    assert session.line_for_key(key).placement.travel_shift == 0.3
    assert session.line_for_key(key).trims == (Trim(5, 9, "yours"),)


def test_a_trim_re_attaches_the_stack_source_without_the_trimmed_traces(setup):
    session, key, _ = setup
    line = session.line_for_key(key)
    session.set_profiles(key, line.load())
    stack = session.stack_for(key)
    assert stack.source is not None and stack.source.data.shape[1] == N
    session.line_corrections.trim(key, Trim(5, 9, "yours"))
    source = session.stack_for(key).source
    assert source.data.shape[1] == N - 5
    assert not set(range(5, 10)) & set(source.trace_index.tolist())


def _gps_site(tmp_path):
    from plugin_testing import LAT0, LON0, M_PER_DEG, open_gps
    from plugin_testing import synthetic_gps_dzt as gps_dzt

    session = SiteSession()
    session.new_site(tmp_path)
    session.set_site_crs("EPSG:32632")
    track = [(t, LAT0 + t * 0.1 / M_PER_DEG, LON0, 4) for t in (0, N - 1)]
    path = gps_dzt(tmp_path / "raw", "FILE__002.DZT", track, n_traces=N, traces_per_metre=10.0)
    session.add_lines([open_gps(path)])
    return session, session.keys()[-1]


def test_no_op_edits_neither_emit_nor_dirty(setup):
    session, key, _ = setup
    session.line_corrections.trim(key, Trim(10, 30, "yours"))
    session._set_dirty(False)
    seen = []
    session.trims_changed.connect(seen.append)
    session.line_corrections.trim(key, Trim(12, 20, "yours"))  # wholly inside an existing trim
    session.line_corrections.move_trim(key, 0, 10, 30)  # to where it is
    assert not session.dirty
    assert seen == []
    with pytest.raises(IndexError):
        session.line_corrections.undo_trim(key, 5)
    with pytest.raises(IndexError):
        session.line_corrections.undo_keep(key, 0)
    assert not session.dirty and seen == []


def test_a_trimmed_suggestion_stays_hidden_after_its_trim_moves_inward(setup, monkeypatch):
    session, key, service = setup
    monkeypatch.setattr(
        suggestions_mod, "find_repeats", lambda *a, **k: [Suggestion(10, 29, "Spin filler")]
    )
    service.request([key])
    _wait(service, session, key)
    session.line_corrections.trim(key, Trim(10, 29, "spin", "Spin filler"))
    session.line_corrections.move_trim(key, 0, 12, 29)
    assert service.suggestions(key) == []


def _many(session, tmp_path, n):
    keys = []
    for i in range(n):
        path = synthetic_dzt(tmp_path / "raw", f"FILE__1{i:02d}.DZT", n_traces=N)
        session.add_lines([Line.open(path, GridPlacement("A", "y", 1.0, 0.0, 1, f"l{i}"))])
        keys.append(session.keys()[-1])
    return keys


def test_the_open_line_is_computed_before_the_rest_of_its_grid(setup, monkeypatch, tmp_path):
    session, key, service = setup
    others = _many(session, tmp_path, 3)
    order = []
    monkeypatch.setattr(
        suggestions_mod,
        "find_repeats",
        lambda data, **k: order.append(1) or [],
    )
    done = []
    service.ready.connect(done.append)
    service.request(others)
    service.request([key])  # the open line, asked for after its grid
    _until(service, lambda: len(done) >= 4)
    assert done.index(key) <= 1  # at most the one already running is ahead of it


def test_a_repeated_request_does_not_cancel_the_running_job(setup, monkeypatch, tmp_path):
    session, key, service = setup
    others = _many(session, tmp_path, 2)
    calls = []

    def slow(*a, **k):
        calls.append(1)
        time.sleep(0.15)  # long enough for a repeated request to land mid-job
        return []

    monkeypatch.setattr(suggestions_mod, "find_repeats", slow)
    done = []
    service.ready.connect(done.append)
    for _ in range(4):
        service.request([key, *others])
        time.sleep(0.05)
    _until(service, lambda: len(done) >= 3)
    service.settle(5.0)
    time.sleep(0.4)  # a wasted rerun would show by now
    assert len(calls) == 3


def test_one_unreadable_line_does_not_end_the_batch(setup, monkeypatch, tmp_path):
    session, key, service = setup
    others = _many(session, tmp_path, 2)
    real = suggestions_mod.raw_record

    def flaky(line, channel=0):
        if line.path.name.endswith("100.DZT"):
            raise OSError("unreadable")
        return real(line, channel)

    monkeypatch.setattr(suggestions_mod, "raw_record", flaky)
    monkeypatch.setattr(
        suggestions_mod, "find_repeats", lambda *a, **k: [Suggestion(1, 20, "Spin filler")]
    )
    done = []
    service.ready.connect(done.append)
    service.request([key, *others])
    _until(service, lambda: len(done) >= 3)
    assert service.suggestions(others[0]) == []
    assert service.suggestions(others[1]) != []
    assert service.suggestions(key) != []


def test_a_travel_shift_recomputes_a_gps_line_but_not_a_tape_line(qgis_app, tmp_path, monkeypatch):
    session, key = _gps_site(tmp_path)
    service = SuggestionService(session)
    calls = []
    monkeypatch.setattr(suggestions_mod, "find_repeats", lambda *a, **k: calls.append(1) or [])
    service.request([key])
    service.settle(20.0)
    service.request([key])
    service.settle(20.0)
    assert len(calls) == 1
    session.line_corrections.set_travel_shift([key], 0.3)
    assert service.suggestions(key) is None
    service.request([key])
    service.settle(20.0)
    assert len(calls) == 2
    service.close()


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
    session.line_corrections.keep(key, Trim(10, 29, "spin", "Spin filler"))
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
    session.line_corrections.trim(key, Trim(10, 29, "spin", "Spin filler"))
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


def test_a_suggestion_touched_by_a_spin_trim_is_decided(setup, monkeypatch):
    """Only spin trims come from suggestions: any overlap with one hides the suggestion, so a
    suggestion narrowed before it was trimmed is not offered again. A trim of the user's own
    hides it only when it mostly covers it."""
    session, key, service = setup
    monkeypatch.setattr(
        suggestions_mod, "find_repeats", lambda *a, **k: [Suggestion(10, 29, "Spin filler")]
    )
    service.request([key])
    _wait(service, session, key)
    session.line_corrections.trim(key, Trim(10, 14, "yours"))
    assert service.suggestions(key) == [Suggestion(10, 29, "Spin filler")]
    session.line_corrections.undo_trim(key, 0)
    session.line_corrections.trim(key, Trim(10, 14, "spin", "Spin filler"))
    assert service.suggestions(key) == []


def test_trimming_a_suggestion_that_straddles_a_trim_trims_both_sides(setup, monkeypatch):
    """A suggestion over a smaller trim of the user's own: Trim trims every side of it, each
    its own row. Keeping only the longer side left the shorter one neither trimmed nor offered
    again (the suggestion is hidden once a spin trim touches it)."""
    session, key, service = setup
    monkeypatch.setattr(
        suggestions_mod, "find_repeats", lambda *a, **k: [Suggestion(10, 40, "Spin filler")]
    )
    service.request([key])
    _wait(service, session, key)
    session.line_corrections.trim(key, Trim(20, 24, "yours"))
    (suggestion,) = service.suggestions(key)
    session.line_corrections.trim(
        key, Trim(suggestion.first, suggestion.last, "spin", suggestion.reason)
    )
    assert session.line_for_key(key).trims == (
        Trim(10, 19, "spin", "Spin filler"),
        Trim(20, 24, "yours"),
        Trim(25, 40, "spin", "Spin filler"),
    )
    assert service.suggestions(key) == []
    assert set(range(10, 41)).isdisjoint(session.line_for_key(key).kept_index().tolist())


def test_the_finder_gets_the_lines_traces_per_metre(setup, monkeypatch):
    # Walkthrough F1: the shortest suggestion is half a metre of the wheel's
    # traces, so the finder needs the header's traces per metre.
    session, key, service = setup
    seen = []
    monkeypatch.setattr(suggestions_mod, "find_repeats", lambda *a, **k: seen.append(k) or [])
    service.request([key])
    assert _wait(service, session, key) == []
    assert [k["traces_per_metre"] for k in seen] == [10.0]


class _Count:
    def __init__(self, signal):
        self.n = 0
        signal.connect(self._bump)

    def _bump(self, *_):
        self.n += 1


def _carried_in(session, tmp_path, **kw):
    session.add_lines([carried_line(tmp_path, **kw)])
    return session.keys()[-1]


@pytest.fixture
def gps_session(qgis_app, tmp_path):
    session = SiteSession()
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    session.save()
    return session, tmp_path


def test_not_a_carry_is_one_change_and_undo_puts_it_back(gps_session):
    session, tmp_path = gps_session
    key = _carried_in(session, tmp_path)
    changed = _Count(session.lines_changed)
    session.line_corrections.set_not_a_carry(key, 39, 40, True)
    assert changed.n == 1 and session.dirty
    assert session.line_for_key(key).placement.not_carries == ((39, 40),)
    session.line_corrections.set_not_a_carry(key, 39, 40, True)
    assert changed.n == 1
    session.line_corrections.set_not_a_carry(key, 39, 40, False)
    assert changed.n == 2
    assert session.line_for_key(key).placement.not_carries == ()


def test_not_a_carry_refuses_a_tape_line_an_unknown_key_and_a_non_carry(gps_session):
    session, tmp_path = gps_session
    session.add_grid(Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, CRS, 0.5))
    key = _carried_in(session, tmp_path)
    path = synthetic_dzt(tmp_path / "raw", "FILE__009.DZT", n_traces=N, traces_per_metre=10.0)
    session.add_lines([Line.open(path, GridPlacement("A", "y", 1.0, 0.0, 1, "one"))])
    tape = session.keys()[-1]
    session.save()
    changed = _Count(session.lines_changed)
    with pytest.raises(KeyError):
        session.line_corrections.set_not_a_carry("nope", 39, 40, True)
    with pytest.raises(ValueError, match="FILE__009 is not a GPS line"):
        session.line_corrections.set_not_a_carry(tape, 39, 40, True)
    with pytest.raises(ValueError, match="traces 10\u201320 are not a carry of FILE__003"):
        session.line_corrections.set_not_a_carry(key, 10, 20, True)
    assert changed.n == 0 and not session.dirty
    assert session.line_for_key(key).placement.not_carries == ()
    session.line_corrections.set_not_a_carry(key, 10, 20, False)  # nothing saved: a no-op
    assert changed.n == 0 and not session.dirty


def test_not_a_carry_leaves_trims_and_kept_rows_alone(gps_session):
    session, tmp_path = gps_session
    key = _carried_in(session, tmp_path)
    session.line_corrections.trim(key, Trim(41, 45))
    session.line_corrections.keep(key, Trim(30, 38))
    before = session.line_for_key(key)
    session.line_corrections.set_not_a_carry(key, 39, 40, True)
    session.line_corrections.set_not_a_carry(key, 39, 40, False)
    after = session.line_for_key(key)
    assert after.trims == before.trims and after.kept == before.kept


def test_not_a_carry_with_numpy_ints_stores_plain_ints(gps_session):
    session, tmp_path = gps_session
    key = _carried_in(session, tmp_path)
    session.line_corrections.set_not_a_carry(key, np.int64(39), np.int64(40), True)
    saved = session.line_for_key(key).placement.not_carries
    assert saved == ((39, 40),)
    assert all(type(t) is int for t in saved[0])
    session.line_corrections.set_not_a_carry(key, np.int64(39), np.int64(40), False)
    assert session.line_for_key(key).placement.not_carries == ()


def test_a_trim_inside_a_rejected_window_is_untouched_by_the_edit_and_its_undo(gps_session):
    session, tmp_path = gps_session
    key = _carried_in(session, tmp_path, first=34)
    session.line_corrections.trim(key, Trim(36, 37))
    before = session.line_for_key(key)
    session.line_corrections.set_not_a_carry(key, 34, 40, True)
    rejected = session.line_for_key(key)
    assert rejected.trims == before.trims and rejected.kept == before.kept
    session.line_corrections.set_not_a_carry(key, 34, 40, False)
    after = session.line_for_key(key)
    assert after.trims == before.trims and after.kept == before.kept


def test_a_pick_on_a_gps_line_follows_a_rejected_carry(gps_session):
    from nsgeo_qgis.layers import SiteLayers
    from qgis.core import QgsProject

    session, tmp_path = gps_session
    project = QgsProject.instance()
    project.clear()
    layers = SiteLayers(session, project=project)
    try:
        key = _carried_in(session, tmp_path, first=34)
        session.open_line(key)
        session.picks.add_pick(key, 37, 20.0)

        def where():
            p = next(layers.layers["picks"].getFeatures()).geometry().asPoint()
            return p.x(), p.y()

        before = where()
        session.line_corrections.set_not_a_carry(key, 34, 40, True)
        moved = where()
        line = session.line_for_key(key)
        assert moved == pytest.approx(tuple(line.trace_coords({})[37]), abs=1e-6)
        assert math.hypot(moved[0] - before[0], moved[1] - before[1]) > 0.1
        session.line_corrections.set_not_a_carry(key, 34, 40, False)
        assert where() == pytest.approx(before, abs=1e-6)
    finally:
        layers.detach()
        project.clear()


def _signals(session):
    names = (
        "lines_changed",
        "trims_changed",
        "stack_changed",
        "carries_changed",
        "picks_changed",
        "preview_changed",
    )
    seen = []
    for name in names:
        getattr(session, name).connect(lambda *_a, n=name: seen.append(n))
    return seen


def test_not_a_carry_rejects_and_restores_every_window_of_a_row(gps_session):
    session, tmp_path = gps_session
    key = _carried_in(session, tmp_path, step=1.0)
    (row,) = session.line_for_key(key).carries()
    assert row.windows == ((39, 40), (40, 41))
    seen = _signals(session)
    session.line_corrections.set_not_a_carry(key, row.first, row.last, True)
    assert session.line_for_key(key).placement.not_carries == ((39, 40), (40, 41))
    assert seen[-1] == "carries_changed" and seen.count("lines_changed") == 1
    (rejected,) = session.line_for_key(key).carries()
    assert rejected.rejected
    n = len(seen)
    session.line_corrections.set_not_a_carry(key, row.first, row.last, True)  # again: nothing
    assert len(seen) == n
    session.line_corrections.set_not_a_carry(key, row.first, row.last, False)
    assert session.line_for_key(key).placement.not_carries == ()
    assert seen[n:].count("carries_changed") == 1
    n = len(seen)
    session.line_corrections.set_not_a_carry(
        key, row.first, row.last, False
    )  # nothing saved: silent
    assert len(seen) == n


def test_a_partly_saved_row_reads_carry_and_rejects_fully(gps_session):
    session, tmp_path = gps_session
    key = _carried_in(session, tmp_path, step=1.0)
    line = session.line_for_key(key)
    session._replace_line(
        key,
        dataclasses.replace(
            line, placement=dataclasses.replace(line.placement, not_carries=((40, 41),))
        ),
    )
    (row,) = session.line_for_key(key).carries()
    assert not row.rejected
    session.line_corrections.set_not_a_carry(key, row.first, row.last, True)
    assert set(session.line_for_key(key).placement.not_carries) == {(39, 40), (40, 41)}
    session.line_corrections.set_not_a_carry(key, row.first, row.last, False)
    assert session.line_for_key(key).placement.not_carries == ()


def test_real_carry_is_light_and_undo_puts_it_back(gps_session):
    session, tmp_path = gps_session
    key = _carried_in(session, tmp_path, step=1.0)
    session.save()
    placement = session.line_for_key(key).placement
    seen = _signals(session)
    session.line_corrections.set_real_carry(key, 39, 41, True)
    assert seen == ["carries_changed"] and session.dirty
    line = session.line_for_key(key)
    assert line.placement is placement
    assert line.real_carries == ((39, 40), (40, 41))
    assert line.carries()[0].real
    session.line_corrections.set_real_carry(key, 39, 41, True)
    assert seen == ["carries_changed"]
    session.save()
    reopened = SiteSession()
    reopened.open_site(session._require_path())
    assert reopened.line_for_key(reopened.keys()[-1]).real_carries == ((39, 40), (40, 41))
    session.line_corrections.set_real_carry(key, 39, 41, False)
    assert seen == ["carries_changed", "carries_changed"]
    assert session.line_for_key(key).real_carries == ()
    session.line_corrections.set_real_carry(key, 39, 41, False)
    assert len(seen) == 2


def test_real_carry_normalises_numpy_ints_and_refuses(gps_session):
    session, tmp_path = gps_session
    session.add_grid(Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, CRS, 0.5))
    key = _carried_in(session, tmp_path, step=1.0)
    path = synthetic_dzt(tmp_path / "raw", "FILE__009.DZT", n_traces=N, traces_per_metre=10.0)
    session.add_lines([Line.open(path, GridPlacement("A", "y", 1.0, 0.0, 1, "one"))])
    tape = session.keys()[-1]
    session.line_corrections.set_real_carry(key, np.int64(39), np.int64(41), True)
    saved = session.line_for_key(key).real_carries
    assert saved == ((39, 40), (40, 41))
    assert all(type(v) is int for pair in saved for v in pair)
    json.dumps(saved)
    with pytest.raises(KeyError):
        session.line_corrections.set_real_carry("nope", 39, 41, True)
    with pytest.raises(ValueError, match="FILE__009 is not a GPS line"):
        session.line_corrections.set_real_carry(tape, 39, 41, True)
    with pytest.raises(ValueError, match="traces 10\u201320 are not a carry of FILE__003"):
        session.line_corrections.set_real_carry(key, 10, 20, True)
    assert session.line_for_key(key).real_carries == saved
    session.line_corrections.set_real_carry(key, 10, 20, False)  # nothing saved for it: a no-op
    assert session.line_for_key(key).real_carries == saved
