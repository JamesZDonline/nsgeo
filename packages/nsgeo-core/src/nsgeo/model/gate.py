"""The gate: the one place a line's record is built for a data product.

A trimmed trace must reach no product (trim spec §5.2), so every consumer takes
its `Radargram` from here. The record is compacted to the line's kept traces and
carries each column's original trace number in `trace_index`. A line without
trims comes out exactly as `Radargram.from_profile` builds it.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from nsgeo.geometry.track import TrackPlacement
from nsgeo.model.survey import Line
from nsgeo.processing.base import Radargram


def kept_radargram(
    line: Line,
    profile: Any,
    *,
    trace_x_m: np.ndarray | None = None,
    gap_after: np.ndarray | None = None,
) -> Radargram:
    """`profile` as a record of the line's kept traces. A line with trims and no
    `trace_x_m` gets the wheel's distance, so migration sees the trimmed
    stretch as the metres it was. `gap_after` flags the carries, one per step;
    compacting keeps a carry on the step between its kept neighbours."""
    if line.trims and trace_x_m is None:
        dx_m = Radargram.from_profile(profile).dx_m
        if dx_m is not None:
            trace_x_m = np.arange(profile.n_traces) * dx_m
    rg = Radargram.from_profile(profile, trace_x_m=trace_x_m)
    if gap_after is not None:
        rg = rg.replace(gap_after=gap_after)
    if not line.trims:
        return rg
    return rg.compact(line.kept_index())


def line_record(line: Line, profile: Any | None = None, channel: int = 0) -> Radargram:
    """The record a stack runs on. A GPS line on True distance is measured by the
    wheel, its carries kept at their length and flagged in `gap_after`, so migration
    runs at the wheel's spacing and leaves each carry empty (#262, spec §4.4). A GPS
    line set to Even spacing and a tape line are as before. Trimmed traces are left out."""
    if profile is None:
        profile = line.load()[channel]
    placement = line.placement
    if isinstance(placement, TrackPlacement) and not placement.even:
        axis = line.measuring_axis()
        return kept_radargram(line, profile, trace_x_m=axis.metres, gap_after=axis.carries)
    return kept_radargram(line, profile)


def raw_record(line: Line, channel: int = 0) -> np.ndarray:
    """The line's raw samples (rows x traces), trimmed traces included.

    For measuring the record itself, as the trim suggestions do. It is not a data
    product: nothing that is drawn, sliced or exported may be built from it.
    """
    return np.asarray(line.load()[channel].data)


def cut_record(profile: Any) -> Radargram:
    """A cut's section as a record. A cut is not a line, so it has no trims to
    apply; it comes through here so that no product builds a record by hand."""
    return Radargram.from_profile(profile)
