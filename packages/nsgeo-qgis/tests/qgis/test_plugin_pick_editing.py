"""Deleting and undoing picks from the profile (#36).

The store's provider-level operations (fids, take a row out, put it back), the
session's delete and undo history, and the profile gesture wired end to end.
"""

from __future__ import annotations

import dataclasses

import pytest
from test_plugin_layers import KEY1, _loaded_pick, populated  # noqa: F401 -- a fixture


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
