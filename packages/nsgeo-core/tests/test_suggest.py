"""Finding the spin traces in a raw record (synthetic: a random field per trace
plus a repeated block)."""

from __future__ import annotations

import numpy as np
from nsgeo.geometry.spacing import MIN_GAP_M
from nsgeo.suggest import (
    MARK_SNAP,
    REPEAT_BRIDGE,
    REPEAT_MIN_TRACES,
    Suggestion,
    find_repeats,
    min_spin_traces,
    skip_rows_for,
    step_change,
)

ROWS = 64


def _record(n: int, blocks: list[tuple[int, int]], seed: int = 0) -> np.ndarray:
    """`n` independent random traces; each (first, last) block holds copies of
    its first trace with a whisper of noise."""
    rng = np.random.default_rng(seed)
    data = rng.normal(size=(ROWS, n))
    for first, last in blocks:
        for i in range(first, last + 1):
            data[:, i] = data[:, first] + 0.01 * rng.normal(size=ROWS)
    return data


def test_the_constants_are_the_measured_ones() -> None:
    assert (REPEAT_MIN_TRACES, REPEAT_BRIDGE, MARK_SNAP) == (10, 2, 3)


def test_step_change_has_one_entry_per_step_and_is_small_on_copies() -> None:
    data = _record(60, [(20, 40)])
    d = step_change(data, 0)
    assert d.shape == (59,)
    assert d[20:40].max() < 0.1 * np.median(d)
    assert d[10] > 0.5 * np.median(d)


def test_step_change_drops_the_rows_above_skip() -> None:
    data = _record(30, [(5, 20)])
    data[:10, :] = 1e6 * np.random.default_rng(1).normal(size=(10, 30))
    assert step_change(data, 10)[5:20].max() < 0.2


def test_ten_quiet_steps_are_found() -> None:
    # 11 traces, 10 quiet steps: the REPEAT_MIN_TRACES boundary.
    got = find_repeats(_record(80, [(30, 40)]), skip_rows=0)
    assert got == [Suggestion(30, 40, "11 near-identical traces")]


def test_nine_quiet_steps_are_not() -> None:
    assert find_repeats(_record(80, [(30, 39)]), skip_rows=0) == []


def test_a_bridge_of_two_loud_steps_merges() -> None:
    # Two blocks of 10 quiet steps, two loud steps between: 20-30 and 32-42.
    got = find_repeats(_record(80, [(20, 30), (32, 42)]), skip_rows=0)
    assert [(s.first, s.last) for s in got] == [(20, 42)]


def test_three_loud_steps_do_not() -> None:
    got = find_repeats(_record(80, [(20, 30), (33, 43)]), skip_rows=0)
    assert [(s.first, s.last) for s in got] == [(20, 30), (33, 43)]


def test_edges_snap_to_a_mark_within_three() -> None:
    # The run is 30-45. A mark at 28 puts the start at the trace after it; a
    # mark at 47 puts the end on it.
    got = find_repeats(_record(80, [(30, 45)]), skip_rows=0, marks=[28, 47])
    assert got == [Suggestion(29, 47, "19 near-identical traces; operator marks at 28 and 47")]


def test_one_mark_is_named_alone() -> None:
    got = find_repeats(_record(80, [(30, 45)]), skip_rows=0, marks=[45])
    assert got == [Suggestion(30, 45, "16 near-identical traces; operator mark at 45")]


def test_not_from_four_away() -> None:
    got = find_repeats(_record(80, [(30, 45)]), skip_rows=0, marks=[25, 50])
    assert got == [Suggestion(30, 45, "16 near-identical traces")]


def test_a_squeeze_overlapping_merges_in() -> None:
    got = find_repeats(_record(80, [(30, 45)]), skip_rows=0, squeezed=[(40, 52)])
    assert got == [Suggestion(30, 52, "23 near-identical traces")]


def test_a_squeeze_alone_is_its_own_suggestion() -> None:
    got = find_repeats(_record(80, [(30, 45)]), skip_rows=0, squeezed=[(60, 70)])
    assert got == [
        Suggestion(30, 45, "16 near-identical traces"),
        Suggestion(60, 70, "squeezed by the GPS"),
    ]


def test_no_traces_or_one_find_nothing() -> None:
    assert find_repeats(np.zeros((ROWS, 0)), skip_rows=0) == []
    assert find_repeats(np.zeros((ROWS, 1)), skip_rows=0) == []


def test_skip_rows_for_is_ten_below_the_first_break() -> None:
    data = np.zeros((100, 20))
    data[30:, :] = 1.0
    assert skip_rows_for(data) == 40
    assert skip_rows_for(np.zeros((100, 20))) == 10


def test_a_mark_beyond_the_end_is_ignored() -> None:
    got = find_repeats(_record(50, [(35, 49)]), skip_rows=0, marks=[51])
    assert got == [Suggestion(35, 49, "15 near-identical traces")]


def test_a_negative_mark_is_ignored() -> None:
    got = find_repeats(_record(50, [(1, 15)]), skip_rows=0, marks=[-2])
    assert got == [Suggestion(1, 15, "15 near-identical traces")]


def test_a_start_snap_cannot_leave_the_line() -> None:
    # A mark on the last trace would put the start at trace 50.
    got = find_repeats(_record(50, [(35, 49)]), skip_rows=0, marks=[49])
    assert all(0 <= s.first <= s.last <= 49 for s in got)


def test_squeezes_outside_the_line_are_clipped() -> None:
    got = find_repeats(_record(50, []), skip_rows=0, squeezed=[(40, 60), (70, 80)])
    assert got == [Suggestion(40, 49, "squeezed by the GPS")]


# A spin fills a carry, and a carry is a gap only at MIN_GAP_M or more, so a
# suggestion spans at least MIN_GAP_M of the wheel's traces (walkthrough F1).


def test_min_spin_traces_is_a_min_gap_of_wheel_traces() -> None:
    assert MIN_GAP_M == 0.5
    assert min_spin_traces(60.0) == 30
    assert min_spin_traces(61.0) == 31  # 30.5 rounds up: a spin covers the whole gap


def test_min_spin_traces_falls_back_to_the_floor() -> None:
    for tpm in (0.0, -5.0, float("nan"), float("inf")):
        assert min_spin_traces(tpm) == REPEAT_MIN_TRACES
    assert min_spin_traces(10.0) == REPEAT_MIN_TRACES  # 5 traces: the floor still holds


def test_a_repeat_shorter_than_half_a_metre_is_not_suggested() -> None:
    # 29 traces at 60 traces/m: under 0.5 m of wheel.
    assert find_repeats(_record(120, [(30, 58)]), skip_rows=0, traces_per_metre=60.0) == []


def test_a_repeat_of_half_a_metre_is() -> None:
    got = find_repeats(_record(120, [(30, 59)]), skip_rows=0, traces_per_metre=60.0)
    assert got == [Suggestion(30, 59, "30 near-identical traces")]


def test_a_squeeze_shorter_than_half_a_metre_is_not_suggested() -> None:
    got = find_repeats(
        _record(120, []), skip_rows=0, squeezed=[(10, 38), (60, 89)], traces_per_metre=60.0
    )
    assert got == [Suggestion(60, 89, "squeezed by the GPS")]


def test_a_short_repeat_a_squeeze_lengthens_is_suggested() -> None:
    # 16 traces of repeat plus an overlapping squeeze: 30 traces in all.
    got = find_repeats(
        _record(120, [(30, 45)]), skip_rows=0, squeezed=[(40, 59)], traces_per_metre=60.0
    )
    assert got == [Suggestion(30, 59, "30 near-identical traces")]


def test_the_length_is_judged_after_the_snap() -> None:
    # 30-59 is 30 traces; a mark at 31 starts it at 32, leaving 28.
    got = find_repeats(_record(120, [(30, 59)]), skip_rows=0, marks=[31], traces_per_metre=60.0)
    assert got == []
