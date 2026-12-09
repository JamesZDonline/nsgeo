"""The magnetometer maps behind the Mag panel: cached per grid, then mosaicked.

No Qt and no `qgis` here, so the cache and the mosaic can be tested on their
own. A grid's map costs a fraction of a second to a second (plan call P10), so
a map is kept for as long as nothing it was made from has changed: the file
object, the file's size and time stamp on disk, the grid's placement, the
grid's steps, the difference step (when one is drawn) and the settings. Moving a
grid therefore draws it afresh, and dragging the cell back to a value already
seen costs nothing.

The readings a grid's steps give are cached too (#306), keyed by all the steps
read: the file on disk (path, size, time stamp), its setup, the steps and the
difference step. So a new cell, interpolation, placement or traverse correction
bins the cleaned readings again without running the steps again. The cache
changes when the steps run, never what they give.
"""

from __future__ import annotations

import json
import os
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from nsgeo.geometry import Grid
from nsgeo.mag import (
    DEFAULT_CELL_M,
    MagFile,
    MagFileError,
    MagReadings,
    display_centre,
    grid_map,
    mosaic,
)
from nsgeo.processing import StepRefused, StepStack
from nsgeo.render import PercentileClip
from nsgeo.slices import CubeFrame, SiteLattice, limit_over_slices

from nsgeo_qgis.slices_plan import SITE_MAX_COVERED_PIXELS, SITE_MAX_PIXELS, SliceFinish

#: Half the display range is this percentile of |value - centre| (plan call P12).
MAG_STRETCH_PERCENTILE = 95.0
#: Kriging out to three quarters of the traverse spacing, unsmoothed (P15).
DEFAULT_MAG_FINISH = SliceFinish(method="kriging", max_distance_spacings=0.75)
#: The most pixels an exported mag map may have: one float32 band, written on the GUI thread.
MAG_EXPORT_MAX_PIXELS = 100_000_000


@dataclass(frozen=True)
class MagSettings:
    cell: float = DEFAULT_CELL_M
    finish: SliceFinish = DEFAULT_MAG_FINISH


@dataclass(frozen=True, eq=False)
class MagMosaic:
    """The maps drawn together on one north-up lattice."""

    array: np.ndarray  # (H, W) float32, NaN nodata
    lattice: SiteLattice
    grids: tuple[str, ...]  # drawn, in site order
    left_out: tuple[str, ...]  # in another CRS (plan call P11)
    #: A difference map: the ramp is centred on 0, not on the median.
    zero_centred: bool = False
    #: Left out because a step refused their readings, with the refusal (#306).
    refused: tuple[tuple[str, StepRefused], ...] = ()
    #: Left out because their file cannot be read (gone, moved, reshaped on disk
    #: or no longer a Grad601 file), with the file's name (#306).
    unreadable: tuple[tuple[str, str], ...] = ()

    def centre(self) -> float:
        return 0.0 if self.zero_centred else display_centre(self.array)

    def limit(self) -> float:
        return limit_over_slices(
            (self.array - self.centre(),), PercentileClip(MAG_STRETCH_PERCENTILE)
        )


def _grid_key(grid: Grid) -> tuple[Any, ...]:
    return (grid.id, grid.origin, grid.azimuth, grid.size_x, grid.size_y, grid.crs)


class MagFileChanged(ValueError):
    """A grid's file no longer has the traverses and readings it was added with."""


def _check_shape(mag: MagFile) -> None:
    """`MagFileChanged` when the file on disk no longer has the traverses and
    readings it was added with: an edit outside nsgeo (#306). Its corrections are
    per traverse, so it is not drawn in part."""
    rows, readings = mag.readings().shape
    if (rows, readings) != (mag.n_rows, mag.n_readings):
        raise MagFileChanged(
            f"{mag.path.name} has changed on disk: it now holds {rows} traverses of "
            f"{readings} readings, not {mag.n_rows} of {mag.n_readings}. "
            "Add it again to map it."
        )


class MagEngine:
    def __init__(self, *, max_entries: int = 32) -> None:
        self._max = max(1, int(max_entries))
        self._maps: OrderedDict[tuple[Any, ...], tuple[CubeFrame, np.ndarray]] = OrderedDict()
        #: The cleaned readings, or the refusal `(message, index, title)` of a step
        #: that refused them: remembered too, so a redraw does not run it again.
        self._cleaned: OrderedDict[tuple[Any, ...], np.ndarray | tuple[str, int, str]] = (
            OrderedDict()
        )

    def cleaned(self, mag: MagFile, steps: str, difference: int | None) -> np.ndarray:
        """The file's readings run through `steps` (canonical JSON of the step
        dicts), or step `difference`'s before minus after: read-only, and
        computed once per file on disk, setup, steps and difference. Missing
        readings stay NaN where they are. `ValueError` for a file reshaped on
        disk; `StepRefused` when a step refuses."""
        stat = os.stat(mag.path)
        key = (str(mag.path), stat.st_size, stat.st_mtime_ns, mag.setup, steps, difference)
        hit = self._cleaned.get(key)
        if hit is None:
            hit = self._clean(mag, steps, difference)
            self._cleaned[key] = hit
            while len(self._cleaned) > self._max:
                self._cleaned.popitem(last=False)
        else:
            self._cleaned.move_to_end(key)
        if isinstance(hit, tuple):
            raise StepRefused(*hit)  # a fresh one each time: no traceback carried over
        return hit

    @staticmethod
    def _clean(
        mag: MagFile, steps: str, difference: int | None
    ) -> np.ndarray | tuple[str, int, str]:
        _check_shape(mag)
        stack: StepStack[MagReadings] = StepStack.from_dicts(json.loads(steps) if steps else [])
        stack.source = MagReadings(mag.readings(), mag.setup)
        try:
            shown = stack.result() if difference is None else stack.difference(difference)
        except StepRefused as exc:
            return (str(exc), exc.index, exc.title)
        out = shown.data
        out.setflags(write=False)
        return out

    def grid_map(
        self,
        mag: MagFile,
        grid: Grid,
        settings: MagSettings,
        steps: str = "",
        difference: int | None = None,
    ) -> tuple[CubeFrame, np.ndarray]:
        """The frame over `grid` and its finished map, computed once per input set.

        `steps` is the canonical JSON of the grid's step dicts (`""` for none): the
        readings are run through them before binning. `difference=i` draws what step
        `i` changed (before minus after) instead of the result."""
        stat = os.stat(mag.path)
        key = (mag, stat.st_size, stat.st_mtime_ns, _grid_key(grid), settings, steps, difference)
        hit = self._maps.get(key)
        if hit is not None:
            self._maps.move_to_end(key)
            return hit
        finish = settings.finish.in_metres(mag.setup.spacing_m)
        _check_shape(mag)
        readings = None
        if steps or difference is not None:
            readings = self.cleaned(mag, steps, difference)
        made = grid_map(mag, grid, settings.cell, finish, readings)
        self._maps[key] = made
        while len(self._maps) > self._max:
            self._maps.popitem(last=False)
        return made

    def mosaic(
        self,
        items: Sequence[tuple[MagFile, Grid, str]],
        settings: MagSettings,
        *,
        max_pixels: int = SITE_MAX_PIXELS,
        max_covered: int = SITE_MAX_COVERED_PIXELS,
        difference: int | None = None,
    ) -> MagMosaic | None:
        """Every grid in `items` on one lattice, in the CRS of the first.
        A grid in another CRS is left out and named, and so is one whose steps
        refuse its readings (`refused`) or whose file cannot be read
        (`unreadable`), unless no grid is left to draw: then the first grid's
        reason is raised (#306). None for no items. The
        lattice doubles its pixel until it fits `max_pixels` and `max_covered`
        (the drawing's limits by default; an export passes its own).
        `difference=i` draws step `i`'s before minus after on every grid
        (the Mag panel passes one grid), centred on 0."""
        if not items:
            return None
        crs = items[0][1].crs
        drawn = [(m, g, s) for m, g, s in items if g.crs == crs]
        left_out = tuple(g.id for _, g, _ in items if g.crs != crs)
        maps = []
        mapped: list[str] = []
        refused: list[tuple[str, StepRefused]] = []
        unreadable: list[tuple[str, str]] = []
        first: Exception | None = None
        for m, g, s in drawn:
            try:
                maps.append(self.grid_map(m, g, settings, s, difference))
                mapped.append(g.id)
            except StepRefused as exc:
                # Without its traceback: the map would keep the frames and their arrays.
                refused.append((g.id, exc.with_traceback(None)))
                first = first or exc
            except (OSError, MagFileError, MagFileChanged) as exc:
                unreadable.append((g.id, m.path.name))
                first = first or exc
        if first is not None and not maps:
            raise first
        lattice, array = mosaic(
            maps,
            settings.cell,
            crs,
            max_pixels=max_pixels,
            max_covered=max_covered,
        )
        return MagMosaic(
            array,
            lattice,
            tuple(mapped),
            left_out,
            zero_centred=difference is not None,
            refused=tuple(refused),
            unreadable=tuple(unreadable),
        )

    def clear(self) -> None:
        self._maps.clear()
        self._cleaned.clear()
