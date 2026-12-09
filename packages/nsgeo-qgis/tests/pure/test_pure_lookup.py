from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
import pytest
from nsgeo.geometry.fit import fit_grid_from_corners
from nsgeo.geometry.grid import Grid
from nsgeo.io import Dt1Header
from nsgeo_qgis.lookup import (
    CORNER_ROLES,
    CORNER_TABLE_ORDER,
    ImportOptions,
    ImportRow,
    compass_label,
    corner_frame,
    identity_curve,
    nearest_trace,
    plan_import,
    preview_lines,
    radar_file_filter,
    recompute_offsets,
    roles_from_ring,
    rotate_roles,
    rows_to_lines,
    sort_files,
    suggest_size,
    trailing_number,
    utm_epsg,
)
from plugin_testing import (
    REAL_DZT,
    needs_real_data,
    synthetic_dt1,
    synthetic_dzt,
    synthetic_mala,
    synthetic_mala_pair,
    synthetic_segy,
)

OPTS = ImportOptions(grid_id="A", axis="y", spacing=0.5, grid_size_along=11.0)


def test_trailing_number_and_vendor_neutral_sort(tmp_path):
    assert trailing_number("FILE__012") == 12
    assert trailing_number("DAT_0007") == 7
    assert trailing_number("LINE03") == 3
    assert trailing_number("notes") is None
    paths = [tmp_path / n for n in ("FILE__010.DZT", "FILE__002.DZT", "FILE__001.DZT", "extra.DZT")]
    assert [p.name for p in sort_files(paths)] == [
        "FILE__001.DZT",
        "FILE__002.DZT",
        "FILE__010.DZT",
        "extra.DZT",
    ]


@pytest.fixture
def three(tmp_path):
    return [synthetic_dzt(tmp_path, f"FILE__00{i}.DZT", n_traces=60 * (i + 1)) for i in (3, 1, 2)]


def test_plan_import_orders_offsets_alternates_direction_and_reads_headers(three):
    rows = plan_import(three, OPTS)
    assert [r.path.name for r in rows] == ["FILE__001.DZT", "FILE__002.DZT", "FILE__003.DZT"]
    assert [r.offset for r in rows] == [0.0, 0.5, 1.0]
    assert [r.direction for r in rows] == [1, -1, 1]
    assert [r.label for r in rows] == ["FILE__001", "FILE__002", "FILE__003"]
    assert [r.n_traces for r in rows] == [120, 180, 240]
    assert rows[0].length_m == pytest.approx(2.0)
    assert all(r.include and r.placeable and r.sidecar is None for r in rows)


def test_excluding_a_row_pulls_later_rows_into_its_slot(three):
    rows = plan_import(three, OPTS)
    rows[1].include = False
    recompute_offsets(rows, OPTS)
    assert [r.offset for r in rows if r.include] == [0.0, 0.5]
    assert [r.direction for r in rows if r.include] == [1, -1]


def test_hand_edited_offsets_survive_recompute(three):
    rows = plan_import(three, OPTS)
    rows[2].offset = 3.25
    rows[2].offset_edited = True
    rows[0].include = False
    recompute_offsets(rows, OPTS)
    assert [r.offset for r in rows if r.include] == [0.0, 3.25]


def test_hand_edited_direction_survives_recompute_and_start_along_follows_it(three):
    # A per-row direction flip: recompute_offsets must not re-derive
    # row.direction from direction_mode/slot once direction_edited is set
    # (mirrors offset_edited/label_edited), and the start_along mirroring
    # -- keyed off row.direction, not options.direction_mode -- must
    # follow the hand-set direction too, not strand it with the *other*
    # direction's start_along and a spurious "reversed direction" note.
    rows = plan_import(three, OPTS)
    assert rows[1].direction == -1  # alternate's default for slot 1
    rows[1].direction = 1
    rows[1].direction_edited = True
    recompute_offsets(rows, OPTS)
    recompute_offsets(rows, OPTS)  # a second, unrelated replan must not undo it
    assert rows[1].direction == 1
    assert rows[1].start_along == 0.0  # forward: starts at options.start_along
    assert "reversed direction" not in rows[1].note


def test_hand_edited_labels_survive_recompute(three):
    rows = plan_import(three, OPTS)
    rows[1].label = "line 6a"
    rows[1].label_edited = True
    recompute_offsets(rows, OPTS)
    assert rows[1].label == "line 6a"


def test_direction_modes_and_line_number_labels(three):
    forward = ImportOptions("A", "y", 0.5, direction_mode="forward", label_source="number")
    rows = plan_import(three, forward)
    assert [r.direction for r in rows] == [1, 1, 1]
    assert [r.label for r in rows] == ["line 0", "line 1", "line 2"]
    reverse = ImportOptions("A", "y", 0.5, direction_mode="reverse", first_offset=2.0)
    rows = plan_import(three, reverse)
    assert [r.direction for r in rows] == [-1, -1, -1]
    assert rows[0].offset == 2.0


def test_time_triggered_files_are_flagged_and_excluded(tmp_path):
    good = synthetic_dzt(tmp_path, "FILE__001.DZT")
    bad = synthetic_dzt(tmp_path, "FILE__002.DZT", traces_per_metre=0.0)
    rows = plan_import([good, bad], OPTS)
    assert rows[1].placeable is False and rows[1].include is False
    assert "time-triggered" in rows[1].note
    assert rows[1].length_m is None
    lines = rows_to_lines(rows, OPTS)
    assert [ln.path.name for ln in lines] == ["FILE__001.DZT"]


def test_overrunning_the_grid_is_a_warning_note(tmp_path):
    long = synthetic_dzt(tmp_path, "FILE__001.DZT", n_traces=60 * 12)  # 12 m in an 11 m grid
    rows = plan_import([long], OPTS)
    assert "exceeds" in rows[0].note and rows[0].include


def test_rows_to_lines_builds_grid_placements(three):
    rows = plan_import(three, OPTS)
    lines = rows_to_lines(rows, OPTS)
    p = lines[1].placement
    assert (p.grid_id, p.axis, p.offset, p.direction, p.label) == ("A", "y", 0.5, -1, "FILE__002")


# ---- the Grid-mode preview (#230) ---------------------------------------------

GRID_A = Grid("A", (100.0, 200.0), 0.0, 5.0, 11.0, "EPSG:32632", 0.5)


def test_preview_lines_put_each_ready_row_where_import_would(three):
    rows = plan_import(three, OPTS)
    rows[1].include = False  # an excluded row draws nothing, and keeps its index out
    drawn = preview_lines(rows, OPTS, GRID_A)
    assert [i for i, _ in drawn] == [0, 2]
    lines = rows_to_lines(rows, OPTS)
    for (i, ends), line in zip(drawn, lines):
        n = rows[i].n_traces
        want = GRID_A.to_world(line.placement.local(n, rows[i].traces_per_metre))[[0, -1]]
        np.testing.assert_allclose(ends, want)


def test_a_reversed_row_runs_from_the_far_edge_back(three):
    rows = plan_import(three, OPTS)
    ((_, ends),) = [d for d in preview_lines(rows, OPTS, GRID_A) if d[0] == 1]
    span = (rows[1].n_traces - 1) / rows[1].traces_per_metre
    np.testing.assert_allclose(ends, [[100.5, 211.0], [100.5, 211.0 - span]])


def test_a_fitted_row_spans_the_grid_and_an_unplaceable_one_is_left_out(tmp_path):
    good = synthetic_dzt(tmp_path, "FILE__001.DZT", n_traces=120)
    bad = synthetic_dzt(tmp_path, "FILE__002.DZT", traces_per_metre=0.0)
    opts = dataclasses.replace(OPTS, fit_to_grid=True)
    rows = plan_import([good, bad], opts)
    drawn = preview_lines(rows, opts, GRID_A)
    assert [i for i, _ in drawn] == [0]
    np.testing.assert_allclose(drawn[0][1], [[100.0, 200.0], [100.0, 211.0]])


def test_no_grid_previews_nothing(three):
    assert preview_lines(plan_import(three, OPTS), OPTS, None) == []


def test_nearest_trace_within_tolerance():
    a = np.column_stack([np.zeros(10), np.arange(10.0)])
    b = np.column_stack([np.full(10, 5.0), np.arange(10.0)])
    hit = nearest_trace({"a": a, "b": b}, (4.8, 3.2), tolerance=0.5)
    assert hit is not None
    key, idx, dist = hit
    assert (key, idx) == ("b", 3) and dist == pytest.approx((0.2**2 + 0.2**2) ** 0.5)
    assert nearest_trace({"a": a, "b": b}, (2.5, 3.0), tolerance=0.5) is None
    assert nearest_trace({}, (0.0, 0.0), tolerance=1.0) is None


def test_identity_curve_spans_the_time_axis_at_zero_db():
    assert identity_curve(-11.0, 0.5, 5) == [[-11.0, 0.0], [-9.0, 0.0]]


@needs_real_data
def test_real_files_plan_cleanly():
    rows = plan_import(REAL_DZT, OPTS)
    assert len(rows) == 10
    assert [r.n_traces for r in rows] == [608, 625, 629, 658, 613, 608, 635, 666, 653, 606]
    assert all(9.0 < r.length_m < 13.0 for r in rows)
    assert sum(r.sidecar is not None for r in rows) == 9
    by_name = {r.path.stem: r for r in rows}
    assert len(by_name["FILE__007"].sidecar.marks) == 1
    assert by_name["FILE__010"].sidecar is None
    assert "exceeds" in by_name["FILE__008"].note  # 11.10 m in an 11.0 m grid


# --- defects found in the brief's reference implementation, beyond its given
# tests (see task-7-report.md for the full write-up) -------------------------


def test_recompute_offsets_preserves_other_notes_and_is_idempotent(tmp_path):
    """The reference `recompute_offsets` always reassigned `row.note` from
    scratch, so any note set once at construction time (a malformed-sidecar
    warning) was silently erased the moment recompute_offsets ran -- which
    plan_import always does immediately, and which the import dialog will do
    again on every table edit. recompute_offsets must only ever touch the
    note components it is itself responsible for, and must not duplicate
    them when called again."""
    path = synthetic_dzt(tmp_path, "FILE__001.DZT", n_traces=60 * 12)  # 12 m, overruns 11 m
    rows = plan_import([path], OPTS)
    assert "exceeds" in rows[0].note
    rows[0].note = f"sidecar unreadable: boom; {rows[0].note}"
    recompute_offsets(rows, OPTS)
    assert "sidecar unreadable: boom" in rows[0].note
    assert "exceeds" in rows[0].note
    recompute_offsets(rows, OPTS)  # idempotent: no duplication on a second call
    assert rows[0].note.count("exceeds") == 1
    assert rows[0].note.count("sidecar unreadable") == 1


def test_plan_import_survives_one_corrupt_header_among_good_files(tmp_path):
    """The reference `plan_import` read every header with no try/except, so
    one corrupt/non-DZT file in an import batch raised and produced *no*
    rows at all -- the exact "crash that kills the whole import" the brief's
    sharp edges warn against for traces_per_metre=0, just triggered by an
    unreadable header instead."""
    good = synthetic_dzt(tmp_path, "FILE__001.DZT")
    garbage = tmp_path / "FILE__002.DZT"
    garbage.write_bytes(b"not a dzt file")
    rows = plan_import([good, garbage], OPTS)
    assert [r.path.name for r in rows] == ["FILE__001.DZT", "FILE__002.DZT"]
    bad = rows[1]
    assert bad.n_traces is None and bad.length_m is None
    assert bad.include is False and bad.placeable is False
    assert "cannot read header" in bad.note
    # Review round 1, finding 3: nothing is known about a file whose header
    # never read, so the note must not assert a false fact about its
    # acquisition mode.
    assert "time-triggered" not in bad.note
    lines = rows_to_lines(rows, OPTS)
    assert [ln.path.name for ln in lines] == ["FILE__001.DZT"]


@pytest.mark.parametrize("epsr", [0.0, -3.0, float("nan"), float("inf"), 0.5, 1e6])
def test_plan_import_notes_a_header_dielectric_no_soil_has(tmp_path, epsr):
    """#4: with grid velocity optional, a line's header dielectric is the
    last tier its depths fall back on. A garbage one would only fail later,
    when a depth is first drawn; the import table is where it can still be
    dealt with. A warning, not a refusal: the line still imports."""
    path = synthetic_dzt(tmp_path, "FILE__001.DZT", epsr=epsr)
    (row,) = plan_import([path], OPTS)
    assert f"header ε {np.float32(epsr):g} is outside 1–81" in row.note
    assert row.include and row.placeable


@pytest.mark.parametrize("epsr", [1.0, 14.0, 81.0])
def test_plan_import_leaves_a_plausible_header_dielectric_alone(tmp_path, epsr):
    path = synthetic_dzt(tmp_path, "FILE__001.DZT", epsr=epsr)
    (row,) = plan_import([path], OPTS)
    assert row.note == ""


def test_the_dielectric_note_survives_a_replan(tmp_path):
    # recompute_offsets rewrites only the note parts it derives itself.
    path = synthetic_dzt(tmp_path, "FILE__001.DZT", n_traces=720, epsr=0.0)  # 12 m
    rows = plan_import([path], OPTS)
    assert "exceeds grid size along" in rows[0].note
    recompute_offsets(rows, dataclasses.replace(OPTS, grid_size_along=20.0))
    assert rows[0].note == "header ε 0 is outside 1–81: set a grid or line velocity"


# --- review round 1 findings -------------------------------------------------


@needs_real_data
def test_reversed_lines_are_placed_within_the_grid_on_real_files():
    """Finding 1: GridPlacement.distance_along is
    start_along + direction * (i / spm), so a direction=-1 row starting at
    the same start_along as a direction=1 row runs *backward*, off the far
    side of the origin edge, instead of down into the grid. A reversed row
    must start at the far end of the axis (start_along + grid_size_along)
    for its samples to land inside [0, grid_size_along] at all.

    With the default alternating zigzag, half of the ten real lines are
    reversed. Every one of them must run from the far edge back toward the
    origin, landing within the grid except for FILE__008, which is already
    known to overrun it by about 10 cm (666 traces / 60 traces per metre =
    11.1 m in an 11.0 m grid) -- not by the ~10 m a mirrored placement
    would produce.
    """
    rows = plan_import(REAL_DZT, OPTS)
    lines = rows_to_lines(rows, OPTS)
    reversed_lines = [ln for ln in lines if ln.placement.direction == -1]
    assert len(reversed_lines) == 5  # FILE__002, 004, 006, 008, 010
    overruns = 0
    for ln in reversed_lines:
        along = ln.distance_along()
        assert along.max() == pytest.approx(OPTS.grid_size_along)
        assert along.min() > -0.15  # the known ~10 cm overrun, never ~10 m
        if along.min() < 0:
            overruns += 1
    assert overruns == 1  # exactly FILE__008


def test_reversed_direction_note_is_idempotent_and_clears_once_grid_length_is_known(tmp_path):
    """Round 2 regression: the reversed-direction note (added when a
    direction=-1 row can't be positioned because grid_size_along is
    unknown) used to embed _merge_note's own "; " delimiter, so it was
    stored as two components -- only the first recognised by the
    "reversed direction" marker on a later call. That orphaned the second
    component, which then grew by one copy on every recompute_offsets
    call and could never be cleared, even after the grid length became
    known and the row was correctly placed."""
    unknown = ImportOptions("A", "y", 0.5)  # grid_size_along=None
    path_a = synthetic_dzt(tmp_path, "FILE__001.DZT")
    path_b = synthetic_dzt(tmp_path, "FILE__002.DZT")
    rows = plan_import([path_a, path_b], unknown)  # plan_import itself recomputes once
    reversed_row = next(r for r in rows if r.direction == -1)
    note_after_first_recompute = reversed_row.note
    assert "reversed direction" in note_after_first_recompute

    for _ in range(3):
        recompute_offsets(rows, unknown)
    assert reversed_row.note == note_after_first_recompute  # unchanged, not growing
    assert reversed_row.note.count("reversed direction") == 1

    known = ImportOptions("A", "y", 0.5, grid_size_along=11.0)
    recompute_offsets(rows, known)
    assert "reversed direction" not in reversed_row.note  # cleared, not left stale
    assert reversed_row.start_along == pytest.approx(11.0)


# --- corner rules ---------------------------------------------------------

G = Grid("A", (500.0, 700.0), 30.0, 5.0, 11.0, "EPSG:32616", 0.5)
W = [tuple(p) for p in G.to_world(np.array([[0, 0], [5, 0], [5, 11], [0, 11]], dtype=float))]


def _pts(*rows):
    return [W[i] if i in rows else None for i in range(4)]


def test_corner_roles_order():
    assert CORNER_ROLES == ("origin", "+X", "+X+Y", "+Y")


@pytest.mark.parametrize(
    "lon, lat, epsg",
    [
        (-86.8, 36.1, 32616),
        (-84.0, 10.0, 32617),
        (-84.000001, 10.0, 32616),
        (180.0, 0.0, 32601),
        (-180.0, 0.0, 32601),
        (179.99, 0.0, 32660),
        (0.5, -0.0001, 32731),
        (0.5, 84.0, 32631),
    ],
)
def test_utm_epsg_picks_the_zone(lon, lat, epsg):
    assert utm_epsg(lon, lat) == epsg


@pytest.mark.parametrize("lon, lat", [(0.0, 84.01), (0.0, -84.01), (float("nan"), 0.0)])
def test_utm_epsg_is_none_where_utm_is_undefined(lon, lat):
    assert utm_epsg(lon, lat) is None


@pytest.mark.parametrize("rows", [(0, 1), (0, 3), (0, 1, 2), (1, 2, 3), (0, 1, 2, 3)])
def test_corner_frame_recovers_the_grid(rows):
    f = corner_frame(_pts(*rows))
    fit = fit_grid_from_corners(f.local, f.world)
    assert f.rows == rows
    assert fit.origin == pytest.approx(G.origin, abs=1e-9)
    assert fit.azimuth == pytest.approx(30.0, abs=1e-9)
    assert fit.residual_rms < 1e-9


def test_corner_frame_measures_each_axis_from_its_own_edges():
    f = corner_frame(_pts(0, 1))
    assert (f.size_x, f.size_y) == (pytest.approx(5.0), None)
    pts = _pts(0, 1, 2, 3)
    x_hat, _ = G.axes()
    pts[2] = tuple(np.asarray(pts[2]) + 0.4 * x_hat)
    assert corner_frame(pts).size_x == pytest.approx(5.2, abs=1e-9)  # mean of 5.0 and 5.4


@pytest.mark.parametrize(
    "rows, message",
    [
        ((0,), "at least two corners"),
        ((0, 2), "don't fix the size along X"),
        ((1, 3), "don't fix the size along X"),
        ((1, 2), "don't fix the size along X"),
    ],
)
def test_corner_frame_refuses_corners_that_do_not_fix_the_grid(rows, message):
    with pytest.raises(ValueError, match=message):
        corner_frame(_pts(*rows))


def test_corner_frame_refuses_the_wrong_slot_count():
    with pytest.raises(ValueError, match="expected four corner slots, got 3"):
        corner_frame([W[0], W[1], W[2]])


def test_corner_frame_names_y_when_y_is_unfixed():
    with pytest.raises(ValueError, match="don't fix the size along Y"):
        corner_frame(_pts(2, 3))


def test_corner_frame_refuses_coincident_corners():
    with pytest.raises(ValueError, match="coincide"):
        corner_frame([W[0], W[0], None, None])


def test_corner_frame_refuses_mirrored_corners():
    four = [W[0], W[3], W[2], W[1]]
    with pytest.raises(ValueError, match="mirrored"):
        corner_frame(four)
    with pytest.raises(ValueError, match="mirrored"):
        corner_frame([W[0], W[3], None, W[1]])


@pytest.mark.parametrize("a, b", [(0, 1), (1, 2), (2, 3), (3, 0)])
def test_corner_frame_refuses_crossed_corners(a, b):
    pts = list(W)
    pts[a], pts[b] = pts[b], pts[a]
    with pytest.raises(ValueError, match="out of order"):
        corner_frame(pts)


def test_corner_frame_refuses_crossed_corners_with_noise():
    offsets = [(0.03, -0.02), (-0.04, 0.01), (0.02, 0.05), (-0.01, -0.03)]
    assert len(offsets) == len(W)  # zip(strict=True) is Python 3.10+; CI runs 3.9
    pts = [(p[0] + o[0], p[1] + o[1]) for p, o in zip(W, offsets)]
    pts[2], pts[3] = pts[3], pts[2]
    with pytest.raises(ValueError, match="out of order"):
        corner_frame(pts)


def test_corner_frame_refuses_corners_in_a_line():
    line = [(0.0, 0.0), (1.0, 1.0), (2.0, 2.0), None]
    with pytest.raises(ValueError, match="in a line"):
        corner_frame(line)


def test_corner_frame_sees_collinear_points_at_utm_magnitudes():
    # exactly collinear, but the raw shoelace sum of numbers this large is
    # rounding noise well above the degenerate-area threshold
    line = [(518_204.112 + 0.1 * t, 4_000_731.508 + 0.1 * t) for t in (0, 1, 2)] + [None]
    with pytest.raises(ValueError, match="in a line"):
        corner_frame([line[0], line[1], line[2], None])


def test_roles_from_ring_puts_the_origin_where_plus_y_points_north():
    pts, idx = roles_from_ring(W + [W[0]])
    assert idx == [0, 1, 2, 3]
    assert pts == W


@pytest.mark.parametrize("az", [0, 30, 100, 200, 300])
def test_roles_from_ring_default_plus_y_is_within_45_degrees_of_north(az):
    g = Grid("A", (500.0, 700.0), float(az), 5.0, 11.0, "EPSG:32616", 0.5)
    ring = [tuple(p) for p in g.to_world(np.array([[0, 0], [5, 0], [5, 11], [0, 11]], dtype=float))]
    pts, _ = roles_from_ring(ring)
    dx, dy = pts[3][0] - pts[0][0], pts[3][1] - pts[0][1]
    assert abs(np.degrees(np.arctan2(dx, dy))) <= 45.0 + 1e-9


def test_roles_from_ring_is_winding_independent():
    pts, idx = roles_from_ring([W[3], W[2], W[1], W[0], W[3]])
    assert pts == W
    assert idx == [3, 2, 1, 0]


def test_roles_from_ring_ignores_a_repeated_vertex():
    pts, idx = roles_from_ring([W[0], W[1], W[1], W[2], W[3], W[0]])
    assert len(pts) == 4 and idx == [0, 1, 2, 3]


def test_roles_from_ring_refuses_anything_but_four_corners():
    with pytest.raises(ValueError, match="got 3"):
        roles_from_ring(W[:3])
    with pytest.raises(ValueError, match="got 5"):
        roles_from_ring(W + [(1.0, 2.0)])


def test_the_corner_table_order_runs_clockwise_from_the_origin():
    assert [CORNER_ROLES[i] for i in CORNER_TABLE_ORDER] == ["origin", "+Y", "+X+Y", "+X"]


def test_rotate_roles_keeps_the_frame_right_handed():
    rolled = rotate_roles(W)
    assert rolled == [W[3], W[0], W[1], W[2]]
    f = corner_frame(rolled)
    assert fit_grid_from_corners(f.local, f.world).residual_rms < 1e-9


def test_rotate_roles_moves_empty_rows_too():
    rows = ["a", None, "c", None]
    assert rotate_roles(rows) == [None, "a", None, "c"]
    out = rows
    for _ in range(4):
        out = rotate_roles(out)
    assert out == rows


@pytest.mark.parametrize(
    "dx, dy, label",
    [
        (0, 1, "N"),
        (1, 1, "NE"),
        (1, 0, "E"),
        (1, -1, "SE"),
        (0, -1, "S"),
        (-1, -1, "SW"),
        (-1, 0, "W"),
        (-1, 1, "NW"),
        (0.38, 1, "N"),
        (0.42, 1, "NE"),
    ],
)
def test_compass_label(dx, dy, label):
    assert compass_label((10.0 + dx, 20.0 + dy), (10.0, 20.0)) == label


def test_roles_from_ring_tie_goes_to_the_lower_vertex_on_either_winding():
    g = Grid("A", (500.0, 700.0), 45.0, 5.0, 5.0, "EPSG:32616", 0.5)
    sq = [tuple(p) for p in g.to_world(np.array([[0, 0], [5, 0], [5, 5], [0, 5]], dtype=float))]
    for ring, lowest_tied in ((sq, 0), (sq[::-1], 2)):
        _, idx = roles_from_ring(ring)
        assert idx[0] == lowest_tied


# --- fit to the grid at import (placement corrections plan, calls 5, 6, 11) ---


@needs_real_data
def test_real_campus_lines_fitted_to_a_10_m_grid_end_on_its_far_edge():
    options = ImportOptions(
        grid_id="G", axis="y", spacing=0.5, grid_size_along=10.0, fit_to_grid=True
    )
    rows = plan_import(REAL_DZT, options)
    recompute_offsets(rows, options)
    lines = rows_to_lines(rows, options)
    assert len(lines) == 10
    for line in lines:
        along = line.distance_along()
        p = line.placement
        near, far = (0.0, 10.0) if p.direction == 1 else (10.0, 0.0)
        assert along[0] == pytest.approx(near, abs=1e-9)
        assert along[-1] == pytest.approx(far, abs=1e-9)
    by_name = {r.path.stem: r for r in rows}
    assert by_name["FILE__008"].scale == pytest.approx(10.0 / 11.08, rel=1e-3)
    for row in rows:
        assert "fitted to the grid's 10.00 m" in row.note
        assert "exceeds grid size" not in row.note


@needs_real_data
def test_fit_off_leaves_scale_one_and_keeps_the_exceeds_note():
    options = ImportOptions(grid_id="G", axis="y", spacing=0.5, grid_size_along=10.0)
    rows = plan_import(REAL_DZT, options)
    recompute_offsets(rows, options)
    assert all(r.scale == 1.0 for r in rows)
    by_name = {r.path.stem: r for r in rows}
    assert "exceeds grid size along y" in by_name["FILE__008"].note
    assert all("fitted to the grid's" not in r.note for r in rows)


def test_fit_without_a_grid_length_says_so(tmp_path):
    path = synthetic_dzt(tmp_path, "FILE__001.DZT", n_traces=660)
    options = ImportOptions(grid_id="G", axis="y", spacing=0.5, fit_to_grid=True)
    rows = plan_import([path], options)
    recompute_offsets(rows, options)
    recompute_offsets(rows, options)
    assert rows[0].scale == 1.0
    assert rows[0].note.count("cannot be fitted without a known grid length") == 1


def test_toggling_fit_back_and_forth_leaves_no_stale_note(tmp_path):
    path = synthetic_dzt(tmp_path, "FILE__001.DZT", n_traces=720)  # 12 m
    off = ImportOptions(grid_id="G", axis="y", spacing=0.5, grid_size_along=10.0)
    on = dataclasses.replace(off, fit_to_grid=True)
    rows = plan_import([path], off)
    exceeds = rows[0].note
    assert "exceeds grid size along" in exceeds
    recompute_offsets(rows, on)
    assert "fitted to the grid's 10.00 m" in rows[0].note
    assert "exceeds" not in rows[0].note
    assert rows[0].scale == pytest.approx(10.0 / (719 / 60))
    recompute_offsets(rows, off)
    assert rows[0].note == exceeds
    assert rows[0].scale == 1.0


def test_fit_at_import_ignores_start_along_and_lands_on_both_edges(tmp_path):
    from nsgeo_qgis.line_edit import is_fitted, span_m

    paths = [
        synthetic_dzt(tmp_path, f"FILE__00{i}.DZT", n_traces=n) for i, n in ((1, 660), (2, 540))
    ]
    base = ImportOptions(grid_id="G", axis="y", spacing=0.5, start_along=0.5, grid_size_along=10.0)
    on = dataclasses.replace(base, fit_to_grid=True)
    rows = plan_import(paths, on)
    recompute_offsets(rows, on)
    lines = rows_to_lines(rows, on)
    assert len(lines) == len(rows)  # zip(strict=) needs Python 3.10; CI runs 3.9
    for line, row in zip(lines, rows):
        along = line.distance_along()
        assert {round(along[0], 9), round(along[-1], 9)} == {0.0, 10.0}
        span = span_m(row.n_traces, row.traces_per_metre)
        assert is_fitted(line.placement, span, 10.0)
    recompute_offsets(rows, base)
    starts = [ln.distance_along()[0] for ln in rows_to_lines(rows, base)]
    assert starts == pytest.approx([0.5, 10.5])


def test_a_big_stretch_or_squeeze_is_named_in_the_fitted_note(tmp_path):
    short = synthetic_dzt(tmp_path, "FILE__001.DZT", n_traces=420)  # 7 m on a 10 m grid
    long = synthetic_dzt(tmp_path, "FILE__002.DZT", n_traces=900)  # 15 m on a 10 m grid
    near = synthetic_dzt(tmp_path, "FILE__003.DZT", n_traces=540)  # 9 m: ~11%
    options = ImportOptions(
        grid_id="G", axis="y", spacing=0.5, grid_size_along=10.0, fit_to_grid=True
    )
    rows = plan_import([short, long, near], options)
    for _ in range(2):  # a replan must not duplicate the clause
        recompute_offsets(rows, options)
    stretched, squeezed, slight = rows
    pct = f"{abs(stretched.scale - 1):.0%}"
    assert stretched.scale > 1.2
    expected = f"fitted to the grid's 10.00 m (scale ×{stretched.scale:.4f}), stretches it by {pct}"
    assert expected in stretched.note
    assert stretched.note.count("stretches it by") == 1
    assert f"compresses it by {abs(squeezed.scale - 1):.0%}" in squeezed.note
    assert squeezed.note.count("compresses it by") == 1
    assert "stretches" not in slight.note and "compresses" not in slight.note
    off = dataclasses.replace(options, fit_to_grid=False)
    recompute_offsets(rows, off)
    assert all("stretches" not in r.note and "compresses" not in r.note for r in rows)


# ---- M21a: every registered format ------------------------------------------


def test_the_file_filter_lists_every_registered_format():
    assert radar_file_filter() == (
        "All radar files (*.dzt *.DZT *.dt1 *.DT1 *.rd3 *.RD3 *.rd7 *.RD7 "
        "*.sgy *.SGY *.segy *.SEGY);;"
        "GSSI DZT (*.dzt *.DZT);;Sensors & Software DT1 (*.dt1 *.DT1);;"
        "MALÅ (*.rd3 *.RD3 *.rd7 *.RD7);;SEG-Y (*.sgy *.SGY *.segy *.SEGY);;All files (*)"
    )


def test_plan_import_reads_a_dt1_beside_a_dzt_and_explains_the_rest(tmp_path):
    dzt = synthetic_dzt(tmp_path, "FILE__001.DZT")
    dt1 = synthetic_dt1(tmp_path, "LINE02.DT1", n_traces=44)
    cmp_ = synthetic_dt1(tmp_path, "CMP03.DT1", survey_mode="CMP/WARR")
    lost = synthetic_dt1(tmp_path, "LINE04.DT1")
    lost.with_suffix(".HD").unlink()
    other = tmp_path / "notes05.xyz"
    other.write_bytes(b"")
    rows = {r.path.name: r for r in plan_import([dzt, dt1, cmp_, lost, other], OPTS)}

    assert rows["FILE__001.DZT"].include and rows["FILE__001.DZT"].placeable
    line = rows["LINE02.DT1"]
    assert line.include and line.placeable and line.n_traces == 44
    assert line.traces_per_metre == pytest.approx(4.0) and line.length_m == pytest.approx(11.0)
    assert "header ε 0 is outside" in line.note  # a DT1's .HD has no dielectric

    sounding = rows["CMP03.DT1"]
    assert not sounding.include and not sounding.placeable
    assert sounding.not_a_profile == "a CMP/WARR velocity sounding, not a profile"
    assert "a CMP/WARR velocity sounding, not a profile" in sounding.note
    assert "time-triggered" not in sounding.note

    assert not rows["LINE04.DT1"].include
    assert "cannot read header: no LINE04.HD beside it" in rows["LINE04.DT1"].note
    assert not rows["notes05.xyz"].include
    assert rows["notes05.xyz"].note.endswith(
        "cannot read header: nsgeo does not read .xyz files; "
        "it reads .dzt, .dt1, .rd3, .rd7, .sgy, .segy"
    )
    assert [ln.path.name for ln in rows_to_lines(list(rows.values()), OPTS)] == [
        "FILE__001.DZT",
        "LINE02.DT1",
    ]


def test_a_readers_notes_reach_the_row_once_however_often_it_is_replanned(tmp_path):
    p = synthetic_dt1(tmp_path, "LINE01.DT1", timezero_point=None)
    rows = plan_import([p], OPTS)
    recompute_offsets(rows, OPTS)
    recompute_offsets(rows, OPTS)
    note = rows[0].note
    assert note.count("no time zero in its .HD: set one with a Time zero step") == 1
    assert "header ε 0 is outside" in note and rows[0].include


def test_rows_to_lines_gives_a_dt1_line_its_own_header(tmp_path):
    p = synthetic_dt1(tmp_path, "LINE01.DT1")
    (line,) = rows_to_lines(plan_import([p], OPTS), OPTS)
    assert isinstance(line.header, Dt1Header) and line.n_traces == 60


# ---- M21b: MALÅ, and the .rd7 of a pair preferred ---------------------------

MALA_TIME_ZERO = "time zero is not read from a MALÅ .rad: set one with a Time zero step"
LESSER = "the same traces as DAT_0001.rd7, which is also chosen: left unticked"


def test_of_a_chosen_pair_only_the_rd7_is_ticked(tmp_path):
    rd7, rd3 = synthetic_mala_pair(tmp_path, "DAT_0001")
    rows = {r.path.name: r for r in plan_import([rd3, rd7], OPTS)}
    best, lesser = rows["DAT_0001.rd7"], rows["DAT_0001.rd3"]
    assert best.include and best.placeable and LESSER not in best.note
    assert not lesser.include and lesser.placeable and LESSER in lesser.note
    for row in (best, lesser):
        assert MALA_TIME_ZERO in row.note and "header ε 0 is outside" in row.note
    assert [ln.path.name for ln in rows_to_lines(list(rows.values()), OPTS)] == ["DAT_0001.rd7"]


def test_a_replan_neither_reticks_the_lesser_file_nor_repeats_its_note(tmp_path):
    rd7, rd3 = synthetic_mala_pair(tmp_path, "DAT_0001")
    rows = plan_import([rd7, rd3], OPTS)
    recompute_offsets(rows, OPTS)
    recompute_offsets(rows, OPTS)
    lesser = next(r for r in rows if r.path == rd3)
    assert not lesser.include and lesser.note.count(LESSER) == 1
    lesser.include = True  # ticked by hand: kept, and imported
    recompute_offsets(rows, OPTS)
    assert lesser.include
    assert sorted(ln.path.name for ln in rows_to_lines(rows, OPTS)) == [
        "DAT_0001.rd3",
        "DAT_0001.rd7",
    ]


def test_the_same_stem_in_two_folders_is_two_lines(tmp_path):
    a = synthetic_mala(tmp_path / "survey-1", "DAT_0001.rd3")
    b = synthetic_mala(tmp_path / "survey-2", "DAT_0001.rd7")
    rows = plan_import([a, b], OPTS)
    assert all(r.include for r in rows)
    assert all("which is also chosen" not in r.note for r in rows)


def test_a_preferred_file_that_does_not_read_leaves_the_other_ticked(tmp_path):
    rd7, rd3 = synthetic_mala_pair(tmp_path, "DAT_0001")
    rd7.write_bytes(rd7.read_bytes()[:-4])
    rows = {r.path.suffix: r for r in plan_import([rd7, rd3], OPTS)}
    assert rows[".rd3"].include and "which is also chosen" not in rows[".rd3"].note
    assert not rows[".rd7"].include
    assert "cannot read header: " in rows[".rd7"].note and "refusing to guess" in rows[".rd7"].note


def test_a_lone_rd3_is_ticked(tmp_path):
    (row,) = plan_import([synthetic_mala(tmp_path, "DAT_0002.rd3")], OPTS)
    assert row.include and row.placeable and MALA_TIME_ZERO in row.note
    assert row.traces_per_metre == pytest.approx(2.0)  # the writer's 0.5 m interval


# ---- M21c: SEG-Y from RadExplorer -------------------------------------------

SEGY_STATIC = "its traces carry a static shift of up to 700 ns: read as recorded, without it"


def test_a_static_shifted_segy_is_ticked_with_its_notes(tmp_path):
    p = synthetic_segy(tmp_path, "LINE01.sgy", n_traces=30, statics_ns=[700] + [5] * 29)
    (row,) = plan_import([p], OPTS)
    assert row.include and row.placeable and row.n_traces == 30
    assert SEGY_STATIC in row.note and "header ε 0 is outside" in row.note


def test_a_segy_whose_wheel_jumped_is_ticked_with_the_jump_note(tmp_path):
    x = [68 * i for i in range(20)] + [68 * 19 + 3000 + 68 * i for i in range(10)]
    (row,) = plan_import([synthetic_segy(tmp_path, "LINE02.sgy", n_traces=30, x_mm=x)], OPTS)
    assert row.include and row.placeable
    assert "its trace coordinates jump at 1 trace, the largest 3 m at trace 21" in row.note


def test_a_segy_from_other_software_is_listed_unticked_with_why(tmp_path):
    from tests.segy_data import OTHER_TEXT

    (row,) = plan_import([synthetic_segy(tmp_path, "OTHER.sgy", text=OTHER_TEXT)], OPTS)
    assert not row.include
    assert "cannot read header: not a RadExplorer SEG-Y, the only kind nsgeo reads yet" in row.note


def _row(i, length, offset, include=True):
    return ImportRow(
        Path(f"L{i}.DZT"),
        f"L{i}",
        offset,
        1,
        0.0,
        int(length * 10),
        length,
        10.0,
        None,
        include=include,
    )


def test_suggest_size_rounds_up_and_says_where_the_numbers_came_from():
    rows = [_row(i, 29.6 if i == 3 else 28.0, 0.25 + 0.5 * i) for i in range(21)]
    s = suggest_size(rows, ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.25))
    assert (s.size_x, s.size_y, s.spacing) == (11.0, 30.0, 0.5)
    assert s.text == "longest line 29.60 m; 21 line(s) × 0.5 m = 10.50 m across"


def test_suggest_size_puts_along_on_x_when_the_lines_run_along_x():
    rows = [_row(i, 29.6, 0.25 + 0.5 * i) for i in range(21)]
    s = suggest_size(rows, ImportOptions(grid_id="", axis="x", spacing=0.5, first_offset=0.25))
    assert (s.size_x, s.size_y) == (30.0, 11.0)


def test_suggest_size_leaves_out_unticked_rows():
    rows = [_row(0, 20.0, 0.25), _row(1, 50.0, 0.75, include=False), _row(2, 20.0, 0.75)]
    s = suggest_size(rows, ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.25))
    assert (s.size_x, s.size_y) == (1.0, 20.0)
    assert s.text == "longest line 20.00 m; 2 line(s) × 0.5 m = 1.00 m across"


def test_suggest_size_names_both_ends_when_the_margins_are_not_half_the_spacing():
    rows = [_row(i, 20.0, 0.5 * i) for i in range(3)]  # lines on the edge: 0, 0.5, 1.0
    s = suggest_size(rows, ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.0))
    assert s.size_x == 1.0
    assert s.text == "longest line 20.00 m; 3 line(s) from 0.00 to 1.00 m = 1.00 m across"


def test_suggest_size_adds_start_along_unless_fitting():
    rows = [_row(0, 20.0, 0.25)]
    opts = ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.25, start_along=1.0)
    assert suggest_size(rows, opts).size_y == 21.0  # a whole number rounds to itself
    assert suggest_size(rows, dataclasses.replace(opts, fit_to_grid=True)).size_y == 20.0


def test_suggest_size_is_none_without_a_ticked_row():
    opts = ImportOptions(grid_id="", axis="y", spacing=0.5)
    assert suggest_size([], opts) is None
    assert suggest_size([_row(0, 20.0, 0.25, include=False)], opts) is None


def test_suggest_size_names_start_along_and_shows_a_just_over_length():
    opts = ImportOptions(grid_id="", axis="y", spacing=0.5, first_offset=0.25)
    s = suggest_size([_row(0, 30.03, 0.25)], opts)
    assert s.text.startswith("longest line 30.03 m")
    assert s.size_y == 31.0
    s = suggest_size([_row(0, 29.6, 0.25)], dataclasses.replace(opts, start_along=0.5))
    assert s.text.startswith("longest line 29.60 m + start 0.50 m")
    assert s.size_y == 31.0
