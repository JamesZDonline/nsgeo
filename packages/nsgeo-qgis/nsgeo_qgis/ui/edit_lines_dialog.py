"""Edit a grid's lines in one table, with a tab per job and a panel under it for changing many
lines at once (line editing spec §4.1, edit lines layout spec §4.1).

Label, Offset, Dir, Start, Scale, Destagger and Spacing (GPS lines) and Grid are editable;
Kind, Traces, Length, Picks and Note come from the line. Scale and Destagger (m) are the placement
corrections (placement corrections plan, call 9): its box sets either on
the selection, and "Fit to grid edges" puts each selected line's first and
last traces on the grid's two edges (a line with no recorded length is named
on the status line and left alone). Start is editable here although it is not in
ImportDialog: an import derives every Start from the direction and the grid's
length, so a hand-typed one would be lost on the next replan, while this table
holds each row's edit as a `LineEdit` against the placement it saw, so a typed
Start sticks (and a flip or a move still keeps the line's inset from its edge,
by the same rule, because they all go through `line_edit.py`).

Modeless, like ImportDialog (plugin_parts/line_edits_flow.py's open_edit_lines_dialog is the
pattern): show() plus the finished signal, never exec(). The toolbar and the
Survey dock stay clickable while it is open, so the site can close or be
replaced, the grid can be removed, and a line can be edited elsewhere. The
table reads the grid's lines when it opens and again after each Apply, and not
otherwise. Apply and OK re-check everything (spec call 14) -- the site's identity,
the grid, and each line's placement against the one the table saw, which
`SiteSession.edit_lines` does and reports as skipped lines. Apply writes and keeps the
table open; Cancel (and Escape, and the close button) after an Apply puts every
applied line and the survey order back as they were when the dialog opened, and
`put_back_error` says why when it could not. Every method that
reads the grid or the frames catches KeyError (a grid gone) and ProjectError
(no site open) and says so on the status line instead of raising, because most
of them are reached from a signal, where an uncaught exception is swallowed.
Each of those slots also ends in a broad `except Exception` that reports
through `_failed` (status line and message log), so nothing else can escape
either (line editing spec §3 call 14).
"""

from __future__ import annotations

import contextlib
import dataclasses
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from nsgeo.destagger import GPS, TAPE, EnvelopeBins
from nsgeo.geometry import (
    ANCHOR_ALL,
    MIN_VOTE_M,
    Grid,
    GridPlacement,
    TrackPlacement,
    grid_run,
)
from nsgeo.mag import MagSetup
from nsgeo.model import Line
from nsgeo.project import ProjectError
from qgis.core import Qgis, QgsMessageLog
from qgis.PyQt.QtCore import QItemSelection, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QFocusEvent, QGuiApplication
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.destagger_job import (
    JobLine,
    MagMeasureJob,
    MeasureJob,
    measure_summary,
    tape_ruled,
)
from nsgeo_qgis.edit_lines_panel import (
    CANCEL_NOTE,
    CONTROLS,
    HELP,
    MAG,
    NONE,
    ORDER_HINT,
    Reach,
    RowFacts,
    parse_number,
    parse_scale,
    parse_smooth,
    reach,
)
from nsgeo_qgis.line_edit import (
    SAME_M,
    EditOutcome,
    LineEdit,
    TrackEdit,
    fit_scale,
    length_along,
    placement_note,
    put_back,
    same_placement,
    span_m,
    traverse_key,
    traverse_row,
    width_across,
)
from nsgeo_qgis.refine import Refiner
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.value_box import ValueBox
from nsgeo_qgis.ui.wheel_guard import guard_wheel

(
    COL_LABEL,
    COL_KIND,
    COL_OFFSET,
    COL_DIR,
    COL_START,
    COL_GRID,
    COL_SPACING,
    COL_SMOOTH,
    COL_TRACES,
    COL_LENGTH,
    COL_SCALE,
    COL_DESTAGGER,
    COL_PICKS,
    COL_NOTE,
) = range(14)
HEADERS = [
    "Label",
    "Kind",
    "Offset (m)",
    "Dir",
    "Line start (m)",
    "Grid",
    "Spacing",
    "Smooth (m)",
    "Traces",
    "Length (m)",
    "Scale",
    "Destagger (m)",
    "Picks",
    "Note",
]
# One tab per job (#299). The table keeps every row and edit; a tab chooses the columns shown.
TAB_LINE_UP, TAB_PLACEMENT, TAB_GPS = "lineup", "placement", "gps"
TAB_TITLES = {
    TAB_LINE_UP: "Alignment",
    TAB_PLACEMENT: "Fix placement",
    TAB_GPS: "GPS lines",
}
TAB_DOT = " ●"
TAB_COLUMNS: dict[str, tuple[int, ...]] = {
    TAB_LINE_UP: (COL_LABEL, COL_KIND, COL_DIR, COL_LENGTH, COL_SCALE, COL_DESTAGGER, COL_NOTE),
    TAB_PLACEMENT: (
        COL_LABEL,
        COL_KIND,
        COL_OFFSET,
        COL_DIR,
        COL_START,
        COL_GRID,
        COL_TRACES,
        COL_LENGTH,
        COL_PICKS,
        COL_NOTE,
    ),
    TAB_GPS: (COL_LABEL, COL_KIND, COL_SPACING, COL_SMOOTH, COL_TRACES, COL_LENGTH, COL_NOTE),
}
MAG_COLUMNS = (COL_LABEL, COL_DIR, COL_LENGTH, COL_SCALE, COL_DESTAGGER, COL_NOTE)
# The columns whose pending change puts the dot on a tab. Label is a placement matter.
TAB_CHANGES: dict[str, tuple[int, ...]] = {
    TAB_LINE_UP: (COL_SCALE, COL_DESTAGGER),
    TAB_PLACEMENT: (COL_LABEL, COL_OFFSET, COL_DIR, COL_START, COL_GRID),
    TAB_GPS: (COL_SPACING, COL_SMOOTH),
}
ON_ANOTHER_GRID = "on another grid"
# Grid is a combo box in its cell, not an editable item.
EDITABLE = {COL_LABEL, COL_OFFSET, COL_DIR, COL_START, COL_SCALE, COL_DESTAGGER, COL_SMOOTH}
SCALE_TIP = (
    "Grid metres per metre the wheel recorded. Fit to grid edges sets it so the "
    "line's first and last traces sit on the grid's two edges. 1 leaves the line "
    "as recorded."
)
DESTAGGER_TIP = (
    "Moves every trace of the line this far forward along its direction of "
    "travel, kept apart from Line start. If features on lines walked one way sit "
    "behind the same features on lines walked the other way, increase it."
)
MEASURE_TIP = (
    "Works out the destagger from the grid's own data: every line on the grid is "
    "compared with its neighbours walked the other way, over the whole record, "
    "whatever is selected. The selection only chooses which rows get filled: each "
    "selected row gets the grid's value, or its own when it clearly differs, in the "
    "Destagger column. The box is left as it is. Nothing is written until Apply or OK."
)
MAG_SCALE_TIP = (
    "Grid metres per metre walked. 1 leaves the traverse as recorded; type a stretch "
    "when the walk was shorter or longer than the grid."
)
MAG_DESTAGGER_TIP = (
    DESTAGGER_TIP + " On a magnetometer grid each traverse moves along the way it was "
    "walked, so outbound and return traverses move opposite ways."
)
MAG_MEASURE_TIP = (
    "Works out the destagger from the grid's own readings: every traverse is compared "
    "with its neighbours walked the other way, over its whole length, whatever is "
    "selected. The grid's steps (Zero the grid, Destripe, Despike) are not used, and "
    "nothing is compared across missing readings. The selection only chooses which rows "
    "get filled: each selected traverse gets the grid's value, or its own when it clearly "
    "differs, in the Destagger column. The box is left as it is. Nothing is written until "
    "Apply or OK."
)
MAG_MEASURE_NO_TARGETS = "Select the traverses to fill, then press Measure."
MAG_FILE_REPLACED = (
    "The grid's file or its setup changed since this table opened, so nothing was "
    "measured. Close Edit lines and open it again."
)
# A magnetometer row can change only these two cells.
MAG_EDITABLE = {COL_SCALE, COL_DESTAGGER}
SPACING_TIP = (
    "True distance draws each trace at its distance along the GPS track, with gaps where "
    "the cart was carried. Even draws one column per trace, as before, so every trace can "
    "be seen."
)
SPACING_CHOICES = ("True distance", "Even")
SPACING_SKIP = "Left {n} tape line(s) alone: Spacing applies to GPS lines only."
GPS_TIP = "A GPS line is placed by its track: Offset, Dir, Line start and Scale do not apply."
SMOOTH_TIP = (
    "Lines placed without RTK only: averages each GPS fix with those within half this "
    "distance along the track. 0 places them as recorded."
)
SMOOTH_NA_TIP = "Smoothing is for GPS lines placed without RTK."
SMOOTH_SKIP = "Left {n} line(s) alone: Smooth applies to GPS lines placed without RTK only."
GPS_SKIP = "Left {n} GPS line(s) alone: {what} applies to tape lines only."
AT_AN_ANGLE = "Left {n} GPS line(s) alone: they run at an angle to the grid's axes."
TOO_SHORT_TO_RULE = "Left {n} GPS line(s) alone: too short to place on the grid's ruler."
# The cells a GPS row cannot change: the track places it, not a tape.
GPS_BLANK = (COL_OFFSET, COL_DIR, COL_START, COL_SCALE)
MEASURE_PROGRESS_MS = 200
MEASURE_STOPPED = "Measure stopped. Nothing was changed."
MEASURE_DISCARDED = (
    "The table changed while measuring, so the results were not used. Press Measure again."
)
MEASURE_SITE_CHANGED = "The site changed while measuring, so the results were not used."
MEASURE_NO_TARGETS = "Select the lines to fill, then press Measure."
# The chip next to each control (#299): one stylesheet, three looks, chosen by its `tone`.
CHIP_STYLE = (
    'QLabel[tone="all"] { color: #1b6e2d; }'
    'QLabel[tone="some"] { color: #9a5b00; }'
    'QLabel[tone="none"] { color: #777777; }'
)
HELP_STYLE = "QLabel { color: #666666; }"
# The background of every cell whose field differs from the placement the
# table saw, so a change is visible before OK.
CHANGED = QColor(255, 236, 179)


def _too_short_to_rule(line: Line, frames: Mapping[str, Grid], grid: Grid) -> bool:
    """Whether a GPS line has no ruler for being too short (fewer than 2 traces, or under
    `MIN_VOTE_M` from its first trace to its last), rather than for its angle."""
    if line.n_traces < 2:
        return True
    local = grid.to_local(line.trace_coords(frames))
    if grid_run(local).axis is not None:
        return False
    return math.hypot(*(float(v) for v in local[-1] - local[0])) < MIN_VOTE_M


@dataclasses.dataclass
class _MeasureRun:
    """What Measure captured on the GUI thread when it was pressed."""

    site: object
    snapshot: dict[str, GridPlacement | TrackPlacement]
    targets: list[str]
    labels: dict[str, str]
    job: MeasureJob | MagMeasureJob
    paths: dict[str, str]  # row key -> resolved file path, the cache's key (GPR only)
    gps_note: str = ""  # the GPS rows Measure left alone: at an angle, or too short


class _PopupFocusCombo(QComboBox):
    """A Grid combo that hands focus back when its popup closes, however it
    closes: a pick, Escape or a click away (#176)."""

    def __init__(self, give_back: Callable[[], None]) -> None:
        super().__init__()
        self._give_back = give_back

    def hidePopup(self) -> None:  # noqa: N802 -- Qt override
        super().hidePopup()
        try:
            self._give_back()
        except Exception as exc:  # noqa: BLE001 -- a Qt override
            QgsMessageLog.logMessage(
                f"grid combo focus: {exc!r}", "nsgeo", Qgis.MessageLevel.Warning
            )

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 -- Qt override
        # Qt 6: the popup is its own window and the dialog is re-activated
        # after hidePopup returns, so Qt's popup-close focus restore can land
        # here afterwards. Focus coming back from our own popup goes on to
        # the table.
        super().focusInEvent(event)
        try:
            if event.reason() == Qt.FocusReason.PopupFocusReason:
                self._give_back()
        except Exception as exc:  # noqa: BLE001 -- a Qt override
            QgsMessageLog.logMessage(
                f"grid combo focus: {exc!r}", "nsgeo", Qgis.MessageLevel.Warning
            )


class _EnterSpin(QDoubleSpinBox):
    """The Shift amount: Enter presses Shift instead of the dialog's OK (#299 walk). A spin box
    passes Enter on to the dialog, whose default button would close it without shifting."""

    def __init__(self, on_enter: Callable[[], None]) -> None:
        super().__init__()
        self._on_enter = on_enter

    def keyPressEvent(self, event) -> None:  # noqa: N802 -- Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.interpretText()
            event.accept()
            try:
                self._on_enter()
            except Exception as exc:  # noqa: BLE001 -- a Qt override
                QgsMessageLog.logMessage(
                    f"shift amount: {exc!r}", "nsgeo", Qgis.MessageLevel.Warning
                )
            return
        super().keyPressEvent(event)


class _CurrentPage(QWidget):
    """The panel's pages, one at a time, as tall as the page on show. (A QStackedWidget is as
    tall as its tallest page, which left the table three or four rows on a laptop; spec §5.)
    It has the stack's few methods: addWidget, widget, currentIndex and setCurrentIndex."""

    def __init__(self) -> None:
        super().__init__()
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._pages: list[QWidget] = []
        self._current = 0

    def addWidget(self, page: QWidget) -> int:  # noqa: N802 -- the stack's name
        self._column.addWidget(page)
        self._pages.append(page)
        page.setVisible(len(self._pages) == 1)
        return len(self._pages) - 1

    def widget(self, index: int) -> QWidget:
        return self._pages[index]

    def currentIndex(self) -> int:  # noqa: N802 -- the stack's name
        return self._current

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 -- the stack's name
        self._current = index
        for i, page in enumerate(self._pages):
            page.setVisible(i == index)
        self.updateGeometry()


class EditLinesDialog(QDialog):
    def __init__(
        self,
        session: SiteSession,
        grid_id: str,
        *,
        select: Sequence[str] = (),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.grid_id = grid_id
        self.outcome: EditOutcome | None = None
        # Identifies the site accept() may write into (see the module docstring).
        self._opened_against = session.json_path
        self._updating = False
        self._box_refused = False
        self._pending = False  # some row differs from what it was read as, or the order does
        self.put_back_outcome: EditOutcome | None = None
        self.put_back_error = ""  # why Cancel could not put the lines back, for the opener
        self._applied: list[str] = []  # every key written since opening, first write first
        self._wrote = False  # an Apply or OK changed a line or the order
        self._reordered = False
        self._left_grid = False  # an applied line left this grid
        self._order: list[str] = []
        self._edits: dict[str, LineEdit | TrackEdit] = {}
        self._walked: dict[str, float] = {}  # a GPS row's walked length, m, without its destagger
        self._traces: dict[str, int] = {}
        self._per_metre: dict[str, float] = {}
        self._picks: dict[str, int] = {}
        # Per row, the edit its facts were read for and the facts (see `_facts`).
        self._facts_cache: dict[str, tuple[LineEdit | TrackEdit, RowFacts]] = {}
        self._grid_ids: list[str] = []
        # A magnetometer grid lists its file's traverses, not lines (mag plan B, Q2-Q4).
        self._mag = False
        # The file the traverses were listed from (key, setup, rows, readings): Measure
        # refuses another file, or this one under another setup, whose traverses would
        # not be the rows the table shows.
        self._mag_seen: tuple[str, MagSetup, int, int] | None = None
        # Measure (#159): created before the first _refresh, which reads `busy`.
        self._measurer = Refiner(self)
        self._bins: dict[str, EnvelopeBins] = {}
        self._run: _MeasureRun | None = None
        self._progress = QTimer(self)
        self._progress.timeout.connect(self._show_progress)
        with contextlib.suppress(KeyError):  # the grid is gone: an empty table, _refresh says why
            self._mag = session.grid(grid_id).instrument == "mag" if session.site else False
        self._editable = MAG_EDITABLE if self._mag else EDITABLE
        try:
            if self._mag:
                self._grid_ids = [grid_id]
                mag = session.mag.mag_file_on(grid_id)
                if mag is not None:
                    mag_key = session.mag.mag_key(mag)
                    self._mag_seen = (mag_key, mag.setup, mag.n_rows, mag.n_readings)
                    for t in mag.traverses(session.grid(grid_id)):
                        key = traverse_key(mag_key, t.row)
                        self._order.append(key)
                        self._edits[key] = LineEdit(key, seen=t.placement)
                        self._traces[key] = mag.n_readings
                        self._per_metre[key] = mag.setup.readings_per_metre
                        self._picks[key] = 0
            else:
                self._grid_ids = [g.id for g in session.gpr_grids()] if session.site else []
                for key in session.keys_on_grid(grid_id):
                    self._order.append(key)
                    self._read_line(key)
        except (KeyError, ProjectError):
            pass  # an empty table; _refresh says why
        # What Cancel puts back: the placements, the survey order and the grid's remembered
        # slice lines as they were when the dialog opened.
        self._opened = {k: e.seen for k, e in self._edits.items()}
        self._opened_order = list(self._order)
        self._opened_slice_lines: list[str] | None = None
        if session.site is not None:
            remembered = session.site.slice_sources.get(grid_id, {}).get("lines")
            if isinstance(remembered, list):
                self._opened_slice_lines = list(remembered)

        self.setWindowTitle(
            f"Edit lines · {grid_id} · magnetometer" if self._mag else f"Edit lines · {grid_id}"
        )
        # The panel grew by two rows, so open taller and let the table take
        # the extra height (placement corrections plan, Ruling C1), but never
        # taller than 90% of the screen, so OK and Cancel clear a taskbar.
        screen = self.screen() or QGuiApplication.primaryScreen()
        wanted = 760
        if screen is not None:
            wanted = min(wanted, int(0.9 * screen.availableGeometry().height()))
        self.resize(1100, wanted)
        layout = QVBoxLayout(self)
        self.header_label = QLabel("")
        layout.addWidget(self.header_label)

        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        # A mag grid has no tab bar: its one view is the Line up content (spec §4.2).
        names = [TAB_LINE_UP] if self._mag else [TAB_LINE_UP, TAB_PLACEMENT]
        if any(isinstance(e, TrackEdit) for e in self._edits.values()):
            names.append(TAB_GPS)
        for name in names:
            self.tabs.setTabData(self.tabs.addTab(TAB_TITLES[name]), name)
        if self._mag:
            self.tabs.hide()
        layout.addWidget(self.tabs)

        self.table = QTableWidget(len(self._order), len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        scale_tip = MAG_SCALE_TIP if self._mag else SCALE_TIP
        destagger_tip = MAG_DESTAGGER_TIP if self._mag else DESTAGGER_TIP
        self.table.horizontalHeaderItem(COL_SCALE).setToolTip(scale_tip)
        self.table.horizontalHeaderItem(COL_DESTAGGER).setToolTip(destagger_tip)
        self.table.horizontalHeaderItem(COL_SPACING).setToolTip(SPACING_TIP)
        self.table.horizontalHeaderItem(COL_SMOOTH).setToolTip(SMOOTH_TIP)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._make_row_widgets()
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 1)

        self._make_controls()
        self.panel = _CurrentPage()
        self._pages: dict[str, int] = {}
        if self._mag:
            self._pages[TAB_LINE_UP] = self.panel.addWidget(self._mag_page())
            # Only Scale and Destagger apply to a traverse (Q4). Measure is M19b; Fit is left
            # out because a return traverse's start sits at the far end.
            for w in self._unused_on_mag():
                w.hide()
        else:
            self._pages[TAB_LINE_UP] = self.panel.addWidget(self._line_up_page())
            self._pages[TAB_PLACEMENT] = self.panel.addWidget(self._placement_page())
            self._pages[TAB_GPS] = self.panel.addWidget(self._gps_page())
        layout.addWidget(self.panel)
        # The survey order as last read, for the placement tab's dot (reset by an Apply).
        self._order_read = list(self._order)
        self._tab_marks: set[str] = set()
        self.tabs.currentChanged.connect(self._tab_changed)
        self._show_tab(TAB_LINE_UP)

        self.status = QLabel("")
        self.status.setWordWrap(True)  # a long summary wraps, not widens the dialog
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.apply_button = self.buttons.addButton(QDialogButtonBox.StandardButton.Apply)
        self.apply_button.clicked.connect(self.apply)
        self.apply_button.setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        for box in self._boxes():
            box.textEdited.connect(self._update_apply)
            box.textChanged.connect(self._update_apply)
        layout.addWidget(self.buttons)

        self._refresh()
        self.select_keys(select)

    def _make_row_widgets(self) -> None:
        """A Grid combo per row (a row's index is captured by its slots, so a table that lost
        rows is made again). The Spacing combos are made by `_render`."""
        self._combos: list[QComboBox] = []
        self._spacing_combos: dict[int, QComboBox] = {}  # by row; `_render` keeps them
        self.table.setRowCount(0)  # drops the old rows' widgets
        self.table.setRowCount(len(self._order))
        for r in range(0 if self._mag else len(self._order)):
            combo = _PopupFocusCombo(self._focus_table)
            combo.addItems(self._grid_ids)
            combo.currentTextChanged.connect(lambda text, r=r: self._on_grid_picked(r, text))
            guard_wheel(combo, self.table)
            combo.activated.connect(self._focus_table)
            self.table.setCellWidget(r, COL_GRID, combo)
            self._combos.append(combo)

    def _read_line(self, key: str) -> None:
        """Read `key`'s line into a fresh edit against its current placement, with its traces,
        walked length and picks."""
        session = self.session
        line = session.line_for_key(key)
        if isinstance(line.placement, TrackPlacement):
            self._edits[key] = TrackEdit(key, seen=line.placement)
            walked = line.distance_along()
            self._walked[key] = float(walked[-1] - walked[0]) if len(walked) else 0.0
        else:
            self._edits[key] = LineEdit(key, seen=line.placement)  # type: ignore[arg-type]
        self._traces[key] = line.n_traces
        self._per_metre[key] = line.header.traces_per_metre
        self._picks[key] = len(session.picks.picks_for(key))

    # ---- layout: the controls, and a page of them per tab ----------------------------
    def _make_controls(self) -> None:
        """Every control the panel has. A page lays out the ones its tab needs; a mag grid
        hides the rest."""
        scale_tip = MAG_SCALE_TIP if self._mag else SCALE_TIP
        destagger_tip = MAG_DESTAGGER_TIP if self._mag else DESTAGGER_TIP
        self.order_hint = QLabel(ORDER_HINT)
        self.order_hint.setWordWrap(True)
        self.start_box = ValueBox(parse_number, 3, word=True)
        self.start_box.committed.connect(self.set_start)
        self.start_box.refused.connect(self._box_said)
        self.snap_button = QPushButton("Snap to grid edge")
        self.snap_button.clicked.connect(self.snap_to_edge)
        self.scale_box = ValueBox(parse_scale, 4)
        self.scale_box.committed.connect(self.set_scale)
        self.scale_box.refused.connect(self._box_said)
        self.scale_box.setToolTip(scale_tip)
        self.fit_button = QPushButton("Fit to grid edges")
        self.fit_button.clicked.connect(self.fit_to_edges)
        self.fit_button.setToolTip(SCALE_TIP)
        self.destagger_box = ValueBox(parse_number, 3)
        self.destagger_box.committed.connect(self.set_destagger)
        self.destagger_box.refused.connect(self._box_said)
        self.destagger_box.setToolTip(destagger_tip)
        self.measure_button = QPushButton("Measure")
        self.measure_button.setToolTip(MAG_MEASURE_TIP if self._mag else MEASURE_TIP)
        self.measure_button.clicked.connect(self.measure)
        self.true_spacing_button = QPushButton("True distance")
        self.true_spacing_button.clicked.connect(lambda: self.set_spacing(False))
        self.even_spacing_button = QPushButton("Even")
        self.even_spacing_button.clicked.connect(lambda: self.set_spacing(True))
        for w in (self.true_spacing_button, self.even_spacing_button):
            w.setToolTip(SPACING_TIP)
        self.smooth_box = ValueBox(parse_smooth, 1)
        self.smooth_box.committed.connect(self.set_smooth)
        self.smooth_box.refused.connect(self._box_said)
        self.smooth_box.setToolTip(SMOOTH_TIP)
        self.shift_button = QPushButton("Shift")
        self.offset_spin = _EnterSpin(self.shift_button.click)  # nothing while Shift is greyed
        self.offset_spin.setRange(-1e4, 1e4)
        self.offset_spin.setDecimals(3)
        self.offset_spin.setValue(0.5)
        self.shift_button.clicked.connect(lambda: self.shift_offset(self.offset_spin.value()))
        self.flip_button = QPushButton("Flip")
        self.flip_button.clicked.connect(self.flip)
        self.grid_combo = QComboBox()
        self.grid_combo.addItems(self._grid_ids)
        self.move_button = QPushButton("Move")
        self.move_button.clicked.connect(lambda: self.move_to(self.grid_combo.currentText()))
        self.up_button = QPushButton("↑")
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        self.down_button = QPushButton("↓")
        self.down_button.clicked.connect(lambda: self.move_selected(1))
        self._make_chips()

    def _make_chips(self) -> None:
        """A chip (which selected lines the control changes) and a help line per control the
        grid shows: every control on a GPR grid; Scale, Destagger and Measure on a mag grid."""
        shown = ("scale", "destagger", "measure") if self._mag else CONTROLS
        self.chips: dict[str, QLabel] = {}
        self.help_labels: dict[str, QLabel] = {}
        for control in shown:
            chip = QLabel("")
            chip.setStyleSheet(CHIP_STYLE)
            chip.setProperty("tone", NONE)
            self.chips[control] = chip
            help_label = QLabel(HELP[f"mag_{control}" if self._mag else control])
            help_label.setWordWrap(True)
            help_label.setStyleSheet(HELP_STYLE)
            self.help_labels[control] = help_label
        # What each control is made of: the widgets a chip of "none" disables.
        widgets: dict[str, tuple[QWidget, ...]] = {
            "scale": (self.scale_box,),
            "fit": (self.fit_button,),
            "destagger": (self.destagger_box,),
            "measure": (self.measure_button,),
            "start": (self.start_box,),
            "snap": (self.snap_button,),
            "shift": (self.offset_spin, self.shift_button),
            "flip": (self.flip_button,),
            "move": (self.grid_combo, self.move_button),
            "spacing": (self.true_spacing_button, self.even_spacing_button),
            "smooth": (self.smooth_box,),
        }
        self._control_widgets = {c: w for c, w in widgets.items() if c in self.chips}

    def _unused_on_mag(self) -> list[QWidget]:
        return [
            self.order_hint,
            self.start_box,
            self.snap_button,
            self.fit_button,
            self.true_spacing_button,
            self.even_spacing_button,
            self.smooth_box,
            self.offset_spin,
            self.shift_button,
            self.flip_button,
            self.grid_combo,
            self.move_button,
            self.up_button,
            self.down_button,
        ]

    @staticmethod
    def _control_row(*items: QWidget | str, tip: str = "") -> QHBoxLayout:
        """A row of controls; a string is its label, with `tip` on it."""
        row = QHBoxLayout()
        for item in items:
            if isinstance(item, str):
                item = QLabel(item)
                item.setToolTip(tip)
            row.addWidget(item)
        row.addStretch(1)
        return row

    def _control(self, control: str, *items: QWidget | str, tip: str = "") -> QVBoxLayout:
        """A control's row, its chip at the end of it, and its help line underneath."""
        row = self._control_row(*items, tip=tip)
        row.insertWidget(row.count() - 1, self.chips[control])
        column = QVBoxLayout()
        column.setSpacing(2)
        column.addLayout(row)
        column.addWidget(self.help_labels[control])
        return column

    @staticmethod
    def _group(title: str, *rows: QLayout | QWidget | None, columns: int = 1) -> QGroupBox:
        """A titled box of controls, one under another or in `columns` columns. A control
        followed by None, or last in its row, widens over the cells it leaves empty."""
        box = QGroupBox(title)
        if columns > 1:
            grid = QGridLayout(box)
            for i, row in enumerate(rows):
                if row is None:
                    continue
                r, c = divmod(i, columns)
                span = 1
                while c + span < columns and (i + span >= len(rows) or rows[i + span] is None):
                    span += 1
                grid.addLayout(row, r, c, 1, span)  # type: ignore[arg-type]
            return box
        column = QVBoxLayout(box)
        for row in rows:
            if isinstance(row, QWidget):
                column.addWidget(row)
            else:
                column.addLayout(row)
        return box

    def _line_up_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.order_hint)
        side = QHBoxLayout()
        side.addWidget(
            self._group(
                "Scale",
                self._control("scale", "Scale", self.scale_box, tip=SCALE_TIP),
                self._control("fit", self.fit_button),
            )
        )
        side.addWidget(
            self._group(
                "Destagger",
                self._control("destagger", "Destagger (m)", self.destagger_box, tip=DESTAGGER_TIP),
                self._control("measure", self.measure_button),
            )
        )
        column.addLayout(side)
        return page

    def _placement_page(self) -> QWidget:
        page = QWidget()
        side = QHBoxLayout(page)  # side by side, so the table keeps its height on a laptop
        side.setContentsMargins(0, 0, 0, 0)
        side.addWidget(
            self._group(
                "Where the lines sit · tape lines",
                self._control("start", "Line start (m)", self.start_box),
                self._control("snap", self.snap_button),
                self._control("shift", "Shift line(s) by (m)", self.offset_spin, self.shift_button),
                None,  # Flip on a row of its own: it is not part of Shift (#299 walk)
                self._control("flip", self.flip_button),
                columns=2,
            ),
            3,
            Qt.AlignmentFlag.AlignTop,
        )
        side.addWidget(
            self._group(
                "Grid and order · all lines",
                self._control("move", "Move to grid", self.grid_combo, self.move_button),
                self._control("order", "Order", self.up_button, self.down_button),
            ),
            2,
            Qt.AlignmentFlag.AlignTop,
        )
        return page

    def _gps_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(
            self._group(
                "GPS lines only",
                self._control(
                    "spacing",
                    "Spacing",
                    self.true_spacing_button,
                    self.even_spacing_button,
                    tip=SPACING_TIP,
                ),
                self._control("smooth", "Smooth (m)", self.smooth_box, tip=SMOOTH_TIP),
            )
        )
        return page

    def _mag_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(
            self._group(
                "Alignment",
                self._control("scale", "Scale", self.scale_box, tip=MAG_SCALE_TIP),
                self._control(
                    "destagger", "Destagger (m)", self.destagger_box, tip=MAG_DESTAGGER_TIP
                ),
                self._control("measure", self.measure_button),  # M19b Plan B
            )
        )
        return page

    # ---- tabs --------------------------------------------------------------------
    def tab_names(self) -> list[str]:
        return [self.tabs.tabData(i) for i in range(self.tabs.count())]

    def current_tab(self) -> str:
        return self.tabs.tabData(self.tabs.currentIndex())

    def show_tab(self, name: str) -> None:
        """Switch to a tab by name; `KeyError` for one this grid does not show."""
        names = self.tab_names()
        if name not in names:
            raise KeyError(name)
        self.tabs.setCurrentIndex(names.index(name))
        self._show_tab(name)

    def _tab_changed(self, _index: int) -> None:
        try:
            self._show_tab(self.current_tab())
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _show_tab(self, name: str) -> None:
        """The columns and the panel of a tab; the rows and the selection are untouched."""
        shown = MAG_COLUMNS if self._mag else TAB_COLUMNS[name]
        for col in range(len(HEADERS)):
            self.table.setColumnHidden(col, col not in shown)
        self.panel.setCurrentIndex(self._pages[name])

    def _mark_tabs(self, marked: set[str]) -> None:
        """A dot after the title of every tab holding a change not yet applied."""
        self._tab_marks = marked
        for i, name in enumerate(self.tab_names()):
            self.tabs.setTabText(i, TAB_TITLES[name] + (TAB_DOT if name in marked else ""))

    # ---- reading --------------------------------------------------------------
    @property
    def opened_against(self) -> Any:
        """The site's json path this table read its lines from; the opener
        replaces a table whose site is no longer the open one."""
        return self._opened_against

    def keys(self) -> list[str]:
        return list(self._order)

    def edit_for(self, key: str) -> LineEdit | TrackEdit:
        return self._edits[key]

    def _unavailable(self, exc: Exception | None = None) -> str:
        """Why the grid or frames could not be read: no site, this table's own
        grid gone, or (a KeyError carrying its id) some other grid."""
        if not self.session.is_open:
            return "no site is open"
        try:
            self._grid()
        except KeyError:
            return f"grid {self.grid_id!r} no longer exists"
        if isinstance(exc, KeyError) and exc.args:
            return f"grid {exc.args[0]!r} no longer exists"
        return f"grid {self.grid_id!r} no longer exists"

    @staticmethod
    def _target_gone(edit: LineEdit | TrackEdit, frames: Mapping[str, Grid]) -> bool:
        """The grid the row was sent to has since left the site."""
        return (edit.grid_id or edit.seen.grid_id) not in frames

    def _live(self, edit: LineEdit | TrackEdit, frames: Mapping[str, Grid]) -> LineEdit | TrackEdit:
        """`edit` without a move to a grid that no longer exists, so the row
        can still be read and acted on (moved back, flipped). The Start a move
        derived goes with it; the rest of the edit stays."""
        if edit.grid_id is None or not self._target_gone(edit, frames):
            return edit
        if isinstance(edit, TrackEdit):
            return dataclasses.replace(edit, grid_id=None)
        return dataclasses.replace(edit, grid_id=None, start_along=None)

    def _changes(self, edit: LineEdit | TrackEdit, frames: Mapping[str, Grid]) -> bool:
        """Whether OK has something to do for `edit`. A move to a grid that is
        gone counts, so `edit_lines` skips it and names it (spec call 14)."""
        return self._target_gone(edit, frames) and edit.grid_id is not None or edit.changes(frames)

    def _frames(self) -> Mapping[str, Grid]:
        """The site's frames. `ProjectError` when no site is open."""
        site = self.session.site
        if site is None:
            raise ProjectError("no site is open")
        return site.frames

    def _grid(self) -> Grid:
        return self.session.grid(self.grid_id)

    # ---- selection ------------------------------------------------------------
    def selected_keys(self) -> list[str]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self._order[r] for r in rows if r < len(self._order)]

    def select_keys(self, keys: Iterable[str]) -> None:
        # One step, with no empty selection in between: that would grey the panel and Qt
        # would take the keyboard from a box the user is typing in.
        wanted = set(keys)
        model = self.table.selectionModel()
        chosen = QItemSelection()
        for r, key in enumerate(self._order):
            if key in wanted:
                chosen.select(self.table.model().index(r, 0), self.table.model().index(r, 0))
        model.select(
            chosen,
            model.SelectionFlag.ClearAndSelect | model.SelectionFlag.Rows,
        )
        self._selection_changed()

    def _say(self, text: str, tooltip: str = "") -> None:
        """The status line; its tooltip is the full text when the line is capped."""
        self.status.setText(text)
        self.status.setToolTip(tooltip)

    def _box_said(self, text: str) -> None:
        """A value box refused what was typed in it."""
        try:
            self._box_refused = True
            self._say(text)
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _failed(self, exc: Exception) -> None:
        """The last-resort report of a slot: the specific handlers give the
        good messages, this one makes sure nothing is swallowed silently."""
        message = f"unexpected error in Edit lines: {exc}"
        QgsMessageLog.logMessage(message, "nsgeo", Qgis.MessageLevel.Critical)
        with contextlib.suppress(Exception):  # a dying widget must not raise from here
            self._say(message)

    def _selection_changed(self) -> None:
        try:
            self._update_panel()
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _update_panel(self) -> None:
        sel = self.selected_keys()
        rows = [self._order.index(k) for k in sel]
        # P8: Stop stays reachable with nothing selected while a measure runs.
        self.panel.setEnabled(bool(sel) or self._measurer.busy)
        self.measure_button.setText("Stop" if self._measurer.busy else "Measure")
        reaches = self._update_chips(sel)
        for control, widgets in self._control_widgets.items():
            if control in reaches:  # a control that reaches no selected line is greyed
                on = reaches[control].applies > 0 or (control == "measure" and self._measurer.busy)
                for w in widgets:
                    w.setEnabled(on)
        # The order buttons reach every line; the table's ends are what disable them.
        self.up_button.setEnabled(bool(rows) and min(rows) > 0)
        self.down_button.setEnabled(bool(rows) and max(rows) < len(self._order) - 1)
        self._show_boxes(sel)

    def _update_chips(self, sel: Sequence[str]) -> dict[str, Reach]:
        """Say on each chip how many of the selected lines its control will change, and why
        it leaves the rest (spec §4.5). Empty chips when the grid or site is gone."""
        try:
            frames = self._frames()
            facts = [self._facts(k, frames) for k in sel]
        except (KeyError, ProjectError):
            facts = None  # `_refresh` says why
        reaches = {}
        compared = 0
        if facts is not None:
            # The rows Measure would actually compare: on this grid, and ruled.
            compared = sum(1 for k in self._order if not self._facts(k, frames).measure_skip)
        for control, chip in self.chips.items():
            if facts is None:
                chip.setText("")
                tone = NONE
            else:
                r = reaches[control] = reach(control, facts, compared=compared)
                chip.setText(r.text)
                tone = r.tone
            if chip.property("tone") != tone:
                chip.setProperty("tone", tone)
                chip.style().unpolish(chip)
                chip.style().polish(chip)
        return reaches

    def _facts(self, key: str, frames: Mapping[str, Grid]) -> RowFacts:
        """What the reach rules need to know of a row. Kept until the row's edit changes, so a
        selection change does not rule every GPS line again."""
        edit = self._edits[key]
        cached = self._facts_cache.get(key)
        if cached is not None and cached[0] == edit:
            return cached[1]
        label = self._label_of(key)
        if isinstance(edit, TrackEdit):
            facts = RowFacts(
                key,
                label,
                GPS,
                smoothable=self._smoothable(edit),
                measure_skip=self._gps_measure_skip(key, frames),
            )
        elif self._mag:
            facts = RowFacts(key, label, MAG)
        else:
            placed = self._live(edit, frames).placed(frames)
            span = span_m(self._traces[key], self._per_metre[key])
            length = length_along(frames[placed.grid_id], placed.axis)
            fitted = fit_scale(span, length) if span > 0 and length > 0 else None
            facts = RowFacts(
                key,
                label,
                TAPE,
                has_length=span > 0,
                fitted_scale=fitted,
                measure_skip=ON_ANOTHER_GRID if placed.grid_id != self.grid_id else "",
            )
        self._facts_cache[key] = (edit, facts)
        return facts

    def _show_boxes(self, sel: Sequence[str]) -> None:
        """Each value box shows the selected lines its control reaches (spec §4.4):
        Start and Scale the tape (and mag) rows, Destagger every row, Smooth the GPS rows
        placed without RTK."""
        try:
            frames = self._frames()
            placed = {k: self._live(self._edits[k], frames).placed(frames) for k in sel}
        except (KeyError, ProjectError):
            return  # a grid or the site is gone; `_refresh` says so
        tape = [p for p in placed.values() if not isinstance(p, TrackPlacement)]
        # A box with text typed and not yet finished is left alone: a Measure ending, or a
        # click that takes no focus, must not lose it (spec goal 3).
        shown = (
            (self.start_box, [p.start_along for p in tape]),
            (self.scale_box, [p.scale for p in tape]),
            (self.destagger_box, [p.travel_shift for p in placed.values()]),
            # Smooth shows the GPS rows placed without RTK, the only ones it reaches.
            (
                self.smooth_box,
                [
                    p.smooth_m
                    for k, p in placed.items()
                    if isinstance(p, TrackPlacement) and self._smoothable(self._edits[k])
                ],
            ),
        )
        for box, values in shown:
            if not box.typed():
                box.show_values(values)

    # ---- acting on the selection ------------------------------------------------
    def _apply(
        self,
        change: Callable[[Any, Mapping[str, Grid]], Any],
        *,
        tape_only: str | None = None,
        gps_only: bool = False,
        applies: Callable[[LineEdit | TrackEdit], bool] | None = None,
        skip_note: str = SPACING_SKIP,
    ) -> None:
        """Apply `change` to every selected row. With `tape_only` (what the change
        is called on the status line), GPS rows are counted and left alone; with
        `gps_only`, tape rows are, and the status line says `skip_note`. With `applies`,
        so is every row it refuses."""
        try:
            frames = self._frames()
            dropped: list[str] = []
            gps = 0
            tape = 0
            for key in self.selected_keys():
                edit = self._edits[key]
                if tape_only is not None and isinstance(edit, TrackEdit):
                    gps += 1
                    continue
                if gps_only and not isinstance(edit, TrackEdit):
                    tape += 1
                    continue
                if applies is not None and not applies(edit):
                    tape += 1
                    continue
                if edit.grid_id is not None and self._target_gone(edit, frames):
                    dropped.append(self._drop_note(key, edit))
                self._edits[key] = change(self._live(edit, frames), frames)
            if tape_only is not None and gps:
                dropped.append(GPS_SKIP.format(n=gps, what=tape_only))
            if tape:
                dropped.append(skip_note.format(n=tape))
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
            return
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)
            return
        self._refresh("; ".join(dropped) if dropped else None)

    def _drop_note(self, key: str, edit: LineEdit | TrackEdit) -> str:
        label = self._label_of(key)
        return f"grid {edit.grid_id!r} no longer exists; {label} stays on {edit.seen.grid_id}"

    def set_start(self, value: float) -> None:
        self._apply(
            lambda e, f: dataclasses.replace(e, start_along=float(value)), tape_only="Line start"
        )

    def set_scale(self, value: float) -> None:
        self._apply(lambda e, f: dataclasses.replace(e, scale=float(value)), tape_only="Scale")

    def set_destagger(self, value: float) -> None:
        self._apply(lambda e, f: dataclasses.replace(e, travel_shift=float(value)))

    def set_spacing(self, even: bool) -> None:
        self._apply(
            lambda e, f: dataclasses.replace(e, even=even), gps_only=True, skip_note=SPACING_SKIP
        )

    @staticmethod
    def _smoothable(edit: LineEdit | TrackEdit) -> bool:
        """Smoothing is for a GPS line placed without RTK (the rule the Smooth cell keeps)."""
        return isinstance(edit, TrackEdit) and edit.seen.anchor_on == ANCHOR_ALL

    def set_smooth(self, value: float) -> None:
        """Smooth the selected GPS lines placed without RTK; name the rest and leave them."""
        self._apply(
            lambda e, f: dataclasses.replace(e, smooth_m=float(value)),
            applies=self._smoothable,
            skip_note=SMOOTH_SKIP,
        )

    def _new_spacing_combo(self, row: int) -> QComboBox:
        pick = _PopupFocusCombo(self._focus_table)
        pick.addItems(SPACING_CHOICES)
        pick.setToolTip(SPACING_TIP)
        # The row is read at pick time (`self._order[row]`), never captured as a key.
        pick.currentTextChanged.connect(lambda text, r=row: self._on_spacing_picked(r, text))
        guard_wheel(pick, self.table)
        pick.activated.connect(self._focus_table)
        self.table.setCellWidget(row, COL_SPACING, pick)
        self._spacing_combos[row] = pick
        return pick

    def _on_spacing_picked(self, row: int, text: str) -> None:
        if self._updating or not 0 <= row < len(self._order):
            return
        key = self._order[row]
        try:
            edit = self._edits[key]
            if isinstance(edit, TrackEdit):
                self._edits[key] = dataclasses.replace(edit, even=text == "Even")
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)
            return
        self._refresh()

    def fit_to_edges(self) -> None:
        """Fit every selected line that has a recorded length; name and leave
        the rest (placement corrections plan, call 5). Like `_apply`, but a
        row's span comes from the dialog's own trace counts."""
        try:
            frames = self._frames()
            dropped: list[str] = []
            skipped: list[str] = []
            gps = 0
            for key in self.selected_keys():
                edit = self._edits[key]
                if isinstance(edit, TrackEdit):
                    gps += 1
                    continue
                span = span_m(self._traces[key], self._per_metre[key])
                if not span > 0:  # also catches a NaN from a corrupt header
                    skipped.append(
                        f"{self._label_of(key)} has no "
                        "recorded length to fit, so it was left as it is"
                    )
                    continue
                if edit.grid_id is not None and self._target_gone(edit, frames):
                    dropped.append(self._drop_note(key, edit))
                self._edits[key] = self._live(edit, frames).fitted(span)
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
            return
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)
            return
        notes = dropped + skipped
        if gps:
            notes.append(GPS_SKIP.format(n=gps, what="Fit to grid edges"))
        self._refresh("; ".join(notes) if notes else None)

    def snap_to_edge(self) -> None:
        self._apply(lambda e, f: e.snapped(), tape_only="Line start")

    def shift_offset(self, delta: float) -> None:
        self._apply(lambda e, f: e.shifted(delta, f), tape_only="Offset")

    def flip(self) -> None:
        self._apply(lambda e, f: e.flipped(f), tape_only="Dir")

    def move_to(self, grid_id: str) -> None:
        self._apply(lambda e, f: e.moved_to(grid_id, f))

    def move_selected(self, delta: int) -> None:
        """Move every selected row one place, keeping their order; nothing
        when one would leave the table (the survey order, spec §4.1)."""
        try:
            self._move_selected(delta)
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _move_selected(self, delta: int) -> None:
        sel = self.selected_keys()
        rows = [self._order.index(k) for k in sel]
        if not rows or not min(rows) + delta >= 0 or max(rows) + delta >= len(self._order):
            return
        for r in rows if delta < 0 else reversed(rows):
            self._order[r], self._order[r + delta] = self._order[r + delta], self._order[r]
        self._refresh()
        self.select_keys(sel)

    # ---- measure ----------------------------------------------------------------
    def measure(self) -> None:
        """Start a measure, or stop the one that is running."""
        try:
            self._measure()
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _measure(self) -> None:
        if self._measurer.busy:
            self._measurer.cancel()
            self._progress.stop()
            self._run = None
            self._update_panel()
            self._say(MEASURE_STOPPED)
            return
        problem = self._site_problem()  # the check OK makes, so a stale table refuses too
        if problem:
            self._say(problem)
            return
        targets = self.selected_keys()
        if not targets:
            self._say(MAG_MEASURE_NO_TARGETS if self._mag else MEASURE_NO_TARGETS)
            return
        if self._mag:
            self._measure_mag(targets)
            return
        try:
            frames = self._frames()
            site = self.session.site
            snapshot = self._measure_snapshot(frames)
            lines = []
            angled: set[str] = set()
            short: set[str] = set()
            for key, placement in snapshot.items():
                line = self.session.line_for_key(key)
                label = self._label_of(key)
                if isinstance(placement, TrackPlacement):
                    skip = self._gps_measure_skip(key, frames)
                    if skip:
                        (short if skip == "too short to rule" else angled).add(key)
                        continue
                    gps_ruled = self._flat_ruling(key, placement, frames)[1]
                    lines.append(
                        JobLine(key, label, line.path, line.header, placement, gps_ruled, line, GPS)
                    )
                else:
                    ruled = tape_ruled(line, placement)
                    lines.append(
                        JobLine(key, label, line.path, line.header, placement, ruled, line, TAPE)
                    )
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
            return
        selected = targets
        at_angle = [k for k in selected if k in angled]
        too_short = [k for k in selected if k in short]
        left = at_angle + too_short
        notes = [AT_AN_ANGLE.format(n=len(at_angle))] if at_angle else []
        if too_short:
            notes.append(TOO_SHORT_TO_RULE.format(n=len(too_short)))
        gps_note = " ".join(notes)
        measured = {ln.key for ln in lines}
        targets = [k for k in selected if k in measured]  # P6: not rows sent to another grid
        if not targets:
            # Nothing to fill: the selected GPS rows run at an angle or are too short to
            # rule, or the tape rows now sit on another grid (or none was selected).
            parts = [gps_note] if gps_note else []
            if len(left) < len(selected) or not gps_note:
                parts.append(MEASURE_NO_TARGETS)
            self._say(" ".join(parts))
            return
        labels = {k: self._label_of(k) for k in self._order}
        # Cached by the file, not the row key: keys repeat from site to site. The line's
        # trims are part of it: a trim edit changes which traces were binned.
        paths = {
            ln.key: str(ln.path.resolve()) + (repr(ln.line.trims) if ln.line.trims else "")
            for ln in lines
            if ln.line is not None
        }
        cached = {k: self._bins[p] for k, p in paths.items() if p in self._bins}
        job = MeasureJob(lines, cached)
        self._start(_MeasureRun(site, snapshot, targets, labels, job, paths, gps_note))

    def _measure_mag(self, targets: list[str]) -> None:
        """Measure on a magnetometer grid: every traverse of the grid's file as the table
        places it, at destagger 0 (C1). Never another file's readings than the rows were
        listed from, nor this file's under another setup (M19b Plan B)."""
        mag = self.session.mag.mag_file_on(self.grid_id)
        if mag is None or self._mag_seen != (
            self.session.mag.mag_key(mag),
            mag.setup,
            mag.n_rows,
            mag.n_readings,
        ):
            self._say(MAG_FILE_REPLACED)
            return
        try:
            frames = self._frames()
            snapshot = self._measure_snapshot(frames)
            grid = frames[self.grid_id]
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
            return
        rows = {
            key: (traverse_row(key), placement)
            for key, placement in snapshot.items()
            if isinstance(placement, GridPlacement)
        }
        labels = {k: self._label_of(k) for k in self._order}
        job = MagMeasureJob(mag, grid, rows)
        self._start(_MeasureRun(self.session.site, snapshot, targets, labels, job, {}, ""))

    def _start(self, run: _MeasureRun) -> None:
        """Run `run`'s job in the background; Stop cancels it."""
        self._run = run
        self._measurer.start(
            [run.job],
            lambda landed: self._measure_landed(run, landed),
            lambda message: self._measure_error(run, message),
        )
        self._update_panel()
        self._show_progress()
        self._progress.start(MEASURE_PROGRESS_MS)

    def _flat_ruling(
        self, key: str, placement: TrackPlacement, frames: Mapping[str, Grid]
    ) -> tuple[Line, Any]:
        """A GPS line's ruler as Measure reads it, and the line it was made from: always the
        projected positions, Even or not (an Even ruling would give equal steps and drop the
        carries, spec §4.4), and at travel_shift 0 (C1)."""
        line = self.session.line_for_key(key)
        flat = dataclasses.replace(placement, travel_shift=0.0, even=False)
        flat_line = dataclasses.replace(line, placement=flat)
        return flat_line, flat_line.ruled(frames[self.grid_id])

    def _gps_measure_skip(self, key: str, frames: Mapping[str, Grid]) -> str:
        """Why Measure cannot read this GPS line: "at an angle" to the grid's axes, "too short
        to rule", "on another grid" or "" when it can."""
        placed = self._live(self._edits[key], frames).placed(frames)
        if placed.grid_id != self.grid_id:
            return ON_ANOTHER_GRID
        flat_line, ruled = self._flat_ruling(key, placed, frames)
        if ruled is not None:
            return ""
        short = _too_short_to_rule(flat_line, frames, frames[self.grid_id])
        return "too short to rule" if short else "at an angle"

    def _label_of(self, key: str) -> str:
        edit = self._edits[key]
        return edit.label or edit.seen.label or Path(key).stem

    def _measure_snapshot(
        self, frames: Mapping[str, Grid]
    ) -> dict[str, GridPlacement | TrackPlacement]:
        """Every row still on this grid, tape and GPS, as the table would place it, without
        the fields a measure ignores or an edit of which must not discard it: the label,
        the destagger and a GPS row's Spacing (Measure reads a GPS row at its projected
        positions, Even or not)."""
        out: dict[str, GridPlacement | TrackPlacement] = {}
        for key in self._order:
            placed = self._live(self._edits[key], frames).placed(frames)
            if placed.grid_id == self.grid_id:
                kept = dataclasses.replace(placed, travel_shift=0.0, label=None)
                if isinstance(kept, TrackPlacement):
                    kept = dataclasses.replace(kept, even=False)
                out[key] = kept
        return out

    def _show_progress(self) -> None:
        try:
            run = self._run
            if run is None or not self._measurer.busy:
                self._progress.stop()
                return
            done, total = run.job.progress
            if done < total:
                self._say(f"Measuring… read {done} of {total} lines")
            else:
                self._say(f"Measuring… comparing {self._measure_noun()}")
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _measure_error(self, run: _MeasureRun, message: str) -> None:
        try:
            self._progress.stop()
            self._run = None
            self._update_panel()
            self._say(f"Could not measure: {message}. Nothing was changed.")
        except Exception as exc:  # noqa: BLE001 -- a callback must not raise
            self._failed(exc)

    def _measure_landed(self, run: _MeasureRun, job: object) -> None:
        try:
            self._progress.stop()
            self._run = None
            self._land(run)
        except Exception as exc:  # noqa: BLE001 -- a callback must not raise
            self._failed(exc)

    def _land(self, run: _MeasureRun) -> None:
        job = run.job
        for key, bins in job.prepared.items():  # whatever happens next, the reads are kept (C8)
            self._bins[run.paths[key]] = bins
        self._update_panel()
        if job.stopped or job.result is None:
            self._say(MEASURE_STOPPED)
            return
        if self.session.site is not run.site:
            self._say(MEASURE_SITE_CHANGED)
            return
        try:
            frames = self._frames()
            now = self._measure_snapshot(frames)
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
            return
        if now != run.snapshot:
            self._refresh(MEASURE_DISCARDED)
            return
        result = job.result
        for key in run.targets:
            value = result.lines[key].destagger if key in result.lines else None
            if value is not None and isinstance(self._edits[key], (LineEdit, TrackEdit)):
                edit = self._live(self._edits[key], frames)
                self._edits[key] = dataclasses.replace(edit, travel_shift=round(value, 3))
        noun = self._measure_noun()
        summary = measure_summary(result, run.targets, job.unreadable, run.labels, noun=noun)
        if run.gps_note:
            summary = f"{summary} {run.gps_note}"
        self._refresh(summary)
        # The visible line names at most six per group; the tooltip names them all.
        full = measure_summary(
            result, run.targets, job.unreadable, run.labels, limit=None, noun=noun
        )
        if run.gps_note:
            full = f"{full} {run.gps_note}"
        self.status.setToolTip(full if full != summary else "")

    def _measure_noun(self) -> str:
        return "traverses" if self._mag else "lines"

    def done(self, r: int) -> None:
        # Hiding the dialog makes a focused box finish its edit; a closing dialog takes no more
        # values (Cancel has put everything back by now).
        for box in self._boxes():
            box.blockSignals(True)
        # Joins the worker, so nothing lands in a closed dialog and no thread outlives it.
        try:
            self._progress.stop()
            self._measurer.shutdown()
        except Exception as exc:  # noqa: BLE001 -- closing must not raise
            self._failed(exc)
        super().done(r)

    # ---- table ------------------------------------------------------------------
    def _refresh(self, note: str | None = None) -> None:
        """Redraw every row and the status line from the edits. `note`, when
        given, replaces the status (a refused cell edit)."""
        try:
            self._redraw(note)
            self._update_apply()
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _redraw(self, note: str | None) -> None:
        sel = self.selected_keys()
        try:
            grid = self._grid()
            frames = self._frames()
            for k in self._order:
                # A row that reads as unchanged (a double flip, a move away
                # and back) is stored blank, so OK never sends it: its inset
                # would be worked out against a length changed meanwhile and
                # reported as a line changed elsewhere (Review Focus 1).
                e = self._edits[k]
                if not self._changes(e, frames):
                    self._edits[k] = (
                        TrackEdit(k, seen=e.seen)
                        if isinstance(e, TrackEdit)
                        else LineEdit(k, seen=e.seen)
                    )
            self._render(frames, grid)
            n, m = self._counts(frames)
            self._pending = n > 0 or self._order != self._order_read
        except (KeyError, ProjectError) as exc:
            self._pending = False
            self._say(self._unavailable(exc))
            return
        if note is not None:
            text = note
        elif n == 0:
            text = ""
        elif self._mag:
            text = f"{n} traverse{'s' if n != 1 else ''} changed"
        else:
            text = (
                f"{n} line{'s' if n != 1 else ''} changed · "
                f"{m} pick{'s' if m != 1 else ''} will move with {'them' if n != 1 else 'it'}"
            )
        if self._wrote and not text.endswith(CANCEL_NOTE):  # after an Apply, Cancel undoes it
            text = f"{text} {CANCEL_NOTE}".strip()
        self._say(text)
        if sel:
            self.select_keys(sel)
        else:
            self._selection_changed()

    def _counts(self, frames: Mapping[str, Grid]) -> tuple[int, int]:
        changed = [k for k in self._order if self._changes(self._edits[k], frames)]
        moving = 0
        for k in changed:
            e = self._live(self._edits[k], frames)
            if isinstance(e, TrackEdit):
                # a track never moves with its grid; only the destagger moves its traces
                shift = e.placed(frames).travel_shift
                if abs(shift - e.seen.travel_shift) > SAME_M:
                    moving += self._picks[k]
                continue
            placed = dataclasses.replace(e.placed(frames), label=e.seen.label)
            if not same_placement(placed, e.seen):
                moving += self._picks[k]
        return len(changed), moving

    def _render(self, frames: Mapping[str, Grid], grid: Grid) -> None:
        axes = {e.seen.axis for e in self._edits.values() if isinstance(e, LineEdit)}
        n = len(self._order)
        if len(axes) == 1:
            a = next(iter(axes))
            self.header_label.setText(
                f"{self.grid_id} · {length_along(grid, a):.2f} m along {a} × "
                f"{width_across(grid, a):.2f} m across · {n} line{'s' if n != 1 else ''}"
            )
        else:
            self.header_label.setText(
                f"{self.grid_id} · {grid.size_x:.2f} m × {grid.size_y:.2f} m · "
                f"{n} line{'s' if n != 1 else ''}"
            )
        self._updating = True
        marked: set[str] = {TAB_PLACEMENT} if self._order != self._order_read else set()
        try:
            for r, key in enumerate(self._order):
                edit = self._edits[key]
                seen = edit.seen
                gone = edit.grid_id is not None and self._target_gone(edit, frames)
                p = self._live(edit, frames).placed(frames)
                gone_note = f"grid {edit.grid_id!r} no longer exists" if gone else None
                if isinstance(p, TrackPlacement):
                    assert isinstance(seen, TrackPlacement)
                    length = self._walked[key]
                    differs = {
                        COL_LABEL: p.label != seen.label,
                        COL_DESTAGGER: abs(p.travel_shift - seen.travel_shift) > SAME_M,
                        COL_SMOOTH: abs(p.smooth_m - seen.smooth_m) > SAME_M,
                        COL_SPACING: p.even != seen.even,
                        COL_GRID: gone or p.grid_id != seen.grid_id,
                    }
                    values = {
                        COL_LABEL: p.label or Path(key).stem,
                        **dict.fromkeys(GPS_BLANK, "—"),
                        COL_DESTAGGER: f"{p.travel_shift:.2f}",
                        COL_SMOOTH: f"{p.smooth_m:.1f}" if p.anchor_on == ANCHOR_ALL else "—",
                        COL_SPACING: SPACING_CHOICES[1 if p.even else 0],
                        COL_GRID: edit.grid_id if gone else p.grid_id,
                        COL_KIND: "GPS",
                        COL_TRACES: str(self._traces[key]),
                        COL_LENGTH: f"{length:.2f}" if length > 0 else "",
                        COL_PICKS: str(self._picks[key]),
                        COL_NOTE: gone_note or "",
                    }
                else:
                    assert isinstance(seen, GridPlacement)
                    per_metre = self._per_metre[key]
                    length = self._traces[key] / per_metre if per_metre > 0 else 0.0
                    differs = {
                        COL_LABEL: p.label != seen.label,
                        COL_OFFSET: abs(p.offset - seen.offset) > SAME_M,
                        COL_DIR: p.direction != seen.direction,
                        COL_START: abs(p.start_along - seen.start_along) > SAME_M,
                        COL_SCALE: abs(p.scale - seen.scale) > SAME_M,
                        COL_DESTAGGER: abs(p.travel_shift - seen.travel_shift) > SAME_M,
                        COL_GRID: gone or p.grid_id != seen.grid_id,
                    }
                    values = {
                        COL_LABEL: p.label or Path(key).stem,
                        COL_OFFSET: f"{p.offset:.2f}",
                        COL_DIR: "+1" if p.direction == 1 else "−1",
                        COL_START: f"{p.start_along:.2f}",
                        COL_SCALE: f"{p.scale:.4f}",
                        COL_DESTAGGER: f"{p.travel_shift:.2f}",
                        COL_SMOOTH: "—",
                        COL_SPACING: "—",
                        COL_GRID: edit.grid_id if gone else p.grid_id,
                        COL_KIND: "traverse" if self._mag else f"tape · {p.axis}",
                        COL_TRACES: str(self._traces[key]),
                        COL_LENGTH: f"{length:.2f}" if length > 0 else "",
                        COL_PICKS: str(self._picks[key]),
                        COL_NOTE: gone_note or self._note(p, frames[p.grid_id]),
                    }
                    if self._mag:
                        values[COL_GRID] = p.grid_id
                is_gps = isinstance(p, TrackPlacement)
                smoothable = isinstance(p, TrackPlacement) and p.anchor_on == ANCHOR_ALL
                marked.update(
                    tab
                    for tab, cols in TAB_CHANGES.items()
                    if any(differs.get(col) for col in cols)
                )
                for col, text in values.items():
                    item = QTableWidgetItem(text)
                    # Only cells that do not apply to this row are grey; read-only cells keep
                    # plain text, so a GPS row does not look switched off (#299 walk).
                    # The Grid and (GPS) Spacing cells are covered by a combo box.
                    blank = (
                        (is_gps and col in GPS_BLANK)
                        or (col == COL_SMOOTH and not smoothable)
                        or (col == COL_SPACING and not is_gps)
                    )
                    if blank or col not in self._editable or col == COL_SPACING:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if blank:
                        item.setForeground(Qt.GlobalColor.gray)
                    if col == COL_SMOOTH and not smoothable:
                        item.setToolTip(SMOOTH_NA_TIP)
                    if is_gps and col in GPS_BLANK:
                        item.setToolTip(GPS_TIP)
                    if col == COL_SPACING:
                        item.setToolTip(SPACING_TIP)
                    if differs.get(col):
                        item.setBackground(CHANGED)
                    self.table.setItem(r, col, item)
                if self._mag:
                    continue
                pick = self._spacing_combos.get(r)
                if isinstance(p, TrackPlacement):
                    if pick is None:
                        pick = self._new_spacing_combo(r)
                    pick.blockSignals(True)
                    pick.setCurrentText(SPACING_CHOICES[1 if p.even else 0])
                    pick.blockSignals(False)
                    pick.setStyleSheet(
                        f"background-color: {CHANGED.name()};" if differs[COL_SPACING] else ""
                    )
                elif pick is not None:  # a row moved: a tape row has no Spacing box
                    self.table.removeCellWidget(r, COL_SPACING)
                    pick.deleteLater()
                    del self._spacing_combos[r]
                combo = self._combos[r]
                combo.blockSignals(True)
                combo.setCurrentText(edit.grid_id if gone else p.grid_id)
                combo.blockSignals(False)
                combo.setStyleSheet(
                    f"background-color: {CHANGED.name()};" if differs[COL_GRID] else ""
                )
            self.table.resizeColumnsToContents()
            self._mark_tabs(marked)
        finally:
            self._updating = False

    def _note(self, p: GridPlacement, grid: Grid) -> str:
        """The Note cell. A traverse starts half a reading inside its edge by
        construction, so only its scale is judged."""
        if not self._mag:
            return placement_note(p, grid)
        length = length_along(grid, p.axis)
        at_edge = dataclasses.replace(
            p, offset=0.0, start_along=0.0 if p.direction == 1 else length
        )
        return placement_note(at_edge, grid)

    def _focus_table(self, _index: int = 0) -> None:
        """After a grid is picked, focus goes back to the table (#176)."""
        try:
            self.table.setFocus()
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _on_grid_picked(self, row: int, text: str) -> None:
        if self._updating or not 0 <= row < len(self._order):
            return
        key = self._order[row]
        try:
            frames = self._frames()
            edit = self._edits[key]
            note = None
            if edit.grid_id is not None and self._target_gone(edit, frames):
                note = self._drop_note(key, edit)
                edit = self._live(edit, frames)
            if text == edit.placed(frames).grid_id:
                self._edits[key] = edit
            else:
                self._edits[key] = edit.moved_to(text, frames)
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
            return
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)
            return
        self._refresh(note)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        try:
            self._item_changed(item)
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating:
            return
        r, c = item.row(), item.column()
        if not 0 <= r < len(self._order) or c not in self._editable:
            return
        key = self._order[r]
        text = item.text().strip()
        try:
            edit = self._edits[key]
            frames = self._frames()
            note = None
            if isinstance(edit, TrackEdit) and c in GPS_BLANK:
                self._refresh()  # back to "—": a TrackEdit takes no tape cell
                return
            if c == COL_SMOOTH:
                if not self._smoothable(edit):
                    self._refresh()  # back to "—": smoothing is for lines without RTK
                    return
                try:
                    smooth = parse_smooth(item.text())
                except ValueError as exc:
                    self._refresh(str(exc))
                    return
                self._edits[key] = dataclasses.replace(edit, smooth_m=smooth)
                self._refresh()
                return
            if c == COL_LABEL:
                edit = dataclasses.replace(edit, label=text or Path(key).stem)
            elif c == COL_SCALE:
                try:
                    scale = parse_scale(item.text())
                except ValueError as exc:
                    self._refresh(str(exc))
                    return
                edit = dataclasses.replace(edit, scale=scale)
            elif c in (COL_OFFSET, COL_START, COL_DESTAGGER):
                try:
                    value = parse_number(item.text())
                except ValueError as exc:
                    self._refresh(str(exc))
                    return
                if c == COL_OFFSET:
                    edit = dataclasses.replace(edit, offset=value)
                elif c == COL_START:
                    edit = dataclasses.replace(edit, start_along=value)
                else:
                    edit = dataclasses.replace(edit, travel_shift=value)
            else:
                # Parsed like ImportDialog: a leading minus (either glyph)
                # means reversed; anything else must be a positive number.
                if text.startswith(("-", "−")):
                    wanted = -1
                else:
                    try:
                        value = float(text.lstrip("+"))
                    except ValueError:
                        value = 0.0
                    if value <= 0:
                        self._refresh(
                            f"{item.text()!r} is not recognised as a direction; unchanged"
                        )
                        return
                    wanted = 1
                if edit.grid_id is not None and self._target_gone(edit, frames):
                    note = self._drop_note(key, edit)
                    edit = self._live(edit, frames)
                if wanted != edit.placed(frames).direction:
                    edit = edit.flipped(frames)
            self._edits[key] = edit
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
            return
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)
            return
        self._refresh(note)

    # ---- apply, accept, cancel ----------------------------------------------------
    def _boxes(self) -> tuple[ValueBox, ...]:
        return (self.start_box, self.scale_box, self.destagger_box, self.smooth_box)

    def _update_apply(self) -> None:
        """Apply is on while a row or the order has a change, or a box holds typed text."""
        try:
            self.apply_button.setEnabled(self._pending or any(b.typed() for b in self._boxes()))
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _commit_boxes(self) -> bool:
        """A value typed in a box and not yet finished still counts (spec §4.4). False when a
        box refused its text: it is on the status line and nothing is written."""
        self._box_refused = False
        for box in self._boxes():
            box.commit()
        return not self._box_refused

    def _site_problem(self) -> str | None:
        """Why this table can no longer act on the open site, or None."""
        if not self.session.is_open:
            return "no site is open; nothing was changed"
        if self.session.json_path != self._opened_against:
            return "a different site was opened while the table was open; nothing was changed"
        return None

    def _write(self) -> EditOutcome | None:
        """Re-check the site and grid, then write every pending edit and the order, as one step
        (spec call 14; `SiteSession` re-checks each line). None when it could not, and why is
        on the status line. Apply and OK both write through here."""
        problem = self._site_problem()
        if problem:
            self._say(problem)
            return None
        try:
            self._grid()
        except KeyError:
            self._say(f"grid {self.grid_id!r} no longer exists; nothing was changed")
            return None
        try:
            frames = self._frames()
            edits: list[Any] = [e for e in self._edits.values() if self._changes(e, frames)]
            if self._mag:
                outcome = self.session.mag.edit_traverses(self.grid_id, edits)
            else:
                outcome = self.session.edit_lines(edits, grid_id=self.grid_id, order=self.keys())
        except (KeyError, ValueError, ProjectError) as exc:
            self._say(str(exc))
            return None
        self._applied.extend(k for k in outcome.changed if k not in self._applied)
        self._wrote = self._wrote or bool(outcome.changed) or outcome.reordered
        self._reordered = self._reordered or outcome.reordered
        if not self._mag:
            for key in outcome.changed:
                if self.session.line_for_key(key).placement.grid_id != self.grid_id:
                    self._left_grid = True
            self._retick_returned(outcome.changed)
        return outcome

    def _retick_returned(self, changed: Iterable[str]) -> None:
        """A line this dialog moved off the grid and back keeps its tick in the grid's
        remembered slice lines (#299 walk): moving it off dropped it, and moving it back
        would not add it again. A line that was not ticked when the dialog opened stays so."""
        opened = self._opened_slice_lines
        site = self.session.site
        if opened is None or site is None:
            return
        remembered = site.slice_sources.get(self.grid_id, {}).get("lines")
        if not isinstance(remembered, list):
            return
        back = {
            k
            for k in changed
            if k in opened
            and k not in remembered
            and self.session.line_for_key(k).placement.grid_id == self.grid_id
        }
        if back:
            lines = [k for k in opened if k in remembered or k in back]
            lines += [k for k in remembered if k not in opened]
            self.session.edit_lines([], grid_id=self.grid_id, slice_lines=lines)

    def apply(self) -> None:
        """Write what is pending and keep the table open: every row is read again, so the
        table shows the site as it now is."""
        try:
            if self._commit_boxes() and (outcome := self._write()) is not None:
                self._after_apply(outcome)
        except (KeyError, ProjectError) as exc:
            self._say(self._unavailable(exc))
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def _after_apply(self, outcome: EditOutcome) -> None:
        selected = self.selected_keys()
        gone: list[str] = []
        if self._mag:
            mag = self.session.mag.mag_file_on(self.grid_id)
            now = {}
            if mag is not None:
                mag_key = self.session.mag.mag_key(mag)
                now = {
                    traverse_key(mag_key, t.row): t.placement for t in mag.traverses(self._grid())
                }
            for key in self._order:
                if key in now:
                    self._edits[key] = LineEdit(key, seen=now[key])
                else:
                    gone.append(key)
        else:
            for key in self._order:
                try:
                    self._read_line(key)
                except KeyError:
                    gone.append(key)
        notes = [
            f"{self._label_of(k)} was removed from the site, so it left the table." for k in gone
        ]
        for key in gone:
            self._order.remove(key)
            for held in (self._edits, self._walked, self._traces, self._per_metre, self._picks):
                held.pop(key, None)
        self._facts_cache.clear()  # facts depend on the frames and traces as well as the edit
        self._order_read = list(self._order)
        if gone:
            self._make_row_widgets()
        self._refresh(" ".join([f"Applied: {outcome.message()}.", *notes, CANCEL_NOTE]))
        self.select_keys(selected)

    def accept(self) -> None:
        # Reached from buttons.accepted as well as called directly: every failure reports
        # through `status` and returns, never raises (see the module docstring). A refused box
        # value stays on the status line and the dialog stays open.
        try:
            if not self._commit_boxes() or (outcome := self._write()) is None:
                return
            # Everything since the dialog opened, not only this write.
            self.outcome = EditOutcome(tuple(self._applied), self._reordered, outcome.skipped)
            super().accept()
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            self._failed(exc)

    def reject(self) -> None:
        """Cancel, Escape and the window's close button: put back what Apply wrote."""
        try:
            self._put_back()
        except Exception as exc:  # noqa: BLE001 -- closing must not raise
            self._failed(exc)
        super().reject()

    def close_keeping(self) -> None:
        """Close without putting back, for quitting QGIS: what was applied stays, and the
        save prompt decides."""
        self.put_back_outcome = None
        super().reject()

    def _put_back(self) -> None:
        """Write every applied line, and the survey order, back as they were when the dialog
        opened, as one step. Lines the dialog never held, and lines that left the table, are
        not in it."""
        self.put_back_outcome = None
        self.put_back_error = ""
        if not self._wrote or self._site_problem() is not None:
            return
        try:
            self._grid()
            keys = [k for k in self._applied if k in self._edits and k in self._opened]
            edits = [put_back(k, self._edits[k].seen, self._opened[k]) for k in keys]
            if self._mag:
                self.put_back_outcome = self.session.mag.edit_traverses(self.grid_id, edits)
            else:
                self.put_back_outcome = self.session.edit_lines(
                    edits,
                    grid_id=self.grid_id,
                    order=self._opened_order,
                    slice_lines=self._opened_slice_lines if self._left_grid else None,
                )
        except (KeyError, ProjectError, ValueError) as exc:
            self.put_back_error = (
                str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
            )
            QgsMessageLog.logMessage(
                f"Edit lines · {self.grid_id}: could not put the lines back: {exc}",
                "nsgeo",
                Qgis.MessageLevel.Warning,
            )
