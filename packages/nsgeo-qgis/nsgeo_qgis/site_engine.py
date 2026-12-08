"""The site view's engine: one `SliceEngine` per grid, composed per tick.

Spec 4.2-4.8 and plan Ruling 1. `SiteEngine` owns one M11 `SliceEngine`
per included grid -- separate from the Slices dock's own *This grid*
engine -- and turns them into one normalised slice on a common north-up
lattice (`SiteSlice`). Like `SliceEngine` it owns no widgets and declares
no `pyqtSignal`: its consumer is constructor callbacks, for the same
reason `slices_engine.py` gives.

**At most one line preparation runs at a time, across every engine (trap
1).** Two at once segfaulted M11. Each `SliceEngine` already stops its own
previous task before starting another; nothing in it stops two engines
overlapping. So no engine here prepares except through `_dispatch_next`,
which starts the head of a queue only when no task may still be
executing -- `SliceEngine.has_live_task` over its own engines, the
retiring ones, and the `exclusive_with` peers (the dock's engine) -- and
otherwise looks again in `_RETRY_MS`. It never blocks. `has_live_task`,
not `is_running` (ruling T3-b): M11's `clear()`, and so `dispose()`, set
`is_running` False when their bounded confirm wait gives up with the
task still reading a line; `has_live_task` stays True until the task's
`finished` has run. Every path that could start a preparation some other
way is closed:

* a grid that moves: `SliceEngine` would re-prepare itself from its
  `grids_changed` slot (M11, Ruling M). These engines are built with
  `on_grid_moved` (R-P2), so a move clears the engine and calls
  `_on_grid_moved`, which re-queues the grid. If that `clear()`'s wait
  gave up, the old task is still live and the gate holds the grid back;
* a grid whose source changes while it prepares, and `cancel()`: the
  engine is cancelled and confirmed (`cancel_preparation`, bounded by
  about one line's processing) and stays in `_engines`, so a task that
  outlives the wait is still seen by the gate;
* a grid dropped from the source (by `set_source`, by becoming "no
  lines", or by being deleted from the session) and `clear()`:
  `_drop_engine` cancels while the engine is still tracked, and an engine
  whose task outlived the wait is parked as retiring -- still in the
  gate -- and disposed by `_reap_retired` once the task has ended.

`_preparing` names the grid the dispatcher started. An engine's
`on_prepared` counts only for that grid; a callback from a preparation
this engine cancelled (they fire from inside the cancel's own wait) is
ignored, because whoever cancelled already set the state.

**Slot order.** `__init__` connects `session.grids_changed` before any
per-grid engine exists, so `_on_grids_changed` runs BEFORE each engine's
own handler. Inside that call the engines have not reacted yet: a moved
grid's engine still holds lines binned at the old registration. So it
never reads a moved grid's engine. It drops the caches the edit made stale
and handles grids that no longer exist (those engines are disposed, not
consulted). A moved grid is driven by `_on_grid_moved`, which runs after
its engine has cleared, and the geometry is rebuilt there. The one rebuild
inside the synchronous slot is after a removal, and it is safe because
every `grids_changed` emitter (`add_grid`, `replace_grid`, `remove_grid`)
changes exactly one grid: a removal never arrives together with a move,
so the engines it reads all still hold their grids' places. A
preparation whose grid moved under it is not marked ready or failed: its
callback arrives from inside the engine's `clear()`, before
`_on_grid_moved`, and `_on_engine_prepared` recognises it by the grid's
registration no longer matching the one it was dispatched against.

**Caches**: the gathers (each grid's `Footprint` on the lattice, once per
grid per lattice, spec 4.7) and the seams (once per geometry, from each
ready grid's coverage, which does not depend on the window). Both are
dropped whenever the geometry is rebuilt: a resolution change, or a grid
becoming ready, moving or leaving. A grid edit drops only what it changes
(final review I2): a gather when that grid's registration changed, the
seams when any registration or line spacing did. A velocity edit
relabels depths and drops neither; `grids_changed` does not say which
grid changed, so `_seen` records what the caches were derived from.

**Progress** (spec 4.2): each engine reports lines done through its own
`on_progress`, bound to its grid id; `grid_progress` and `on_changed`
carry it to the grid list.

**Minimum curvature** (interpolation spec §7, plan calls 5-7) is each
grid's own engine's, as in This grid. A live tick (`slice_at(...,
preview=True)`) draws every grid whose solve is slow as its kriging
preview and names it in `SiteSlice.previewed`, with the binned slice and
solve key the tick took, so its rest (`pending_solves(..., drawn=)`)
neither re-slices nor re-hashes. The shared stretch is measured over the
SITE axis's `limit_windows`, mapped onto each grid with `window_on`
(Ruling R3): `shared_limit`, `stretch_limit` and `stretch_solves` all walk
exactly those grid windows, so the solves queued for the stretch are the
ones its final measurement reads, and none is left to solve on the GUI
thread. Every grid is finished by one `_shown`, whatever draws it.
"""

from __future__ import annotations

import contextlib
import functools
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
from nsgeo.slices import (
    CubeFrame,
    Footprint,
    Seam,
    SiteLattice,
    SliceWindow,
    ZAxis,
    compose_footprints,
    covered_pixels,
    find_seams,
    finest_fitting_cell,
    fitting_lattice,
    grid_axis,
    site_axis,
    stretching_grids,
    window_on,
)
from qgis.core import QgsCoordinateTransformContext, QgsProject
from qgis.PyQt.QtCore import QEventLoop, QObject, QTimer

from nsgeo_qgis import site_geometry
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.site_geometry import extent_in
from nsgeo_qgis.slices_engine import _REDRAW_SMOOTHING, PendingSolve, SliceEngine, solve_key
from nsgeo_qgis.slices_plan import (
    LIVE_SOLVE_BUDGET_MS,
    SITE_MAX_COVERED_PIXELS,
    SITE_MAX_PIXELS,
    Resolution,
    SiteSource,
    SliceFinish,
    SourceChoice,
    TooManyLevels,
    format_bytes,
    limit_windows,
    preview_note,
    window_levels,
)
from nsgeo_qgis.stretch_jobs import GridStretch, StretchJob, limit_of, shown_window

if TYPE_CHECKING:
    from nsgeo_qgis.fill_jobs import FillJob, FootprintJob

#: Ruling 1: how long the dispatcher waits before looking again while an
#: engine -- its own or a peer -- is still preparing.
_RETRY_MS = 50


#: How `_shown` draws one present grid: `(grid id, its window, binned
#: values, coverage)` to its finished slice, grid-local, before the factors.
_Draw = Callable[[str, SliceWindow, np.ndarray, np.ndarray], np.ndarray]

#: Each ready grid's window at a site time (None where it is absent), and the
#: binned `(values, coverage)` of each present grid (`SiteEngine._sliced`).
_Sliced = tuple[dict[str, "SliceWindow | None"], dict[str, tuple[np.ndarray, np.ndarray]]]


class _NotSolved(Exception):
    """A grid's window the stretch is measured over is not solved yet."""


@dataclass(frozen=True, eq=False)
class PreviewedGrid:
    """A grid a live tick drew as its kriging preview (plan call 5).

    The binned slice and its solve key as the tick took them, so the rest's
    solve neither re-slices nor re-hashes it; the engine and the window, so
    they are reused only for that very grid window (`pending_solves`).
    `eq=False`, as for `SiteSlice`.
    """

    engine: SliceEngine
    window: SliceWindow
    values: np.ndarray
    coverage: np.ndarray
    key: bytes


@dataclass(frozen=True, eq=False)
class SiteSlice:
    """One tick of the site view.

    `array` is `(height, width)` float32 on `lattice`, NaN for nodata.
    `windows` names every ready grid, None where the grid is absent at
    this time (spec 4.3: a blank grid that is named). `factors` is the
    `(a, b)` applied to each present grid, manual gain included.

    `previewed` names each grid a live tick drew as its kriging preview,
    and `provisional` whether there is any: the tick is then refined once
    the depth rests (plan call 5). Both are empty and False for a full
    result.

    `eq=False`, as for `Seam` (Ruling T1-a): a generated `__eq__` over an
    ndarray field raises rather than comparing.
    """

    array: np.ndarray
    lattice: SiteLattice
    windows: dict[str, SliceWindow | None]
    factors: dict[str, tuple[float, float]]
    previewed: dict[str, PreviewedGrid] = field(default_factory=dict)
    provisional: bool = False


class SiteEngine(QObject):
    """Every included grid, prepared one at a time, shown as one slice."""

    def __init__(
        self,
        session: Any,
        on_changed: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        exclusive_with: Sequence[SliceEngine] = (),
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.on_changed = on_changed
        self.on_error = on_error
        self._exclusive_with = tuple(exclusive_with)
        self._source: SiteSource | None = None
        self._engines: dict[str, SliceEngine] = {}
        #: "ready", "preparing", "queued", "no lines" or "failed: <message>".
        self._states: dict[str, str] = {}
        #: The first error reported during the current preparation, per grid.
        self._errors: dict[str, str] = {}
        #: (lines done, lines total) of the grid being prepared (spec 4.2).
        self._progress: dict[str, tuple[int, int]] = {}
        #: Engines dropped while their task outlived the cancel's bounded
        #: wait (ruling T3-b): out of the source, still in the dispatch
        #: gate, disposed by `_reap_retired` once the task has ended.
        self._retiring: list[SliceEngine] = []
        self._queue: list[str] = []
        self._preparing: str | None = None
        #: The preparing grid's registration when it was dispatched.
        self._preparing_fp: tuple[Any, ...] | None = None
        #: False after `cancel()`: passive until the next `set_source`.
        self._active = False
        self._disposed = False
        self._in_dispatch = False
        self._dispatch_again = False
        self._resolution: Resolution | None = None
        self._site_z: ZAxis | None = None
        self._lattice: SiteLattice | None = None
        self._full_lattice: SiteLattice | None = None
        self._preview_note: str | None = None
        self._geometry_problem: str | None = None
        #: The most pixels the site is drawn at; past it, a coarser preview.
        self.max_pixels: int = SITE_MAX_PIXELS
        #: The most pixels the grids' windows hold together at the drawn pitch.
        self.max_covered: int = SITE_MAX_COVERED_PIXELS
        self._gathers: dict[str, Footprint] = {}
        self._seams: tuple[Seam, ...] | None = None
        #: Each site grid's (registration, line spacing) as of the last
        #: `set_source` or `grids_changed`: what the caches derive from.
        self._seen: dict[str, tuple[tuple[Any, ...], float]] = {}
        self._redraw_ms: float | None = None
        #: `(id, ms)` of the last `sliced()` taken: a tick that hands it to
        #: `slice_at` counts its slicing in the redraw time (#236).
        self._slicing_ms: tuple[int, float] | None = None
        # One timer, restarted, rather than a `QTimer.singleShot` per busy
        # check: every callback ends by asking for the next dispatch, and
        # separate single shots would pile up while a peer prepares.
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(_RETRY_MS)
        self._retry.timeout.connect(self._dispatch_next)
        self._reaper = QTimer(self)
        self._reaper.setSingleShot(True)
        self._reaper.setInterval(_RETRY_MS)
        self._reaper.timeout.connect(self._reap_retired)
        session.site_closed.connect(self._on_site_closed)
        session.grids_changed.connect(self._on_grids_changed)

    # ---- state ------------------------------------------------------------
    @property
    def site_z(self) -> ZAxis | None:
        return self._site_z

    @property
    def lattice(self) -> SiteLattice | None:
        """The lattice drawn: the full one, or a coarser preview of it."""
        return self._lattice

    @property
    def full_lattice(self) -> SiteLattice | None:
        """The lattice at the cell, whether or not it is what is drawn."""
        return self._full_lattice

    @property
    def is_preview(self) -> bool:
        """Whether the drawn lattice is a coarser stand-in for the full one."""
        lattice, full = self._lattice, self._full_lattice
        return lattice is not None and full is not None and lattice.pixel != full.pixel

    @property
    def preview_note(self) -> str | None:
        return self._preview_note

    @property
    def geometry_problem(self) -> str | None:
        """Why the last geometry rebuild failed, or `None` after one that completed."""
        return self._geometry_problem

    @property
    def ready_grids(self) -> tuple[str, ...]:
        """The grids with prepared lines, in source order."""
        if self._source is None:
            return ()
        return tuple(
            c.grid_id for c in self._source.grids if self._states.get(c.grid_id) == "ready"
        )

    @property
    def is_running(self) -> bool:
        """Whether a grid is preparing or waiting to, or a task is still live."""
        if self._preparing is not None or (self._active and bool(self._queue)):
            return True
        return self.has_live_task

    @property
    def has_live_task(self) -> bool:
        """Whether any preparation task of this site may still be executing.

        Over every engine it owns, retiring ones included, by
        `SliceEngine.has_live_task` (ruling T3-b). For whoever must hold
        another engine back -- the dock's, in Task 5 -- until the site's
        work has really stopped.
        """
        return any(e.has_live_task for e in (*self._engines.values(), *self._retiring))

    def grid_progress(self, grid_id: str) -> tuple[int, int] | None:
        """`(lines done, lines total)` while `grid_id` prepares, else None (spec 4.2)."""
        if self._states.get(grid_id) != "preparing":
            return None
        return self._progress.get(grid_id)

    def grid_state(self, grid_id: str) -> str:
        try:
            return self._states[grid_id]
        except KeyError:
            raise KeyError(f"grid {grid_id!r} is not in the site source") from None

    def engine_for(self, grid_id: str) -> SliceEngine | None:
        """A grid's engine, for reading (provenance, z, frame). Never dispatch on it."""
        return self._engines.get(grid_id)

    # ---- source -----------------------------------------------------------
    def set_source(self, source: SiteSource) -> None:
        """Point the site at `source`, keeping what has not changed.

        A grid whose choice is unchanged keeps its prepared lines (or its
        place in the queue, or its failure: a caller re-sending the same
        source must not re-run a failing preparation forever -- a changed
        choice retries it). A changed grid is queued, a removed grid's
        engine disposed, and a grid with no line keys is `"no lines"` and
        never dispatched. Resumes after `cancel()`.
        """
        if not self.session.is_open:
            raise RuntimeError("no site is open")
        old = {c.grid_id: c for c in self._source.grids} if self._source is not None else {}
        wanted = {c.grid_id for c in source.grids}
        ready_before = self.ready_grids
        states_before = dict(self._states)
        for grid_id in [g for g in self._states if g not in wanted]:
            self._drop_grid(grid_id)
        self._source = source
        self._seen = self._grid_snapshot()
        self._active = True
        for choice in source.grids:
            grid_id = choice.grid_id
            if not choice.line_keys:
                self._drop_engine(grid_id)
                self._states[grid_id] = "no lines"
                continue
            if choice.same_source(old.get(grid_id)) and grid_id in self._engines:
                continue
            if grid_id == self._preparing:
                self._preparing = None  # its cancelled callback is not a result
                self._engines[grid_id].cancel_preparation()
            self._ensure_engine(grid_id)
            self._states[grid_id] = "queued"
        self._queue = [c.grid_id for c in source.grids if self._states.get(c.grid_id) == "queued"]
        if self.ready_grids != ready_before:
            self._rebuild_geometry_reporting()
        # Ruling T3-f: a drop, or a grid becoming "no lines", is news to the
        # grid list whether or not the grid was ready.
        if self.ready_grids != ready_before or self._states != states_before:
            self._notify_changed()
        self._dispatch_next()

    def _choice_for(self, grid_id: str) -> SourceChoice | None:
        if self._source is None:
            return None
        for choice in self._source.grids:
            if choice.grid_id == grid_id:
                return choice
        return None

    def _ensure_engine(self, grid_id: str) -> SliceEngine:
        engine = self._engines.get(grid_id)
        if engine is None:
            engine = SliceEngine(
                self.session,
                on_prepared=functools.partial(self._on_engine_prepared, grid_id),
                on_error=functools.partial(self._on_engine_error, grid_id),
                on_progress=functools.partial(self._on_engine_progress, grid_id),
                parent=self,
                on_grid_moved=functools.partial(self._on_grid_moved, grid_id),
            )
            self._engines[grid_id] = engine
        return engine

    def _drop_engine(self, grid_id: str) -> None:
        """Release a grid's engine without ever losing sight of a live task.

        Ruling T3-b. The engine is cancelled while it is still in
        `_engines`: the confirm wait spins the event loop, and a retry that
        fires inside it must still see the engine. If the bounded wait gave
        up, `dispose()` now would run M11's `clear()`, which reports the
        engine idle while its task still reads a line -- so it is parked
        as retiring instead, inside the dispatch gate, and disposed by
        `_reap_retired` once the task has ended.
        """
        if self._preparing == grid_id:
            self._preparing = None  # set first: the cancel waits, and the wait calls back
        self._progress.pop(grid_id, None)
        engine = self._engines.get(grid_id)
        if engine is None:
            return
        if engine.has_live_task:
            engine.cancel_preparation()
            if self._engines.get(grid_id) is not engine:
                return  # a call from inside that wait already released it
        del self._engines[grid_id]
        if engine.has_live_task:
            self._retire(engine)
        else:
            self._release(engine)

    @staticmethod
    def _release(engine: SliceEngine) -> None:
        """Dispose an engine and have Qt delete it, so it is not a child for ever.

        Nothing may touch the engine after this call: `deleteLater` frees it
        at the next pass of the event loop.
        """
        engine.dispose()
        with contextlib.suppress(RuntimeError):
            engine.deleteLater()

    def _retire(self, engine: SliceEngine) -> None:
        # Nothing it does now is a result.
        # Detached too, so it neither waits again on the session's signals nor
        # reports about a grid this site has already let go of.
        engine.detach()
        self._retiring.append(engine)
        self._reaper.start()

    def _reap_retired(self) -> None:
        """Dispose retiring engines whose task has ended (a timer slot)."""
        try:
            alive = []
            for engine in self._retiring:
                if engine.has_live_task:
                    alive.append(engine)
                else:
                    self._release(engine)
            self._retiring = alive
            if alive and not self._disposed:
                self._reaper.start()
        except Exception as exc:  # noqa: BLE001 -- a slot must report, never raise
            self._report(f"could not release a dropped grid's engine: {exc}")

    def _drop_grid(self, grid_id: str) -> None:
        """Forget a grid, then release its engine (final review D1).

        Off the queue and out of the states FIRST: `_drop_engine` can wait
        for the grid's task in a nested event loop, and a retry firing in
        there once the task has ended would otherwise find the grid still
        queued, nothing live, and dispatch it on the engine being released
        -- whose `_preparing` would never clear, stalling the queue.
        """
        if grid_id in self._queue:
            self._queue.remove(grid_id)
        self._states.pop(grid_id, None)
        self._errors.pop(grid_id, None)
        self._drop_engine(grid_id)

    @staticmethod
    def _fingerprint(grid: Any) -> tuple[Any, ...]:
        # The very fields `SliceEngine` decides a move by (Ruling M), so the
        # two can never disagree about whether a grid moved.
        return SliceEngine._grid_fingerprint(grid)

    def _registration(self, grid_id: str) -> tuple[Any, ...] | None:
        try:
            return self._fingerprint(self.session.grid(grid_id))
        except (KeyError, RuntimeError):
            return None

    # ---- preparation, one at a time ---------------------------------------
    def add_exclusive(self, engine: SliceEngine) -> None:
        """Hold dispatch back while `engine` has a live task (a preparation that is not
        this site's own, e.g. the ParaView export's). Pair with `remove_exclusive`."""
        if engine not in self._exclusive_with:
            self._exclusive_with = (*self._exclusive_with, engine)

    def remove_exclusive(self, engine: SliceEngine) -> None:
        """Stop holding dispatch for `engine`; a queued grid starts on the next retry tick."""
        self._exclusive_with = tuple(e for e in self._exclusive_with if e is not engine)
        if self._queue and self._active:
            self._retry.start()

    def _anything_live(self) -> bool:
        """The dispatch gate (Ruling 1, ruling T3-b): may any task still execute?

        `has_live_task`, never `is_running`: M11's `clear()` sets
        `is_running` False when its wait gives up with the task still
        reading. Over this site's engines, the retiring ones, and the
        `exclusive_with` peers.
        """
        engines = (*self._engines.values(), *self._retiring, *self._exclusive_with)
        return any(engine.has_live_task for engine in engines)

    def _dispatch_next(self) -> None:
        """Start the queue's head if nothing else is preparing (Ruling 1).

        Also a slot (the retry timer), so it reports rather than raises.
        Reentrancy-safe: an engine can finish synchronously inside its own
        `set_source` (nothing to schedule, or `addTask` refused), and that
        callback asks for the next dispatch from inside this one. It is
        recorded in `_dispatch_again` and run by the loop below, not
        recursively.
        """
        try:
            if self._disposed or not self._active:
                return
            if self._in_dispatch:
                self._dispatch_again = True
                return
            self._in_dispatch = True
            try:
                self._dispatch_again = True
                while self._dispatch_again:
                    self._dispatch_again = False
                    self._start_next()
            finally:
                self._in_dispatch = False
        except Exception as exc:  # noqa: BLE001 -- a slot must report, never raise
            self._report(f"could not start preparing the next grid: {exc}")

    def _start_next(self) -> None:
        if not self._active or self._preparing is not None or not self._queue:
            return
        if self._anything_live():
            self._retry.start()
            return
        grid_id = self._queue.pop(0)
        choice = self._choice_for(grid_id)
        engine = self._engines.get(grid_id)
        if choice is None or engine is None:
            self._dispatch_again = True
            return
        self._preparing = grid_id
        self._preparing_fp = self._registration(grid_id)
        self._states[grid_id] = "preparing"
        self._errors.pop(grid_id, None)
        self._progress[grid_id] = (0, len(choice.line_keys))
        self._notify_changed()  # spec 4.2: "preparing 0 of n" in the list
        if self._preparing != grid_id or not self._active or self._disposed:
            self._dispatch_again = True  # the callback changed the plan
            return
        # The notify is a callback into the dock, which can start a peer's task
        # or move this very grid. Neither is seen by what was read before it:
        # the registration is captured again, and the gate is run again. The
        # engine has not been given the source yet, so undoing is only this
        # site's own bookkeeping: back to the head of the queue, not preparing.
        self._preparing_fp = self._registration(grid_id)
        if self._anything_live():
            self._preparing = None
            self._preparing_fp = None
            self._progress.pop(grid_id, None)
            self._states[grid_id] = "queued"
            if grid_id not in self._queue:
                self._queue.insert(0, grid_id)
            self._notify_changed()
            self._retry.start()
            return
        try:
            engine.set_source(choice)
        except Exception as exc:  # noqa: BLE001 -- a refused preset fails this grid only
            if self._preparing == grid_id:
                self._preparing = None
            self._states[grid_id] = f"failed: {exc}"
            self._report(f"{grid_id}: {exc}")
            self._notify_changed()
            self._dispatch_again = True

    def line_zero(self, key: str) -> float | None:
        """The first non-None `line_zero` among the grid engines."""
        for engine in self._engines.values():
            zero = engine.line_zero(key)
            if zero is not None:
                return zero
        return None

    def _on_engine_prepared(self, grid_id: str) -> None:
        """A grid's engine reached a terminal edge: mark it, redraw, go on."""
        try:
            if self._disposed or grid_id != self._preparing:
                return  # cancelled, superseded or dropped: that path set the state
            engine = self._engines.get(grid_id)
            if engine is None:
                self._preparing = None
                self._dispatch_next()
                return
            if self._registration(grid_id) != self._preparing_fp:
                return  # the grid moved under it; `_on_grid_moved` re-queues it
            self._preparing = None
            self._progress.pop(grid_id, None)
            if engine.is_prepared:
                self._states[grid_id] = "ready"
            else:
                reason = self._errors.get(grid_id, "no line could be prepared")
                self._states[grid_id] = f"failed: {reason}"
            self._rebuild_geometry_reporting()
            self._notify_changed()
            self._dispatch_next()
        except Exception as exc:  # noqa: BLE001 -- called from QgsTask's finished
            self._report(f"could not finish preparing grid {grid_id!r}: {exc}")

    def _on_engine_progress(self, grid_id: str, done: int, total: int) -> None:
        """A line finished (spec 4.2's "preparing n of m"); announced through `on_changed`."""
        try:
            if self._disposed or grid_id != self._preparing:
                return
            # The dispatch recorded the choice's key count as the total; an
            # engine that skips a key (it left the grid) counts fewer jobs.
            # A skipped key counts as done, so the total never shifts.
            n_keys = max(self._progress.get(grid_id, (0, int(total)))[1], int(total))
            self._progress[grid_id] = (int(done) + n_keys - int(total), n_keys)
            self._notify_changed()
        except Exception as exc:  # noqa: BLE001 -- reached from a task's signal
            self._report(f"could not report grid {grid_id!r}'s progress: {exc}")

    def _on_engine_error(self, grid_id: str, message: str) -> None:
        with contextlib.suppress(Exception):
            if grid_id == self._preparing:
                self._errors.setdefault(grid_id, message)
            self._report(f"{grid_id}: {message}")

    def _on_grid_moved(self, grid_id: str) -> None:
        """R-P2: `grid_id`'s engine dropped lines binned at its old place.

        Called by the engine after its `clear()`, so the engine state read
        here is current. Re-queued, and dispatched only while active:
        after `cancel()` the grid waits for the next `set_source`.
        """
        try:
            if self._disposed:
                return
            if self._preparing == grid_id:
                self._preparing = None
            if grid_id not in self._engines:
                return
            self._states[grid_id] = "queued"
            if self._active and grid_id not in self._queue and self._source is not None:
                self._queue.append(grid_id)
                order = {c.grid_id: i for i, c in enumerate(self._source.grids)}
                self._queue.sort(key=lambda g: order.get(g, len(order)))
            self._rebuild_geometry_reporting()
            self._notify_changed()
            self._dispatch_next()
        except Exception as exc:  # noqa: BLE001 -- runs inside a grids_changed slot
            self._report(f"could not re-queue grid {grid_id!r} after it moved: {exc}")

    def _on_grids_changed(self) -> None:
        """`grids_changed`, delivered before the engines' own (see the module docstring).

        When a grid has left, the geometry is rebuilt right here, inside the
        emission (#75). That is deliberate and safe: the rebuild reads the
        session's grids and the frames and axes of the engines still ready
        (and pushes the site resolution to them), and one emission changes
        one grid, so none of them has moved; a grid that only moved reaches
        `_on_grid_moved` afterwards, which rebuilds again once its engine has
        cleared. A rebuild that fails is
        kept in `geometry_problem` for the next tick, never raised. It is not
        deferred with a timer: the dock reads the geometry straight after
        `remove_grid` returns, and a deferral would leave it stale for a tick.
        """
        try:
            if self._disposed or self._source is None or not self.session.is_open:
                return
            self._drop_stale_caches()
            existing = {grid.id for grid in self.session.site.grids}
            gone = [c.grid_id for c in self._source.grids if c.grid_id not in existing]
            if not gone:
                return
            for grid_id in gone:
                self._drop_grid(grid_id)
            self._source = SiteSource(
                transform=self._source.transform,
                grids=tuple(c for c in self._source.grids if c.grid_id not in gone),
            )
            self._rebuild_geometry_reporting()
            self._notify_changed()
            self._dispatch_next()
        except Exception as exc:  # noqa: BLE001 -- a slot must report, never raise
            self._report(f"could not follow the grid change: {exc}")

    def _on_site_closed(self) -> None:
        try:
            self.clear()
        except Exception as exc:  # noqa: BLE001 -- a slot must report, never raise
            self._report(f"could not release the site view: {exc}")

    # ---- geometry ---------------------------------------------------------
    def set_resolution(self, resolution: Resolution | None) -> None:
        """Store the site resolution and re-derive the geometry.

        A lattice over `max_pixels` is drawn at a coarser pixel instead
        (`is_preview`); an export has its own lattice (`lattice_at`).
        """
        self._resolution = resolution
        try:
            self._rebuild_geometry()
        finally:
            self._notify_changed()

    def _rebuild_geometry_reporting(self) -> None:
        try:
            self._rebuild_geometry()
        except Exception as exc:  # noqa: BLE001 -- reached from callbacks
            # Not a toast: the reason stands in the Warnings section
            # (`geometry_problem`, set by `_rebuild_geometry`), where the next
            # tick reads it.
            _log(f"could not rebuild the site's geometry: {exc}")

    def _rebuild_geometry(self) -> None:
        """The site axis, each ready grid's resolution on it, and the lattice.

        A failure is kept in `geometry_problem` and re-raised; a rebuild that
        completes clears it."""
        try:
            self._rebuild_geometry_now()
        except Exception as exc:
            self._geometry_problem = str(exc)
            raise
        self._geometry_problem = None

    def _rebuild_geometry_now(self) -> None:
        self._drop_caches()
        self._site_z = None
        self._lattice = None
        self._full_lattice = None
        self._preview_note = None
        res = self._resolution
        ready = self.ready_grids
        if res is None or not ready or not self.session.is_open:
            return
        site_crs = self._site_crs()
        extents = self._grid_extents(ready, res.cell)
        boxes = list(extents.values())
        full = SiteLattice.covering(boxes, res.cell, site_crs)
        lattice = full
        note: str | None = None
        if full.n_pixels > self.max_pixels or covered_pixels(boxes, res.cell) > self.max_covered:
            lattice = fitting_lattice(boxes, res.cell, site_crs, self.max_pixels, self.max_covered)
            width_m, height_m = full.width * full.pixel, full.height * full.pixel
            finest = finest_fitting_cell(
                boxes, res.cell, site_crs, self.max_pixels, self.max_covered
            )
            stretching = stretching_grids(
                extents, res.cell, site_crs, self.max_pixels, self.max_covered
            )
            note = preview_note(lattice.pixel, res.cell, width_m, height_m, finest, stretching)
        bounds = {g: self._engines[g].prepared_z_bounds() for g in ready}
        site_z = site_axis(
            [b for b in bounds.values() if b is not None], res.t0_ns, res.t1_ns, res.dz_ns
        )
        for grid_id in ready:
            b = bounds[grid_id]
            gz = grid_axis(site_z, b) if site_z is not None and b is not None else None
            if gz is None or gz.nz < 2:
                # R-P3: `Resolution` needs t1 > t0, so a one-level axis is
                # no resolution -- the grid is absent at every window.
                self._apply_resolution(grid_id, None)
            else:
                try:
                    self._apply_resolution(
                        grid_id, Resolution(res.cell, res.dz_ns, gz.t0_ns, gz.t_end_ns)
                    )
                except TooManyLevels as exc:
                    raise TooManyLevels(f"Grid {grid_id}: {exc}") from exc
        # Together, last: a raise above never leaves a preview with no lattice.
        self._site_z = site_z
        self._lattice = lattice
        self._full_lattice = full
        self._preview_note = note

    def _apply_resolution(self, grid_id: str, want: Resolution | None) -> None:
        """Give an engine its resolution, unless it is already binned at exactly it.

        Every grid becoming ready re-derives the geometry for all of them;
        re-setting an unchanged resolution would drop every plan and any
        resident cube for nothing. A changed frame or axis always goes
        through, and `set_resolution` drops the plans (trap 3).
        """
        engine = self._engines[grid_id]
        if want is None:
            if engine.frame is not None or engine.z is not None:
                engine.set_resolution(None)
            return
        frame = CubeFrame.for_grid(self.session.grid(grid_id), want.cell)
        z = ZAxis.from_range(want.t0_ns, want.t1_ns, want.dz_ns)
        if engine.frame == frame and engine.z == z:
            return
        engine.set_resolution(want)

    def lattice_at(self, cell: float, pixel: float) -> SiteLattice:
        """The lattice an export at `cell` and `pixel` writes on: the ready grids'
        frames at `cell`, in the site's CRS, anchored on multiples of `pixel`.

        At the live cell and pixel of a site that is not a preview it is the
        drawn lattice. Raises when no grid is ready."""
        ready = self.ready_grids
        if not ready:
            raise RuntimeError("no site geometry: prepare the grids first")
        extents = self._grid_extents(ready, cell)
        return SiteLattice.covering(list(extents.values()), pixel, self._site_crs())

    def _site_crs(self) -> str:
        """Spec 4.7: the site's CRS is the one its GeoPackage uses."""
        crs = self.session.site_crs()
        assert crs is not None
        return crs

    def _grid_extents(
        self, ready: Sequence[str], cell: float
    ) -> dict[str, tuple[float, float, float, float]]:
        """Each ready grid's extent in the site CRS, as its frame at `cell` spans."""
        site_crs = self._site_crs()
        context = QgsProject.instance().transformContext()
        extents = {}
        for grid_id in ready:
            frame = CubeFrame.for_grid(self.session.grid(grid_id), cell)
            extents[grid_id] = extent_in(frame, site_crs, context)
        return extents

    def _drop_caches(self) -> None:
        self._gathers = {}
        self._seams = None

    def _grid_snapshot(self) -> dict[str, tuple[tuple[Any, ...], float]]:
        """Each site grid's registration and line spacing: what the caches derive from."""
        if not self.session.is_open:
            return {}
        return {
            grid.id: (self._fingerprint(grid), float(grid.default_spacing))
            for grid in self.session.gpr_grids()
        }

    def _drop_stale_caches(self) -> None:
        """After a grid edit, drop only the caches it changed (final review I2).

        A gather depends on its grid's registration, so it goes when that
        grid's fingerprint changed (or the grid came or went). The seams
        depend on every registration and line spacing (Ruling 3's width),
        so they go when any of those changed. A velocity-only edit changes
        neither: it relabels depths, and the next tick reuses everything.
        """
        before, now = self._seen, self._grid_snapshot()
        self._seen = now
        for grid_id in set(before) | set(now):
            old, new = before.get(grid_id), now.get(grid_id)
            if old == new:
                continue
            self._seams = None
            if old is None or new is None or old[0] != new[0]:
                self._gathers.pop(grid_id, None)

    def values_key(self) -> tuple[Any, ...]:
        """What a grid edit can change in the values drawn (final review I2).

        Each ready grid's registration and line spacing -- the spacing sets
        the interpolation's reach in metres and the seam width. Never its velocity,
        which only relabels depths. For a cache of something measured over
        the drawn values, such as the dock's shared stretch.
        """
        snapshot = self._grid_snapshot()
        return tuple((grid_id, snapshot.get(grid_id)) for grid_id in self.ready_grids)

    def _gather(self, grid_id: str, lattice: SiteLattice) -> Footprint:
        """`grid_id`'s bilinear taps under each lattice pixel, kept to its own window.

        Once per grid per lattice (spec 4.7). Only the pixels inside the
        frame's extent (plus one) are looked up, and, for a frame in
        another CRS, transformed into it first. The result is a
        `Footprint`, the tight window around the pixels inside the frame
        (final review I1): every pixel outside it is outside the frame, so
        the tick composes over the window alone.
        """
        cached = self._gathers.get(grid_id)
        if cached is not None:
            return cached
        frame = self._engines[grid_id].frame
        if frame is None:
            raise RuntimeError(f"grid {grid_id!r} has no frame")
        gathered = site_geometry.gather_footprint(
            frame, lattice, QgsProject.instance().transformContext()
        )
        self._gathers[grid_id] = gathered
        return gathered

    def footprints_missing(self, lattice: SiteLattice | None = None) -> list[str]:
        """The ready grids with a frame and no gather cached on the current
        lattice, in `ready_grids` order (#193). `lattice` is the drawn one."""
        if self._lattice is None or (lattice is not None and lattice != self._lattice):
            return []
        return [
            g
            for g in self.ready_grids
            if self._engines[g].frame is not None and g not in self._gathers
        ]

    def footprint_jobs(self) -> list[FootprintJob]:
        """One job per `footprints_missing` grid, each capturing the frame, the
        lattice and a copy of the transform context here, on the GUI thread."""
        from nsgeo_qgis.fill_jobs import FootprintJob

        lattice = self._lattice
        if lattice is None:
            return []
        context = QgsCoordinateTransformContext(QgsProject.instance().transformContext())
        jobs = []
        for g in self.footprints_missing(lattice):
            frame = self._engines[g].frame
            assert frame is not None
            jobs.append(FootprintJob(self, g, frame, lattice, context))
        return jobs

    def _land_footprint(self, job: FootprintJob) -> bool:
        """Hold what `job` gathered, if the lattice, the grid and its frame are
        still what it was made for."""
        if (
            self._disposed
            or job.footprint is None
            or self._lattice != job.lattice
            or job.grid_id not in self.ready_grids
            or self._engines[job.grid_id].frame != job.frame
        ):
            return False
        self._gathers[job.grid_id] = job.footprint
        return True

    def _site_seams(self) -> tuple[Seam, ...]:
        """Seams between the ready grids, once per geometry (spec 4.6.1).

        Coverage does not depend on the window, so one level's slice gives
        it -- for every ready grid, including those absent at this tick.
        """
        if self._seams is None:
            frames: dict[str, CubeFrame] = {}
            coverages: dict[str, np.ndarray] = {}
            spacings: dict[str, float] = {}
            for grid_id in self.ready_grids:
                engine = self._engines[grid_id]
                if engine.frame is None or engine.z is None:
                    continue
                frames[grid_id] = engine.frame
                coverages[grid_id] = engine.slice_at(SliceWindow(0, 1))[1]
                spacings[grid_id] = self.session.grid(grid_id).default_spacing
            self._seams = find_seams(frames, coverages, spacings)
        return self._seams

    def _require_lattice(self) -> tuple[SiteLattice, Resolution]:
        if self._lattice is None or self._resolution is None:
            raise RuntimeError(
                "no site geometry: prepare a grid and choose a resolution that fits first"
            )
        return self._lattice, self._resolution

    # ---- slices -----------------------------------------------------------
    def _grid_window(self, grid_id: str, top_ns: float, thickness_ns: float) -> SliceWindow | None:
        """`grid_id`'s window at this site time (spec 4.3, `window_on`), or
        None where its axis misses it."""
        z = self._engines[grid_id].z
        return window_on(z, top_ns, thickness_ns) if z is not None else None

    def _sliced(self, top_ns: float, thickness_ns: float) -> _Sliced:
        """Each ready grid's window at this site time, and each present grid's
        binned slice there (spec 4.3)."""
        windows: dict[str, SliceWindow | None] = {}
        binned: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for grid_id in self.ready_grids:
            window = self._grid_window(grid_id, top_ns, thickness_ns)
            windows[grid_id] = window
            if window is not None:
                binned[grid_id] = self._engines[grid_id].slice_at(window)
        return windows, binned

    def _shown(
        self,
        top_ns: float,
        thickness_ns: float,
        method: str,
        manual: Mapping[str, float],
        coverage: bool,
        draw: _Draw,
        *,
        sliced: _Sliced | None = None,
    ) -> tuple[
        dict[str, SliceWindow | None], dict[str, np.ndarray], dict[str, tuple[float, float]]
    ]:
        """Each present grid's displayed slice, grid-local, and what was applied.

        Spec 4.6: factors are measured on binned cells (`normalise` takes
        the unfinished values) and applied to the finished slice,
        `a * draw(values) + b` (interpolation spec §4, §8): interpolation is
        linear in the data and smoothing a normalised average, so the order
        loses nothing and each grid is finished once, by its own engine at
        its own line spacing. `draw` is how: in full, as the preview, as a
        live tick decides, or from the solved-slice cache alone (`_draw_full`,
        `_draw_preview`, `_draw_live`, `_draw_solved`). Coverage mode shows
        the counts, 0 as NaN, and normalises nothing (Ruling 7).

        A live tick judges "slow" for the tick, not grid by grid (plan call
        5, final review M-2): every grid it does not preview is solved here,
        on the GUI thread, one after another, so six grids at 40 ms each
        would make a 240 ms tick though each alone is inside the budget. So
        when the grids whose slices are not solved yet would take more than
        `LIVE_SOLVE_BUDGET_MS` together, by their last solves, or one has
        none timed, each of them is drawn as its preview; otherwise all are
        solved here, as before. A grid already solved is drawn from the
        cache either way. `_draw_live` decides, from the tick's slices taken
        first (`sliced`, from `_sliced`), since it must see every grid before
        it draws the first.
        """
        self._require_lattice()
        windows, binned = self._sliced(top_ns, thickness_ns) if sliced is None else sliced
        if coverage:
            counts = {
                g: np.where(cov > 0, cov, np.nan).astype(np.float32)
                for g, (_, cov) in binned.items()
            }
            return windows, counts, dict.fromkeys(binned, (1.0, 0.0))
        seams = self._site_seams() if method == "edge" else ()

        def drawn(grid_id: str, values: np.ndarray, cov: np.ndarray) -> np.ndarray:
            window = windows[grid_id]
            assert window is not None  # binned only where present
            return draw(grid_id, window, values, cov)

        shown, factors = shown_window(binned, method, seams, manual, drawn)
        return windows, shown, factors

    def _draw_full(self, finish: SliceFinish) -> _Draw:
        """Each grid's full result: minimum curvature solved here if it is
        not cached. What an export and the final stretch draw."""

        def draw(
            grid_id: str, _window: SliceWindow, values: np.ndarray, cov: np.ndarray
        ) -> np.ndarray:
            return self._engines[grid_id].finish(values, cov, finish)

        return draw

    def _draw_preview(self, finish: SliceFinish) -> _Draw:
        """Each grid's kriging preview: the provisional stretch (plan call 7)."""

        def draw(
            grid_id: str, _window: SliceWindow, values: np.ndarray, cov: np.ndarray
        ) -> np.ndarray:
            return self._engines[grid_id].preview(values, cov, finish)

        return draw

    def _draw_live(
        self,
        finish: SliceFinish,
        binned: Mapping[str, tuple[np.ndarray, np.ndarray]],
        previewed: dict[str, PreviewedGrid],
    ) -> _Draw:
        """A live tick's draw (plan call 5), for the tick's `binned` slices:
        when the tick is slow (`_shown`), each grid with something to solve
        as its preview, recorded in `previewed`; any other grid, and every
        grid of a tick that is not slow, in full. Each grid's slice is hashed
        once, here, and the key passed on: a hash costs about 7 ms at a
        million cells, and the tick needs it two or three times."""
        if finish.method != "min_curvature":
            return self._draw_full(finish)
        keys = {grid_id: solve_key(values) for grid_id, (values, _) in binned.items()}
        costs = {
            grid_id: self._engines[grid_id].solve_cost_ms(values, cov, finish, key=keys[grid_id])
            for grid_id, (values, cov) in binned.items()
        }
        timed = [ms for ms in costs.values() if ms is not None]
        slow = len(timed) < len(costs) or sum(timed) > LIVE_SOLVE_BUDGET_MS
        # 0.0 is nothing to solve: drawn from the cache, never previewed.
        previews = {grid_id for grid_id, ms in costs.items() if slow and ms != 0.0}

        def draw(
            grid_id: str, window: SliceWindow, values: np.ndarray, cov: np.ndarray
        ) -> np.ndarray:
            engine = self._engines[grid_id]
            key = keys[grid_id]
            if grid_id in previews:
                previewed[grid_id] = PreviewedGrid(engine, window, values, cov, key)
                return engine.preview(values, cov, finish)
            return engine.finish(values, cov, finish, key=key)

        return draw

    def _draw_solved(self, finish: SliceFinish) -> _Draw:
        """`stretch_limit`'s final pass: each grid's solve from the cache,
        smoothed; `_NotSolved` at the first that is not. Solves nothing."""

        def draw(
            grid_id: str, _window: SliceWindow, values: np.ndarray, cov: np.ndarray
        ) -> np.ndarray:
            engine = self._engines[grid_id]
            key = solve_key(values)
            if not engine.is_solved(values, cov, finish, key=key):
                raise _NotSolved(grid_id)
            return engine.finish(values, cov, finish, key=key)

        return draw

    def slice_at(
        self,
        top_ns: float,
        thickness_ns: float,
        *,
        finish: SliceFinish,
        method: str,
        manual: Mapping[str, float],
        coverage: bool = False,
        preview: bool = False,
        sliced: _Sliced | None = None,
    ) -> SiteSlice:
        """One tick: every ready grid's window, normalised, filled and composed.

        `sliced` is this tick's `sliced(top_ns, thickness_ns)` when the caller took
        it already (to ask `fills_missing`): the tick then slices each grid once.

        Spec 4.3: the same time window in every grid (`window_on`); a grid
        whose range misses it is absent (`windows[g] is None`) and nodata.

        `preview=True` is a live tick's (plan call 5): when the tick's
        minimum-curvature solves are slow together (`_shown`), each grid with
        one to make is drawn as its kriging preview, normalised and composed
        as the full result is, and named in `previewed`. Without it every
        grid is the full result, solved here if need be: an export never
        writes a preview.
        """
        lattice, _ = self._require_lattice()
        # Per-geometry caches are built outside the timer: they are not a redraw.
        for grid_id in self.ready_grids:
            if self._engines[grid_id].frame is not None:
                self._gather(grid_id, lattice)
        if method == "edge" and not coverage:
            self._site_seams()
        previewed: dict[str, PreviewedGrid] = {}
        # A tick that sliced first (`sliced()`, for `fills_missing`) counts that
        # slicing as part of its redraw, as one that slices here does.
        timed, self._slicing_ms = self._slicing_ms, None
        before = (
            timed[1] if sliced is not None and timed is not None and timed[0] == id(sliced) else 0.0
        )
        started = time.perf_counter() - before / 1000.0
        sliced = sliced if sliced is not None else self._sliced(top_ns, thickness_ns)
        # A coverage tick finishes nothing, so it hashes nothing either.
        live = preview and not coverage
        draw = self._draw_live(finish, sliced[1], previewed) if live else self._draw_full(finish)
        windows, shown, factors = self._shown(
            top_ns, thickness_ns, method, manual, coverage, draw, sliced=sliced
        )
        res = self._resolution
        per_pixel = max(1, round(lattice.pixel / res.cell)) if res is not None else 1
        array = compose_footprints(
            lattice,
            [(self._gather(g, lattice), shown[g]) for g in shown],
            counts=coverage,
            cells_per_pixel=per_pixel,
        )
        self._record_redraw((time.perf_counter() - started) * 1000.0)
        return SiteSlice(
            array=array,
            lattice=lattice,
            windows=windows,
            factors=factors,
            previewed=previewed,
            provisional=bool(previewed),
        )

    def pending_solves(
        self,
        top_ns: float,
        thickness_ns: float,
        finish: SliceFinish,
        *,
        drawn: SiteSlice | None = None,
    ) -> list[PendingSolve]:
        """A background solve for each ready grid whose slice at this window
        is not solved yet, in `ready_grids` order (plan call 6); [] for any
        other method.

        `drawn` is the tick that previewed this window, when the caller has
        it: a grid it previewed is solved from the binned slice and key that
        tick took, so the rest neither re-slices nor re-hashes it (only for
        the same engine and the same grid window), and a grid it drew in full
        at the same grid window is skipped: that draw solved it or found it
        solved. Anything else is sliced afresh. The key is the values' own
        (`solve_key`), so a reused pair can never land one slice's solve
        under another's key.
        """
        if finish.method != "min_curvature":
            return []
        jobs: list[PendingSolve] = []
        for grid_id in self.ready_grids:
            window = self._grid_window(grid_id, top_ns, thickness_ns)
            if window is None:
                continue
            engine = self._engines[grid_id]
            held = drawn.previewed.get(grid_id) if drawn is not None else None
            if held is not None and held.engine is engine and held.window == window:
                job = engine.pending_solve(held.values, held.coverage, finish, key=held.key)
            elif held is None and drawn is not None and drawn.windows.get(grid_id) == window:
                continue  # drawn in full by that very tick: solved already
            else:
                job = engine.window_solve(window, finish)
            if job is not None:
                jobs.append(job)
        return jobs

    def _record_redraw(self, ms: float) -> None:
        if self._redraw_ms is None:
            self._redraw_ms = ms
        else:
            self._redraw_ms = _REDRAW_SMOOTHING * self._redraw_ms + (1.0 - _REDRAW_SMOOTHING) * ms

    def _limit_windows_ns(self, thickness_ns: float) -> list[tuple[float, float]]:
        """`(top_ns, thickness_ns)` of each window the site's shared stretch is
        measured over: `limit_windows` of the SITE axis, at most twelve with
        both ends kept (Ruling 4), each then mapped onto every grid as a tick
        maps it (Ruling R3)."""
        self._require_lattice()
        z = self._site_z
        if z is None:
            raise RuntimeError("no site time axis: no ready grid covers the z range")
        thickness_levels = window_levels(thickness_ns, thickness_ns, z.dz_ns)[0]
        return [
            (z.t0_ns + w.k0 * z.dz_ns, w.n_levels * z.dz_ns)
            for w in limit_windows(z, thickness_levels)
        ]

    def _measure(
        self, thickness_ns: float, clip: Any, method: str, manual: Mapping[str, float], draw: _Draw
    ) -> float:
        """`clip`'s limit over every present grid's slice, as `draw` draws it,
        at each window the stretch is measured over (`_limit_windows_ns`).
        Streamed: one window's slices alive at a time, as `StretchJob` measures."""

        def slices() -> Iterator[np.ndarray]:
            for top, thickness in self._limit_windows_ns(thickness_ns):
                _, shown, _ = self._shown(top, thickness, method, manual, False, draw)
                yield from shown.values()

        return limit_of(slices(), clip)

    def sliced(self, top_ns: float, thickness_ns: float) -> _Sliced:
        """Each ready grid's window at this site time and each present grid's
        binned slice: what a tick draws from, taken once and passed to
        `fills_missing`, `fill_jobs` and `slice_at` (whose redraw time counts it)."""
        self._require_lattice()
        started = time.perf_counter()
        taken = self._sliced(top_ns, thickness_ns)
        self._slicing_ms = (id(taken), (time.perf_counter() - started) * 1000.0)
        return taken

    def _coverage_for(
        self, grid_id: str, thickness_ns: float, sliced: _Sliced
    ) -> np.ndarray | None:
        """`grid_id`'s covered cells for its fill: its slice at the shown window
        when it has one, else at the first window the shared stretch measures it
        in, else at its own first level. Within a grid the covered cells are the
        same in every window (the binner rejects lines that do not span the
        axis), so any will do. None only for a grid with no axis: every grid
        `weights_cached(finish)` waits for gets its fill (#236: a grid no
        stretch window reached got none, so the final minimum-curvature
        stretch was never armed)."""
        binned = sliced[1]
        if grid_id in binned:
            return binned[grid_id][1]
        engine = self._engines[grid_id]
        if engine.z is None:
            return None
        for top, thickness in self._limit_windows_ns(thickness_ns):
            window = self._grid_window(grid_id, top, thickness)
            if window is not None:
                return engine.slice_at(window)[1]
        return engine.slice_at(SliceWindow(0, 1))[1]

    def _fill_targets(
        self,
        top_ns: float,
        thickness_ns: float,
        finish: SliceFinish,
        sliced: _Sliced | None,
        every_grid: bool,
    ) -> list[tuple[str, np.ndarray]]:
        """`(grid id, covered cells)` for each grid whose fill is not held, in
        `ready_grids` order: the grids with a window at this time, or with
        `every_grid` every ready grid with an axis (what the shared stretch and
        its rest need: a fill for each, or the job builds one itself while the
        engine still holds the old, and the rest builds it on the GUI thread)."""
        self._require_lattice()
        taken = sliced if sliced is not None else self._sliced(top_ns, thickness_ns)
        grids = (
            self.fills_wanted() if every_grid else [g for g in self.ready_grids if g in taken[1]]
        )
        targets = []
        for g in grids:
            cover = self._coverage_for(g, thickness_ns, taken)
            if cover is not None and not self._engines[g].fill_held(cover, finish):
                targets.append((g, cover))
        return targets

    def fills_missing(
        self,
        top_ns: float,
        thickness_ns: float,
        finish: SliceFinish,
        *,
        sliced: _Sliced | None = None,
        every_grid: bool = False,
    ) -> list[str]:
        """The ready grids, in `ready_grids` order, whose fill is not held (#193):
        those with a window at this time, or every one with `every_grid`. A grid
        whose axis misses the window builds nothing there, so it is only ever
        missing with `every_grid`."""
        return [g for g, _ in self._fill_targets(top_ns, thickness_ns, finish, sliced, every_grid)]

    def fills_wanted(self) -> list[str]:
        """The ready grids that have a time axis, in `ready_grids` order: the
        grids the site's fills are worked out for, whatever window is shown.
        Nothing here depends on the slider or the thickness (a grid whose axis
        ends above the window is in range again after a move), so a key built
        from it never restarts work in flight."""
        self._require_lattice()
        return [g for g in self.ready_grids if self._engines[g].z is not None]

    def fill_jobs(
        self,
        top_ns: float,
        thickness_ns: float,
        finish: SliceFinish,
        *,
        sliced: _Sliced | None = None,
        every_grid: bool = False,
    ) -> list[FillJob]:
        """One `FillJob` per missing grid, in `fills_missing` order. Making a job
        drops that engine's held fill, as `_fill_for` does, so call this only
        when the work will start."""
        return [
            self._engines[g].fill_job(cover, finish)
            for g, cover in self._fill_targets(top_ns, thickness_ns, finish, sliced, every_grid)
        ]

    def fill_keys(self, grids: Sequence[str], finish: SliceFinish) -> tuple[Any, ...]:
        """Each of `grids`' fill key for `finish`, in order."""
        return tuple(self._engines[g].fill_key(finish) for g in grids)

    def stretch_job(
        self,
        thickness_ns: float,
        clip: Any,
        *,
        finish: SliceFinish,
        method: str,
        manual: Mapping[str, float],
        fills: Mapping[str, FillJob] | None = None,
    ) -> StretchJob:
        """`stretch_limit` as a job for a worker (#193). Everything it reads is
        captured here, on the GUI thread: each grid's snapshot, its windows at
        every measured time, its finish settings, its held fill or the fill job
        in `fills` (by grid id), a copy of its solved cache and, for edge
        normalisation, the seams. `job.limit` and `job.final` equal what
        `stretch_limit` returns.

        Obligation: the caller passes a fill job in `fills` for every grid whose fill is
        not held for these settings. Otherwise the job builds that fill itself
        on the worker while the engine still holds the old one, so the memory
        peak is old plus new.
        """
        self._require_lattice()
        times = self._limit_windows_ns(thickness_ns)
        seams = self._site_seams() if method == "edge" else ()
        steps: list[dict[str, SliceWindow | None]] = []
        grids: dict[str, GridStretch] = {}
        for top, thickness in times:
            step: dict[str, SliceWindow | None] = {}
            for grid_id in self.ready_grids:
                window = self._grid_window(grid_id, top, thickness)
                step[grid_id] = window
                if window is not None and grid_id not in grids:
                    grids[grid_id] = self._engines[grid_id].stretch_parts(
                        finish, (fills or {}).get(grid_id)
                    )
            steps.append(step)
        return StretchJob(
            grids,
            steps,
            clip,
            curvature=finish.method == "min_curvature",
            site=True,
            method=method,
            manual=manual,
            seams=seams,
        )

    def shared_limit(
        self,
        thickness_ns: float,
        clip: Any,
        *,
        finish: SliceFinish,
        method: str,
        manual: Mapping[str, float],
        preview: bool = False,
    ) -> float:
        """One display limit for the site at this thickness (spec 4.5, Ruling 4).

        Measured over every present grid's finished slice AFTER
        normalisation and manual adjustment -- the values drawn -- at
        `limit_windows` of the site axis (at most twelve, both ends kept),
        never over raw levels (trap 4).

        Minimum curvature solves every grid window it measures. With
        `preview=True` it measures their kriging previews instead: the
        provisional stretch that stands in until those windows are solved;
        the final limit always comes from minimum-curvature slices
        (interpolation spec §7, plan call 7).
        """
        draw = self._draw_preview(finish) if preview else self._draw_full(finish)
        return self._measure(thickness_ns, clip, method, manual, draw)

    def stretch_limit(
        self,
        thickness_ns: float,
        clip: Any,
        *,
        finish: SliceFinish,
        method: str,
        manual: Mapping[str, float],
    ) -> tuple[float, bool]:
        """The shared limit to show now, and whether it is final (plan call 7,
        Ruling R3): `SliceEngine.stretch_limit` for the site.

        For minimum curvature, `shared_limit` itself when every grid window
        it measures is solved, else the provisional `shared_limit(...,
        preview=True)`. One pass decides and, when final, measures: each grid
        window is sliced and hashed once and its cached solve smoothed, with
        no job built and nothing solved on the GUI thread. Any other method
        is always final.
        """
        if finish.method != "min_curvature":
            value = self.shared_limit(
                thickness_ns, clip, finish=finish, method=method, manual=manual
            )
            return value, True
        try:
            return self._measure(
                thickness_ns, clip, method, manual, self._draw_solved(finish)
            ), True
        except _NotSolved:
            value = self.shared_limit(
                thickness_ns, clip, finish=finish, method=method, manual=manual, preview=True
            )
            return value, False

    def stretch_solves(self, thickness_ns: float, finish: SliceFinish) -> list[PendingSolve]:
        """A background solve for each grid window the minimum-curvature
        stretch is measured over (`shared_limit`'s, Ruling R3) that is not
        solved yet, window by window in `ready_grids` order (plan call 7).
        [] when all are, and for any other method."""
        if finish.method != "min_curvature":
            return []
        jobs: list[PendingSolve] = []
        for top, thickness in self._limit_windows_ns(thickness_ns):
            for grid_id in self.ready_grids:
                window = self._grid_window(grid_id, top, thickness)
                if window is None:
                    continue
                job = self._engines[grid_id].window_solve(window, finish)
                if job is not None:
                    jobs.append(job)
        return jobs

    def weights_cached(self, finish: SliceFinish, *, at: tuple[float, float] | None = None) -> bool:
        """Whether finishing at `finish` would build no weights: every grid
        it would finish already holds them. For the scope's wait cursor and
        `RefineFlow.before_draw`.

        `at` is a tick's `(top_ns, thickness_ns)`: only the grids with a
        window there are finished, so only they count. A grid whose axis
        ends above the depth shown never builds weights for it; counted, it
        made every tick look like a rebuild, cancelling a running refine at
        every landing. Without `at`, every ready grid with an axis counts,
        as for a pass over many windows (the shared stretch)."""
        if at is None:
            grids = [g for g in self.ready_grids if self._engines[g].z is not None]
        else:
            grids = [g for g in self.ready_grids if self._grid_window(g, *at) is not None]
        return all(self._engines[g].weights_cached(finish) for g in grids)

    @property
    def held_bytes(self) -> int:
        """What the site holds in memory, as M11's `format_status` counts it.

        The prepared lines, plus a cube only where an engine keeps one
        resident, plus the interpolation weights each engine has built, plus
        the taps of the site gathers (about 52 B a covered pixel).
        Counted from the weights themselves, not the estimate's
        `weights_bytes`: that is a worst case at the chosen cell, and the
        weights held are what the status line should name. Still held after
        leaving site scope (Ruling 1), so This grid's status line names it
        too (final review M2).
        """
        held = 0
        for engine in self._engines.values():
            if not engine.is_prepared:
                continue
            estimate = engine.estimate
            held += estimate.lines_bytes
            if engine.mode == "resident":
                held += estimate.cube_bytes
            held += engine.weights_nbytes
        held += sum(f.taps.nbytes for f in self._gathers.values())
        return held

    def status_text(self) -> str:
        """`3 grids · 62 lines held in memory, 74 MB · slices redraw in 11 ms`.

        What is HELD: `held_bytes`.
        """
        held_by = [e for e in self._engines.values() if e.is_prepared]
        n_lines = sum(e.line_count for e in held_by)
        held = self.held_bytes
        grids = "grid" if len(held_by) == 1 else "grids"
        lines = "line" if n_lines == 1 else "lines"
        speed = "—" if self._redraw_ms is None else f"{max(1, round(self._redraw_ms))} ms"
        return (
            f"{len(held_by)} {grids} · {n_lines} {lines} held in memory, "
            f"{format_bytes(held)} · slices redraw in {speed}"
        )

    # ---- lifecycle --------------------------------------------------------
    def cancel(self) -> None:
        """Stop preparing (Ruling 1: leaving site scope). Prepared grids stay.

        The grid being prepared is cancelled, and confirmed stopped, with
        `cancel_preparation`; it and the rest of the queue wait, `"queued"`,
        for the next `set_source`. Nothing is dispatched until then -- not
        even a grid that moves meanwhile.
        """
        self._stop_dispatching()
        for engine in list(self._engines.values()):
            if engine.has_live_task:
                engine.cancel_preparation()

    def _stop_dispatching(self) -> None:
        """Passive, with nothing queued; the grid being prepared goes back to waiting.

        `_preparing` is cleared BEFORE anything is cancelled: a cancel
        waits, and the cancelled task's callback arrives inside that wait.
        """
        self._active = False
        self._retry.stop()
        self._queue.clear()
        preparing, self._preparing = self._preparing, None
        if preparing is not None and preparing in self._states:
            self._states[preparing] = "queued"

    def clear(self) -> None:
        """Drop the source, every engine and the geometry (`site_closed`).

        Each engine goes the way `_drop_engine` sends it: cancelled while
        still tracked, then disposed -- or, if its task outlived the
        cancel's bounded wait, kept as retiring until the task ends, so the
        next site's first grid cannot start beside it (trap 1).
        """
        had_anything = self._source is not None or bool(self._engines)
        self._stop_dispatching()
        for grid_id in list(self._engines):
            self._drop_engine(grid_id)
        self._states.clear()
        self._errors.clear()
        self._progress.clear()
        self._source = None
        self._resolution = None
        self._site_z = None
        self._lattice = None
        self._full_lattice = None
        self._preview_note = None
        self._geometry_problem = None
        self._drop_caches()
        self._seen = {}
        self._redraw_ms = None
        self._slicing_ms = None
        if had_anything:
            self._notify_changed()

    def dispose(self) -> None:
        """Tear down. A retiring engine is disposed now too: its own
        `dispose()` cancels and waits, bounded, as M11's teardown does."""
        self._disposed = True
        self._retry.stop()
        self._reaper.stop()
        with contextlib.suppress(TypeError, RuntimeError):
            self.session.site_closed.disconnect(self._on_site_closed)
        with contextlib.suppress(TypeError, RuntimeError):
            self.session.grids_changed.disconnect(self._on_grids_changed)
        self.on_changed = None
        self.clear()
        retiring, self._retiring = self._retiring, []
        for engine in retiring:
            self._release(engine)
        self.on_error = None

    def busy_report(self) -> str:
        """Plain text on what keeps the site engine running, for a hang's message.

        Never raises: a report that fails while a test is already failing
        would hide the cause it exists to show.
        """
        try:
            moved = ""
            if self._preparing is not None and (
                self._registration(self._preparing) != self._preparing_fp
            ):
                moved = " (moved since dispatch)"
            lines = [
                f"active: {self._active} · preparing: {self._preparing!r}{moved}"
                f" · queue: {self._queue!r}",
                f"retry timer: {'on' if self._retry.isActive() else 'off'}"
                f" · reaper timer: {'on' if self._reaper.isActive() else 'off'}"
                f" · in dispatch: {self._in_dispatch}",
            ]

            def engine_line(label: str, e: SliceEngine) -> str:
                return (
                    f"{label}: running {e.is_running} · live task {e.has_live_task}"
                    f" · pending tasks {e.pending_tasks}"
                )

            for grid_id, engine in self._engines.items():
                lines.append(engine_line(f"engine {grid_id}", engine))
            for n, engine in enumerate(self._retiring, 1):
                lines.append(engine_line(f"retiring engine {n}", engine))
            for n, peer in enumerate(self._exclusive_with, 1):
                lines.append(f"exclusive peer {n}: live task {peer.has_live_task}")
            order = [c.grid_id for c in self._source.grids] if self._source else []
            order += [g for g in self._states if g not in order]
            for grid_id in order:
                text = self._states.get(grid_id, "unknown")
                if grid_id in self._progress:
                    done, total = self._progress[grid_id]
                    text += f" ({done} of {total})"
                lines.append(f"grid {grid_id}: {text}")
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001 -- the report must not raise
            return f"could not describe the site: {exc}"

    def wait_until_idle(self, timeout_ms: int = 60_000) -> bool:
        """Spin the event loop until nothing is preparing or queued. For tests."""
        if not self.is_running:
            return True
        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(10)
        deadline = QTimer()
        deadline.setSingleShot(True)

        def check() -> None:
            try:
                if not self.is_running:
                    loop.quit()
            except Exception:  # noqa: BLE001 -- a slot; stop waiting rather than raise
                loop.quit()

        poll.timeout.connect(check)
        deadline.timeout.connect(loop.quit)
        poll.start()
        deadline.start(timeout_ms)
        loop.exec()
        poll.stop()
        deadline.stop()
        return not self.is_running

    # ---- reporting --------------------------------------------------------
    def _notify_changed(self) -> None:
        callback = self.on_changed
        if callback is None:
            return
        try:
            callback()
        except Exception as exc:  # noqa: BLE001 -- reached from slots and task callbacks
            self._report(f"could not update after the site changed: {exc}")

    def _report(self, message: str) -> None:
        """Through `on_error`; a raising `on_error` has nowhere further to go."""
        callback = self.on_error
        if callback is None:
            return
        with contextlib.suppress(Exception):
            callback(message)
