"""Magnetometer cleanup steps: Zero the grid, Destripe and Despike.

They are ordinary registered steps (`instrument = "mag"`), run on a
`MagReadings` -- a file's readings in stored row order with its setup -- the way
GPR steps run on a Radargram. A missing reading (NaN) is never filled or moved:
every statistic here ignores NaN and every NaN stays where it was.

Despike's starting values were chosen from the six real files: the smallest
window, then the smallest threshold, that spares every clipped peak of the
author's grids and replaces between 1 and 10 readings over all six (spec 3: about
5 genuine glitches). 0.375 m gave 23 replaced at best (threshold 8) and 0.625 m
at 6 MADs gave 7 (example1 to example6: 2, 1, 1, 1, 0, 2); at 4 MADs it was 28.

Nothing here touches the process-global warnings filters (#306), so the steps
are safe to run off the GUI thread.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace as _dc_replace
from typing import Any

import numpy as np

from nsgeo.mag.setup import MagSetup
from nsgeo.mag.traverses import walked_direction
from nsgeo.processing.base import ParamSpec, register

#: The files record to 0.01 nT, so no window is ever "quieter" than this.
MIN_SCALE_NT = 0.05
DESPIKE_WINDOW_M = 0.625
DESPIKE_THRESHOLD = 6.0

MAG_STEPS: tuple[str, ...] = ("mag_zero", "mag_destripe", "mag_despike")


@dataclass(frozen=True, eq=False)
class MagReadings:
    """What a mag step takes and returns. Equality is identity, as for Radargram."""

    data: np.ndarray
    setup: MagSetup
    notes: tuple[str, ...] = ()

    def replace(self, **changes: Any) -> MagReadings:
        return _dc_replace(self, **changes)


def _nanmedian(a: np.ndarray, axis: int | None = None) -> Any:
    """np.nanmedian's numbers, NaN for an all-NaN slice, and never a warning.

    Mask-based rather than np.nanmedian under `warnings.catch_warnings`, which
    is process-global and so not safe off the GUI thread (#306). The values are
    sorted along `axis` (NaN sorts last) and the median is the mean of the two
    middle finite ones, as np.median takes it."""
    a = np.asarray(a, dtype=float)
    if axis is None:
        a, axis = a.reshape(-1), 0
    if a.shape[axis] == 0:
        out = np.full(np.delete(a.shape, axis), np.nan)
        return out[()] if out.ndim == 0 else out
    ordered = np.sort(a, axis=axis)
    count = np.sum(~np.isnan(a), axis=axis, keepdims=True)
    lo = np.take_along_axis(ordered, np.maximum(count - 1, 0) // 2, axis=axis)
    hi = np.take_along_axis(ordered, count // 2, axis=axis)
    with np.errstate(invalid="ignore"):  # -inf and +inf in the middle: NaN, as numpy gives
        out = np.squeeze((lo + hi) / 2.0, axis=axis)
    return out[()] if out.ndim == 0 else out


def sensor_direction_groups(setup: MagSetup, n_rows: int) -> np.ndarray:
    """An int group id per row: rows share one when they share a sensor and a walked direction."""
    k = setup.passes_apart()
    rows = np.arange(n_rows)
    sensor = (rows % (setup.sensors * k)) // k
    direction = np.array([walked_direction(setup, int(r)) for r in rows], dtype=int)
    key = sensor * 2 + (direction < 0)
    _, ids = np.unique(key, return_inverse=True)
    return ids.astype(int)


@register
class ZeroGrid:
    name = "mag_zero"
    title = "Zero the grid"
    group = "Magnetometer"
    order = 1
    instrument = "mag"

    @property
    def params(self) -> dict[str, Any]:
        return {}

    @classmethod
    def schema(cls) -> tuple[ParamSpec, ...]:
        return ()

    def apply(self, rec: MagReadings) -> MagReadings:
        median = _nanmedian(rec.data)
        if np.isnan(median):
            return rec.replace(notes=rec.notes + ("no readings to zero",))
        return rec.replace(data=rec.data - median, notes=rec.notes + (f"moved {-median:+.2f} nT",))


@register
class Destripe:
    name = "mag_destripe"
    title = "Destripe"
    group = "Magnetometer"
    order = 2
    instrument = "mag"

    def __init__(self, by: str = "groups") -> None:
        self.by = by

    @property
    def params(self) -> dict[str, Any]:
        return {"by": self.by}

    @classmethod
    def schema(cls) -> tuple[ParamSpec, ...]:
        return (
            ParamSpec(
                name="by",
                kind="choice",
                label="Balance",
                default="groups",
                choices=("groups", "traverses"),
                help=(
                    "Groups: rows walked by the same sensor in the same direction share one "
                    "offset. Traverses: every row gets its own, which also erases features "
                    "that run along the traverses."
                ),
            ),
        )

    def apply(self, rec: MagReadings) -> MagReadings:
        n_rows = rec.data.shape[0]
        if self.by == "traverses":
            ids = np.arange(n_rows)
            noun = "traverses"
        else:
            ids = sensor_direction_groups(rec.setup, n_rows)
            noun = "groups"
        out = np.array(rec.data, dtype=float, copy=True)
        moves = []
        empty = 0
        for g in np.unique(ids):
            rows = ids == g
            median = _nanmedian(rec.data[rows])
            if np.isnan(median):
                empty += 1
                continue
            out[rows] = rec.data[rows] - median
            moves.append(-median)
        if moves:
            lo, hi = min(moves), max(moves)
            count = len(moves)
            unit = noun[:-1] if count == 1 else noun
            span = f"{lo:+.2f} nT" if lo == hi else f"{lo:+.2f} to {hi:+.2f} nT"
            note = f"{count} {unit} moved {span}"
            if empty:
                note += f"; {empty} left alone (no readings)"
        else:
            note = f"{empty} {noun} left alone (no readings)"
        return rec.replace(data=out, notes=rec.notes + (note,))


def _windows(row_padded: np.ndarray, n: int, w: int) -> np.ndarray:
    return np.lib.stride_tricks.sliding_window_view(row_padded, w, axis=-1)[..., :n, :]


@register
class Despike:
    name = "mag_despike"
    title = "Despike"
    group = "Magnetometer"
    order = 3
    instrument = "mag"

    def __init__(
        self, window_m: float = DESPIKE_WINDOW_M, threshold: float = DESPIKE_THRESHOLD
    ) -> None:
        self.window_m = window_m
        self.threshold = threshold

    @property
    def params(self) -> dict[str, Any]:
        return {"window_m": self.window_m, "threshold": self.threshold}

    @classmethod
    def schema(cls) -> tuple[ParamSpec, ...]:
        return (
            ParamSpec(
                name="window_m",
                kind="float",
                label="Window",
                default=DESPIKE_WINDOW_M,
                unit="m",
                min=0.25,
                max=10.0,
                help="Along-traverse window for the neighbours; keep it narrower than an anomaly.",
            ),
            ParamSpec(
                name="threshold",
                kind="float",
                label="Threshold (MADs)",
                default=DESPIKE_THRESHOLD,
                min=1.0,
                help="A reading this many MADs from its window's median is replaced by it.",
            ),
        )

    def apply(self, rec: MagReadings) -> MagReadings:
        data = rec.data
        n_rows, n = data.shape
        w = max(3, round(self.window_m * rec.setup.readings_per_metre) | 1)
        # A window of 2n - 1 readings already covers the whole traverse from any
        # reading, so a wider one gives the same result for far more time and memory.
        w = min(w, 2 * n - 1)
        half = w // 2
        padded = np.full((n_rows, n + 2 * half), np.nan)
        padded[:, half : half + n] = data
        wins = _windows(padded, n, w)
        med = _nanmedian(wins, axis=-1)
        mad = _nanmedian(np.abs(wins - med[..., None]), axis=-1)
        scale = np.maximum(1.4826 * mad, MIN_SCALE_NT)
        with np.errstate(invalid="ignore"):
            spike = np.abs(data - med) > self.threshold * scale
        spike &= ~np.isnan(data)
        out = np.where(spike, med, data)
        count = int(spike.sum())
        note = "1 reading replaced" if count == 1 else f"{count} readings replaced"
        return rec.replace(data=out, notes=rec.notes + (note,))


def default_mag_stack() -> list[dict[str, Any]]:
    """The stack a new mag grid starts with: Zero the grid on, the other two off."""
    return [
        {"step": "mag_zero", "params": {}, "enabled": True},
        {"step": "mag_destripe", "params": {"by": "groups"}, "enabled": False},
        {
            "step": "mag_despike",
            "params": {"window_m": DESPIKE_WINDOW_M, "threshold": DESPIKE_THRESHOLD},
            "enabled": False,
        },
    ]
