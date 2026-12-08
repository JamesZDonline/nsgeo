"""`CutSections` in lines mode: a cut read from the lines it crosses (#215)."""

from __future__ import annotations

import json

import numpy as np
import pytest
from nsgeo.model import line_record
from nsgeo.processing import StepStack
from nsgeo.slices import (
    lines_section,
    resample_onto,
    section_columns,
    shared_gain,
    without_display_steps,
)
from nsgeo_qgis import cut_lines as cut_lines_module
from nsgeo_qgis.cut_sections import (
    LINES_FAILED_TEXT,
    MODE_LINES,
    MODE_SLICE,
    NO_CROSSING_TEXT,
    NO_LINES_TEXT,
    CutSection,
    CutSections,
)
from nsgeo_qgis.line_edit import LineEdit
from test_plugin_cut_sections import _shown_with
from test_plugin_session import Spy

AGC_PRESET = [
    {"step": "dewow", "params": {}, "enabled": True},
    {"step": "gain_agc", "params": {"window_ns": 5.0}, "enabled": True},
]
ACROSS = [(0.5, 0.5), (4.5, 0.5)]  # along x, crossing the lines (y 0 to 1 m) at x = 1, 2, 3


@pytest.fixture
def shown(qgis_app, tmp_path):
    """Grids A and B, A prepared in the Slices panel at cell 0.25 (lines at x = 1, 2, 3)."""
    yield from _shown_with(tmp_path, [{"step": "dewow", "params": {}, "enabled": True}], MODE_LINES)


@pytest.fixture
def shown_agc(qgis_app, tmp_path):
    """The same, with a preset that ends in AGC."""
    yield from _shown_with(tmp_path, AGC_PRESET, MODE_LINES)


def _expected(session, engine, cut, steps):
    """The core's section on the engine's prepared lines, processed with `steps`."""
    frame, z = engine.frame, engine.z
    tracks, indices, resampled = [], [], []
    for prepared in engine.prepared_lines():
        stack = StepStack.from_dicts([dict(s) for s in steps])
        stack.source = line_record(session.line_for_key(prepared.key))
        result = stack.result()
        resampled.append(resample_onto(result.data, result.t0_ns, result.dt_ns, z))
        tracks.append(frame.to_local(prepared.coords))
        indices.append(prepared.trace_index)
    path = np.asarray(cut.vertices, dtype=float)
    columns = section_columns(frame, path)
    spacing = session.grid(cut.grid_id).default_spacing
    gain = shared_gain(resampled, z.dz_ns)
    return lines_section(path, columns.distance_m, tracks, indices, resampled, gain, spacing)


def test_lines_is_the_default_mode_and_builds_no_cube(shown):
    dock, session, sections = shown
    default = CutSections(session, dock)
    try:
        assert default.mode == MODE_LINES
    finally:
        default.dispose()
    engine = dock.engine
    engine.drop_cube()
    key = session.add_cut("A", ACROSS)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection)
    assert got.mode == MODE_LINES and got.method == MODE_LINES
    assert got.standing_in is False and got.solved == (got.z.nz, got.z.nz)
    assert got.crossed == 3
    assert got.source.unipolar is False
    assert not engine.has_cube


def test_a_lines_section_matches_the_core_on_the_prepared_lines(shown):
    dock, session, sections = shown
    key = session.add_cut("A", ACROSS)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection)
    cut = session.cut_for_key(key)
    want = _expected(session, dock.engine, cut, dock.engine.prepared_steps)
    np.testing.assert_allclose(got.values, want.values, rtol=1e-5, atol=1e-6, equal_nan=True)
    assert got.z == dock.engine.z
    # The drawn columns are cube mode's own: half a cell apart along the cut.
    np.testing.assert_array_equal(
        got.columns.distance_m,
        section_columns(dock.engine.frame, np.asarray(ACROSS, dtype=float)).distance_m,
    )


def test_display_steps_and_the_transform_are_left_out(shown_agc):
    dock, session, sections = shown_agc
    assert dock.engine.output_unipolar  # the panel squares the amplitude
    key = session.add_cut("A", ACROSS)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection)
    finite = got.values[np.isfinite(got.values)]
    assert (finite < 0).any() and (finite > 0).any()  # signed
    kept, left_out = without_display_steps(dock.engine.prepared_steps)
    assert [s["step"] for s in kept] == ["dewow"] and left_out == ["gain_agc"]
    want = _expected(session, dock.engine, session.cut_for_key(key), kept)
    np.testing.assert_allclose(got.values, want.values, rtol=1e-5, atol=1e-6, equal_nan=True)


def test_lines_provenance_names_the_steps_left_out_and_the_gain(shown_agc):
    dock, session, sections = shown_agc
    key = session.add_cut("A", ACROSS)
    cut = session.cut_for_key(key)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection)
    doc = json.loads(got.provenance_json)
    assert doc["kind"] == "cut" and doc["mode"] == "lines"
    assert doc["cut_id"] == cut.id and doc["grid_id"] == "A" and doc["scope"] == "This grid"
    lines = doc["lines"]
    assert lines["preset"] == dock.engine.choice.preset
    assert [s["step"] for s in lines["steps"]] == ["dewow"]
    assert lines["left_out"] == ["Automatic gain control"]
    assert len(lines["crossed"]) == 3
    assert lines["window_m"] == 0.05
    assert lines["gain"] == {
        "kind": "shared_rms",
        "over": "slice source",
        "lines": len(dock.engine.prepared_lines()),
        "smooth_ns": 4.0,
    }
    assert doc["time_base"] == "radar"
    assert doc["resolution"] == {"cell": dock.engine.frame.cell, "dz_ns": dock.engine.z.dz_ns}


def test_a_cut_across_no_line_says_so(shown):
    _, session, sections = shown
    key = session.add_cut("A", [(1.5, 0.5), (1.5, 5.0)])  # between two lines, along them
    assert sections.section(key, build_cube=True) == NO_CROSSING_TEXT.format(name="Cut 1", grid="A")


def test_a_cut_over_one_line_draws_that_column(shown):
    _, session, sections = shown
    key = session.add_cut("A", [(0.5, 0.5), (1.5, 0.5)])
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection) and got.crossed == 1
    drawn = np.isfinite(got.values).any(axis=0)
    distances = got.columns.distance_m[drawn]
    assert distances.min() >= 0.25 - 1e-9 and distances.max() <= 0.75 + 1e-9


def test_a_preview_never_reads_lines_and_is_announced_once_they_are_held(shown, monkeypatch):
    dock, session, sections = shown
    key = session.add_cut("A", ACROSS)
    reads = []
    real = cut_lines_module.LinesHolding._read
    monkeypatch.setattr(
        cut_lines_module.LinesHolding,
        "_read",
        lambda self, engine: reads.append(1) or real(self, engine),
    )
    changed = Spy(sections.section_changed)
    assert sections.section(key, build_cube=False) == NO_LINES_TEXT.format(name="Cut 1", grid="A")
    assert reads == []
    dock.refresh_slice()
    assert changed.calls == []  # nothing held yet: nothing to say
    other = session.add_cut("A", [(0.5, 0.25), (4.5, 0.25)])
    changed.calls.clear()
    assert isinstance(sections.section(other, build_cube=True), CutSection)
    assert reads == [1]
    dock.refresh_slice()
    assert (key,) in changed.calls
    assert isinstance(sections.section(key, build_cube=False), CutSection)
    assert reads == [1]  # held: a preview is cut from them, nothing read again


def test_a_moved_line_is_crossed_where_it_is_placed(shown):
    dock, session, sections = shown
    key = session.add_cut("A", ACROSS)
    first = sections.section(key, build_cube=True)
    assert isinstance(first, CutSection)
    lines = session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
    moved = next(k for k in lines if session.line_for_key(k).placement.offset == 1.0)
    session.edit_lines([LineEdit(moved, session.line_for_key(moved).placement, offset=1.75)])
    assert dock.engine.wait_for_preparation(20_000)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection) and got.crossed == 3
    doc = json.loads(got.provenance_json)
    assert moved in doc["lines"]["crossed"]
    # The first line was at x = 1 (0.5 m along the cut) and is now at x = 1.75 (1.25 m).
    drawn_first = got.columns.distance_m[np.isfinite(got.values).any(axis=0)].min()
    assert drawn_first == pytest.approx(1.25 - 0.25, abs=0.13)


def test_a_pick_keeps_its_time_across_modes(shown):
    """Both modes read the same clock, so a pick's time base matches either section."""
    _, session, sections = shown
    key = session.add_cut("A", ACROSS)
    lines = sections.section(key, build_cube=True)
    assert isinstance(lines, CutSection)
    sections.set_mode(MODE_SLICE)
    cube = sections.section(key, build_cube=True)
    assert isinstance(cube, CutSection) and cube.mode == MODE_SLICE
    assert json.loads(cube.provenance_json)["mode"] == "slice"
    assert (
        json.loads(lines.provenance_json)["time_base"]
        == json.loads(cube.provenance_json)["time_base"]
    )
    assert lines.z == cube.z
    np.testing.assert_array_equal(lines.columns.distance_m, cube.columns.distance_m)


def test_set_mode_redraws_open_cuts_and_lets_go_of_their_cubes(shown):
    dock, session, sections = shown
    sections.set_mode(MODE_SLICE)
    key = session.add_cut("A", ACROSS)
    assert isinstance(sections.section(key, build_cube=True), CutSection)
    changed = Spy(sections.section_changed)
    sections.set_mode(MODE_LINES)
    assert changed.calls == [(key,)]
    assert sections._cache == {} and sections._streamed == {}
    sections.set_mode(MODE_LINES)  # no change: nothing said
    assert changed.calls == [(key,)]
    with pytest.raises(ValueError):
        sections.set_mode("wiggle")


def test_interpolation_changes_do_not_redraw_a_lines_cut(shown):
    import dataclasses

    dock, session, sections = shown
    key = session.add_cut("A", ACROSS)
    first = sections.section(key, build_cube=True)
    changed = Spy(sections.section_changed)
    finish = dock.grid_finish.value()
    dock.grid_finish.set_value(dataclasses.replace(finish, method="idw"))
    dock.refresh_slice()
    assert changed.calls == []
    assert sections.section(key, build_cube=True) is first


def test_held_lines_go_with_the_site_and_their_source(shown):
    dock, session, sections = shown
    key = session.add_cut("A", ACROSS)
    sections.section(key, build_cube=True)
    assert sections._lines.held is not None
    dock.grid_combo.setCurrentText("B")
    dock.refresh_slice()
    assert sections._lines.held is None  # A is not shown: its lines are let go
    dock.grid_combo.setCurrentText("A")
    assert dock.engine.wait_for_preparation(20_000)
    dock.flush_debounce()
    sections.section(key, build_cube=True)
    assert sections._lines.held is not None
    session.close_site()
    assert sections._lines.held is None


def test_a_line_that_cannot_be_processed_says_why_and_logs_it(shown, message_log, monkeypatch):
    _, session, sections = shown
    key = session.add_cut("A", ACROSS)
    monkeypatch.setattr(
        cut_lines_module.LinesHolding,
        "_read",
        lambda self, engine: (_ for _ in ()).throw(RuntimeError("no samples")),
    )
    text = LINES_FAILED_TEXT.format(name="Cut 1", grid="A", reason="no samples")
    assert sections.section(key, build_cube=True) == text
    assert any("no samples" in m for m in message_log)
    assert sections._waiting[key] == "lines_failed"
    # Not tried again within this open, however often it is asked.
    monkeypatch.setattr(cut_lines_module.LinesHolding, "_read", lambda self, engine: 1 / 0)
    assert sections.section(key, build_cube=True) == text


def test_a_cut_past_the_ends_of_the_lines_is_not_said_to_run_along_them(shown):
    _, session, sections = shown
    key = session.add_cut("A", [(0.5, 3.0), (4.5, 3.0)])  # across, beyond the lines' ends
    text = sections.section(key, build_cube=True)
    assert isinstance(text, str) and "crosses none of A's lines" in text
    assert "runs along" not in text and "Slice" in text


def test_lines_are_let_go_when_cuts_go_back_to_the_slice(shown):
    _, session, sections = shown
    key = session.add_cut("A", ACROSS)
    sections.section(key, build_cube=True)
    assert sections._lines.held is not None
    sections.set_mode(MODE_SLICE)
    assert sections._lines.held is None


def test_with_nothing_left_out_the_prepared_lines_are_used_as_they_are(shown, monkeypatch):
    dock, session, sections = shown
    dock.transform_combo.set_value("none")
    dock.flush_debounce()
    assert dock.engine.wait_for_preparation(20_000)
    assert not dock.engine.output_unipolar
    monkeypatch.setattr(
        cut_lines_module, "line_record", lambda line: (_ for _ in ()).throw(AssertionError("read"))
    )
    key = session.add_cut("A", ACROSS)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection) and got.crossed == 3
    monkeypatch.undo()
    want = _expected(session, dock.engine, session.cut_for_key(key), dock.engine.prepared_steps)
    np.testing.assert_allclose(got.values, want.values, rtol=1e-5, atol=1e-6, equal_nan=True)


def test_a_line_that_cannot_be_read_is_left_out_and_the_rest_drawn(shown, message_log, monkeypatch):
    dock, session, sections = shown
    lines = session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
    bad = next(k for k in lines if session.line_for_key(k).placement.offset == 2.0)
    real = cut_lines_module.line_record

    def record(line):
        if line.placement.grid_id == "A" and line.placement.offset == 2.0:
            raise RuntimeError("unreadable")
        return real(line)

    monkeypatch.setattr(cut_lines_module, "line_record", record)
    key = session.add_cut("A", ACROSS)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection) and got.crossed == 2
    assert bad not in json.loads(got.provenance_json)["lines"]["crossed"]
    assert any("unreadable" in m and bad in m for m in message_log)
