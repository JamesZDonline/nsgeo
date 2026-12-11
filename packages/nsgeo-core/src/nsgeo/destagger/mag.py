"""A magnetometer file's traverses as Measure's input (M19b Plan B).

This lives in `nsgeo.destagger`, not `nsgeo.mag`: `nsgeo.model` imports `nsgeo.mag`, and
Measure must stay out of that chain.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

import numpy as np

from nsgeo.destagger.measure import MagLine
from nsgeo.geometry import RuledLine
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.mag.file import MagFile

__all__ = ["traverse_lines"]


def traverse_lines(
    mag: MagFile,
    grid: Grid,
    placements: Mapping[str, tuple[int, GridPlacement]] | None = None,
) -> list[MagLine]:
    """A mag file's traverses as `MagLine`s: its readings, never its cleanup steps, placed
    as given at destagger 0.

    `placements` maps each key to the traverse's row in the file and its placement, as the
    caller shows it now: its scale is kept and its destagger ignored (C1), so Measure gives
    a full value and pressing it twice gives the same numbers. None takes every traverse as
    the file places it, keyed by its label. Each row is put in walked order.
    """
    readings = mag.readings()
    placed = mag.traverses(grid)
    if placements is None:
        placements = {
            t.placement.label or f"traverse {t.row + 1}": (t.row, t.placement) for t in placed
        }
    per_metre = mag.setup.readings_per_metre
    no_carries = np.zeros(max(mag.n_readings - 1, 0), dtype=bool)
    out = []
    for key, (row, placement) in placements.items():
        distance = replace(placement, travel_shift=0.0).along(mag.n_readings, per_metre)
        ruled = RuledLine(
            placement.axis, placement.direction, placement.offset, distance, no_carries
        )
        out.append(MagLine(key, placed[row].walked(readings[row]), ruled))
    return out
