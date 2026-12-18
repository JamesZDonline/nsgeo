"""Minimum curvature behind a kriging preview, solved near the cut (cut spec §4.7, §5)."""

from __future__ import annotations

import dataclasses
import json
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from nsgeo.slices import (
    SliceWindow,
    finish_section,
    plan_section_curvature,
    section_crops,
    solve_section_level,
    solve_section_level_whole,
    uses_crops,
    window_times_ns,
)
from nsgeo.slices.section import curvature_margin_cells
from nsgeo.velocity import VelocityModel
from nsgeo_qgis import cut_solve as cut_solve_module
from nsgeo_qgis.cut_sections import (
    CUT_REDRAW_MS,
    CUT_SOLVE_REST_MS,
    CUT_THREAD_NAME_PREFIX,
    MODE_LINES,
    CutLevelJob,
)
from nsgeo_qgis.refine import Refiner
from nsgeo_qgis.ui.profile_dock import KRIGING_PREVIEW_STOPPED
from plugin_testing import spin_until
from qgis.PyQt.QtCore import QCoreApplication
from test_plugin_cut_sections import H, shown, site  # noqa: F401 -- fixtures
from test_plugin_profile_cut import profile  # noqa: F401 -- fixture

# Cube cuts: these read the slice cube, not the default lines (#215).
pytestmark = pytest.mark.usefixtures("slice_cuts")

KRIGING_TITLE = "nsgeo Profile · cut: Cut 1 · A · 4.0 m · Kriging preview · minimum curvature"


def _to_min_curvature(dock):
    dock.grid_finish.set_value(
        dataclasses.replace(dock.grid_finish.value(), method="min_curvature")
    )
    dock.refresh_slice()


@pytest.fixture
def ran(monkeypatch):
    """Every job the cut worker runs, on a short rest and with a pause per job."""
    monkeypatch.setattr(cut_solve_module, "CUT_SOLVE_REST_MS", 20)
    log = SimpleNamespace(levels=[], threads=[], running=0, pause=0.0, gate=None)
    real = CutLevelJob.run

    def run(self, should_stop):
        log.running += 1
        try:
            if log.gate is not None:
                log.gate.wait(10)  # a test holding the solve where it is
            log.levels.append(self.level)
            log.threads.append(threading.current_thread().name)
            time.sleep(log.pause)
            return real(self, should_stop)
        finally:
            log.running -= 1

    monkeypatch.setattr(CutLevelJob, "run", run)
    yield log
    if log.gate is not None:
        log.gate.set()  # never leave the worker waiting past the test


@pytest.fixture
def working(profile, ran):  # noqa: F811
    """A profile on grid A in minimum curvature, with the cut opened."""
    pd, dock, session, sections = profile
    _to_min_curvature(dock)
    key = session.add_cut("A", H)
    session.open_line(key)
    return pd, dock, session, sections, key, ran


def _reference(section, rows=None):
    """Each level solved the long way, with the section's own source: on crops up to the
    threshold, on the engine's whole-frame plan above it."""
    source = section.source
    engine = source.engine
    cube = engine.cube()
    frame = cube.frame
    cut_spacing = engine.session.grid(source.grid_id).default_spacing
    levels = range(cube.z.nz) if rows is None else rows
    if not uses_crops(source.settings.max_distance_m, cut_spacing):
        plan, _ = engine.section_fills(source.finish)
        return {
            k: solve_section_level_whole(
                cube.level(k), section.columns, plan, source.settings, frame.cell
            )
            for k in levels
        }
    crops = section_crops(
        section.columns, frame, curvature_margin_cells(source.settings, frame.cell, cut_spacing)
    )
    plans = plan_section_curvature(
        cube.coverage() > 0, crops, frame.cell, source.settings.max_distance_m
    )
    return {
        k: solve_section_level(
            cube.level(k), section.columns, crops, plans, source.settings, frame.cell
        )
        for k in levels
    }


def _held(sections, key):
    """The cached section, read without asking for it (asking arms a solve)."""
    entry = sections._cache.get(key)
    return None if entry is None else entry.section


def _done(sections, key):
    got = _held(sections, key)
    return got is not None and not got.standing_in


def test_the_exact_values():
    assert (CUT_SOLVE_REST_MS, CUT_REDRAW_MS, CUT_THREAD_NAME_PREFIX) == (300, 250, "nsgeo-cut")


def test_the_working_cut_is_solved_after_a_rest_and_replaces_kriging(working):
    pd, dock, session, sections, key, ran = working
    first = sections.section(key, build_cube=True)
    nz = first.z.nz
    assert first.standing_in and first.solved == (0, nz)
    assert pd.windowTitle() == f"{KRIGING_TITLE} 0 of {nz} depths"
    assert spin_until(lambda: _done(sections, key))
    final = sections.section(key, build_cube=True)
    assert final.method == "min_curvature" and final.standing_in is False
    assert final.solved == (nz, nz)
    assert pd.windowTitle() == "nsgeo Profile · cut: Cut 1 · A · 4.0 m · Minimum curvature"
    want = _reference(final)
    for k in range(nz):
        np.testing.assert_array_equal(final.values[k], want[k])
    doc = json.loads(final.provenance_json)
    assert "standing_in_for" not in doc and doc["finish"]["method"] == "min_curvature"
    assert sorted(ran.levels) == list(range(nz))  # each depth once


def _first_level_for(working, window):
    pd, dock, session, sections, key, ran = working
    z = sections.section(key, build_cube=True).z
    dock.window_changed.emit(*window_times_ns(z, window(z)))
    assert spin_until(lambda: len(ran.levels) >= 6)
    return ran.levels


def test_depths_near_the_slice_band_are_solved_first(working):
    levels = _first_level_for(working, lambda z: SliceWindow(18, 23))
    assert levels[0] == 20  # the centre of a five-level band, not one shallow
    assert set(levels[:3]) == {20, 19, 21}


@pytest.mark.parametrize("k", [91, 182, 329])
def test_a_one_level_band_starts_on_its_own_level_where_floor_would_slip(working, monkeypatch, k):
    pd, dock, session, sections, key, ran = working
    z = sections.section(key, build_cube=True).z
    # A fine axis, where `floor((t - t0) / dz)` of a float time lands a level low.
    fine = dataclasses.replace(z, t0_ns=1.0, dz_ns=0.1, nz=400)
    lo, hi = window_times_ns(fine, SliceWindow(k, k + 1))
    sections._band = (lo, hi)
    assert sections._centre_level(fine) == k


def test_a_hover_preview_starts_no_solve(profile, ran):  # noqa: F811
    pd, dock, session, sections = profile
    _to_min_curvature(dock)
    key = session.add_cut("A", H)
    dock.engine.cube()
    session.set_preview(key, 3)
    assert pd.windowTitle() == (
        "nsgeo Profile · PREVIEW: cut: Cut 1 · A · 4.0 m · "
        "Kriging preview (minimum curvature when opened)"
    )
    QCoreApplication.processEvents()
    time.sleep(0.15)
    QCoreApplication.processEvents()
    assert ran.levels == [] and not sections._refiner.busy


def test_a_settings_change_discards_the_solve(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.02
    nz = sections.section(key, build_cube=True).z.nz
    assert spin_until(lambda: len(ran.levels) >= 4)
    old = sections.section(key, build_cube=True)
    base = dock.grid_finish.value()
    dock.grid_finish.set_value(dataclasses.replace(base, max_distance_spacings=2.0))
    dock.refresh_slice()
    ran.pause = 0.0
    assert spin_until(lambda: ran.running == 0)
    new = sections.section(key, build_cube=True)
    assert new is not old and new.standing_in and new.solved[0] <= 1
    started = len(ran.levels)
    # The new solve starts after the rest, and every row it lands is the new settings'.
    assert spin_until(lambda: _done(sections, key))
    assert len(ran.levels) > started
    final = sections.section(key, build_cube=True)
    assert final.source.settings.max_distance_m == pytest.approx(2.0 * 0.5)
    want = _reference(final)
    for k in range(nz):
        np.testing.assert_array_equal(final.values[k], want[k])


def test_a_pick_while_kriging_stands_in_records_kriging(site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cut_solve_module, "CUT_SOLVE_REST_MS", 60_000)  # never within the test
    plugin = site
    _to_min_curvature(plugin.slices_dock)
    key = plugin.session.add_cut("A", H)
    plugin.session.open_line(key)
    assert plugin.cut_sections.section(key, build_cube=True).standing_in
    plugin.profile_picks.on_pick_requested(key, 5, 12.5)
    row = list(plugin.layers.layers["picks"].getFeatures())[-1]
    doc = json.loads(row["stack_json"])
    assert doc["finish"]["method"] == "kriging" and doc["standing_in_for"] == "min_curvature"


def test_a_pick_mid_solve_records_what_its_own_depth_shows(site, ran):  # noqa: F811
    """A depth already solved is minimum curvature, one still owed is kriging (#171 §3)."""
    plugin = site
    ran.pause = 0.05
    _to_min_curvature(plugin.slices_dock)
    key = plugin.session.add_cut("A", H)
    plugin.session.open_line(key)
    sections = plugin.cut_sections
    assert spin_until(lambda: len(sections._cache[key].levels) >= 3)
    entry = sections._cache[key]
    z = entry.section.z
    solved = min(entry.levels)
    # The one farthest from the band's centre is solved last.
    centre = sections._centre_level(z)
    owed = max((k for k in range(z.nz) if k not in entry.levels), key=lambda k: abs(k - centre))
    plugin.profile_picks.on_pick_requested(key, 5, z.t0_ns + solved * z.dz_ns)
    plugin.profile_picks.on_pick_requested(key, 5, z.t0_ns + owed * z.dz_ns)
    assert owed not in entry.levels and _held(sections, key).standing_in  # still mid-solve
    rows = list(plugin.layers.layers["picks"].getFeatures())[-2:]
    on_solved, on_owed = (json.loads(row["stack_json"]) for row in rows)
    assert on_solved["finish"]["method"] == "min_curvature"
    assert "standing_in_for" not in on_solved
    assert on_owed["finish"]["method"] == "kriging"
    assert on_owed["standing_in_for"] == "min_curvature"


def test_a_mid_solve_pick_takes_the_row_the_profile_draws_under_the_click(site, ran):  # noqa: F811
    """Row k spans t0 + k*dz to t0 + (k + 1)*dz on the profile (`sample_index_at` floors),
    so a click in its lower half is still row k, at either edge of the solved band."""
    plugin = site
    ran.pause = 0.05
    _to_min_curvature(plugin.slices_dock)
    key = plugin.session.add_cut("A", H)
    plugin.session.open_line(key)
    sections = plugin.cut_sections
    assert spin_until(lambda: len(sections._cache[key].levels) >= 3)
    ran.gate = threading.Event()  # the band stays where it is while the picks are made
    entry = sections._cache[key]
    z = entry.section.z
    levels = entry.levels
    edge_solved = max(levels)  # solved, the row below it not yet
    edge_owed = min(levels) - 1  # not solved, the row below it solved
    assert edge_solved + 1 not in levels and edge_owed not in levels and edge_owed >= 0
    plugin.profile_picks.on_pick_requested(key, 5, z.t0_ns + (edge_solved + 0.6) * z.dz_ns)
    plugin.profile_picks.on_pick_requested(key, 5, z.t0_ns + (edge_owed + 0.6) * z.dz_ns)
    on_solved, on_owed = (
        json.loads(row["stack_json"])
        for row in list(plugin.layers.layers["picks"].getFeatures())[-2:]
    )
    assert on_solved["finish"]["method"] == "min_curvature"
    assert on_owed["finish"]["method"] == "kriging"


def test_the_slices_own_refine_lands_while_a_cut_is_solving(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.05
    assert spin_until(lambda: len(ran.levels) >= 1)

    class Quick:
        def run(self, should_stop):
            pass

    landed: list = []
    dock.refiner.start([Quick()], landed.append, lambda m: None)
    assert spin_until(lambda: bool(landed), 5_000)
    assert sections._refiner.busy  # the cut's list is still going
    assert not _done(sections, key)


def test_the_cut_worker_thread_is_named_nsgeo_cut(working):
    pd, dock, session, sections, key, ran = working
    assert spin_until(lambda: len(ran.threads) >= 2)
    assert all(name.startswith("nsgeo-cut") for name in ran.threads)
    assert isinstance(sections._refiner, Refiner)


def test_deleting_the_working_cut_mid_solve_stops_the_worker(working, message_log, monkeypatch):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.03
    assert spin_until(lambda: len(ran.levels) >= 3)
    session.remove_cut(key)
    # The next cut must not arm a solve of its own while this is checked.
    monkeypatch.setattr(cut_solve_module, "CUT_SOLVE_REST_MS", 600_000)
    assert spin_until(lambda: ran.running == 0)
    count = len(ran.levels)
    other = session.add_cut("A", [(1.0, 2.0), (5.0, 2.0)])
    session.open_line(other)
    got = sections.section(other, build_cube=True)
    engine = got.source.engine
    kriging = finish_section(
        engine.cube(), engine.section_fills(got.source.finish)[1], got.columns, got.source.settings
    )
    np.testing.assert_array_equal(got.values, kriging)  # nothing of the deleted cut landed on it
    QCoreApplication.processEvents()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert len(ran.levels) == count and not sections._refiner.busy
    np.testing.assert_array_equal(_held(sections, other).values, kriging)
    assert key not in sections._cache
    assert not [m for m in message_log if "failed" in m or "could not" in m]


def test_closing_the_site_mid_solve_stops_the_worker(working, message_log):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.03
    assert spin_until(lambda: len(ran.levels) >= 3)
    session.close_site()
    assert spin_until(lambda: ran.running == 0)
    count = len(ran.levels)
    QCoreApplication.processEvents()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert len(ran.levels) == count and not sections._refiner.busy
    assert sections._cache == {}
    assert not [m for m in message_log if "failed" in m or "could not" in m]


def test_opening_another_item_cancels_the_solve(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.03
    assert spin_until(lambda: len(ran.levels) >= 3)
    line = session.keys()[0]
    session.set_profiles(line, session.line_for_key(line).load())
    session.open_line(line)
    assert spin_until(lambda: ran.running == 0)
    count = len(ran.levels)
    QCoreApplication.processEvents()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert len(ran.levels) == count and not sections._refiner.busy
    left = _held(sections, key)
    assert left.standing_in and left.solved[0] < left.solved[1]
    # Opened again, it solves the depths still owed and finishes.
    ran.pause = 0.0
    session.open_line(key)
    assert spin_until(lambda: _done(sections, key))


def test_the_panel_dropping_the_cuts_engine_stops_the_solve(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.03
    assert spin_until(lambda: len(ran.levels) >= 3)
    dock.grid_combo.setCurrentText("B")  # the cut's grid is no longer shown
    dock.engine.wait_for_preparation(20_000)
    dock.flush_debounce()
    assert spin_until(lambda: ran.running == 0)
    count = len(ran.levels)
    QCoreApplication.processEvents()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert len(ran.levels) == count and not sections._refiner.busy
    assert sections._working is None


def test_a_palette_change_after_the_solve_keeps_it(working):
    pd, dock, session, sections, key, ran = working
    assert spin_until(lambda: _done(sections, key))
    jobs = len(ran.levels)
    before = _held(sections, key)
    changed = []
    sections.section_changed.connect(changed.append)
    dock.palette_combo.setCurrentIndex(1 - dock.palette_combo.currentIndex())
    dock.refresh_slice()
    QCoreApplication.processEvents()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    after = _held(sections, key)
    assert after is not before and not after.standing_in and after.method == "min_curvature"
    assert after.values is before.values
    assert after.source.palette == dock.palette_combo.currentText()
    assert changed.count(key) >= 1  # redrawn in the new colours
    assert len(ran.levels) == jobs  # and nothing solved again
    assert pd.windowTitle().endswith("Minimum curvature")


@pytest.mark.parametrize("resident", [True, False])
def test_a_grid_velocity_change_keeps_a_finished_solve(working, resident):
    """A velocity edit moves only the depth labels and the provenance, never the rows: the
    solved section stays and is relabelled, and nothing is solved again (#171 §1)."""
    pd, dock, session, sections, key, ran = working
    dock.engine.set_always_resident(resident)
    assert spin_until(lambda: _done(sections, key))
    jobs = len(ran.levels)
    before = _held(sections, key)
    changed = []
    sections.section_changed.connect(changed.append)
    session.apply_grid_velocity("A", VelocityModel.constant(0.09), None)
    QCoreApplication.processEvents()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    after = sections.section(key, build_cube=True)
    assert after.values is before.values and not after.standing_in
    assert after.method == "min_curvature"
    doc = json.loads(after.provenance_json)
    assert doc["cube"]["velocity"] == VelocityModel.constant(0.09).to_dict()
    assert doc["finish"]["method"] == "min_curvature"
    assert changed.count(key) >= 1  # the profile is told to redraw the new labels
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert len(ran.levels) == jobs  # nothing solved again
    assert pd.windowTitle().endswith("Minimum curvature")


def test_a_grid_velocity_change_mid_solve_keeps_solving(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.02
    assert spin_until(lambda: len(ran.levels) >= 3)
    session.apply_grid_velocity("A", VelocityModel.constant(0.09), None)
    ran.pause = 0.0
    assert spin_until(lambda: _done(sections, key))
    assert sorted(ran.levels) == list(range(len(ran.levels)))  # no depth solved twice
    doc = json.loads(_held(sections, key).provenance_json)
    assert doc["cube"]["velocity"] == VelocityModel.constant(0.09).to_dict()


def test_a_rename_mid_solve_keeps_solving_and_shows_the_new_name(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.02
    assert spin_until(lambda: len(ran.levels) >= 3)
    session.rename_cut(key, "Ridge")
    ran.pause = 0.0
    assert pd.windowTitle().startswith("nsgeo Profile · cut: Ridge · A")
    assert spin_until(lambda: _done(sections, key))
    assert sorted(ran.levels) == list(range(len(ran.levels)))  # no depth solved twice
    assert json.loads(_held(sections, key).provenance_json)["cut_name"] == "Ridge"
    assert pd.windowTitle() == "nsgeo Profile · cut: Ridge · A · 4.0 m · Minimum curvature"


def test_a_mid_solve_title_counts_the_depths_solved(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.01
    nz = sections.section(key, build_cube=True).z.nz
    marker = "Kriging preview · minimum curvature "

    def counted():
        if marker not in pd.windowTitle():
            return False
        return int(pd.windowTitle().split(marker)[1].split(" ")[0]) > 0

    assert spin_until(counted)
    # Held where it is, so the solve cannot finish between the spin and the read below
    # (#171 §7). At most the one job already past the gate still lands.
    ran.gate = threading.Event()
    try:
        done, total = _held(sections, key).solved
        assert 0 < done < total == nz
        assert f"{marker}" in pd.windowTitle() and f" of {nz} depths" in pd.windowTitle()
    finally:
        ran.gate.set()


def test_a_landing_solve_redraws_at_most_every_cut_redraw_ms(working):
    """Rows land far faster than the profile is told: at most one `section_changed` per
    `CUT_REDRAW_MS` while solving, then the one the finish sends (#171 §7)."""
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.005
    stamps = []
    sections.section_changed.connect(
        lambda k: stamps.append((time.monotonic(), _held(sections, k).standing_in))
    )
    started = time.monotonic()
    assert spin_until(lambda: _done(sections, key), timeout_ms=60_000)
    elapsed = time.monotonic() - started
    mid = [t for t, standing_in in stamps if standing_in]
    assert stamps[-1][1] is False  # the finish
    assert len(ran.levels) > len(mid) + 1  # fewer redraws than rows landed
    assert len(mid) <= elapsed / (CUT_REDRAW_MS / 1000.0) + 1
    gaps = np.diff(mid)
    assert (gaps >= 0.9 * CUT_REDRAW_MS / 1000.0).all(), gaps


def test_a_redraw_during_the_solve_keeps_the_zoom_the_cursor_and_the_selection(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.01
    view = pd.view

    def window():
        t = view.transform
        return (t.trace_lo, t.trace_hi, t.time_lo, t.time_hi)

    whole = window()
    view.zoom_at(2.0, 20.0, 20.0)
    view.set_cursor(7)
    view.set_selection(3, 9)
    zoomed = window()
    assert zoomed != whole  # the zoom took
    before = _held(sections, key).solved[0]
    redraws = []
    sections.section_changed.connect(redraws.append)
    assert spin_until(lambda: len(redraws) >= 2 and _held(sections, key).solved[0] > before + 2)
    assert window() == zoomed
    assert view._cursor == 7 and view._selection == (3, 9)


def test_a_cancelled_solve_leaves_the_true_count_for_the_reopened_cut(working):
    pd, dock, session, sections, key, ran = working
    # A resident engine keeps its cube when a line is opened, so the solved depths stay.
    dock.engine.set_always_resident(True)
    ran.pause = 0.01
    assert spin_until(lambda: len(_entry(sections, key).levels) >= 3)
    line = session.keys()[0]
    session.set_profiles(line, session.line_for_key(line).load())
    session.open_line(line)
    assert spin_until(lambda: ran.running == 0)
    got = _held(sections, key)
    assert got.solved[0] == len(_entry(sections, key).levels) >= 3
    session.open_line(key)
    assert pd.windowTitle().endswith(f"minimum curvature {got.solved[0]} of {got.solved[1]} depths")


def _fail_after(ran, monkeypatch, landed):
    """The solve's job after `landed` landed depths raises, once."""
    real = CutLevelJob.run  # the `ran` fixture's wrapper
    state = {"failed": False}

    def run(self, should_stop):
        if not state["failed"] and len(ran.levels) >= landed:
            state["failed"] = True
            raise RuntimeError("a depth would not solve")
        return real(self, should_stop)

    monkeypatch.setattr(CutLevelJob, "run", run)
    return state


def _failed_midway(working, monkeypatch):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.01
    state = _fail_after(ran, monkeypatch, 5)
    assert spin_until(lambda: state["failed"] and ran.running == 0)
    assert spin_until(lambda: sections._working is None)
    landed = len(_entry(sections, key).levels)
    nz = _held(sections, key).z.nz
    assert 0 < landed < nz
    return landed, nz


def test_a_failed_solve_shows_the_true_count_and_that_it_stopped(working, monkeypatch, message_log):
    """#171 §5, `_cancel`: a failure mid-solve tells the profile, whose title then counts
    the depths that really landed and says the solve stopped, since nothing retries it
    until the cut is reopened. Before, it kept the last throttled count."""
    pd, _, _, _, _, _ = working
    landed, nz = _failed_midway(working, monkeypatch)
    assert [m for m in message_log if "minimum curvature failed" in m]
    assert pd.windowTitle().endswith(KRIGING_PREVIEW_STOPPED.format(done=landed, total=nz)), (
        pd.windowTitle()
    )


def test_a_failed_solve_is_not_retried_by_a_redraw(working, monkeypatch):
    """The redraw that tells the profile, and any later one (a slider tick, a palette
    change), does not arm the failed solve again: before, every redraw of the cut
    restarted it, a retry loop when the failure is lasting (#171 §5)."""
    _, _, _, sections, key, ran = working
    landed, _ = _failed_midway(working, monkeypatch)
    for _ in range(3):
        sections.section(key, build_cube=True)
        QCoreApplication.processEvents()
        time.sleep(3 * cut_solve_module.CUT_SOLVE_REST_MS / 1000.0)
        QCoreApplication.processEvents()
    assert sections._working is None, "a redraw re-armed the failed solve"
    assert len(ran.levels) == landed


def test_a_failed_solve_is_tried_again_when_the_cut_is_reopened(working, monkeypatch):
    pd, dock, session, sections, key, ran = working
    dock.engine.set_always_resident(True)  # opening a line keeps the cube and the rows
    ran.pause = 0.005
    state = _fail_after(ran, monkeypatch, 3)
    assert spin_until(lambda: state["failed"] and sections._working is None)
    line = session.keys()[0]
    session.set_profiles(line, session.line_for_key(line).load())
    session.open_line(line)
    session.open_line(key)
    assert spin_until(lambda: sections._working == key)
    assert "stopped" not in pd.windowTitle(), "a retried solve still says it stopped"
    assert spin_until(lambda: _done(sections, key), timeout_ms=60_000)


def test_a_failed_solve_is_tried_again_when_its_inputs_change(working, monkeypatch):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.005
    state = _fail_after(ran, monkeypatch, 3)
    assert spin_until(lambda: state["failed"] and sections._working is None)
    dock.grid_finish.set_value(dataclasses.replace(dock.grid_finish.value(), smooth_x_m=0.5))
    dock.refresh_slice()
    assert spin_until(lambda: _done(sections, key), timeout_ms=60_000)


def test_a_failed_stamp_left_and_come_back_to_is_solved(working, monkeypatch):
    """A failure blocks only its own section until something changes: a solve armed for
    another section forgets it, so going back to the failed inputs solves again."""
    pd, dock, session, sections, key, ran = working
    dock.engine.set_always_resident(True)
    ran.pause = 0.005
    state = _fail_after(ran, monkeypatch, 3)
    assert spin_until(lambda: state["failed"] and sections._working is None)
    finish = dock.grid_finish.value()
    dock.grid_finish.set_value(dataclasses.replace(finish, smooth_x_m=0.5))
    dock.refresh_slice()
    assert spin_until(lambda: sections._working == key)
    dock.grid_finish.set_value(finish)
    dock.refresh_slice()
    assert spin_until(lambda: _done(sections, key), timeout_ms=60_000)


def test_cancelling_another_cuts_solve_tells_nobody(working):
    """Only the cut still on screen is told: a solve stopped because another item opened
    sends no `section_changed` for the cut left behind."""
    pd, dock, session, sections, key, ran = working
    dock.engine.set_always_resident(True)
    ran.pause = 0.01
    assert spin_until(lambda: len(_entry(sections, key).levels) >= 3)
    told = []
    sections.section_changed.connect(told.append)
    line = session.keys()[0]
    session.set_profiles(line, session.line_for_key(line).load())
    session.open_line(line)
    assert spin_until(lambda: ran.running == 0)
    QCoreApplication.processEvents()
    assert key not in told


def _entry(sections, key):
    return sections._cache[key]


def _spy_paths(monkeypatch):
    """Which solver each depth went through."""
    calls = SimpleNamespace(crops=0, whole=0)
    crops, whole = (
        cut_solve_module.solve_section_level,
        cut_solve_module.solve_section_level_whole,
    )

    def on_crops(*a, **k):
        calls.crops += 1
        return crops(*a, **k)

    def on_whole(*a, **k):
        calls.whole += 1
        return whole(*a, **k)

    monkeypatch.setattr(cut_solve_module, "solve_section_level", on_crops)
    monkeypatch.setattr(cut_solve_module, "solve_section_level_whole", on_whole)
    return calls


def test_up_to_the_threshold_each_depth_solves_on_crops(working, monkeypatch):
    pd, dock, session, sections, key, ran = working
    calls = _spy_paths(monkeypatch)
    base = dock.grid_finish.value()
    dock.grid_finish.set_value(dataclasses.replace(base, max_distance_spacings=0.5))
    dock.refresh_slice()
    nz = sections.section(key, build_cube=True).z.nz
    assert spin_until(lambda: _done(sections, key))
    assert (calls.crops, calls.whole) == (nz, 0)


@pytest.mark.parametrize("spacings", [0.75, 1.0, 1.5, 2.0])
def test_above_the_threshold_each_depth_solves_the_engines_whole_frame_plan(
    working, monkeypatch, spacings
):
    pd, dock, session, sections, key, ran = working
    calls = _spy_paths(monkeypatch)
    base = dock.grid_finish.value()
    dock.grid_finish.set_value(dataclasses.replace(base, max_distance_spacings=spacings))
    dock.refresh_slice()
    first = sections.section(key, build_cube=True)
    nz = first.z.nz
    assert spin_until(lambda: _done(sections, key))
    assert (calls.crops, calls.whole) == (0, nz)
    final = sections.section(key, build_cube=True)
    assert final.source.settings.max_distance_m == pytest.approx(spacings * 0.5)
    engine = final.source.engine
    plan, _ = engine.section_fills(final.source.finish)
    want = _reference(final)
    for k in range(nz):
        np.testing.assert_array_equal(final.values[k], want[k])
    # The plan the jobs shared is the one the engine still holds, and nothing was written to it.
    assert engine.holds(plan)


def test_a_rested_window_change_recentres_the_solve_on_the_new_band(working):
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.03
    z = sections.section(key, build_cube=True).z
    assert spin_until(lambda: len(ran.levels) >= 4)
    assert ran.levels[0] < 10  # the panel's band sits shallow, so it started there
    far = z.nz - 9
    dock.window_changed.emit(*window_times_ns(z, SliceWindow(far - 2, far + 3)))
    mark = len(ran.levels)
    # The band rests for the (patched) rest, then the solve starts again from the depths it has
    # not done, centre first: so the next depth taken is the nearest unsolved one to `far`.
    assert spin_until(lambda: any(abs(k - far) <= 1 for k in ran.levels[mark:]))
    assert abs(sections._centre_level(z) - far) <= 1
    hit = next(i for i, k in enumerate(ran.levels[mark:]) if abs(k - far) <= 1)
    assert hit <= 4  # a job or two already in flight at the change, never a walk there
    ran.pause = 0.0
    assert spin_until(lambda: _done(sections, key))
    final = sections.section(key, build_cube=True)
    want = _reference(final)
    for k in range(z.nz):
        np.testing.assert_array_equal(final.values[k], want[k])


def test_a_window_change_that_keeps_the_centre_does_not_restart_the_solve(working):
    """`window_changed` fires on every slice refresh (a palette change among them), so a
    running solve is reordered only when the band's centre depth has moved (M15 B3)."""
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.03
    z = sections.section(key, build_cube=True).z
    assert spin_until(lambda: len(ran.levels) >= 4)
    starts = []
    real = sections._refiner.start

    def counting(*a, **k):
        starts.append(len(ran.levels))
        return real(*a, **k)

    sections._refiner.start = counting
    band = sections._band
    announced = []
    dock.window_changed.connect(lambda lo, hi: announced.append((lo, hi)))
    names = [dock.palette_combo.itemText(i) for i in range(dock.palette_combo.count())]
    dock.palette_combo.setCurrentText(
        next(n for n in names if n != dock.palette_combo.currentText())
    )
    assert announced and set(announced) == {band}  # it announced the very same band
    # The same band again, from a redraw and from a re-announce.
    dock.window_changed.emit(*band)
    dock.reannounce_window()
    assert spin_until(lambda: len(ran.levels) >= 8)
    assert starts == [], "an unchanged centre restarted the solve"
    # A band whose centre has moved still does.
    far = z.nz - 9
    dock.window_changed.emit(*window_times_ns(z, SliceWindow(far - 2, far + 3)))
    assert spin_until(lambda: bool(starts))
    ran.pause = 0.0
    assert spin_until(lambda: _done(sections, key))


def test_choosing_lines_mid_solve_stops_the_solve(working):
    """Lines mode needs no solve: switching to it stops the one under way (#215)."""
    pd, dock, session, sections, key, ran = working
    ran.pause = 0.03
    assert spin_until(lambda: len(ran.levels) >= 3)
    pd.cut_mode_combo.setCurrentIndex(pd.cut_mode_combo.findData(MODE_LINES))
    assert sections.mode == MODE_LINES
    assert spin_until(lambda: ran.running == 0)
    count = len(ran.levels)
    QCoreApplication.processEvents()
    time.sleep(0.1)
    QCoreApplication.processEvents()
    assert len(ran.levels) == count and sections._working is None
    sections.section(key, build_cube=True)  # H runs past the lines' ends: a message
    assert sections._working is None and not sections._refiner.busy
