"""A cut's vertical section, from the lines it crosses or from the Slices panel's cube.

A cut is drawn on a grid, and its section comes one of two ways, one `mode` for
every cut (#215; the Profile panel's *Section from* toggle):

* **"lines", the default.** The section is read from the lines the cut
  crosses (`nsgeo.slices.lines_section`): one column per crossing, the slice
  preset without its display steps (AGC, the amplitude transforms) and without
  the panel's Transform, so it keeps its sign, and a smooth gain shared by
  every line of the grid's slice source. The lines are read and held by
  `cut_lines.LinesHolding`, on the GUI thread when a cut is opened; a hover
  preview never reads them (`NO_LINES_TEXT`). Nothing is solved and no cube is
  built or held. A cut crossing no line says so (`NO_CROSSING_TEXT`) rather
  than fall back to the cube.
* **"slice".** The section is the cube read along the path
  (`nsgeo.slices.section`), as the rest of this docstring describes (cut spec
  §4.3, §4.4). The plugin never builds a cube for it: the cube, its finish
  settings, its fill weights and its palette are the Slices panel's, so a cut
  shows what the slice shows, cut another way (plan call 5).

Both modes read the same source (`source_for`): the Slices panel's engine for
the cut's grid, its preset and its time axis, so a pick keeps its time when the
mode changes.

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

The work is split across modules (#171 §5): `cut_section_data` holds `CutSource`,
`CutSection` and the cache entry, `cut_cubes` the holding of streamed cubes and failed
builds (`_CubeHolding`), and `cut_solve` the minimum-curvature solve (`_CutSolve`,
`CutLevelJob`). `CutSections` takes both mixins; this module re-exports the public names
it always offered (`__all__`). Patch a module global where it is read, in its own module.

Qt only through `qgis.PyQt`.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
from nsgeo.model import Cut
from nsgeo.processing import time_base_of
from nsgeo.slices import (
    GAIN_SMOOTH_NS,
    WINDOW_M,
    column_distances,
    finish_section,
    lines_section,
    section_columns,
)
from qgis.core import Qgis
from qgis.PyQt.QtCore import QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication

from nsgeo_qgis.cut_cubes import _CubeHolding, _Failure
from nsgeo_qgis.cut_lines import HeldLines, LinesHolding, left_out_titles, lines_key
from nsgeo_qgis.cut_section_data import CutSection, CutSource, _Entry, _solved_provenance
from nsgeo_qgis.cut_solve import (
    CUT_REDRAW_MS,
    CUT_SOLVE_REST_MS,
    CUT_THREAD_NAME_PREFIX,
    CutLevelJob,
    _CutSolve,
)
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.refine import Refiner
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.slices_engine import SliceEngine
from nsgeo_qgis.slices_plan import PREVIEW_METHOD

if TYPE_CHECKING:
    from nsgeo_qgis.ui.slices_dock import SlicesDock

__all__ = [
    "BUILD_FAILED_TEXT",
    "CUT_REDRAW_MS",
    "CUT_SOLVE_REST_MS",
    "CUT_THREAD_NAME_PREFIX",
    "LINES_FAILED_TEXT",
    "MODES",
    "MODE_LINES",
    "MODE_SLICE",
    "NO_CROSSING_TEXT",
    "NO_CUBE_TEXT",
    "NO_LINES_TEXT",
    "NO_SOURCE_TEXT",
    "PREPARING_TEXT",
    "SCOPE_LABELS",
    "TOO_BIG_TEXT",
    "CutLevelJob",
    "CutSection",
    "CutSections",
    "CutSource",
]

NO_SOURCE_TEXT = "{name} is on {grid}. Show {grid} in the Slices panel to see it."
NO_CUBE_TEXT = "Select {name} to build {grid}'s cube for it."
PREPARING_TEXT = "{grid} is being prepared again. The cut will redraw when it is ready."
BUILD_FAILED_TEXT = "{grid}'s cube could not be built for this cut: {reason}"
TOO_BIG_TEXT = (
    "{grid}'s cube is too large to hold in memory for a cut. "
    "Use a coarser cell or a shorter depth range in the Slices panel."
)

NO_LINES_TEXT = "Select {name} to read {grid}'s lines for it."
NO_CROSSING_TEXT = (
    "{name} crosses none of {grid}'s lines. "
    "Choose Slice in Section from to see what the slice shows."
)
LINES_FAILED_TEXT = "{grid}'s lines could not be read for this cut: {reason}"

SCOPE_LABELS = {"grid": "This grid", "site": "Whole site (not normalised)"}

MODE_LINES = "lines"
MODE_SLICE = "slice"
#: The ways a section is made: from the lines a cut crosses, or from the slice cube (#215).
MODES = (MODE_LINES, MODE_SLICE)


class CutSections(_CubeHolding, _CutSolve, QObject):
    """Sections for the survey's cuts, from the Slices panel's engines."""

    section_changed = pyqtSignal(str)  # a cached section's inputs moved: ask again

    def __init__(
        self,
        session: SiteSession,
        slices_dock: SlicesDock,
        parent: QObject | None = None,
        *,
        mode: str = MODE_LINES,
    ) -> None:
        super().__init__(parent)
        if mode not in MODES:
            raise ValueError(f"a cut's mode is one of {MODES}, got {mode!r}")
        self.session = session
        self.slices_dock = slices_dock
        #: How every section is made: "lines" or "slice" (`MODES`; `set_mode`).
        self.mode = mode
        #: The one grid's lines a lines cut last read (#215).
        self._lines = LinesHolding(session)
        #: Lines cuts whose lines could not be read, as (`lines_key`, `open_serial`, reason):
        #: not read again while the source holds, until the cut is opened again.
        self._lines_failed: dict[str, tuple[tuple[Any, ...], int, str]] = {}
        self._cache: dict[str, _Entry] = {}
        #: Cuts last answered with a message, and what they wait for: "source"
        #: (no engine shows their grid), "cube" (a preview with none built),
        #: "too_big" (a streaming engine over the residency budget), "failed"
        #: (a build that failed, waiting for its inputs to change), "lines" (a
        #: lines preview with none held) or "lines_failed" (lines that could not
        #: be read).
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

    # ---- the mode -----------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        """Make every section from the lines or from the cube, and tell every cut.

        Every cached section and waiting message is dropped and a solve stops.
        Lines mode reads no cube, so the streamed cubes cuts held are let go;
        slice mode reads no lines, so the lines held are let go.
        """
        if mode not in MODES:
            raise ValueError(f"a cut's mode is one of {MODES}, got {mode!r}")
        if mode == self.mode:
            return
        self.mode = mode
        self._cancel()
        self._solve_failed = None
        keys = set(self._cache) | set(self._waiting)
        self._cache.clear()
        self._waiting.clear()
        self._failed.clear()
        self._lines_failed.clear()
        if mode == MODE_LINES:
            self._release_cubes(only="")
        else:
            self._lines.drop()
        if self.session.is_open:
            keys |= {cut.key for cut in self.session.site.cuts}
        for key in sorted(keys):
            self.section_changed.emit(key)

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
        if self.mode == MODE_LINES:
            return self._lines_section(key, cut, source, read=build_cube)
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

    def _lines_section(
        self, key: str, cut: Cut, source: CutSource, *, read: bool
    ) -> CutSection | str:
        """A lines cut's section, or its message. `read` is False for a hover preview,
        which never reads lines; an open reads them under a wait cursor (#215)."""
        source = self._lines_source(source)
        engine = source.engine
        held = self._lines.held_for(engine)
        if held is None:
            if not read:
                # Only the cut on screen waits, as for a cube (#171 §5).
                for other in [k for k, why in self._waiting.items() if why == "lines"]:
                    del self._waiting[other]
                self._waiting[key] = "lines"
                return NO_LINES_TEXT.format(name=cut.name, grid=cut.grid_id)
            failed = self._lines_failure_for(key, engine)
            if failed is not None:
                self._drop(key)
                self._waiting[key] = "lines_failed"
                return LINES_FAILED_TEXT.format(name=cut.name, grid=cut.grid_id, reason=failed)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                held = self._lines.read(engine)
            except Exception as exc:  # noqa: BLE001 -- no line could be read
                reason = str(exc) or type(exc).__name__
                _log(
                    f"could not read {cut.grid_id}'s lines for a cut: {reason}",
                    Qgis.MessageLevel.Warning,
                )
                self._lines_failed[key] = (lines_key(engine), self.session.open_serial, reason)
                self._drop(key)
                self._waiting[key] = "lines_failed"
                return LINES_FAILED_TEXT.format(name=cut.name, grid=cut.grid_id, reason=reason)
            finally:
                QApplication.restoreOverrideCursor()
        self._lines_failed.pop(key, None)
        self._waiting.pop(key, None)
        stamp, shown = self._fingerprint_for(cut, source)
        entry = self._cache.get(key)
        if entry is not None and entry.stamp != stamp:
            entry = None
        if entry is None:
            entry = _Entry(stamp, shown, self._build_lines(key, cut, source, held), set())
            self._cache[key] = entry
        else:
            self._relabel(entry, cut, source, shown)
        if entry.section.crossed == 0:
            return NO_CROSSING_TEXT.format(name=cut.name, grid=cut.grid_id)
        return entry.section

    @staticmethod
    def _lines_source(source: CutSource) -> CutSource:
        """A lines section is always signed, whatever the panel's Transform."""
        return dataclasses.replace(source, unipolar=False)

    def _lines_failure_for(self, key: str, engine: SliceEngine) -> str | None:
        """Why the cut's lines could not be read, while the source and the open still hold."""
        failed = self._lines_failed.get(key)
        if failed is None:
            return None
        if failed[0] == lines_key(engine) and failed[1] == self.session.open_serial:
            return failed[2]
        del self._lines_failed[key]
        return None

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
        doc["lines" if doc.get("mode") == MODE_LINES else "cube"]["velocity"] = shown[-1]
        entry.section = dataclasses.replace(
            entry.section, source=source, provenance_json=json.dumps(doc)
        )
        entry.shown = shown
        return True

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

    # ---- building -----------------------------------------------------------
    def _fingerprint_for(
        self, cut: Cut, source: CutSource
    ) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
        """The fingerprint of the mode in use: a lines section is made from other things."""
        if self.mode != MODE_LINES:
            return self._fingerprint(cut, source)
        engine = source.engine
        grid = self.session.grid(cut.grid_id)
        rows = (
            MODE_LINES,
            lines_key(engine),
            engine.frame,  # the drawn columns' step
            source.scope,
            tuple(tuple(v) for v in cut.vertices),
            cut.grid_id,
            (grid.origin, grid.azimuth, grid.size_x, grid.size_y, grid.crs, grid.default_spacing),
        )
        # The Slices panel's palette is not a lines cut's: a recolour there leaves it alone.
        return rows, (source.unipolar, cut.name, self._velocity(cut.grid_id))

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

    def _build_lines(self, key: str, cut: Cut, source: CutSource, held: HeldLines) -> CutSection:
        engine = source.engine
        frame, z = engine.frame, engine.z
        assert frame is not None and z is not None  # source_for checked
        path = np.asarray(cut.vertices, dtype=float)
        columns = section_columns(frame, path)
        spacing = self.session.grid(cut.grid_id).default_spacing
        built = lines_section(
            path,
            columns.distance_m,
            held.tracks,
            held.trace_indices,
            held.resampled,
            held.gain,
            spacing,
        )
        doc: dict[str, Any] = {
            "kind": "cut",
            "mode": MODE_LINES,
            "cut_id": cut.id,
            "cut_name": cut.name,
            "grid_id": cut.grid_id,
            "scope": SCOPE_LABELS[source.scope],
            "lines": {
                "preset": held.preset,
                "steps": [dict(s) for s in held.kept],
                "left_out": left_out_titles(held.left_out),
                "crossed": [held.keys[i] for i in built.crossed],
                "window_m": WINDOW_M,
                "gain": {
                    "kind": "shared_rms",
                    "over": "slice source",
                    "lines": len(held.keys),
                    "smooth_ns": GAIN_SMOOTH_NS,
                },
                "velocity": self._velocity(cut.grid_id),
            },
            # The clock every time on this cut is on (cut spec call 18): time zero is never
            # left out, so it is the cube's clock and a pick keeps its time across modes.
            "time_base": time_base_of(held.kept),
            "resolution": {"cell": frame.cell, "dz_ns": z.dz_ns},
        }
        return CutSection(
            key=key,
            values=built.values,
            z=z,
            columns=columns,
            method=MODE_LINES,
            standing_in=False,
            solved=(z.nz, z.nz),
            source=source,
            provenance_json=json.dumps(doc, default=str),
            mode=MODE_LINES,
            crossed=len(built.crossed),
        )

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
            "mode": MODE_SLICE,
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
                self._lines.drop()
                self._lines_failed.clear()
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
                if reason == "lines":
                    ready = source is None or self._lines.held_for(source.engine) is not None
                if reason == "lines_failed":
                    ready = source is None or self._lines_failure_for(key, source.engine) is None
                if ready:
                    del self._waiting[key]
                    self.section_changed.emit(key)
            self._release_held_lines()
            self._release_cubes()
            # What moved may have been what the solve was for; one that was
            # re-armed above for the rebuilt section is left alone.
            if self._working is not None:
                entry = self._cache.get(self._working)
                if entry is None or entry.stamp != self._stamp:
                    self._cancel()
        except Exception as exc:  # noqa: BLE001 -- a slot on a pyqtSignal
            _log(f"could not refresh a cut's section: {exc}", Qgis.MessageLevel.Warning)

    def _release_held_lines(self) -> None:
        """Let go of the held lines once their grid's source no longer matches them."""
        held = self._lines.held
        if held is None:
            return
        source = self.source_for(held.grid_id)
        if source is None or self._lines.held_for(source.engine) is None:
            self._lines.drop()

    def _current(self, key: str) -> bool | None:
        """None when the cached section's rows no longer hold; else whether only
        its labels moved (and are now refreshed)."""
        cut = self.session.cut_for_key(key)
        source = self.source_for(cut.grid_id)
        if source is None:
            return None
        if self.mode == MODE_LINES:
            source = self._lines_source(source)
        stamp, shown = self._fingerprint_for(cut, source)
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
        self._lines.drop()
        self._lines_failed.clear()
