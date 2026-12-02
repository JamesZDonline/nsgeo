"""Finding the spin traces in a raw record (M17c, #241).

In plain words: a crew carries the cart over an obstacle, then spins the wheel
in place, which records the same ground over and over. Those traces barely
differ from their neighbours.

- Over the raw record, with the mean trace removed and the rows above the
  direct wave dropped, each step's change is `‖xᵢ₊₁ − xᵢ‖ / ‖xᵢ‖`.
- A step is quiet when its change is under `REPEAT_FACTOR` of the line's median
  change.
- A suggestion is a run of at least `REPEAT_MIN_TRACES` quiet steps; runs with
  at most `REPEAT_BRIDGE` loud steps between them merge. A run of quiet steps
  `i..j` covers traces `i..j + 1`.
- An edge within `MARK_SNAP` traces of an operator mark snaps to it: the end to
  the marked trace, the start to the trace after it (the operator marks, then
  spins).
- GPS-squeezed stretches that overlap a suggestion merge into it; on their own
  they are a suggestion too.

Pure numpy, from the raw record, so processing never changes the result.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from nsgeo.processing.base import Radargram
from nsgeo.processing.timezero import first_break_row

__all__ = [
    "MARK_SNAP",
    "REPEAT_BRIDGE",
    "REPEAT_FACTOR",
    "REPEAT_MIN_TRACES",
    "SKIP_BELOW_BREAK",
    "Suggestion",
    "find_repeats",
    "skip_rows_for",
    "step_change",
]

REPEAT_FACTOR: float = 0.35
"""A step is quiet when its change is under this fraction of the median change."""

REPEAT_MIN_TRACES: int = 10
"""The quiet steps a run needs to be suggested."""

REPEAT_BRIDGE: int = 2
"""Loud steps a run may have inside it and still be one run."""

MARK_SNAP: int = 3
"""An edge this close (in traces) to an operator mark snaps to it."""

SKIP_BELOW_BREAK: int = 10
"""Rows kept clear below the first break when measuring change."""


@dataclass(frozen=True)
class Suggestion:
    """A stretch of traces `first..last` (inclusive, original numbers) that
    looks like spin filler, and why."""

    first: int
    last: int
    reason: str


def skip_rows_for(data: np.ndarray) -> int:
    """The rows to drop above the measure: the raw record's first break plus
    `SKIP_BELOW_BREAK`, so the direct wave stays out of it."""
    return first_break_row(Radargram(np.asarray(data, dtype=float), 1.0, 0.0)) + SKIP_BELOW_BREAK


def step_change(data: np.ndarray, skip_rows: int) -> np.ndarray:
    """Per step `i -> i + 1`: `‖xᵢ₊₁ − xᵢ‖ / ‖xᵢ‖` on `data[skip_rows:]` with the
    mean trace removed. Length `n_traces - 1`. A step from an all-zero trace is
    `inf` unless the next is too (then 0)."""
    n = data.shape[1]
    if n < 2:
        return np.zeros(0)
    x = np.nan_to_num(np.asarray(data[skip_rows:], dtype=float))
    if x.shape[0] == 0:
        return np.zeros(n - 1)
    x = x - x.mean(axis=1, keepdims=True)
    num = np.linalg.norm(np.diff(x, axis=1), axis=0)
    den = np.linalg.norm(x[:, :-1], axis=0)
    out = np.full(n - 1, np.inf)
    ok = den > 0
    out[ok] = num[ok] / den[ok]
    out[~ok & (num == 0)] = 0.0
    return out


def _quiet_runs(quiet: np.ndarray) -> list[tuple[int, int]]:
    """`(first_step, last_step)` runs of at least `REPEAT_MIN_TRACES` quiet
    steps, those at most `REPEAT_BRIDGE` loud steps apart merged into one."""
    runs: list[list[int]] = []
    i = 0
    while i < quiet.size:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j < quiet.size and quiet[j]:
            j += 1
        if j - i >= REPEAT_MIN_TRACES:
            if runs and i - runs[-1][1] - 1 <= REPEAT_BRIDGE:
                runs[-1][1] = j - 1
            else:
                runs.append([i, j - 1])
        i = j
    return [(a, b) for a, b in runs]


def _union(spans: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """Overlapping or touching spans merged, in order."""
    merged: list[list[int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _snap(first: int, last: int, marks: Sequence[int]) -> tuple[int, int, list[int]]:
    """Snap each edge to the nearest mark within `MARK_SNAP`. Returns the new
    edges and the marks used, start first."""
    used: list[int] = []
    near_first = [m for m in marks if abs(m - first) <= MARK_SNAP]
    near_last = [m for m in marks if abs(m - last) <= MARK_SNAP]
    new_first, new_last = first, last
    if near_first:
        m = min(near_first, key=lambda m: abs(m - first))
        new_first = m + 1
        used.append(m)
    if near_last:
        m = min(near_last, key=lambda m: abs(m - last))
        new_last = m
        used.append(m)
    if new_first > new_last:  # a snap must not invert the stretch (or leave the line)
        return first, last, []
    return new_first, new_last, used


def find_repeats(
    data: np.ndarray,
    *,
    skip_rows: int,
    marks: Sequence[int] = (),
    squeezed: Sequence[tuple[int, int]] = (),
) -> list[Suggestion]:
    """The stretches of `data` (rows x traces, raw) that look like spin filler,
    in trace order. `marks` are the operator's DZX scans; `squeezed` the GPS
    line's `(first, last)` squeezed stretches."""
    n = data.shape[1]
    # Nothing outside the line: marks beyond it are ignored, squeezes clipped.
    marks = [m for m in marks if 0 <= m < n]
    squeezed = [(max(a, 0), min(b, n - 1)) for a, b in squeezed if a < n and b >= 0]
    squeezed = [(a, b) for a, b in squeezed if a <= b]
    d = step_change(data, skip_rows)
    repeats: list[tuple[int, int]] = []
    if d.size:
        finite = d[np.isfinite(d)]
        med = float(np.median(finite)) if finite.size else 0.0
        if med > 0:
            repeats = [(a, b + 1) for a, b in _quiet_runs(d < REPEAT_FACTOR * med)]
    out: list[Suggestion] = []
    # A squeeze overlapping a repeat folds in; the rest stand alone.
    lonely = [(a, b) for a, b in squeezed if not any(a <= r1 and r0 <= b for r0, r1 in repeats)]
    for a, b in _union([*repeats, *(s for s in squeezed if s not in lonely)]):
        first, last, used = _snap(a, b, marks)
        reason = f"{last - first + 1} near-identical traces"
        if len(used) == 2:
            reason += f"; operator marks at {used[0]} and {used[1]}"
        elif used:
            reason += f"; operator mark at {used[0]}"
        out.append(Suggestion(first, last, reason))
    out.extend(Suggestion(a, b, "squeezed by the GPS") for a, b in _union(lonely))
    return sorted(out, key=lambda s: s.first)
