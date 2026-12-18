"""Trimmed traces reach no data product (trim spec §5.3): the stack's record, the
slices, a section, the ParaView volume, picks, first-break zero and the destagger."""

from __future__ import annotations

import dataclasses
import types

import numpy as np
import pytest
from nsgeo.geometry import track_from_log
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.model import Line, Trim
from nsgeo.slices import CubeFrame, PreparedLine, SliceWindow, section_columns
from nsgeo.slices.resample import sample
from nsgeo.velocity import VelocityModel
from nsgeo_qgis.destagger_job import JobLine, MeasureJob, tape_ruled
from nsgeo_qgis.paraview_export import ParaViewExport, place_picks
from nsgeo_qgis.session import SiteSession, source_radargram
from nsgeo_qgis.session_parts.picks import Pick
from nsgeo_qgis.slices_engine import SliceEngine
from nsgeo_qgis.slices_plan import Resolution, SourceChoice
from plugin_testing import CRS, Dock
from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES
from tests.synthetic import write_dzt

GRID = Grid("A", (500.0, 700.0), 0.0, 6.0, 6.0, "EPSG:32616", 0.5)
PRESET = [{"step": "dewow", "params": {}, "enabled": True}]
ZERO_PRESET = [{"step": "time_zero", "params": {}, "enabled": True}, *PRESET]
SENTINEL = 1_000_000_000
N = 60
TRIM = Trim(20, 30)


def _dzt(folder, name, n_traces=N, bad=()):
    """A synthetic line whose columns `bad` hold a huge value that alternates down the
    record, so no step (dewow, background removal, a gain) can take it out."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(sum(name.encode()))
    data = (rng.normal(size=(512, n_traces)) * 1e6).astype(np.int32)
    data[40:44, :] = 5_000_000  # a flat band: the first arrival
    for column in bad:
        data[:, column] = SENTINEL * (-1) ** np.arange(512)
    path = folder / name
    write_dzt(path, data, traces_per_metre=60.0)
    return path


def _trimmed(line, *trims):
    return dataclasses.replace(line, trims=tuple(trims))


@pytest.fixture
def two_lines(qgis_app, tmp_path):
    """Two parallel lines on grid A, each with sentinel values in traces 20-30."""
    session = SiteSession()
    session.new_site(tmp_path)
    session.add_grid(GRID)
    lines = []
    for i in range(2):
        p = _dzt(tmp_path / "raw", f"FILE__00{i + 1}.DZT", bad=range(TRIM.first, TRIM.last + 1))
        lines.append(Line.open(p, GridPlacement("A", "y", 1.0 + i, 0.0, 1, p.stem)))
    session.add_lines(lines)
    session.site.presets["p"] = list(PRESET)
    return session


def _cube_max(cube):
    return max(float(np.nanmax(np.abs(b.mean))) for b in cube.blocks)


def _trim_all(session, *trims):
    for key in session.keys():  # noqa: SIM118 -- SiteSession.keys(), not a dict
        session._replace_line(key, _trimmed(session.line_for_key(key), *trims))


def _prepare(engine, session):
    engine.set_source(
        SourceChoice(
            grid_id="A", preset="p", transform="amp_envelope", line_keys=tuple(session.keys())
        )
    )
    assert engine.wait_for_preparation(20_000), "preparation did not finish"
    engine.set_resolution(Resolution(cell=0.25, dz_ns=0.5, t0_ns=2.0, t1_ns=30.0))


@pytest.fixture
def engine_of(two_lines):
    errors: list[str] = []
    engine = SliceEngine(two_lines, on_prepared=lambda: None, on_error=errors.append)
    engine.errors = errors
    yield engine
    engine.dispose()


def test_source_radargram_is_compacted(two_lines):
    key = two_lines.keys()[0]
    line = _trimmed(two_lines.line_for_key(key), Trim(2, 4))
    rg = source_radargram(line, line.load()[0])
    assert rg.n_traces == N - 3
    assert not {2, 3, 4} & set(rg.trace_index.tolist())
    assert rg.trace_index[1] == 1 and rg.trace_index[2] == 5


def test_slices_leave_out_trimmed_traces(two_lines, engine_of, tmp_path):
    engine = engine_of
    _prepare(engine, two_lines)  # untrimmed: the sentinel reaches the cube
    assert _cube_max(engine.cube()) > 1e8, "the sentinel does not show without a trim"

    _trim_all(two_lines, TRIM)
    _prepare(engine, two_lines)
    assert engine.errors == []
    cube = engine.cube()
    assert _cube_max(cube) < 1e8
    values, coverage = engine.slice_at(SliceWindow(4, 14))
    assert np.nanmax(values[coverage > 0]) < 1e8
    # a section down the lines' length, from the same cube
    columns = section_columns(cube.frame, np.asarray([[1.0, 0.1], [1.0, 0.9]], dtype=float))
    for k in range(cube.z.nz):
        taps = sample(cube.level(k), columns.taps)
        assert np.isfinite(taps).any()
        assert np.nanmax(np.abs(taps)) < 1e8


def test_slices_leave_out_trimmed_traces_in_paraview(two_lines, tmp_path):
    from test_plugin_paraview_export import read_vti

    _trim_all(two_lines, TRIM)
    dock = Dock(two_lines)
    try:
        export = ParaViewExport(two_lines, dock)
        choice = dataclasses.replace(export.defaults("A"), cell=0.25, transform="amp_envelope")
        folder = export.run("A", choice, progress=lambda done, total: True)
        _extent, _origin, _spacing, arrays = read_vti(folder / "cube.vti")
    finally:
        dock.dispose()
    values = np.concatenate([np.asarray(a, dtype=float).ravel() for a in arrays.values()])
    assert np.nanmax(values) < 1e8


def _columns(engine):
    """Each prepared line's column count, by key."""
    return {line.key: line.data.shape[1] for line in engine.prepared_lines()}


def test_a_trim_through_the_session_reprepares_slices_and_undo_brings_them_back(
    two_lines, engine_of
):
    """`LineCorrections.trim` is what the strip and a drag call: the engine follows it, with no
    `lines_changed`, and the cube loses the trimmed traces. Undo puts them back."""
    _prepare(engine_of, two_lines)
    assert _cube_max(engine_of.cube()) > 1e8
    first, second = two_lines.keys()

    two_lines.line_corrections.trim(first, TRIM)
    assert engine_of.is_running, "a trim did not start a re-preparation"
    assert engine_of.wait_for_preparation(20_000)
    assert _columns(engine_of) == {first: N - TRIM.n, second: N}
    (prepared,) = [p for p in engine_of.prepared_lines() if p.key == first]
    assert not set(range(TRIM.first, TRIM.last + 1)) & set(prepared.trace_index.tolist())

    two_lines.line_corrections.trim(second, TRIM)
    assert engine_of.wait_for_preparation(20_000)
    assert _columns(engine_of) == {first: N - TRIM.n, second: N - TRIM.n}
    assert _cube_max(engine_of.cube()) < 1e8, "the cube still holds a trimmed trace"

    two_lines.line_corrections.undo_trim(first, 0)
    assert engine_of.wait_for_preparation(20_000)
    assert _columns(engine_of) == {first: N, second: N - TRIM.n}, "Undo left the cube short"
    assert _cube_max(engine_of.cube()) > 1e8  # the first line's traces are back
    assert engine_of.errors == []


def test_a_kept_row_does_not_reprepare_slices(two_lines, engine_of):
    """Only the trims decide the columns: keeping a suggestion re-prepares nothing."""
    _prepare(engine_of, two_lines)
    two_lines.line_corrections.keep(two_lines.keys()[0], Trim(20, 30, "spin"))
    assert not engine_of.is_running


def test_a_paraview_pick_on_a_trimmed_trace_is_left_out_after_a_session_trim(two_lines):
    """The export and a surface build reuse the panel engine's prepared lines: after a trim
    through the session they must be the trimmed ones, so a pick on a trimmed trace is left
    out (`place_picks` maps through `trace_index`)."""
    dock = Dock(two_lines)
    try:
        export = ParaViewExport(two_lines, dock)
        choice = dataclasses.replace(export.defaults("A"), cell=0.25, transform="amp_envelope")
        source = export.source_choice("A", choice)
        dock.engine.set_source(source)
        assert dock.engine.wait_for_preparation(20_000)
        key = two_lines.keys()[0]
        rows = [(key, _pick_on(key, t)) for t in (5, 25, 40)]

        def placed():
            got = export.fill("A", choice, progress=lambda done, total: True)
            frame = CubeFrame.for_grid(GRID, 0.25)
            return place_picks(rows, got.lines, got.prov, frame, VelocityModel.constant(0.1))

        before = placed()
        assert all(p is not None for p in before)

        two_lines.line_corrections.trim(key, TRIM)
        assert dock.engine.wait_for_preparation(20_000)
        after = placed()
        assert after[1] is None, "a pick on a trimmed trace reached the export"
        assert after[0] is not None and after[2] is not None

        two_lines.line_corrections.undo_trim(key, 0)
        assert dock.engine.wait_for_preparation(20_000)
        assert all(p is not None for p in placed())
    finally:
        dock.dispose()


def _placed_line(trace_index):
    n = len(trace_index) if trace_index is not None else 10
    coords = np.column_stack([np.linspace(501.0, 505.0, n), np.full(n, 702.0)])
    index = None if trace_index is None else np.asarray(trace_index)
    return PreparedLine("L", np.zeros((8, n), np.float32), 0.5, 0.0, coords, trace_index=index)


def _pick(trace):
    return Pick(
        line_key="L",
        trace=trace,
        time_ns=10.0,
        distance_m=None,
        depth_m=None,
        velocity_m_ns=None,
        stack_json="",
        note="",
        created="2026-11-13T00:00:00+00:00",
        zero_ns=None,
    )


def _place(line, *traces):
    frame = CubeFrame.for_grid(GRID, 0.25)
    prov = types.SimpleNamespace(steps=[])
    velocity = VelocityModel.constant(0.1)
    rows = [("L", _pick(t)) for t in traces]
    return place_picks(rows, [line], prov, frame, velocity), frame


def test_place_picks_leaves_out_a_pick_on_a_trimmed_trace():
    line = _placed_line([0, 1, 2, 5, 6, 7, 8, 9])  # traces 3 and 4 trimmed
    placed, _ = _place(line, 3, 4, 2, 5)
    assert placed[0] is None and placed[1] is None
    assert placed[2] is not None and placed[3] is not None


def test_place_picks_maps_through_trace_index():
    line = _placed_line([0, 1, 2, 5, 6, 7, 8, 9])
    placed, frame = _place(line, 6)
    column = 4  # original trace 6 is the fifth kept column
    want = frame.to_local(line.coords[column : column + 1])[0]
    assert (placed[0].x_m, placed[0].y_m) == (float(want[0]), float(want[1]))
    assert placed[0].trace == 6  # the pick's own, original number


def test_place_picks_without_trims_is_as_before():
    line = _placed_line(None)
    placed, frame = _place(line, 6, 99)
    want = frame.to_local(line.coords[6:7])[0]
    assert (placed[0].x_m, placed[0].y_m) == (float(want[0]), float(want[1]))
    assert placed[1].trace == 9  # clamped to the last trace, as it always was


def test_line_zero_ignores_trimmed_traces(qgis_app, tmp_path):
    session = SiteSession()
    session.new_site(tmp_path)
    session.add_grid(GRID)
    bad = range(0, 40)
    clean = _dzt(tmp_path / "raw", "FILE__001.DZT")
    # the same record, but with a stretch of huge traces in front, which a first break
    # would be taken from if they were read
    raw = _dzt(tmp_path / "raw", "FILE__002.DZT", bad=bad)
    base = Line.open(clean, GridPlacement("A", "y", 1.0, 0.0, 1, "a"))
    odd = Line.open(raw, GridPlacement("A", "y", 2.0, 0.0, 1, "b"))
    session.add_lines([base, odd])
    session.site.presets["p"] = list(ZERO_PRESET)
    keys = session.keys()
    from nsgeo.processing import StepStack

    for key in keys:
        session.site.stacks[key] = StepStack.from_dicts(ZERO_PRESET)
    untrimmed = session.line_zero(keys[1], load=True)
    session._replace_line(keys[1], _trimmed(session.line_for_key(keys[1]), Trim(0, 39)))
    trimmed = session.line_zero(keys[1], load=True)
    clean_zero = session.line_zero(keys[0], load=True)
    assert untrimmed != trimmed, "the huge traces should move the first break"
    assert trimmed is not None and untrimmed is not None
    # With them trimmed, what is left is 20 ordinary traces of the same kind as the clean line.
    assert abs(trimmed - clean_zero) < abs(untrimmed - clean_zero)


def _job_lines(tmp_path, trimmed):
    lines = []
    for i in range(4):
        path = _dzt(tmp_path, f"FILE__00{i + 1}.DZT", bad=range(TRIM.first, TRIM.last + 1))
        placement = GridPlacement(
            "G", "y", 0.25 + 0.5 * i, 0.0 if i % 2 == 0 else 10.0, 1 - 2 * (i % 2)
        )
        line = Line.open(path, placement)
        if trimmed:
            line = _trimmed(line, TRIM)
        ruled = tape_ruled(line, placement)
        header = read_header(path)
        lines.append(JobLine(path.name, f"line {i + 1}", path, header, placement, ruled, line))
    return lines


def test_destagger_measure_ignores_trimmed_traces(tmp_path):
    untrimmed = MeasureJob(_job_lines(tmp_path / "a", False), {})
    trimmed = MeasureJob(_job_lines(tmp_path / "b", True), {})
    untrimmed.run(lambda: False)
    trimmed.run(lambda: False)
    key = "FILE__001.DZT"
    assert untrimmed.prepared[key].data.shape[1] == N
    assert trimmed.prepared[key].data.shape[1] == N - TRIM.n
    assert float(untrimmed.prepared[key].data.max()) > 1e8
    assert float(trimmed.prepared[key].data.max()) < 1e8
    assert trimmed.unreadable == {}
    assert trimmed.result is not None


def test_every_trace_trimmed_skips_the_line_in_slices(two_lines, engine_of):
    first, second = two_lines.keys()
    two_lines._replace_line(first, _trimmed(two_lines.line_for_key(first), Trim(0, N - 1)))
    _prepare(engine_of, two_lines)
    assert engine_of.line_count == 1
    assert any(first in message for message in engine_of.errors), engine_of.errors
    assert not any(second in message for message in engine_of.errors)


needs_gps = pytest.mark.skipif(not GPS_LINES, reason="needs the with-dzg lines in tests/data/local")


@needs_gps
def test_file016_trim_leaves_slices_without_spin_traces(qgis_app, tmp_path):
    (path,) = [p for p in GPS_LINES if p.stem == "FILE__016"]
    header = read_header(path)
    n = trace_count(path, header)
    log = read_dzg(dzg_for(path), n)
    first = next(f for f in log.fixes if f.quality == 4)
    placement = track_from_log(log, local_xy(first.lat, first.lon), CRS)
    line = Line.open(path, dataclasses.replace(placement, grid_id="A"))
    assert line.n_traces == 1714
    line = _trimmed(line, Trim(355, 421, "spin"))
    session = SiteSession()
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    session.add_grid(Grid("A", (-300.0, -300.0), 0.0, 600.0, 600.0, CRS, 0.5))
    session.add_lines([line])
    session.site.presets["p"] = list(PRESET)
    errors: list[str] = []
    engine = SliceEngine(session, on_prepared=lambda: None, on_error=errors.append)
    try:
        engine.set_source(SourceChoice("A", "p", "amp_envelope", line_keys=tuple(session.keys())))
        assert engine.wait_for_preparation(60_000), "preparation did not finish"
        assert errors == []
        (prepared,) = engine.prepared_lines()
        assert prepared.data.shape[1] == 1714 - 67
        assert prepared.coords.shape == (1714 - 67, 2)
        assert not set(range(355, 422)) & set(prepared.trace_index.tolist())
        assert prepared.trace_index[354] == 354 and prepared.trace_index[355] == 422
    finally:
        engine.dispose()


def test_pick_depths_leaves_out_a_pick_on_a_trimmed_trace(two_lines):
    """The 3-D view takes its depths from `pick_depths`, which must agree with `place_picks`."""
    dock = Dock(two_lines)
    try:
        export = ParaViewExport(two_lines, dock)
        key = two_lines.keys()[0]
        rows = [(key, _pick_on(key, t)) for t in (5, 25, 40)]
        before = export.pick_depths("A", rows)
        assert all(d is not None for d in before)
        two_lines._replace_line(key, _trimmed(two_lines.line_for_key(key), TRIM))
        after = export.pick_depths("A", rows)
        assert after[0] == before[0] and after[2] == before[2]
        assert after[1] is None  # trace 25 is trimmed
        other = two_lines.keys()[1]
        assert export.pick_depths("A", [(other, _pick_on(other, 25))])[0] is not None
    finally:
        dock.dispose()


def _pick_on(key, trace):
    return dataclasses.replace(_pick(trace), line_key=key)


def test_a_trim_marks_a_built_surface_stale_and_an_untrimmed_hash_is_unchanged(built_site):
    from test_plugin_surface_layers import _build

    session, _, _, _, surfaces = built_site
    record, _made = _build(built_site)
    assert surfaces.state(record.feature_id).stale == ()
    before = surfaces.inputs(record.feature_id)
    key = session.keys()[0]
    line = session.line_for_key(key)
    session._replace_line(key, dataclasses.replace(line, trims=(Trim(2, 4),)))
    after = surfaces.inputs(record.feature_id)
    assert after["source"] != before["source"]
    assert {k: v for k, v in after.items() if k != "source"} == {
        k: v for k, v in before.items() if k != "source"
    }
    assert "source" in surfaces.state(record.feature_id).stale
    session._replace_line(key, line)  # back to no trims: the very hash it was built with
    assert surfaces.inputs(record.feature_id) == before
