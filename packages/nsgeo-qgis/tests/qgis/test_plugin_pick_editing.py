"""Deleting and undoing picks from the profile (#36).

The store's provider-level operations (fids, take a row out, put it back), the
session's delete and undo history, and the profile gesture wired end to end.
"""

from __future__ import annotations

import dataclasses
import json

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from plugin_testing import synthetic_dzt
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMessageBox
from test_plugin_cut_sections import site  # noqa: F401 -- a fixture
from test_plugin_layers import KEY1, KEY2, _loaded_pick, populated  # noqa: F401 -- a fixture


def _fields_of(layer, feature):
    return {f.name(): feature[f.name()] for f in layer.fields() if f.name() != "fid"}


def _set(layer, fid, **values):
    provider = layer.dataProvider()
    assert provider.changeAttributeValues(
        {fid: {provider.fieldNameIndex(k): v for k, v in values.items()}}
    )


# ---- the store --------------------------------------------------------------


def test_write_pick_returns_the_fid_of_the_new_row(populated):  # noqa: F811
    session, layers, _ = populated
    pick = _loaded_pick(session)
    [(fid, got)] = layers.pick_ids_for(KEY1)
    assert got == pick and fid >= 0
    assert layers.picks_for(KEY1) == [pick]


def test_take_pick_deletes_the_row_and_put_back_restores_every_attribute(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    [(fid, _)] = layers.pick_ids_for(KEY1)
    layer = layers.layers["picks"]
    _set(layer, fid, note="kept", feature_id="s1")
    before = _fields_of(layer, next(layer.getFeatures()))
    layer.selectByIds([fid])

    snap = layers.take_pick(fid)
    assert layers.pick_ids_for(KEY1) == []
    assert fid not in layer.selectedFeatureIds()
    assert snap.fid == fid and snap.pick.note == "kept"

    new = layers.put_back(snap)
    [row] = list(layer.getFeatures())
    assert new != fid and row.id() == new
    assert _fields_of(layer, row) == before  # note, feature_id, created: all verbatim
    assert before["note"] == "kept" and before["feature_id"] == "s1"
    assert not row.geometry().isNull()


def test_take_pick_of_an_unknown_fid_raises_key_error(populated):  # noqa: F811
    _, layers, _ = populated
    with pytest.raises(KeyError):
        layers.take_pick(9999)


def test_put_back_places_the_pick_on_the_lines_current_geometry(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    [(fid, _)] = layers.pick_ids_for(KEY1)
    old = next(layers.layers["picks"].getFeatures()).geometry().asPoint()
    snap = layers.take_pick(fid)
    session.replace_grid(dataclasses.replace(session.grid("A"), origin=(510.0, 700.0)))

    layers.put_back(snap)
    point = next(layers.layers["picks"].getFeatures()).geometry().asPoint()
    expected = layers._pick_point(snap.pick)
    assert (point.x(), point.y()) == pytest.approx((expected.x(), expected.y()))
    assert (point.x(), point.y()) != pytest.approx((old.x(), old.y()))


# ---- the session: delete and undo --------------------------------------------

NOTHING = (
    "Nothing to undo: no pick has been made or deleted in the profile since the site was opened."
)


def _only_fid(session, key=KEY1):
    [(fid, _)] = session.picks.picks_with_ids(key)
    return fid


def test_delete_pick_removes_the_row_and_says_how_to_get_it_back(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    fid = _only_fid(session)
    seen = []
    session.picks_changed.connect(lambda: seen.append(1))
    text = session.picks.delete_pick(KEY1, fid)
    assert text == (
        f"Deleted the pick at trace 30, 20.0 ns on {KEY1}. Ctrl+Z in the profile puts it back."
    )
    assert session.picks.picks_for(KEY1) == [] and seen == [1]


def test_delete_pick_refuses_a_line_that_is_not_the_working_one(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    fid = _only_fid(session)
    session.open_line(KEY2)
    with pytest.raises(ValueError, match="working line"):
        session.picks.delete_pick(KEY1, fid)
    assert len(session.picks.picks_for(KEY1)) == 1


def test_delete_pick_refuses_a_fid_that_is_not_on_the_line(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    with pytest.raises(LookupError) as raised:
        session.picks.delete_pick(KEY1, _only_fid(session) + 100)
    assert str(raised.value).startswith(f"{KEY1} has no pick with id")  # no KeyError quotes
    assert len(session.picks.picks_for(KEY1)) == 1


def test_delete_pick_refuses_a_pick_with_unsaved_map_edits(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    fid = _only_fid(session)
    layer = layers.layers["picks"]
    layer.startEditing()
    try:
        layer.changeAttributeValue(fid, layer.fields().indexOf("note"), "typing")
        with pytest.raises(ValueError, match="unsaved edits on the map"):
            session.picks.delete_pick(KEY1, fid)
        assert [r.fid for r in layers.pick_rows([fid])] == [fid]  # still on disk
    finally:
        layer.rollBack()


def test_delete_pick_goes_ahead_while_another_pick_has_unsaved_edits(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=10)
    session.picks.add_pick(KEY1, 40, 20.0)
    (fid_a, _), (fid_b, _) = session.picks.picks_with_ids(KEY1)
    layer = layers.layers["picks"]
    layer.startEditing()
    try:
        layer.changeAttributeValue(fid_a, layer.fields().indexOf("note"), "typing")
        session.picks.delete_pick(KEY1, fid_b)
        assert layers.pick_rows([fid_b]) == []
        assert layer.commitChanges()  # the other row's edit still saves
    finally:
        if layer.isEditable():
            layer.rollBack()
    assert [p.note for p in session.picks.picks_for(KEY1)] == ["typing"]


def test_undo_after_a_delete_puts_the_pick_back_exactly(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    fid = _only_fid(session)
    layer = layers.layers["picks"]
    _set(layer, fid, note="kept", feature_id="s1")
    before = _fields_of(layer, next(layer.getFeatures()))
    session.picks.delete_pick(KEY1, fid)
    seen = []
    session.picks_changed.connect(lambda: seen.append(1))

    assert session.picks.undo_pick() == f"Put back the pick at trace 30, 20.0 ns on {KEY1}."
    [row] = list(layer.getFeatures())
    assert _fields_of(layer, row) == before and seen == [1]


def test_undo_after_a_pick_removes_it(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    assert session.picks.undo_pick() == f"Removed the pick at trace 30, 20.0 ns on {KEY1}."
    assert session.picks.picks_for(KEY1) == []
    assert session.picks.undo_pick() == NOTHING


def test_undo_goes_newest_first(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=10)
    session.picks.add_pick(KEY1, 40, 20.0)
    session.picks.undo_pick()
    assert [p.trace for p in session.picks.picks_for(KEY1)] == [10]


def test_undo_walks_back_through_a_delete_to_the_original_add(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    session.picks.delete_pick(KEY1, _only_fid(session))
    session.picks.undo_pick()  # back, under a new fid
    assert len(session.picks.picks_for(KEY1)) == 1
    assert session.picks.undo_pick().startswith("Removed the pick")  # follows the new fid
    assert session.picks.picks_for(KEY1) == []


def test_undo_leaves_a_pick_that_gained_a_note_and_drops_the_entry(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    _set(layers.layers["picks"], _only_fid(session), note="a reflector")
    assert session.picks.undo_pick() == (
        f"The pick at trace 30, 20.0 ns on {KEY1} has been changed since it was made, "
        f"so it was left in place; right-click it to delete it."
    )
    assert len(session.picks.picks_for(KEY1)) == 1
    assert session.picks.undo_pick() == NOTHING


def test_undo_leaves_a_pick_added_to_a_surface(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    _set(layers.layers["picks"], _only_fid(session), feature_id="s1")
    assert "has been changed since it was made" in session.picks.undo_pick()
    assert len(session.picks.picks_for(KEY1)) == 1


def test_undo_leaves_a_pick_with_unsaved_map_edits(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    fid = _only_fid(session)
    layer = layers.layers["picks"]
    layer.startEditing()
    try:
        layer.changeAttributeValue(fid, layer.fields().indexOf("note"), "typing")
        assert "has been changed since it was made" in session.picks.undo_pick()
        assert [r.fid for r in layers.pick_rows([fid])] == [fid]
    finally:
        layer.rollBack()


def test_undo_of_a_pick_removed_on_the_map_says_so(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    assert layers.layers["picks"].dataProvider().deleteFeatures([_only_fid(session)])
    assert session.picks.undo_pick() == (
        f"The pick at trace 30, 20.0 ns on {KEY1} was already removed; nothing to undo for it."
    )


def test_undo_does_not_delete_another_pick_that_took_the_rows_id(populated):  # noqa: F811
    """A picks rebuild (a CRS change) copies rows into a fresh table, and their ids
    with them or not: an id in the history must still name the same pick."""
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    fid = _only_fid(session)
    _set(layers.layers["picks"], fid, trace=12, created="2020-01-01T00:00:00+00:00")
    assert session.picks.undo_pick() == (
        f"The pick at trace 30, 20.0 ns on {KEY1} was already removed; nothing to undo for it."
    )
    assert len(session.picks.picks_for(KEY1)) == 1


def test_undo_acts_on_another_line_and_names_it(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    session.open_line(KEY2)
    assert session.picks.undo_pick() == f"Removed the pick at trace 30, 20.0 ns on {KEY1}."
    assert session.picks.picks_for(KEY1) == []


def test_nothing_to_undo_on_a_fresh_site(populated):  # noqa: F811
    session, _, _ = populated
    assert session.picks.undo_pick() == NOTHING


def test_closing_the_site_clears_the_history(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    path = session.json_path
    session.save()
    session.close_site()
    session.open_site(path)
    assert session.picks.undo_pick() == NOTHING
    assert len(session.picks.picks_for(KEY1)) == 1


# ---- the profile, end to end ---------------------------------------------------

GRID = Grid("A", (500.0, 700.0), 12.0, 5.0, 1.0, "EPSG:32616", 0.5)
NO_MOD = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def plugin(fake_iface, tmp_path, answer_modal):
    import nsgeo_qgis

    # The session is dirty and never closed; unload() would prompt to save.
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    plugin = nsgeo_qgis.classFactory(fake_iface)
    plugin.initGui()
    s = plugin.session
    s.new_site(tmp_path)
    s.add_grid(GRID)
    lines = [
        Line.open(
            synthetic_dzt(tmp_path / "raw", f"FILE__00{i}.DZT", n_traces=60),
            GridPlacement("A", "y", float(i), 0.0),
        )
        for i in (1, 2)
    ]
    s.add_lines(lines)
    for key, line in zip(s.keys(), lines, strict=True):
        s.set_profiles(key, line.load())
    s.open_line(s.keys()[0])
    plugin.profile_dock.view.resize(500, 300)
    try:
        yield plugin
    finally:
        plugin.unload()


def _view(plugin):
    return plugin.profile_dock.view


def _local(v, x, y):
    r = v.image_rect()
    return QPoint(round(r.left() + x), round(r.top() + y))


def _click(v, x, y):
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, NO_MOD, _local(v, x, y))


def _right_click(v, x, y, mods=NO_MOD):
    QTest.mouseClick(v, Qt.MouseButton.RightButton, mods, _local(v, x, y))


def _ctrl_z(v):
    QTest.keyClick(v, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)


def _check(act):
    act.setChecked(True)
    act.triggered.emit(True)


def _rows(plugin):
    return list(plugin.layers.layers["picks"].getFeatures())


@pytest.fixture
def said(plugin, monkeypatch):
    """What the plugin put on the message bar, in order."""
    texts = []
    monkeypatch.setattr(plugin, "message", lambda text, *a, **k: texts.append(text))
    return texts


def test_right_click_on_a_pick_in_the_profile_deletes_it_from_the_layer(plugin, said):
    v = _view(plugin)
    _check(plugin.act_pick)
    _click(v, 40, 30)
    assert len(_rows(plugin)) == 1
    ((x, y),) = v._pick_positions(v.transform)
    _right_click(v, x, y)
    assert _rows(plugin) == [] and v._picks == []
    assert said[-1].startswith("Deleted the pick at trace ")
    assert said[-1].endswith("Ctrl+Z in the profile puts it back.")


def test_ctrl_z_in_the_profile_puts_the_deleted_pick_back(plugin, said):
    v = _view(plugin)
    _check(plugin.act_pick)
    _click(v, 40, 30)
    before = [(f["trace"], f["time_ns"]) for f in _rows(plugin)]
    ((x, y),) = v._pick_positions(v.transform)
    _right_click(v, x, y)
    _ctrl_z(v)
    assert [(f["trace"], f["time_ns"]) for f in _rows(plugin)] == before
    assert len(v._picks) == 1
    assert said[-1].startswith("Put back the pick")


def test_ctrl_z_after_a_pick_removes_it(plugin, said):
    v = _view(plugin)
    _check(plugin.act_pick)
    _click(v, 40, 30)
    _ctrl_z(v)
    assert _rows(plugin) == [] and v._picks == []
    assert said[-1].startswith("Removed the pick")


def test_ctrl_z_with_nothing_to_undo_says_so(plugin, said):
    _ctrl_z(_view(plugin))
    assert said == [
        "Nothing to undo: no pick has been made or deleted in the profile since the site was "
        "opened."
    ]


def test_a_refused_delete_is_reported_on_the_message_bar(plugin, said):
    v = _view(plugin)
    _check(plugin.act_pick)
    _click(v, 40, 30)
    layer = plugin.layers.layers["picks"]
    [row] = _rows(plugin)
    layer.startEditing()
    try:
        layer.changeAttributeValue(row.id(), layer.fields().indexOf("note"), "typing")
        ((x, y),) = v._pick_positions(v.transform)
        _right_click(v, x, y)
        assert said[-1].startswith("could not delete the pick: this pick has unsaved edits")
    finally:
        layer.rollBack()
    assert len(_rows(plugin)) == 1


def test_right_click_on_a_preview_deletes_nothing_and_says_why(plugin):
    s = plugin.session
    first, second = s.keys()
    s.picks.add_pick(first, 20, 10.0)
    s.open_line(second)
    s.set_preview(first, 20)
    v = _view(plugin)
    assert len(v._picks) == 1  # a preview shows its own line's picks
    errors = []
    plugin.profile_dock.error.connect(errors.append)
    ((x, y),) = v._pick_positions(v.transform)
    _right_click(v, x, y, SHIFT)
    assert len(_rows(plugin)) == 1
    assert errors and "this is a preview" in errors[-1]


# ---- on a cut ------------------------------------------------------------------


@pytest.fixture
def opened(site):  # noqa: F811
    """The plugin with cut `H` on grid A drawn and open as the working cut."""
    from test_plugin_cut_sections import H

    plugin = site
    key = plugin.session.add_cut("A", H)
    plugin.session.open_line(key)
    plugin.profile_dock.view.resize(500, 300)
    return plugin, key


def test_a_cut_pick_on_another_clock_does_not_shift_which_pick_is_deleted(opened):
    plugin, key = opened
    session = plugin.session
    section = plugin.profile_dock.shown_cut_section(key)
    assert section is not None
    other = json.dumps({"kind": "cut", "time_base": "some other clock"})
    # Written first, so it comes first in the table: not drawn, and must not take index 0.
    session.picks.add_cut_pick(key, 5, float(section.columns.distance_m[5]), 12.5, other)
    plugin.profile_picks.on_pick_requested(key, 30, 20.0)
    v = _view(plugin)
    assert len(v._picks) == 1
    _check(plugin.act_pick)
    ((x, y),) = v._pick_positions(v.transform)
    _right_click(v, x, y)
    [left] = session.picks.picks_for(key)
    assert left.stack_json == other
