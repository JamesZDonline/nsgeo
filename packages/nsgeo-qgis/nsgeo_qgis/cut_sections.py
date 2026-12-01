"""A cut's vertical section, read from the cube the Slices panel holds (cut spec §4.3, §4.4).

A cut is drawn on a grid, and the section beneath it is the cube read along
the path (`nsgeo.slices.section`). The plugin never builds a cube for it: the
cube, its finish settings, its fill weights and its palette are the Slices
panel's, so a cut shows what the slice shows, cut another way (plan call 5).

* **Which source.** In This grid, a cut on the grid the panel shows reads
  `SlicesDock.engine`; a cut on another grid has no source and says so
  (`NO_SOURCE_TEXT`), even when the site engine still holds that grid. In
  Whole site, a cut reads its grid's `SiteEngine` engine, finished with the
  site's settings and never with the site's gain (`SiteEngine._shown`'s
  `a * values + b`): normalising is for a map that joins grids, and a section
  belongs to one (cut spec call 10).
* **The cube.** Opening a cut builds the engine's resident cube under a wait
  cursor (`build_cube=True`); a hover preview never does (`NO_CUBE_TEXT`), so
  moving the pointer cannot freeze the canvas (cut spec §5).
  A streaming engine whose estimate is over the residency budget is not asked
  to (`TOO_BIG_TEXT`), and one under it drops the cube again once no cut reads
  it: a cut on another engine opens, the cut is deleted, its source engine
  changes (a scope switch, another grid, a disposed engine), or the site
  closes. Moving the working item to a line drops nothing, so a visit to a
  line keeps the cube and the solve; memory stays bounded to one cut-built
  cube. A resident engine's cube is never dropped here (M15 final review, I2).
  A build that failed is not tried again on every slice tick: it waits for
  another engine, the engine being prepared again, or the cut being opened
  again (`BUILD_FAILED_TEXT`).
* **Redraws.** Each section is cached with a fingerprint of everything it was
  made from. The Slices panel, the survey's cuts and grids, and closing the
  site each re-check the cache, and a section whose fingerprint moved is
  dropped and announced (`section_changed`), so the profile asks again. Every
  call resolves its source afresh: a cached section is never served from an
  engine the panel has let go of.
* **Minimum curvature** has no weights to reuse, so until it is solved a cut
  shows kriging at the same max distance and smoothing (`standing_in`, plan
  call 6; cut spec call 12). The working cut (the one opened, never a hover)
  is solved in the background once its section has rested `CUT_SOLVE_REST_MS`:
  one `CutLevelJob` per depth, on a worker of its own (`nsgeo-cut`, plan call
  8) so the slice's own refine never queues behind it, solved outward from the
  slice band's centre, and again from the new centre once the band has moved and
  rested. Up to a max distance of `CROP_MAX_DISTANCE_SPACINGS` (0.5) line
  spacings a depth solves on crops round the cut; above it, including the
  default 0.75, on the engine's whole-frame plan, since a coverage hole couples
  further than any crop reaches (M15 final review, I1). A window change that
  keeps the band's centre depth does not restart a running solve. Each landed
  row replaces the kriging row in place, and the profile is told at most every
  `CUT_REDRAW_MS`. Anything that changes the cut, its grid, the panel's
  settings, the open item or the site stops the solve, and a stopped solve
  lands nothing: a row is written only while the section it was made for is
  still the cached one.

**Measured** (Task 6, 2026-11-11, Sunnyside Grid 1 at its remembered settings: 0.05 m cell,
minimum curvature, max distance 0.5 spacings, smoothing Y 0.1 m, 463 depths; a 12 m cut across
the grid, this machine, offscreen):

* The cube build the first open pays: about 0.5 s.
* The first preview of a cut, or the redraw after a settings change (a kriging section built
  on the GUI thread): 0.9 s first, 1.4 s after a max-distance change. Over the 100 ms a hover
  should cost, but it is paid once per cut and setting, not per hover.
* A repeat preview on the same section (another column): 6 ms.
* Until the 12 m cut is solved: 99.5 s (0.215 s a depth), which is over the minute the spec
  hoped for. Task 1 measured the same rate on the ten real lines (0.2 s a depth); Grid 1's
  463 depths, not 211, make the total.

Qt only through `qgis.PyQt`.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
from nsgeo.model import Cut, is_cut_key
from nsgeo.processing import time_base_of
from nsgeo.slices import (
    CurvaturePlan,
    FinishSettings,
    SectionColumns,
    ZAxis,
    column_distances,
    curvature_margin_cells,
    finish_section,
    plan_section_curvature,
    section_columns,
    section_crops,
    solve_section_level,
    solve_section_level_whole,
    uses_crops,
)
from qgis.core import Qgis
from qgis.PyQt.QtCore import QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.refine import Refiner
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.slices_engine import SliceEngine
from nsgeo_qgis.slices_plan import DEFAULT_BUDGET_BYTES, PREVIEW_METHOD, SliceFinish

if TYPE_CHECKING:
    from nsgeo_qgis.ui.slices_dock import SlicesDock

NO_SOURCE_TEXT = "{name} is on {grid}. Show {grid} in the Slices panel to see it."
NO_CUBE_TEXT = "Select {name} to build {grid}'s cube for it."
PREPARING_TEXT = "{grid} is being prepared again. The cut will redraw when it is ready."
BUILD_FAILED_TEXT = "{grid}'s cube could not be built for this cut: {reason}"
TOO_BIG_TEXT = (
    "{grid}'s cube is too large to hold in memory for a cut. "
    "Use a coarser cell or a shorter depth range in the Slices panel."
)

#: How long the working cut's section rests before its minimum curvature is
#: solved, so a settings drag or a quick pass does not start a solve per step.
CUT_SOLVE_REST_MS = 300
#: The most often a landing solve redraws the profile.
CUT_REDRAW_MS = 250
#: The cut worker's thread-name prefix; tests and crash reports look for it.
CUT_THREAD_NAME_PREFIX = "nsgeo-cut"

SCOPE_LABELS = {"grid": "This grid", "site": "Whole site (not normalised)"}


@dataclass(frozen=True)
class CutSource:
    """Where a section's values come from, as the Slices panel stands now."""

    grid_id: str
    scope: str  # "grid" or "site"
    engine: SliceEngine
    finish: SliceFinish
    settings: FinishSettings
    palette: str
    unipolar: bool


@dataclass(frozen=True)
class CutSection:
    """One cut's section, ready to draw."""

    key: str
    values: np.ndarray  # (nz, n) float32, NaN where blank
    z: ZAxis
    columns: SectionColumns
    method: str  # the method drawn: "kriging" while it stands in for minimum curvature
    standing_in: bool
    solved: tuple[int, int]  # (depths done, depths in all) of the real minimum-curvature solve
    source: CutSource
    provenance_json: str
    #: The solve failed and waits for the cut to be reopened or its inputs to change (#171 §5).
    stopped: bool = False


def _solved_provenance(provenance_json: str) -> str:
    """A kriging stand-in's provenance, relabelled as the minimum curvature it stood in for."""
    doc = json.loads(provenance_json)
    doc["finish"]["method"] = "min_curvature"
    doc.pop("standing_in_for", None)
    return json.dumps(doc)


@dataclass
class _Entry:
    """A cached section and what it was made from.

    `stamp` is everything that changes its ROWS; `shown` is what only changes
    how it is labelled or coloured (the palette, the cut's name). A solve and
    its solved depths belong to the stamp, so a recolour or a rename keeps them
    (cut spec §4.7: a solved section stays while the source and settings hold).
    """

    stamp: tuple[Any, ...]
    shown: tuple[Any, ...]
    section: CutSection
    levels: set[int]


@dataclass(frozen=True)
class _Failure:
    """A cube build that failed, and what it was tried against."""

    engine: SliceEngine
    preparation: int
    frame: Any
    z: Any
    opens: int  # the session's `open_serial` when it was written
    reason: str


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


class CutSections(QObject):
    """Sections for the survey's cuts, from the Slices panel's engines."""

    section_changed = pyqtSignal(str)  # a cached section's inputs moved: ask again

    def __init__(
        self, session: SiteSession, slices_dock: SlicesDock, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.slices_dock = slices_dock
        self._cache: dict[str, _Entry] = {}
        #: Cuts last answered with a message, and what they wait for: "source"
        #: (no engine shows their grid), "cube" (a preview with none built),
        #: "too_big" (a streaming engine over the residency budget) or "failed"
        #: (a build that failed, waiting for its inputs to change).
        #: A cut with nothing cached would never be announced otherwise.
        self._waiting: dict[str, str] = {}
        #: Cuts opened on a streaming engine, and the engine whose cube each one built (or
        #: found): the cube is dropped once none of them reads it (M15 final review, I2).
        self._streamed: dict[str, SliceEngine] = {}
        #: Cuts whose cube build failed, as a `_Failure`: the build is not tried again while
        #: the engine, its preparation and its frame and z still hold, however often a slider
        #: ticks. A failure is stamped with the session's `open_serial`, which moves before
        #: `line_opened` is emitted, so one written during an open is told apart from an older
        #: one whichever of the open's slots (the profile's or this one) runs first.
        self._failed: dict[str, _Failure] = {}
        #: The working cut's minimum curvature (cut spec §4.7). `_working` is
        #: the key waiting out its rest or being solved, `_stamp` the cached
        #: section's values stamp it was armed for.
        self._working: str | None = None
        self._stamp: tuple[Any, ...] | None = None
        #: The last solve that failed, as (key, values stamp, `open_serial`): it is not armed
        #: again until the cut's rows change or it is opened again (#171 §5). `open_serial`
        #: moves before `line_opened` is emitted, so a reopen retries whichever slot runs first.
        self._solve_failed: tuple[str, tuple[Any, ...], int] | None = None
        self._band: tuple[float, float] | None = None
        #: The centre depth the running solve was ordered outward from, None until it starts.
        self._ordered_centre: int | None = None
        self._refiner = Refiner(self, thread_name_prefix=CUT_THREAD_NAME_PREFIX)
        self._rest = QTimer(self)
        self._rest.setSingleShot(True)
        self._rest.timeout.connect(self._start_solve)
        self._redraw = QTimer(self)
        self._redraw.setSingleShot(True)
        self._redraw.timeout.connect(self._flush_redraw)
        self._connections = [
            (slices_dock.slice_changed, self._on_inputs_changed),
            (slices_dock.window_changed, self._on_window_changed),
            (session.cuts_changed, self._on_inputs_changed),
            (session.grids_changed, self._on_inputs_changed),
            (session.site_closed, self._on_inputs_changed),
            (session.line_opened, self._on_item_opened),
        ]
        for signal, slot in self._connections:
            signal.connect(slot)

    # ---- the source ---------------------------------------------------------
    def source_for(self, grid_id: str) -> CutSource | None:
        """What a cut on `grid_id` reads now, or None when the panel shows no such grid.

        Never builds anything, and never returns an engine that is not
        prepared for `grid_id` (cut spec call 10).
        """
        dock = self.slices_dock
        if not self.session.is_open:
            return None
        try:
            scope = dock.scope()
            if scope == "site":
                if grid_id not in dock.site_engine.ready_grids:
                    return None
                engine = dock.site_engine.engine_for(grid_id)
                finish = dock.site_finish.value()
            else:
                engine = dock.engine
                choice = engine.choice
                if not engine.is_prepared or choice is None or choice.grid_id != grid_id:
                    return None
                finish = dock.grid_finish.value()
            if engine is None or engine.frame is None or engine.z is None or engine.choice is None:
                return None
            settings = engine.finish_settings(finish)
            return CutSource(
                grid_id=grid_id,
                scope=scope,
                engine=engine,
                finish=finish,
                settings=settings,
                palette=dock.palette_combo.currentText(),
                unipolar=engine.output_unipolar,
            )
        except Exception as exc:  # noqa: BLE001 -- reported, then no source
            _log(
                f"could not resolve a cut's source on {grid_id}: {exc}", Qgis.MessageLevel.Critical
            )
            return None

    # ---- sections -----------------------------------------------------------
    def section(self, key: str, *, build_cube: bool) -> CutSection | str:
        """The cut's section, or the message to show in its place.

        `build_cube` is True when the user opened the cut (the build waits
        under a cursor) and False for a hover preview, which never builds.
        """
        cut = self._cut(key)
        if cut is None:
            self._drop(key)
            self._waiting.pop(key, None)
            self._failed.pop(key, None)
            return ""
        source = self.source_for(cut.grid_id)
        if source is None:
            self._drop(key)
            self._waiting[key] = "source"
            text = PREPARING_TEXT if self._preparing(cut.grid_id) else NO_SOURCE_TEXT
            return text.format(name=cut.name, grid=cut.grid_id)
        engine = source.engine
        if not engine.has_cube:
            if not build_cube:
                # Only the cut on screen needs telling when a cube is held, so a hover over
                # many cuts leaves one entry, not one per cut ever previewed (#171 §5).
                for other in [k for k, why in self._waiting.items() if why == "cube"]:
                    del self._waiting[other]
                self._waiting[key] = "cube"
                return NO_CUBE_TEXT.format(name=cut.name, grid=cut.grid_id)
            if self._too_big(source):
                # The engine chose to stream because the cube does not fit the budget; a cut
                # would build it on the GUI thread and hold it while the status says
                # "streaming" (M15 final review, I2).
                self._drop(key)
                self._waiting[key] = "too_big"
                return TOO_BIG_TEXT.format(name=cut.name, grid=cut.grid_id)
            failed = self._failure_for(key, engine)
            if failed is not None:
                self._drop(key)
                self._waiting[key] = "failed"
                return BUILD_FAILED_TEXT.format(name=cut.name, grid=cut.grid_id, reason=failed)
            # The cube this cut built on its old engine goes before the new one is built, so
            # a source switch never holds two.
            self._unhold_other(key, engine)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                engine.cube()
            except Exception as exc:  # noqa: BLE001 -- no lines, a vanished source
                reason = str(exc) or type(exc).__name__  # a MemoryError() says nothing itself
                _log(f"could not build {cut.grid_id}'s cube: {reason}", Qgis.MessageLevel.Warning)
                self._failed[key] = _Failure(
                    engine,
                    engine.preparation_generation,
                    engine.frame,
                    engine.z,
                    self.session.open_serial,
                    reason,
                )
                self._drop(key)
                self._waiting[key] = "failed"
                return BUILD_FAILED_TEXT.format(name=cut.name, grid=cut.grid_id, reason=reason)
            finally:
                QApplication.restoreOverrideCursor()
        self._failed.pop(key, None)
        if build_cube and engine.mode == "streaming":
            self._hold(key, engine)  # the cube is ours to drop when nothing reads it
        self._waiting.pop(key, None)
        stamp, shown = self._fingerprint(cut, source)
        entry = self._cache.get(key)
        if entry is not None and entry.stamp != stamp:
            entry = None
        if entry is None:
            entry = _Entry(stamp, shown, self._build(key, cut, source), set())
            self._cache[key] = entry
        else:
            self._relabel(entry, cut, source, shown)
            self._sync_count(entry)
        if build_cube and entry.section.standing_in:
            self._arm(key, stamp)  # may clear `stopped`, so the section is read after it
        return entry.section

    @staticmethod
    def _too_big(source: CutSource) -> bool:
        """Whether the source's engine streams because its cube would not fit the budget."""
        engine = source.engine
        return engine.mode == "streaming" and engine.estimate.total_bytes > DEFAULT_BUDGET_BYTES

    def _failure_for(self, key: str, engine: SliceEngine) -> str | None:
        """The reason a build failed for this cut on this engine, while neither the
        engine, its preparation, frame or z have changed since; None when it may be tried."""
        failed = self._failed.get(key)
        if failed is None:
            return None
        if (
            failed.engine is engine
            and failed.preparation == engine.preparation_generation
            and failed.frame == engine.frame
            and failed.z == engine.z
        ):
            return failed.reason
        del self._failed[key]
        return None

    def _unhold_other(self, key: str, engine: SliceEngine) -> None:
        """Let go of the engine recorded for `key` when it is not `engine`, unless
        another cut still reads it."""
        old = self._streamed.get(key)
        if old is None or old is engine:
            return
        del self._streamed[key]
        if not any(old is other for other in self._streamed.values()):
            self._drop_cube_of(old)

    def _preparing(self, grid_id: str) -> bool:
        """Whether the grid's engine is being prepared, or waits its turn, in either scope.

        In Whole site scope the site engine says so: a grid queued behind
        another is being prepared too, though its own engine is not running yet.
        """
        try:
            dock = self.slices_dock
            if dock.scope() == "site":
                try:
                    state = dock.site_engine.grid_state(grid_id)
                except KeyError:
                    return False  # not in the site source: nothing is preparing it
                return state in ("preparing", "queued")
            engine = dock.engine
            if engine is not None and (engine.choice is None or engine.choice.grid_id != grid_id):
                engine = None
            return engine is not None and engine.is_running
        except Exception as exc:  # noqa: BLE001 -- only picks the message
            _log(f"could not tell if {grid_id} is preparing: {exc}", Qgis.MessageLevel.Warning)
            return False

    def _hold(self, key: str, engine: SliceEngine) -> None:
        """Record that `key` reads `engine`'s cube. An earlier engine recorded for the
        same key is let go of, unless another cut still reads it, so a cut that
        moves between engines never strands a cube (M15 final review, I2)."""
        old = self._streamed.get(key)
        self._streamed[key] = engine
        if old is None or old is engine:
            return
        if any(old is other for other in self._streamed.values()):
            return
        self._drop_cube_of(old)

    @staticmethod
    def _drop_cube_of(engine: SliceEngine) -> None:
        try:
            if engine.mode == "streaming":  # a resident engine's cube is never ours to drop
                engine.drop_cube()
        except Exception as exc:  # noqa: BLE001 -- an engine already disposed
            _log(f"could not drop a cut's cube: {exc}", Qgis.MessageLevel.Warning)

    def _release_cubes(self, only: str | None = None) -> None:
        """Drop the cube of each streaming engine that no cut reads any more.

        A streaming engine builds its cube only because a cut asked for it, so
        it is let go when a cut on another engine opens (`only` is that cut:
        no other reads), the cut is deleted, its source moves or the site
        closes. The working item moving to a line is not one of these: the
        cube and the solve stay for the way back. A resident engine's cube is
        the engine's own choice and is never touched here (cut spec §5).
        """
        keep: list[SliceEngine] = []
        if only:
            cut = self._cut(only)
            source = None if cut is None else self.source_for(cut.grid_id)
            if source is not None:
                keep.append(source.engine)  # the cut now open may share the engine
        gone: list[SliceEngine] = []
        for key, engine in list(self._streamed.items()):
            cut = self._cut(key)
            reads = cut is not None and (only is None or key == only)
            source = self.source_for(cut.grid_id) if reads and cut is not None else None
            if source is not None and source.engine is engine:
                keep.append(engine)
            else:
                del self._streamed[key]
                gone.append(engine)
        for engine in gone:
            if any(engine is other for other in keep):
                continue
            keep.append(engine)  # dropped once, not once per cut
            self._drop_cube_of(engine)

    def _drop(self, key: str) -> None:
        """Forget a cached section; a solve for it stops with it."""
        self._cache.pop(key, None)
        if self._working == key:
            self._cancel()

    @staticmethod
    def _relabel(entry: _Entry, cut: Cut, source: CutSource, shown: tuple[Any, ...]) -> bool:
        """Bring a section's labels up to date without touching its rows: a
        new palette, or a new name or grid velocity in its provenance (a velocity
        moves the depth labels, never the values: #171 §1). True when it changed."""
        if entry.shown == shown:
            return False
        doc = json.loads(entry.section.provenance_json)
        doc["cut_name"] = cut.name
        doc["cube"]["velocity"] = shown[-1]
        entry.section = dataclasses.replace(
            entry.section, source=source, provenance_json=json.dumps(doc)
        )
        entry.shown = shown
        return True

    @staticmethod
    def _sync_count(entry: _Entry) -> None:
        """Say how many depths are really solved (a cancelled or resumed solve
        leaves a count that is behind its rows)."""
        section = entry.section
        if section.standing_in and section.solved[0] != len(entry.levels):
            entry.section = dataclasses.replace(section, solved=(len(entry.levels), section.z.nz))

    def pick_provenance(self, section: CutSection, time_ns: float) -> str:
        """The provenance a pick at `time_ns` on `section` records (#171 §3).

        The section's own, except while its solve is landing: a pick on a depth
        whose row is already solved says minimum curvature, not the kriging
        that still stands in for the rest. The rows are shared with the cached
        section, so a landed row is what the pick was made on even before the
        throttled redraw shows it.
        """
        if not section.standing_in:
            return section.provenance_json
        entry = self._cache.get(section.key)
        if entry is None or entry.section.values is not section.values:
            return section.provenance_json
        z = section.z
        # The row the profile draws under the click: row k spans t0 + k*dz to
        # t0 + (k + 1)*dz, so floor, as `ViewTransform.sample_index_at` does.
        level = min(max(math.floor((time_ns - z.t0_ns) / z.dz_ns), 0), z.nz - 1)
        if level not in entry.levels:
            return section.provenance_json
        return _solved_provenance(section.provenance_json)

    def column_at(self, key: str, distance_m: float) -> int | None:
        """The index of the column nearest `distance_m` along the cut (cut spec call 14).

        Columns are fixed by the cut and the cell, so this needs no section
        and no cube; None when the cut has no source.
        """
        columns = self.columns_at(key, [distance_m])
        return None if columns is None else columns[0]

    def columns_at(self, key: str, distances_m: Sequence[float]) -> list[int] | None:
        """`column_at` for each of `distances_m`, resolving the source once."""
        cut = self._cut(key)
        if cut is None:
            return None
        source = self.source_for(cut.grid_id)
        if source is None:
            return None
        frame = source.engine.frame
        assert frame is not None  # source_for checked
        along = column_distances(cut.length_m, frame.cell / 2.0)
        return [int(np.argmin(np.abs(along - d))) for d in distances_m]

    def _cut(self, key: str) -> Cut | None:
        """The cut, or None when it is gone or the site is closed."""
        if not self.session.is_open:
            return None
        try:
            return self.session.cut_for_key(key)
        except KeyError:
            return None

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

    # ---- building -----------------------------------------------------------
    def _fingerprint(self, cut: Cut, source: CutSource) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
        """(what the rows are made from, what only labels them). Cheap: it builds nothing.

        The rows follow cut spec §4.4's list: the source (preset, transform,
        lines, cell: the engine and its cube's values), the method, max distance,
        smoothing and scope, and the cut's path on the grid. The palette, the
        cut's name and the grid's velocity are not on it, so a recolour, a rename
        or a velocity edit leaves a solved section, and a solve under way, alone:
        a velocity edit relabels the engine's cube without moving its
        `cube_generation` (Ruling Q, #171 §1).
        """
        engine = source.engine
        grid = self.session.grid(cut.grid_id)
        rows = (
            id(engine),
            engine.choice,
            engine.frame,
            engine.z,
            engine.cube_generation,
            source.settings,
            source.scope,
            tuple(tuple(v) for v in cut.vertices),
            cut.grid_id,
            (grid.origin, grid.azimuth, grid.size_x, grid.size_y, grid.crs, grid.default_spacing),
        )
        return rows, (source.palette, source.unipolar, cut.name, self._velocity(cut.grid_id))

    def _velocity(self, grid_id: str) -> dict[str, Any] | None:
        """The grid's velocity as a cube's provenance records it (`SliceEngine.provenance`),
        None when there is none to read. Last in `shown`, where `_relabel` reads it."""
        with contextlib.suppress(KeyError, RuntimeError):
            return self.session.grid_depth_velocity(grid_id).to_dict()
        return None

    def _build(self, key: str, cut: Cut, source: CutSource) -> CutSection:
        engine = source.engine
        cube = engine.cube()
        columns = section_columns(cube.frame, np.asarray(cut.vertices, dtype=float))
        fill, preview = engine.section_fills(source.finish)
        standing_in = source.settings.method == "min_curvature"
        if standing_in:
            assert preview is not None  # built with the plan
            fill = preview
        values = finish_section(cube, fill, columns, source.settings)
        method = PREVIEW_METHOD if standing_in else source.settings.method
        nz = cube.z.nz
        return CutSection(
            key=key,
            values=values,
            z=cube.z,
            columns=columns,
            method=method,
            standing_in=standing_in,
            solved=(0, nz) if standing_in else (nz, nz),
            source=source,
            provenance_json=self._provenance_json(
                cut, source, cube.provenance, cube, method, self._velocity(cut.grid_id)
            ),
        )

    @staticmethod
    def _provenance_json(
        cut: Cut,
        source: CutSource,
        cube_provenance: Any,
        cube: Any,
        method: str,
        velocity: dict[str, Any] | None,
    ) -> str:
        """What a reader needs to trust the section (cut spec call 2).

        The velocity is the grid's as it is now, the one `shown` records, never a
        cube's frozen copy: whichever of the engine and this cache hears a velocity
        edit first, the section is labelled with the new velocity (#171 §1)."""
        settings = source.settings
        cube_doc = cube_provenance.to_dict()
        cube_doc["velocity"] = velocity
        doc: dict[str, Any] = {
            "kind": "cut",
            "cut_id": cut.id,
            "cut_name": cut.name,
            "grid_id": cut.grid_id,
            "scope": SCOPE_LABELS[source.scope],
            "cube": cube_doc,
            # The clock every time on this cut is on (cut spec call 18): a pick
            # made on another clock is left out of the profile, not converted.
            "time_base": time_base_of(cube_provenance.steps),
            "resolution": {"cell": cube.frame.cell, "dz_ns": cube.z.dz_ns},
            "finish": {
                "method": method,
                "max_distance_m": settings.max_distance_m,
                "smooth_x_m": settings.smooth_x_m,
                "smooth_y_m": settings.smooth_y_m,
            },
        }
        if settings.method != method:
            doc["standing_in_for"] = settings.method
        return json.dumps(doc)

    # ---- redraws ------------------------------------------------------------
    def _on_inputs_changed(self) -> None:
        """Announce each cut whose answer may now differ, once.

        A cached section whose inputs moved is dropped. A cut waiting on a
        message (nothing cached, so the walk of the cache alone would never
        reach it) is announced when what it waited for is there: a source, or
        a held cube for a preview. The profile then asks again.

        A slot on Qt signals: it reports rather than raises.
        """
        try:
            if not self.session.is_open:
                self._cancel()
                self._solve_failed = None
                self._release_cubes()
                self._cache.clear()
                self._waiting.clear()
                self._failed.clear()
                return
            for key in list(self._cache):
                if self._cut(key) is None:
                    self._drop(key)
                    continue
                state = self._current(key)
                if state is None:
                    self._drop(key)
                    self.section_changed.emit(key)
                elif state:  # only its labels moved: redraw once, rows and solve kept
                    self.section_changed.emit(key)
            for key, reason in list(self._waiting.items()):
                cut = self._cut(key)
                if cut is None:
                    del self._waiting[key]
                    self._failed.pop(key, None)
                    continue
                source = self.source_for(cut.grid_id)
                ready = source is not None and (reason == "source" or source.engine.has_cube)
                if reason == "cube" and source is None:
                    ready = True  # the message changes to "show the grid"
                if reason == "too_big":
                    # Announced again only once the answer may differ, never on every slice
                    # tick while the cube is still too big to hold (#171 §4).
                    ready = source is None or source.engine.has_cube or not self._too_big(source)
                if reason == "failed":
                    # A failed build is announced again only when it may be tried again.
                    ready = (
                        source is None
                        or source.engine.has_cube  # built by the engine itself
                        or self._failure_for(key, source.engine) is None
                    )
                if ready:
                    del self._waiting[key]
                    self.section_changed.emit(key)
            self._release_cubes()
            # What moved may have been what the solve was for; one that was
            # re-armed above for the rebuilt section is left alone.
            if self._working is not None:
                entry = self._cache.get(self._working)
                if entry is None or entry.stamp != self._stamp:
                    self._cancel()
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            _log(f"could not refresh a cut's section: {exc}", Qgis.MessageLevel.Warning)

    def _current(self, key: str) -> bool | None:
        """None when the cached section's rows no longer hold; else whether only
        its labels moved (and are now refreshed)."""
        cut = self.session.cut_for_key(key)
        source = self.source_for(cut.grid_id)
        if source is None:
            return None
        stamp, shown = self._fingerprint(cut, source)
        entry = self._cache[key]
        if stamp != entry.stamp:
            return None
        return self._relabel(entry, cut, source, shown)

    def dispose(self) -> None:
        """Disconnect and forget. Called from `unload`; safe twice."""
        for signal, slot in self._connections:
            with contextlib.suppress(TypeError, RuntimeError):
                signal.disconnect(slot)
        self._connections = []
        self._cancel()
        self._solve_failed = None
        self._refiner.shutdown()
        self._release_cubes(only="")
        self._cache.clear()
        self._waiting.clear()
        self._failed.clear()
