"""Qt-free placement rules for editing lines (line editing spec §3 call 1).

One rule runs through all of it: a line's Start is measured from the edge it
starts at. A forward line starts at the near edge, so its inset from that
edge is `start_along`; a reversed line starts at the far edge, so its inset
is `length - start_along`. Flipping a line, moving it to a grid of another
length, and a grid changing length all keep that inset and recompute
`start_along` from it. They are one rule, not three, so they cannot drift
apart. An inset can be negative: a line that starts past its edge (Grid 5's
reversed lines, written when the grid was 1 m longer) keeps its overhang.

No Qt and no `qgis` imports, so all of it runs on the normal CI matrix and
the Edit lines table, the Survey panel and `SiteSession` share one copy.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass

from nsgeo.geometry import Grid, GridPlacement, TrackPlacement

# The Note's "a few centimetres": a Start closer to its edge than this is at it.
START_TOLERANCE_M = 0.05
# Two placements whose floats differ by no more than this are the same one,
# so a double flip (15 - (15 - 0.3) != 0.3 exactly) reads as no change.
SAME_M = 1e-9
# The Note flags a scale this far from 1 (placement corrections plan, call 8).
SCALE_NOTE = 0.2

REMOVED = "was removed from the site while the table was open"
CHANGED_ELSEWHERE = "changed elsewhere while the table was open"


def traverse_key(mag_key: str, row: int) -> str:
    """The key of a magnetometer file's traverse: its file's key, then the 1-based row."""
    return f"{mag_key}#{row + 1}"


def traverse_row(key: str) -> int:
    """The row `traverse_key` made `key` from. `ValueError` for any other key."""
    head, sep, tail = key.rpartition("#")
    if not sep or not head or not tail.isdecimal() or int(tail) < 1:
        raise ValueError(f"{key!r} is not a traverse key")
    return int(tail) - 1


def length_along(grid: Grid, axis: str) -> float:
    """How far a line on `axis` can run: `size_y` for y lines, else `size_x`."""
    return grid.size_y if axis == "y" else grid.size_x


def width_across(grid: Grid, axis: str) -> float:
    """The other size: what the offsets of lines on `axis` range over."""
    return grid.size_x if axis == "y" else grid.size_y


def edge_inset(placement: GridPlacement, length: float) -> float:
    """How far the line starts inside the edge it starts at."""
    return placement.start_along if placement.direction == 1 else length - placement.start_along


def start_at_inset(direction: int, inset: float, length: float) -> float:
    """The inverse of `edge_inset`."""
    return inset if direction == 1 else length - inset


def span_m(n_traces: int, traces_per_metre: float) -> float:
    """The distance the wheel recorded from first trace to last, or 0.0 when
    there is no distance axis or fewer than two traces (placement
    corrections plan, call 5)."""
    if traces_per_metre <= 0 or n_traces < 2:
        return 0.0
    return (n_traces - 1) / traces_per_metre


def fit_scale(span: float, length: float) -> float:
    """The scale that makes a line of recorded `span` exactly `length` long."""
    if span <= 0 or length <= 0:
        raise ValueError(f"cannot fit a span of {span} to a length of {length}")
    return length / span


def is_fitted(placement: GridPlacement, span: float, length: float) -> bool:
    """Whether a line sits fitted to its grid: a scale other than 1, and both
    recorded ends on the grid's two edges. The ends are judged without
    `travel_shift` (placement corrections plan, calls 4 and 7)."""
    if abs(placement.scale - 1.0) <= SAME_M:
        return False
    first = placement.start_along
    last = first + placement.direction * placement.scale * span
    ends = sorted((first, last))
    return abs(ends[0]) <= START_TOLERANCE_M and abs(ends[1] - length) <= START_TOLERANCE_M


def followed_length(
    placement: GridPlacement, old_length: float, new_length: float, span: float = 0.0
) -> GridPlacement:
    """The placement after its grid's length changed: a fitted line is fitted
    again to the new length (placement corrections plan, call 7); otherwise a
    reversed line keeps its inset from the far edge and moves with it, and a
    forward line stays."""
    if span > 0 and is_fitted(placement, span, old_length):
        inset = edge_inset(placement, old_length)
        return dataclasses.replace(
            placement,
            start_along=start_at_inset(placement.direction, inset, new_length),
            scale=fit_scale(span, new_length),
        )
    if placement.direction == 1:
        return placement
    inset = edge_inset(placement, old_length)
    return dataclasses.replace(placement, start_along=start_at_inset(-1, inset, new_length))


def same_placement(a: GridPlacement, b: GridPlacement) -> bool:
    return (
        a.grid_id == b.grid_id
        and a.axis == b.axis
        and a.direction == b.direction
        and a.label == b.label
        and abs(a.offset - b.offset) <= SAME_M
        and abs(a.start_along - b.start_along) <= SAME_M
        and abs(a.scale - b.scale) <= SAME_M
        and abs(a.travel_shift - b.travel_shift) <= SAME_M
    )


def placement_note(placement: GridPlacement, grid: Grid) -> str:
    """What looks off about a placement on `grid`, or "". Judges the Start,
    the offset and the scale (line editing spec §3 call 8; placement
    corrections plan, call 8)."""
    length = length_along(grid, placement.axis)
    width = width_across(grid, placement.axis)
    d = edge_inset(placement, length)
    edge = "near" if placement.direction == 1 else "far"
    parts: list[str] = []
    if d < -START_TOLERANCE_M:
        parts.append(f"starts {-d:.2f} m past the {edge} edge")
    elif d > START_TOLERANCE_M:
        parts.append(f"starts {d:.2f} m inside the {edge} edge")
    if placement.offset < -START_TOLERANCE_M or placement.offset > width + START_TOLERANCE_M:
        parts.append(f"offset {placement.offset:.2f} m is outside the grid's {width:.2f} m width")
    if abs(placement.scale - 1.0) > SCALE_NOTE:
        verb = "stretches" if placement.scale > 1 else "compresses"
        parts.append(f"scale ×{placement.scale:.3f} {verb} it by {abs(placement.scale - 1):.0%}")
    return "; ".join(parts)


def _label(seen: str | None, edit: str | None) -> str | None:
    """The label an edit leaves: `None` keeps the seen one, `""` clears it."""
    if edit is None:
        return seen
    return edit or None


@dataclass(frozen=True)
class Inset:
    """A Start worked out when the edit is applied, against the length of the
    grid as it is then, not as the table saw it."""

    inset: float


@dataclass(frozen=True)
class Fit:
    """A scale worked out when the edit is applied, against the grid's length
    then: the twin of `Inset` (placement corrections plan, call 5)."""

    span: float


@dataclass(frozen=True)
class LineEdit:
    """One line's requested change, against the placement the table `seen`.
    `None` means unchanged."""

    key: str
    seen: GridPlacement
    label: str | None = None
    offset: float | None = None
    direction: int | None = None
    start_along: float | Inset | None = None
    grid_id: str | None = None
    scale: float | Fit | None = None
    travel_shift: float | None = None

    def placed(self, frames: Mapping[str, Grid]) -> GridPlacement:
        """`seen` with the set fields applied. `KeyError` for a grid that is
        not in `frames`."""
        p = self.seen
        g = self.grid_id or p.grid_id
        dirn = self.direction or p.direction
        length = length_along(frames[g], p.axis)
        if isinstance(self.start_along, Inset):
            start = start_at_inset(dirn, self.start_along.inset, length)
        elif self.start_along is not None:
            start = self.start_along
        elif g != p.grid_id or dirn != p.direction:
            inset = edge_inset(p, length_along(frames[p.grid_id], p.axis))
            start = start_at_inset(dirn, inset, length)
        else:
            start = p.start_along
        if isinstance(self.scale, Fit):
            scale = fit_scale(self.scale.span, length)
        else:
            scale = p.scale if self.scale is None else self.scale
        return GridPlacement(
            grid_id=g,
            axis=p.axis,
            offset=p.offset if self.offset is None else self.offset,
            start_along=start,
            direction=dirn,
            label=_label(p.label, self.label),
            scale=scale,
            travel_shift=p.travel_shift if self.travel_shift is None else self.travel_shift,
        )

    def _inset_now(self, frames: Mapping[str, Grid]) -> tuple[GridPlacement, Inset]:
        p = self.placed(frames)
        return p, Inset(edge_inset(p, length_along(frames[p.grid_id], p.axis)))

    def flipped(self, frames: Mapping[str, Grid]) -> LineEdit:
        p, inset = self._inset_now(frames)
        return dataclasses.replace(self, direction=-p.direction, start_along=inset)

    def snapped(self) -> LineEdit:
        return dataclasses.replace(self, start_along=Inset(0.0))

    def fitted(self, span: float) -> LineEdit:
        """Both recorded ends on the grid's edges, worked out at apply time
        (placement corrections plan, call 5)."""
        if span <= 0:
            raise ValueError(f"cannot fit a span of {span}")
        return dataclasses.replace(self, start_along=Inset(0.0), scale=Fit(span))

    def moved_to(self, grid_id: str, frames: Mapping[str, Grid]) -> LineEdit:
        _, inset = self._inset_now(frames)
        return dataclasses.replace(self, grid_id=grid_id, start_along=inset)

    def shifted(self, delta: float, frames: Mapping[str, Grid]) -> LineEdit:
        return dataclasses.replace(self, offset=self.placed(frames).offset + delta)

    def changes(self, frames: Mapping[str, Grid]) -> bool:
        return not same_placement(self.placed(frames), self.seen)


@dataclass(frozen=True)
class TrackEdit:
    """A GPS line's requested change against the placement the table `seen`.
    `None` means unchanged. Only the grid, label, destagger, Spacing and (for a
    line placed without RTK) smoothing can change; the fixes never move (spec C3,
    radar formats spec §16)."""

    key: str
    seen: TrackPlacement
    label: str | None = None
    grid_id: str | None = None
    travel_shift: float | None = None
    smooth_m: float | None = None
    even: bool | None = None  # Spacing: True is Even, False True distance; None as seen

    def placed(self, frames: Mapping[str, Grid]) -> TrackPlacement:
        """`seen` with the set fields applied. `KeyError` for a grid that is
        not in `frames`."""
        p = self.seen
        if self.grid_id is not None and self.grid_id not in frames:
            raise KeyError(self.grid_id)
        return dataclasses.replace(
            p,
            grid_id=p.grid_id if self.grid_id is None else self.grid_id,
            label=_label(p.label, self.label),
            travel_shift=p.travel_shift if self.travel_shift is None else self.travel_shift,
            smooth_m=p.smooth_m if self.smooth_m is None else self.smooth_m,
            even=p.even if self.even is None else self.even,
        )

    def moved_to(self, grid_id: str, frames: Mapping[str, Grid]) -> TrackEdit:
        if grid_id not in frames:
            raise KeyError(grid_id)
        return dataclasses.replace(self, grid_id=grid_id)

    def changes(self, frames: Mapping[str, Grid]) -> bool:
        p = self.placed(frames)
        return not (
            p.grid_id == self.seen.grid_id
            and p.label == self.seen.label
            and abs(p.travel_shift - self.seen.travel_shift) <= SAME_M
            and abs(p.smooth_m - self.seen.smooth_m) <= SAME_M
            and p.even == self.seen.even
        )


def put_back(
    key: str,
    seen: GridPlacement | TrackPlacement,
    opened: GridPlacement | TrackPlacement,
) -> LineEdit | TrackEdit:
    """The edit, against `seen`, whose `placed` is exactly `opened`: what
    Cancel sends to put a line back as it was when Edit lines opened. A label
    the line never had goes back as `""`, which `placed` reads as no label."""
    label = "" if opened.label is None else opened.label
    if isinstance(opened, TrackPlacement):
        return TrackEdit(
            key,
            seen=seen,  # type: ignore[arg-type]
            label=label,
            grid_id=opened.grid_id,
            travel_shift=opened.travel_shift,
            smooth_m=opened.smooth_m,
            even=opened.even,
        )
    return LineEdit(
        key,
        seen=seen,  # type: ignore[arg-type]
        label=label,
        offset=opened.offset,
        direction=opened.direction,
        start_along=float(opened.start_along),
        grid_id=opened.grid_id,
        scale=opened.scale,
        travel_shift=opened.travel_shift,
    )


@dataclass(frozen=True)
class Skipped:
    key: str
    label: str
    reason: str


@dataclass(frozen=True)
class EditOutcome:
    changed: tuple[str, ...] = ()
    reordered: bool = False
    skipped: tuple[Skipped, ...] = ()

    def message(self) -> str:
        n = len(self.changed)
        if n and self.reordered:
            text = f"changed {n} line(s) and reordered the lines"
        elif n:
            text = f"changed {n} line(s)"
        elif self.reordered:
            text = "reordered the lines"
        else:
            text = "nothing changed"
        for s in self.skipped:
            text += f"; {s.label} {s.reason}, so it was left as it is"
        return text

    def put_back_message(self) -> str:
        n = len(self.changed)
        s_ = "" if n == 1 else "s"
        if n and self.reordered:
            text = f"put {n} line{s_} and the order back as they were when Edit lines opened"
        elif n:
            was = "it was" if n == 1 else "they were"
            text = f"put {n} line{s_} back as {was} when Edit lines opened"
        elif self.reordered:
            text = "put the order back as it was when Edit lines opened"
        else:
            text = "nothing needed putting back"
        for s in self.skipped:
            text += f"; {s.label} {s.reason}, so it was left as it is"
        return text


@dataclass(frozen=True)
class GridEditReport:
    """What a grid edit did to its lines. `moved` holds (axis, new length,
    reversed lines moved); `refitted` holds (axis, new length, fitted lines
    refitted) (placement corrections plan, call 7); `outside` the labels of
    lines whose offset now lies outside the width."""

    grid_id: str
    moved: tuple[tuple[str, float, int], ...] = ()
    outside: tuple[str, ...] = ()
    refitted: tuple[tuple[str, float, int], ...] = ()

    def message(self) -> str:
        parts = []
        for axis in ("y", "x"):
            moved = [(length, n) for a, length, n in self.moved if a == axis]
            refit = [(length, n) for a, length, n in self.refitted if a == axis]
            if not moved and not refit:
                continue
            length = (moved or refit)[0][0]
            head = f"{self.grid_id} is now {length:.2f} m along {axis}; "
            rev = f"its {moved[0][1]} reversed line(s) moved with the far edge" if moved else ""
            fit = f"its {refit[0][1]} fitted line(s) were fitted to the new length" if refit else ""
            parts.append(head + (f"{rev}, and {fit}." if rev and fit else f"{rev or fit}."))
        if self.outside:
            parts.append(
                f"{len(self.outside)} line(s) on {self.grid_id} now lie outside its width: "
                f"{', '.join(self.outside)}."
            )
        return " ".join(parts)


__all__ = [
    "CHANGED_ELSEWHERE",
    "REMOVED",
    "SAME_M",
    "SCALE_NOTE",
    "START_TOLERANCE_M",
    "EditOutcome",
    "Fit",
    "GridEditReport",
    "Inset",
    "LineEdit",
    "Skipped",
    "TrackEdit",
    "edge_inset",
    "fit_scale",
    "followed_length",
    "is_fitted",
    "length_along",
    "placement_note",
    "put_back",
    "same_placement",
    "span_m",
    "start_at_inset",
    "traverse_key",
    "traverse_row",
    "width_across",
]
