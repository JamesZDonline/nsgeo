"""The processing dock: the current line's step stack.

Steps come from the registry, never from a hardcoded list. Every edit goes
through the session so the core's no-mutation rule holds and every other
view updates. Nothing here computes anything.
"""

from __future__ import annotations

from html import escape
from typing import Any

from nsgeo.model import is_cut_key
from nsgeo.processing import (
    Radargram,
    StepRefused,
    build_step,
    default_params,
    get_step,
    grouped_steps,
    is_unipolar,
    param_visible,
    required_params,
)
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import QEvent, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QPalette
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from nsgeo_qgis import step_inputs
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.lookup import identity_curve
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.add_step_dialog import AddStepDialog
from nsgeo_qgis.ui.param_form import ParamForm
from nsgeo_qgis.ui.warnings_panel import REFUSAL, Entry, WarningsPanel
from nsgeo_qgis.velocity_records import line_label

#: How far a step's own velocity may sit from the open line's resolved
#: velocity before the step's row says so, as a fraction of the line's.
#:
#: 2% of a typical 0.08 m/ns is 0.0016 m/ns, which is smaller than the
#: standard error on a single hyperbola fit (M13 measured 0.0701 +/- 0.0018
#: and 0.0733 +/- 0.0024 on real ground). So anything the row flags is at
#: least a one-sigma difference, not two readings of the same number.
#: Deliberately a constant and not derived from either velocity it
#: compares: a threshold computed from one of its own operands pins
#: nothing.
_VELOCITY_MISMATCH_FRACTION = 0.02
PROCESSING_ON_CUT_TEXT = "Processing does not apply to a cut."
REFUSAL_TEXT = (
    "{title} (step {n}) can't run on this line: {reason} "
    "The profile won't update until this is fixed."
)
REFUSAL_COLOUR = QColor(163, 18, 44)
LINE_LABEL_TEXT = "<b>{name}</b>{grid}"
PREVIEW_SUFFIX = " · the profile is previewing {name}"


def dest_index(start: int, row: int) -> int:
    """Translate QAbstractItemModel.rowsMoved's destination row (the row the
    item is inserted *before*, in pre-move numbering) into the index the
    item ends up at.

    A row moving down (`row > start`) is removed from `start` first, which
    shifts every later index down by one before the insertion, so it lands
    at `row - 1`. A row moving up (`row < start`) is unaffected by its own
    later removal, so it lands exactly at `row`.

    The tie (`row == start`) is not something a real `rowsMoved` ever
    reports: Qt's `beginMoveRows` rejects a same-parent destination inside
    `[start, start + 1]` (verified directly against a live
    `QListWidget.model()`: `moveRow(src=1, dest=1)` and
    `moveRow(src=1, dest=2)` both return `False` and emit nothing). Using
    `row <= start` here rather than `row < start` is defensive only, for
    that unreachable case -- it costs nothing, and lands it back at `start`
    instead of one short of it. What actually stops a same-position drop
    from spuriously calling `session.move_step` is `_on_rows_moved`'s own
    `dst != start` guard below, not this function.
    """
    return row if row <= start else row - 1


def needs_dialog(name: str) -> bool:
    """True when adding `name` has to ask the user for values.

    A step whose every required parameter is a curve, a time or a row is seeded
    from the record instead (see `ProcessingDock.add_step_with_dialog`), so
    it adds straight away. The Add step menu label and that seeding branch
    both ask this, so they cannot disagree.
    """
    required = [s for s in get_step(name).schema() if s.required]
    return bool(required) and not all(s.kind in ("curve", "time", "row") for s in required)


def _menu_heading(text: str, menu: QMenu) -> QWidgetAction:
    """A group heading for the Add step menu, drawn by us.

    Not `QMenu.addSection`: Qt leaves a section's text to the style, and
    the Windows styles draw a bare separator in its place, so the group
    names would vanish on exactly the machines the plugin is shown on. A
    label draws on every style; disabled, it cannot be chosen.

    Disabling the action disables the label, whose disabled grey read as
    ghostly in the walkthrough, so the label's disabled text takes the
    ordinary text colour: a bold heading, still not a choice.
    """
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    palette = label.palette()
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.WindowText,
        palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.WindowText),
    )
    label.setPalette(palette)
    label.setContentsMargins(8, 4, 8, 2)
    action = QWidgetAction(menu)
    action.setDefaultWidget(label)
    action.setEnabled(False)
    return action


SPECTRUM_TIP = (
    "Spectrum: each trace's frequency content in dB, against the strongest on the line. "
    "Bandpass Low and High show as dashed lines."
)
SPECTRUM_ON_CUT_TIP = "Spectrum is for lines, not cuts."
VIEW_OFF_TIP = "Other views of the profile: Difference and Spectrum."


def view_tip(difference: bool, spectrum: bool) -> str:
    """The View button's tooltip: what is on."""
    if difference and spectrum:
        return "View: Difference and Spectrum are on: the spectrum of what the step removed."
    if difference:
        return "View: Difference is on."
    if spectrum:
        return "View: Spectrum is on."
    return VIEW_OFF_TIP


class _ViewButton(QToolButton):
    """The View menu button (#34). It is never narrower than the checkable Difference button
    it replaced, so the panel's minimum width is unchanged: the Slices panel, tabbed behind
    this one, is held to that minimum (spec 8.2, #121). The width is worked out again on a
    font or style change."""

    def __init__(self) -> None:
        super().__init__()
        self._floor = 0
        self._hold_floor()

    def _hold_floor(self) -> None:
        probe = QToolButton()
        try:
            probe.setFont(self.font())
            probe.setStyle(self.style())
            probe.setText("Difference")
            probe.setCheckable(True)
            self._floor = probe.sizeHint().width()
        finally:
            probe.deleteLater()
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        return QSize(max(hint.width(), self._floor), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = super().minimumSizeHint()
        return QSize(max(hint.width(), self._floor), hint.height())

    def event(self, e: Any) -> bool:
        handled = super().event(e)
        try:
            if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
                self._hold_floor()
        except Exception as exc:  # an override that raises is a hard crash
            _log(f"View button width: {exc!r}")
        return handled


class ProcessingDock(QgsDockWidget):
    step_selected = pyqtSignal(int)  # -1 when nothing is selected
    add_step_requested = pyqtSignal(str)  # steps with REQUIRED params
    difference_toggled = pyqtSignal(int)  # -1 when the difference view is off
    spectrum_toggled = pyqtSignal(bool)  # the View menu's Spectrum item (#34)

    def __init__(self, session: SiteSession, parent: QWidget | None = None) -> None:
        super().__init__("nsgeo Processing", parent)
        self.setObjectName("nsgeoProcessingDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.session = session
        # A depth counter, not a bool: Task 17 connects `step_selected`
        # (emitted at the end of `rebuild()`) to a parameter form that can
        # write back to the session, which can trigger a nested
        # `rebuild()` while the outer one is still on the stack. A plain
        # set/clear flag would let the inner call's `finally` clear the
        # guard while the outer frame is still mid-rebuild; a counter
        # only reaches zero when the outermost call finishes.
        self._updating = 0
        # The step the open line's stack refuses to run, or None.
        self._refusal: StepRefused | None = None
        # The row selected on the line before a cut was opened, -1 for none (#171 §4).
        self._row_before_cut = -1
        # `_show_form` last actually displayed: the (key, row) it was shown
        # at, AND the step object identity found there. `rebuild()` emits
        # `step_selected` unconditionally every time it runs, including the
        # echo that comes back from this very form's own commits
        # (`_on_form_committed` -> `session.replace_step` -> `stack_changed`
        # -> `rebuild()`) and the second of `add_step()`'s two emissions
        # (once from `rebuild()`, once from its own `setCurrentRow`).
        # Rebuilding on that echo would call `self.form.clear()` and tear
        # down every editor, including the very one whose `editingFinished`
        # just fired, discarding whatever the user has typed into any other
        # field that has not been committed yet -- so a genuine echo (the
        # row and the step at it both unchanged) must be a no-op.
        #
        # (key, row) alone is NOT enough: it cannot distinguish "same row,
        # same step" (an echo) from "same row, a *different* step now sits
        # there" (a real change this form must show) -- e.g. removing the
        # row above the selection, or an insert at/above it, both leave
        # `row` unchanged while swapping in a different step underneath.
        # Comparing the step's object identity as well as its position
        # fixes that: this project never mutates a step in place (every
        # edit is `build_step(...)` producing a new instance), so identity
        # is exactly "is this the step whose editors are already on
        # screen", not merely "is this the same list position". -2 is a
        # sentinel no real row index is, so the very first `step_selected`
        # (row -1, nothing open yet) is never mistaken for an echo.
        self._shown: tuple[str | None, int] = (None, -2)
        self._shown_step: Any = None
        # (key, row) of a form built while its time field had no clock
        # (`input_axis` was None); `line_loaded` re-shows only that one.
        self._form_axis_unknown: tuple[str, int] | None = None

        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 4, 4, 4)
        # Names the line the steps below belong to (#33), and the line a map
        # hover is previewing. Ignored width: a long name wraps, it never
        # raises the dock's minimum width.
        self.line_label = QLabel("")
        self.line_label.setTextFormat(Qt.TextFormat.RichText)
        self.line_label.setWordWrap(True)
        self.line_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        layout.addWidget(self.line_label)
        row = QHBoxLayout()
        self.add_button = QToolButton()
        self.add_button.setText("Add step")
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_menu = QMenu(self.add_button)
        # The registry's groups in processing order (#82). Unipolar steps
        # are the amplitude transforms: slices take them from the Slices
        # panel's Transform combo, and nobody adds one to a profile.
        for group, names in grouped_steps():
            names = [n for n in names if not is_unipolar(get_step(n))]
            if not names:
                continue
            if self.add_menu.actions():
                self.add_menu.addSeparator()
            self.add_menu.addAction(_menu_heading(group, self.add_menu))
            for name in names:
                # "…" is Qt's usual mark for "opens a dialog".
                text = get_step(name).title + ("…" if needs_dialog(name) else "")
                # `checked=False` absorbs whatever `addAction`'s convenience
                # overload passes the slot -- binding the zero-argument
                # `triggered()` overload is an implementation detail of that
                # overload, not documented API, and this repo has no PyQt6 to
                # confirm it holds there too. `n=name` keeps the step name
                # correct under either binding (see `test_add_menu_...` below,
                # which triggers these for real rather than only reading text).
                action = self.add_menu.addAction(
                    text, lambda checked=False, n=name: self.add_step(n)
                )
                action.setData(name)
        self.add_button.setMenu(self.add_menu)
        self.remove_button = QPushButton("Remove")
        self.up_button = QPushButton("↑")
        self.down_button = QPushButton("↓")
        for w in (self.add_button, self.remove_button, self.up_button, self.down_button):
            row.addWidget(w)
        # The other views of the profile, both for judging a step (#34): one menu button whose
        # label never changes, so it never widens the row. Difference and Spectrum are
        # independent; both on is the spectrum of what the step removed.
        self.view_button = _ViewButton()
        self.view_button.setText("View")
        self.view_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view_button.setCheckable(True)
        self.view_menu = QMenu(self.view_button)
        self.view_menu.setToolTipsVisible(True)
        self.diff_action = self.view_menu.addAction("Difference")
        self.diff_action.setCheckable(True)
        self.diff_action.setToolTip("Show what the selected step removed instead of the result")
        self.spectrum_action = self.view_menu.addAction("Spectrum")
        self.spectrum_action.setCheckable(True)
        self.spectrum_action.setToolTip(SPECTRUM_TIP)
        self.spectrum_action.setEnabled(False)
        self.view_button.setMenu(self.view_menu)
        row.addWidget(self.view_button)
        self.diff_action.toggled.connect(self._emit_difference)
        self.spectrum_action.toggled.connect(self.spectrum_toggled)
        for action in (self.diff_action, self.spectrum_action):
            action.changed.connect(self._sync_view_button)
        self.view_button.toggled.connect(lambda _on: self._sync_view_button())
        self._sync_view_button()
        row.addStretch(1)
        layout.addLayout(row)

        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.list)

        self.warnings = WarningsPanel(body)
        layout.addWidget(self.warnings)

        self.form_area = QVBoxLayout()
        layout.addLayout(self.form_area)
        self.form = ParamForm(body)
        self.form_area.addWidget(self.form)
        self.form.committed.connect(self._on_form_committed)
        self.step_selected.connect(self._show_form)
        self.add_step_requested.connect(self.add_step_with_dialog)

        bottom = QHBoxLayout()
        self.apply_button = QPushButton("Apply to grid…")
        bottom.addWidget(self.apply_button)
        self.presets_button = QToolButton()
        self.presets_button.setText("Presets")
        self.presets_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.presets_menu = QMenu(self.presets_button)
        # Built once and reused, never recreated in _rebuild_presets_menu:
        # QMenu.clear() removes presets_menu's *actions* (including
        # whichever action last opened a "Delete" submenu) but does not
        # delete the submenu QMenu object itself -- it stays alive,
        # parented to presets_menu, just unreachable from its actions()
        # list. A fresh `presets_menu.addMenu("Delete")` every rebuild
        # therefore left one more orphaned QMenu behind every time
        # (verified directly: 5 rebuilds, 5 leaked "Delete" QMenus, one
        # of them live), growing on every presets_changed and every
        # site_opened for the dock's whole life. Clearing and re-adding
        # this one persistent menu instead leaves exactly one.
        self._delete_presets_menu = QMenu("Delete", self.presets_menu)
        self.presets_button.setMenu(self.presets_menu)
        bottom.addWidget(self.presets_button)
        session.presets_changed.connect(self._rebuild_presets_menu)
        session.site_opened.connect(self._rebuild_presets_menu)
        self._rebuild_presets_menu()
        bottom.addStretch(1)
        layout.addLayout(bottom)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.setWidget(body)

        self.remove_button.clicked.connect(self.remove_selected)
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        self.down_button.clicked.connect(lambda: self.move_selected(1))
        # Not `.connect(self.apply_to_grid)`: `clicked` carries a `bool
        # checked` argument, and Qt's own argument-trimming would hand
        # that straight to `apply_to_grid`'s `confirm` parameter -- every
        # real click would then silently pass `confirm=False` and skip
        # the "replace every other line" prompt entirely. The lambda
        # drops the `checked` argument so a real click always confirms.
        self.apply_button.clicked.connect(lambda: self.apply_to_grid())
        self.list.itemChanged.connect(self._on_item_changed)
        self.list.currentRowChanged.connect(self._on_current_row)
        self.list.model().rowsMoved.connect(self._on_rows_moved)

        session.line_opened.connect(self.rebuild)
        session.preview_changed.connect(self._on_preview_changed)
        # A move to another grid or a rename changes the name or grid shown.
        session.lines_changed.connect(self._update_line_label)
        session.stack_changed.connect(self._on_stack_changed)
        session.line_loaded.connect(self._on_line_loaded)
        session.site_closed.connect(self.rebuild)
        self.rebuild()

    # ---- state ------------------------------------------------------------
    def key(self) -> str | None:
        return self.session.current_key if self.session.is_open else None

    def current_row(self) -> int:
        return self.list.currentRow()

    def rebuild(self) -> None:
        key = self.key()
        # A stack change (or a line switch) makes any earlier "applied to
        # N line(s)" or "cancelled" caption stale; this is the one piece
        # of state in this dock that isn't just re-read from the session,
        # so it's cleared on every rebuild rather than left to say
        # something about a stack that no longer applies.
        self.status.setText("")
        on_cut = key is not None and is_cut_key(key)
        keep = self.list.currentRow()
        # A cut empties the list, so the row selected on the line before it is
        # remembered for the way back (#171 §4).
        if on_cut:
            if keep >= 0:
                self._row_before_cut = keep
        else:
            if keep < 0:
                keep = self._row_before_cut
            self._row_before_cut = -1
        self._updating += 1
        try:
            self.list.clear()
            self.list.setEnabled(not on_cut)
            if on_cut:
                # A cut reads the cube, which is already processed: no stack
                # applies to it (cut spec §4.3).
                self.status.setText(PROCESSING_ON_CUT_TEXT)
            elif key is not None:
                for step, enabled in self.session.stack_for(key).entries:
                    item = QListWidgetItem(self.row_label(step, key))
                    item.setToolTip(step.name)
                    item.setFlags(
                        Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsUserCheckable
                        | Qt.ItemFlag.ItemIsDragEnabled
                    )
                    item.setCheckState(
                        Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked
                    )
                    self.list.addItem(item)
            if 0 <= keep < self.list.count():
                self.list.setCurrentRow(keep)
        finally:
            self._updating -= 1
        has_line = key is not None and not on_cut
        for w in (self.add_button, self.apply_button, self.presets_button, self.diff_action):
            w.setEnabled(has_line)
        # Spectrum needs a line, not a step; on a cut it is greyed and keeps its check.
        self.spectrum_action.setEnabled(has_line)
        self.spectrum_action.setToolTip(SPECTRUM_ON_CUT_TIP if on_cut else SPECTRUM_TIP)
        self._update_row_buttons()
        self._check_refusal()
        self._update_line_label()
        self.step_selected.emit(self.list.currentRow())

    def _on_preview_changed(self, _key: str, _trace: int) -> None:
        self._update_line_label()

    def _update_line_label(self) -> None:
        """Name the working line, and the previewed one when it differs.
        Empty with no line open or on a cut. Guarded: it is a slot, and
        `rebuild` must still reach its `step_selected` emit."""
        try:
            key = self.key()
            if key is None or is_cut_key(key):
                self.line_label.setText("")
                return
            line = self.session.line_for_key(key)
            grid = self.session.grid_for_line(line)
            text = LINE_LABEL_TEXT.format(
                name=escape(line_label(line)),
                grid=f" · grid {escape(str(grid.id))}" if grid is not None else "",
            )
            preview = self.session.preview_key
            if preview and preview != key and not is_cut_key(preview):
                other = self.session.line_for_key(preview)
                text += PREVIEW_SUFFIX.format(name=escape(line_label(other)))
            self.line_label.setText(text)
        except Exception as exc:
            _log(f"_update_line_label: {exc}")

    def refusal(self) -> StepRefused | None:
        """The step the open line's stack refuses to run, or None."""
        return self._refusal

    def _check_refusal(self) -> None:
        """Run the open line's stack and keep what it refuses: a note under
        the list and a mark on the refusing row, for as long as it is so.

        Guarded as a whole: `rebuild` is a slot and must still reach its
        `step_selected` emit whatever goes wrong here."""
        try:
            self._paint_refusal()
        except Exception as exc:
            _log(f"_check_refusal: {exc}")

    def _paint_refusal(self) -> None:
        refusal: StepRefused | None = None
        key = self.key()
        if key is not None and not is_cut_key(key):
            stack = self.session.stack_for(key)
            if stack.source is not None:
                try:
                    row = self.list.currentRow()
                    if self.diff_action.isChecked() and 0 <= row < len(stack.entries):
                        # The Difference view shows the chain up to its step
                        # only: check that chain, not the whole stack (a
                        # refusal below it is noted when the view goes off).
                        stack.intermediate(row)
                    else:
                        stack.result()
                except StepRefused as exc:
                    refusal = exc
                except Exception as exc:
                    _log(f"_check_refusal: {exc}")
        self._refusal = refusal
        note = ""
        if refusal is not None:
            reason = str(refusal)
            if not reason.endswith("."):
                reason += "."
            note = REFUSAL_TEXT.format(title=refusal.title, n=refusal.index + 1, reason=reason)
        self._updating += 1
        try:
            if key is not None and not is_cut_key(key):
                entries = self.session.stack_for(key).entries
                for i in range(min(self.list.count(), len(entries))):
                    step = entries[i][0]
                    item = self.list.item(i)
                    refused = refusal is not None and refusal.index == i
                    item.setText(("⛔ " if refused else "") + self.row_label(step, key))
                    item.setForeground(QBrush(REFUSAL_COLOUR) if refused else QBrush())
                    item.setToolTip(f"{step.name}\n\n{note}" if refused else step.name)
        finally:
            self._updating -= 1
        self.warnings.set_entries([Entry(REFUSAL, note)] if note else [])

    def row_label(self, step: Any, key: str) -> str:
        """A step's row text: its title, plus its velocity when it carries
        one, plus the open line's velocity when the two disagree.

        A prefilled velocity's hazard is not being wrong, it is being
        silent -- one frozen three lines ago looks exactly like one that
        belongs to the line on screen. So the row says both numbers and
        the user decides. No refusal, no auto-correction, no dialog.

        Keyed off the parameter rather than off `migrate_fk`, so a second
        migration step (phase-shift, for v(z)) gets the same read-out
        without this method learning its name.
        """
        velocity = step.params.get("velocity_m_ns")
        if velocity is None:
            return str(step.title)
        label = f"{step.title} \u2014 {velocity:.4f} m/ns"
        try:
            resolved = self.session.resolved_velocity(key).surface_velocity
        except ValueError as exc:
            # Raised far from here by a header with a non-positive epsr.
            # This runs inside `rebuild`, which is a slot: letting it out
            # would abandon the rebuild after `list.clear()` and leave the
            # panel showing no steps at all for a line that has them.
            _log(f"row_label: cannot resolve a velocity for {key} ({exc}); no comparison shown")
            return str(step.title)
        if resolved > 0 and abs(velocity - resolved) / resolved > _VELOCITY_MISMATCH_FRACTION:
            label += f" \u00b7 this line says {resolved:.4f}"
        return label

    def _update_row_buttons(self) -> None:
        row = self.list.currentRow()
        n = self.list.count()
        self.remove_button.setEnabled(row >= 0)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < n - 1)
        # Same condition as remove_button: there is no step to difference
        # against with nothing selected. `rebuild()`'s has_line loop
        # already disables this when no line is open at all, and `row`
        # is always -1 in that case too (list.clear() leaves it there),
        # so this narrows further rather than conflicts with it -- the
        # two together mean "enabled iff a line is open AND a row in it
        # is selected".
        self.diff_action.setEnabled(row >= 0)

    def _on_stack_changed(self, key: str) -> None:
        if key == self.key():
            self.rebuild()

    # ---- the View menu (#34) -------------------------------------------
    def _sync_view_button(self) -> None:
        """The View button looks pressed while either item is on, says which in its
        tooltip, and is greyed only when both items are. Clicking it only opens the menu,
        so a check it takes on its own is put back."""
        try:
            diff, spectrum = self.diff_action.isChecked(), self.spectrum_action.isChecked()
            button = self.view_button
            if button.isChecked() != (diff or spectrum):
                blocked = button.blockSignals(True)
                try:
                    button.setChecked(diff or spectrum)
                finally:
                    button.blockSignals(blocked)
            button.setToolTip(view_tip(diff, spectrum))
            button.setEnabled(self.diff_action.isEnabled() or self.spectrum_action.isEnabled())
        except Exception as exc:  # noqa: BLE001 -- a slot must not raise into Qt
            _log(f"could not update the View button: {exc}")

    # ---- difference ----------------------------------------------------
    def _emit_difference(self, checked: bool) -> None:
        row = self.list.currentRow()
        if checked and row < 0:
            # `_update_row_buttons` disables this button whenever nothing
            # is selected, so an ordinary click can't reach this branch
            # -- but `toggled(bool)` doesn't distinguish a real click
            # from a direct `setChecked(True)`, and disabling a widget
            # never prevents that. Left unhandled, checking it with
            # nothing selected emitted the same -1 a genuine "off" does
            # (`self.list.currentRow() if checked else -1`, with
            # `currentRow()` already -1), so `diff_action` stayed
            # visually checked while `_open`'s own `was_diff` guard
            # (keyed on the *index*, not the button) saw nothing to
            # clear -- checked-but-off survived a line switch and
            # silently armed itself against whatever row got selected
            # next. Correcting the button back off here, rather than
            # emitting -1 and leaving it checked, is what makes "checked"
            # and "a difference is showing" the same fact everywhere
            # else in this dock relies on that being true.
            self.diff_action.setChecked(False)
            return
        # The note follows the chain the view shows (Difference on or off,
        # or aimed at another row).
        self._check_refusal()
        self.difference_toggled.emit(row if checked else -1)

    # ---- presets ---------------------------------------------------------
    def _rebuild_presets_menu(self) -> None:
        self.presets_menu.clear()
        self._delete_presets_menu.clear()
        self.presets_menu.addAction("Save current stack as…", self._save_preset_prompt)
        names = self.session.preset_names() if self.session.is_open else []
        if names:
            self.presets_menu.addSeparator()
            for name in names:
                self.presets_menu.addAction(
                    name, lambda checked=False, n=name: self.apply_preset_named(n)
                )
            for name in names:
                self._delete_presets_menu.addAction(
                    name, lambda checked=False, n=name: self.session.delete_preset(n)
                )
            self.presets_menu.addMenu(self._delete_presets_menu)

    def _save_preset_prompt(self) -> None:
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
        if ok and name.strip():
            self.save_preset_named(name)

    def save_preset_named(self, name: str, confirm: bool = True) -> None:
        key = self.key()
        if key is None:
            return
        # Same shape as apply_to_grid's own confirm parameter just below:
        # save_preset() itself has no way to tell "new name" from
        # "overwrite" apart -- it is a plain dict assignment -- so
        # unprompted data loss (a preset saved over another one, its old
        # stack simply gone) is a UI-layer decision, made here rather
        # than pushed into the pure session.
        if confirm and name.strip() in self.session.preset_names():
            answer = QMessageBox.question(
                self,
                "Overwrite preset",
                f"A preset named {name.strip()!r} already exists. Replace it with "
                "the current stack?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.session.save_preset(name, key)

    def apply_preset_named(self, name: str) -> None:
        key = self.key()
        if key is not None:
            self.session.apply_preset(name, key)

    # ---- form ---------------------------------------------------------
    def _show_form(self, row: int) -> None:
        key = self.key()
        shown = (key, row)
        if key is None or row < 0:
            if shown == self._shown:
                return  # already showing "nothing"
            self._shown, self._shown_step = shown, None
            self._form_axis_unknown = None
            self.form.clear()
            return
        step, _ = self.session.stack_for(key).entries[row]
        if shown == self._shown and step is self._shown_step:
            return  # an echo of our own commit, or add_step()'s second emit
        self._shown, self._shown_step = shown, step
        range_kwargs: dict[str, Any] = {}
        self._form_axis_unknown = None
        kinds = {spec.kind for spec in get_step(step.name).schema()}
        if kinds & {"time", "row"}:
            axis = self.input_axis(row)
            # A row field also waits for the samples: its upper bound is the
            # record the step receives, which the header alone does not give
            # once a step above it crops.
            if axis is None or ("row" in kinds and self.session.stack_for(key).source is None):
                self._form_axis_unknown = (key, row)
            else:
                t0, dt, n = axis
                if "time" in kinds:
                    range_kwargs = {"time_range": (t0 + dt, t0 + n * dt), "time_step": dt}
                if "row" in kinds:
                    range_kwargs["row_range"] = (0, n - 1)
        self.form.set_step(step.name, step.params, **range_kwargs)

    def _on_line_loaded(self, key: str) -> None:
        """The samples arrived: a time field shown without a clock (see
        `input_axis`) gets its real range now."""
        try:
            if key != self.key():
                return
            self._check_refusal()
            row = self.list.currentRow()
            if row < 0 or self._form_axis_unknown != (key, row):
                return
            self._shown = (None, -2)
            self._show_form(row)
        except Exception as exc:
            _log(f"_on_line_loaded: {exc}")

    def _on_form_committed(self, params: dict[str, Any]) -> None:
        try:
            self._commit_form(params)
        except Exception as exc:
            _log(f"_on_form_committed: {exc}")

    def _commit_form(self, params: dict[str, Any]) -> None:
        key = self.key()
        row = self.list.currentRow()
        if key is None or row < 0 or self.form.step_name is None:
            return
        current = self.session.stack_for(key).entries[row][0]
        # Second line of defence: if the row this form is bound to no
        # longer holds the exact step object the form was built from (it
        # shouldn't, given `_show_form`'s identity check above, but this is
        # cheap and turns any residual desync into a no-op instead of
        # corrupting the wrong step), bail rather than write the new params
        # onto it. Identity, not just `.name`: two steps of the same kind
        # (e.g. `[dewow_a, dewow_b]`, remove row 0) would share a name but
        # are still the wrong step to overwrite -- `_show_form` keeps
        # `self._shown_step` in lockstep with what this form displays, so
        # comparing against that is strictly stronger than comparing names.
        if current is not self._shown_step:
            return
        if current.params == params:
            return
        params, seeded = self._seed_entered_row(key, row, current, params)
        new = build_step(self.form.step_name, **params)
        # Set before replace_step: the stack_changed -> rebuild() ->
        # step_selected echo this triggers reports this exact object back
        # to _show_form, which then correctly recognises it as the step
        # already on screen and skips rebuilding the editors.
        self._shown_step = new
        self.session.replace_step(key, row, new)
        if seeded is None:
            return
        name, found = seeded
        if found:
            self.form.show_row(name, params[name])
        else:
            # After the replace: a commit that builds clears the message.
            what = (
                "the zero crossing"
                if current.params.get("mode") == "zero_crossing"
                else "the first break"
            )
            self.form.message.setText(
                f"Couldn't find {what}, so Time zero starts at row "
                f"{params[name]}. Drag its line or type the row."
            )

    def _seed_entered_row(
        self, key: str, row: int, current: Any, params: dict[str, Any]
    ) -> tuple[dict[str, Any], tuple[str, bool] | None]:
        """On a commit that brings a `row` field into view (its `when` matched
        the step on screen no longer and matches now), start the row where the
        mode being left puts 0 ns on the step's input (its first break, or the
        row nearest its zero crossing), so the step's result does not move.
        Returns the params to build (a new dict; `params` is not changed) and
        `(row field name, whether that row was found)`, or None when this
        commit shows no row field. When none is found the stored row stays.
        Every such switch seeds, not only the first: the row the user last
        typed may be far from where the data is."""
        for spec in get_step(current.name).schema():
            if spec.kind != "row" or spec.when is None:
                continue
            if param_visible(spec, current.params) or not param_visible(spec, params):
                continue
            if "threshold" not in params:
                return params, None
            # Seeded from the mode being left, at its own threshold.
            left = {**params, "mode": current.params.get("mode")}
            found = step_inputs.time_zero_seed(self.session, key, row, left)
            if found is None:
                return params, (spec.name, False)
            return {**params, spec.name: found}, (spec.name, True)
        return params, None

    # ---- list events ------------------------------------------------------
    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        key = self.key()
        if key is None:
            return
        row = self.list.row(item)
        flag = item.checkState() == Qt.CheckState.Checked
        if self.session.stack_for(key).entries[row][1] != flag:
            self.session.set_step_enabled(key, row, flag)

    def _on_current_row(self, row: int) -> None:
        try:
            if not self._updating:
                self._update_row_buttons()
                if self.diff_action.isChecked():
                    # The note follows the selected row's chain while the
                    # Difference view is on: refresh it before `step_selected`
                    # reaches listeners that read `refusal()`.
                    self._check_refusal()
                self.step_selected.emit(row)
                if self.diff_action.isChecked():
                    self._emit_difference(True)
        except Exception as exc:
            _log(f"_on_current_row: {exc}")

    def _on_rows_moved(self, _parent: Any, start: int, _end: int, _dest: Any, row: int) -> None:
        try:
            if self._updating:
                return
            key = self.key()
            if key is None:
                return
            dst = dest_index(start, row)
            if dst != start:
                self.session.move_step(key, start, dst)
                # The view always shows the selected step (#13): the selection
                # followed the drag, so the Difference view follows it too.
                if self.diff_action.isChecked():
                    self._emit_difference(True)
        except Exception as exc:
            _log(f"_on_rows_moved: {exc}")

    # ---- actions ----------------------------------------------------------
    def add_step(self, name: str) -> None:
        key = self.key()
        if key is None:
            return
        if required_params(name):
            self.add_step_requested.emit(name)
            return
        self.session.append_step(key, build_step(name, **default_params(name)))
        self.list.setCurrentRow(self.list.count() - 1)

    def input_axis(self, row: int) -> tuple[float, float, int] | None:
        """(t0_ns, dt_ns, n_samples) of what the step at `row` receives, or
        None while its clock is unknown. See `step_inputs.input_axis`."""
        key = self.key()
        assert key is not None
        return step_inputs.input_axis(self.session, key, row)

    def time_axis(self) -> tuple[float, float, int]:
        """The axis a step appended now would receive. See `step_inputs.time_axis`."""
        key = self.key()
        assert key is not None
        return step_inputs.time_axis(self.session, key)

    def probe_radargram(self, key: str) -> Radargram | None:
        """What a step appended now would receive. See `step_inputs.probe_radargram`."""
        return step_inputs.probe_radargram(self.session, key)

    def seed_params(self, name: str, key: str) -> dict[str, Any] | None:
        """What to start `name`'s fields at for this line. See `step_inputs.seed_params`."""
        return step_inputs.seed_params(self.session, name, key)

    def build_add_dialog(self, name: str) -> AddStepDialog:
        key = self.key()
        assert key is not None
        line = self.session.line_for_key(key)
        return AddStepDialog(
            name,
            header=line.header,
            radargram=self.probe_radargram(key),
            params=self.seed_params(name, key),
            parent=self,
        )

    def append_from_dialog(self, dialog: AddStepDialog) -> None:
        key = self.key()
        step = dialog.result_step()
        if key is None or step is None:
            return
        self.session.append_step(key, step)
        self.list.setCurrentRow(self.list.count() - 1)

    def add_step_with_dialog(self, name: str) -> None:
        key = self.key()
        if key is None:
            return
        if not needs_dialog(name):
            required = [s for s in get_step(name).schema() if s.required]
            # Neither seed is a guess. The identity curve changes nothing and
            # the strip edits it; a time parameter starts at the end of the
            # record the new step will receive, so a cutoff there is a
            # no-op and the line is dragged in from it.
            t0, dt, n = self.time_axis()
            params = {
                s.name: identity_curve(t0, dt, n) if s.kind == "curve" else t0 + n * dt
                for s in required
            }
            params.update(default_params(name))
            self.session.append_step(key, build_step(name, **params))
            self.list.setCurrentRow(self.list.count() - 1)
            return
        dialog = self.build_add_dialog(name)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.append_from_dialog(dialog)
        finally:
            # Parenting (`parent=self` in build_add_dialog) keeps Qt from
            # segfaulting on a parentless-widget GC, but it also means the
            # dialog otherwise lives on, hidden, for the dock's whole
            # lifetime -- every add-step interaction would leak one.
            dialog.deleteLater()

    def remove_selected(self) -> None:
        key = self.key()
        row = self.list.currentRow()
        if key is None or row < 0:
            return
        self.session.remove_step(key, row)

    def move_selected(self, delta: int) -> None:
        key = self.key()
        row = self.list.currentRow()
        dst = row + delta
        if key is None or row < 0 or not 0 <= dst < self.list.count():
            return
        self.session.move_step(key, row, dst)
        self.list.setCurrentRow(dst)

    def apply_to_grid(self, confirm: bool = True) -> list[str]:
        key = self.key()
        if key is None:
            return []
        line = self.session.line_for_key(key)
        grid = self.session.grid_for_line(line)
        if grid is None:
            self.status.setText("this line is not in a grid")
            return []
        if confirm:
            answer = QMessageBox.question(
                self,
                "Apply to grid",
                f"Replace the processing stack of every other line in grid {grid.id} "
                "with this one?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.status.setText("cancelled; nothing was applied")
                return []
        changed = self.session.apply_stack_to_grid(key, grid.id)
        self.status.setText(f"applied to {len(changed)} line(s) in grid {grid.id}")
        return changed
