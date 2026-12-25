"""What a project stores for elevation: a grid's setting and a line's ground.

The setting says whether a grid is drawn in elevation and where its ground
comes from. The ground is the elevation in meters of the surface under each
trace, kept with the line so a project reopens the same without the DEM it was
read from. Working the ground out is `nsgeo.ground`'s job.

The ground is smooth, so it is stored as the few traces needed to rebuild it
within `REBUILD_M` by straight lines between them, and the value in memory is
always the one rebuilt from that stored form. A stamp, a hash of everything
that places the line and of the settings the ground depends on, tells later
whether the ground still belongs to the line.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

__all__ = [
    "DEFAULT_FILL_M",
    "ElevationSetting",
    "GPS",
    "Ground",
    "RASTER",
    "REBUILD_M",
    "UNITS",
    "ground_stamp",
]

if TYPE_CHECKING:
    # Type checking only: both import this module (as `velocity.py` explains).
    from nsgeo.geometry.grid import Grid
    from nsgeo.model.survey import Line

#: `ElevationSetting.source` values.
RASTER, GPS = "raster", "gps"
#: Meters in one unit of a raster's heights.
UNITS: dict[str, float] = {"m": 1.0, "us-ft": 1200 / 3937, "ft": 0.3048}
#: How far a trace looks for a ground it has none of its own, in meters.
DEFAULT_FILL_M = 2.0
#: The stored ground rebuilds to within this many meters.
REBUILD_M = 0.001

#: Stored heights are rounded to this many decimals (0.1 mm), and the runs are
#: thinned to within what that rounding leaves of `REBUILD_M`.
_DECIMALS = 4
_THIN_M = 0.9 * REBUILD_M


def _number(value: object, name: str) -> float:
    """`value` as a finite float; `ValueError` for anything else, a bool included."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, got {value!r}")
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return float(value)


def _whole(value: object, name: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    return value


def _object(doc: object, what: str) -> dict[str, Any]:
    if not isinstance(doc, dict):
        raise TypeError(f"{what} must be an object, got {type(doc).__name__}")
    return doc


@dataclass(frozen=True)
class ElevationSetting:
    """A grid's elevation setting.

    `raster_name`, `raster_path`, `unit` and `datum` describe the raster;
    `antenna_m` is the GPS antenna's height above the ground. Both sets are
    kept whatever the source, so switching back loses nothing.
    """

    on: bool = False
    source: str = RASTER
    raster_name: str = ""
    raster_path: str = ""
    unit: str = "m"
    datum: str = ""
    fill_m: float = DEFAULT_FILL_M
    antenna_m: float = 0.0

    def __post_init__(self) -> None:
        if self.source not in (RASTER, GPS):
            raise ValueError(f"source must be {RASTER!r} or {GPS!r}, got {self.source!r}")
        if self.unit not in UNITS:
            raise ValueError(f"unit must be one of {tuple(UNITS)}, got {self.unit!r}")
        object.__setattr__(self, "fill_m", _number(self.fill_m, "fill_m"))
        object.__setattr__(self, "antenna_m", _number(self.antenna_m, "antenna_m"))
        if self.fill_m < 0:
            raise ValueError(f"fill_m must be 0 or more, got {self.fill_m!r}")

    def read_key(self) -> tuple:
        """What the ground depends on: two settings with equal keys read the
        same ground."""
        if self.source == GPS:
            return (GPS, self.antenna_m, self.fill_m)
        return (RASTER, self.raster_path, self.unit, self.fill_m)

    def to_dict(self) -> dict[str, Any]:
        return {
            "on": self.on,
            "source": self.source,
            "raster_name": self.raster_name,
            "raster_path": self.raster_path,
            "unit": self.unit,
            "datum": self.datum,
            "fill_m": self.fill_m,
            "antenna_m": self.antenna_m,
        }

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> ElevationSetting:
        """Raises `KeyError`, `TypeError` or `ValueError` for a malformed one."""
        doc = _object(doc, "an elevation setting")
        if not isinstance(doc["on"], bool):
            raise TypeError(f"on must be true or false, got {doc['on']!r}")
        for key in ("source", "raster_name", "raster_path", "unit", "datum"):
            if not isinstance(doc[key], str):
                raise TypeError(f"{key} must be text, got {doc[key]!r}")
        return cls(
            on=doc["on"],
            source=doc["source"],
            raster_name=doc["raster_name"],
            raster_path=doc["raster_path"],
            unit=doc["unit"],
            datum=doc["datum"],
            fill_m=doc["fill_m"],
            antenna_m=doc["antenna_m"],
        )


def _stretches(mask: np.ndarray) -> list[tuple[int, int]]:
    """The inclusive `(first, last)` ranges over which `mask` is true."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], mask, [False]]).astype(np.int8)))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2])]


def _thinned(values: np.ndarray) -> list[int]:
    """The indices of `values` to keep so that straight lines between them are
    nowhere off by more than `_THIN_M`: both ends, then by splitting at the
    value farthest from the line, again and again."""
    keep = {0, values.size - 1}
    spans = [(0, values.size - 1)]
    while spans:
        first, last = spans.pop()
        if last - first < 2:
            continue
        inside = np.arange(first + 1, last)
        line = np.interp(inside, (first, last), (values[first], values[last]))
        off = np.abs(values[inside] - line)
        worst = int(np.argmax(off))
        if off[worst] > _THIN_M:
            middle = first + 1 + worst
            keep.add(middle)
            spans += [(first, middle), (middle, last)]
    return sorted(keep)


@dataclass(frozen=True)
class Ground:
    """The ground under one line's traces, by original trace number.

    `runs` holds one tuple of `(trace, meters)` per run of traces that have a
    ground; `filled` the traces whose ground is a neighbor's, as inclusive
    ranges. `source` is the setting's source it was read from, and `stamp` is
    `ground_stamp` as it was then.
    """

    n_traces: int
    source: str
    stamp: str
    runs: tuple[tuple[tuple[int, float], ...], ...]
    filled: tuple[tuple[int, int], ...]

    @classmethod
    def build(cls, values: np.ndarray, filled: np.ndarray, source: str, stamp: str) -> Ground:
        """From one height per trace (NaN where there is none) and which of
        them were filled."""
        values = np.asarray(values, dtype=float)
        known = np.isfinite(values)
        runs = []
        for first, last in _stretches(known):
            run = values[first : last + 1]
            runs.append(tuple((first + i, round(float(run[i]), _DECIMALS)) for i in _thinned(run)))
        flags = np.asarray(filled, dtype=bool) & known
        return cls(int(values.size), source, stamp, tuple(runs), tuple(_stretches(flags)))

    def at_traces(self) -> np.ndarray:
        """(n_traces,) meters, NaN where the trace has no ground."""
        out = np.full(self.n_traces, np.nan)
        for run in self.runs:
            first, last = run[0][0], run[-1][0]
            out[first : last + 1] = np.interp(
                np.arange(first, last + 1), [t for t, _ in run], [v for _, v in run]
            )
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "stamp": self.stamp,
            "n_traces": self.n_traces,
            "runs": [[[t, v] for t, v in run] for run in self.runs],
            "filled": [[a, b] for a, b in self.filled],
        }

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> Ground:
        """Raises `KeyError`, `TypeError` or `ValueError` for a malformed one."""
        doc = _object(doc, "a stored ground")
        source, stamp = doc["source"], doc["stamp"]
        if source not in (RASTER, GPS):
            raise ValueError(f"source must be {RASTER!r} or {GPS!r}, got {source!r}")
        if not isinstance(stamp, str):
            raise TypeError(f"stamp must be text, got {stamp!r}")
        n_traces = _whole(doc["n_traces"], "n_traces")
        runs = []
        end = -1  # the last trace the runs have reached
        for run in doc["runs"]:
            points = []
            for trace, value in run:
                trace = _whole(trace, "a trace")
                if not end < trace < n_traces:
                    raise ValueError(f"runs are out of order or past trace {n_traces - 1}")
                end = trace
                points.append((trace, _number(value, "a height")))
            if not points:
                raise ValueError("a run needs at least one trace")
            runs.append(tuple(points))
        filled = []
        end = -1
        for first, last in doc["filled"]:
            first, last = _whole(first, "a trace"), _whole(last, "a trace")
            if not end < first <= last < n_traces:
                raise ValueError(f"filled ranges are out of order or past trace {n_traces - 1}")
            end = last
            filled.append((first, last))
        return cls(n_traces, source, stamp, tuple(runs), tuple(filled))


def ground_stamp(line: Line, frames: Mapping[str, Grid], setting: ElevationSetting) -> str:
    """A hash of what places `line` and of what `setting`'s ground depends on.

    A ground whose stamp is still this belongs to the line; a move that is
    undone gives the old stamp again.
    """
    # Here rather than at the top: both import `Grid`, which imports this module.
    from nsgeo.geometry.placement import GridPlacement
    from nsgeo.geometry.track import TrackPlacement

    parts: list[Any] = [
        line.n_traces,
        float(line.header.traces_per_metre),
        list(setting.read_key()),
    ]
    placement = line.placement
    if isinstance(placement, GridPlacement):
        grid = frames[placement.grid_id]
        parts += [
            placement.axis,
            float(placement.offset),
            float(placement.start_along),
            int(placement.direction),
            float(placement.scale),
            float(placement.travel_shift),
            float(grid.origin[0]),
            float(grid.origin[1]),
            float(grid.azimuth),
            grid.crs,
        ]
    elif isinstance(placement, TrackPlacement):
        parts += [
            placement.crs,
            float(placement.travel_shift),
            placement.anchor_on,
            float(placement.smooth_m),
            placement.even,
            [list(pair) for pair in placement.not_carries],
            [
                [
                    f.trace,
                    float(f.x),
                    float(f.y),
                    None if f.alt_m is None else float(f.alt_m),
                    f.quality,
                ]
                for f in placement.fixes
            ],
        ]
    else:
        raise TypeError(f"cannot stamp a placement of type {type(placement).__name__}")
    return hashlib.sha1(json.dumps(parts).encode("utf-8")).hexdigest()
