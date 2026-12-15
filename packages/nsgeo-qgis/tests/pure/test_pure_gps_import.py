"""Planning an Import GPS lines table without Qt or qgis (M17a Task 4, #134)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from nsgeo.geometry import ANCHOR_ALL, ANCHOR_RTK, END_LIMIT_M, Grid, GridPlacement, TrackPlacement
from nsgeo_qgis.gps_import import (
    ALREADY_IN_SITE,
    LOST_RTK,
    NO_GPS_FORMAT,
    OUTSIDE,
    OUTSIDE_CRS,
    PLACE_FIXES,
    PLACE_GRID,
    count_with_gps,
    first_fixed_lonlat,
    handed_on,
    import_messages,
    place_by_defaults,
    plan_gps_rows,
    rtk_survey,
    shifted_lines,
    with_grid,
    with_place_by,
)
from plugin_testing import (
    synthetic_dt1,
    synthetic_dzt,
    synthetic_gps_dzt,
    synthetic_gps_mala,
    synthetic_gps_segy,
    synthetic_mala,
    synthetic_mala_pair,
    synthetic_segy,
)
from tests.dzg_data import local_xy, write_dzg
from tests.mala_data import write_cor

LAT0, LON0 = 45.2, 10.5
TO_XY = local_xy(LAT0, LON0)
CRS = "EPSG:32632"
M_PER_DEG = 6_371_000.0 * 3.141592653589793 / 180.0


def fix(trace: int, quality: int = 4) -> tuple[int, float, float, int]:
    """A fix on a line walked due north at 0.1 m a trace."""
    return (trace, LAT0 + trace * 0.1 / M_PER_DEG, LON0, quality)


def never(_: Path) -> bool:
    return False


def always(_lon: float, _lat: float) -> bool:
    return True


def plan(paths, taken=never, usable=always):
    return plan_gps_rows(paths, TO_XY, CRS, taken, usable)


def make(folder: Path, name: str, qualities: dict[int, int] | None = None, **kw) -> Path:
    """A 200-trace line at 10 traces a metre with fixes at 25, 75, 125, 175."""
    q = {25: 4, 75: 4, 125: 4, 175: 4, **(qualities or {})}
    return synthetic_gps_dzt(
        folder, name, [fix(t, q[t]) for t in sorted(q)], traces_per_metre=10.0, **kw
    )


def test_a_ready_row_carries_its_line_counts_bridges_and_ends(tmp_path):
    path = make(tmp_path, "FILE__001.DZT", {75: 5})
    (row,) = plan([path])
    assert row.refusal is None
    assert row.path == path
    assert row.n_traces == 200
    assert (row.n_fixes, row.n_fixed) == (4, 3)
    assert row.line is not None and row.line.n_traces == 200
    placement = row.line.placement
    assert isinstance(placement, TrackPlacement)
    assert placement.crs == CRS and placement.label == "FILE__001"
    assert placement.travel_shift == 0.0
    (bridge,) = row.bridges
    assert (bridge.first_trace, bridge.last_trace) == (25, 125)
    assert bridge.metres == pytest.approx(10.0, abs=0.01)
    assert row.without_rtk_m == pytest.approx(10.0, abs=0.01)
    assert row.end_runs == pytest.approx((2.5, 2.4), abs=0.01)


def test_a_row_with_no_bridge_has_none_without_rtk(tmp_path):
    (row,) = plan([make(tmp_path, "FILE__001.DZT")])
    assert row.bridges == () and row.without_rtk_m == 0.0


def test_rows_that_cannot_be_placed_are_refused_with_their_reason(tmp_path):
    bare = synthetic_dzt(tmp_path, "FILE__001.DZT")
    none = make(tmp_path, "FILE__002.DZT", {25: 1, 75: 1, 125: 1, 175: 1})
    one = make(tmp_path, "FILE__003.DZT", {25: 1, 75: 4, 125: 1, 175: 1})
    falling = synthetic_gps_dzt(
        tmp_path, "FILE__004.DZT", [fix(50), fix(25), fix(75)], traces_per_metre=10.0
    )
    rows = plan([bare, none, one, falling])
    assert rows[0].refusal == "no DZG beside it"
    # Fewer than two RTK fixes no longer refuse the line: it is placed on all
    # its fixes (radar formats spec §16).
    for r in rows[1:3]:
        assert r.refusal is None and r.line is not None
        assert r.line.placement.anchor_on == "all"
    assert rows[3].refusal is not None
    assert rows[3].refusal.startswith("could not read it: ")
    assert "trace numbers must rise" in rows[3].refusal
    for r in (rows[0], rows[3]):
        assert r.line is None
        assert r.bridges == () and r.end_runs == (0.0, 0.0)
    assert rows[0].n_traces == 60  # the DZT itself read fine
    assert (rows[1].n_fixes, rows[1].n_fixed) == (4, 0)


def test_an_unreadable_dzt_is_refused_not_raised(tmp_path):
    junk = tmp_path / "FILE__001.DZT"
    junk.write_bytes(b"not a radar file")
    (row,) = plan([junk])
    assert row.line is None and row.n_traces is None
    assert row.refusal is not None and row.refusal.startswith("could not read it: ")


def test_a_file_already_in_the_site_is_refused_with_how_to_switch(tmp_path):
    path = make(tmp_path, "FILE__001.DZT")
    (row,) = plan([path], taken=lambda p: p == path)
    assert row.refusal == "already in the site"
    assert row.line is None
    # planned, then refused: its counts and ends are still there
    assert (row.n_traces, row.n_fixes, row.n_fixed) == (200, 4, 4)
    assert row.end_runs == pytest.approx((2.5, 2.4), abs=0.01)


def test_a_file_outside_the_site_crs_is_refused(tmp_path):
    path = make(tmp_path, "FILE__001.DZT")
    seen: list[tuple[float, float]] = []

    def usable(lon: float, lat: float) -> bool:
        seen.append((lon, lat))
        return False

    (row,) = plan([path], usable=usable)
    assert row.refusal == f"outside what {CRS} can place"
    assert row.line is None
    # asked at the line's own first RTK-fixed position
    assert seen == [pytest.approx((LON0, LAT0 + 25 * 0.1 / M_PER_DEG))]


def test_rows_come_back_in_the_order_the_paths_were_given(tmp_path):
    a = make(tmp_path, "FILE__002.DZT")
    b = make(tmp_path, "FILE__001.DZT")
    assert [r.path for r in plan([a, b])] == [a, b]


def test_first_fixed_lonlat_is_the_first_rtk_fix_of_the_dzg_beside_the_dzt(tmp_path):
    path = make(tmp_path, "FILE__001.DZT")
    # a non-RTK fix before the first RTK one is not it
    write_dzg(path.with_suffix(".DZG"), [fix(10, 1), fix(25), fix(75)])
    lon, lat = first_fixed_lonlat(path)
    assert lon == pytest.approx(LON0, abs=1e-6)
    assert lat == pytest.approx(LAT0 + 25 * 0.1 / M_PER_DEG, abs=1e-6)


def test_first_fixed_lonlat_is_none_when_there_is_nothing_to_read(tmp_path):
    assert first_fixed_lonlat(synthetic_dzt(tmp_path, "FILE__001.DZT")) is None
    assert first_fixed_lonlat(tmp_path / "missing.DZT") is None
    # A log with no RTK fix is placed on its fixes now (radar formats spec §16),
    # so its first fix is where the line starts.
    none = make(tmp_path, "FILE__002.DZT", {25: 1, 75: 1, 125: 1, 175: 1})
    assert first_fixed_lonlat(none) == pytest.approx((fix(25)[2], fix(25)[1]))


def test_shifted_lines_sets_the_shift_on_ready_rows_only(tmp_path):
    ok = make(tmp_path, "FILE__001.DZT")
    bad = synthetic_dzt(tmp_path, "FILE__002.DZT")
    ok2 = make(tmp_path, "FILE__003.DZT")
    rows = plan([ok, bad, ok2])
    lines = shifted_lines(rows, 0.24)
    assert [ln.path for ln in lines] == [ok, ok2]
    assert all(isinstance(ln.placement, TrackPlacement) for ln in lines)
    assert [ln.placement.travel_shift for ln in lines] == [0.24, 0.24]
    assert rows[0].line is not None and rows[0].line.placement.travel_shift == 0.0  # untouched


def test_import_messages_follow_the_copy_in_order(tmp_path):
    bridged = make(tmp_path, "FILE__001.DZT", {75: 5})  # start 2.5 m, end 2.4 m, one bridge
    bare = synthetic_dzt(tmp_path, "FILE__002.DZT")
    rows = plan([bridged, bare])
    assert END_LIMIT_M == 2.0
    assert import_messages(rows, 1, into="G1", gid="G1") == [
        "imported 1 GPS line(s) into G1",
        "FILE__001.DZT: 10.0 m without an RTK fix, traces 25–125",
        "FILE__001.DZT: its start runs 2.5 m before the first RTK fix",
        "FILE__001.DZT: its end runs 2.4 m past the last RTK fix",
        "not imported: FILE__002.DZT (no DZG beside it)",
    ]


def test_an_end_run_within_the_limit_is_not_reported(tmp_path):
    path = synthetic_gps_dzt(
        tmp_path,
        "FILE__001.DZT",
        [fix(15), fix(185)],  # 1.5 m before, 1.4 m after
        traces_per_metre=10.0,
    )
    rows = plan([path])
    assert import_messages(rows, 1, into="G1", gid="G1") == ["imported 1 GPS line(s) into G1"]


def test_a_dzg_naming_a_trace_beyond_its_dzt_is_refused(tmp_path):
    # A DZG that belongs to another, longer file: a fix at trace 250 of 200.
    path = synthetic_gps_dzt(
        tmp_path,
        "FILE__001.DZT",
        [fix(25), fix(125), fix(250)],
        traces_per_metre=10.0,
    )
    (row,) = plan([path])
    assert row.line is None
    assert row.refusal is not None and row.refusal.startswith("could not read it: ")
    assert "names trace 250" in row.refusal and "200 traces" in row.refusal


def test_the_crs_is_asked_before_anything_is_projected(tmp_path):
    path = make(tmp_path, "FILE__001.DZT")

    def failing_to_xy(lon, lat):
        import numpy as np

        return np.full(len(lon), np.nan), np.full(len(lat), np.nan)

    (row,) = plan_gps_rows([path], failing_to_xy, CRS, never, lambda lon, lat: False)
    assert row.refusal == f"outside what {CRS} can place"


def test_count_with_gps_counts_the_files_whose_log_has_two_positions(tmp_path):
    with_fix = make(tmp_path, "FILE__001.DZT")
    float_only = synthetic_gps_dzt(
        tmp_path, "FILE__002.DZT", [fix(t, 5) for t in (25, 75)], traces_per_metre=10.0
    )
    bare = synthetic_dzt(tmp_path, "FILE__003.DZT")
    # A float-only log places now (§16), so it counts.
    assert count_with_gps([with_fix, float_only, bare]) == 2
    assert count_with_gps([with_fix, make(tmp_path, "FILE__004.DZT")]) == 2
    assert count_with_gps([]) == 0


def _grid_around(rows, gid="G1", pad=0.0, north=None):
    """A grid whose frame covers the rows' tracks (south-west corner at their
    minimum), `north` metres long when given."""
    import numpy as np

    pts = np.vstack([r.line.trace_coords({}) for r in rows if r.line is not None])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    length = (hi[1] - lo[1]) if north is None else north
    return Grid(gid, (lo[0] - pad, lo[1]), 0.0, hi[0] - lo[0] + 2 * pad + 1.0, length, CRS, 0.5)


def test_with_grid_refuses_a_line_wholly_outside_and_reports_metres_past_the_end(tmp_path):
    inside = make(tmp_path, "FILE__001.DZT")
    rows = plan([inside])
    ys = rows[0].line.trace_coords({})[:, 1]
    full = float(ys.max() - ys.min())
    grid = _grid_around(rows, north=full - 3.0)  # the line runs 3 m past the grid's end
    kept, outside = with_grid(rows, grid)
    assert kept[0].refusal is None
    assert outside[inside] == pytest.approx(3.0, abs=0.2)

    far = Grid("G2", (grid.origin[0] + 500.0, grid.origin[1]), 0.0, 5.0, 40.0, CRS, 0.5)
    kept, outside = with_grid(rows, far)
    assert kept[0].refusal == OUTSIDE.format(gid="G2") == "outside G2"
    assert kept[0].line is None and outside == {}


def test_with_grid_leaves_refused_rows_alone(tmp_path):
    ok = make(tmp_path, "FILE__001.DZT")
    bare = synthetic_dzt(tmp_path, "FILE__002.DZT")
    rows = plan([ok, bare])
    kept, outside = with_grid(rows, _grid_around(rows[:1]))
    assert kept[1] is rows[1] and set(outside) == {ok}


def test_shifted_lines_can_set_the_grid(tmp_path):
    rows = plan([make(tmp_path, "FILE__001.DZT")])
    (line,) = shifted_lines(rows, 0.1, grid_id="G1")
    assert line.placement.grid_id == "G1" and line.placement.travel_shift == 0.1
    assert rows[0].line.placement.grid_id is None


def test_import_messages_name_a_new_grid_list_outside_metres_and_skip_handed_on(tmp_path):
    ok = make(tmp_path, "FILE__001.DZT")
    bare = synthetic_dzt(tmp_path, "FILE__002.DZT")
    other = synthetic_dzt(tmp_path, "FILE__003.DZT")
    rows = plan([ok, bare, other])
    into = "new grid G4 (4.0 × 20.0 m, spacing 0.50 m)"
    assert import_messages(rows, 1, into=into, gid="G4", outside={ok: 3.04}, handed_on=[bare]) == [
        "imported 1 GPS line(s) into new grid G4 (4.0 × 20.0 m, spacing 0.50 m)",
        "FILE__001.DZT: its start runs 2.5 m before the first RTK fix",
        "FILE__001.DZT: its end runs 2.4 m past the last RTK fix",
        "FILE__001.DZT: 3.0 m lies outside G4 and is left out of its slices",
        "not imported: FILE__003.DZT (no DZG beside it)",
    ]
    # an existing grid, and a stretch under 0.05 m is not worth a line
    assert import_messages(rows[:1], 1, into="G1", gid="G1", outside={ok: 0.04})[-1].startswith(
        "FILE__001"
    )
    assert "outside" not in " ".join(
        import_messages(rows[:1], 1, into="G1", gid="G1", outside={ok: 0.04})
    )
    assert "outside G1" in import_messages(rows[:1], 1, into="G1", gid="G1", outside={ok: 1.0})[-1]


def test_the_outside_warning_names_the_grid_whatever_its_name_looks_like(tmp_path):
    ok = make(tmp_path, "FILE__001.DZT")
    rows = plan([ok])
    into = "new grid North field (4.0 × 20.0 m, spacing 0.50 m)"
    out = import_messages(rows, 1, into=into, gid="North field", outside={ok: 2.0})
    assert out[-1] == "FILE__001.DZT: 2.0 m lies outside North field and is left out of its slices"
    out = import_messages(rows, 1, into="2", gid="2", outside={ok: 2.0})
    assert "lies outside 2 and" in out[-1]


def test_with_grid_reuses_measurements_it_is_given(tmp_path):
    ok = make(tmp_path, "FILE__001.DZT")
    rows = plan([ok])
    grid = _grid_around(rows)
    _, outside = with_grid(rows, grid, measured=({ok: 7.5}, {ok: True}))
    assert outside == {ok: 7.5}


# ---- the hand-on guess (M17b Task 6) -------------------------------------------
import numpy as np  # noqa: E402
from nsgeo_qgis.gps_import import TapeGuess, guess_tape_rows  # noqa: E402

G0 = Grid("G", (0.0, 0.0), 0.0, 10.0, 20.0, CRS, 0.5)
NAMES = [Path(f"FILE__{n}.DZT") for n in range(302, 312)]


def _along_y(x, up=True):
    ys = np.linspace(0, 20, 5)
    return np.column_stack([np.full(5, x), ys if up else ys[::-1]])


def _along_x(y, right=True):
    xs = np.linspace(0, 10, 5)
    return np.column_stack([xs if right else xs[::-1], np.full(5, y)])


def _line_set(skip, make_line=_along_y):
    """Ten files, offsets 0.25, 0.75, ..., zigzag; `skip` are the indices not placed."""
    placed = {
        p: make_line(0.25 + 0.5 * i, i % 2 == 0) for i, p in enumerate(NAMES) if i not in skip
    }
    return NAMES, placed


def test_a_gap_between_two_placed_lines_gets_the_midpoint_and_a_zigzag_direction():
    order, placed = _line_set({2})
    guess = guess_tape_rows(order, placed, G0)
    assert set(guess) == {NAMES[2]}
    g = guess[NAMES[2]]
    assert g == TapeGuess("y", pytest.approx(1.25), 1, "between FILE__303 and FILE__305")


def test_two_leftovers_in_a_row_interpolate_by_file_position():
    order, placed = _line_set({2, 3})
    guess = guess_tape_rows(order, placed, G0)
    assert guess[NAMES[2]].offset == pytest.approx(0.25 + 0.5 * 2)
    assert guess[NAMES[3]].offset == pytest.approx(0.25 + 0.5 * 3)
    assert [guess[NAMES[2]].direction, guess[NAMES[3]].direction] == [1, -1]


def test_a_leftover_after_the_last_placed_line_gets_one_spacing_on():
    order, placed = _line_set({9})
    g = guess_tape_rows(order, placed, G0)[NAMES[9]]
    assert g.offset == pytest.approx(0.25 + 0.5 * 8 + 0.5)
    assert g.note == "1 spacing after FILE__310"
    assert g.direction == -(1 if 8 % 2 == 0 else -1)


def test_further_files_on_get_a_spacing_each_and_the_plural_note():
    order, placed = _line_set({8, 9})
    guess = guess_tape_rows(order, placed, G0)
    assert guess[NAMES[9]].note == "2 spacings after FILE__309"
    assert guess[NAMES[9]].offset == pytest.approx(0.25 + 0.5 * 7 + 1.0)


def test_the_first_file_goes_one_spacing_before_and_opposite_its_follower():
    order, placed = _line_set({0})
    g = guess_tape_rows(order, placed, G0)[NAMES[0]]
    assert g.note == "1 spacing before FILE__303"
    assert g.offset == pytest.approx(0.25)  # the placed line at 0.75 minus one spacing
    assert g.direction == 1  # file 303 runs down (-1)


def test_one_placed_line_makes_the_end_guess_plus():
    order = NAMES[:2]
    placed = {NAMES[0]: _along_y(0.25)}
    g = guess_tape_rows(order, placed, G0)[NAMES[1]]
    assert g.offset == pytest.approx(0.75) and g.direction == -1


def test_neighbours_at_45_degrees_give_no_guess():
    diag = np.column_stack([np.linspace(0, 10, 5), np.linspace(0, 10, 5)])
    order = NAMES[:3]
    placed = {NAMES[0]: diag, NAMES[2]: diag + 1.0}
    assert guess_tape_rows(order, placed, G0) == {}


def test_lines_along_x_guess_axis_x_with_offsets_in_local_y():
    order, placed = _line_set({4}, _along_x)
    g = guess_tape_rows(order, placed, G0)[NAMES[4]]
    assert g.axis == "x"
    assert g.offset == pytest.approx(0.25 + 0.5 * 4)
    assert g.direction == 1


def test_a_diagonal_neighbour_leaves_every_leftover_that_leans_on_it_unguessed():
    diag = np.column_stack([np.linspace(0, 10, 5), np.linspace(0, 10, 5)])
    order = NAMES[:4]
    placed = {NAMES[0]: _along_y(0.25), NAMES[1]: diag}
    # files 2 and 3 both lean on the diagonal line 1 (and line 0): the axes disagree
    assert guess_tape_rows(order, placed, G0) == {}


G200 = Grid("R", (100.0, 200.0), 200.0, 10.0, 20.0, CRS, 0.5)


def _rotated(offset, up=True, length=20.0):
    """A line along local Y at local x = offset, in world coordinates of G200."""
    ys = np.linspace(0, length, 5)
    local = np.column_stack([np.full(5, offset), ys if up else ys[::-1]])
    return G200.to_world(local)


def _descending(skip):
    """Ten files numbered DOWN local X (offsets 9.75, 9.25, ...) on a rotated grid."""
    placed = {p: _rotated(9.75 - 0.5 * i, i % 2 == 0) for i, p in enumerate(NAMES) if i not in skip}
    return NAMES, placed


def test_files_numbered_down_the_grid_are_guessed_at_both_ends_and_between():
    order, placed = _descending({0, 4, 9})
    guess = guess_tape_rows(order, placed, G200)
    assert guess[NAMES[0]].offset == pytest.approx(9.75)  # one spacing before 9.25, away from 8.75
    assert guess[NAMES[0]].note == "1 spacing before FILE__303"
    assert guess[NAMES[4]].offset == pytest.approx(9.75 - 0.5 * 4)
    assert guess[NAMES[9]].offset == pytest.approx(9.75 - 0.5 * 9)  # 5.25, past 5.75 going down
    assert guess[NAMES[9]].note == "1 spacing after FILE__310"
    assert [guess[NAMES[i]].direction for i in (0, 4, 9)] == [1, 1, -1]


def test_the_end_guess_with_one_placed_line_steps_up_after_it_and_down_before_it():
    placed = {NAMES[1]: _along_y(5.0)}
    guess = guess_tape_rows(NAMES[:3], placed, G0)
    assert guess[NAMES[2]].offset == pytest.approx(5.5)
    assert guess[NAMES[0]].offset == pytest.approx(4.5)


def test_a_neighbour_under_a_metre_long_gives_no_guess():
    short = np.column_stack([np.full(3, 0.25), np.linspace(0.0, 0.5, 3)])
    placed = {NAMES[0]: short, NAMES[2]: _along_y(1.25)}
    assert guess_tape_rows(NAMES[:3], placed, G0) == {}


# ---- M21a: formats whose GPS log is not read yet (spec C10, §13) -------------


def test_a_dt1_is_refused_for_its_format_even_with_a_dzg_named_beside_it(tmp_path):
    p = synthetic_dt1(tmp_path, "LINE01.DT1", n_traces=200)
    write_dzg(p.with_suffix(".DZG"), [fix(25), fix(75), fix(125)])
    (row,) = plan([p])
    assert row.line is None and row.refusal == NO_GPS_FORMAT
    assert row.n_traces == 200 and row.n_fixes == 0  # the DZG was never read


def test_an_unreadable_dt1_is_refused_not_raised(tmp_path):
    p = synthetic_dt1(tmp_path, "LINE01.DT1")
    p.with_suffix(".HD").unlink()
    (row,) = plan([p])
    assert row.line is None and row.refusal == "could not read it: no LINE01.HD beside it"


# ---- M21d: MALÅ and SEG-Y lines placed by their own logs (spec §16) ------------


def _cor_rows(n=10, step_traces=20, quality=2):
    """Rows of a made-up .cor walking north at 0.1 m a trace, traces counted from 1."""
    return [(1 + i * step_traces, *fix(i * step_traces)[1:3], quality) for i in range(n)]


def test_a_mala_line_is_placed_by_its_cor_not_a_dzg_beside_it(tmp_path):
    p = synthetic_gps_mala(tmp_path, "DAT_0001.rd7", _cor_rows(), n_traces=200)
    write_dzg(p.with_suffix(".DZG"), [fix(25, 4), fix(75, 4), fix(125, 4)])
    (row,) = plan([p])
    assert row.refusal is None and row.line is not None
    assert row.line.placement.anchor_on == "all" and row.n_fixes == 10 and row.n_fixed == 0
    assert row.notes[0] == "no RTK fix: placed on its 10 GPS fixes as recorded"
    assert row.bridges == ()


def test_a_segy_line_is_placed_by_its_trace_positions(tmp_path):
    positions = [(fix(i)[2], fix(i)[1]) for i in range(200)]
    p = synthetic_gps_segy(tmp_path, "LINE01.sgy", positions, n_traces=200)
    (row,) = plan([p])
    assert row.refusal is None and row.line.placement.anchor_on == "all"
    assert row.notes[0].startswith("no RTK fix: placed on its ")


def test_smoothing_reaches_the_placement_and_the_note(tmp_path):
    p = synthetic_gps_mala(tmp_path, "DAT_0001.rd7", _cor_rows(), n_traces=200)
    (row,) = plan_gps_rows([p], TO_XY, CRS, never, always, smooth_m=5.0)
    assert row.line.placement.smooth_m == 5.0
    assert row.notes[0] == "no RTK fix: placed on its 10 GPS fixes, smoothed over 5 m"


def test_lines_without_a_log_say_why(tmp_path):
    mala = synthetic_mala(tmp_path, "DAT_0002.rd7", n_traces=50)
    segy = synthetic_segy(tmp_path, "LINE02.sgy", n_traces=50, geographic=False)
    dt1 = synthetic_dt1(tmp_path, "LINE03.DT1", n_traces=50)
    rows = plan([mala, segy, dt1])
    assert [r.refusal for r in rows] == [
        "no DAT_0002.cor beside it",
        "its traces carry no GPS positions",
        NO_GPS_FORMAT,
    ]


def test_a_mala_pair_places_only_its_rd7(tmp_path):
    rd7, rd3 = synthetic_mala_pair(tmp_path, "DAT_0004", n_traces=200)
    write_cor(rd7.with_suffix(".cor"), _cor_rows())
    rows = {r.path.name: r for r in plan([rd3, rd7])}
    assert rows["DAT_0004.rd7"].refusal is None
    assert rows["DAT_0004.rd3"].line is None
    assert rows["DAT_0004.rd3"].refusal == "the same traces as DAT_0004.rd7, which is also chosen"


def test_the_length_note_appears_when_gps_and_wheel_disagree(tmp_path):
    # The wheel says 0.5 m a trace (100 m over 200 traces); the log walks 0.1 m
    # a trace, a fifth of that.
    p = synthetic_gps_mala(tmp_path, "DAT_0005.rd7", _cor_rows(), n_traces=200, interval=0.5)
    (row,) = plan([p])
    assert any(
        n.startswith("its GPS track is ") and n.endswith("check which is right") for n in row.notes
    )
    q = synthetic_gps_mala(tmp_path, "DAT_0006.rd7", _cor_rows(), n_traces=200, interval=0.1)
    (agree,) = plan([q])
    assert len(agree.notes) == 1


def test_an_rtk_dzt_row_is_unchanged_and_has_no_note(tmp_path):
    (row,) = plan([make(tmp_path, "FILE__001.DZT")])
    assert row.refusal is None and row.notes == ()
    assert row.line.placement.anchor_on == "rtk" and row.line.placement.smooth_m == 0.0


# ---- lines without RTK in an RTK survey (M17d) -----------------------------------

FLOAT = {25: 5, 75: 5, 125: 5, 175: 5}


def test_rows_carry_their_anchor(tmp_path):
    rtk, lost, bare = plan(
        [make(tmp_path, "A.DZT"), make(tmp_path, "B.DZT", FLOAT), synthetic_dzt(tmp_path, "C.DZT")]
    )
    assert (rtk.anchor_on, lost.anchor_on, bare.anchor_on) == (ANCHOR_RTK, ANCHOR_ALL, None)


def test_a_line_without_rtk_among_rtk_lines_starts_on_grid(tmp_path):
    a, b = make(tmp_path, "A.DZT"), make(tmp_path, "B.DZT", FLOAT)
    rows = plan([a, b])
    assert rtk_survey(rows)
    assert place_by_defaults(rows) == {b: PLACE_GRID}


def test_a_survey_with_no_rtk_starts_every_line_on_its_fixes(tmp_path):
    b, d = make(tmp_path, "B.DZT", FLOAT), make(tmp_path, "D.DZT", FLOAT)
    rows = plan([b, d])
    assert not rtk_survey(rows)
    assert place_by_defaults(rows) == {b: PLACE_FIXES, d: PLACE_FIXES}


def test_the_target_grids_rtk_lines_make_an_rtk_survey(tmp_path):
    (rtk_row,) = plan([make(tmp_path / "old", "A.DZT")])
    b = make(tmp_path, "B.DZT", FLOAT)
    rows = plan([b])
    assert rtk_survey(rows, [rtk_row.line])
    assert place_by_defaults(rows, [rtk_row.line]) == {b: PLACE_GRID}


def test_a_tape_only_grid_makes_no_rtk_survey(tmp_path):
    (rtk_row,) = plan([make(tmp_path / "old", "A.DZT")])
    tape = dataclasses.replace(rtk_row.line, placement=GridPlacement("G1", "y", 0.5))
    b = make(tmp_path, "B.DZT", FLOAT)
    rows = plan([b])
    assert not rtk_survey(rows, [tape])
    assert place_by_defaults(rows, [tape]) == {b: PLACE_FIXES}


def test_an_already_in_site_rtk_row_counts_and_an_already_in_site_lost_row_is_not_handed_on(
    tmp_path,
):
    a, b = make(tmp_path, "A.DZT"), make(tmp_path, "B.DZT", FLOAT)
    rows = plan([a, b], taken=lambda p: p in {a, b})
    assert [r.refusal for r in rows] == [ALREADY_IN_SITE, ALREADY_IN_SITE]
    assert rtk_survey(rows)
    assert place_by_defaults(rows) == {}
    assert handed_on(with_place_by(rows, {b: PLACE_GRID}), None) == []


def test_with_place_by_hands_a_grid_choice_on_and_keeps_its_counts(tmp_path):
    a, b = make(tmp_path, "A.DZT"), make(tmp_path, "B.DZT", FLOAT)
    rows = plan([a, b])
    out = with_place_by(rows, {b: PLACE_GRID})
    assert out[0] is rows[0]
    lost = out[1]
    assert lost.line is None and lost.refusal == LOST_RTK
    assert LOST_RTK == "no RTK fix, where other lines have one: handed on to Grid"
    assert (lost.n_traces, lost.n_fixes, lost.n_fixed) == (200, 4, 0)
    assert lost.bridges == rows[1].bridges and lost.end_runs == rows[1].end_runs
    assert lost.anchor_on == ANCHOR_ALL
    assert handed_on(out, None) == [b]


def test_with_place_by_leaves_a_fixes_choice_and_an_rtk_row_alone(tmp_path):
    a, b = make(tmp_path, "A.DZT"), make(tmp_path, "B.DZT", FLOAT)
    rows = plan([a, b])
    out = with_place_by(rows, {b: PLACE_FIXES, a: PLACE_GRID})
    assert out[0] is rows[0] and out[1] is rows[1]


def test_a_lost_line_wholly_outside_the_grid_is_still_handed_on(tmp_path):
    a, b = make(tmp_path, "A.DZT"), make(tmp_path, "B.DZT", FLOAT)
    rows = plan([a, b])
    grid = _grid_around(rows[:1])
    far = Grid("G2", (grid.origin[0] + 500.0, grid.origin[1]), 0.0, 5.0, 40.0, CRS, 0.5)
    kept, _ = with_grid(with_place_by(rows, {b: PLACE_GRID}), far)
    assert kept[1].refusal == LOST_RTK
    assert handed_on(kept, "G2") == [b]


def test_handed_on_keeps_todays_rule(tmp_path):
    bare = synthetic_dzt(tmp_path, "FILE__001.DZT")
    taken = make(tmp_path, "FILE__002.DZT")
    junk = tmp_path / "FILE__003.DZT"
    junk.write_bytes(b"not a radar file")
    rows = plan([bare, taken, junk], taken=lambda p: p == taken)
    assert handed_on(rows, None) == [bare]
    (far,) = plan([make(tmp_path, "FILE__004.DZT")], usable=lambda _lon, _lat: False)
    assert far.refusal == OUTSIDE_CRS.format(crs=CRS)
    assert handed_on([far], None) == []
    (ok,) = plan([make(tmp_path, "FILE__005.DZT")])
    grid = _grid_around([ok])
    away = Grid("G2", (grid.origin[0] + 500.0, grid.origin[1]), 0.0, 5.0, 40.0, CRS, 0.5)
    kept, _ = with_grid([ok], away)
    assert kept[0].refusal == OUTSIDE.format(gid="G2")
    assert handed_on(kept, "G2") == []


def test_import_messages_with_nothing_imported_have_no_headline(tmp_path):
    bare = synthetic_dzt(tmp_path, "FILE__001.DZT")
    junk = tmp_path / "FILE__002.DZT"
    junk.write_bytes(b"not a radar file")
    rows = plan([bare, junk])
    out = import_messages(rows, 0, into="G1", gid="G1", handed_on=[bare])
    assert len(out) == 1
    assert out[0].startswith("not imported: FILE__002.DZT (could not read it: ")


# ---- the hand-on's neighbours: the grid's lines too (lost RTK, Task 3) ----------
from nsgeo_qgis.gps_import import neighbours  # noqa: E402


def _tape(base, path, offset, up=True):
    """`base` moved onto G0 by the tapes: along y at `offset`, 19.9 m long."""
    placement = GridPlacement(
        "G", "y", offset, start_along=0.0 if up else 19.9, direction=1 if up else -1
    )
    return dataclasses.replace(base, path=path, placement=placement)


def test_neighbours_add_the_grids_lines_in_file_order(tmp_path):
    (row,) = plan([make(tmp_path, "A.DZT")])
    site, new = tmp_path / "site", tmp_path / "new"
    grid_lines = [
        _tape(row.line, site / "FILE__305.DZT", 1.75, up=True),
        _tape(row.line, site / "FILE__303.DZT", 0.75, up=True),
    ]
    order, placed = neighbours([new / "FILE__304.DZT"], {}, grid_lines, G0)
    assert order == [site / "FILE__303.DZT", new / "FILE__304.DZT", site / "FILE__305.DZT"]
    assert set(placed) == {site / "FILE__303.DZT", site / "FILE__305.DZT"}
    g = guess_tape_rows(order, placed, G0)[new / "FILE__304.DZT"]
    assert g == TapeGuess("y", pytest.approx(1.25), -1, "between FILE__303 and FILE__305")


def test_neighbours_leave_out_a_grid_line_placed_without_rtk(tmp_path):
    rtk = make(tmp_path / "site", "FILE__303.DZT")
    lost = make(tmp_path / "site", "FILE__305.DZT", FLOAT)
    rows = plan([rtk, lost])
    assert [r.anchor_on for r in rows] == [ANCHOR_RTK, ANCHOR_ALL]
    new = tmp_path / "new" / "FILE__304.DZT"
    order, placed = neighbours([new], {}, [r.line for r in rows], G0)
    assert order == [rtk, new]
    assert set(placed) == {rtk}


def test_neighbours_keep_the_imports_own_entry_for_a_line_already_in_the_grid(tmp_path):
    (row,) = plan([make(tmp_path, "A.DZT")])
    mine = tmp_path / "raw" / "FILE__303.DZT"
    mine.parent.mkdir()
    mine.touch()
    same = tmp_path / "raw" / ".." / "raw" / "FILE__303.DZT"
    own = _along_y(0.25)
    leftover = tmp_path / "raw" / "FILE__304.DZT"
    order, placed = neighbours([mine, leftover], {mine: own}, [_tape(row.line, same, 3.0)], G0)
    assert order == [mine, leftover]
    assert set(placed) == {mine}
    assert placed[mine] is own


def test_neighbours_give_the_grids_lines_to_files_reselected_as_already_in_the_site(tmp_path):
    (row,) = plan([make(tmp_path, "A.DZT")])
    raw = tmp_path / "raw"
    order = [raw / "FILE__303.DZT", raw / "FILE__304.DZT", raw / "FILE__305.DZT"]
    grid_lines = [_tape(row.line, order[0], 0.75), _tape(row.line, order[2], 1.75)]
    order_out, placed = neighbours(order, {}, grid_lines, G0)
    assert order_out == order
    assert set(placed) == {order[0], order[2]}
    g = guess_tape_rows(order_out, placed, G0)[order[1]]
    assert (g.offset, g.note) == (pytest.approx(1.25), "between FILE__303 and FILE__305")


from nsgeo_qgis.gps_import import guess_hand_on  # noqa: E402


def _numbered(base, folder, numbers, first_x):
    """Tape lines in `folder` named FILE__<n> for each n in `numbers`, half a
    metre apart from `first_x`, zigzag, and the same as `placed` arrays."""
    lines, placed = [], {}
    for i, n in enumerate(numbers):
        path = folder / f"FILE__{n:03d}.DZT"
        x = first_x + 0.5 * i
        lines.append(_tape(base, path, x, up=i % 2 == 0))
        placed[path] = _along_y(x, up=i % 2 == 0)
    return lines, placed


def test_guess_hand_on_keeps_the_imports_guess_when_numbering_restarts(tmp_path):
    (row,) = plan([make(tmp_path, "A.DZT")])
    day1, _ = _numbered(row.line, tmp_path / "day1", range(1, 8), 0.25)
    _, day2 = _numbered(row.line, tmp_path / "day2", range(1, 8), 5.25)
    lost = tmp_path / "day2" / "FILE__004.DZT"
    del day2[lost]
    order = sorted([*day2, lost])
    g = guess_hand_on(order, day2, day1, G0)[lost]
    assert (g.offset, g.note) == (pytest.approx(6.75), "between FILE__003 and FILE__005")


def test_guess_hand_on_keeps_the_imports_end_guess_beside_higher_numbers(tmp_path):
    (row,) = plan([make(tmp_path, "A.DZT")])
    grid_lines, _ = _numbered(row.line, tmp_path / "old", range(101, 108), 5.25)
    _, mine = _numbered(row.line, tmp_path / "new", range(1, 8), 0.25)
    lost = tmp_path / "new" / "FILE__007.DZT"
    del mine[lost]
    order = sorted([*mine, lost])
    g = guess_hand_on(order, mine, grid_lines, G0)[lost]
    assert (g.offset, g.note) == (pytest.approx(3.25), "1 spacing after FILE__006")


def test_guess_hand_on_uses_the_grids_lines_where_the_import_gives_none(tmp_path):
    (row,) = plan([make(tmp_path, "A.DZT")])
    site, new = tmp_path / "site", tmp_path / "new"
    grid_lines = [
        _tape(row.line, site / "FILE__303.DZT", 0.75),
        _tape(row.line, site / "FILE__305.DZT", 1.75, up=False),
    ]
    lone = new / "FILE__304.DZT"
    g = guess_hand_on([lone], {}, grid_lines, G0)[lone]
    assert (g.offset, g.note) == (pytest.approx(1.25), "between FILE__303 and FILE__305")
    assert guess_hand_on([lone], {}, [], G0) == {}


def test_handed_on_leaves_out_the_lesser_file_of_a_mala_pair(tmp_path):
    rd7, rd3 = synthetic_mala_pair(tmp_path, "DAT_0004", n_traces=200)
    write_cor(rd7.with_suffix(".cor"), _cor_rows())
    rows = plan([rd3, rd7])
    assert handed_on(rows, None) == []
    assert place_by_defaults(rows) == {rd7: PLACE_FIXES}
