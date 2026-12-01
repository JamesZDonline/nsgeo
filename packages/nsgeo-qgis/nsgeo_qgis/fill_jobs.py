"""A fill built off the GUI thread, landed only where the engine still wants it (#193).

A `FillJob` is a `RefineJob`: `run(should_stop)` executes on a worker and uses
only numpy and what it captured when it was made (a copy of the populated
mask, the immutable frame and settings). It touches no Qt, session or QGIS
object and never the engine. `land()` runs on the GUI thread afterwards and
asks the engine to hold the result; the engine refuses when anything the job
was made for has moved (`SliceEngine._land_fill`).

`build_fill`, the one fill rule, and `solve_key`, the solved-slice cache key,
live here: the engine, the fill job and the stretch job all use them, and this
module imports neither engine, so none of them imports lazily (#236). Tests
patch `fill_jobs.build_fill`, the one seam every path calls through.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np
from nsgeo.slices import (
    CubeFrame,
    CurvaturePlan,
    FillWeights,
    FinishSettings,
    SliceFill,
    plan_fill,
    warm_north_up_plan,
)

from nsgeo_qgis.slices_plan import PREVIEW_METHOD

if TYPE_CHECKING:
    from nsgeo.slices import Footprint
    from qgis.core import QgsCoordinateTransformContext

    from nsgeo_qgis.site_engine import SiteEngine
    from nsgeo_qgis.site_geometry import SiteLattice
    from nsgeo_qgis.slices_engine import SliceEngine


def solve_key(values: np.ndarray) -> bytes:
    """The solved-slice cache key of `values` (plan call 8): a BLAKE2b digest
    of their bytes, shape and dtype. The values themselves, never the window
    they came from: another preset or line set at the same window gives other
    values on the same plan, and must not be served this solve."""
    values = np.ascontiguousarray(values)
    digest = hashlib.blake2b(values.tobytes(), digest_size=16)
    digest.update(str(values.shape).encode())
    digest.update(str(values.dtype).encode())
    return digest.digest()


#: The share of a minimum-curvature fill's progress that is the plan itself.
CURVATURE_SHARE = 0.7


def build_fill(
    populated: np.ndarray,
    cell: float,
    settings: FinishSettings,
    *,
    should_stop: Callable[[], bool] | None = None,
    progress: Callable[[float], None] | None = None,
) -> tuple[SliceFill, FillWeights | None]:
    """The one fill rule (plan call 5): the fill for these settings and, for
    minimum curvature, the kriging stand-in at the same max distance and
    search radius. Progress covers both: the plan to `CURVATURE_SHARE`, the
    preview after it, ending at 1.0."""
    md, sr = settings.max_distance_m, settings.search_radius_m
    curvature = settings.method == "min_curvature"
    share = CURVATURE_SHARE if curvature else 1.0

    def first(part: float) -> None:
        if progress is not None:
            progress(part * share)

    fill = plan_fill(
        populated, cell, settings.method, md, sr, should_stop=should_stop, progress=first
    )
    preview: FillWeights | None = None
    if isinstance(fill, CurvaturePlan):

        def second(part: float) -> None:
            if progress is not None:
                progress(share + part * (1.0 - share))

        built = plan_fill(
            populated, cell, PREVIEW_METHOD, md, sr, should_stop=should_stop, progress=second
        )
        assert isinstance(built, FillWeights)  # kriging plans weights
        preview = built
    return fill, preview


class FillJob:
    def __init__(
        self,
        engine: SliceEngine,
        populated: np.ndarray,
        frame: CubeFrame,
        settings: FinishSettings,
        grid_id: str | None,
        key: tuple[Any, ...],
        epoch: int,
        warm_north_up: bool = False,
    ) -> None:
        self._engine = engine
        #: This grid's: also plan the north-up resample for `frame` after the
        #: fill, so the landing draw's first `to_north_up` is one sample. A stopped
        #: job inserts nothing; a fill refused at landing (stale) still leaves
        #: its plan in one of the two LRU slots until the next frame replaces it.
        self.warm_north_up = warm_north_up
        self._populated = populated
        self._settings = settings
        self.grid_id = grid_id
        self.key = key
        self.frame = frame
        self.epoch = epoch
        self.fill: SliceFill | None = None
        self.preview: FillWeights | None = None
        #: Written by the worker, read by the GUI thread: a float store.
        self.fraction = 0.0

    def run(self, should_stop: Callable[[], bool]) -> None:
        """Worker thread. Raises `SolveStopped` when stopped and holds nothing."""

        def report(part: float) -> None:
            self.fraction = max(self.fraction, part)

        self.fill, self.preview = build_fill(
            self._populated,
            self.frame.cell,
            self._settings,
            should_stop=should_stop,
            progress=report,
        )
        if self.warm_north_up and not should_stop():
            warm_north_up_plan(self.frame, should_stop)
        self.fraction = 1.0

    def land(self) -> bool:
        """GUI thread: hold the fill if the engine still wants it.

        Either way the job lets go of its mask, which only `run` read.
        Installed: the job keeps its `fill` and `preview` (the engine holds the
        same objects, so nothing is freed by letting go), because a later job
        may read them on the worker. Refused: the job lets go of its fill and
        preview too, so a stale job kept by a caller never holds a refused
        fill beside the next build. A reader must therefore treat
        `fill is None` as "this work is stale: measure nothing".
        """
        installed = False
        try:
            installed = self._engine._land_fill(self)
            return installed
        finally:
            # The mask was only `run`'s input: let it go either way (#236).
            self._populated = np.zeros(0, dtype=bool)
            if not installed:
                self.fill = None
                self.preview = None


class FootprintJob:
    """One grid's footprint on the site lattice, gathered off the GUI thread (#193).

    A `RefineJob` like `FillJob`. Everything is captured on the GUI thread when
    the job is made: the grid id, the engine's frame, the lattice and a copy of
    the project's transform context. `run` calls `site_geometry.gather_footprint`
    with those alone (numpy and a `QgsCoordinateTransform` built inside, which is
    not a QObject), never the engine or the project. `land` runs on the GUI
    thread and the engine refuses a footprint whose lattice or frame has moved
    or whose grid is no longer ready (`SiteEngine._land_footprint`).
    """

    def __init__(
        self,
        engine: SiteEngine,
        grid_id: str,
        frame: CubeFrame,
        lattice: SiteLattice,
        context: QgsCoordinateTransformContext,
    ) -> None:
        self._engine = engine
        self.grid_id = grid_id
        self.frame = frame
        self.lattice = lattice
        self._context = context
        self.footprint: Footprint | None = None
        self.fraction = 0.0

    def run(self, should_stop: Callable[[], bool]) -> None:
        """Worker thread. One call is not interruptible; a stop before it skips it."""
        from nsgeo_qgis import site_geometry

        if should_stop():
            return
        self.footprint = site_geometry.gather_footprint(self.frame, self.lattice, self._context)
        self.fraction = 1.0

    def land(self) -> bool:
        """GUI thread: hold the footprint if the engine still wants it. Refused
        or not, the job keeps nothing the engine does not hold."""
        installed = False
        try:
            installed = self._engine._land_footprint(self)
            return installed
        finally:
            if not installed:
                self.footprint = None
