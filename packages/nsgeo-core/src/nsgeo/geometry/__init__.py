"""Coordinate frames and trace placement."""

from __future__ import annotations

from nsgeo.geometry.fit import GridFit, fit_grid_from_corners
from nsgeo.geometry.grid import INSTRUMENTS, Grid
from nsgeo.geometry.placement import GridPlacement, Placement
from nsgeo.geometry.ruled import GridRun, RuledLine, grid_run, monotonic_along, wheel_on_ruler
from nsgeo.geometry.spacing import (
    CARRY_RATIO,
    MIN_GAP_M,
    SQUEEZE_FACTOR,
    SQUEEZE_MIN_TRACES,
    MeasuringAxis,
    carry_windows,
    gap_steps,
    squeezed,
    usual_step,
    wheel_with_carries,
)
from nsgeo.geometry.track import (
    ANCHOR_ALL,
    ANCHOR_RTK,
    END_LIMIT_M,
    Bridge,
    Carry,
    ToXY,
    TrackFix,
    TrackPlacement,
    anchor_rule,
    gps_length_note,
    track_from_log,
)
from nsgeo.geometry.track_fit import (
    ALONG_DEG,
    MIN_VOTE_M,
    TrackFrame,
    fit_frame,
    main_direction,
    measure_spacing,
    metres_outside,
)

__all__ = [
    "ALONG_DEG",
    "ANCHOR_ALL",
    "ANCHOR_RTK",
    "Bridge",
    "CARRY_RATIO",
    "Carry",
    "END_LIMIT_M",
    "Grid",
    "GridFit",
    "GridPlacement",
    "GridRun",
    "INSTRUMENTS",
    "MIN_GAP_M",
    "MIN_VOTE_M",
    "MeasuringAxis",
    "Placement",
    "RuledLine",
    "SQUEEZE_FACTOR",
    "SQUEEZE_MIN_TRACES",
    "ToXY",
    "TrackFix",
    "TrackFrame",
    "TrackPlacement",
    "anchor_rule",
    "carry_windows",
    "fit_frame",
    "fit_grid_from_corners",
    "gap_steps",
    "gps_length_note",
    "grid_run",
    "main_direction",
    "measure_spacing",
    "metres_outside",
    "monotonic_along",
    "squeezed",
    "track_from_log",
    "usual_step",
    "wheel_on_ruler",
    "wheel_with_carries",
]
