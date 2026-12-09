from __future__ import annotations

import dataclasses
import json

import pytest
from nsgeo.geometry import Grid, GridPlacement, TrackFix, TrackPlacement
from nsgeo_qgis.line_edit import (
    CHANGED_ELSEWHERE,
    EditOutcome,
    GridEditReport,
    LineEdit,
    Skipped,
    TrackEdit,
    edge_inset,
    fit_scale,
    followed_length,
    is_fitted,
    length_along,
    placement_note,
    put_back,
    same_placement,
    span_m,
    start_at_inset,
    width_across,
)
from plugin_testing import SUNNYSIDE, needs_sunnyside

GRID = Grid("A", (0.0, 0.0), 0.0, 10.0, 15.0, "EPSG:32616", 0.5)  # 10 m in x, 15 m in y
GB = Grid("B", (50.0, 0.0), 0.0, 8.0, 9.0, "EPSG:32616", 0.5)
FRAMES = {"A": GRID, "B": GB}
FWD = GridPlacement("A", "y", 0.25, 0.0, 1, "line 1")
REV = GridPlacement("A", "y", 0.75, 15.0, -1, "line 2")
STALE = GridPlacement("A", "y", 3.75, 16.0, -1, "line 8")  # Grid 5's case
XREV = GridPlacement("A", "x", 2.0, 9.5, -1, "x 1")


def test_the_inset_is_measured_from_the_edge_the_line_starts_at():
    assert edge_inset(FWD, 15.0) == 0.0 and edge_inset(REV, 15.0) == 0.0
    assert edge_inset(STALE, 15.0) == pytest.approx(-1.0)
    assert start_at_inset(-1, 0.2, 15.0) == pytest.approx(14.8)
    assert (length_along(GRID, "y"), width_across(GRID, "y")) == (15.0, 10.0)
    assert (length_along(GRID, "x"), width_across(GRID, "x")) == (10.0, 15.0)


def test_a_length_change_moves_reversed_lines_with_the_far_edge_only():
    at16 = dataclasses.replace(REV, start_along=16.0)
    assert followed_length(at16, 16.0, 15.0).start_along == pytest.approx(15.0)
    assert followed_length(FWD, 16.0, 15.0) == FWD
    assert followed_length(STALE, 15.0, 14.0).start_along == pytest.approx(15.0)  # keeps its 1 m


def test_flip_sends_start_to_the_other_edge_keeping_the_inset():
    p = LineEdit("k", dataclasses.replace(FWD, start_along=0.2)).flipped(FRAMES).placed(FRAMES)
    assert (p.direction, p.start_along) == (-1, pytest.approx(14.8))
    q = LineEdit("k", XREV).flipped(FRAMES).placed(FRAMES)
    assert (q.direction, q.start_along) == (1, pytest.approx(0.5))  # x lines use size_x


def test_flipping_twice_is_no_change_at_all():
    seen = dataclasses.replace(FWD, start_along=0.3)
    e = LineEdit("k", seen).flipped(FRAMES).flipped(FRAMES)
    assert not e.changes(FRAMES) and same_placement(e.placed(FRAMES), seen)
    assert not LineEdit("k", REV).moved_to("B", FRAMES).moved_to("A", FRAMES).changes(FRAMES)


def test_snap_puts_each_line_at_its_own_edge():
    assert LineEdit("k", STALE).snapped().placed(FRAMES).start_along == 15.0
    assert (
        LineEdit("k", dataclasses.replace(FWD, start_along=0.4))
        .snapped()
        .placed(FRAMES)
        .start_along
        == 0.0
    )
    assert LineEdit("k", XREV).snapped().placed(FRAMES).start_along == 10.0


def test_a_move_keeps_the_inset_against_the_new_grids_length():
    assert LineEdit("k", REV, grid_id="B").placed(FRAMES) == GridPlacement(
        "B", "y", 0.75, 9.0, -1, "line 2"
    )
    moved = LineEdit("k", REV, start_along=14.5).moved_to("B", FRAMES)
    assert moved.placed(FRAMES).start_along == pytest.approx(8.5)


def test_an_inset_start_is_worked_out_against_the_length_when_applied():
    e = LineEdit("k", FWD).flipped(FRAMES)
    assert e.placed({"A": dataclasses.replace(GRID, size_y=20.0)}).start_along == 20.0


def test_shift_moves_the_offset_and_placed_names_a_missing_grid():
    assert LineEdit("k", REV).shifted(0.5, FRAMES).placed(FRAMES).offset == pytest.approx(1.25)
    with pytest.raises(KeyError):
        LineEdit("k", REV, grid_id="Z").placed(FRAMES)


def test_the_note_judges_only_the_start_and_the_offset():
    assert placement_note(STALE, GRID) == "starts 1.00 m past the far edge"
    inside = placement_note(dataclasses.replace(FWD, start_along=0.4), GRID)
    assert inside == "starts 0.40 m inside the near edge"
    assert placement_note(dataclasses.replace(FWD, start_along=0.04), GRID) == ""
    wide = placement_note(dataclasses.replace(REV, offset=10.3), GRID)
    assert wide == "offset 10.30 m is outside the grid's 10.00 m width"
    assert placement_note(REV, GRID) == ""


def test_the_messages_say_what_changed_and_name_what_was_left_alone():
    out = EditOutcome(changed=("a", "b"), skipped=(Skipped("c", "line 8", CHANGED_ELSEWHERE),))
    assert out.message() == (
        "changed 2 line(s); line 8 changed elsewhere while the table was open, "
        "so it was left as it is"
    )
    assert EditOutcome().message() == "nothing changed"
    assert (
        EditOutcome(changed=("a",), reordered=True).message()
        == "changed 1 line(s) and reordered the lines"
    )
    assert GridEditReport("Grid5", moved=(("y", 15.0, 15),)).message() == (
        "Grid5 is now 15.00 m along y; its 15 reversed line(s) moved with the far edge."
    )
    assert GridEditReport("A").message() == ""


@needs_sunnyside
def test_on_sunnyside_the_note_flags_exactly_grid5s_reversed_lines():
    data = json.loads(SUNNYSIDE.read_text())
    grids = {
        g["id"]: Grid(
            g["id"],
            tuple(g["origin"]),
            g["azimuth"],
            g["size_x"],
            g["size_y"],
            g["crs"],
            g["default_spacing"],
        )
        for g in data["grids"]
    }
    rows = []
    for line in data["lines"]:
        p = GridPlacement(**{k: v for k, v in line["placement"].items() if k != "type"})
        rows.append((p.grid_id, p.label, placement_note(p, grids[p.grid_id])))
    assert len(rows) == 210
    flagged = [r for r in rows if r[2]]
    assert len(flagged) == 15
    assert {r[0] for r in flagged} == {"Grid5"}
    assert {r[2] for r in flagged} == {"starts 1.00 m past the far edge"}


def test_fit_puts_both_ends_on_the_edges_whichever_way_the_line_runs():
    span = 15.5  # a line that read 0.5 m long on the 15 m grid
    for seen in (dataclasses.replace(FWD, start_along=0.3), REV):
        p = LineEdit("k", seen).fitted(span).placed(FRAMES)
        first, last = p.start_along, p.start_along + p.direction * p.scale * span
        assert sorted([first, last]) == [pytest.approx(0.0), pytest.approx(15.0)]
    assert span_m(931, 60.0) == pytest.approx(15.5) and span_m(1, 60.0) == 0.0
    assert span_m(100, 0.0) == 0.0
    with pytest.raises(ValueError):
        LineEdit("k", FWD).fitted(0.0)
    with pytest.raises(ValueError):
        fit_scale(0.0, 15.0)


def test_flip_and_move_keep_scale_and_shift_and_a_pending_fit_refits():
    seen = dataclasses.replace(FWD, scale=1.02, travel_shift=0.24)
    flipped = LineEdit("k", seen).flipped(FRAMES).placed(FRAMES)
    assert (flipped.scale, flipped.travel_shift) == (1.02, 0.24)
    typed = LineEdit("k", seen).moved_to("B", FRAMES).placed(FRAMES)  # GB is 9 m along y
    assert typed.scale == 1.02
    fitted = LineEdit("k", seen).fitted(15.5).moved_to("B", FRAMES).placed(FRAMES)
    assert fitted.scale == pytest.approx(9.0 / 15.5) and fitted.travel_shift == 0.24


def test_setting_the_values_a_line_already_has_is_no_change():
    e = LineEdit("k", REV, scale=1.0, travel_shift=0.0)
    assert not e.changes(FRAMES)
    assert LineEdit("k", REV, travel_shift=0.1).changes(FRAMES)
    assert not same_placement(REV, dataclasses.replace(REV, scale=1.001))


def test_a_scale_far_from_one_is_noted():
    assert placement_note(dataclasses.replace(FWD, scale=1.45), GRID) == (
        "scale ×1.450 stretches it by 45%"
    )
    assert placement_note(dataclasses.replace(FWD, scale=0.7), GRID) == (
        "scale ×0.700 compresses it by 30%"
    )
    assert placement_note(dataclasses.replace(FWD, scale=1.19), GRID) == ""
    assert placement_note(dataclasses.replace(FWD, travel_shift=3.0), GRID) == ""  # call 4


def test_a_fitted_line_is_fitted_again_when_its_grid_changes_length():
    span = 15.5
    fitted_rev = dataclasses.replace(REV, scale=15.0 / span)
    assert is_fitted(fitted_rev, span, 15.0)
    again = followed_length(fitted_rev, 15.0, 16.0, span)
    assert (again.start_along, again.scale) == (pytest.approx(16.0), pytest.approx(16.0 / span))
    typed = dataclasses.replace(FWD, scale=1.02)  # ends at 15.81, not on the edge
    assert not is_fitted(typed, span, 15.0) and followed_length(typed, 15.0, 16.0, span) == typed
    as_recorded = dataclasses.replace(FWD)  # scale 1 is never "fitted"
    assert not is_fitted(as_recorded, 15.0, 15.0)
    shifted = dataclasses.replace(fitted_rev, travel_shift=0.3)  # call 4: ends judged unshifted
    assert is_fitted(shifted, span, 15.0)


def test_the_length_report_counts_refitted_lines():
    both = GridEditReport("F", moved=(("y", 11.0, 1),), refitted=(("y", 11.0, 2),))
    assert both.message() == (
        "F is now 11.00 m along y; its 1 reversed line(s) moved with the far edge, "
        "and its 2 fitted line(s) were fitted to the new length."
    )
    assert GridEditReport("F", refitted=(("y", 11.0, 2),)).message() == (
        "F is now 11.00 m along y; its 2 fitted line(s) were fitted to the new length."
    )


# ---- M17b: a GPS line's edit --------------------------------------------------------


def _track(grid_id=None):
    fixes = tuple(
        TrackFix(trace=t, x=500000.0, y=5000000.0 + t * 0.1, lat=45.2, lon=10.5) for t in (0, 100)
    )
    return TrackPlacement(fixes, "EPSG:32616", grid_id=grid_id, label="t")


def test_a_track_edit_with_nothing_set_places_the_line_as_seen():
    seen = _track("A")
    edit = TrackEdit("k", seen)
    assert edit.placed(FRAMES) == seen
    assert not edit.changes(FRAMES)


def test_a_track_edit_moves_only_the_grid_and_never_the_fixes():
    seen = _track()
    placed = TrackEdit("k", seen, grid_id="B").placed(FRAMES)
    assert placed == dataclasses.replace(seen, grid_id="B")
    assert placed.fixes == seen.fixes
    assert TrackEdit("k", seen).moved_to("B", FRAMES) == TrackEdit("k", seen, grid_id="B")
    assert TrackEdit("k", seen, grid_id="B").changes(FRAMES)


def test_a_track_edit_into_a_grid_not_in_frames_raises_key_error():
    with pytest.raises(KeyError):
        TrackEdit("k", _track(), grid_id="Z").placed(FRAMES)
    with pytest.raises(KeyError):
        TrackEdit("k", _track()).moved_to("Z", FRAMES)


def test_a_track_edit_applies_travel_shift_and_label():
    placed = TrackEdit("k", _track("A"), travel_shift=0.3, label="x").placed(FRAMES)
    assert (placed.travel_shift, placed.label, placed.grid_id) == (0.3, "x", "A")
    assert TrackEdit("k", _track("A"), travel_shift=0.3).changes(FRAMES)


# ---- #299: putting a line back ----------------------------------------------------

_BEFORE = dataclasses.replace(FWD, start_along=0.3, label="line 1")


def _label_change(e):
    return dataclasses.replace(e, label="x")


def _destagger_change(e):
    return dataclasses.replace(e, travel_shift=0.4)


def _everything(e):
    e = e.flipped(FRAMES).moved_to("B", FRAMES).fitted(12.0).shifted(0.5, FRAMES)
    return dataclasses.replace(e, label="x", travel_shift=0.4)


@pytest.mark.parametrize(
    "make",
    [
        lambda e: e.flipped(FRAMES),
        lambda e: e.moved_to("B", FRAMES),
        lambda e: e.fitted(12.0),
        lambda e: e.shifted(0.5, FRAMES),
        _label_change,
        _destagger_change,
        _everything,
    ],
)
def test_put_back_undoes_each_kind_of_edit(make):
    before = _BEFORE
    after = make(LineEdit("k", before)).placed(FRAMES)
    assert put_back("k", after, before).placed(FRAMES) == before


def test_put_back_clears_a_label_the_line_never_had():
    before = dataclasses.replace(_BEFORE, label=None)
    after = LineEdit("k", before, label="x").placed(FRAMES)
    assert after.label == "x"
    assert put_back("k", after, before).placed(FRAMES).label is None


def test_put_back_undoes_a_gps_lines_grid_label_destagger_spacing_and_smoothing():
    before = dataclasses.replace(_track("A"), anchor_on="all")
    after = TrackEdit(
        "k", before, label="x", grid_id="B", travel_shift=0.6, smooth_m=2.0, even=not before.even
    ).placed(FRAMES)
    assert after != before
    assert put_back("k", after, before).placed(FRAMES) == before
    unlabelled = dataclasses.replace(before, label=None)
    labelled = TrackEdit("k", unlabelled, label="x").placed(FRAMES)
    assert put_back("k", labelled, unlabelled).placed(FRAMES).label is None


def test_put_back_message():
    out = EditOutcome(changed=("a", "b"))
    assert out.put_back_message() == "put 2 lines back as they were when Edit lines opened"
    one = EditOutcome(changed=("a",), skipped=(Skipped("c", "L1", CHANGED_ELSEWHERE),))
    assert one.put_back_message() == (
        "put 1 line back as they were when Edit lines opened"
        "; L1 changed elsewhere while the table was open, so it was left as it is"
    )
    assert EditOutcome().put_back_message() == "nothing needed putting back"
    both = EditOutcome(changed=("a", "b"), reordered=True)
    assert both.put_back_message() == (
        "put 2 lines and the order back as they were when Edit lines opened"
    )
    one_and_order = EditOutcome(changed=("a",), reordered=True)
    assert one_and_order.put_back_message() == (
        "put 1 line and the order back as they were when Edit lines opened"
    )
    order = EditOutcome(reordered=True, skipped=(Skipped("c", "L1", CHANGED_ELSEWHERE),))
    assert order.put_back_message() == (
        "put the order back as it was when Edit lines opened"
        "; L1 changed elsewhere while the table was open, so it was left as it is"
    )
