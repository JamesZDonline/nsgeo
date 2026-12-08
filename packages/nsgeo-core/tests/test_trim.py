from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.model.trim import (
    Trim,
    add_trim,
    add_trim_pieces,
    clip_trims,
    kept_index,
    mostly_covered,
    move_trim,
)

from tests.synthetic import write_dzt


def test_add_trim_clips_an_overlap_off_the_new_row():
    assert add_trim((Trim(10, 20),), Trim(15, 30)) == (Trim(10, 20), Trim(21, 30))


def test_add_trim_wholly_inside_changes_nothing():
    existing = (Trim(10, 20),)
    assert add_trim(existing, Trim(12, 18)) == existing


def test_add_trim_split_keeps_the_longer_part():
    assert add_trim((Trim(10, 12),), Trim(0, 40)) == (Trim(10, 12), Trim(13, 40))


def test_add_trim_pieces_keeps_every_side_of_a_split():
    yours = Trim(20, 24, "yours")
    got = add_trim_pieces((yours,), Trim(10, 40, "spin", "why"))
    assert got == (Trim(10, 19, "spin", "why"), yours, Trim(25, 40, "spin", "why"))


def test_add_trim_pieces_across_two_trims_makes_three_pieces():
    existing = (Trim(5, 6), Trim(10, 12))
    got = add_trim_pieces(existing, Trim(0, 20))
    assert got == (Trim(0, 4), Trim(5, 6), Trim(7, 9), Trim(10, 12), Trim(13, 20))


def test_add_trim_pieces_is_add_trim_without_a_split():
    existing = (Trim(10, 20),)
    assert add_trim_pieces(existing, Trim(15, 30)) == add_trim(existing, Trim(15, 30))
    assert add_trim_pieces(existing, Trim(12, 18)) == existing
    assert add_trim_pieces((), Trim(3, 4)) == (Trim(3, 4),)


def test_move_trim_stops_at_a_neighbour():
    out = move_trim((Trim(0, 5), Trim(10, 20)), 1, 3, 20)
    assert out[1] == Trim(6, 20)


def test_kept_index_skips_trimmed():
    assert kept_index(10, (Trim(2, 4),)).tolist() == [0, 1, 5, 6, 7, 8, 9]
    assert kept_index(3, (Trim(0, 2),)).size == 0


def test_clip_trims_to_a_shorter_file():
    assert clip_trims((Trim(5, 15), Trim(20, 30)), 12) == ((Trim(5, 11),), 1)


def test_mostly_covered():
    assert mostly_covered(10, 19, (Trim(10, 15),)) is True
    assert mostly_covered(10, 19, (Trim(10, 14),)) is False


def test_trim_rejects_bad_ranges():
    for args, kwargs in [((5, 4), {}), ((-1, 2), {}), ((0, 1), {"kind": "x"})]:
        with pytest.raises(ValueError):
            Trim(*args, **kwargs)


def test_trim_dict_round_trip_and_reason_only_when_set():
    assert Trim(1, 2).to_dict() == {"first": 1, "last": 2, "kind": "yours"}
    t = Trim(1, 2, "spin", "filler")
    assert Trim.from_dict(t.to_dict()) == t
    assert t.n == 2


def test_line_replace_keeps_trims(tmp_path):
    p = tmp_path / "L0.DZT"
    write_dzt(p, np.zeros((512, 30), dtype=np.int32))
    placement = GridPlacement(grid_id="G1", axis="y", offset=0.0, start_along=0.0)
    line = dataclasses.replace(
        Line.open(p, placement), trims=(Trim(2, 4),), kept=(Trim(8, 9, "spin"),)
    )
    moved = dataclasses.replace(line, placement=dataclasses.replace(placement, offset=1.0))
    assert moved.trims == (Trim(2, 4),)
    assert moved.kept == (Trim(8, 9, "spin"),)
    idx = moved.kept_index()
    assert idx.size == 27
    assert moved.distance_along_kept().shape == idx.shape


def test_mostly_covered_counts_overlapping_rows_once():
    rows = (Trim(0, 5, "spin"), Trim(3, 8, "spin"))
    assert mostly_covered(0, 19, rows) is False
    assert mostly_covered(0, 15, rows) is True


def test_trace_local_kept_is_the_grid_metres_of_the_kept_traces(tmp_path):
    p = tmp_path / "L0.DZT"
    write_dzt(p, np.zeros((512, 30), dtype=np.int32), traces_per_metre=10.0)
    placement = GridPlacement(grid_id="G1", axis="y", offset=1.5)
    line = dataclasses.replace(Line.open(p, placement), trims=(Trim(2, 4),))
    local = line.trace_local_kept()
    assert local is not None
    np.testing.assert_array_equal(local, placement.local(30, 10.0)[line.kept_index()])


def test_trace_local_kept_is_none_for_a_line_placed_by_gps(tmp_path):
    from nsgeo.geometry.track import TrackFix, TrackPlacement

    p = tmp_path / "L0.DZT"
    write_dzt(p, np.zeros((512, 30), dtype=np.int32), traces_per_metre=10.0)
    fixes = tuple(
        TrackFix(trace=t, x=float(t), y=0.0, lat=45.2, lon=10.5, quality=4) for t in (0, 29)
    )
    line = Line.open(p, TrackPlacement(fixes=fixes, crs="LOCAL"))
    assert line.trace_local_kept() is None
