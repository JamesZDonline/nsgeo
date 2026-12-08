"""Trims: runs of traces taken out of a line (trim spec §5.1).

A trim is a closed range of ORIGINAL 0-based trace numbers. Trace numbers
never change when a trim is added, so a trim, a pick and a mark all name the
same trace. A line holds two sorted tuples of trims: the rows the user has
trimmed, which never overlap one another, and the suggested rows the user has
kept, which may overlap anything.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

TRIM_KINDS = ("spin", "yours")


@dataclass(frozen=True)
class Trim:
    first: int
    last: int
    kind: str = "yours"
    reason: str = ""

    def __post_init__(self) -> None:
        if self.first < 0 or self.last < self.first:
            raise ValueError(f"trim needs 0 <= first <= last, got {self.first}..{self.last}")
        if self.kind not in TRIM_KINDS:
            raise ValueError(f"trim kind must be one of {TRIM_KINDS}, got {self.kind!r}")

    @property
    def n(self) -> int:
        return self.last - self.first + 1

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"first": self.first, "last": self.last, "kind": self.kind}
        if self.reason:
            out["reason"] = self.reason
        return out

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Trim:
        return cls(
            first=int(d["first"]),
            last=int(d["last"]),
            kind=str(d.get("kind", "yours")),
            reason=str(d.get("reason", "")),
        )


def _clipped(trims: Sequence[Trim], new: Trim) -> list[tuple[int, int]]:
    """The parts of `new` that no row of `trims` covers, as (first, last), ascending."""
    pieces = [(new.first, new.last)]
    for t in trims:
        cut: list[tuple[int, int]] = []
        for a, b in pieces:
            if t.last < a or t.first > b:
                cut.append((a, b))
                continue
            if a < t.first:
                cut.append((a, t.first - 1))
            if b > t.last:
                cut.append((t.last + 1, b))
        pieces = cut
    return sorted(pieces)


def add_trim(trims: tuple[Trim, ...], new: Trim) -> tuple[Trim, ...]:
    """`new` clipped against `trims` and added. A clip that splits it keeps the
    longer part (the earlier on a tie); nothing left returns `trims`."""
    pieces = _clipped(trims, new)
    if not pieces:
        return trims
    a, b = max(pieces, key=lambda p: p[1] - p[0])
    return tuple(sorted((*trims, replace(new, first=a, last=b)), key=lambda t: t.first))


def add_trim_pieces(trims: tuple[Trim, ...], new: Trim) -> tuple[Trim, ...]:
    """`new` clipped against `trims`, every part left added as its own row (with
    `new`'s kind and reason). A suggestion straddling a smaller trim is trimmed on
    both sides; `add_trim` would keep only the longer. Nothing left returns `trims`."""
    pieces = _clipped(trims, new)
    if not pieces:
        return trims
    added = (replace(new, first=a, last=b) for a, b in pieces)
    return tuple(sorted((*trims, *added), key=lambda t: t.first))


def move_trim(trims: Sequence[Trim], index: int, first: int, last: int) -> tuple[Trim, ...]:
    """Row `index` with new edges, clamped to its neighbours so nothing overlaps."""
    rows = list(trims)
    if index > 0:
        first = max(first, rows[index - 1].last + 1)
    if index < len(rows) - 1:
        last = min(last, rows[index + 1].first - 1)
    first = max(first, 0)
    if last < first:
        return tuple(rows)
    rows[index] = replace(rows[index], first=first, last=last)
    return tuple(rows)


def remove_trim(trims: Sequence[Trim], index: int) -> tuple[Trim, ...]:
    return tuple(t for i, t in enumerate(trims) if i != index)


def kept_index(n_traces: int, trims: Sequence[Trim]) -> np.ndarray:
    """Original trace numbers that survive `trims`, ascending."""
    keep = np.ones(max(n_traces, 0), dtype=bool)
    for t in trims:
        keep[t.first : t.last + 1] = False
    return np.flatnonzero(keep)


def clip_trims(trims: Sequence[Trim], n_traces: int) -> tuple[tuple[Trim, ...], int]:
    """`trims` clipped to a file of `n_traces`, and how many fell wholly past
    the end and were dropped."""
    out: list[Trim] = []
    dropped = 0
    for t in trims:
        if t.first >= n_traces:
            dropped += 1
        else:
            out.append(replace(t, last=min(t.last, n_traces - 1)))
    return tuple(out), dropped


def mostly_covered(first: int, last: int, rows: Sequence[Trim]) -> bool:
    """More than half of `first..last` lies inside `rows`."""
    mask = np.zeros(last - first + 1, dtype=bool)
    for r in rows:
        lo, hi = max(first, r.first), min(last, r.last)
        if lo <= hi:
            mask[lo - first : hi - first + 1] = True
    return 2 * int(mask.sum()) > mask.size
