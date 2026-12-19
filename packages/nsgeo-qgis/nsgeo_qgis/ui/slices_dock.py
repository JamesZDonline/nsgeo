"""The Slices dock: choosing a source, then navigating the slices it makes.

Tabified with the Processing dock rather than competing for screen space
(spec 9.2) -- a sub-ten-step stack leaves room below it. A separate widget
rather than a tab inside `processing_dock.py`, so it can be torn off to
see both at once, and because issue #21 already records that file as
overloaded.

Four groups, ordered by how often they are touched and what each costs:
Source (~0.9 s, a task), Position (0.6-4 ms), Resolution (44 ms) and
Display (free). This module builds them; it computes nothing. Every number
on screen comes from `slices_plan` or from the engine.

Signal/slot hazard, same as every other dock in this plugin (see
`plugin.py`'s module docstring): an exception raised inside a slot
connected via `connect()` never reaches whatever emitted the signal -- it
is swallowed locally and turns into `qFatal()` in the CI container. Every
slot below guards its own body and reports through `error` or
`nsgeo_qgis.log.log`.

Minimum curvature can take longer than a frame to solve (interpolation
spec §7). When the last solve did, This grid draws the slice's kriging
preview and starts a rest timer; once the depth rests, `refiner` solves
the slice in the background, then any stretch windows still unsolved, and
a result redraws only if it is still the slice on screen (plan calls 5 and
7). Only a preview of a new window, or another method's draw, cancels the
worker. The rules are `refine_flow.RefineFlow`'s, which Whole site follows
too; the two scopes share `refiner`, so switching scope cancels the list of
the scope left.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
from nsgeo.processing import TIME_BASE_RADAR, retime_ns, time_base_of
from nsgeo.render import DEFAULT_COLORMAP, PercentileClip, UnipolarClip, colormap_names
from nsgeo.slices import (
    CubeFrame,
    FinishSettings,
    SliceWindow,
    covered_cells,
    limit_over_slices,
    plan_windows,
    window_label,
    window_times_ns,
)
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_display import velocity_number
from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.refine import Refiner
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.site_engine import SiteEngine, SiteSlice
from nsgeo_qgis.slice_export import ViewSettings, recipe_from_record
from nsgeo_qgis.slices_engine import PendingSolve, SliceEngine, solve_key
from nsgeo_qgis.slices_plan import (
    DEFAULT_BUDGET_BYTES,
    DEFAULT_CELL_M,
    DEFAULT_TRANSFORM,
    FILL_CANCEL_LINK,
    FILL_THREAD_NAME_PREFIX,
    MAX_FRAME_CELLS,
    NO_TRANSFORM,
    MemoryEstimate,
    Resolution,
    SiteSource,
    SliceFinish,
    SourceChoice,
    TooManyLevels,
    clock_change_note,
    default_cell,
    depth_scroll_steps,
    estimate_memory,
    format_bytes,
    frame_cells,
    no_break_note,
    old_cube_note,
    smallest_safe_cell,
    snap_inside,
    window_levels,
)
from nsgeo_qgis.ui import site_scope
from nsgeo_qgis.ui.busy import busy_cursor
from nsgeo_qgis.ui.fill_flow import FillFlow
from nsgeo_qgis.ui.fill_picture import FillPicture
from nsgeo_qgis.ui.finish_panel import FinishPanel
from nsgeo_qgis.ui.folds import remember_folds
from nsgeo_qgis.ui.profile_dock import grid_velocity_label
from nsgeo_qgis.ui.refine_flow import RefineFlow
from nsgeo_qgis.ui.site_panel import NormalisationPanel, SiteSourcePanel
from nsgeo_qgis.ui.transform_combo import TransformCombo
from nsgeo_qgis.ui.warnings_panel import NOTE, REFUSAL, Entry, WarningsPanel


@dataclass(frozen=True)
class OwedShift:
    """A restored record's range, still on the clock it was saved on (#162)."""

    to: str  # the clock it moves onto: TIME_BASE_TIME_ZERO or TIME_BASE_RADAR
    cube_id: str
    preset: str
    marked: bool  # False: a record from before #97, with no time_base


COVERAGE_TIP = (
    "Shows how many traces fell in each cell, instead of the amplitude.\n"
    "Use it to see where your lines ran and where there is no data: blank cells had no line "
    "through them.\n"
    "In a Whole site preview each pixel shows the largest count among the cells under it, so "
    "lines look wider than they are."
)


class ElidedLabel(QLabel):
    """A one-line label of fixed height whose text never sets its width.

    A QLabel's text width is its minimum width, and a dock's minimum size is a
    hard floor on the QGIS main window. This one asks for no width (`Ignored`),
    shows what fits and elides the rest (the full text then goes in the
    tooltip), and keeps its height when empty, so it never appears, vanishes
    or wraps (walkthrough round 1, W1). The height follows the font, so a
    stylesheet font (QGIS's font-size option) is not clipped. `text()` is the
    full text. `set_hint` is the tooltip shown when nothing is elided."""

    def __init__(self, text: str = "") -> None:
        super().__init__("")
        self.full_text = ""
        self._hint = ""
        self._hint_whole = False
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._fit_height()
        self.setText(text)

    def set_hint(self, hint: str, *, whole: bool = False) -> None:
        """`whole`: the hint already contains the full text and more, so it is the
        tooltip even when the text is elided (the site note's export refusal)."""
        self._hint = hint
        self._hint_whole = whole
        self._elide()

    def setText(self, text: str | None) -> None:  # noqa: N802 -- Qt override
        self.full_text = text or ""
        self._elide()

    def clear(self) -> None:
        self.setText("")

    def text(self) -> str:
        return self.full_text

    def minimumSizeHint(self) -> QSize:  # noqa: N802 -- Qt override
        return QSize(0, self.height())

    def sizeHint(self) -> QSize:  # noqa: N802 -- Qt override
        return QSize(0, self.height())

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 -- Qt override
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 -- Qt override
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit_height()
            self._elide()

    def _fit_height(self) -> None:
        height = self.fontMetrics().height() + 2
        if self.height() != height or self.minimumHeight() != height:
            self.setFixedHeight(height)

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(
            self.full_text, Qt.TextElideMode.ElideRight, max(self.width(), 1)
        )
        super().setText(shown)
        # The full text when it is cut short; the hint only while there is a
        # state to explain, so a blank line never carries one (walkthrough round 1).
        if shown != self.full_text and not (self._hint_whole and self._hint):
            self.setToolTip(self.full_text)
        else:
            self.setToolTip(self._hint if self.full_text else "")


#: dz's minimum before any line gives a sample interval (spec 3.2).
GENERIC_DZ_MIN = 0.001

#: The note beside dz while it sits on its floor (walkthrough D1).
DZ_FLOOR_NOTE = "(sample interval)"
DZ_FLOOR_TIP = (
    "dz can't go below the radar's sample interval (in Whole site, the finest "
    "grid's). A finer dz only adds levels between the same two readings: no new "
    "information, only a deeper cube."
)


class _DzSpinBox(QDoubleSpinBox):
    """dz's box: shows `note` while dz sits on a sample-interval floor.

    Seeds and restores set dz and its minimum with signals blocked, so the
    Python setters update the note as well as `valueChanged`."""

    def __init__(self, note: QLabel) -> None:
        super().__init__()
        self._note = note
        self.valueChanged.connect(self._sync_note)

    def setValue(self, value: float) -> None:  # noqa: N802 -- Qt override
        super().setValue(value)
        self._sync_note()

    def setMinimum(self, value: float) -> None:  # noqa: N802 -- Qt override
        super().setMinimum(value)
        self._sync_note()

    def setRange(self, low: float, high: float) -> None:  # noqa: N802 -- Qt override
        super().setRange(low, high)
        self._sync_note()

    def _sync_note(self, *_args: object) -> None:
        try:
            floor = self.minimum()
            self._note.setVisible(floor > GENERIC_DZ_MIN and self.value() <= floor)
        except Exception as exc:  # noqa: BLE001 -- a Qt slot
            _log(f"could not show dz's floor: {exc}")


class _OpensWideScrollArea(QScrollArea):
    """A scroll area whose `sizeHint` adds the vertical bar's width (#50).

    The stock hint does not include the bar, so a dock opening at it shows the
    bar and then scrolls sideways by the bar's width."""

    def sizeHint(self) -> QSize:  # noqa: N802 -- Qt override
        try:
            hint = super().sizeHint()
            bar = self.verticalScrollBar().sizeHint().width()
            return QSize(hint.width() + bar, hint.height())
        except Exception as exc:  # noqa: BLE001 -- a Qt virtual
            _log(f"could not size the Slices panel: {exc}")
            return QSize(0, 0)


def _values_scale(key: tuple[Any, ...]) -> tuple[Any, ...]:
    """What in This grid's stretch key (`SlicesDock._stretch_key`) sets the
    values' scale: the thickness, the source and the finish (in metres, so a
    line-spacing edit too). Not the engine's mode, which only says how the cube
    is held (#236)."""
    n_levels, choice, _mode, finish_m = key
    return (n_levels, choice, finish_m)


class SlicesDock(QWidget):
    """Since M22 a page of the Map panel (`ui/map_dock.py`); the name is kept (plan call P1)."""

    #: Ask the plugin to open `LineChoiceDialog` (spec 9.1's one dialog).
    #: A request, not the dialog itself -- the dock owns no dialogs, the
    #: same split `SurveyDock`/`ProfileDock` already use for grid/import.
    choose_lines_requested = pyqtSignal()
    error = pyqtSignal(str)
    #: The scope changed ("grid" or "site"); emitted once per real change.
    scope_changed = pyqtSignal(str)
    #: Emitted at the end of `refresh_slice()`, whenever `current_values()`
    #: /`current_frame()`/`display_limit()` are worth reading again --
    #: `plugin.py` connects this to redraw `SliceLayer` (Task 4).
    slice_changed = pyqtSignal()
    window_changed = pyqtSignal(float, float)  # (lo_ns, hi_ns) of the averaged window
    window_cleared = pyqtSignal()
    #: Requests for `plugin.py`'s two file dialogs (Task 6, spec 9.6). This
    #: dock owns no dialogs of its own -- the same split `choose_lines_
    #: requested` already uses for `LineChoiceDialog`.
    save_cube_requested = pyqtSignal()
    export_requested = pyqtSignal()
    #: #180: open the slice layer's Symbology page (the plugin has `iface`).
    symbology_requested = pyqtSignal()
    #: #183: open the live colour ramp over the slice layer.
    ramp_requested = pyqtSignal()

    def __init__(self, session: SiteSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.engine = SliceEngine(
            session,
            on_prepared=self._on_prepared,
            on_error=self._on_engine_error,
            on_progress=self._on_progress,
        )
        #: The background minimum-curvature solves (plan call 6), shared by
        #: both scopes. `plugin.unload` shuts it down, cancelling and joining
        #: its thread, before any engine is disposed.
        self.refiner = Refiner(self)
        #: The interpolation fills built off the GUI thread (#193), on a worker
        #: of their own so a long fill never queues behind a refine list.
        #: `plugin.unload` shuts it down beside `refiner`.
        self.fill_worker = Refiner(self, thread_name_prefix=FILL_THREAD_NAME_PREFIX)
        #: This grid's side of it (plan calls 5 and 7): its rest timer, its
        #: preview, the running list's progress, and its shared stretch,
        #: `(key, limit, final)` keyed by `_stretch_key`. Built here, with the
        #: refiner, because `refresh_slice` reaches both, its `except` branch
        #: included.
        self._grid_refine = RefineFlow(self, self.refiner, self._on_rest)
        #: This grid's side of the fill worker (#193): the fill and then the
        #: shared stretch worked out in the background, the working line, and
        #: Cancel. The map keeps its last picture and stretch until they land.
        self.fill_flow = FillFlow(
            self,
            self.fill_worker,
            on_done=self._on_fill_done,
            on_stretch=self._on_stretch_landed,
            on_cancelled=self._on_fill_cancelled,
            on_tick=self.show_refine,
            on_error=self._on_fill_error,
        )
        #: The picture's fill settings, what Cancel takes back, and the latch (#193).
        self.fill_picture = FillPicture(
            self.fill_flow,
            read_record=self._fill_record,
            restore_record=self._restore_fill_record,
            read_widgets=self._fill_widgets,
            set_widgets=self._set_fill_widgets,
            apply=self._apply_resolution,
            changed=self.show_warnings,
        )
        #: The frame the picture was drawn at: `current_frame()` while a new
        #: cell is still being worked out and the engine's frame has moved on.
        self._shown_frame: CubeFrame | None = None
        #: The limit the map layer has now (the last one `display_limit` gave),
        #: kept until the stretch for the new picture lands, and the scale of
        #: the values it was measured over (`_values_scale`, #236).
        self._limit_shown: float | None = None
        self._limit_shown_scale: tuple[Any, ...] | None = None
        #: The stretch key a rescaled draw waits for, the picture kept on the
        #: map meanwhile (`_waits_for_stretch`, #236), or None.
        self._stretch_awaited: tuple[Any, ...] | None = None
        #: Set for the one draw on the slice's own limit after the stretch it
        #: waited for failed or was cancelled: it asks for no stretch.
        self._without_stretch = False
        #: The previewed slice's `(values, coverage)` and solve key, for the
        #: refine the rest timer starts.
        self._refine_slice: tuple[np.ndarray, np.ndarray] | None = None
        self._refine_key: bytes | None = None
        # ---- M12: the Whole site scope (spec 4.1-4.5) ---------------------
        #: "grid" (M11's This grid) or "site". Never persisted (plan Ruling
        #: 5): the dock always opens in This grid.
        self._scope = "grid"
        #: Built here, after `engine` and before this dock connects to the
        #: session: its `grids_changed` slot must run before `rebuild_source`
        #: (see `site_engine.py`'s slot-order note). This grid's engine is its
        #: `exclusive_with` peer (Ruling 1); R-P5 closes the other direction.
        self.site_engine = SiteEngine(
            session,
            on_changed=self._on_site_changed,
            on_error=self._on_site_error,
            exclusive_with=[self.engine],
            parent=self,
        )
        #: This grid's values while the site shows: its Resolution spins (and
        #: the grid they were captured on), palette and remembered source.
        self._grid_spins: site_scope.Spins | None = None
        self._grid_spins_for: str | None = None
        self._grid_palette = ""
        self._grid_record_at_entry: tuple[Any, Any] | None = None
        #: The top time carried back from the site, until This grid's axis places it (#70).
        #: A site opening or closing drops it (spec §2, `rebuild_source`).
        self._pending_top_ns: float | None = None
        #: R-P5: a This-grid preparation owed once the site has stopped, and
        #: This grid's `_on_prepared` arriving while the site showed.
        self._grid_prepare_pending = False
        self._grid_prepared_away = False
        #: Preparations that are not this dock's (the ParaView export's engine): held
        #: against like the site's, for the span of `foreign_preparation`.
        self._foreign: list[Any] = []
        #: Foreign engines whose span ended with a task still alive: kept registered (as the
        #: site engine keeps its `_retiring`) until `_reap_foreign` sees the task end.
        self._foreign_retiring: list[Any] = []
        self._foreign_reaper = QTimer(self)
        self._foreign_reaper.setSingleShot(True)
        self._foreign_reaper.setInterval(50)
        self._foreign_reaper.timeout.connect(self._reap_foreign)
        #: #70, #200: a grid switch, or a restore whose preparation waits for a
        #: site task, left the engine on the grid that was left; its resolution
        #: is the spins' to apply once the new grid is prepared.
        #: A site opening or closing drops it (spec §2, `rebuild_source`).
        self._resolution_owed = False
        #: The finish, in metres, at the last successful This-grid draw, a
        #: coverage draw included, so a line spacing edit that moves it (#72,
        #: interpolation spec §8) can redraw. Set by `refresh_slice`.
        self._drawn_finish: FinishSettings | None = None
        #: The survey the site scope's memory belongs to.
        self._site_seen: Any = None
        #: R-P5: retries the owed This-grid preparation every 50 ms until no
        #: site task is live. Never blocks.
        self._grid_retry = QTimer(self)
        self._grid_retry.setSingleShot(True)
        self._grid_retry.setInterval(50)
        self._grid_retry.timeout.connect(self._run_pending_grid_prepare)
        # A depth counter, not a bool -- see `rebuild_source` and the
        # module docstring of `processing_dock.py`, whose reasoning this
        # copies exactly: a slot re-entering `rebuild_source` while the
        # outer call is still on the stack would otherwise have its
        # `finally` clear the guard early, for the inner call's own frame.
        self._updating = 0
        #: #71: raised, as a depth counter for the same reason, around every
        #: seed and every restore of a remembered resolution. Those still
        #: emit `valueChanged`, which is how they reach the engine through
        #: the debounce; this is what tells `_on_resolution_edited` that the
        #: change is not the user's to remember.
        self._seeding = 0
        #: The included subset, in survey order. Always a subset of the
        #: selected grid's own lines (fix round 3, Ruling Y corrects what
        #: this used to say): `_default_included` seeds it from the grid,
        #: and `LineChoiceDialog` (Ruling U, fix round 1) now lists only
        #: that same grid's lines, so nothing can widen this to a line
        #: from elsewhere.
        self._included: tuple[str, ...] = ()
        #: The grid id `_included` was last reset for. `None` both before
        #: any grid has been looked at and whenever no grid is selected,
        #: which is also this dock's own initial state -- so the very
        #: first `rebuild_source()` call in `__init__` reads as a "grid
        #: changed" transition exactly when a grid is actually available.
        self._last_grid_id: str | None = None
        #: The grid id `dz_spin`/`z0_spin`/`z1_spin` were last successfully
        #: seeded FROM A REAL LINE for -- `None` reset on every genuine
        #: grid change; see `_seed_dz_z_defaults` for why a grid change
        #: alone is not enough to know these three are done being seeded.
        self._dz_z_seeded_for: str | None = None
        #: Whether `_included` is still the SEEDED default for
        #: `_last_grid_id`, as opposed to a subset the user chose through
        #: `LineChoiceDialog` (fix round 1, Important 1 / Ruling S).
        #: `plugin.py` constructs this dock at `initGui`, before any site
        #: exists: the first `grids_changed` after `add_grid` seeds `()`
        #: (the grid has no lines yet), which used to latch there --
        #: `_sync_included`'s "grid unchanged" branch only pruned stale
        #: keys, it never looked again at what `_default_included` would
        #: now say. A LATER `lines_changed`, with the grid still selected,
        #: must still pick up the lines that arrive after the seed -- this
        #: flag is what tells `_sync_included` it is still allowed to
        #: re-seed rather than merely prune. A non-empty choice in the line
        #: chooser (`set_included`) sets it to whether every line is ticked
        #: (#101: every line, now and later). Set again by an actual grid
        #: change and by a prune that empties the user's choice (#74); a
        #: reading of the line record (`_read_remembered_lines`, from a
        #: restore, `_sync_included` or `_follow_record_changed_in_site`)
        #: and `restore_cube` set it to whether what they read means every
        #: line, so a re-import can turn it back into a choice (#100).
        self._included_is_default = True
        #: The current slice's own values (post coverage/fill) and the
        #: `SliceWindow` they came from, as `refresh_slice()` last left
        #: them -- `None` before anything has been prepared. `display_limit()`
        #: reads both: the array for "this slice"'s own clip, `_window
        #: .n_levels` as part of the shared stretch's key (`_stretch_key`).
        self._values: np.ndarray | None = None
        self._window: SliceWindow | None = None
        #: Task 7: a palette name `restore_cube` still owes `palette_combo`
        #: once the preparation it just dispatched finishes. `_on_prepared`
        #: always calls `_refill_palette_combo()`, which resets the combo
        #: to a computed default regardless of what was selected before
        #: (by design -- see that method's own docstring) -- so a palette
        #: applied by `apply_view` before `prepare()` would otherwise be
        #: silently overwritten the moment the async preparation completes.
        #: Consumed and cleared by `_on_prepared` every time it runs
        #: (restore-triggered or not), and dropped early (spec §2,
        #: `_drop_restore_pending`) by a new site and by a source change -- by
        #: hand (`_on_source_changed`, `set_included`), from the site list
        #: (`_switch_resumed_grid`), or a grid the combo fell back to on its
        #: own (`_sync_included`) -- so neither a change made while a restore
        #: is still preparing nor the next survey can inherit its palette.
        #: Never by a refresh that keeps the source (#162 item 2).
        #: Fix round 1, Minor: ALSO cleared right after `restore_cube`'s
        #: own `prepare()` call when that call turns out to have been a
        #: no-op (`self.engine.is_running` still `False` afterwards) --
        #: `prepare()`'s own guard skips dispatching, and therefore skips
        #: `_on_prepared`, whenever the computed choice already equals
        #: `engine.choice` and the preset's steps still match (reachable
        #: by restoring a cube, changing only e.g. the cell size, then
        #: reselecting the SAME cube). Without this, a value stashed here
        #: would sit unconsumed until some LATER, unrelated preparation's
        #: `_on_prepared` fires and applies a palette that restore no
        #: longer has anything to do with. A restore whose preparation is
        #: owed (R-P5, #200) keeps it for that preparation instead, and
        #: `_run_pending_grid_prepare` clears it when that one turns out a
        #: no-op too.
        self._pending_palette: str | None = None
        #: A restored record whose range is on another clock than its preset is
        #: now (spec §4): one from before the time-zero clock whose preset sets
        #: one, or a marked one whose preset has gained or lost Time zero since.
        #: `_settle_z` moves its z range onto the preset's clock and says so
        #: (`_shift_z_to_clock`). Consumed by every `_on_prepared` (which also
        #: covers a preparation with failed lines). Dropped (spec §2,
        #: `_drop_restore_pending`) by a new site and by a source change -- by
        #: hand, from the site list, or a grid the combo fell back to on its
        #: own -- and never by a refresh that keeps the source (#162 item 2).
        self._pending_z_shift: OwedShift | None = None

        body = QWidget(self)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(4, 4, 4, 4)

        # M12 spec 4.1: the scope is stated where the eye lands first.
        scope_row = QHBoxLayout()
        self.grid_scope_button = QPushButton("This grid")
        self.site_scope_button = QPushButton("Whole site")
        self._scope_buttons = QButtonGroup(self)
        self._scope_buttons.setExclusive(True)
        for button in (self.grid_scope_button, self.site_scope_button):
            button.setCheckable(True)
            self._scope_buttons.addButton(button)
            scope_row.addWidget(button)
        self.grid_scope_button.setChecked(True)
        self.site_scope_button.setEnabled(False)
        outer.addLayout(scope_row)

        self.source_group = QGroupBox("Source")
        source_layout = QVBoxLayout(self.source_group)

        form = QFormLayout()
        # Cube sits above Grid (Task 7): it is the control that sets all
        # three of the others (and the inclusion set, and Resolution), so
        # it reads first. `refresh_cube_combo()` fills it; see that
        # method's own docstring for why it starts empty here.
        self.cube_combo = QComboBox()
        self.grid_combo = QComboBox()
        self.preset_combo = QComboBox()
        # Names come from the data: a long one is cut off, never a floor on the
        # panel's width (#121). The popup still lists the whole name.
        for combo in (self.cube_combo, self.grid_combo, self.preset_combo):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(12)
        self.transform_combo = TransformCombo()
        form.addRow("Cube", self.cube_combo)
        form.addRow("Grid", self.grid_combo)
        form.addRow("Preset", self.preset_combo)
        form.addRow("Transform", self.transform_combo)
        source_layout.addLayout(form)

        included_row = QHBoxLayout()
        self.included_label = QLabel("")
        self.included_label.setWordWrap(True)  # the over-budget suffix is long (#121)
        self.choose_button = QPushButton("Choose…")
        included_row.addWidget(self.included_label, 1)
        included_row.addWidget(self.choose_button)
        source_layout.addLayout(included_row)

        self.source_status = QLabel("")
        self.source_status.setWordWrap(True)
        source_layout.addWidget(self.source_status)

        outer.addWidget(self.source_group)
        self.site_panel = SiteSourcePanel()
        self.site_panel.setVisible(False)
        outer.addWidget(self.site_panel)

        # ---- Position: the slider IS the top of the window (spec 9.2) --
        # there is no separate "Top" field. The readout sits directly
        # beneath it with nothing between them, because the control that
        # moves the window and the statement of where it now is are read
        # together on every tick; `velocity_label` is one line further
        # down, in a smaller and dimmer face, because a velocity is
        # provenance about the source, not state this control changes.
        self.position_group = QGroupBox("Position")
        position_layout = QVBoxLayout(self.position_group)

        self.slice_slider = QSlider(Qt.Orientation.Horizontal)
        self.slice_slider.setRange(0, 0)
        position_layout.addWidget(self.slice_slider)

        # Walkthrough round 1, W1 and round 2, K2: the minimum-curvature
        # preview / refine state shares the readout's row, right-aligned in
        # the room the readout leaves, so no empty line stands under it.
        # Fixed height, kept when empty, so it never appears, vanishes or wraps
        # (a changing status line moved the scrolled panel out from under the
        # wheel); Ignored width and elided text, so a long text never raises
        # the dock's minimum width, and it is the first to give way.
        readout_row = QHBoxLayout()
        readout_row.setContentsMargins(0, 0, 0, 0)
        self.readout = QLabel("not prepared")
        readout_row.addWidget(self.readout, 0)
        self.refine_label = ElidedLabel("")
        self.refine_label.set_hint(
            "Minimum curvature is drawn as a kriging preview while the depth moves, "
            "then solved in the background once it rests."
        )
        self.refine_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        readout_row.addWidget(self.refine_label, 1)
        #: #193: while a fill is worked out, a link to take the edit back. Shown
        #: only then; the row keeps its one-line height either way.
        self.cancel_link = QLabel(f'<a href="cancel">{FILL_CANCEL_LINK}</a>')
        self.cancel_link.setTextFormat(Qt.TextFormat.RichText)
        self.cancel_link.setToolTip(
            "Stop working out this fill. With a picture on screen its settings come back; "
            "without one nothing is drawn until you change the cell or the interpolation."
        )
        # Its height is the row's, never a reason to grow it (W1).
        self.cancel_link.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Ignored)
        self.cancel_link.linkActivated.connect(self._on_cancel_link)
        self.cancel_link.hide()
        readout_row.addWidget(self.cancel_link, 0)
        position_layout.addLayout(readout_row)

        self.velocity_label = QLabel("")
        velocity_font = self.velocity_label.font()
        velocity_font.setPointSizeF(max(1.0, velocity_font.pointSizeF() * 0.85))
        self.velocity_label.setFont(velocity_font)
        self.velocity_label.setStyleSheet("color: palette(mid);")
        self.velocity_label.setWordWrap(True)  # the source label comes from the data (#121)
        position_layout.addWidget(self.velocity_label)

        # M12 spec 4.3: each grid's depth through its own velocity, in the
        # same quieter face as `velocity_label`, which it replaces in site scope.
        self.site_depths_label = QLabel("")
        self.site_depths_label.setFont(velocity_font)
        self.site_depths_label.setStyleSheet("color: palette(mid);")
        self.site_depths_label.setWordWrap(True)
        self.site_depths_label.setVisible(False)
        position_layout.addWidget(self.site_depths_label)

        thickness_form = QFormLayout()
        self.thickness_spin = QDoubleSpinBox()
        self.thickness_spin.setRange(0.01, 100_000.0)
        self.thickness_spin.setDecimals(2)
        self.thickness_spin.setSuffix(" ns")
        self.thickness_spin.setValue(5.0)
        # In ns, over a ~110 ns window: Qt's 1.0 default is a fifth of
        # the default thickness in a single click (round 2, W5/W7).
        self.thickness_spin.setSingleStep(0.25)
        self.step_spin = QDoubleSpinBox()
        self.step_spin.setRange(0.01, 100_000.0)
        self.step_spin.setDecimals(2)
        self.step_spin.setSuffix(" ns")
        # Spec 6.6's 50% overlap default: a reflector sitting on a window
        # boundary is halved in both neighbours rather than lost from one
        # of them, which a step equal to the thickness (no overlap) would
        # do at every boundary in the stack.
        self.step_spin.setValue(self.thickness_spin.value() / 2.0)
        self.step_spin.setSingleStep(0.25)
        thickness_form.addRow("Thickness", self.thickness_spin)
        thickness_form.addRow("Step", self.step_spin)
        position_layout.addLayout(thickness_form)

        outer.addWidget(self.position_group)

        # What stands in the way, in full: a refusal that outlasts its toast,
        # the clock warning, the Whole site preview note. Hidden when empty.
        self.warnings_panel = WarningsPanel()
        #: This grid's standing refusal (`_apply_resolution`), or None.
        self._grid_refusal: str | None = None
        #: Spec §8: what the restore of the cube on show said, as ⓘ notes (its
        #: clock shift, the lines it left out). They go when the Cube box
        #: leaves that cube (an edit, `_mark_cube_unsaved`; any later restore,
        #: refused or not), or the source, grid, scope or site changes
        #: (`_drop_restore_pending`, `set_scope`).
        self._grid_notes: list[str] = []
        outer.addWidget(self.warnings_panel)

        # ---- Resolution: the binning geometry, debounced (44 ms a
        # rebuild, spec 7.2 and trap 4) so a slider dragged through five
        # cell sizes in a second rebuilds once, not five times.
        self.resolution_group = QgsCollapsibleGroupBox("Resolution")
        resolution_form = QFormLayout(self.resolution_group)

        self.cell_spin = QDoubleSpinBox()
        self.cell_spin.setRange(0.01, 5.0)
        self.cell_spin.setDecimals(3)
        self.cell_spin.setSuffix(" m")
        self.cell_spin.setValue(DEFAULT_CELL_M)
        # Qt defaults `singleStep` to 1.0 whatever the range or the
        # decimals. On a control spanning 0.01-5.0 m that made ONE press
        # of the down-arrow clamp 0.5 m straight to the 0.01 m minimum --
        # and cell count goes as 1/cell**2, so on a 300 m grid that is a
        # 30000 x 30000 frame and a dead QGIS (walkthrough round 2, W7).
        # The minimum itself is raised per grid in `_seed_resolution_
        # defaults`; this is what stops the arrows being a cliff.
        self.cell_spin.setSingleStep(0.05)
        self.cell_spin.setToolTip(
            "Width of one cube cell on the ground.\n"
            "Spec 4 (Conyers): no smaller than the trace spacing -- below that "
            "there is no new information to resolve -- and no larger than half "
            "the line spacing."
        )
        resolution_form.addRow("Cell size", self.cell_spin)

        self.dz_floor_note = QLabel(DZ_FLOOR_NOTE)
        self.dz_floor_note.setToolTip(DZ_FLOOR_TIP)
        _keep = self.dz_floor_note.sizePolicy()
        _keep.setRetainSizeWhenHidden(True)  # dz keeps its width at and off the floor
        self.dz_floor_note.setSizePolicy(_keep)
        self.dz_spin = _DzSpinBox(self.dz_floor_note)
        self.dz_spin.setRange(GENERIC_DZ_MIN, 100.0)
        self.dz_spin.setDecimals(4)
        self.dz_spin.setSuffix(" ns")
        self.dz_spin.setValue(1.0)
        # Re-set from the file's own `dt_ns` in `_seed_dz_z_defaults`:
        # one sample per click is the only increment that means anything
        # on a time axis. 1.0 ns -- Qt's default -- was five samples at
        # this repo's own 0.2165 ns sampling.
        self.dz_spin.setSingleStep(0.05)
        self.dz_spin.setToolTip(
            "Vertical spacing of the cube's levels, in two-way time.\n"
            "Defaults to the file's own sample interval, and can't go below it; "
            "§7.2 measured that decimating buys nothing, so there is rarely a "
            "reason to coarsen it."
        )
        dz_row = QHBoxLayout()
        dz_row.setContentsMargins(0, 0, 0, 0)
        dz_row.addWidget(self.dz_spin, 1)
        dz_row.addWidget(self.dz_floor_note)
        resolution_form.addRow("dz", dz_row)

        self.z0_spin = QDoubleSpinBox()
        self.z0_spin.setRange(-1_000.0, 100_000.0)
        self.z0_spin.setDecimals(3)
        self.z0_spin.setSuffix(" ns")
        self.z0_spin.setValue(0.0)
        self.z0_spin.setSingleStep(0.05)
        self.z0_spin.setToolTip(
            "Top of the cube in two-way time. Clamped to what every included "
            "line actually covers once they are prepared."
        )
        resolution_form.addRow("z0", self.z0_spin)

        self.z1_spin = QDoubleSpinBox()
        self.z1_spin.setRange(-1_000.0, 100_000.0)
        # Fix round 1, Ruling AJ: 4, not 3, and deliberately NOT matching
        # `z0_spin`'s 3. A record's `t1_ns` is `z.t_end_ns = t0_ns + (nz -
        # 1) * dz_ns` (Task 6, so the record round-trips `nz` exactly
        # rather than the requested-but-possibly-fractional `t1_ns`) --
        # with `z0_ns` at 3 dp and `dz_ns` at 4 dp, that sum is a genuine
        # 4-dp quantity about half the time over plausible GSSI headers
        # (43 of 90 swept combinations). `setValue()` rounds to a spin
        # box's own `decimals()` (verified directly: `QDoubleSpinBox`
        # does not merely format the display), so at 3 dp `restore_cube`
        # was silently flooring `t1_ns` below its own level boundary,
        # which `ZAxis.from_range` then floors a whole level off -- a
        # shorter slider range and a missing deepest slice, with nothing
        # raised. `z0_spin` stays at 3: it is where the 3-dp precision in
        # `z.t0_ns` originates (every `t0_ns` this dock ever produces
        # passed through THIS spin box's own `setValue()` first, whether
        # seeded from a header or typed by hand), so restoring a record's
        # `t0_ns` into it is always lossless -- there is no fourth decimal
        # for it to lose. `z1_spin` has no such origin story: its value is
        # DERIVED (`t_end_ns`), not sourced from this widget, so it needs
        # the extra digit the arithmetic can actually produce.
        self.z1_spin.setDecimals(4)
        self.z1_spin.setSuffix(" ns")
        self.z1_spin.setValue(100.0)
        self.z1_spin.setSingleStep(0.05)
        self.z1_spin.setToolTip(
            "Bottom of the cube in two-way time. Clamped to what every included "
            "line actually covers once they are prepared."
        )
        resolution_form.addRow("z1", self.z1_spin)
        self._resolution_form = resolution_form

        outer.addWidget(self.resolution_group)
        # This grid's Interpolation group (interpolation spec §8): its own
        # panel, so it keeps its own remembered values beside the site's
        # (plan call 3). Its metres label sits beside the max distance.
        self.grid_finish = FinishPanel(metres_label=True)
        outer.addWidget(self.grid_finish)
        # The site's own, hidden until Whole site shows. No metres label: its
        # max distance is in each grid's own spacings, so the tooltip gives
        # the metres per grid instead (`site_scope.max_distance_tooltip`).
        self.site_finish = FinishPanel(metres_label=False)
        self.site_finish.setVisible(False)
        outer.addWidget(self.site_finish)
        self.normalisation_panel = NormalisationPanel()
        self.normalisation_panel.setVisible(False)
        outer.addWidget(self.normalisation_panel)

        # One debounce for all four Resolution widgets: `flush_debounce()`
        # stops the timer and applies immediately, for tests and for
        # anything that needs the current geometry right away.
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._apply_resolution)
        # The Interpolation panel's own, same interval: a finish edit only
        # redraws (the engine and its weights are untouched until then).
        self._finish_debounce = QTimer(self)
        self._finish_debounce.setSingleShot(True)
        self._finish_debounce.setInterval(120)
        self._finish_debounce.timeout.connect(self._on_finish_timeout)

        # ---- Display: how the slice is coloured and stretched, never
        # what it contains -- spec 8's comparability-by-default,
        # legibility-on-demand split.
        self.display_group = QgsCollapsibleGroupBox("Display")
        display_form = QFormLayout(self.display_group)

        # #180: the plugin's palette and stretch, or the user's own QGIS
        # symbology on the slice layer. Each scope keeps its own choice, in
        # the session (`SliceChoices.slice_colours`); `_sync_colours` shows it.
        self.colours_combo = QComboBox()
        self.colours_combo.addItems(["nsgeo colours", "my own colours"])
        self.colours_combo.setToolTip(
            "nsgeo colours: the Palette and Stretch below.\n"
            "My own colours: whatever you set in the slice layer's\n"
            "Layer Properties ▸ Symbology stays as you move through the slices."
        )
        self.symbology_button = QPushButton("Symbology…")
        self.symbology_button.setToolTip("Open the slice layer's Symbology page")
        # #183: QGIS's Select Color Ramp, kept open and live on the slice.
        self.ramp_button = QPushButton("Ramp…")
        display_form.addRow("Colours", self.colours_combo)
        # The two ways to edit your own colours, on a row of their own: beside
        # the choice they widened the panel past Processing's (#121).
        edit_row = QHBoxLayout()
        edit_row.addWidget(self.ramp_button)
        edit_row.addWidget(self.symbology_button)
        edit_row.addStretch(1)
        display_form.addRow("", edit_row)

        self.stretch_combo = QComboBox()
        self.stretch_combo.addItems(["shared across the cube", "this slice"])
        # Each slice on its own until the user (or a saved cube's view) picks
        # the shared stretch (#236). Whole site reads this combo too, by index.
        self.stretch_combo.setCurrentIndex(1)
        display_form.addRow("Stretch", self.stretch_combo)

        self.palette_combo = QComboBox()
        display_form.addRow("Palette", self.palette_combo)

        self.coverage_check = QCheckBox("Show coverage")
        self.coverage_check.setToolTip(COVERAGE_TIP)
        display_form.addRow(self.coverage_check)

        # Ruling AN (M11 final review): the settings override spec 9.2
        # itself describes ("keep the whole volume in memory for faster
        # dragging") lives here, in the Display group, rather than in
        # settings -- this plugin has none, and building one was ruled
        # beyond this milestone's scope. Wired to `SliceEngine.
        # set_always_resident`, which existed but had no caller anywhere
        # but tests. `_update_resident_check_label` fills in the real
        # text (spec 9.2's own wording, with the cost it names) once an
        # engine estimate exists; the placeholder here is never shown.
        self.resident_check = QCheckBox("Keep the volume in memory")
        display_form.addRow(self.resident_check)

        # One line, elided with the full text in the tooltip: a QLabel's minimum
        # width is its text width (round 1's 556 px window), and a wrapped one
        # changes height with its text as the stretch moves, which shifts the
        # panel under the wheel (#121). The coverage legend is the longest string.
        self.legend_label = ElidedLabel("")
        display_form.addRow("Legend", self.legend_label)

        outer.addWidget(self.display_group)
        # Folding, wired once all four panels exist (#157 item 6).
        remember_folds("resolution", [self.resolution_group])
        remember_folds("interpolation", [self.grid_finish, self.site_finish])
        remember_folds("normalisation", [self.normalisation_panel.group])
        remember_folds("display", [self.display_group])

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

        # Spec 9.2: the status line sits ABOVE the export buttons, so a
        # person reading "stale · the grid changed" sees why before
        # reaching for either button below it. Both start disabled --
        # `_refresh_source_status` is the one place that state is kept
        # current, alongside everything else that line already reports.
        button_row = QHBoxLayout()
        self.save_button = QPushButton("Save cube…")
        self.export_button = QPushButton("Export GeoTIFF…")
        self.save_button.setEnabled(False)
        self.export_button.setEnabled(False)
        button_row.addWidget(self.save_button)
        button_row.addWidget(self.export_button)
        outer.addLayout(button_row)

        outer.addStretch(1)
        # Inside a scroll area, not set as the dock's widget directly.
        # Four group boxes stacked give `body` a ~1019 px MINIMUM height
        # (measured), and a dock widget's minimum is a hard floor on the
        # main window: QGIS could not shrink its right dock area below it,
        # so opening this dock resized the whole QGIS window -- reported
        # from the M11 walkthrough as "it messes up the width/height of
        # the window". A scroll area's own minimum is small, so the dock
        # can be any size the user wants and scrolls to the rest.
        scroll = _OpensWideScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        holder = QVBoxLayout(self)
        holder.setContentsMargins(0, 0, 0, 0)
        holder.addWidget(scroll)
        # The Resolution boxes keep Qt's wheel (walkthrough W1: the author
        # tried the click-first rule and chose folding the section instead).

        # A palette is always offered, even before any source is chosen
        # (bipolar, `engine.output_unipolar`'s own default) -- `_on_prepared`
        # refills it with the real answer once a source actually exists.
        self._refill_palette_combo()
        self._update_resident_check_label()
        self._sync_colours()

        # `transform_combo` filled itself when it was built, before the
        # connects just below: its options are the registry, not the site,
        # and do not change while this dock is alive. Filling an empty combo
        # auto-selects its first item and announces it (fix round 1, M2);
        # the earlier order fired `_on_source_changed('none')` with
        # `_updating == 0` right here in `__init__`, harmless only by luck
        # (grid_combo was still empty, so `source_choice()` was `None`).
        # `grid_combo`/`preset_combo` are rebuilt from the session instead,
        # in `rebuild_source` below.
        # #81: start on Square. Set here, above the connect block, for the
        # same reason: nothing is listening yet. Not offered, it stays on None.
        self.transform_combo.set_value(DEFAULT_TRANSFORM)

        # `clicked` carries a `bool checked` that a direct
        # `.connect(self.choose_lines_requested.emit)` would pass straight
        # through as the signal's `str`-less argument -- `emit()` takes no
        # positional argument here, so that would actually raise. The
        # lambda drops it, the same reason `processing_dock.py`'s
        # `apply_button` uses one.
        self.choose_button.clicked.connect(lambda: self.choose_lines_requested.emit())
        self.save_button.clicked.connect(lambda: self.save_cube_requested.emit())
        self.export_button.clicked.connect(lambda: self.export_requested.emit())
        self.cube_combo.currentTextChanged.connect(self._on_cube_changed)
        self.grid_combo.currentTextChanged.connect(self._on_source_changed)
        self.preset_combo.currentTextChanged.connect(self._on_source_changed)
        self.transform_combo.value_changed.connect(self._on_source_changed)
        session.site_opened.connect(self.rebuild_source)
        session.site_closed.connect(self.rebuild_source)
        session.grids_changed.connect(self.rebuild_source)
        session.lines_changed.connect(self.rebuild_source)
        # The engine re-prepares a trimmed line itself (it follows `trims_changed` too, and
        # connected first): the status line and the buttons say so.
        session.trims_changed.connect(self._on_trims_changed)
        session.presets_changed.connect(self.rebuild_source)
        session.slice_sources_changed.connect(self._follow_remembered_preset)

        # Position is cheap (0.6-4 ms, the module docstring's own figure):
        # every tick redraws directly, with no debounce.
        self.slice_slider.valueChanged.connect(lambda _value: self.refresh_slice())
        self.thickness_spin.valueChanged.connect(lambda _value: self.refresh_slice())
        self.step_spin.valueChanged.connect(lambda _value: self.refresh_slice())

        # Resolution is not: every one of these four widgets only starts
        # the shared debounce (see its own construction above for why).
        for _spin in (
            self.cell_spin,
            self.dz_spin,
            self.z0_spin,
            self.z1_spin,
        ):
            _spin.valueChanged.connect(lambda _value: self._debounce.start())

        # Task 7: `cube_combo` falls back to "(unsaved)" the moment one of
        # the four fields that decide what the cube IS (spec 5.4's split,
        # `cube_record`'s own docstring) moves -- `cell`/`dz_ns`/`t0_ns`/
        # `t1_ns`, i.e. the `Resolution` dataclass's own fields. Deliberately
        # NOT the Interpolation panel: the finish is a `ViewSettings` field (it
        # changes no pixel in the array, only how it is displayed -- see
        # `Resolution`'s own docstring), so moving it alone leaves the
        # combo's claim about the array still true.
        for _spin in (self.cell_spin, self.dz_spin, self.z0_spin, self.z1_spin):
            _spin.valueChanged.connect(lambda _value: self._mark_cube_unsaved())

        # #71: each of the four, edited by hand, is remembered for the grid
        # it was edited on, field by field (`_on_resolution_edited`); the
        # Interpolation panel's four are too (`_on_finish_edited`).
        for _spin, _field in (
            (self.cell_spin, "cell"),
            (self.dz_spin, "dz_ns"),
            (self.z0_spin, "t0_ns"),
            (self.z1_spin, "t1_ns"),
        ):
            _spin.valueChanged.connect(partial(self._on_resolution_edited, _field))
        self.grid_finish.edited.connect(self._on_finish_edited)

        # Display changes no value `refresh_slice()` fetches from the
        # engine, but each still changes what the map ought to show --
        # a new palette, a different stretch, coverage instead of
        # amplitude -- so each still funnels through the one path that
        # recomputes `_values` and re-emits `slice_changed`.
        self.stretch_combo.currentTextChanged.connect(lambda _text: self.refresh_slice())
        self.palette_combo.currentTextChanged.connect(lambda _text: self.refresh_slice())
        self.colours_combo.currentIndexChanged.connect(self._on_colours_changed)
        self.symbology_button.clicked.connect(lambda: self.symbology_requested.emit())
        self.ramp_button.clicked.connect(lambda: self.ramp_requested.emit())
        session.site_opened.connect(self._sync_colours)
        session.site_closed.connect(self._sync_colours)
        self.coverage_check.toggled.connect(lambda _checked: self._sync_colours())
        self.coverage_check.toggled.connect(lambda _checked: self.refresh_slice())
        # Not wired straight to refresh_slice(): the residency override
        # changes no pixel (spec 11's own property -- streaming and
        # resident agree exactly), only how fast the NEXT slice redraws,
        # so `_on_resident_toggled` reaches the engine directly.
        self.resident_check.toggled.connect(self._on_resident_toggled)

        # M12: the scope switch; `SiteScope` wires the two site groups.
        self.grid_scope_button.clicked.connect(lambda: self._on_scope_clicked("grid"))
        self.site_scope_button.clicked.connect(lambda: self._on_scope_clicked("site"))
        self.site_panel.choose_lines_requested.connect(
            lambda _grid: self.choose_lines_requested.emit()
        )
        self._site = site_scope.SiteScope(self)

        self.rebuild_source()

    # ---- source group -------------------------------------------------
    def rebuild_source(self) -> None:
        """Refill `grid_combo`/`preset_combo` from the session, then bring
        the status line and (fix round 1, Important 2) the engine itself
        up to date with whatever that refill left selected.

        Guarded by `self._updating`: refilling a `QComboBox` emits
        `currentTextChanged` even when the text ends up unchanged (Qt
        fires it once, unconditionally, the moment a combo goes from
        empty to holding its first item), and without this guard
        `_on_source_changed` would treat that as a real choice and
        re-prepare -- on this dock's own construction, and again on
        every `grids_changed`/`lines_changed`/`presets_changed`, none of
        which is a choice the user made.

        That guard has a cost this method has to pay itself: with one
        grid, one preset and transform `none` already selected, no combo
        can ever change again, so `_on_source_changed` -- the only other
        caller of `prepare()` before a `Choose...` is even possible -- can
        never fire either. Without the check below, nothing in this dock
        can ever reach `prepared` (fix round 1, Important 2). Gating it on
        `not self.engine.is_prepared and not self.engine.is_running` makes
        it a FIRST computation, never a recomputation: once a source has
        been prepared (or is being prepared), every later call here -- on
        an unrelated `presets_changed`/`lines_changed`, say -- leaves it
        alone, exactly like `_updating` already leaves the combos alone.
        This is deliberately not a `Prepare` button; see `_on_source_changed`
        for why one was rejected.
        """
        try:
            # Spec §2: what a restore owes belongs to the site it was made in.
            # A new site (opened or closed) is checked once, here, and its
            # values dropped before anything below can use one. A refresh on
            # the same site keeps them: the source is as it was (#162 item 2).
            new_site = self.session.site is not self._site_seen
            if new_site:
                self._drop_restore_pending()
                # #193: another survey owns no fill work, latch or picture.
                self.fill_flow.stop()
                self.fill_picture.unlatch()
                self.fill_picture.forget()
                self._limit_shown = None
            self._updating += 1
            try:
                site = self.session.site
                grid_ids = [g.id for g in self.session.gpr_grids()] if site is not None else []
                preset_names = sorted(site.presets) if site is not None else []
                self._refill(self.grid_combo, grid_ids)
                self._refill(self.preset_combo, preset_names)
            finally:
                self._updating -= 1
            self.refresh_cube_combo()
            self._sync_included()
            self._update_included_label()
            self.grid_finish.set_spacing(self._grid_spacing())
            self._refresh_source_status()
            # Cheap cluster (final review): the established pattern
            # (`processing_dock.py`'s own `has_line` loop) -- there is
            # nothing to choose lines FROM without a site open.
            self.choose_button.setEnabled(self.session.is_open)
            self.site_scope_button.setEnabled(self.session.is_open)
            if (
                self.source_choice() is not None
                and not self.engine.is_prepared
                and not self.engine.is_running
            ):
                self.prepare()
            elif (
                self._scope == "grid"
                and self.engine.choice is not None
                and self.engine.choice.grid_id == self.grid_combo.currentText()
                and any(
                    self.engine.had_line(k)
                    for k in self._included
                    if k not in self.engine.choice.line_keys
                )
            ):
                # A line moved onto a grid whose source takes it -- every line,
                # or a line record that names it (#100) -- is in the inclusion
                # set but not in what the source was built from, and an edit
                # is no `Prepare` button to wait for. One that
                # was imported was never in the engine's snapshot, so it
                # keeps today's "stale" status (line editing spec §4.5).
                self.prepare()
            elif (
                self._scope == "grid"
                and not self._resolution_owed
                and self.engine.is_prepared
                and self.engine.choice is not None
                and self.engine.choice.grid_id == self.grid_combo.currentText()
                and self._finish_moved()
            ):
                # #72: a spacing edit moved the max distance in metres without
                # touching the box; redraw so the map and an export agree
                # (interpolation spec §8). Direct, like the sliders: no
                # resolution change to debounce.
                self.refresh_slice()
            elif (
                self._scope == "grid"
                and self.engine.is_prepared
                and self.engine.choice is not None
                and self.engine.choice.grid_id == self.grid_combo.currentText()
                and self._values is not None
                and (window := self.current_window()) is not None
            ):
                # A grid Apply (or a line edit) can change the velocity the
                # label and the readout's metres state, never the slice
                # itself: relabel depths only, as Whole site's
                # `on_session_changed` does. Export reads the live velocity
                # through `_resolved_velocity`, so a stale label here would
                # name a different one.
                # A hand-edited survey's spacing <= 0 (`SliceFinish.in_metres`,
                # via the legend's limit) raises ValueError after the readout
                # and the velocity label are already written, as
                # `_finish_moved` reads it. Any ValueError is logged, never
                # swallowed: a header dielectric <= 0 raises one too.
                try:
                    self._update_readout(window)
                except ValueError as exc:
                    _log(f"could not relabel the slice after a velocity change: {exc}")
            # M12: the site scope follows the same five signals, and a
            # different survey forgets what the last one's site view held.
            if self._scope == "site":
                if self.session.is_open:
                    self._site.on_session_changed()
                else:
                    self.set_scope("grid")  # the survey closed under the site
            if new_site:
                self._site_seen = self.session.site
                self._site.forget()
                # #102: the switch back to This grid just above, when the survey
                # closed under the site, carried the site's time over and can
                # owe a resolution. Both were the closed survey's, and so is
                # the slider's index: with no axis to carry a time from,
                # `_apply_resolution` keeps it (its range only clamps it), so
                # the next survey would open at the old one's slice. Blocked,
                # as every other placement of the slider is.
                self._pending_top_ns = None
                self._resolution_owed = False
                self.slice_slider.blockSignals(True)
                try:
                    self.slice_slider.setValue(0)
                finally:
                    self.slice_slider.blockSignals(False)
        except Exception as exc:  # noqa: BLE001 -- a slot on five session signals
            _log(f"could not rebuild the slice source controls: {exc}")

    @staticmethod
    def _refill(combo: QComboBox, items: list[str]) -> None:
        """Replace `combo`'s items, keeping the current selection if it
        still exists among the new ones."""
        current = combo.currentText()
        combo.clear()
        combo.addItems(items)
        if current in items:
            combo.setCurrentText(current)

    def refresh_cube_combo(self, *, select: str | None = None) -> None:
        """Refill `cube_combo` from `session.site.cubes`, `"(unsaved)"`
        first -- called from `rebuild_source` (so a fresh `site_opened`
        picks up whatever `cubes` the reopened survey carries, alongside
        every other session signal `rebuild_source` already answers) and
        directly by `slice_export_flow.py`'s save handler, the moment a new record
        exists.

        Guarded by `_updating`, the same reason `rebuild_source` guards
        `grid_combo`/`preset_combo` (see its own docstring): refilling
        emits `currentTextChanged` even when the selection ends up
        unchanged, and without this guard that would read as the user
        picking a cube and fire `_on_cube_changed`/`restore_cube`.

        `select`, when given and present among the refreshed items, is
        set as the current text -- still inside this same `_updating`
        guard. Fix round 1, Minor: `SliceExportFlow.save_cube` passes the id it
        just wrote, so `cube_combo` names the record that now exactly
        matches what is on screen, rather than sitting on "(unsaved)"
        despite nothing having changed since the save. Set this way
        rather than by a plain `self.cube_combo.setCurrentText(cube_id)`
        afterwards, which -- outside the guard -- would read as the user
        picking that very cube and dispatch a whole redundant
        `restore_cube` (and its ~0.9 s re-preparation) of the state that
        is already on screen.

        A `select` also takes the last restore's notes down (spec §8): the
        Cube box leaves the restored cube for the record just saved, which
        those notes do not describe. A refill with no `select` keeps the
        Cube box where it was, and its notes with it.
        """
        try:
            self._updating += 1
            site = self.session.site
            cube_ids = sorted(site.cubes) if site is not None else []
            items = ["(unsaved)", *cube_ids]
            self._refill(self.cube_combo, items)
            if select is not None:
                if select in items:
                    self.cube_combo.setCurrentText(select)
                if self._grid_notes:
                    self._grid_notes = []
                    self.show_warnings()
        finally:
            self._updating -= 1

    def _default_included(self, grid_id: str | None) -> tuple[str, ...]:
        """Every line placed on `grid_id`, in survey order -- the default
        `LineChoiceDialog` starts from whenever the grid changes."""
        if grid_id is None or not self.session.is_open:
            return ()
        return tuple(
            key
            for key in self.session.keys()  # noqa: SIM118 -- SiteSession.keys(), not a dict
            if getattr(self.session.line_for_key(key).placement, "grid_id", None) == grid_id
        )

    def _sync_included(self, *, by_hand: bool = False) -> None:
        """Reset the inclusion set when the selected grid actually
        changed; otherwise read the grid's line record again
        (`_read_remembered_lines`, the site's reading, #100) while the set
        is still a seeded default (fix round 1, Important 1) -- more lines
        may have arrived under this same grid since it was last seeded --
        or whenever the grid's record names lines. Only an explicit choice
        with no line record behind it falls back to pruning stale keys, keeping survey
        order. A prune that empties a non-empty choice (every chosen line
        removed) returns to the seeded default instead, the reading the
        record and the site give an emptied choice (#74).

        An inclusion list carried over from a different grid means
        nothing here -- the whole point of `_default_included` is to
        start from something that does. And a default that stops tracking
        the grid's own line count is just as wrong: `plugin.py` builds
        this dock before any site exists, so the grid can go from
        nonexistent to empty to populated across three separate signals
        (`grids_changed` then `lines_changed`) before the user ever
        touches a combo, and the seed from the FIRST of those must not
        outlive the other two.

        An actual grid change is also the one moment `_seed_resolution_
        defaults` re-seeds `cell_spin` and the Interpolation panel from `grid_id`'s own
        `default_spacing` (spec 4, spec 6.4) -- tied to this branch and
        not to every call here, for the same reason `_included_is_default`
        exists at all: reseeding on every `presets_changed` would silently
        overwrite a cell size the user picked for THIS grid.

        `dz_spin`/`z0_spin`/`z1_spin` are different: they need a LINE, not
        just a grid, and `plugin.py` builds this dock before any site
        exists -- new site, then add a grid, then import lines under it is
        the ordinary flow, not an edge case, and it fires `grids_changed`
        (this method's grid-changed branch) before any `lines_changed`
        that could seed them. `_seed_dz_z_defaults` is therefore also
        retried from the "still default" branch below, exactly where
        `_included` itself is already retried for the same reason -- once
        successfully seeded for a grid it does not re-run for that grid
        again, so a value the user later chooses is never clobbered.

        #152 (spec §5): a grid change not made `by_hand` is the combo moving
        on its own -- the selected grid was removed, or a site opened. That
        grid opens on the preset Whole site draws it with
        (`site_scope.default_preset`, as #106 does for a switch from the site
        list), selected inside the `_updating` guard and written to no
        record. It is a source change, so a restore's pending values go too
        (spec §2). A grid picked by hand (`_on_source_changed`) keeps the
        preset showing, and `_remember_source` then records it.
        """
        grid_id = self.grid_combo.currentText() or None
        if grid_id != self._last_grid_id:
            self._last_grid_id = grid_id
            if not by_hand:
                self._drop_restore_pending()
                preset = (
                    site_scope.default_preset(self.session, grid_id)
                    if grid_id is not None and self.session.is_open
                    else None
                )
                if preset is not None and self.preset_combo.findText(preset) >= 0:
                    self._updating += 1
                    try:
                        self.preset_combo.setCurrentText(preset)
                    finally:
                        self._updating -= 1
            self._included = self._default_included(grid_id)
            self._included_is_default = True
            self._dz_z_seeded_for = None
            self._seed_resolution_defaults(grid_id)
            self._restore_remembered_source(grid_id)
            return
        was_default = self._included_is_default
        if was_default or self._record_has_lines(grid_id):
            # #100: one reading of the record, the site's (`source_keys`),
            # after any removal or import. A line removed from the choice and
            # imported again is named there, so it is in the choice again;
            # pruning the live set would have dropped it for good.
            self._read_remembered_lines(grid_id)
            if was_default:
                self._seed_dz_z_defaults(grid_id)
            return
        # Only this grid's own lines: a line moved to another grid keeps its
        # key, so "still in the site" would leave it in the choice (line
        # editing spec §4.5).
        valid = set(self._default_included(grid_id))
        pruned = tuple(k for k in self._included if k in valid)
        if self._included and not pruned:
            # #74: removal took every line the user had chosen. An empty set
            # is no choice (the site reads the same record as every line), so
            # fall back to the default. Nothing is remembered: the record
            # stands, and `source_keys` reads it the same way.
            self._included = self._default_included(grid_id)
            self._included_is_default = True
            return
        self._included = pruned

    def _restore_remembered_source(self, grid_id: str | None) -> None:
        """M12 spec 4.2: bring back the preset and lines the user chose for
        `grid_id` the last time (`SliceChoices.slice_source`). A restore, not
        a choice: the preset is selected inside the `_updating` guard so it
        does not read as a user change, and nothing is remembered here. A
        remembered preset that no longer exists is skipped; remembered line
        keys are read by `_read_remembered_lines`."""
        entry = (
            self.session.slice_choices.slice_source(grid_id)
            if grid_id and self.session.is_open
            else None
        )
        if entry is None:
            return
        preset = entry.get("preset")
        if (
            preset
            and preset != self.preset_combo.currentText()
            and self.preset_combo.findText(preset) >= 0
        ):
            self._updating += 1
            try:
                self.preset_combo.setCurrentText(preset)
            finally:
                self._updating -= 1
        self._read_remembered_lines(grid_id)

    def _follow_remembered_preset(self, grid_id: str) -> None:
        """#129: a preset written for the grid This grid shows (an import's
        first lines) is a choice made elsewhere; switch the combo to it as a
        hand choice would (restore-pending values dropped, preparation re-run),
        so the new lines are prepared with it and `_remember_source` does not
        write the first preset by name back over it. Does nothing in Whole site
        scope, for another grid, while the panel refills its own widgets (its
        own writes), or when the remembered preset is missing or already shown."""
        try:
            if self._scope != "grid" or self._updating or not self.session.is_open:
                return
            if grid_id != self.grid_combo.currentText():
                return
            preset = (self.session.slice_choices.slice_source(grid_id) or {}).get("preset")
            if (
                not preset
                or preset == self.preset_combo.currentText()
                or self.preset_combo.findText(preset) < 0
            ):
                return
            self.preset_combo.setCurrentText(preset)
        except Exception as exc:  # noqa: BLE001 -- a slot on slice_sources_changed
            _log(f"could not follow a remembered preset: {exc}")

    def _read_remembered_lines(self, grid_id: str | None) -> None:
        """This grid's reading of the grid's remembered lines, the one
        `site_scope.source_keys` gives the site (#74, #100). The keys still
        on the grid, in survey order, are an explicit choice. A remembered
        `lines` of None means "every line", so it is a default and a line
        imported later is still picked up. So is one that filters to
        nothing -- an empty choice, or lines that have all left the grid
        (final review D4): an empty inclusion set would leave This grid
        with nothing to prepare and no way back to the default. The record
        still stands, so a line of it imported again is the choice again
        (#100): `_sync_included`'s "still default" branch reads it here too."""
        entry = (
            self.session.slice_choices.slice_source(grid_id)
            if grid_id and self.session.is_open
            else None
        )
        lines = (entry or {}).get("lines")
        every = self._default_included(grid_id)
        if lines is None:
            self._included = every
            self._included_is_default = True
            return
        wanted = set(lines)
        kept = tuple(k for k in every if k in wanted)
        self._included = kept if kept else every
        self._included_is_default = not kept

    def _remember_source(self, *, every_line: bool = False) -> None:
        """Record the user's own choice for the selected grid. Called only
        from a real user change (`_on_source_changed`, `set_included`) or
        from picking a saved cube (`restore_cube`), never from
        `rebuild_source`'s first computation: opening a site must not mark
        it dirty. `every_line` remembers `lines=None` whatever the
        inclusion set is: a cube record that names no line list (D4).

        It writes the source only (preset and lines). The resolution is
        remembered by `_on_resolution_edited` and, for a picked cube, by
        `restore_cube` itself (#71, #75)."""
        grid_id = self.grid_combo.currentText()
        preset = self.preset_combo.currentText()
        if not grid_id or not preset or not self.session.is_open:
            return
        lines = None if every_line or self._included_is_default else self._included
        self.session.slice_choices.remember_slice_source(grid_id, preset=preset, lines=lines)

    def _included_estimate(self) -> MemoryEstimate:
        """The memory the included lines will cost, before preparing them.

        The one place the before-preparing count lives: the included label
        and, until the engine holds lines, the residency checkbox both read
        it. Each refreshes on its own triggers, though: `_apply_resolution`
        refreshes only the checkbox, so after a cell-size change the label
        can show the old size's figure until the next inclusion change or
        `_on_prepared`. Between a grid change and `_on_prepared` the count
        is made against the frame on screen, which is the old grid's until
        preparation finishes (#113)."""
        samples = 0
        coords: list[np.ndarray] = []
        frame = self.engine.frame
        if self.session.is_open:
            for key in self._included:
                line = self.session.line_for_key(key)
                samples += line.n_traces * line.header.n_samples
                if frame is None:
                    continue
                try:
                    coords.append(line.trace_coords(self.session.site.frames))
                except Exception:  # noqa: BLE001 -- a missing grid; preparation skips it too
                    continue
        z = self.engine.z
        n_cells = frame.n_cells if frame is not None else 0
        nz = z.nz if z is not None else 0
        # A resident cube stores only the cells the lines fall in (#113).
        n_covered = covered_cells(frame, coords) if frame is not None else 0
        # Minimum curvature holds two sets of weights (#148).
        method = self.grid_finish.value().method
        return estimate_memory(samples, n_cells, nz, n_covered, method=method)

    def _update_included_label(self) -> None:
        """Spec 9.1: report the resulting memory before committing to the
        ~0.9 s of preparing it.

        `total` is the selected grid's own line count, and `included` is
        always a subset of it (fix round 3, Ruling Y corrects what this
        used to say: `LineChoiceDialog` now lists only the selected
        grid's own lines -- Ruling U, fix round 1 -- so there is no longer
        a way to include a line from elsewhere).

        The sample count is read from each line's header, before
        `time_zero` crops rows -- see `slices_plan.estimate_memory` and
        this dock's own module docstring for why that is "about", not
        exact, and why that is the honest choice.

        Ruling AN (M11 final review): also where the over-budget WARNING
        spec 9.1/7.4 asks for lives -- "warns and requires confirmation
        above the budget rather than hard-caps" was entirely unimplemented
        before this; this label reported "about N MB" and never compared
        it to anything. Warns, never blocks: spec 7.4 is explicit that an
        over-budget cube degrades to streaming rather than failing, so the
        estimate going over the budget changes nothing about what happens
        next -- only what the label says about it.
        """
        grid_id = self.grid_combo.currentText() or None
        total = len(self._default_included(grid_id))
        included = self._included
        estimate = self._included_estimate()
        text = f"{len(included)} of {total} included · about {format_bytes(estimate.total_bytes)}"
        if estimate.total_bytes > DEFAULT_BUDGET_BYTES:
            text += " -- over the default budget; slices will stream rather than hold it all"
        self.included_label.setText(text)
        self._update_resident_check_label(estimate)

    def _update_resident_check_label(self, before: MemoryEstimate | None = None) -> None:
        """Spec 9.2's own wording for the residency override, with the
        cost it names filled in: `engine.estimate.cube_bytes` is what
        turning it on actually adds -- the prepared lines are already held
        in memory in EITHER mode, so the whole-volume checkbox's own cost
        is the cube alone, not the total. Called from `_update_included_
        label` (every place that estimate could have changed), from
        `_apply_resolution` (a resolution change moves `frame`/`z`, and so
        `engine.estimate`, without necessarily touching `_included`), from
        `prepare` (`set_source` empties the engine's lines, so the figure
        falls back to the before-preparing one) and once at construction."""
        # Until the engine holds lines its own estimate counts no covered
        # cells; the before-preparing figure the included label shows is the
        # honest one then (#113). `before` saves a second count when the
        # caller just made it.
        if self.engine.is_prepared:
            cube_bytes = self.engine.estimate.cube_bytes
        else:
            cube_bytes = (before or self._included_estimate()).cube_bytes
        mb = format_bytes(cube_bytes)
        # Short on the face, the full wording in the tooltip. A QCheckBox
        # cannot elide or wrap its own text, so its minimum width is the
        # width of that text -- "Keep the whole volume in memory for
        # faster dragging (uses 118 MB)" measured a 555 px floor on this
        # dock, and a dock's minimum width is a hard floor on the main
        # window's. The cost stays on the face because spec 9.2 asks the
        # control to name what it costs.
        self.resident_check.setText(f"Keep the volume in memory ({mb})")
        self.resident_check.setToolTip(
            f"Keep the whole volume in memory for faster dragging.\n"
            f"Uses {mb} on top of the prepared lines, which are held either way."
        )

    def _on_resident_toggled(self, checked: bool) -> None:
        try:
            self.engine.set_always_resident(checked)
            # Spec 11: streaming and resident agree on every pixel, so
            # nothing on screen needs to change -- only the status line's
            # own "held in memory"/"redraws in" figures, which only
            # `refresh_slice()` recomputes.
            self.refresh_slice()
        except Exception as exc:  # noqa: BLE001 -- a slot on QCheckBox.toggled
            _log(f"could not toggle whole-volume residency: {exc}")

    def source_choice(self) -> SourceChoice | None:
        """What the three combos and the inclusion set currently say,
        or `None` when there is nothing to choose yet (no grid, or no
        preset)."""
        grid_id = self.grid_combo.currentText()
        preset = self.preset_combo.currentText()
        if not grid_id or not preset:
            return None
        transform_text = self.transform_combo.value()
        transform = NO_TRANSFORM if transform_text in ("", "none") else transform_text
        return SourceChoice(
            grid_id=grid_id, preset=preset, transform=transform, line_keys=self._included
        )

    def included_keys(self) -> tuple[str, ...]:
        return self._included

    def set_included(self, keys: tuple[str, ...]) -> None:
        """Replace the inclusion set outright -- the `Choose...` dialog's
        result, committed on `finished` by `LineChoiceFlow.open_line_choice_dialog`.

        Fix round 1, Important 2: DOES re-prepare, when the set actually
        changed -- accepting the line chooser is a choice made in this
        dock, the same test spec 9.1 applies to a combo change, and spec
        9.2's status line has no way to say "stale" usefully if nothing
        here ever notices the choice changed. Living here rather than in
        `LineChoiceFlow.open_line_choice_dialog`'s `finished` handler keeps the
        "changing what the user chose here re-prepares" rule in exactly
        one place (`_on_source_changed` is the other half of it), instead
        of pushing it onto every caller that could ever change the
        inclusion set. The equality check is the same no-op guard
        `ProcessingDock._on_form_committed` uses: clicking OK without
        actually changing anything must not spend another ~0.9 s.

        Cheap cluster (final review): `_included_is_default` is set
        only for a NON-EMPTY `keys` -- clearing it unconditionally meant
        accepting the line chooser on a grid that is still EMPTY (`keys ==
        ()`, `self._included` already `()` too, so `changed` is `False`
        and nothing else here would otherwise notice) permanently latched
        it `False`, disabling `_sync_included`'s "still default" retry
        branch for this grid forever. `_seed_dz_z_defaults` depends on
        that retry to seed `dz`/`z0`/`z1` once lines actually arrive
        (`plugin.py` builds this dock before any site exists, so "grid
        added, then empty" is the ordinary flow, not an edge case) -- with
        the flag latched, lines imported afterwards left `z0 = 0.0`
        standing on a SIR-4000 file with a negative `position_ns`, giving
        `CoverageError` on every slice with no visible route back to a
        working default.

        #101, the user's ruling: every line ticked is every line, now and
        later, however the chooser got there -- a default, remembered as
        `lines=None`, so a line imported later joins both scopes. Accepting
        the chooser unchanged can still change what the record means (an
        explicit list of every line becomes None), so with every line ticked
        a record that names a line list is rewritten even when the keys did
        not change. Nothing else is written for an unchanged OK.
        """
        keys = tuple(keys)
        changed = keys != self._included
        self._included = keys
        if keys:
            grid_id = self.grid_combo.currentText() or None
            self._included_is_default = set(keys) == set(self._default_included(grid_id))
        # Task 7: an explicit line-chooser choice is not a restore, and
        # must not inherit one still in flight -- see `_pending_palette`'s
        # own docstring for why a manual change clears it here and in
        # `_on_source_changed` rather than leaving `_on_prepared` to apply
        # a palette this choice has nothing to do with.
        self._drop_restore_pending()
        self._mark_cube_unsaved()
        self._update_included_label()
        self._refresh_source_status()
        if changed or (self._included_is_default and self._record_names_lines()):
            self._remember_source()
        if changed:
            self.prepare()

    def _record_has_lines(self, grid_id: str | None) -> bool:
        """Whether the grid's record says anything about lines. One holding
        only a gain or a resolution does not: a choice made while no preset
        existed was never remembered (`_remember_source`), and stands."""
        if not grid_id or not self.session.is_open:
            return False
        return "lines" in (self.session.slice_choices.slice_source(grid_id) or {})

    def _record_names_lines(self) -> bool:
        """Whether the selected grid's record names a line list. With every
        line ticked, an unchanged OK rewrites only such a record, as None
        (#101); a list in another order or with a removed key means the
        same choice, and an empty one reads as every line already."""
        grid_id = self.grid_combo.currentText()
        if not grid_id or not self.session.is_open:
            return False
        return bool((self.session.slice_choices.slice_source(grid_id) or {}).get("lines"))

    def _live_preset_steps(self, preset_name: str) -> list[dict]:
        return list(self.session.site.presets.get(preset_name, [])) if self.session.is_open else []

    def _prepared_steps_match(self, preset_name: str) -> bool:
        """Whether `preset_name`'s steps, as they stand RIGHT NOW, are the
        same recipe `engine.provenance()` says was actually captured at
        dispatch time (Ruling K) -- `False` after an in-place edit to the
        selected preset, even though the three combos and the inclusion
        set show no change at all. Shared by `prepare()`'s no-op guard
        (Ruling X) and `_refresh_source_status()` (Ruling R), so the two
        never drift apart on what "nothing has changed" means."""
        try:
            prepared_steps = list(self.engine.provenance().steps)
        except (RuntimeError, KeyError):
            # RuntimeError: provenance() raises when no source is chosen.
            # Both callers already know `engine.choice` is not None before
            # reaching here, so this is unreachable today -- guarded
            # anyway, since this method's whole job is being the one place
            # this question is answered, not assuming its callers can
            # never change.
            #
            # KeyError (final review, Minor 6): provenance() resolves the
            # grid's velocity through `grid_depth_velocity`, which raises
            # KeyError when the grid has neither a velocity nor a line, but
            # provenance() suppresses that and records no velocity. The
            # catch stays as a defensive one. A "does not match" answer here
            # is conservative and safe either way: both callers already
            # treat a mismatch as "stale, not unprepared".
            return False
        return self._live_preset_steps(preset_name) == prepared_steps

    def prepare(self) -> None:
        """Build a `SourceChoice` from the three combos and the inclusion
        set, and hand it to the engine.

        The one place Ruling 2's refusal (a preset that already carries
        the amplitude transform) becomes visible: `set_source` raises
        `ValueError` synchronously, before any task is dispatched, and
        this is where that turns into something the user can read.

        Catches `Exception`, not just `ValueError` (fix round 1, M3): a
        preset naming a step the registry no longer has raises `KeyError`
        from `_start_task`'s own main-thread validation, and a bare
        `except ValueError` here let that escape to `_on_source_changed`'s
        log-only guard instead of the one place a refusal is meant to
        become visible.

        A no-op when the computed choice already equals `engine.choice`
        AND the selected preset's live steps still match what was
        actually captured at dispatch time (`_prepared_steps_match`).

        This is now an EFFICIENCY guard, not a safety one (fix round 3,
        Ruling X corrects what this docstring used to claim):
        `SliceEngine.set_source` itself cancels and confirms any
        in-flight preparation before dispatching a new one (Ruling V,
        then Ruling W for the reentrant case `set_source`'s own guard
        closes), so calling it again for an identical choice would only
        repeat ~0.9 s of identical work, not risk the concurrency this
        guard was once the only thing preventing.

        Comparing the steps, not just the combos, is what makes the
        no-op guard correct rather than merely convenient: an in-place
        edit to the SELECTED preset changes nothing the three combos or
        the inclusion set can see. Before this comparison existed, the
        documented retry path -- calling `prepare()` again -- silently
        did nothing after such an edit, and with one grid and one preset
        there was no OTHER combo left to toggle: the source stayed
        "stale" permanently, with the only escape being to toggle the
        transform away and back, paying for two preparations and showing
        the wrong transform in between.

        Task 6 fix round 1, Important 2: refreshes `save_button`/
        `export_button` (and the status line/text) immediately after a
        successful dispatch, not just in `_on_prepared`/`_on_engine_error`
        once the ~0.9 s task finishes. `set_source` clears `engine._lines`
        SYNCHRONOUSLY before returning here, so `engine.is_prepared` is
        already `False` the moment this call returns -- without this,
        both buttons stayed visibly enabled for the whole re-preparation
        window, and a click on either during it reached the engine with a
        stale response (see `SliceEngine.cube()`'s own new guard, this
        same fix round, for what "Save cube..." did there before that
        guard existed). Deliberately not in a blanket `finally`: the
        `except` branch below already writes a specific, readable refusal
        (e.g. Ruling 2's preset-transform-conflict message) straight into
        `source_status`, and recomputing it there would immediately
        overwrite that message with the generic "not prepared" this
        method would otherwise compute.
        """
        # M12, ruling R-P5: This grid's engine never prepares while the site
        # is showing, nor while a site task may still run (a cancel whose
        # bounded wait gave up): two preparations at once segfault (trap 1).
        # The preparation is owed, and run by `_run_pending_grid_prepare`.
        if self._scope == "site" or self.site_engine.has_live_task or self._foreign_live():
            self._grid_prepare_pending = True
            if self._scope == "grid":
                self._grid_retry.start()
            return
        choice = self.source_choice()
        if (
            choice is not None
            and choice.same_source(self.engine.choice)
            and self._prepared_steps_match(choice.preset)
        ):
            return
        try:
            self.engine.set_source(choice)
            # `set_source` emptied the engine's lines, so the checkbox now
            # takes the before-preparing figure rather than the old line
            # set's (#113).
            self._update_resident_check_label()
            self._refresh_source_status()
        except Exception as exc:  # noqa: BLE001 -- see the docstring above
            message = str(exc)
            self.source_status.setText(message)
            # Buttons only, not the full `_refresh_source_status()` call
            # above -- see the docstring: that would overwrite `message`
            # (a specific refusal) with a generic "not prepared". `_lines`
            # is already cleared by `set_source` even on this path (it
            # runs before the conflict check that raises), so this is
            # never stale.
            self.save_button.setEnabled(self.engine.is_prepared)
            site_scope.offer_export(self.export_button, self.engine.is_prepared)
            self.error.emit(message)
            # #103: nothing is prepared, so nothing may stay on the map --
            # neither the slice of the source before this one nor, on a
            # switch from Whole site, the site's picture. `refresh_slice`'s
            # not-prepared path clears it (and leaves `source_status` alone).
            self.refresh_slice()

    def _on_source_changed(self, _text: str = "") -> None:
        """Changing the grid, preset or transform re-runs preparation as
        a `QgsTask` (spec 9.1) -- not a violation of "nothing runs
        automatically": the user chose it, and preparation is the
        execution of that choice, not an inference about it.

        Returns immediately while `self._updating` is non-zero: see
        `rebuild_source`'s docstring for why refilling a combo must not
        read as this kind of choice. No `Prepare` button either --
        `SliceEngine._generation` discards every stale result, so three
        rapid combo changes are safe without debouncing, and a button
        would just be a second way to do what the combos already do
        (spec 9.1 rejected exactly that shape once, for `Edit...`).
        """
        if self._updating:
            return
        try:
            # Task 7: a manual combo change, not a restore -- see
            # `_pending_palette`'s own docstring for why this must not
            # inherit a palette a still-preparing `restore_cube` owes a
            # DIFFERENT preparation.
            self._drop_restore_pending()
            self._grid_refusal = None
            self.show_warnings()
            self._mark_cube_unsaved()
            self._sync_included(by_hand=True)
            self._remember_source()
            self._update_included_label()
            self.prepare()
        except Exception as exc:  # noqa: BLE001 -- a slot on currentTextChanged
            _log(f"could not react to a source change: {exc}")

    # ---- status ----------------------------------------------------------
    def _on_trims_changed(self, _key: str) -> None:
        try:
            self._refresh_source_status()
        except Exception as exc:  # noqa: BLE001 -- a slot must report, never raise
            _log(f"could not update the slice status after a trim: {exc}")

    def _refresh_source_status(self) -> None:
        """The one place spec 9.2's three states get computed (fix round
        1, Ruling R): `not prepared`, `stale · ...`, or `prepared · N
        lines`. Called from `rebuild_source`, `set_included`, and the
        engine callbacks below -- everywhere the truth this reports could
        have just changed.

        "Stale" covers more than the in-place-preset-edit question this
        dock's design already settled (no auto re-prepare there -- see
        `prepare`'s docstring): it is also what accepting the line chooser
        leaves behind until a re-prepare finishes (`source_choice()` now
        differs from `engine.choice` in `line_keys`), and what a DELETED
        selected preset leaves behind -- `_refill` cannot restore a name
        that no longer exists, so the combo silently jumps to a fallback
        while `_updating` suppresses `_on_source_changed`, and without
        this check the status line would keep naming a preset the engine
        never actually prepared. Names what diverged specifically -- the
        grid, the preset (by name or by an in-place edit to its steps),
        the transform, or the lines -- rather than blaming "the preset"
        for all four (fix round 3, Ruling Y: the review found every
        non-`line_keys` mismatch printing the same preset-flavoured
        wording, which a grid or transform change had no business doing).

        Left untouched while a task is running: `_on_progress` already
        owns the status line for that duration, and `engine.line_count`
        would otherwise report last time's count under this time's claim.

        The "otherwise" branch is not simply `prepared · N lines` (fix
        round 3, Ruling Y): after `_on_engine_error` -- a failed `addTask`,
        say -- `engine.choice` still names the attempted choice and every
        structural check above still passes, so without this the
        recomputed line read `prepared · 0 lines`, a claim that something
        succeeded when scheduling itself failed. A genuinely EMPTY
        selection (`choice.line_keys == ()`) is excluded from that check
        on purpose: `0 of 0` legitimately prepares, and is not the failure
        this guards against.
        """
        # Task 6: mirrors `engine.is_prepared` on every call here,
        # regardless of the early `is_running` return just below -- a
        # preparation in flight must disable both buttons just as
        # cleanly as no source chosen at all does, and this is the one
        # place spec 9.2's "the status could have just changed" already
        # gets recomputed everywhere it matters (rebuild_source,
        # set_included, and both engine callbacks).
        if self._scope == "site":
            self._site.update_export_button()
        else:
            self.save_button.setEnabled(self.engine.is_prepared)
            site_scope.offer_export(self.export_button, self.engine.is_prepared)
        if self.engine.is_running:
            return
        choice = self.engine.choice
        if choice is None:
            self.source_status.setText("not prepared")
            return
        current = self.source_choice()
        if current is None or current.grid_id != choice.grid_id:
            self.source_status.setText("stale · the grid changed since this was prepared")
            return
        if current.preset != choice.preset:
            self.source_status.setText("stale · the preset changed since this was prepared")
            return
        if current.transform != choice.transform:
            self.source_status.setText("stale · the transform changed since this was prepared")
            return
        if set(current.line_keys) != set(choice.line_keys):  # a reorder is no change
            self.source_status.setText("stale · the lines changed since this was prepared")
            return
        if not self._prepared_steps_match(choice.preset):
            self.source_status.setText("stale · the preset changed since this was prepared")
            return
        if not self.engine.is_prepared and choice.line_keys:
            self.source_status.setText("not prepared · every line failed")
            return
        self.source_status.setText(f"prepared · {self.engine.line_count} lines")

    # ---- engine callbacks -----------------------------------------------
    def _on_progress(self, done: int, total: int) -> None:
        try:
            self.source_status.setText(f"preparing… {done} of {total}")
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not report slice-source progress: {exc}")

    def _shift_z_to_clock(self, owed: OwedShift) -> bool:
        """Move both z spins onto the clock a restored record's preset is on now
        (spec §4, #162 item 1).

        - **To time zero** (a record on the radar's clock): `retime_ns(t, 0.0,
          median)` puts a time on the clock of a line whose zero is `median`,
          the median of the prepared lines' zeros. The range moves by -median.
        - **To radar** (the preset has lost Time zero): each prepared line's
          zero reads 0.0, so the median first break stands in for it
          (`engine.median_first_break`), and `retime_ns(t, median, 0.0)` moves
          the range by +median, the reverse.

        With nothing prepared there is nothing to measure: nothing moves and
        nothing is said. With prepared lines but no first break on any, the
        range is left as saved and a note says so (Review Focus 5). Said as a
        note in Warnings (spec §8), not a toast. Signal-blocked writes, as
        `_clamp_z_to_prepared` does, so the caller must push the result at the
        engine (`_apply_resolution`); `_settle_z` is the one caller. Returns
        whether the range moved."""
        to_radar = owed.to == TIME_BASE_RADAR
        median = self.engine.median_first_break() if to_radar else self.engine.median_zero()
        if median is None:
            if self.engine.is_prepared:
                self._add_grid_note(no_break_note(owed.cube_id, owed.preset))
            return False
        from_zero, to_zero = (median, 0.0) if to_radar else (0.0, median)
        shift = retime_ns(0.0, from_zero, to_zero)
        self._updating += 1
        try:
            for spin in (self.z0_spin, self.z1_spin):
                spin.blockSignals(True)
                try:
                    spin.setValue(retime_ns(spin.value(), from_zero, to_zero))
                finally:
                    spin.blockSignals(False)
        finally:
            self._updating -= 1
        # The grid remembers the shifted range, not the record's saved-clock
        # one (the spins were written with signals blocked, so nothing else
        # would re-remember it). Remembered before the caller's clamp, as
        # every restore remembers its record's range: the clamp is no edit
        # (see `_clamp_z_to_prepared`), so the shown end may sit inside it.
        grid_id = self._last_grid_id
        if grid_id is not None:
            self.session.slice_choices.remember_slice_resolution(
                grid_id, t0_ns=self.z0_spin.value(), t1_ns=self.z1_spin.value()
            )
        self._add_grid_note(
            clock_change_note(owed.cube_id, owed.preset, owed.to, shift)
            if owed.marked
            else old_cube_note(shift)
        )
        return True

    def _add_grid_note(self, text: str) -> None:
        """Show `text` as an ⓘ note of the restore in This grid's Warnings
        (spec §8), once: a note already there by that text is not added again."""
        if text not in self._grid_notes:
            self._grid_notes.append(text)
        self.show_warnings()

    def _drop_restore_pending(self) -> None:
        """Forget what a restore still owes: its depth shift and its palette,
        and the notes it showed (spec §8).

        Spec §2: they belong to the site and source the restore was made for.
        Called when a site opens or closes (`rebuild_source`) and on a source
        change: by hand (`_on_source_changed`, `set_included`), from the site
        list (`_switch_resumed_grid`, through `_sync_included`), or a grid the
        combo fell back to on its own (`_sync_included`). Never on a refresh
        that keeps the source."""
        self._pending_z_shift = None
        self._pending_palette = None
        if self._grid_notes:
            self._grid_notes = []
            self.show_warnings()

    def _settle_z(self) -> bool:
        """Bring the z spins to what This grid's engine can take: shift, then clamp.

        Spec §3: every path that brings a restored or owed range to the engine
        settles it here first, so no range is pushed before its owed shift.
        The shift a restore owes is consumed and applied only when no
        preparation is running; a running one's `_on_prepared` settles it, so
        it lands exactly once. Then the clamp to what every prepared line
        covers (`_clamp_z_to_prepared`): a shifted end can run past it (lines
        whose zeros differ by a sample).

        Both write with signals blocked, so this returns whether the caller
        must push (`_apply_resolution`): a shift was owed, or the clamp moved
        a spin. The checks (frame cap, level limit) are the push's own."""
        owed = False
        if self._pending_z_shift and not self.engine.is_running:
            pending, self._pending_z_shift = self._pending_z_shift, None
            # Pushed whether or not it moved: the restore stopped its debounce
            # for this settle, so its range has not reached the engine yet.
            self._shift_z_to_clock(pending)
            owed = True
        clamped = self._clamp_z_to_prepared()
        return owed or clamped

    def _settle_and_push(self) -> None:
        """Settle the z range (`_settle_z`), then push it at the engine. For
        the paths no `_on_prepared` follows: a restore whose source the engine
        already holds, and `_run_pending_grid_prepare` when its `prepare()`
        dispatched nothing.

        Steps aside entirely while a preparation runs with a shift owed: the
        range is still on the clock it was saved on, and that preparation's
        `_on_prepared` shifts, clamps and pushes it (spec §3)."""
        if self._pending_z_shift and self.engine.is_running:
            return
        self._settle_z()
        self._apply_resolution()

    def line_zero_in_cube(self, key: str) -> float | None:
        """The zero of `key` in the cube on screen: This grid's engine, or the site's."""
        engine = self.site_engine if self._scope == "site" else self.engine
        return engine.line_zero(key)

    def _clamp_z_to_prepared(self) -> bool:
        """Pull `z0`/`z1` inside the range every PREPARED line covers.

        Returns whether anything moved, because the caller must then push
        the corrected geometry at the engine before asking it for a slice.

        `_seed_dz_z_defaults` seeds these two from the chosen line's raw
        DZT header, which is the best estimate available before a
        preparation has run but is only right for a preset that leaves the
        sample axis alone. `time_zero` -- first in the ordinary preset,
        not an exotic one -- crops rows off the FRONT (and relabels
        the axis so the row it lands on reads 0 ns), and on this repo's
        own real files drops 49 of 512, moving the start from -11.086 ns
        to the prepared lines' own, much later start while the header
        still says -11.086. The cube then asked
        for 10.6 ns of two-way time that no prepared line has, and the
        first slice raised `CoverageError` naming the line. Correcting it
        here, against `engine.prepared_z_bounds()`, is the only point
        where the processed extent is actually known.

        Deliberately a clamp and not a re-seed: a range the user has
        narrowed by hand is still theirs, and `CoverageError` still
        reaches them for lines that genuinely disagree with each other
        (spec 9.1 wants that acted on, not hidden). Only a range reaching
        OUTSIDE what the data can supply is corrected.

        One exception (#71, Review Focus 1): a range the clamp would leave
        empty (z1 <= z0), which every slice refuses, takes the prepared range
        at both ends instead. The usual cause is a remembered range lying
        wholly past one end of the data -- a z0 of 80 ns on lines a time
        cutoff has since cropped at 50 -- which clamps end by end to z1 < z0.
        The clamp is no edit: the remembered values stand, so a later crop
        that frees the range brings them back on the next grid change or
        reopen -- unless the user edits the other end meanwhile, against the
        range shown (Ruling 15, `_edited_fields`).
        """
        bounds = self.engine.prepared_z_bounds()
        if bounds is None:
            return False
        low, high = bounds
        top = snap_inside(low, self.z0_spin.decimals(), upper=False)
        bottom = snap_inside(high, self.z1_spin.decimals(), upper=True)
        z0, z1 = self.z0_spin.value(), self.z1_spin.value()
        new_z0 = top if z0 < low else z0
        new_z1 = bottom if z1 > high else z1
        if new_z1 <= new_z0:
            new_z0, new_z1 = top, bottom
        changed = False
        self._updating += 1
        try:
            for spin, value in ((self.z0_spin, new_z0), (self.z1_spin, new_z1)):
                if value != spin.value():
                    spin.blockSignals(True)
                    try:
                        spin.setValue(value)
                    finally:
                        spin.blockSignals(False)
                    changed = True
        finally:
            self._updating -= 1
        return changed

    def _on_prepared(self) -> None:
        try:
            if self._scope == "site":
                # M12: the Resolution and Display widgets are the site's
                # now; This grid's clamp and redraw run on the way back.
                # Only This grid's held stretch: the site's own may be measuring
                # on the shared flow, and this preparation is not its business.
                self._grid_refine.stretch = None
                self._grid_prepared_away = True
                return
            # Settled only on This grid: a switch to Whole site within the
            # preparation window leaves an owed shift for This grid's
            # preparation. Before anything asks the engine for a slice: the
            # seeded z range was read off a raw DZT header, and a preset that
            # crops the sample axis makes that range uncoverable (see
            # `_clamp_z_to_prepared`); a restored record's range is on the clock
            # it was saved on until it is shifted (spec §3, §4).
            settled = self._settle_z()
            # A carried-over time no apply has placed yet (a reopened survey
            # prepares with nothing owed) lands on this axis now, else it
            # would override the user's next resolution change (#70).
            self._sync_grid_slider()
            # Final review, Important 1 (part 3): the stretch's key
            # (`_stretch_key`) cannot always tell a re-preparation happened
            # -- `_on_grids_changed` re-prepares with the SAME `SourceChoice`
            # object after a grid move, so none of its values need to change
            # even though the prepared lines' own coordinates just did. Every
            # successful preparation lands here, so clearing unconditionally
            # here is what actually keeps the stretch from outliving the data
            # it was measured over.
            self._drop_stretch()
            self._update_included_label()
            self._refresh_source_status()
            # Spec 8's rule enforced here, not just described: the combo
            # only ever lists tables that suit the source's OWN polarity
            # (`engine.output_unipolar`), which can only be known once a
            # preparation has actually run.
            self._refill_palette_combo()
            # Task 7: reapply a palette `restore_cube` owed this
            # preparation -- `_refill_palette_combo` just reset the combo
            # to a computed default regardless of what was there before
            # (its own docstring explains why), which would otherwise
            # silently discard a restored palette the instant this async
            # preparation finished. Consumed (and cleared) every time this
            # runs, restore-triggered or not, so a stale value from an
            # earlier, unrelated restore can never outlive the next
            # `_on_prepared`; a palette not currently offered (the wrong
            # polarity, say) is simply skipped, not raised.
            pending, self._pending_palette = self._pending_palette, None
            if pending is not None:
                names = [self.palette_combo.itemText(i) for i in range(self.palette_combo.count())]
                if pending in names:
                    self.palette_combo.blockSignals(True)
                    try:
                        self.palette_combo.setCurrentText(pending)
                    finally:
                        self.palette_combo.blockSignals(False)
            # Without this, a source that finishes preparing while the
            # Position/Resolution controls have not themselves changed
            # since (the ordinary case: their debounce already applied a
            # seeded default while the ~0.9 s preparation was still
            # in flight) would leave the map and `current_values()`
            # exactly as `refresh_slice()`'s own early return last left
            # them -- `None` -- until the user happens to touch a control.
            #
            # `_apply_resolution()` rather than `refresh_slice()` when a
            # shift was owed or the clamp moved a spin: the engine is still
            # holding the ZAxis built from the UNcorrected range, and the
            # spins' own debounce was blocked along with their signals, so
            # nothing else would ever push the correction through.
            if settled:
                self._apply_resolution()
            else:
                self.refresh_slice()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            _log(f"could not report that the slice source is prepared: {exc}")

    def _on_engine_error(self, message: str) -> None:
        try:
            self.error.emit(message)
            self._refresh_source_status()
        except Exception:  # noqa: BLE001 -- see the module docstring
            _log(f"could not report a slice engine error: {message}")

    # ---- cube combo (Task 7: reproducing a saved cube) --------------------
    def _mark_cube_unsaved(self) -> None:
        """Fall back to `"(unsaved)"` the moment a widget that decides
        what the cube IS moves away from a just-restored cube's own
        values -- a `view` field (Display, Position, the Interpolation panel) does
        not change the array, so moving only those leaves the combo's
        claim still true; the Source combos and the four `Resolution`
        geometry spins do, and are wired to call this (see their own
        connections and `_on_source_changed`/`set_included`). The restore's
        notes go with it (spec §8), even when the box already read
        "(unsaved)": a note that landed after an earlier edit goes at the next.

        Gated on `self._updating` for the same reason `_on_source_changed`
        is: `restore_cube` sets these same widgets itself while restoring,
        and without this guard restoring a cube would immediately
        un-restore its own combo selection.
        """
        try:
            if self._updating or self._scope == "site":
                return
            if self.cube_combo.currentText() != "(unsaved)":
                self.cube_combo.setCurrentText("(unsaved)")
            if self._grid_notes:
                # Spec §8: the restore's notes were about the cube just left.
                # Whatever the box reads: a shift owed to a preparation still
                # running lands after an edit has marked the cube unsaved, and
                # its note says why the edited range moved; the next edit takes
                # it down (review I2-1).
                self._grid_notes = []
                self.show_warnings()
        except Exception as exc:  # noqa: BLE001 -- reached directly from valueChanged
            _log(f"could not update the cube combo: {exc}")

    def _on_cube_changed(self, text: str) -> None:
        """`cube_combo.currentTextChanged`: `"(unsaved)"` is a label, not
        an action (see the class's own module docstring for the dock's
        general "nothing runs automatically" rule -- picking a name that
        means "nothing chosen" is not choosing something); any real cube
        id restores it."""
        if self._updating:
            return
        if not text or text == "(unsaved)":
            return
        try:
            self.restore_cube(text)
        except Exception as exc:  # noqa: BLE001 -- a slot on currentTextChanged
            _log(f"could not restore the cube {text!r}: {exc}")

    def view_settings(self) -> ViewSettings:
        """The values `cube_record`'s `view` half carries (the six of 0.2.0
        and the Interpolation panel's four), read off the widgets that hold
        them right now. `SliceExportFlow.save_cube` calls
        this so a saved record carries what was actually on screen at the
        moment of saving, not a value re-derived some other way."""
        finish = self.grid_finish.value()
        # What 0.2.0 reads as its fill radius (interpolation spec §8): the max
        # distance in metres, or 0 under None, so 0.2.0 shows that cube
        # unfilled as this build does.
        if finish.method == "none":
            radius_m = 0.0
        else:
            radius_m = finish.max_distance_spacings * (self._grid_spacing() or 0.0)
        # #180: This grid's colours; a cube is only ever saved from This grid.
        # The style only under own colours, so restoring a cube saved under
        # the plugin's never replaces a style refined since.
        colours = self.session.slice_choices.slice_colours("grid") if self.session.is_open else {}
        style = colours.get("style") if colours.get("own") else None
        return ViewSettings(
            thickness_ns=self.thickness_spin.value(),
            step_ns=self.step_spin.value(),
            method=finish.method,
            max_distance_spacings=finish.max_distance_spacings,
            smooth_x_m=finish.smooth_x_m,
            smooth_y_m=finish.smooth_y_m,
            radius_m=radius_m,
            palette=self.palette_combo.currentText(),
            stretch=self.stretch_combo.currentText(),
            coverage=self.coverage_check.isChecked(),
            colours="own" if colours.get("own") else "nsgeo",
            style=style if isinstance(style, str) else None,
        )

    def apply_view(self, view: ViewSettings, *, spacing_m: float) -> None:
        """The inverse of `view_settings()`: write `view`'s fields back onto
        their widgets, signals blocked throughout. The Interpolation panel
        takes `view.finish`; `view.radius_m` is a 0.2.0 compatibility field
        and is ignored (interpolation spec §8). `spacing_m` -- the grid's
        spacing NOW, which `restore_cube` reads before the grid combo has
        moved -- is what the panel's metres label multiplies by.

        `thickness_spin`/`step_spin`/`stretch_combo`/`palette_combo`/
        `coverage_check` are wired straight to `refresh_slice()`,
        unconditionally -- unlike the Source combos, which check
        `self._updating` themselves -- so setting all of them without
        blocking would fire that many redundant redraws before
        `restore_cube`'s own single `prepare()` produces the real
        picture. `grid_finish` announces nothing on `set_value` (it blocks its
        own widgets), so this method is a complete, self-contained inverse
        of `view_settings()` regardless of what a future caller does after it.

        `palette` and `stretch` are each set only if currently offered --
        both are non-editable combos, and Qt's `setCurrentText` on one is
        a silent no-op for a value not among its items (fix round 1,
        Minor: the same failure class Ruling AK's `restore_cube` check
        refuses loudly for the three Source combos; `stretch_combo`'s own
        two items are fixed today, so this is a defensive match for that
        method's own membership check rather than a reachable bug yet).
        `palette_combo` specifically still lists whatever polarity the
        PREVIOUS source prepared under, since this runs before
        `restore_cube` even sets the three source combos -- `restore_cube`
        stashes the palette in `_pending_palette` for `_on_prepared` to
        try again once the new source's own polarity is known (see that
        field's own docstring); neither combo's mismatch raises here,
        since `view` is display-only and a display field silently keeping
        its prior value is not the "different picture under this cube's
        name" failure Ruling AK's Source-combo check exists to prevent.
        """
        widgets = (
            self.thickness_spin,
            self.step_spin,
            self.palette_combo,
            self.stretch_combo,
            self.coverage_check,
        )
        for widget in widgets:
            widget.blockSignals(True)
        try:
            self.thickness_spin.setValue(view.thickness_ns)
            self.step_spin.setValue(view.step_ns)
            self.grid_finish.set_value(view.finish)
            self.grid_finish.set_spacing(spacing_m if spacing_m > 0 else None)
            palette_names = [
                self.palette_combo.itemText(i) for i in range(self.palette_combo.count())
            ]
            if view.palette in palette_names:
                self.palette_combo.setCurrentText(view.palette)
            stretch_names = [
                self.stretch_combo.itemText(i) for i in range(self.stretch_combo.count())
            ]
            if view.stretch in stretch_names:
                self.stretch_combo.setCurrentText(view.stretch)
            self.coverage_check.setChecked(view.coverage)
            # #180: a record from before the colours were kept leaves them be.
            if view.colours is not None and self.session.is_open:
                self.session.slice_choices.set_slice_colours(
                    "grid", own=view.colours == "own", style=view.style
                )
        finally:
            for widget in widgets:
                widget.blockSignals(False)
        self._sync_colours()

    def restore_cube(self, cube_id: str) -> None:
        """Bring every control back to the state that produced `cube_id`'s
        saved cube (`session.site.cubes[cube_id]`, read through
        `recipe_from_record`), then re-prepare.

        Guards its whole body -- this runs from `_on_cube_changed`, a slot
        on `currentTextChanged`, and is itself a public entry point -- and
        reports a refused record (`recipe_from_record`'s `ValueError` for
        a field that is PRESENT and wrong, an unknown `cube_id`, or a
        grid/preset/transform this site no longer has -- see the next
        paragraph) through `error`/`source_status`, exactly as `prepare()`
        already reports Ruling 2's preset-transform conflict: a
        caller-visible refusal, not a `_log` only a developer would ever
        see. Fix round 1, Minor: the refusal also resets `cube_combo`
        itself to "(unsaved)" -- `currentTextChanged` does not re-fire for
        the same text, so without this a user could not even retry a
        refused selection without picking something else first.

        Fix round 1, Ruling AK: `grid_combo`/`preset_combo`/
        `transform_combo` are all non-editable, and Qt's `setCurrentText`
        on a non-editable combo silently does nothing when the text is
        not among its items -- a preset renamed or a grid removed since
        this cube was saved would otherwise leave the PREVIOUS selection
        in place, `prepare()` would go on to succeed against it, and both
        the status line and `cube_combo` would keep naming this cube over
        a different picture. Checked with `findText` for all three,
        together, BEFORE any widget is touched, so a refusal names every
        missing field at once and leaves the dock entirely as it was
        (partial restore is not an acceptable middle ground here: a user
        can act on "preset 'x' no longer exists", not on a picture that
        is quietly wrong).

        `_updating` is raised around every widget this sets: the three
        Source combos are already gated on it (`_on_source_changed`), and
        so is `_mark_cube_unsaved` -- without this, restoring a cube would
        immediately fall back to "(unsaved)" the moment it set the very
        combos and Resolution spins it just restored. `apply_view` (called
        first, per the brief's own ordering: it is what the Display/
        Position widgets need before anything else touches them) blocks
        signals on top of that for the widgets `_updating` alone does not
        cover.

        `_last_grid_id`/`_dz_z_seeded_for` are updated to the restored
        grid so a later, unrelated Source change does not read this as a
        genuine grid change and silently widen `_included` back to every
        line on the grid, or re-seed Resolution from the grid's generic
        defaults (`_sync_included`'s job, for a transition this is not).

        An old record names no line list, and `recipe_from_record` reads
        both a missing key and an empty list as `()`. An empty set is no
        choice (#74: the remembered record already says every line, D4, and
        the line chooser no longer lets OK through with nothing ticked), so
        it restores every line on the grid as a default, the way
        `_restore_remembered_source` reads one.

        `recipe.resolution`/`recipe.view` being `None` leaves the
        corresponding widgets exactly where they were -- `CubeRecipe`'s
        own contract for an old-format record.

        What the restore changed on the way -- a range moved onto the clock its
        preset is on now (spec §4: a record from before the time-zero clock, or
        a preset that has gained or lost Time zero since the save), lines left
        out because they moved grid -- is said as ⓘ notes in Warnings, not
        toasts (spec §8). The range reaches the engine through one settle
        sequence, shift then clamp then push (spec §3, `_settle_z`), and a
        restore whose preparation waits for a site task owes its resolution
        rather than applying it to the grid still prepared (#200).
        """
        try:
            record = self.session.site.cubes[cube_id]
            recipe = recipe_from_record(record)
            transform_text = (
                "none" if recipe.choice.transform == NO_TRANSFORM else recipe.choice.transform
            )
            # Fix round 1, Ruling AK: checked -- and refused BEFORE any
            # widget is touched -- rather than handed straight to
            # `setCurrentText`. All three combos are non-editable, and Qt
            # makes `setCurrentText` on a non-editable combo a silent
            # no-op when the text is not among its items: a preset
            # renamed or a grid removed since the cube was saved would
            # otherwise leave the PREVIOUS selection in place, `prepare()`
            # would go on to succeed against it, and the status line and
            # `cube_combo` would both go on claiming this cube's name over
            # a different picture. Missing lines are already named
            # individually by `set_source` through `_report`; a missing
            # grid/preset/transform deserves the same treatment, not a
            # silent substitution -- `recipe_from_record`'s own docstring
            # names exactly this as the one failure a reproducibility
            # feature must not have. Checked here, together, so a refusal
            # names every field that is missing, not just the first.
            # The transform combo is looked up by id, not by the title it shows.
            missing = [
                f"{label} {text!r}"
                for label, offered, text in (
                    (
                        "grid",
                        self.grid_combo.findText(recipe.choice.grid_id) >= 0,
                        recipe.choice.grid_id,
                    ),
                    (
                        "preset",
                        self.preset_combo.findText(recipe.choice.preset) >= 0,
                        recipe.choice.preset,
                    ),
                    ("transform", transform_text in self.transform_combo.values(), transform_text),
                )
                if not offered
            ]
            if missing:
                raise ValueError(
                    f"cube {cube_id!r} refers to {', '.join(missing)}, "
                    "no longer present in this site"
                )
            # Spec §8: the notes are this restore's; the last one's are gone
            # (shown again below, with the refusal cleared).
            self._grid_notes = []
            self._updating += 1
            try:
                if recipe.view is not None:
                    self.apply_view(
                        recipe.view,
                        spacing_m=self.session.grid(recipe.choice.grid_id).default_spacing,
                    )
                self._pending_palette = recipe.view.palette if recipe.view is not None else None
                # Spec §4: a record with no clock is from before #97, so radar.
                saved = recipe.time_base or TIME_BASE_RADAR
                now = time_base_of(self._live_preset_steps(recipe.choice.preset))
                self._pending_z_shift = (
                    OwedShift(now, cube_id, recipe.choice.preset, recipe.time_base is not None)
                    if now != saved
                    else None
                )
                # A line moved to another grid since the cube was saved is left
                # out: its key still names a line, but it is no longer this
                # grid's, and `set_source` would refuse it anyway (line
                # editing spec §4.5). A key no longer in the site stays, for
                # `set_source` to name.
                moved = [
                    k
                    for k in recipe.choice.line_keys
                    if k in self.session.keys()  # noqa: SIM118 -- SiteSession.keys()
                    and getattr(self.session.line_for_key(k).placement, "grid_id", None)
                    not in (None, recipe.choice.grid_id)
                ]
                kept_keys = tuple(k for k in recipe.choice.line_keys if k not in moved)
                self._included = kept_keys
                self._included_is_default = False
                if not kept_keys:
                    self._included = self._default_included(recipe.choice.grid_id)
                    self._included_is_default = True
                self._last_grid_id = recipe.choice.grid_id
                self._dz_z_seeded_for = recipe.choice.grid_id
                self.grid_combo.setCurrentText(recipe.choice.grid_id)
                self.preset_combo.setCurrentText(recipe.choice.preset)
                self.transform_combo.set_value(transform_text)
                # The cube's grid's floor, as a grid change sets it, whether
                # or not the record has a resolution (spec 6.1).
                self._set_cell_floor(recipe.choice.grid_id)
                # As `_seed_dz_z_defaults` reads it: the first included line still
                # in the site. A key no longer there is `set_source`'s to name.
                live = set(self.session.keys())
                first = next((k for k in self._included if k in live), None)
                if first is not None:
                    site_scope.set_dz_floor(self, self.session.line_for_key(first).header.dt_ns)
                if recipe.resolution is not None:
                    self.cell_spin.setValue(recipe.resolution.cell)
                    self.dz_spin.setValue(recipe.resolution.dz_ns)
                    self.z0_spin.setValue(recipe.resolution.t0_ns)
                    self.z1_spin.setValue(recipe.resolution.t1_ns)
                # `apply_view` was given the grid's spacing before the combo
                # moved; the metres beside the panel are refreshed here, once
                # the grid is selected.
                self.grid_finish.set_spacing(self._grid_spacing())
            finally:
                self._updating -= 1
            # M12 spec 4.2 (controller ruling T2-b): picking a saved cube is
            # a user choice, so its preset and lines become this grid's
            # remembered source. `restore_cube` is reached only from
            # `_on_cube_changed`, which returns early under `_updating`, so
            # no automatic path (opening a site) remembers through here. A
            # record with no `lines` key names no line list: it is remembered
            # as every line, not as an empty choice (final review D4).
            self._remember_source(every_line="lines" not in record)
            # #71: so are its resolution settings, as that grid's own. The
            # finish is read off the panel, which `apply_view` set.
            remembered: dict[str, float | str] = {}
            if recipe.resolution is not None:
                remembered.update(
                    cell=recipe.resolution.cell,
                    dz_ns=recipe.resolution.dz_ns,
                    t0_ns=recipe.resolution.t0_ns,
                    t1_ns=recipe.resolution.t1_ns,
                )
            if recipe.view is not None:
                finish = self.grid_finish.value()
                remembered.update(
                    method=finish.method,
                    max_distance_spacings=finish.max_distance_spacings,
                    smooth_x_m=finish.smooth_x_m,
                    smooth_y_m=finish.smooth_y_m,
                )
            if remembered:
                self.session.slice_choices.remember_slice_resolution(
                    recipe.choice.grid_id, **remembered
                )
            self._update_included_label()
            # A refusal belonged to the grid that was showing.
            self._grid_refusal = None
            self.show_warnings()
            # Prepared first, so the apply below is checked against the cube's
            # own grid (`set_source` has already moved the engine's choice),
            # not the one the restore left: its level limit and frame cap are
            # that grid's. The spin restores above armed the debounce: stop
            # it so set_source's nested cancel loop cannot fire an apply
            # against the old grid.
            self._debounce.stop()
            self.prepare()
            deferred = self._grid_prepare_pending
            if deferred:
                # #200: R-P5 owes the preparation (a site task is still live),
                # so the engine still holds the grid that was showing, and an
                # apply now would be checked against that grid's level limit
                # and frame cap. The resolution is owed instead:
                # `_run_pending_grid_prepare` settles and pushes it once the
                # cube's grid is prepared, as it does for a grid opened from
                # the site list in the same window (#70).
                self._resolution_owed = True
                self._debounce.stop()
            elif self._pending_z_shift or not self.engine.is_running:
                # Nothing is pushed before an owed shift is applied (spec §3):
                # a running preparation's `_on_prepared` settles and pushes it,
                # and with none running `_settle_and_push` below is the one push.
                self._debounce.stop()
            else:
                self.flush_debounce()
            # Fix round 1, Minor: `prepare()` is a no-op (its own guard)
            # when the computed choice already equals `engine.choice` and
            # the preset's live steps still match -- reachable by
            # restoring a cube, changing only e.g. the cell size, then
            # reselecting the SAME cube from the combo. Without this, a
            # `_pending_palette` stashed just above would sit unconsumed
            # until some LATER, unrelated preparation's `_on_prepared`
            # fires and applies a palette that restore no longer has
            # anything to do with -- exactly the staleness this field's
            # own docstring otherwise claims cannot happen.
            if not self.engine.is_running and not deferred:
                # No preparation is coming. If the engine already holds this
                # source (the usual case: the restored source was the
                # remembered one), the range is settled and pushed here. A
                # preparation still owed (R-P5, #200) is coming: its
                # `_on_prepared` applies the palette, and
                # `_run_pending_grid_prepare` settles and pushes the range.
                self._pending_palette = None
                self._settle_and_push()
            if moved:
                labels = ", ".join(
                    self.session.line_for_key(k).placement.label or Path(k).stem for k in moved
                )
                self._add_grid_note(
                    f"cube {cube_id!r}: {len(moved)} line(s) moved to another grid "
                    f"since it was saved and were left out: {labels}"
                )
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            message = f"could not restore cube {cube_id!r}: {exc}"
            self.source_status.setText(message)
            self.error.emit(message)
            # The combo leaves the cube it named just below, so that cube's
            # notes go too, whether the restore was refused at its checks or
            # failed past them (review I2-1).
            self._grid_notes = []
            self.show_warnings()
            # Fix round 1, Minor: a refused restore must not leave
            # `cube_combo` naming a cube the dock did not actually
            # restore -- `currentTextChanged` does not re-fire for the
            # same text, so without this the user could not even retry
            # the same (still-broken) selection without picking something
            # else first. `_updating` because this IS a widget set that
            # must not itself read as a fresh choice.
            self._updating += 1
            try:
                self.cube_combo.setCurrentText("(unsaved)")
            finally:
                self._updating -= 1

    # ---- Position/Resolution/Display -------------------------------------
    def _seed_resolution_defaults(self, grid_id: str | None) -> None:
        """Re-seed `cell_spin` and the Interpolation panel from the grid that was just
        selected -- called only from `_sync_included`'s grid-changed
        branch (or, for a grid change made while the site showed, from
        `_resume_grid`, #71), so an unrelated session signal never
        overwrites a value the user picked for the grid that is still selected. Spec 4's "no
        smaller than the trace spacing, no larger than half the line
        spacing", and #81's default cell and the interpolation defaults -- both
        need only the grid itself. `dz_spin`/`z0_spin`/`z1_spin` are seeded
        separately, by `_seed_dz_z_defaults`: see its own docstring for
        why a grid change is not the only moment that needs to try them.
        """
        if grid_id is None or not self.session.is_open or self._scope == "site":
            # #71: in Whole site the spins are the site's. The seed is owed,
            # and `_resume_grid` runs it on the way back to This grid.
            return
        try:
            grid = self.session.grid(grid_id)
        except KeyError:
            return
        # #71: a seed, not an edit, so nothing here is remembered.
        self._seeding += 1
        try:
            # The floor is raised BEFORE the value is set, so the seeded
            # value is clamped into the affordable range rather than sitting
            # below a minimum that arrives afterwards. On any ordinary grid
            # `smallest_safe_cell` is well under the spin's own 0.01 m and
            # this changes nothing; it only bites where the arithmetic really
            # does run away (walkthrough round 2, W7).
            floor = self._set_cell_floor(grid_id)
            self.cell_spin.setValue(default_cell(grid.default_spacing, floor))
            # Quiet: a seed is not an edit, and a grid change re-prepares and
            # `refresh_slice` reads the panel live, so no debounce either.
            self.grid_finish.set_value(SliceFinish())
            self.grid_finish.set_spacing(self._grid_spacing())
            self._seed_dz_z_defaults(grid_id)
            # Last, so what the user chose for this grid wins over its seed
            # (#71), and the cell lands above the floor just raised.
            self._restore_remembered_resolution(grid_id)
        finally:
            self._seeding -= 1

    def _set_cell_floor(self, grid_id: str) -> float:
        """Raise `cell_spin`'s minimum to the finest cell `grid_id` can afford
        (walkthrough round 2, W7). The box only: a remembered resolution or a
        cube record is never changed, so a floor that moves back lets it return."""
        grid = self.session.grid(grid_id)
        floor = max(0.01, smallest_safe_cell(grid.size_x, grid.size_y))
        self.cell_spin.setMinimum(floor)
        return floor

    def _seed_dz_z_defaults(self, grid_id: str | None) -> None:
        """Re-seed `dz_spin`/`z0_spin`/`z1_spin` from `grid_id`'s first
        included line's own header, at most once per grid.

        These three need a LINE, not just a grid -- there is no such
        thing as a grid's own native sample interval -- and `plugin.py`
        builds this dock before any site exists: new site, then add a
        grid, then import lines under it is the ORDINARY flow, not an
        edge case, and it fires `grids_changed` (which is when
        `_seed_resolution_defaults` runs) before any line exists to read.
        Seeding these only from the grid-changed branch left them stuck
        at their generic fallback construction-time values
        (`dz=1.0, z0=0.0, z1=100.0`) forever in that flow -- which not
        only states the wrong numbers, it silently asks for two-way times
        `plan_line` cannot cover: `z0=0.0` on a line whose own recording
        starts at a negative `position_ns` (as real SIR-4000 files do)
        raises `CoverageError` the moment anything tries to slice it.
        `_sync_included` therefore also retries this from its "still
        default" branch. `_dz_z_seeded_for` is what keeps a retry from
        re-running once it has genuinely succeeded for this grid: without
        it, every `rebuild_source()` (an unrelated `presets_changed`,
        say) would re-seed over a value the user has since changed by
        hand.

        In Whole site the spins are the site's (#71), so the seed stays owed,
        `_dz_z_seeded_for` unmarked, and `_resume_grid` retries it.
        """
        if self._scope == "site":
            return
        included = self._default_included(grid_id)
        if not included:
            # No line, no interval (spec 3.2): back to the generic minimum, so
            # an earlier grid's or site's floor neither binds dz nor puts
            # "(sample interval)" beside it.
            site_scope.set_dz_floor(self, GENERIC_DZ_MIN)
            return
        if self._dz_z_seeded_for == grid_id:
            return
        header = self.session.line_for_key(included[0]).header
        # #71: a seed, not an edit (see `_seed_resolution_defaults`).
        self._seeding += 1
        try:
            # One sample per arrow click, on all three of the time spins: on
            # a time axis nothing else is a meaningful increment, and Qt's
            # 1.0 ns default was five samples at this repo's own sampling
            # (walkthrough round 2, W7).
            for _spin in (self.dz_spin, self.z0_spin, self.z1_spin):
                _spin.setSingleStep(header.dt_ns)
            # #177: dz cannot go below the sample interval, before it is set.
            site_scope.set_dz_floor(self, header.dt_ns)
            self.dz_spin.setValue(header.dt_ns)
            self.z0_spin.setValue(header.position_ns)
            self.z1_spin.setValue(header.position_ns + (header.n_samples - 1) * header.dt_ns)
            self._dz_z_seeded_for = grid_id
            # This seed can run long after the grid change (the lines
            # arrived later), so it must not overwrite a remembered value.
            self._restore_remembered_resolution(grid_id)
        finally:
            self._seeding -= 1

    def _restore_remembered_resolution(self, grid_id: str | None) -> None:
        """Set what the user chose for `grid_id`'s resolution the last time
        (#71) onto the spins. A restore, not a choice: run inside `_seeding`,
        so nothing is remembered, and only after the seeds, so a seed never
        overwrites it. The four geometry spins emit as a seed does, which is
        how the values reach the engine (the debounce, or the owed apply on
        a switch from the site, #70). The finish is set quietly, as its seed
        is: `refresh_slice` reads it live. Laid over the defaults field by
        field, so a 0.2.0 record's `radius_spacings` (or a damaged field) is
        ignored and the rest still restores (interpolation spec §8).

        A remembered cell below the grid's floor is clamped up by the spin
        itself; a remembered z range is clamped to the prepared lines later,
        by `_clamp_z_to_prepared`. Neither clamp touches the record, so a
        freed range comes back on the next grid change or reopen.

        Never in Whole site, whose spins these are meanwhile: both seeds
        that call this wait for This grid there (#71)."""
        if not grid_id or not self.session.is_open or self._scope == "site":
            return
        remembered = self.session.slice_choices.slice_resolution(grid_id)
        if not remembered:
            return
        self._seeding += 1
        try:
            for field, spin in (
                ("cell", self.cell_spin),
                ("dz_ns", self.dz_spin),
                ("t0_ns", self.z0_spin),
                ("t1_ns", self.z1_spin),
            ):
                if field in remembered:
                    spin.setValue(remembered[field])
            self.grid_finish.set_value(SliceFinish().updated(remembered))
            self.grid_finish.set_spacing(self._grid_spacing())
        finally:
            self._seeding -= 1

    def _on_resolution_edited(self, field: str, value: float) -> None:
        """One of the four Resolution spins moved: remember the user's value
        for the grid it was set on (#71). Each field on its own, so changing
        the cell does not freeze a z range that was only ever seeded.

        Seeds and restores emit `valueChanged` too; `_seeding` and
        `_updating` (a cube restore, a clamp) are what tell them apart.

        In Whole site the four geometry spins are the site's, so the value is
        the site's own (#71), and from the record `SiteScope.seed_z` clamps a
        remembered dz/z0/z1 rather than re-seeding it. This guarded slot
        replaces the unguarded `SiteScope._note_z_edit` (#75). The site seeds
        and restores with signals blocked, so only a user's edit gets here."""
        try:
            if self._updating or self._seeding:
                return
            if self._scope == "site":
                # This grid's Interpolation panel is hidden in the site; the
                # site's own is `SiteScope._on_finish_edited`'s.
                if not self.session.is_open:
                    return
                if field == "cell":
                    self.fill_picture.unlatch()
                edited = self._edited_fields(
                    field, value, self.session.slice_choices.site_resolution()
                )
                self.session.slice_choices.remember_site_resolution(**edited)
                return
            grid_id = self.grid_combo.currentText()
            if not grid_id or not self.session.is_open:
                return
            if field == "cell":
                self.fill_picture.unlatch()
            edited = self._edited_fields(
                field, value, self.session.slice_choices.slice_resolution(grid_id)
            )
            self.session.slice_choices.remember_slice_resolution(grid_id, **edited)
        except Exception as exc:  # noqa: BLE001 -- a slot on valueChanged
            _log(f"could not remember the slice resolution: {exc}")

    def _edited_fields(
        self, field: str, value: float, remembered: dict[str, float | str]
    ) -> dict[str, float]:
        """What one edit remembers: `field`, and for a z bound, sometimes the
        other bound as shown (Ruling 15, #71).

        After the empty-range fallback (Review Focus 1) the spins show the
        data's range while the record keeps a range past it. An edit to the
        other end is made against the range shown, so pairing it with the
        remembered end would store t1 <= t0: the next restore would fall
        back again, losing the edit, and a reopen would drop the pair as
        damaged. So when the record holds the other end and the pair would
        be empty, the other end's shown value is remembered too. A clamp
        that left the pair usable keeps the remembered end, as before."""
        fields = {field: value}
        others = {"t0_ns": ("t1_ns", self.z1_spin), "t1_ns": ("t0_ns", self.z0_spin)}
        if field in others:
            other, spin = others[field]
            if other in remembered:
                pair = {field: value, other: float(remembered[other])}
                if pair["t1_ns"] <= pair["t0_ns"]:
                    fields[other] = spin.value()
        return fields

    def _refill_palette_combo(self) -> None:
        """Spec 8's rule made concrete: only tables that suit the
        source's actual polarity are ever offered, defaulting to the one
        named for that polarity rather than preserving whatever the combo
        happened to show for a differently-polarised source before.

        Fix round 1, M2: signals blocked around the refill. Unblocked,
        `currentTextChanged` -- wired to `refresh_slice()` -- fires once
        going from empty to whatever Qt auto-selects as the first item
        (itself, on the very first call, an "unknown colormap ''" error
        logged from `refresh_slice()`'s own broad guard) and again if
        `setCurrentText(default)` picks something else, each a spurious
        full rebuild on top of the one `_on_prepared()` already calls
        explicitly right after this returns.
        """
        unipolar = self.engine.output_unipolar
        names = colormap_names(unipolar=unipolar)
        default = "amp_black_high" if unipolar else DEFAULT_COLORMAP
        self.palette_combo.blockSignals(True)
        try:
            self.palette_combo.clear()
            self.palette_combo.addItems(names)
            if default in names:
                self.palette_combo.setCurrentText(default)
        finally:
            self.palette_combo.blockSignals(False)

    def current_window(self) -> SliceWindow | None:
        z = self.engine.z
        if z is None:
            return None
        top_ns = z.t0_ns + self.slice_slider.value() * z.dz_ns
        k0, k1 = z.level_range(top_ns, max(z.dz_ns, self.thickness_spin.value()))
        return SliceWindow(k0, k1)

    def current_frame(self) -> CubeFrame | None:
        """The frame `current_values()` is drawn on: the engine's, except while a
        new cell's fill is still being worked out (#193)."""
        if self._values is not None and self._shown_frame is not None:
            return self._shown_frame
        return self.engine.frame

    def current_values(self) -> np.ndarray | None:
        return self._values

    def _grid_spacing(self) -> float | None:
        """The selected grid's line spacing, or None with no grid."""
        grid_id = self.grid_combo.currentText()
        if not grid_id or not self.session.is_open:
            return None
        try:
            return self.session.grid(grid_id).default_spacing
        except KeyError:
            return None

    def _finish_moved(self) -> bool:
        """Whether the finish, in metres, differs from the last draw's: a
        spacing edit moves it without touching the panel. False when there is
        no draw to compare with, no source to measure against, or a spacing
        that is no distance (a hand-edited survey's <= 0, which
        `SliceFinish.in_metres` refuses with ValueError)."""
        if self._drawn_finish is None:
            return False
        try:
            return self.engine.finish_settings(self.grid_finish.value()) != self._drawn_finish
        except (RuntimeError, KeyError, ValueError):
            return False

    def slice_finish(self) -> SliceFinish:
        """This grid's Interpolation settings, as the panel shows them now."""
        return self.grid_finish.value()

    def _on_finish_edited(self, field: str, value: float | str) -> None:
        """The Interpolation panel was edited by hand: remember the value for
        the grid it was set on (#71), refresh the metres label and start the
        redraw. A seed or restore never reaches here (the panel's `set_value`
        announces nothing), but `_updating` and `_seeding` are checked as
        `_on_resolution_edited` does, for a restore that sets other widgets
        around it. Guarded: a raising receiver of `FinishPanel.edited` is
        reported by PyQt's unraisable hook, not by the panel's own guard."""
        try:
            self.grid_finish.set_spacing(self._grid_spacing())
            if not (self._updating or self._seeding or self._scope == "site"):
                if field in ("method", "max_distance_spacings"):
                    self.fill_picture.unlatch()
                grid_id = self.grid_combo.currentText()
                if grid_id and self.session.is_open:
                    self.session.slice_choices.remember_slice_resolution(grid_id, **{field: value})
            if field == "method":
                self._update_included_label()  # the weights it counts follow the method (#148)
            self._finish_debounce.start()
        except Exception as exc:  # noqa: BLE001 -- a slot on `FinishPanel.edited`
            _log(f"could not remember the interpolation setting: {exc}")

    def _on_finish_timeout(self) -> None:
        try:
            self.refresh_slice()
        except Exception as exc:  # noqa: BLE001 -- a QTimer.timeout slot
            _log(f"could not redraw after an interpolation edit: {exc}")

    def _step_levels(self, z: Any) -> int:
        """`step_spin`'s nanoseconds, in levels of `z` -- at least 1, so a
        step spin box smaller than `dz_ns` still advances by something
        rather than stalling `step_slice`/the readout's index forever."""
        return window_levels(self.thickness_spin.value(), self.step_spin.value(), z.dz_ns)[1]

    def thickness_step_levels(self) -> tuple[int, int]:
        """`(thickness_levels, step_levels)`, in levels of the current z
        axis -- the same rounding rule `current_window()` and
        `_step_levels()` already apply, exposed here so Task 6's export
        (`plugin.py`) derives them once, the same way, rather than
        re-deriving the formula and risking a mismatch between what the
        dock is currently showing and what a GeoTIFF actually gets."""
        if self._scope == "site":
            site_z = self.site_engine.site_z
            if site_z is None:
                raise RuntimeError("no site geometry: prepare the grids and set a resolution")
            return site_scope.levels(site_z, self.thickness_spin.value(), self.step_spin.value())
        z = self.engine.z
        if z is None:
            raise RuntimeError("no slice geometry: choose a source and a resolution first")
        return window_levels(self.thickness_spin.value(), self.step_spin.value(), z.dz_ns)

    def step_slice(self, delta: int) -> None:
        """Move the slider by `delta` STEPS, not levels -- the unit a
        person navigating overlapping slices actually thinks in."""
        z = self.site_engine.site_z if self._scope == "site" else self.engine.z
        step_levels = self._step_levels(z) if z is not None else 1
        target = self.slice_slider.value() + delta * step_levels
        target = max(self.slice_slider.minimum(), min(self.slice_slider.maximum(), target))
        self.slice_slider.setValue(target)

    @property
    def finish_debounce_ms(self) -> int:
        """The pause, in ms, an Interpolation edit waits before it redraws: This grid's own,
        and the Whole site's too (`SiteScope.finish_debounce`)."""
        return int(self._finish_debounce.interval())

    def flush_debounce(self) -> None:
        """Apply a pending Resolution change immediately. Used by tests,
        and by anything else that needs the current geometry right now
        rather than up to 120 ms from now."""
        self._debounce.stop()
        self._apply_resolution()

    def _apply_resolution(self) -> None:
        try:
            if self._scope == "site":
                self._apply_site_resolution()
                return
            if self._resolution_owed:
                # #70: the engine still holds the grid that was left, and the
                # owed apply after `prepare()` reads these same spins, so
                # applying them to it now would only draw B's settings onto
                # A's lines (a spurious "does not cover" error).
                return
            # What is refused is decided afresh by this apply.
            self._grid_refusal = None
            choice = self.engine.choice
            previous_time: float | None = None
            old_z = self.engine.z
            if self._pending_top_ns is not None:
                # #70: a carried-over time wins over the slider, which reads
                # on the axis of a grid This grid has just left.
                previous_time = self._pending_top_ns
            elif old_z is not None:
                previous_time = old_z.t0_ns + self.slice_slider.value() * old_z.dz_ns
            try:
                resolution = Resolution(
                    cell=self.cell_spin.value(),
                    dz_ns=self.dz_spin.value(),
                    t0_ns=self.z0_spin.value(),
                    t1_ns=self.z1_spin.value(),
                )
            except ValueError as exc:
                # __post_init__'s own validation (e.g. z1 <= z0) -- a
                # refusal the user can read, not a crash from a QTimer slot.
                self.show_warnings()
                self.error.emit(str(exc))
                return
            # Defence in depth behind `cell_spin`'s own floor: a
            # `Resolution` can also arrive from a saved cube record
            # (`restore_cube`), which never passed through this spin box
            # and may have been written against a different grid.
            # Refused rather than warned-and-allowed: spec 7.4's
            # "warn, do not hard-cap" is about MEMORY BUDGETS, where the
            # fallback is to degrade to streaming. There is no degraded
            # mode for a frame this size -- the per-slice array alone is
            # what cannot be allocated -- so the honest answer is to say
            # so, and to say what would work.
            grid_now = self.session.grid(choice.grid_id) if choice is not None else None
            if grid_now is not None:
                cells = frame_cells(grid_now.size_x, grid_now.size_y, resolution.cell)
                if cells > MAX_FRAME_CELLS:
                    safe = smallest_safe_cell(grid_now.size_x, grid_now.size_y)
                    frame = self.engine.frame
                    still = f" Still showing {frame.cell:g} m." if frame is not None else ""
                    self._grid_refusal = (
                        f"Cell {resolution.cell:g} m refused: grid {grid_now.id} would be "
                        f"{cells:,} cells, too many to draw.{still} "
                        f"Use {safe:g} m or coarser."
                    )
                    self.show_warnings()
                    return
            self._grid_refusal = None
            try:
                self.engine.set_resolution(resolution)
            except TooManyLevels as exc:
                # #177: refused before the engine stored anything, so the map
                # stays as it was. The reason stands in Warnings, not a toast.
                self._grid_refusal = str(exc)
                self.show_warnings()
                return
            self.show_warnings()
            # Keyed on `(n_levels, choice, mode, finish settings)` -- see
            # `_stretch_key` -- and a geometry change can only have moved
            # `n_levels` (the axis it is measured against changed), so there
            # is no cheaper way to know the old stretch is still good.
            self._drop_stretch()
            # `engine.estimate.cube_bytes` depends on `frame`/`z`, both of
            # which `set_resolution` may just have moved.
            self._update_resident_check_label()
            new_z = self.engine.z
            nz = new_z.nz if new_z is not None else 1
            # Fix round 1, M3: blocked. `setRange` and `setValue` can each
            # emit `valueChanged` -- wired to `refresh_slice()` -- on top
            # of the explicit call below; a `dz`/`z0`/`z1` change (unlike
            # a cell-only change) generally moves the slider's own clamped
            # value, so this was invisible to a debounce test that only
            # ever varies `cell_spin`.
            if new_z is not None:
                # Placed below: consumed, so it cannot override a later change.
                self._pending_top_ns = None
            self.slice_slider.blockSignals(True)
            try:
                self.slice_slider.setRange(0, max(0, nz - 1))
                if new_z is not None and previous_time is not None:
                    nearest = int(round((previous_time - new_z.t0_ns) / new_z.dz_ns))
                    self.slice_slider.setValue(max(0, min(new_z.nz - 1, nearest)))
            finally:
                self.slice_slider.blockSignals(False)
            self.refresh_slice()
        except Exception as exc:  # noqa: BLE001 -- a QTimer.timeout slot
            # A refusal shown for the last apply is not this apply's: one place.
            self.show_warnings()
            self.error.emit(str(exc))

    def refresh_slice(self) -> None:
        if self._scope == "site":
            self._site.schedule_refresh()  # ruling T3-g; This grid is not coalesced
            return
        try:
            window = self.current_window()
            if window is None or not self.engine.is_prepared:
                self._end_refine()
                self._stop_fill_work()
                self.show_refine()
                self._values = None
                self._clear_shown()
                # Fix round 1, Important 4: emitted here too. `set_source`
                # empties the engine's lines SYNCHRONOUSLY, before any
                # re-preparation even starts, so this is the only path
                # that can tell `MapDrawing.on_slice_changed` to `clear()`
                # the map for a source that just stopped being prepared --
                # without it the map kept showing the PREVIOUS source's
                # slice, indefinitely if the new one never prepares.
                self.slice_changed.emit()
                self.window_cleared.emit()
                return
            values, coverage = self.engine.slice_at(window)
            finish = self.grid_finish.value()
            drawn = self.engine.finish_settings(finish)
            if self.coverage_check.isChecked():
                shown = coverage.astype(float)
                shown[coverage == 0] = np.nan
                self._grid_refine.finished(stop=finish.method != "min_curvature")
            else:
                maybe = self._finished(values, coverage, finish, window)
                if maybe is None:
                    # The fill is being worked out (or was cancelled): the map
                    # keeps its picture, and the flow draws when it lands (#193).
                    self.show_refine()
                    return
                if self._waits_for_stretch(window, finish):
                    # The picture stays, with the values it was coloured for,
                    # and the landing draws (#236, the owner's choice (B)).
                    self.show_refine()
                    return
                shown = maybe
                # A preview is a drawn array too: Cancel goes back to it (#193).
                self._record_picture(finish)
            self._values = shown
            self._shown_frame = self.engine.frame
            self._window = window
            self._stretch_awaited = None
            self._update_readout(window)
            lo_ns, hi_ns = window_times_ns(self.engine.z, window)
            self.window_changed.emit(lo_ns, hi_ns)
            self.show_refine()
            # Recorded only once the draw succeeded, and by a coverage draw
            # too (#72): `rebuild_source` redraws when the finish in metres
            # differs from this, so a value left over from an earlier draw
            # redrew the coverage view on every session signal. Unticking
            # coverage redraws through its own toggle, at the finish then.
            self._drawn_finish = drawn
            self.slice_changed.emit()
            # After the map has drawn: its layer builds the frame's north-up
            # plan, which the line counts (#236: set before, it lagged a draw).
            self.status_label.setText(self._grid_status_text())
        except Exception as exc:  # noqa: BLE001 -- reached from slider slots; an
            # escape passes locally and aborts the CI container.
            # Fix round 1, M4: state reset here too, not just reported --
            # otherwise `current_values()`/`current_window()`/the readout
            # keep describing the tick before this one (e.g. an out-of-
            # range `z1` that a prepared line no longer covers), and a
            # message bar warning appears beside a map and readout that
            # both still claim the OLD window is what is on screen.
            #
            # Task 5: the profile band is exactly the same kind of stale
            # state -- left pointing at the tick before this one, on a
            # radargram that may not even cover it any more -- so it is
            # cleared here for the same reason `_values`/`_window` are,
            # not left to the brief's one call site alone.
            #
            # Cheap cluster (final review): `legend_label` too -- without
            # this it kept showing the PREVIOUS tick's number beside
            # "error: ...", the exact same stale-state failure `_values`/
            # `_window`/`readout` are already reset here to avoid. And no
            # preview stands, so no refine is owed (plan call 5).
            self._end_refine()
            self._stop_fill_work()
            self.show_refine()
            self._values = None
            self._clear_shown()
            self._window = None
            self.readout.setText(f"error: {exc}")
            self.legend_label.setText("")
            self.slice_changed.emit()
            self.window_cleared.emit()
            self.error.emit(str(exc))

    def _finished(
        self, values: np.ndarray, coverage: np.ndarray, finish: SliceFinish, window: SliceWindow
    ) -> np.ndarray | None:
        """The finished slice This grid draws (interpolation spec §7, plan
        call 5), or None when it is not drawn now (#193).

        A fill that is not held is worked out on the `nsgeo-fill` worker
        (`FillFlow`): a quick one is waited for and drawn in this call, a slow
        one answers None and the flow draws when it lands, so the map keeps its
        last picture meanwhile. A cancelled fill with no picture latches: nothing
        is started and nothing drawn until the cell or the interpolation changes.

        A draw that builds new weights or a new plan cancels a running refine
        first: it was made on the plan about to be dropped. A slow
        minimum-curvature slice is drawn as its kriging preview: a refine
        still running for another window is cancelled before the preview is
        computed, and the rest restarts, so this slice's solve starts once
        the depth rests. Anything else is drawn in full. A full
        minimum-curvature draw (a cache hit, or a solve inside the budget)
        leaves a running list alone, so the stretch windows queued behind a
        landed slice still land; another method's draw stops it
        (`RefineFlow`).

        The slice is hashed once, here, and its key passed on: a hash costs
        about 7 ms at a million cells, and a draw needs it two or three times.
        """
        flow = self.fill_flow
        self.fill_picture.check_owner(self.grid_combo.currentText())
        if not self.engine.fill_held(coverage, finish):
            if flow.latched:
                return None
            # A running refine list was made on the plan about to be dropped.
            self._grid_refine.before_draw(rebuilds=True)
            if not flow.request(
                self.engine.fill_key(finish),
                lambda: self._fill_jobs(coverage, finish, window),
                stretch_key=self._stretch_key(window, finish),
            ):
                return None
        curvature = finish.method == "min_curvature"
        key = solve_key(values) if curvature else None
        cached = self.engine.weights_cached(finish)
        self._grid_refine.before_draw(rebuilds=not cached)
        # Building the weights, or the plan and its preview, takes seconds at
        # a fine cell: say so (interpolation spec §7).
        waiting = contextlib.nullcontext() if cached else busy_cursor()
        with waiting:
            if key is not None and self.engine.finish_is_slow(values, coverage, finish, key=key):
                self._refine_slice = (values, coverage)
                self._refine_key = key
                self._grid_refine.previewed([(self.engine, key)])
                return self.engine.preview(values, coverage, finish)
            shown = self.engine.finish(values, coverage, finish, key=key)
        self._refine_slice = None
        self._grid_refine.finished(stop=not curvature)
        return shown

    def _fill_jobs(
        self, coverage: np.ndarray, finish: SliceFinish, window: SliceWindow
    ) -> list[Any]:
        """The fill for these cells, then the shared stretch measured over it
        when a shared stretch applies (#193). The fill job first: making it drops
        the held fill, and the stretch job reads the fill job's result. The
        stretch job is left out when the one held is for this very key, as the
        site's is (#236: a final one would be replaced by a provisional one)."""
        fill = self.engine.fill_job(coverage, finish)
        # The first north-up plan for this frame is built on the worker too (#193).
        fill.warm_north_up = True
        jobs: list[Any] = [fill]
        held = self._grid_refine.stretch
        current = held is not None and held[0] == self._stretch_key(window, finish)
        if self._shared_stretch_wanted() and not current:
            jobs.append(
                self.engine.stretch_job(window.n_levels, self._stretch_clip(), finish, fill=fill)
            )
        return jobs

    def _shared_stretch_wanted(self) -> bool:
        return (
            self.stretch_combo.currentText() != "this slice"
            and not self.own_colours_on()  # #180: no shared stretch to measure
            and not self.coverage_check.isChecked()
        )

    def _waits_for_stretch(self, window: SliceWindow, finish: SliceFinish) -> bool:
        """Whether this draw waits for its shared stretch with the picture kept
        (#236, the owner's choice (B) after the walkthrough). On the shared
        stretch, values rescaled since the picture was drawn (`_values_scale`)
        are coloured once, by their own shared stretch: never by the slice's own
        limit first (ruling (b)'s two colour changes) nor by the old shared
        limit, measured over other values. Only while that stretch is being
        measured: one that cannot start, fails or is cancelled leaves the draw
        to the slice's own limit (`display_limit`), so the picture never sticks.
        A new cell lays the same values out again and does not wait."""
        if self._without_stretch or self._values is None or self._limit_shown is None:
            return False
        if not self._shared_stretch_wanted():
            return False
        key = self._stretch_key(window, finish)
        if self._limit_shown_scale == _values_scale(key):
            return False
        if self._grid_refine.held_stretch(key) is not None:
            return False
        if self.engine.weights_cached(finish):
            clip = self._stretch_clip()
            self.fill_flow.request_stretch(
                key, lambda: self.engine.stretch_job(window.n_levels, clip, finish)
            )
        if not self.fill_flow.measuring(key):
            return False
        self._stretch_awaited = key
        return True

    def _draw_without_stretch(self) -> None:
        """The stretch a draw waited for failed or was cancelled: draw on the
        slice's own limit now, without asking for it again (the next draw does)."""
        self._without_stretch = True
        try:
            self.refresh_slice()
        finally:
            self._without_stretch = False

    def _show_limit(self, limit: float, key: tuple[Any, ...]) -> None:
        """`limit`, the shared stretch for `key`, is what the map layer has now."""
        self._limit_shown = limit
        self._limit_shown_scale = _values_scale(key)

    def _stretch_clip(self) -> Any:
        return UnipolarClip() if self.engine.output_unipolar else PercentileClip()

    def _stop_fill_work(self) -> None:
        """Cancel the fill work for what is no longer drawn, keeping a latch."""
        self.fill_flow.stop()

    def _drop_stretch(self) -> None:
        """The held shared stretch is no longer for this cube: drop it, and
        cancel one being measured over what it snapshotted (#193)."""
        self._grid_refine.stretch = None
        self.fill_flow.drop_stretch()

    def _clear_shown(self) -> None:
        """Nothing is drawn: no frame, no limit and no picture to go back to."""
        self._shown_frame = None
        self._limit_shown = None
        self._stretch_awaited = None
        self.fill_picture.forget()

    def _record_picture(self, finish: SliceFinish) -> None:
        frame = self.engine.frame
        grid_id = self.grid_combo.currentText()
        if frame is not None and grid_id and self.session.is_open:
            self.fill_picture.record(grid_id, frame.cell, finish)

    # ---- FillPicture's wiring: This grid's record and widgets ---------------
    # (Whole site's own are its record and its `site_finish`: Cancel is only ever
    # pressed in the scope that is working, so each callback follows `_scope`.)
    def _fill_record(self) -> dict[str, Any]:
        if self._scope == "site":
            return self._site.fill_record()
        grid_id = self.grid_combo.currentText()
        return dict(self.session.slice_choices.slice_resolution(grid_id)) if grid_id else {}

    def _restore_fill_record(self, record: dict[str, Any] | None) -> None:
        if self._scope == "site":
            self.session.slice_choices.restore_site_resolution(record)
            return
        self.session.slice_choices.restore_slice_resolution(self.grid_combo.currentText(), record)

    def _fill_widgets(self) -> tuple[float, SliceFinish]:
        panel = self.site_finish if self._scope == "site" else self.grid_finish
        return self.cell_spin.value(), panel.value()

    def _set_fill_widgets(self, cell: float, finish: SliceFinish) -> None:
        """Show the fill settings again, quietly: nothing is remembered from a
        restore. Only the fill widgets change (`finish` carries the others as
        they are)."""
        site = self._scope == "site"
        self._debounce.stop()
        self._finish_debounce.stop()
        self._site.finish_debounce.stop()
        self._seeding += 1
        try:
            self.cell_spin.blockSignals(True)
            try:
                self.cell_spin.setValue(cell)
            finally:
                self.cell_spin.blockSignals(False)
            if site:
                self.site_finish.set_value(finish)
            else:
                self.grid_finish.set_value(finish)
                self.grid_finish.set_spacing(self._grid_spacing())
        finally:
            self._seeding -= 1
        if site:
            self._site.refresh_rows()  # the max distance tooltip's metres
        else:
            self._update_included_label()

    def _end_refine(self) -> bool:
        """No preview stands (nothing is drawn, the draw failed, or the site
        shows), so no refine is owed: stop the worker and the rest (plan call
        5). Whether one stood, so the status line, which said so, is reset."""
        self._refine_slice = None
        self._refine_key = None
        return self._grid_refine.stop()

    @property
    def provisional(self) -> bool:
        """Whether what This grid draws is a kriging preview, refined once
        the depth rests (plan call 5)."""
        return self._grid_refine.provisional

    def show_refine(self) -> None:
        """Show the active scope's refine state in the indicator under the
        depth readout (walkthrough round 1, W1): one line of fixed height, so
        no state change re-lays out the scrolled panel under the user's wheel.
        Called wherever a flow's state can have changed."""
        if self._scope == "site":
            flow = self.fill_flow
            res = self._site.res_applied
            cell = res.cell if res is not None else self.cell_spin.value()
            text = (
                flow.progress_text(cell, grids=True)
                if flow.working
                else self._site.refine.indicator(grids=True) or flow.progress_text(cell, grids=True)
            )
            self.cancel_link.setVisible(flow.working)
        else:
            flow = self.fill_flow
            frame = self.engine.frame
            cell = frame.cell if frame is not None else self.cell_spin.value()
            # The fill's working line first, then the refine's own states; the
            # stretch wording only when nothing else is said.
            text = (
                flow.progress_text(cell, grids=False)
                if flow.working
                else self._grid_refine.indicator() or flow.progress_text(cell, grids=False)
            )
            # Only the fill phase is a setting to take back, not the stretch.
            self.cancel_link.setVisible(flow.working)
        self.refine_label.setText(text)

    def _stretch_key(self, window: SliceWindow, finish: SliceFinish) -> tuple[Any, ...]:
        """What This grid's shared stretch is measured over: `(n_levels,
        engine.choice, engine.mode, finish settings in metres)`, everything
        `engine.shared_limit` reads (the settings joined the other three once
        it started finishing each window before measuring it). In metres, so
        a line spacing edit re-measures too. Measuring is a pass over the
        cube's windows, so `display_limit` pays for it again only when the
        key moves -- and `_on_prepared` drops the stretch on every
        preparation, because a grid move re-prepares against the SAME choice,
        which changes what was measured without moving any of these four."""
        return (
            window.n_levels,
            self.engine.choice,
            self.engine.mode,
            self.engine.finish_settings(finish),
        )

    def _on_rest(self) -> None:
        """The depth has rested: solve, in the background, the previewed slice
        first, then any shared-stretch windows still unsolved (plan calls 5
        and 7). The rest timer's slot, so it guards its own body.

        A stretch already final for what is drawn asks for no solves (Ruling
        R11): asking slices and hashes its twelve windows here, on the GUI
        thread. Nothing left to solve is a state to leave too, never one to
        keep (`RefineFlow.rested`).

        The panel is read live, so a finish edit still waiting out its pause
        (`_finish_debounce`) is already in `finish`. Its plan is not built
        yet, and building it here would cost seconds in this slot, with no
        wait cursor (final review M-1). Such a rest does nothing: the edit's
        redraw builds under the cursor and arms the rest again.
        """
        try:
            window = self._window
            if (
                self._scope != "grid"
                or window is None
                or not self.engine.is_prepared
                or self.coverage_check.isChecked()
            ):
                return
            refine = self._grid_refine
            finish = self.grid_finish.value()
            if not self.engine.weights_cached(finish):
                return
            current: list[PendingSolve] = []
            if refine.provisional and self._refine_slice is not None:
                job = self.engine.pending_solve(*self._refine_slice, finish, key=self._refine_key)
                if job is not None:
                    current.append(job)
            stretch: list[PendingSolve] = []
            if (
                self.stretch_combo.currentText() != "this slice"
                and not self.own_colours_on()  # #180: no shared stretch to measure
                and not refine.stretch_final(self._stretch_key(window, finish))
            ):
                stretch = self.engine.stretch_solves(window.n_levels, finish)
            if refine.rested(current, stretch, self._on_landed, self._on_refine_error):
                self.refresh_slice()
            else:
                self.show_refine()
        except Exception as exc:  # noqa: BLE001 -- a QTimer.timeout slot
            self.error.emit(f"could not start refining the slice: {exc}")

    def _on_landed(self, job: Any) -> None:
        """A background solve has finished, handed over on the GUI thread
        (plan calls 5 and 7). It lands in the engine's cache whatever is on
        screen, but redraws only when it is the slice previewed now, or the
        list has ended (`RefineFlow.landed`): a solve for a window left behind
        never draws over the newer one. A refine callback, so it guards its
        own body."""
        try:
            redraw = self._grid_refine.landed(job)
            if self._scope != "grid":
                return
            if redraw:
                self.refresh_slice()
            else:
                self.show_refine()
        except Exception as exc:  # noqa: BLE001 -- from the refine worker's poll timer
            self.error.emit(f"could not draw the refined slice: {exc}")

    def _on_refine_error(self, message: str) -> None:
        """The background solve failed: say so, and leave the preview on
        screen, blanks and all, with today's status line."""
        try:
            self.error.emit(self._grid_refine.failed(message))
            if self._scope == "grid":
                self.show_refine()
        except Exception:  # noqa: BLE001 -- from the refine worker's poll timer
            _log(f"could not report that minimum curvature failed: {message}")

    # ---- #193: the fill and the stretch, worked out in the background ---------
    def _on_fill_done(self) -> None:
        """The last fill landed, handed over by the worker's poll timer (never
        inside a draw, `FillFlow`): draw at whatever the panel says now, with the
        stretch held. A callback, so it guards its own body."""
        try:
            if self._scope == "site":
                self._site.on_fill_done()
                return
            self.refresh_slice()
        except Exception as exc:  # noqa: BLE001 -- from the worker's poll timer
            self.error.emit(f"could not draw the slice: {exc}")

    def _on_stretch_landed(self, key: Any, limit: float, final: bool) -> None:
        """The shared stretch for `key` was measured. Kept, and the map redrawn
        with it, only while `key` is still what the panel asks for: a stretch
        for settings since changed is dropped (the next draw asks again)."""
        try:
            if self._scope == "site":
                self._site.on_stretch_landed(key, limit, final)
                return
            if key == self._stretch_awaited:
                # The draw that waited for it (#236, choice (B)) happens now.
                self._stretch_awaited = None
                self._grid_refine.land_stretch(key, limit, final)
                self.refresh_slice()
                return
            window = self._window
            if window is None:
                return
            if key != self._stretch_key(window, self.grid_finish.value()):
                return
            self._grid_refine.land_stretch(key, limit, final)
            self._show_limit(limit, key)
            self._update_legend_label()
            self.show_refine()
            self.slice_changed.emit()
        except Exception as exc:  # noqa: BLE001 -- from the worker's poll timer
            self.error.emit(f"could not apply the colour stretch: {exc}")

    def _on_fill_error(self, what: str, message: str) -> None:
        try:
            if what == "footprints":
                # Only the site gathers footprints, for a new lattice: the
                # picture on the map is the old lattice's, so the failure is
                # shown as a failed draw is (#236).
                text = f"could not place the grids on the map: {message}"
                if self._scope == "site":
                    self._site.show_failure(text)
                    return
                # Defensive: a scope switch stops the flow, so This grid
                # never sees a footprint's failure.
                self.show_refine()
                self.error.emit(text)
                return
            if self._scope == "site":
                awaited = self._site.stretch_awaited is not None
                self._site.stretch_awaited = None
            else:
                awaited = self._stretch_awaited is not None
                self._stretch_awaited = None
            self.show_refine()
            self.error.emit(f"could not work out the {what}: {message}")
            if awaited and what == "colour stretch":
                # Choice (B) kept the picture for this stretch: never left stuck.
                if self._scope == "site":
                    self._site.draw_without_stretch()
                else:
                    self._draw_without_stretch()
        except Exception:  # noqa: BLE001 -- from the worker's poll timer
            _log(f"could not report a failed fill: {message}")

    def _on_cancel_link(self, _href: str = "") -> None:
        try:
            self.fill_flow.cancel()
        except Exception as exc:  # noqa: BLE001 -- a slot on linkActivated
            _log(f"could not cancel the fill: {exc}")

    def _on_fill_cancelled(self) -> None:
        """Cancel was pressed while a fill was worked out (`FillPicture`)."""
        try:
            if self._scope == "site":
                self._site.on_fill_cancelled()
            else:
                awaited, self._stretch_awaited = self._stretch_awaited, None
                self.fill_picture.cancelled(self.grid_combo.currentText())
                if awaited is not None and self._stretch_awaited is None:
                    # Choice (B) kept the picture for this stretch: never stuck.
                    self._draw_without_stretch()
            self.show_refine()
        except Exception as exc:  # noqa: BLE001 -- reached from the Cancel link
            self.error.emit(f"could not cancel the fill: {exc}")

    def reannounce_window(self) -> None:
        """Re-emit the CURRENT window without recomputing the slice.

        For listeners whose own state was reset underneath them and who
        have no way to ask. The profile band is the case that needs it:
        it is a property of the slice -- one window, identical on every
        line -- but it lives in per-line view state that
        `ProfileView.clear()` resets, and the view has no way to ask for it
        again. (`window_changed` fires on every slice refresh, site redraw and
        this call, whether or not the window moved, so listeners must compare
        what they are given.) Walkthrough round 2,
        W8: once the view had been cleared, every line opened afterwards
        showed no band until the slider was nudged.

        Deliberately does NOT re-slice: nothing about the data changed,
        and `refresh_slice()` here would spend a redraw (and, in resident
        mode, possibly a cube build) to announce a number this dock is
        already holding.
        """
        if self._scope == "site":
            z, window = self.site_engine.site_z, self._site.window
        else:
            z, window = self.engine.z, self._window
        if window is None or z is None:
            self.window_cleared.emit()
            return
        lo_ns, hi_ns = window_times_ns(z, window)
        self.window_changed.emit(lo_ns, hi_ns)

    def _update_readout(self, window: SliceWindow) -> None:
        """Spec 6.6: derived from `(k0, k1)` -- what `ZAxis.level_range`
        actually returned -- and NEVER rebuilt from `self.slice_slider
        .value()`/`self.thickness_spin.value()`, which can disagree with
        it at either end of the axis (trap 3). `velocity_label` and
        `legend_label` are refreshed alongside it, on the same tick, for
        the same "read together" reason spec 9.2 puts them in one group.

        Fix round 1, Important 1: spec 9.2 fixes the readout's text as
        BOTH units (`slice 14 / 40 · 12.0-16.0 ns · 0.60-0.80 m`), and
        `window_label` already does that when given a velocity -- the
        two-argument call here had simply never passed one, so the
        readout stated ns only. `_resolved_velocity()` is the one place
        that resolves it, shared with `velocity_label` so the two always
        describe the same grid velocity (`grid_depth_velocity`).

        Final review, Minor 5: `plan_windows` is called with `thickness_
        step_levels()[0]` (the SAME unclamped thickness `export_geotiff`
        plans its bands from), never `window.n_levels` -- `window` comes
        from `current_window()`, and `ZAxis.level_range` CLAMPS its
        returned `n_levels` to a genuinely thinner value at either end of
        the axis (trap 3). Passing that clamped count into `plan_windows`
        here recomputed a DIFFERENT (smaller) band total than the export
        actually writes, so at nz=181/thickness=23/step=11 the readout
        read "slice 15 / 15", "16 / 16", "17 / 17" at sliders 158/170/180
        while the export wrote 15 bands throughout -- three disagreeing
        totals for a source `plan_windows`'s own docstring says has one,
        by construction.
        """
        z = self.engine.z
        assert z is not None  # refresh_slice() already checked current_window()
        thickness_levels, step_levels = self.thickness_step_levels()
        windows = plan_windows(z, thickness_levels, step_levels)
        # `windows` tiles from level 0 in steps of `step_levels`; a window
        # this thin only at an axis end (trap 3) need not be a member of
        # that tiling at all, so this is arithmetic, not a search -- and
        # it degrades gracefully to "the last slice" there rather than
        # raising.
        index = min(len(windows) - 1, window.k0 // step_levels)
        grid_id, velocity = self._resolved_velocity()
        label = window_label(z, window, velocity)  # falls back to ns-only when velocity is None
        self.readout.setText(f"slice {index + 1} / {len(windows)} · {label}")
        self._update_velocity_label(grid_id, velocity)
        self._update_legend_label()

    def _resolved_velocity(self) -> tuple[str | None, VelocityModel | None]:
        """The grid id and the grid's depth velocity, shared by the readout
        (spec 9.2's ns-and-m format) and `velocity_label` (spec 9.2's
        "provenance, not state") so the two never describe two different
        velocities. A slice takes its grid's velocity, never a line's
        override (grid velocity spec 10). `None, None` before anything is
        prepared.

        Also `None, None` when the grid is gone (`KeyError`) or the engine
        has no source (`RuntimeError`): a contributing line can be deleted
        while a source stays prepared, and that must not blank a
        still-valid slice.
        """
        choice = self.engine.choice
        if choice is None:
            return None, None
        try:
            return choice.grid_id, self.session.grid_depth_velocity(choice.grid_id)
        except (KeyError, RuntimeError):
            return None, None

    def _update_velocity_label(self, grid_id: str | None, velocity: VelocityModel | None) -> None:
        if grid_id is None or velocity is None:
            self.velocity_label.setText("")
            return
        try:
            source = grid_velocity_label(self.session, grid_id)
        except (KeyError, RuntimeError):
            self.velocity_label.setText("")
            return
        self.velocity_label.setText(
            f"v = {velocity_number(velocity.surface_velocity)} m/ns ({source})"
        )

    def _update_legend_label(self) -> None:
        if self.own_colours_on() and not self.coverage_check.isChecked():
            # #180: no limit of the plugin's applies, and measuring one would
            # cost a pass over the cube. The plugin names the style's range
            # once it has drawn (`show_own_legend`).
            self.legend_label.setText("your own colours")
            return
        limit = self.display_limit()
        if self.coverage_check.isChecked():
            # Ruling AB: a count map's legend states a count scale, not
            # an amplitude range with a transform name that does not
            # apply to it.
            #
            # Round 2, W6: and it starts at ONE, not zero. Zero is the one
            # value this view never draws -- `refresh_slice` turns a
            # coverage of 0 into NaN, so a cell no line crossed is left
            # blank rather than coloured at the bottom of the ramp. A
            # legend reading "0 - 15" described a scale the picture did
            # not use, on the one view whose whole job is to be read
            # literally. Saying what blank means is the rest of that job.
            self.legend_label.setText(f"1 – {limit:.3g} traces per cell · blank = no line crossed")
            return
        base = f"0 – {limit:.3g}" if self.engine.output_unipolar else f"−{limit:.3g} – {limit:.3g}"
        transform_label = self.transform_combo.currentText() or "none"
        self.legend_label.setText(f"{base} ({transform_label})")

    def display_limit(self) -> float:
        """Spec 8: one limit for the whole cube by default, so depths stay
        comparable; a limit measured on just this slice, on demand, for
        legibility when a deep, dim window would otherwise wash out.

        The shared branch is held (`RefineFlow.stretch`) because it is a
        pass over every window in the cube, not a per-tick cost, and is only
        recomputed when the key it is measured over -- `(n_levels,
        engine.choice, engine.mode, finish settings in metres)` -- actually
        changed; see `_stretch_key` for why those four and nothing else.

        Fix round 1, Important 2 (Ruling AB): the coverage view measures
        its OWN limit -- the greatest trace count actually on screen,
        floored at 1 -- regardless of the stretch combo. The shared
        stretch exists so DEPTHS stay amplitude-comparable (spec 8); that
        is not a property trace counts have at all, and `_values` here
        holds counts (1..a few), not amplitudes, whenever coverage is
        checked. Measured before this fix: `engine.shared_limit(...)`
        (the "shared" branch) returned ~7.0e4 on the synthetic fixture,
        so every count mapped to the shader's bottom stop and the whole
        coverage view rendered as one flat colour.

        Final review, Important 1 + Minor 9: BOTH remaining branches now
        measure exactly what `refresh_slice()` displays (the engine's
        `finish(values, coverage, slice_finish())`), never the raw unfilled
        array -- `engine.shared_limit` takes the finish and finishes every
        window itself (see its own docstring for the measured before/after
        numbers, on this repo's four real DZT files); "this slice" is
        routed through `limit_over_slices` instead of calling
        `clip.limit(self._values)` raw, because the clips stride-subsample
        BEFORE filtering non-finite values and `limit_over_slices` is the
        function that exists specifically to filter first (see its own
        docstring) -- the two branches now differ only in WHICH slices
        they measure, never in HOW.

        Minimum curvature (plan call 7): until the windows the stretch is
        measured over are solved, the shared limit is provisional, measured
        over their kriging previews, and this ARMS THE REST TIMER (when the
        worker is idle and no rest is pending) so that the next rest queues
        their solves. A provisional limit already held arms it too, so a
        refine that failed or was cancelled is retried at the next draw.
        `_on_landed` drops the provisional limit once its list ends
        (`RefineFlow.landed`).

        The shared limit is measured on the fill worker (#193), never here: a
        miss asks `FillFlow.request_stretch` and returns the limit the layer has
        (`_limit_shown`) while the values are on the scale it was measured over;
        rescaled values are not drawn until their stretch lands
        (`_waits_for_stretch`, #236), or else on the shown slice's own limit.
        The landing re-emits `slice_changed`.
        """
        if self._scope == "site":
            return self._site.display_limit()
        if self.coverage_check.isChecked():
            if self._values is None:
                return 1.0
            finite = self._values[np.isfinite(self._values)]
            return max(1.0, float(np.nanmax(finite))) if finite.size else 1.0
        clip: Any = UnipolarClip() if self.engine.output_unipolar else PercentileClip()
        if self.stretch_combo.currentText() == "this slice":
            if self._values is None:
                return 1.0
            return limit_over_slices((self._values,), clip)
        window = self._window
        if window is None:
            return 1.0
        finish = self.grid_finish.value()
        key = self._stretch_key(window, finish)
        held = self._grid_refine.held_stretch(key)
        if held is not None:
            self._show_limit(held, key)
            return held
        # Measured on the worker (#193): the map keeps the limit it has until the
        # stretch lands, and the dock then re-emits `slice_changed`. Not before
        # the fill it reads is held (or being worked out).
        if self.engine.weights_cached(finish) and not self._without_stretch:
            self.fill_flow.request_stretch(
                key, lambda: self.engine.stretch_job(window.n_levels, clip, finish)
            )
        # Kept only while the values are on the scale it was measured over: a
        # new cell or a re-preparation lays out the same values again, but a
        # new thickness, source or finish rescales them, and the old limit
        # would wash the slice out or clip it. A draw of rescaled values waits
        # for the new stretch with the picture kept (`_waits_for_stretch`, #236,
        # the owner's choice (B)), so it reaches here only when that stretch is
        # not being measured (the flow latched, or it failed or was cancelled):
        # the slice then shows its own limit rather than stay stuck.
        if self._limit_shown is not None and self._limit_shown_scale == _values_scale(key):
            return self._limit_shown
        if self._values is None:
            return 1.0
        return limit_over_slices((self._values,), clip)

    def display_unipolar(self) -> bool:
        """Whether `current_values()` has no negative side, for the LUT
        `plugin.py` builds the map layer's shader with. Always `True` for
        the coverage view -- a trace count is never negative regardless
        of `engine.output_unipolar`, which describes the SOURCE, not what
        `refresh_slice()` currently has `_values` holding -- so a bipolar
        source's coverage view is not drawn on a bipolar ramp with half
        the table addressing counts that cannot occur (Ruling AB, the same
        reasoning `display_limit()`'s own coverage branch applies to the
        number rather than the colour)."""
        if self.coverage_check.isChecked():
            return True
        return self.source_unipolar()

    def source_unipolar(self) -> bool:
        """Whether the amplitude bands have no negative side, whatever view is
        showing: what an export's colour ramp is built for."""
        if self._scope == "site":
            return self._site.unipolar()
        return self.engine.output_unipolar

    # ---- #180: the slice coloured with the user's own QGIS symbology -------
    def own_colours_on(self) -> bool:
        """Whether this scope's slice wears the user's own QGIS colours."""
        if not self.session.is_open:
            return False
        return bool(self.session.slice_choices.slice_colours(self._scope).get("own", False))

    def own_style(self) -> str | None:
        """This scope's remembered own style (QGIS style XML), or None before
        one exists: the slice layer then starts one from the palette."""
        if not self.session.is_open:
            return None
        style = self.session.slice_choices.slice_colours(self._scope).get("style")
        return style if isinstance(style, str) else None

    def set_own_style(self, text: str) -> None:
        """`SliceLayer.own_style_changed`: remember the user's edited (or newly
        seeded) style for the scope on screen. A slot: never raises."""
        try:
            if self.session.is_open and self.own_colours_on():
                self.session.slice_choices.set_slice_colours(self._scope, style=text)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not remember the slice colours: {exc}")

    def show_own_legend(self, text: str) -> None:
        """The Legend line under the user's own colours, which only the slice
        layer can describe; the plugin calls this after each draw."""
        if self.own_colours_on() and not self.coverage_check.isChecked():
            self.legend_label.setText(text)

    def _on_colours_changed(self, index: int) -> None:
        """`colours_combo`: remember the choice for this scope, then redraw."""
        try:
            if self.session.is_open:
                self.session.slice_choices.set_slice_colours(self._scope, own=index == 1)
            self._sync_colours()
            self.refresh_slice()
        except Exception as exc:  # noqa: BLE001 -- a slot on currentIndexChanged
            self.error.emit(f"could not change the slice colours: {exc}")

    def _sync_colours(self) -> None:
        """Show this scope's colour choice: the combo, Stretch greyed out and
        the Symbology button live under the user's own colours. The Palette
        stays: it still colours cuts and the coverage view. The button is off
        while Show coverage draws counts: an edit then would land on the
        plugin's coverage colours and be lost."""
        own = self.own_colours_on()
        self.colours_combo.blockSignals(True)
        try:
            self.colours_combo.setCurrentIndex(1 if own else 0)
        finally:
            self.colours_combo.blockSignals(False)
        self.colours_combo.setEnabled(self.session.is_open)
        self.stretch_combo.setEnabled(not own)
        coverage = self.coverage_check.isChecked()
        self.symbology_button.setEnabled(own and not coverage)
        self.symbology_button.setToolTip(
            "Untick Show coverage to edit your own colours"
            if own and coverage
            else "Open the slice layer's Symbology page"
        )
        self.ramp_button.setEnabled(own and not coverage)
        self.ramp_button.setToolTip(
            "Untick Show coverage to edit your own colours"
            if own and coverage
            else "Move the colour ramp's stops and watch the slice recolour as you drag"
        )
        self.palette_combo.setToolTip(
            "Colours cuts and Show coverage. The slice wears your own colours." if own else ""
        )

    # ---- M12: the scope switch (spec 4.1) ----------------------------------
    #
    # Whole site drives the same Position, Resolution and Display widgets
    # for every included grid. Its logic lives in `site_scope.SiteScope`
    # (`self._site`); the M11 methods above branch to it in site scope and
    # are otherwise unchanged. What stays here is the switch itself, the
    # widgets both scopes share, and ruling R-P5's guard on This grid.
    def scope(self) -> str:
        """`"grid"` (This grid, M11's dock) or `"site"` (Whole site)."""
        return self._scope

    def show_warnings(self) -> None:
        """Fill the Warnings section: the site's in Whole site, otherwise This
        grid's standing refusal and the restore's notes (spec §8). A slot's
        body, so it guards itself."""
        try:
            if self._scope == "site":
                entries = self._site.warnings()
            else:
                entries = [Entry(REFUSAL, self._grid_refusal)] if self._grid_refusal else []
                entries += [Entry(NOTE, note) for note in self._grid_notes]
                note = self.fill_picture.note
                if note is not None:
                    entries.append(Entry(NOTE, note))
            self.warnings_panel.set_entries(entries)
        except Exception as exc:  # noqa: BLE001 -- reached from slots and ticks
            _log(f"could not show the warnings: {exc}")

    def set_scope(self, scope: str) -> None:
        """Switch scope, keeping the window's time (spec 4.1).

        Leaving the site cancels its preparation (Ruling 1), then runs any
        This-grid preparation owed meanwhile once no site task is live
        (R-P5). Entering it builds a `SiteSource` from the survey's site view.
        """
        if scope not in ("grid", "site"):
            raise ValueError(f"scope must be 'grid' or 'site', got {scope!r}")
        if scope == self._scope:
            site_scope.show_scope_widgets(self)
            return
        if scope == "site" and not self.session.is_open:
            site_scope.show_scope_widgets(self)
            raise RuntimeError("open a survey before showing the whole site")
        self._grid_refusal = None
        self._grid_notes = []  # spec §8: a scope change leaves the restored cube
        if self._debounce.isActive():
            # The scope being left applies its own pending change first.
            self._debounce.stop()
            self._apply_resolution()
        # After that apply, which can start a fill: a scope switch ends the fill
        # work and any latch (#193), so none runs on under the other scope.
        self.fill_flow.stop()
        self.fill_picture.unlatch()
        if self._scope == "site":
            top = self._site.shown_top()
        else:
            z = self.engine.z
            # A carried-over time still pending is the truth: the slider may
            # still hold an index read on the axis of a grid just left (#70).
            if self._pending_top_ns is not None or z is None:
                top = self._pending_top_ns
            else:
                top = z.t0_ns + self.slice_slider.value() * z.dz_ns
        if scope == "site":
            self._grid_spins = site_scope.capture_spins(self)
            self._grid_spins_for = self.grid_combo.currentText() or None
            self._grid_palette = self.palette_combo.currentText()
            self._grid_record_at_entry = self._grid_record()
            self._scope = "site"
            # The two scopes share `refiner`: This grid's list (up to thirteen
            # solves) must not run on under the site, nor its rest fire there.
            self._end_refine()
            # R-P5: a moved grid's This-grid engine clears itself and owes a
            # preparation, rather than re-preparing beside the site's.
            self.engine.on_grid_moved = self._mark_grid_stale
            site_scope.show_scope_widgets(self)
            self._sync_colours()
            self._site.enter(top)
        else:
            self._scope = "grid"  # first: the site's cancel spins the event loop
            self._site.leave()
            # Final review D2: `on_grid_moved` stays `_mark_grid_stale` until
            # `_run_pending_grid_prepare` sees no site task live. A cancel
            # whose bounded wait gave up leaves the site's task reading, and
            # M11's self re-preparation on a move would start beside it.
            site_scope.show_scope_widgets(self)
            self._sync_colours()
            self._resume_grid(top)
        self.show_warnings()
        self.show_refine()
        self.scope_changed.emit(scope)

    def _on_scope_clicked(self, scope: str) -> None:
        try:
            self.set_scope(scope)
        except Exception as exc:  # noqa: BLE001 -- a slot on QPushButton.clicked
            site_scope.show_scope_widgets(self)
            self.error.emit(f"could not switch the slice scope: {exc}")

    def _resume_grid(self, top: float | None) -> None:
        """Back to This grid at the site's window time (#70).

        A row selected in the site list that names another offered grid opens
        that grid, with its remembered preset and lines (`_switch_resumed_grid`);
        with no such row This grid comes back exactly as it was left, plus the
        seeds that waited for it (#71): a grid it fell back to while the site
        showed, or lines that arrived under its grid. Either
        way the hand-back of This grid's moves runs from a `finally` (#75
        F-9): an exception in the restore must not leave `on_grid_moved` on
        `_mark_grid_stale`, or a moved grid would never re-prepare.
        """
        try:
            target = self._grid_to_resume()
            if target is not None:
                # The left grid's spins and palette are not the target's: its
                # own seeds and remembered source come from `_sync_included`,
                # and the palette from its preparation landing.
                # The time stays pending (Ruling 6): the engine still holds the
                # left grid's axis, and `_run_pending_grid_prepare` lands it on
                # the selected grid's own once that grid's resolution applies.
                self._switch_resumed_grid(target)
                self._pending_top_ns = top
                return
            if self._grid_spins is not None:
                site_scope.restore_spins(self, self._grid_spins)
            # #71: This grid's seeds and restores wait while the site shows,
            # so they are run here, over the snapshot as a grid change in This
            # grid would run them over the spins. A combo that fell back to
            # another grid (its own was removed) seeds and restores that grid;
            # lines imported under the same grid owe only its dz/z0/z1 seed,
            # a no-op once seeded. A fallback grid with no lines yet keeps the
            # left grid's dz/z0/z1, as This grid's own grid change does: its
            # seed needs a line, and `_sync_included` retries it when one comes.
            grid_id = self.grid_combo.currentText() or None
            if grid_id != self._grid_spins_for:
                self._seed_resolution_defaults(grid_id)
            else:
                self._seed_dz_z_defaults(grid_id)
            self._refill_palette_combo()
            if self.palette_combo.findText(self._grid_palette) >= 0:
                self.palette_combo.blockSignals(True)
                try:
                    self.palette_combo.setCurrentText(self._grid_palette)
                finally:
                    self.palette_combo.blockSignals(False)
            self._follow_record_changed_in_site()
            self._pending_top_ns = top
            if self._resolution_owed:
                # Back inside a wait window (#70): the engine still holds the
                # grid left before the site, so the time and the redraw are
                # the owed apply's, as on the target path.
                self._refresh_source_status()
                return
            self._sync_grid_slider()
            self._refresh_source_status()
            if self._grid_prepared_away:
                self._grid_prepared_away = False
                self._on_prepared()
            else:
                self.refresh_slice()
        finally:
            # Always: it also hands This grid's moves back to its engine (D2).
            self._run_pending_grid_prepare()

    def _grid_to_resume(self) -> str | None:
        """The site list's selected grid, when This grid offers it and it is
        not the grid This grid already shows (#70); else None."""
        grid_id = self.site_panel.selected_grid()
        if grid_id is None or grid_id == self.grid_combo.currentText():
            return None
        if self.grid_combo.findText(grid_id) < 0:
            return None
        return grid_id

    def _switch_resumed_grid(self, grid_id: str) -> None:
        """Open `grid_id` in This grid, as `_on_source_changed` would for a
        combo pick minus what the switch is not (#70). It is not a source
        choice, so nothing is remembered (`_remember_source`); and its
        preparation is owed through `_grid_prepare_pending` rather than
        started here, so `_run_pending_grid_prepare` runs it only once no
        site task is live (R-P5).

        It opens on the preset the site drew the grid with (#106): its
        remembered one, else the first (`site_scope.default_preset`), not
        whatever This grid's preset combo showed for the grid it left. That,
        and dropping a restore's pending values (a source change, not a
        restore), is `_sync_included`'s rule for a grid the combo did not move
        by hand: `_last_grid_id` still names the grid left, so the call below
        takes its grid-changed branch."""
        self._updating += 1
        try:
            self.grid_combo.setCurrentText(grid_id)
        finally:
            self._updating -= 1
        self._mark_cube_unsaved()
        self._sync_included()
        self._update_included_label()
        self._refresh_source_status()
        self._grid_prepared_away = False
        self._grid_prepare_pending = True
        self._resolution_owed = True

    def _grid_record(self) -> tuple[Any, Any] | None:
        grid_id = self.grid_combo.currentText()
        if not grid_id or not self.session.is_open:
            return None
        entry = self.session.slice_choices.slice_source(grid_id) or {}
        # The preset and lines only: a gain edit is not a source change.
        return entry.get("preset"), entry.get("lines")

    def _follow_record_changed_in_site(self) -> None:
        """Spec 4.2: This grid reads the record the site writes. Lines chosen
        for This grid's own grid while the site showed are picked up here,
        and owe a preparation."""
        record = self._grid_record()
        if record is None or record == self._grid_record_at_entry:
            return
        grid_id = self.grid_combo.currentText()
        self._restore_remembered_source(grid_id)
        if record[1] is None:
            self._included = self._default_included(grid_id)
            self._included_is_default = True
        self._update_included_label()
        self._grid_prepare_pending = True

    def _grid_status_text(self) -> str:
        """This grid's status line, and what the site view still holds.

        Final review M2: leaving Whole site keeps every prepared site grid
        (Ruling 1), memory This grid's own line would otherwise hide. The
        figure is `SiteEngine.held_bytes`, the site's own accounting.
        """
        text = self.engine.status_text()
        held = self.site_engine.held_bytes
        if held > 0:
            text += f" · +{format_bytes(held)} held by the site view"
        return text

    # ---- R-P5: This grid never prepares while the site shows ---------------
    def _mark_grid_stale(self) -> None:
        """This grid's engine's `on_grid_moved` while the site shows, or while a
        site task outlives leaving it (D2). The engine has cleared its lines
        (R-P2); preparing them again waits for This grid and a stopped site.
        In This grid scope `_resume_grid` has already started the retry that
        runs it: the hook is only still installed while that retry runs."""
        try:
            self._grid_prepare_pending = True
        except Exception as exc:  # noqa: BLE001 -- called from a grids_changed slot
            _log(f"could not mark the slice source stale: {exc}")

    def _foreign_live(self) -> bool:
        return any(e.has_live_task for e in self._foreign)

    @property
    def foreign_preparing(self) -> bool:
        """Whether an engine registered through `foreign_preparation` may still be running
        (a span that ended with its task alive included): a caller must not start another."""
        return self._foreign_live()

    @contextlib.contextmanager
    def refining_paused(self) -> Iterator[None]:
        """The ParaView export's cover: no refine runs inside it, and the scope redraws after.

        That export fills every level itself on the GUI thread (M16 A), so the refine
        worker is stopped first, through the active scope's flow, not a bare
        `refiner.cancel()`: a flow that still believed a list ran, and a status line still
        saying "Refining...", would outlive the cancel. Afterwards, whatever the outcome
        (done, cancelled, failed), the scope is redrawn once, so a preview that still
        stands arms its rest again. That redraw is logged if it fails, never raised:
        raised here, it would replace the export's own outcome. (The GeoTIFF exports
        stopped needing this when they moved to a background task, #175.)
        """
        if self._scope == "site":
            self._site.refine.stop()
        else:
            self._end_refine()
        self.show_refine()
        try:
            yield
        finally:
            try:
                self.refresh_slice()
            except Exception as exc:  # noqa: BLE001 -- see the docstring
                _log(f"could not redraw the slice after the export: {exc}")

    @contextlib.contextmanager
    def foreign_preparation(self, engine: Any) -> Iterator[None]:
        """For the span of a preparation made by an engine this dock does not own, hold both
        of its own engines back (two real preparations at once segfault). Work held meanwhile
        runs through the existing retry timers once the engine has no live task."""
        self._foreign.append(engine)
        self.site_engine.add_exclusive(engine)
        try:
            yield
        finally:
            if engine.has_live_task:
                # An abandoned task may still be reading: stay registered until it ends.
                self._foreign_retiring.append(engine)
                self._foreign_reaper.start()
            else:
                self._unregister_foreign(engine)

    def _unregister_foreign(self, engine: Any) -> None:
        self.site_engine.remove_exclusive(engine)
        if engine in self._foreign:
            self._foreign.remove(engine)
        if self._grid_prepare_pending and self._scope == "grid":
            self._grid_retry.start()

    def _reap_foreign(self) -> None:
        """The reaper timer's slot: unregister retired foreign engines whose task has ended."""
        try:
            for engine in [e for e in self._foreign_retiring if not e.has_live_task]:
                self._foreign_retiring.remove(engine)
                self._unregister_foreign(engine)
            if self._foreign_retiring:
                self._foreign_reaper.start()
        except Exception as exc:  # noqa: BLE001 -- a slot must report, never raise
            _log(f"could not release a foreign preparation: {exc}")

    def _run_pending_grid_prepare(self) -> None:
        """Run the owed This-grid preparation once no site task is live, else
        retry in 50 ms. Never blocks. Also the retry timer's slot.

        Final review D2: only here, once no site task is live, does This
        grid's engine get M11's self re-preparation on a move back
        (`on_grid_moved = None`). Until then a move is `_mark_grid_stale`'s.
        """
        try:
            if self._scope != "grid":
                return
            if self.site_engine.has_live_task or self._foreign_live():
                self._grid_retry.start()
                return
            self.engine.on_grid_moved = None  # R-P5: M11's self re-preparation again
            if not self._grid_prepare_pending:
                return
            self._grid_prepare_pending = False
            # Before `prepare()`: a raise must not leave the flag stuck, which
            # would make This grid ignore every later resolution edit.
            owed, self._resolution_owed = self._resolution_owed, False
            self.prepare()
            if not self.engine.is_running:
                # No `_on_prepared` is coming: a palette a waiting restore held
                # for it stands as `apply_view` set it, and must not wait for a
                # later, unrelated preparation (as in `restore_cube`).
                self._pending_palette = None
            # A moved grid's engine was cleared, resolution and all; and a grid
            # opened from the site list (#70), or a restore made while this was
            # owed (#200), still holds the left grid's, whatever the spins' own
            # change signals did. So the resolution is pushed, after any shift
            # a restore owes (spec §3, #162 item 3).
            if self.engine.choice is not None:
                if self.engine.is_running:
                    # The preparation's `_on_prepared` settles: it shifts and
                    # clamps, then pushes. Only with no shift owed does the
                    # resolution go now, so the axis is the new grid's meanwhile.
                    if not self._pending_z_shift and (owed or self.engine.z is None):
                        self._apply_resolution()
                elif owed or self.engine.z is None or self._pending_z_shift:
                    # `prepare()` was a no-op: the engine already holds this
                    # grid's lines, so no `_on_prepared` will shift or clamp,
                    # and the z range would reach lines it does not cover.
                    self._settle_and_push()
            self._sync_grid_slider()
        except Exception as exc:  # noqa: BLE001 -- a QTimer slot
            _log(f"could not prepare the slice source: {exc}")

    def _sync_grid_slider(self) -> None:
        """Put the carried-over top time on This grid's axis, once it has one."""
        z, top = self.engine.z, self._pending_top_ns
        if z is None or top is None:
            return
        nearest = int(round((top - z.t0_ns) / z.dz_ns))
        self.slice_slider.blockSignals(True)
        try:
            self.slice_slider.setRange(0, max(0, z.nz - 1))
            self.slice_slider.setValue(max(0, min(z.nz - 1, nearest)))
        finally:
            self.slice_slider.blockSignals(False)
        self._pending_top_ns = None

    # ---- the site, delegated to `SiteScope` ---------------------------------
    def _site_source(self) -> SiteSource | None:
        return self._site.source()

    def _site_transform(self) -> str:
        return self._site.transform()

    def _on_site_changed(self) -> None:
        self._site.on_changed()  # guards itself

    def _on_site_error(self, message: str) -> None:
        try:
            self.error.emit(message)
        except Exception:  # noqa: BLE001 -- see the module docstring
            _log(f"could not report a site error: {message}")

    def _apply_site_resolution(self) -> None:
        self._site.apply_resolution()

    def _refresh_site_slice(self) -> None:
        self._site.refresh_slice()

    def current_site_slice(self) -> SiteSlice | None:
        """The site slice last drawn, or None (not in site scope, or none ready)."""
        return self._site.slice if self._scope == "site" else None

    def site_gains(self) -> dict[str, float]:
        """Each included grid's manual gain (spec 4.6)."""
        return self._site.gains() if self.session.is_open else {}

    def site_velocities(self) -> dict[str, VelocityModel | None]:
        """Each ready grid's velocity, resolved as the This-grid readout does."""
        return self._site.velocities()

    def update_export_button(self) -> None:
        """The Export button by its scope's rule (`site_scope.offer_export`): the
        plugin calls this when an export starts and when it ends."""
        if self._scope == "site" and self.session.is_open:
            self._site.update_export_button()
        else:
            site_scope.offer_export(self.export_button, self.engine.is_prepared)

    def site_export_busy(self) -> bool:
        """Whether an included grid is queued or preparing: the export button's rule (T4-a)."""
        return self._site.export_busy() if self.session.is_open else False

    def site_left_out(self) -> list[str]:
        """Included grids no site file will hold: failed, or no lines (T4-a)."""
        return self._site.left_out() if self.session.is_open else []

    def site_left_out_states(self) -> dict[str, str]:
        """`site_left_out`, grid id to state, as the site file records it (F-2)."""
        return self._site.left_out_states() if self.session.is_open else {}

    def line_choice_grid(self) -> str | None:
        """The grid the line chooser acts on: This grid's, or the selected row's."""
        if self._scope == "site":
            return self.site_panel.selected_grid()
        return self.grid_combo.currentText() or None

    def line_choice_keys(self, grid_id: str) -> tuple[str, ...]:
        """The lines the chooser starts from for `grid_id`."""
        if self._scope == "site":
            return site_scope.source_keys(self.session, grid_id)
        return self.included_keys()

    def set_included_for(self, grid_id: str, keys: tuple[str, ...]) -> None:
        """Commit a line choice for `grid_id`. In site scope it becomes that
        grid's remembered source (spec 4.2) and only that grid re-prepares;
        This grid's own inclusion set is not touched."""
        if self._scope == "site":
            self._site.set_lines(grid_id, tuple(keys))
            return
        if grid_id != (self.grid_combo.currentText() or None):
            raise ValueError(f"lines for {grid_id!r} offered while This grid shows another")
        self.set_included(tuple(keys))

    def dispose_site(self) -> None:
        """Stop the site scope for good (`plugin.unload`): its timers, This
        grid's hook, and the site engine, which cancels and waits, bounded."""
        self._site.dispose()
        self._grid_retry.stop()
        self._grid_prepare_pending = False
        self.engine.on_grid_moved = None
        self.site_engine.dispose()


class CanvasDepthScroll(QObject):
    """Shift + scroll on the map canvas cycles depth (spec 9.2).

    An event filter rather than a map tool: spec 9.3 is explicit that the
    slice introduces no new tool, and taking over the canvas would break
    the ambient hover and the Select-to-promote gesture M7 already built.
    Without shift the event is not consumed, so plain scrolling remains
    the map's zoom.

    One Step per notch, however many events the wheel splits the notch
    into (#109, `depth_scroll_steps`).

    `eventFilter` is a Qt-invoked virtual, the same hazard class as
    `paintEvent`: an exception escaping it is swallowed locally and
    reaches `qFatal()` in the CI container, so the body is guarded.
    """

    def __init__(self, canvas: Any, dock: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._canvas = canvas
        self._dock = dock
        self._pending = 0  # the part-notch turned so far, in angleDelta units
        canvas.viewport().installEventFilter(self)

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802
        try:
            if event.type() != QEvent.Type.Wheel:
                return False
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            angle = int(event.angleDelta().y())
            if not shift or angle == 0:
                self._pending = 0
                return False
            steps, self._pending = depth_scroll_steps(self._pending, angle)
            if steps:
                self._dock.step_slice(steps)
            # Consumed even for a part-notch: the map must not zoom by the
            # first half of a notch that is moving the depth.
            return True
        except Exception as exc:  # noqa: BLE001 -- see the class docstring
            _log(f"could not step the slice from the canvas: {exc}")
            return False

    def dispose(self) -> None:
        try:
            if self._canvas is not None and not sip.isdeleted(self._canvas):
                self._canvas.viewport().removeEventFilter(self)
        except (RuntimeError, AttributeError):
            pass
        self._canvas = None
        self._dock = None
