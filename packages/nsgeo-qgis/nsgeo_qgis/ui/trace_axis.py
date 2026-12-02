"""A GPS line laid out in metres along the line, with its gaps (M17c, #134). No Qt.

Trace `i` fills the column `[i, i + 1)` in trace units, centred on
`distance[i]`; `ruler.metres_at` / `trace_units_at` are the one road between the
two, and this class only adds a sign (so the walk always rises with the trace
index, whichever way the line was walked) and each trace's drawn extent.

A drawn trace reaches halfway to each neighbour, but never more than half a
usual step into a gap (the end traces likewise outward when that step is a
gap); the rest of a gap is the profile's no-data hatch. A GPS carry is such a
gap: `TrackPlacement` places its traces by the wheel, so the rest is empty.

While Trim traces is on, a GPS line is drawn on `wheel_with_carries` instead: every step one
wheel step (1/traces per metre) except the gap steps, which keep their true length. A spin
the GPS squeezed spreads out one trace per wheel step, and each carry is the same gap, at the
same length, as at true distance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from nsgeo.geometry import gap_steps, squeezed, usual_step

from nsgeo_qgis.ui.ruler import metres_at, trace_units_at


@dataclass(frozen=True, eq=False)
class TraceAxis:
    distance: np.ndarray
    #: Per step, whether it is a gap; None derives them from `distance` (`gap_steps`). The
    #: Trim traces drawing passes its true distance's flags (`wheel_with_carries`).
    gaps: np.ndarray | None = None
    _lo: np.ndarray = field(init=False, repr=False)
    _hi: np.ndarray = field(init=False, repr=False)
    _runs: tuple[tuple[int, int, float, float], ...] = field(init=False, repr=False)
    _shown: np.ndarray = field(init=False, repr=False)
    _sign: float = field(init=False, repr=False, default=1.0)
    _squeezed: tuple[tuple[int, int, float, float, int, float], ...] = field(
        init=False, repr=False, default=()
    )

    @classmethod
    def from_distance(cls, distance: Any, gaps: Any = None) -> TraceAxis:
        return cls(
            np.array(distance, dtype=float), None if gaps is None else np.array(gaps, dtype=bool)
        )

    def __post_init__(self) -> None:
        d = np.array(self.distance, dtype=float)  # a copy: never the caller's array
        if d.ndim != 1 or d.size < 2:
            raise ValueError("a trace axis needs a distance for at least 2 traces")
        if not np.all(np.isfinite(d)):
            raise ValueError("a trace axis needs finite distances")
        if d[-1] == d[0]:
            raise ValueError("a trace axis needs a line with some length")
        steps = np.diff(d)
        sign = 1.0 if d[-1] >= d[0] else -1.0
        object.__setattr__(self, "_sign", sign)
        if np.any(steps * sign < 0):
            raise ValueError("a trace axis needs a distance that never turns back")
        d.flags.writeable = False
        object.__setattr__(self, "distance", d)
        w = d * sign
        usual = usual_step(d)
        if self.gaps is None:
            gaps = gap_steps(d)
        else:
            gaps = np.array(self.gaps, dtype=bool)
            if gaps.shape != (d.size - 1,):
                raise ValueError(f"a trace axis needs {d.size - 1} gap flags, got {gaps.shape}")
            gaps.flags.writeable = False
            object.__setattr__(self, "gaps", gaps)
        half = 0.5 * np.diff(w)
        # Reach toward the next trace (right) and the previous one (left).
        right = np.append(np.where(gaps, np.minimum(half, usual / 2), half), 0.0)
        left = np.insert(np.where(gaps, np.minimum(half, usual / 2), half), 0, 0.0)
        right[-1] = left[-1]  # the end traces reach outward as far as inward
        left[0] = right[0]
        lo, hi = w - left, w + right
        lo.flags.writeable = hi.flags.writeable = False
        object.__setattr__(self, "_lo", lo)
        object.__setattr__(self, "_hi", hi)
        shown = hi > lo
        object.__setattr__(self, "_shown", np.flatnonzero(shown))
        self._shown.flags.writeable = False
        object.__setattr__(self, "_runs", self._group(lo, hi, shown, usual))
        object.__setattr__(
            self,
            "_squeezed",
            tuple(
                (a, b, float(lo[a]), float(hi[b]), b - a + 1, float(abs(d[b] - d[a])))
                for a, b in squeezed(d)
            ),
        )

    @staticmethod
    def _group(
        lo: np.ndarray, hi: np.ndarray, shown: np.ndarray, usual: float
    ) -> tuple[tuple[int, int, float, float], ...]:
        tol = 1e-6 * usual if usual > 0 else 1e-12
        runs: list[tuple[int, int, float, float]] = []
        first = prev = None
        for i in np.flatnonzero(shown):
            i = int(i)
            same = (
                prev is not None
                and prev == i - 1
                and abs(lo[i] - hi[prev]) <= tol
                and abs((hi[i] - lo[i]) - (hi[prev] - lo[prev])) <= tol
            )
            if not same:
                if first is not None:
                    runs.append((first, prev, float(lo[first]), float(hi[prev])))
                first = i
            prev = i
        if first is not None and prev is not None:
            runs.append((first, prev, float(lo[first]), float(hi[prev])))
        return tuple(runs)

    @property
    def sign(self) -> float:
        return self._sign

    def walk_at(self, units: Any) -> Any:
        """Metres along the line at trace `units`, rising with them."""
        return metres_at(self.distance, units) * self.sign

    def units_at_walk(self, walk: Any) -> Any:
        """The inverse of `walk_at`. Where a zero end step makes the end
        extrapolation blow up, it carries on at the usual step instead."""
        w = np.asarray(walk, dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            u = trace_units_at(self.distance, w * self.sign)
        if np.all(np.isfinite(u)):
            return u
        # Asymmetric on purpose: `walk_at` stays flat past a zero end step (the
        # ruler's own extrapolation), but its inverse cannot, so it carries on
        # at the usual step; only positions past the end land here.
        usual = usual_step(self.distance) or 1.0
        n = self.distance.size
        w0 = self.sign * self.distance[0]
        w1 = self.sign * self.distance[-1]
        fallback = np.where(w < w0, 0.5 + (w - w0) / usual, n - 0.5 + (w - w1) / usual)
        return np.where(np.isfinite(u), u, fallback)

    def drawn(self) -> tuple[np.ndarray, np.ndarray]:
        """Per trace, `[lo, hi)` in walk metres; `lo == hi` for a trace that adds no width."""
        return self._lo, self._hi

    def trace_at_walk(self, w: float) -> int | None:
        idx = self._shown
        if not idx.size:
            return None
        k = int(np.searchsorted(self._lo[idx], w, side="right")) - 1
        if k < 0:
            return None
        i = int(idx[k])
        return i if w < self._hi[i] else None

    def nearest_drawn(self, w: float) -> int:
        idx = self._shown
        if not idx.size:
            idx = np.arange(self.distance.size)
        gap = np.maximum(np.maximum(self._lo[idx] - w, w - self._hi[idx]), 0.0)
        return int(idx[int(np.argmin(gap))])

    def runs(self) -> list[tuple[int, int, float, float]]:
        """`(first, last, lo, hi)`: adjoining drawn traces of equal width."""
        return list(self._runs)

    def squeezed(self) -> list[tuple[int, int, float, float, int, float]]:
        """Squeezed stretches (the GPS barely moved while the wheel turned), each
        `(first, last, lo, hi, n_traces, length_m)`: `lo`/`hi` the stretch's drawn
        extent in walk metres, `length_m` the distance it covers."""
        return list(self._squeezed)


def wheel_with_carries(
    distance: Any, traces_per_metre: float
) -> tuple[np.ndarray, np.ndarray] | None:
    """`distance` laid out by the wheel, and its gap flags: each step `1 / traces_per_metre`,
    except each gap step of `distance` (`gap_steps`), which keeps its length. It starts where
    `distance` starts and runs the same way. Build the axis with those flags
    (`TraceAxis.from_distance(wheel, gaps=flags)`): re-deriving them on the wheel would drop
    a gap step shorter than ten wheel steps. None without a usable traces per metre or
    distance."""
    d = np.asarray(distance, dtype=float)
    if not (math.isfinite(traces_per_metre) and traces_per_metre > 0):
        return None
    if d.ndim != 1 or d.size < 2 or not np.all(np.isfinite(d)):
        return None
    gaps = gap_steps(d)
    steps = np.full(d.size - 1, 1.0 / traces_per_metre)
    steps[gaps] = np.abs(np.diff(d))[gaps]
    sign = 1.0 if d[-1] >= d[0] else -1.0
    return d[0] + sign * np.concatenate(([0.0], np.cumsum(steps))), gaps
