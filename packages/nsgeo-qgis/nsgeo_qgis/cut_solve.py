"""The working cut's minimum curvature, solved behind the kriging (cut spec §4.7).

Split from `cut_sections.py` (#171 §5): `_CutSolve` is a mixin of `CutSections`, whose
`__init__` makes the state and the timers it drives. `CutLevelJob` is one depth's job.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np
from nsgeo.model import is_cut_key
from nsgeo.slices import (
    CurvaturePlan,
    FinishSettings,
    SectionColumns,
    ZAxis,
    curvature_margin_cells,
    plan_section_curvature,
    section_crops,
    solve_section_level,
    solve_section_level_whole,
    uses_crops,
)
from qgis.core import Qgis

from nsgeo_qgis.cut_section_data import _Entry, _solved_provenance
from nsgeo_qgis.log import log as _log

if TYPE_CHECKING:
    from nsgeo.model import Cut
    from qgis.PyQt.QtCore import QTimer

    from nsgeo_qgis.cut_cubes import _Failure
    from nsgeo_qgis.cut_section_data import CutSource
    from nsgeo_qgis.refine import Refiner
    from nsgeo_qgis.session import SiteSession

#: How long the working cut's section rests before its minimum curvature is
#: solved, so a settings drag or a quick pass does not start a solve per step.
CUT_SOLVE_REST_MS = 300
#: The most often a landing solve redraws the profile.
CUT_REDRAW_MS = 250
#: The cut worker's thread-name prefix; tests and crash reports look for it.
CUT_THREAD_NAME_PREFIX = "nsgeo-cut"


class _SolveInputs:
    """What every depth of one solve shares: the cube, and the crops and their plans.

    Built by the first job, on the worker, so the crops' multigrid plans never
    cost the GUI thread a frame. Only the worker touches it after that. Above
    `CROP_MAX_DISTANCE_SPACINGS` (0.5) there are no crops: every depth solves the
    engine's own whole-frame `plan`, which a solve only reads, so the jobs
    share it (cut spec §4.7; the core's `uses_crops`).
    """

    def __init__(
        self,
        key: str,
        stamp: tuple[Any, ...],
        cube: Any,
        columns: SectionColumns,
        settings: FinishSettings,
        spacing: float,
        plan: CurvaturePlan | None = None,
    ):
        self.key = key  # what the solve is for, so a landing can be checked against it
        self.stamp = stamp
        self.cube = cube
        self.columns = columns
        self.settings = settings
        self.spacing = spacing
        self.whole = not uses_crops(settings.max_distance_m, spacing)
        self.plan = plan
        if self.whole and plan is None:
            raise ValueError("a section above the crop threshold needs the frame's plan")
        self.crops: tuple[Any, ...] | None = None
        self.plans: tuple[Any, ...] = ()

    def prepare(self) -> None:
        if self.whole or self.crops is not None:
            return
        frame = self.cube.frame
        margin = curvature_margin_cells(self.settings, frame.cell, self.spacing)
        crops = section_crops(self.columns, frame, margin)
        self.plans = plan_section_curvature(
            self.cube.coverage() > 0, crops, frame.cell, self.settings.max_distance_m
        )
        self.crops = crops


class CutLevelJob:
    """One depth of a cut's minimum-curvature solve (a `RefineJob`)."""

    def __init__(self, level: int, inputs: _SolveInputs) -> None:
        self.level = level
        self.result: np.ndarray | None = None
        self._inputs = inputs
        self.key = inputs.key
        self.stamp = inputs.stamp

    def run(self, should_stop: Callable[[], bool]) -> None:
        inputs = self._inputs
        if inputs.whole:
            assert inputs.plan is not None
            self.result = solve_section_level_whole(
                inputs.cube.level(self.level),
                inputs.columns,
                inputs.plan,
                inputs.settings,
                inputs.cube.frame.cell,
                should_stop,
            )
            return
        inputs.prepare()
        assert inputs.crops is not None
        self.result = solve_section_level(
            inputs.cube.level(self.level),
            inputs.columns,
            inputs.crops,
            inputs.plans,
            inputs.settings,
            inputs.cube.frame.cell,
            should_stop,
        )


class _CutSolve:
    """The working cut's solve: armed, rested, run on the cut worker, landed, stopped."""

    if TYPE_CHECKING:  # made by `CutSections`
        session: SiteSession
        section_changed: Any  # CutSections' pyqtSignal(str)
        _cache: dict[str, _Entry]
        _waiting: dict[str, str]
        _failed: dict[str, _Failure]
        _working: str | None
        _stamp: tuple[Any, ...] | None
        _solve_failed: tuple[str, tuple[Any, ...], int] | None
        _band: tuple[float, float] | None
        _ordered_centre: int | None
        _refiner: Refiner
        _rest: QTimer
        _redraw: QTimer

        def _cut(self, key: str) -> Cut | None: ...
        def source_for(self, grid_id: str) -> CutSource | None: ...
        def _release_cubes(self, only: str | None = None) -> None: ...

    @staticmethod
    def _sync_count(entry: _Entry) -> None:
        """Say how many depths are really solved (a cancelled or resumed solve
        leaves a count that is behind its rows)."""
        section = entry.section
        if section.standing_in and section.solved[0] != len(entry.levels):
            entry.section = dataclasses.replace(section, solved=(len(entry.levels), section.z.nz))

    # ---- minimum curvature, behind the kriging (cut spec §4.7) ----------------
    def _arm(self, key: str, stamp: tuple[Any, ...]) -> None:
        """The working cut's section stands in for minimum curvature: solve it
        once it has rested. Already armed for this very section, nothing
        moves, so a redraw of it never restarts the rest. A solve that failed for
        this very section, in this very open, is not tried again (#171 §5)."""
        if self._working == key and self._stamp == stamp:
            return
        if self._solve_failed == (key, stamp, self.session.open_serial):
            return
        # Armed for anything else: a failure no longer blocks (going back to the failed
        # inputs later solves them again), and the section no longer says it stopped.
        self._solve_failed = None
        self._cancel()
        self._working = key
        self._stamp = stamp
        entry = self._cache.get(key)
        if entry is not None and entry.section.stopped:
            entry.section = dataclasses.replace(entry.section, stopped=False)
        self._rest.start(CUT_SOLVE_REST_MS)

    def _cancel(self, *, failed: bool = False) -> None:
        """Stop the solve and the rest; nothing more lands. Safe at any time.

        `failed` is for a stop that leaves the cut on screen: its count is brought up to
        the rows that landed since the last redraw, the section is marked stopped, and the
        profile is told so its title says both. Any other stop is for a cut leaving the
        screen, or one whose section is dropped, and tells nobody (#171 §5)."""
        self._rest.stop()
        self._redraw.stop()
        self._refiner.cancel()
        key = self._working
        entry = None if key is None else self._cache.get(key)
        if entry is not None:
            self._sync_count(entry)  # rows that landed since the last redraw count
        self._working = None
        self._stamp = None
        self._ordered_centre = None
        if failed and key is not None and entry is not None and entry.section.standing_in:
            entry.section = dataclasses.replace(entry.section, stopped=True)
            self.section_changed.emit(key)

    def _fail_solve(self) -> None:
        """The working cut's solve cannot go on: remember it so the redraw that tells the
        profile, and any later one, does not arm it again, then stop it."""
        if self._working is not None and self._stamp is not None:
            self._solve_failed = (self._working, self._stamp, self.session.open_serial)
        self._cancel(failed=True)

    def _on_window_changed(self, lo_ns: float, hi_ns: float) -> None:
        """Remember the slice band: the next solve starts at its centre. A solve
        under way is started again once the band has rested, so the depths still
        owed are reordered outward from the new centre (`_start_solve` resumes
        from the depths already solved)."""
        try:
            self._band = (float(lo_ns), float(hi_ns))
            if self._working is None:
                return
            # `window_changed` fires on every slice refresh, site redraw and re-announce, so a
            # running solve is reordered only when the centre depth it was ordered on has moved.
            entry = self._cache.get(self._working)
            if (
                self._ordered_centre is None
                or entry is None
                or self._centre_level(entry.section.z) != self._ordered_centre
            ):
                self._rest.start(CUT_SOLVE_REST_MS)
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            _log(f"could not note the slice band: {exc}", Qgis.MessageLevel.Warning)

    def _on_item_opened(self, key: str) -> None:
        """Opening anything but the working cut stops its solve. Opening a cut on
        another engine lets go of the cubes built for the others; opening a line
        drops nothing, so the way back to the cut keeps its cube and its solve."""
        try:
            if self._working is not None and key != self._working:
                self._cancel()
            if is_cut_key(key):
                cut = self._cut(key)
                # A cut with no source (its grid is not shown) reads no cube: opening it
                # leaves the working cut's cube and solve for the way back.
                if cut is not None and self.source_for(cut.grid_id) is not None:
                    self._release_cubes(only=key)
                failed = self._failed.get(key)
                if failed is not None and failed.opens < self.session.open_serial:
                    # Opened again after an earlier failure: tried once more. A failure
                    # written during this very open (the profile's slot may run first) is
                    # left alone, so an open builds once whatever the slot order.
                    del self._failed[key]
                    self._waiting.pop(key, None)
                    self.section_changed.emit(key)
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            _log(f"could not stop a cut's solve: {exc}", Qgis.MessageLevel.Warning)

    def _centre_level(self, z: ZAxis) -> int:
        """The depth the slice band sits on, or the middle of the axis."""
        if self._band is None:
            return z.nz // 2
        # `window_changed` carries (first level's time, last level's time), so
        # rounding gives the levels and the window is one level wider than it
        # is long; `floor` on a float time would land a level low.
        lo, hi = self._band
        k0 = min(max(round((lo - z.t0_ns) / z.dz_ns), 0), z.nz - 1)
        k1 = min(max(round((hi - z.t0_ns) / z.dz_ns) + 1, k0 + 1), z.nz)
        return (k0 + k1 - 1) // 2

    def _start_solve(self) -> None:
        """The rest is over: one job per depth still owed, centre outward."""
        try:
            key, stamp = self._working, self._stamp
            if key is None or stamp is None:
                return
            cut = self._cut(key)
            source = None if cut is None else self.source_for(cut.grid_id)
            entry = self._cache.get(key)
            if cut is None or source is None or entry is None or entry.stamp != stamp:
                self._cancel()
                return
            section = entry.section
            engine = source.engine
            if not section.standing_in or not engine.has_cube:
                self._cancel()
                return
            done = entry.levels
            nz = section.z.nz
            centre = self._centre_level(section.z)
            self._ordered_centre = centre
            owed = sorted(
                (k for k in range(nz) if k not in done), key=lambda k: (abs(k - centre), k)
            )
            if not owed:
                self._finish(key)
                return
            grid = self.session.grid(cut.grid_id)
            plan = None
            if not uses_crops(source.settings.max_distance_m, grid.default_spacing):
                # Above the crop threshold the engine's own whole-frame plan solves each depth;
                # `_build` held it as the section's `fill` (M15 final review, I1).
                fill, _ = engine.section_fills(source.finish)
                assert isinstance(fill, CurvaturePlan)
                plan = fill
            inputs = _SolveInputs(
                key,
                stamp,
                engine.cube(),
                section.columns,
                source.settings,
                grid.default_spacing,
                plan,
            )
            jobs = [CutLevelJob(k, inputs) for k in owed]
            self._refiner.start(jobs, self._on_landed, self._on_failed)
        except Exception as exc:  # noqa: BLE001 -- a slot on a timer
            _log(f"could not start a cut's minimum curvature: {exc}", Qgis.MessageLevel.Critical)
            self._fail_solve()

    def _on_landed(self, job: Any) -> None:
        """A depth is solved: its row replaces the kriging row, if the section
        it was made for is still the one cached."""
        try:
            entry = self._cache.get(job.key)
            if (
                entry is None
                or job.key != self._working
                or entry.stamp != job.stamp
                or job.result is None
            ):
                return
            section = entry.section
            section.values[job.level] = job.result
            entry.levels.add(job.level)
            if len(entry.levels) >= section.z.nz:
                self._finish(job.key)
            elif not self._redraw.isActive():
                self._redraw.start(CUT_REDRAW_MS)
        except Exception as exc:  # noqa: BLE001 -- a refine callback
            _log(f"could not land a cut's depth: {exc}", Qgis.MessageLevel.Critical)

    def _on_failed(self, message: str) -> None:
        try:
            _log(f"a cut's minimum curvature failed: {message}", Qgis.MessageLevel.Critical)
            self._fail_solve()
        except Exception as exc:  # noqa: BLE001 -- a refine callback
            _log(f"could not report a cut's failure: {exc}", Qgis.MessageLevel.Critical)

    def _flush_redraw(self) -> None:
        try:
            key = self._working
            if key is not None and key in self._cache:
                self._publish(key, finished=False)
        except Exception as exc:  # noqa: BLE001 -- a slot on a timer
            _log(f"could not redraw a cut's section: {exc}", Qgis.MessageLevel.Critical)

    def _finish(self, key: str) -> None:
        """Every depth is solved: the section is minimum curvature now."""
        self._redraw.stop()
        self._publish(key, finished=True)
        self._cancel()

    def _publish(self, key: str, *, finished: bool) -> None:
        """Replace the cached section by one that says how far the solve is, and
        tell the profile. The rows are shared, so nothing is copied."""
        entry = self._cache[key]
        section = entry.section
        nz = section.z.nz
        done = nz if finished else len(entry.levels)
        if finished:
            section = dataclasses.replace(
                section,
                method="min_curvature",
                standing_in=False,
                solved=(nz, nz),
                provenance_json=_solved_provenance(section.provenance_json),
            )
        else:
            section = dataclasses.replace(section, solved=(done, nz))
        entry.section = section
        self.section_changed.emit(key)
