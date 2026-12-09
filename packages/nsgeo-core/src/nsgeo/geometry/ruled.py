"""A line's place on its grid's ruler (M17c Plan B, spec §4.1-4.2).

A tape line is drawn on the grid's ruler: metres along a grid axis. A GPS line placed in a
grid is drawn there too, at the metres its traces project onto the axis it runs along. The
walked distance (`Line.distance_along`) is left alone: carries, squeezes and lengths still
read it. Only where a line is drawn changes.

In plain words:

- `grid_run` says which grid axis a track runs along (within `ALONG_DEG`), which way, and
  where across.
- `monotonic_along` keeps a projection from turning back: a stretch that falls behind (or
  stands still) is spread evenly between the traces either side, and one at the end runs on
  at the usual step.
- `wheel_on_ruler` lays the wheel's steps (`wheel_with_carries`) on that ruler, from its
  start and the way it runs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from nsgeo.geometry.spacing import usual_step, walk_sign, wheel_with_carries
from nsgeo.geometry.track_fit import ALONG_DEG, MIN_VOTE_M


@dataclass(frozen=True)
class GridRun:
    """Which way a track runs on a grid.

    `axis` is "x" or "y", or None when the track runs at an angle or is shorter than
    `MIN_VOTE_M` end to end. `direction` is the sign of the along change from the first
    trace to the last (1 when too short). `offset` is the mean local cross coordinate:
    local x when the axis is y or None, local y when it is x.
    """

    axis: str | None
    direction: int
    offset: float


def grid_run(local: np.ndarray) -> GridRun:
    """The `GridRun` of an (n, 2) track in grid-local coordinates."""
    local = np.asarray(local, dtype=float)
    step = local[-1] - local[0]
    if math.hypot(float(step[0]), float(step[1])) < MIN_VOTE_M:
        # too short to say which way it runs (and atan2(0, 0) would say "along Y")
        return GridRun(None, 1, float(local[:, 0].mean()))
    dev_y = math.degrees(math.atan2(abs(step[0]), abs(step[1])))
    if dev_y <= ALONG_DEG:
        axis: str | None = "y"
    elif 90.0 - dev_y <= ALONG_DEG:
        axis = "x"
    else:
        axis = None
    if axis == "x":
        return GridRun(axis, 1 if step[0] >= 0 else -1, float(local[:, 1].mean()))
    return GridRun(axis, 1 if step[1] >= 0 else -1, float(local[:, 0].mean()))


def monotonic_along(along: np.ndarray, direction: int) -> np.ndarray:
    """`along` with no step against `direction` (spec §4.2).

    A run of traces that do not get past the furthest one so far (a backward or flat
    stretch) is spread evenly by trace number between the trace before it and the first
    trace past it. A run reaching the end carries on at the usual step of the input
    (failing that, the line's overall rate); a line with no step at all comes back unchanged.
    """
    a = np.asarray(along, dtype=float)
    n = a.size
    w = direction * a
    out = w.copy()
    if n < 2:
        return a.copy()
    m = w[0]
    run_start: int | None = None
    for i in range(1, n):
        if w[i] > m:
            if run_start is not None:
                k = np.arange(1, i - run_start + 1)
                out[run_start:i] = m + (w[i] - m) * k / (i - run_start + 1)
                run_start = None
            m = w[i]
        elif run_start is None:
            run_start = i
    if run_start is not None:
        u = usual_step(a)
        if not u > 0:
            u = float((np.max(w) - w[0]) / (n - 1))
        if not u > 0:
            return a.copy()
        out[run_start:] = m + u * np.arange(1, n - run_start + 1)
    return direction * out


@dataclass(frozen=True, eq=False)
class RuledLine:
    """A line on its grid's ruler.

    `axis` the grid axis it runs along, `direction` +1 or -1, `offset` the metres across.
    `distance` (n,) metres on the ruler, never turning against `direction`; `carries`
    (n - 1,) True where the step from trace i to i + 1 is a carry.
    """

    axis: str
    direction: int
    offset: float
    distance: np.ndarray
    carries: np.ndarray

    def __post_init__(self) -> None:
        distance = np.array(self.distance, dtype=float)
        carries = np.array(self.carries, dtype=bool)
        if distance.ndim != 1:
            raise ValueError("a ruled line needs one distance per trace")
        steps = max(distance.size - 1, 0)
        if carries.shape != (steps,):
            raise ValueError(f"a ruled line needs {steps} carry flags, got {carries.shape}")
        distance.flags.writeable = carries.flags.writeable = False
        object.__setattr__(self, "distance", distance)
        object.__setattr__(self, "carries", carries)


def wheel_on_ruler(
    walked: np.ndarray, ruled: np.ndarray, traces_per_metre: float, gaps: Any = None
) -> tuple[np.ndarray, np.ndarray] | None:
    """The wheel's positions and gap flags (`wheel_with_carries` of `walked`), started at
    `ruled[0]` and run the way `ruled` runs, with the wheel's step sizes and flags.
    `gaps` are the walked distance's gap flags, passed to `wheel_with_carries`.
    None where `wheel_with_carries` is."""
    wheel = wheel_with_carries(walked, traces_per_metre, gaps)
    if wheel is None:
        return None
    positions, flags = wheel
    steps = np.abs(np.diff(positions))
    ruled = np.asarray(ruled, dtype=float)
    return ruled[0] + walk_sign(ruled) * np.concatenate(([0.0], np.cumsum(steps))), flags
