"""Picks on a cut: a distance and a time, following the grid (cut spec §4.5, §4.8).

The plugin runs on `site3` (three 6 x 6 m grids side by side, four lines each,
a GeoPackage behind it), and grid A holds the cut `H` along x, 4 m long.
"""

from __future__ import annotations

import dataclasses
import json

import numpy as np
import pytest
from nsgeo.model import is_cut_key
from nsgeo.processing import time_base_of
from nsgeo.slices import without_display_steps
from nsgeo.velocity import VelocityModel
from nsgeo_qgis.cut_lines import left_out_titles
from nsgeo_qgis.cut_sections import MODE_LINES, CutSection
from nsgeo_qgis.map_link import CUT_GONE_TEXT
from nsgeo_qgis.session_parts.picks import Pick
from nsgeo_qgis.surface_plan import cut_pick_base
from qgis.core import (
    NULL,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsPointXY,
    QgsProject,
)
from qgis.PyQt.QtWidgets import QMessageBox
from test_plugin_cut_sections import H, site  # noqa: F401 -- fixtures

# Cube cuts: these read the slice cube, not the default lines (#215).
pytestmark = pytest.mark.usefixtures("slice_cuts")

T = 12.5


@pytest.fixture
def opened(site):  # noqa: F811
    """The plugin with cut `H` on grid A drawn and open as the working cut."""
    plugin = site
    key = plugin.session.add_cut("A", H)
    plugin.session.open_line(key)
    assert isinstance(plugin.cut_sections.section(key, build_cube=True), CutSection)
    return plugin, key


def _rows(plugin):
    return list(plugin.layers.layers["picks"].getFeatures())


def _pick_at(plugin, key, column, time_ns=T):
    plugin.profile_picks.on_pick_requested(key, column, time_ns)
    return _rows(plugin)[-1]


def _world(session, grid_id, local):
    grid = session.grid(grid_id)
    x, y = grid.to_world(np.asarray([local], dtype=float))[0]
    return float(x), float(y)


def _select(plugin, feature):
    layer = plugin.layers.layers["picks"]
    layer.selectByIds([feature.id()])


def test_a_pick_on_a_cut_lands_on_the_cut_and_records_its_provenance(opened):
    plugin, key = opened
    session = plugin.session
    section = plugin.cut_sections.section(key, build_cube=True)
    row = _pick_at(plugin, key, 12)
    cut = session.cut_for_key(key)
    distance = float(section.columns.distance_m[12])
    assert (row["line_key"], row["trace"]) == (key, 12)
    assert row["distance_m"] == pytest.approx(distance)
    want = _world(session, "A", cut.point_at(distance))
    point = row.geometry().asPoint()
    assert (point.x(), point.y()) == pytest.approx(want, abs=1e-9)
    assert plugin.layers.layers["picks"].crs().authid() == "EPSG:32616"
    doc = json.loads(row["stack_json"])
    assert doc["kind"] == "cut" and doc["cut_id"] == cut.id
    assert doc["time_base"] == time_base_of(section.source.engine.provenance().steps)
    assert doc["time_base"] == "time_zero"  # site3's preset "p" sets time zero
    assert row["time_ns"] == T
    assert row["zero_ns"] == NULL  # NULL, not 0.0
    assert [p.zero_ns for p in session.picks.picks_for(key)] == [None]
    velocity = session.grid_depth_velocity("A")
    assert row["depth_m"] == pytest.approx(float(velocity.depth_at([T])[0]))
    assert row["velocity_m_ns"] == pytest.approx(float(velocity.velocity_at([T])[0]))


def test_selecting_a_cut_pick_reopens_the_cut_at_its_distance(opened):
    plugin, key = opened
    session = plugin.session
    row = _pick_at(plugin, key, 12)
    other = session.keys()[0]
    session.open_line(other)
    assert session.current_key == other
    _select(plugin, row)
    assert session.current_key == key
    assert session.current_trace == plugin.cut_sections.column_at(key, row["distance_m"])


def test_renaming_the_cut_keeps_the_way_back(opened):
    plugin, key = opened
    session = plugin.session
    row = _pick_at(plugin, key, 12)
    session.rename_cut(key, "Wall")
    session.open_line(session.keys()[0])
    _select(plugin, plugin.layers.layers["picks"].getFeature(row.id()))
    assert session.current_key == key


def test_deleting_the_cut_leaves_its_picks_and_selecting_one_says_so(opened):
    plugin, key = opened
    session = plugin.session
    row = _pick_at(plugin, key, 12)
    before = (row.geometry().asPoint(), row["distance_m"], row["depth_m"])
    session.remove_cut(key)
    other = session.keys()[0]
    session.open_line(other)
    told = []
    plugin.map_link.on_info = told.append
    (after,) = _rows(plugin)
    assert (after.geometry().asPoint(), after["distance_m"], after["depth_m"]) == before
    _select(plugin, after)
    assert told == [CUT_GONE_TEXT]
    assert session.current_key == other


def test_a_pick_on_a_never_saved_cut_behaves_the_same_after_reopening(
    site,  # noqa: F811
    fake_iface,
    answer_modal,
):
    plugin = site
    session = plugin.session
    path = session.json_path
    key = session.add_cut("A", H)
    session.open_line(key)
    row = _pick_at(plugin, key, 12)
    where = row.geometry().asPoint()
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    session.close_site()
    session.open_site(path)
    assert key not in session.cut_keys()
    (again,) = _rows(plugin)
    assert again.geometry().asPoint() == where
    told = []
    plugin.map_link.on_info = told.append
    _select(plugin, again)
    assert told == [CUT_GONE_TEXT]


def test_a_crs_rebuild_keeps_the_cut_pick(opened):
    plugin, key = opened
    session = plugin.session
    row = _pick_at(plugin, key, 12)
    distance = row["distance_m"]
    layer = plugin.layers.layers["picks"]
    assert layer.crs().authid() == "EPSG:32616"
    session.replace_grid(dataclasses.replace(session.grid("A"), crs="EPSG:32617"))
    layer = plugin.layers.layers["picks"]
    assert layer.crs().authid() == "EPSG:32617"  # the table really was rebuilt
    assert key in session.cut_keys()
    (kept,) = [r for r in _rows(plugin) if r["line_key"] == key]
    assert (kept["time_ns"], kept["trace"], kept["distance_m"]) == (T, 12, distance)
    grid = session.grid("A")
    world = grid.to_world(np.asarray([session.cut_for_key(key).point_at(distance)]))[0]
    want = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem("EPSG:32617"),
        layer.crs(),
        QgsProject.instance(),
    ).transform(QgsPointXY(float(world[0]), float(world[1])))
    point = kept.geometry().asPoint()
    assert (point.x(), point.y()) == pytest.approx((want.x(), want.y()), abs=1e-6)


def test_a_cell_change_reopens_the_pick_at_the_same_distance_and_time(opened):
    plugin, key = opened
    dock = plugin.slices_dock
    row = _pick_at(plugin, key, 12)
    distance = row["distance_m"]
    profile = plugin.profile_dock
    before = profile.view._picks
    assert before == [(plugin.cut_sections.column_at(key, distance), T)]
    dock.cell_spin.setValue(dock.cell_spin.value() * 2)
    dock.flush_debounce()
    dock.engine.wait_for_preparation(20_000)
    dock.refresh_slice()
    session = plugin.session
    column = plugin.cut_sections.column_at(key, distance)
    assert column != before[0][0]
    assert profile.view._picks == [(column, T)]  # redrawn by section_changed alone
    (stored,) = _rows(plugin)
    assert (stored["distance_m"], stored["trace"]) == (distance, 12)
    # Selecting it reopens at the distance's column now, not at the stored trace.
    session.open_line(session.keys()[0])
    _select(plugin, stored)
    assert session.current_key == key
    assert session.current_trace == column != stored["trace"]


def test_a_moved_grid_moves_cut_picks_and_keeps_distance(opened):
    plugin, key = opened
    session = plugin.session
    row = _pick_at(plugin, key, 12)
    old = row.geometry().asPoint()
    distance = row["distance_m"]
    grid = session.grid("A")
    session.replace_grid(dataclasses.replace(grid, origin=(grid.origin[0] + 1.0, grid.origin[1])))
    (moved,) = _rows(plugin)
    point = moved.geometry().asPoint()
    assert (point.x() - old.x(), point.y() - old.y()) == pytest.approx((1.0, 0.0), abs=1e-9)
    assert moved["distance_m"] == distance


def test_a_grid_velocity_change_rederives_depth_and_a_line_override_does_not(opened):
    plugin, key = opened
    session = plugin.session
    _pick_at(plugin, key, 12)
    (row,) = _rows(plugin)
    first, first_velocity = row["depth_m"], row["velocity_m_ns"]
    session.line_velocity.apply_line_velocity(session.keys()[0], VelocityModel.constant(0.2), None)
    (row,) = _rows(plugin)
    assert (row["depth_m"], row["velocity_m_ns"]) == (first, first_velocity)
    session.apply_grid_velocity("A", VelocityModel.constant(0.1), None)
    (row,) = _rows(plugin)
    assert row["depth_m"] == pytest.approx(0.1 * T / 2.0)
    assert row["velocity_m_ns"] == pytest.approx(0.1)
    assert row["depth_m"] != pytest.approx(first)
    assert (row["trace"], row["time_ns"]) == (12, T)


def test_opening_a_site_rederives_cut_picks_with_no_engine_prepared(
    site,  # noqa: F811
    fake_iface,
    answer_modal,
):
    plugin = site
    session = plugin.session
    key = session.add_cut("A", H)
    session.open_line(key)
    session.save()
    row = _pick_at(plugin, key, 12)
    path = session.json_path
    layer = plugin.layers.layers["picks"]
    # Stale the derived fields behind the plugin's back, as an older build or a
    # hand edit would leave them, then reopen.
    provider = layer.dataProvider()
    i_depth = provider.fieldNameIndex("depth_m")
    i_vel = provider.fieldNameIndex("velocity_m_ns")
    provider.changeAttributeValues({row.id(): {i_depth: 9.9, i_vel: 0.9}})
    session.close_site()
    plugin.slices_dock.engine.dispose()  # nothing prepared when the site opens
    session.open_site(path)
    (again,) = _rows(plugin)
    velocity = session.grid_depth_velocity("A")
    assert again["depth_m"] == pytest.approx(float(velocity.depth_at([T])[0]))
    assert again["velocity_m_ns"] == pytest.approx(float(velocity.velocity_at([T])[0]))


def test_removing_a_grid_keeps_its_cut_picks_on_the_map(opened, answer_modal):
    plugin, key = opened
    row = _pick_at(plugin, key, 12)
    before = {name: row[name] for name in ("line_key", "trace", "distance_m", "time_ns", "depth_m")}
    where = row.geometry().asPoint()
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Yes)
    plugin.survey_dock.remove_grid_action("A")
    assert "A" not in [g.id for g in plugin.session.site.grids]
    (after,) = _rows(plugin)
    assert {name: after[name] for name in before} == before
    assert after.geometry().asPoint() == where


def test_a_pick_past_a_shrunk_grid_edge_keeps_its_distance(opened):
    plugin, key = opened
    session = plugin.session
    section = plugin.cut_sections.section(key, build_cube=True)
    last = section.columns.distance_m.size - 1
    row = _pick_at(plugin, key, last)
    distance = row["distance_m"]
    assert distance == pytest.approx(4.0)
    session.replace_grid(
        dataclasses.replace(session.grid("A"), size_x=3.0)
    )  # the cut now overhangs
    (after,) = _rows(plugin)
    assert after["distance_m"] == distance
    want = _world(session, "A", session.cut_for_key(key).point_at(distance))
    point = after.geometry().asPoint()
    assert (point.x(), point.y()) == pytest.approx(want, abs=1e-9)
    # The profile keeps working: still the cut's title, and no overlay while no section is drawn.
    assert plugin.profile_dock.windowTitle().startswith("nsgeo Profile · cut:")
    assert plugin.profile_dock.view._picks == []


def test_the_profile_overlays_cut_picks_at_their_columns(opened):
    plugin, key = opened
    section = plugin.cut_sections.section(key, build_cube=True)
    first = _pick_at(plugin, key, 12)
    _pick_at(plugin, key, 30, 20.0)
    got = plugin.profile_dock.view._picks
    # The cube's preset sets a time zero, and still no conversion is applied (call 18).
    assert plugin.profile_dock.shown_zero_ns() == 0.0
    assert sorted(got) == [
        (plugin.cut_sections.column_at(key, first["distance_m"]), T),
        (plugin.cut_sections.column_at(key, float(section.columns.distance_m[30])), 20.0),
    ]


def test_the_profile_places_every_cut_pick_from_one_source_lookup(opened, monkeypatch):
    """Placing the picks resolves the cut's source once, not once per pick (#171 §5)."""
    plugin, key = opened
    for column in (5, 12, 30):
        _pick_at(plugin, key, column)
    sections = plugin.cut_sections
    lookups = []
    real = sections.source_for
    monkeypatch.setattr(sections, "source_for", lambda g: lookups.append(g) or real(g))
    points, _, other = plugin.profile_dock._cut_pick_rows(key)
    assert other == 0
    distances = [row["distance_m"] for row in _rows(plugin)]
    assert sorted(points) == sorted((sections.column_at(key, d), T) for d in distances)
    assert len(lookups) == 1 + len(distances)  # the one placement, then column_at above


def test_a_preview_cannot_take_a_pick(opened):
    plugin, key = opened
    session = plugin.session
    profile = plugin.profile_dock
    other = session.add_cut("A", [(1.0, 2.0), (5.0, 2.0)])
    session.set_preview(other, 3)
    errors = []
    profile.error.connect(errors.append)
    profile._pick(3, T)
    assert errors and "preview" in errors[0]
    assert _rows(plugin) == []
    with pytest.raises(ValueError):
        session.picks.add_cut_pick(other, 3, 1.0, T, "{}")
    assert _rows(plugin) == []


def test_add_cut_pick_refuses_a_line_key_and_clamps_the_distance(opened):
    plugin, key = opened
    session = plugin.session
    with pytest.raises(ValueError):
        session.picks.add_cut_pick(session.keys()[0], 1, 1.0, T, "{}")
    with pytest.raises(ValueError):
        session.picks.add_cut_pick(key, 1, 1.0, float("nan"), "{}")
    pick = session.picks.add_cut_pick(key, 400, 99.0, T, "{}")
    assert isinstance(pick, Pick) and pick.distance_m == pytest.approx(4.0)
    assert pick.time_ns == T and pick.trace == 400
    assert is_cut_key(pick.line_key)
    # A negative distance clamps to the cut's start, and a negative column to 0 (#171 §7).
    start = session.picks.add_cut_pick(key, -3, -2.0, T, "{}")
    assert start.distance_m == 0.0 and start.trace == 0


def test_write_pick_on_a_cut_that_is_gone_refuses_with_the_reason(opened):
    """`write_pick`'s own guard, whatever its callers check first (#171 §7)."""
    plugin, key = opened
    plugin.session.remove_cut(key)
    gone = Pick(key, 3, T, 1.0, None, None, "{}", note="", created="")
    with pytest.raises(RuntimeError, match=f"no cut with key {key!r}"):
        plugin.layers.write_pick(gone)
    assert _rows(plugin) == []


def test_a_pick_with_no_section_on_screen_says_why_on_the_message_bar(opened, monkeypatch):
    """`_add_cut_pick` raises with the reason, and `on_pick_requested` puts it on the
    message bar rather than losing it (#171 §7)."""
    plugin, key = opened
    said = []
    monkeypatch.setattr(plugin, "message", lambda text, level=None, **kw: said.append(text))
    monkeypatch.setattr(plugin.profile_dock, "shown_cut_section", lambda k: None)
    plugin.profile_picks.on_pick_requested(key, 5, T)
    assert said == [
        "could not author the pick: the profile shows no section for this cut, "
        "so there is no column"
    ]
    assert _rows(plugin) == []


def test_a_cut_pick_with_no_velocity_anywhere_has_no_depth(opened):
    plugin, key = opened
    session = plugin.session
    for line_key in session.keys_on_grid("A"):
        session.remove_lines([line_key])
    assert session.picks.derived_cut_pick_fields(key, 1.0, T) == (None, None)


def test_a_pick_takes_its_distance_from_the_section_on_screen(opened):
    plugin, key = opened
    messages = []
    plugin.message = lambda text, level=None, title="nsgeo": messages.append(text)
    # Another cut is open: nothing is shown for `key`, so there is no column to take.
    other = plugin.session.add_cut("A", [(1.0, 2.0), (5.0, 2.0)])
    plugin.session.open_line(other)
    plugin.profile_picks.on_pick_requested(key, 12, T)
    assert _rows(plugin) == [] and messages and "no section" in messages[-1]
    # The section on screen is the one clicked, even when the service would answer differently.
    plugin.session.open_line(key)
    shown = plugin.profile_dock.shown_cut_section(key)
    assert shown is not None
    plugin.cut_sections.section = lambda *a, **k: "ignored"
    plugin.profile_picks.on_pick_requested(key, 12, T)
    (row,) = _rows(plugin)
    assert row["distance_m"] == pytest.approx(float(shown.columns.distance_m[12]))


def test_a_cut_pick_with_a_null_distance_is_left_alone_across_a_grid_move(opened, message_log):
    """The row has nowhere to follow from: its geometry, depth and velocity stay exactly as
    written, and nothing raises (cut spec §4.8)."""
    from qgis.core import NULL

    plugin, key = opened
    session = plugin.session
    _pick_at(plugin, key, 12)
    layer = plugin.layers.layers["picks"]
    (row,) = _rows(plugin)
    column = layer.fields().indexFromName("distance_m")
    assert layer.dataProvider().changeAttributeValues({row.id(): {column: NULL}})
    (row,) = _rows(plugin)
    assert row["distance_m"] == NULL
    before = (
        row.geometry().asPoint().x(),
        row.geometry().asPoint().y(),
        row["depth_m"],
        row["velocity_m_ns"],
    )
    grid = session.grid("A")
    session.replace_grid(dataclasses.replace(grid, origin=(grid.origin[0] + 1.0, grid.origin[1])))
    (after,) = _rows(plugin)
    point = after.geometry().asPoint()
    assert (point.x(), point.y(), after["depth_m"], after["velocity_m_ns"]) == before
    assert after["distance_m"] == NULL
    assert not [m for m in message_log if "could not" in m or "failed" in m]


def _use_preset(plugin, name):
    """Show preset `name` in the Slices panel, so the cube is prepared again with it."""
    dock = plugin.slices_dock
    dock.preset_combo.setCurrentText(name)
    assert dock.engine.wait_for_preparation(20_000)
    dock.flush_debounce()
    assert dock.engine.wait_for_preparation(20_000)


def test_a_pick_made_on_another_clock_is_left_out_and_counted(opened):
    plugin, key = opened
    session = plugin.session
    profile = plugin.profile_dock
    session.site.presets["radar"] = [{"step": "dewow", "params": {}, "enabled": True}]
    session.presets_changed.emit()
    _use_preset(plugin, "radar")
    session.open_line(session.keys()[0])
    session.open_line(key)
    section = plugin.cut_sections.section(key, build_cube=True)
    assert json.loads(section.provenance_json)["time_base"] == "radar"
    _pick_at(plugin, key, 12)
    assert len(profile.view._picks) == 1
    assert "picks on another clock" not in profile.windowTitle()
    before = [(r["time_ns"], r["zero_ns"], r["distance_m"], r["stack_json"]) for r in _rows(plugin)]
    # Time zero is enabled in the preset, so the cube is rebuilt on the other clock.
    _use_preset(plugin, "p")
    session.open_line(session.keys()[0])
    session.open_line(key)
    section = plugin.cut_sections.section(key, build_cube=True)
    assert json.loads(section.provenance_json)["time_base"] == "time_zero"
    assert profile.view._picks == []
    assert profile.windowTitle().endswith(" · 1 picks on another clock")
    after = [(r["time_ns"], r["zero_ns"], r["distance_m"], r["stack_json"]) for r in _rows(plugin)]
    assert after == before  # the row is untouched, and still on the map
    # Turned off again, the pick comes back.
    _use_preset(plugin, "radar")
    session.open_line(session.keys()[0])
    session.open_line(key)
    assert len(profile.view._picks) == 1
    assert "picks on another clock" not in profile.windowTitle()


def test_a_pick_with_no_time_base_reads_as_radar(opened):
    plugin, key = opened
    session = plugin.session
    profile = plugin.profile_dock
    section = plugin.cut_sections.section(key, build_cube=True)
    doc = json.loads(section.provenance_json)
    doc.pop("time_base")
    session.picks.add_cut_pick(
        key, 5, 1.0, T, json.dumps(doc)
    )  # as made before the clock was recorded
    assert profile.view._picks == []  # the cube is on "time_zero"
    assert profile.windowTitle().endswith(" · 1 picks on another clock")


def test_a_line_stack_change_never_rezeroes_cut_picks(opened):
    from nsgeo.processing import build_step

    plugin, key = opened
    session = plugin.session
    line_key = session.keys()[0]
    cut_row = _pick_at(plugin, key, 12)
    before = (cut_row["time_ns"], cut_row["zero_ns"])
    session.open_line(line_key)
    session.set_profiles(line_key, session.line_for_key(line_key).load())
    session.picks.add_pick(line_key, 5, 20.0)
    followed = []
    real = plugin.layers.follow_zero
    plugin.layers.follow_zero = lambda k, z: (followed.append(k), real(k, z))[1]
    session.append_step(line_key, build_step("time_zero", mode="sample", sample=51))
    assert followed == [line_key]  # the line's rows only
    rows = {r["line_key"]: r for r in _rows(plugin)}
    assert (rows[key]["time_ns"], rows[key]["zero_ns"]) == before
    assert rows[line_key]["zero_ns"] == pytest.approx(session.line_zero(line_key))
    assert rows[line_key]["zero_ns"] != 0.0


def test_the_profile_panel_reads_a_time_base_with_the_shared_reader(opened):
    from nsgeo_qgis.ui import profile_dock

    plugin, key = opened
    session = plugin.session
    profile = plugin.profile_dock
    assert "_time_base_of_provenance" not in vars(profile_dock)
    session.site.presets["radar"] = [{"step": "dewow", "params": {}, "enabled": True}]
    session.presets_changed.emit()
    _use_preset(plugin, "radar")
    session.open_line(session.keys()[0])
    session.open_line(key)
    section = plugin.cut_sections.section(key, build_cube=True)
    assert json.loads(section.provenance_json)["time_base"] == "radar"
    # An empty `time_base` reads as "radar" (as in `cut_pick_base`), so on a radar cube it is
    # drawn, not counted as on another clock.
    session.picks.add_cut_pick(key, 5, 1.0, T, json.dumps({"time_base": ""}))
    assert cut_pick_base(session.picks.picks_for(key)[-1]) == "radar"
    assert len(profile.view._picks) == 1
    assert "picks on another clock" not in profile.windowTitle()


def _nearest_column(plugin, key, distance_m):
    section = plugin.cut_sections.section(key, build_cube=True)
    return int(np.argmin(np.abs(section.columns.distance_m - distance_m)))


def test_aiming_at_a_cut_distance_moves_the_cursor_at_once_when_the_section_is_shown(opened):
    plugin, key = opened
    session = plugin.session
    want = _nearest_column(plugin, key, 2.6)
    assert session.current_trace != want
    plugin.profile_dock.aim_at_cut_distance(key, 2.6)
    assert session.current_trace == want
    assert plugin.profile_dock.view._cursor == want


def test_aiming_again_redraws_a_cursor_a_re_prepare_cleared(opened):
    plugin, key = opened
    want = _nearest_column(plugin, key, 2.6)
    plugin.profile_dock.aim_at_cut_distance(key, 2.6)
    assert plugin.profile_dock.view._cursor == want
    plugin.profile_dock.view.set_cursor(-1)  # what a re-prepare's clear does to the view
    plugin.profile_dock.aim_at_cut_distance(key, 2.6)  # the session's trace is already `want`
    assert plugin.profile_dock.view._cursor == want


def test_a_cut_pick_requested_by_the_surfaces_panel_aims_the_profile(opened):
    plugin, key = opened
    session = plugin.session
    session.open_line(session.keys()[0])
    plugin.surfaces_dock.cut_pick_requested.emit(key, 1.1)  # the cut is not on screen yet
    session.open_line(key)
    assert session.current_trace == _nearest_column(plugin, key, 1.1)


def test_a_target_waits_for_its_cuts_section_and_is_used_once(opened):
    plugin, key = opened
    session = plugin.session
    other = session.keys()[0]
    session.open_line(other)
    plugin.profile_dock.aim_at_cut_distance(key, 3.2)
    assert session.current_trace != _nearest_column(plugin, key, 3.2)  # nothing moved yet
    session.open_line(key)
    want = _nearest_column(plugin, key, 3.2)
    assert session.current_trace == want
    session.set_trace(key, 0)
    plugin.cut_sections.section_changed.emit(key)  # the section is shown again
    assert session.current_trace == 0  # the target is spent


def test_opening_another_line_first_drops_the_target(opened):
    plugin, key = opened
    session = plugin.session
    first, second = session.keys()[:2]
    session.open_line(first)
    plugin.profile_dock.aim_at_cut_distance(key, 3.2)
    session.open_line(second)
    session.open_line(key)
    assert session.current_trace == -1


def test_a_preview_of_another_key_keeps_the_target(opened):
    plugin, key = opened
    session = plugin.session
    first, second = session.keys()[:2]
    session.open_line(first)
    plugin.profile_dock.aim_at_cut_distance(key, 3.2)
    session.set_preview(second, 0)
    session.set_preview(None)
    session.open_line(key)
    assert session.current_trace == _nearest_column(plugin, key, 3.2)


def test_closing_the_line_or_the_site_drops_the_target(opened):
    plugin, key = opened
    session = plugin.session
    other = session.add_cut("B", [(1.0, 4.0), (4.0, 4.0)])
    session.open_line(other)
    plugin.profile_dock.aim_at_cut_distance(key, 3.2)
    session.remove_cut(other)  # the working line closes
    session.open_line(key)
    assert session.current_trace == -1
    session.open_line(session.keys()[0])
    plugin.profile_dock.aim_at_cut_distance(key, 3.2)
    plugin.profile_dock._clear()  # what the site closing runs
    session.open_line(key)
    assert session.current_trace == -1


def test_a_pick_keeps_its_time_across_modes_and_a_lines_pick_says_lines(opened):
    """A pick made on the cube is drawn at its time on the lines section, on the same
    clock, and a pick made on the lines records what they were read with (#215)."""

    plugin, key = opened
    profile = plugin.profile_dock
    first = _pick_at(plugin, key, 12)
    assert json.loads(first["stack_json"])["mode"] == "slice"
    profile.cut_mode_combo.setCurrentIndex(profile.cut_mode_combo.findData(MODE_LINES))
    sections = plugin.cut_sections
    section = sections.section(key, build_cube=True)
    assert isinstance(section, CutSection) and section.mode == MODE_LINES
    assert profile.view._picks == [(sections.column_at(key, first["distance_m"]), T)]
    assert "picks on another clock" not in profile.windowTitle()
    row = _pick_at(plugin, key, 30, 20.0)
    doc = json.loads(row["stack_json"])
    assert doc["mode"] == "lines" and doc["time_base"] == "time_zero"
    kept, left_out = without_display_steps(section.source.engine.prepared_steps)
    assert [s["step"] for s in doc["lines"]["steps"]] == [s["step"] for s in kept]
    assert doc["lines"]["left_out"] == left_out_titles(left_out)
    assert len(doc["lines"]["crossed"]) == section.crossed > 0
    assert sorted(profile.view._picks) == sorted(
        [
            (sections.column_at(key, first["distance_m"]), T),
            (sections.column_at(key, row["distance_m"]), 20.0),
        ]
    )
