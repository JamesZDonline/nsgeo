"""Deleting and undoing picks from the profile (#36).

The store's provider-level operations (fids, take a row out, put it back), the
session's delete and undo history, and the profile gesture wired end to end.
"""

from __future__ import annotations

import dataclasses

import pytest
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
    [(fid, _)] = session.picks_with_ids(key)
    return fid


def test_delete_pick_removes_the_row_and_says_how_to_get_it_back(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    fid = _only_fid(session)
    seen = []
    session.picks_changed.connect(lambda: seen.append(1))
    text = session.delete_pick(KEY1, fid)
    assert text == (
        f"Deleted the pick at trace 30, 20.0 ns on {KEY1}. Ctrl+Z in the profile puts it back."
    )
    assert session.picks_for(KEY1) == [] and seen == [1]


def test_delete_pick_refuses_a_line_that_is_not_the_working_one(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    fid = _only_fid(session)
    session.open_line(KEY2)
    with pytest.raises(ValueError, match="working line"):
        session.delete_pick(KEY1, fid)
    assert len(session.picks_for(KEY1)) == 1


def test_delete_pick_refuses_a_fid_that_is_not_on_the_line(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    with pytest.raises(KeyError):
        session.delete_pick(KEY1, _only_fid(session) + 100)
    assert len(session.picks_for(KEY1)) == 1


def test_delete_pick_refuses_a_pick_with_unsaved_map_edits(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    fid = _only_fid(session)
    layer = layers.layers["picks"]
    layer.startEditing()
    try:
        layer.changeAttributeValue(fid, layer.fields().indexOf("note"), "typing")
        with pytest.raises(ValueError, match="unsaved edits on the map"):
            session.delete_pick(KEY1, fid)
        assert [r.fid for r in layers.pick_rows([fid])] == [fid]  # still on disk
    finally:
        layer.rollBack()


def test_delete_pick_goes_ahead_while_another_pick_has_unsaved_edits(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=10)
    session.add_pick(KEY1, 40, 20.0)
    (fid_a, _), (fid_b, _) = session.picks_with_ids(KEY1)
    layer = layers.layers["picks"]
    layer.startEditing()
    try:
        layer.changeAttributeValue(fid_a, layer.fields().indexOf("note"), "typing")
        session.delete_pick(KEY1, fid_b)
        assert layers.pick_rows([fid_b]) == []
    finally:
        layer.rollBack()


def test_undo_after_a_delete_puts_the_pick_back_exactly(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    fid = _only_fid(session)
    layer = layers.layers["picks"]
    _set(layer, fid, note="kept", feature_id="s1")
    before = _fields_of(layer, next(layer.getFeatures()))
    session.delete_pick(KEY1, fid)
    seen = []
    session.picks_changed.connect(lambda: seen.append(1))

    assert session.undo_pick() == f"Put back the pick at trace 30, 20.0 ns on {KEY1}."
    [row] = list(layer.getFeatures())
    assert _fields_of(layer, row) == before and seen == [1]


def test_undo_after_a_pick_removes_it(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    assert session.undo_pick() == f"Removed the pick at trace 30, 20.0 ns on {KEY1}."
    assert session.picks_for(KEY1) == []
    assert session.undo_pick() == NOTHING


def test_undo_goes_newest_first(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=10)
    session.add_pick(KEY1, 40, 20.0)
    session.undo_pick()
    assert [p.trace for p in session.picks_for(KEY1)] == [10]


def test_undo_walks_back_through_a_delete_to_the_original_add(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    session.delete_pick(KEY1, _only_fid(session))
    session.undo_pick()  # back, under a new fid
    assert len(session.picks_for(KEY1)) == 1
    assert session.undo_pick().startswith("Removed the pick")  # follows the new fid
    assert session.picks_for(KEY1) == []


def test_undo_leaves_a_pick_that_gained_a_note_and_drops_the_entry(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    _set(layers.layers["picks"], _only_fid(session), note="a reflector")
    assert session.undo_pick() == (
        f"The pick at trace 30, 20.0 ns on {KEY1} has been changed since it was made, "
        f"so it was left in place; right-click it to delete it."
    )
    assert len(session.picks_for(KEY1)) == 1
    assert session.undo_pick() == NOTHING


def test_undo_leaves_a_pick_added_to_a_surface(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    _set(layers.layers["picks"], _only_fid(session), feature_id="s1")
    assert "has been changed since it was made" in session.undo_pick()
    assert len(session.picks_for(KEY1)) == 1


def test_undo_leaves_a_pick_with_unsaved_map_edits(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session)
    fid = _only_fid(session)
    layer = layers.layers["picks"]
    layer.startEditing()
    try:
        layer.changeAttributeValue(fid, layer.fields().indexOf("note"), "typing")
        assert "has been changed since it was made" in session.undo_pick()
        assert [r.fid for r in layers.pick_rows([fid])] == [fid]
    finally:
        layer.rollBack()


def test_undo_of_a_pick_removed_on_the_map_says_so(populated):  # noqa: F811
    session, layers, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    assert layers.layers["picks"].dataProvider().deleteFeatures([_only_fid(session)])
    assert session.undo_pick() == (
        f"The pick at trace 30, 20.0 ns on {KEY1} was already removed; nothing to undo for it."
    )


def test_undo_acts_on_another_line_and_names_it(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session, trace=30, time_ns=20.0)
    session.open_line(KEY2)
    assert session.undo_pick() == f"Removed the pick at trace 30, 20.0 ns on {KEY1}."
    assert session.picks_for(KEY1) == []


def test_nothing_to_undo_on_a_fresh_site(populated):  # noqa: F811
    session, _, _ = populated
    assert session.undo_pick() == NOTHING


def test_closing_the_site_clears_the_history(populated):  # noqa: F811
    session, _, _ = populated
    _loaded_pick(session)
    path = session.json_path
    session.save()
    session.close_site()
    session.open_site(path)
    assert session.undo_pick() == NOTHING
    assert len(session.picks_for(KEY1)) == 1
