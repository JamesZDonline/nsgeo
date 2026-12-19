"""Grid dialog: one corner table, one Fit, one set of numbers.

Corners are typed, picked on the map (plugin.py runs the pick, through
`pick_requested`/`pick_all_requested` and `set_corner`) or read from a
polygon into a single table in any CRS; Fit places the grid from them and
fills the form, which the user can still edit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from nsgeo.geometry import Grid, fit_grid_from_corners
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_display import VELOCITY_DECIMALS, same_velocity, velocity_number
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsGeometry,
    QgsMapLayerProxyModel,
    QgsPointXY,
    QgsProject,
    QgsUnitTypes,
    QgsVectorLayer,
)
from qgis.gui import (
    QgsFeaturePickerWidget,
    QgsMapCanvas,
    QgsMapLayerComboBox,
    QgsProjectionSelectionWidget,
)
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis.crs_rule import (
    CRS_SCALE_WARN,
    choose_crs,
    crs_check,
    crs_scale_error,
    project_reason,
)
from nsgeo_qgis.lookup import (
    CORNER_ROLES,
    CORNER_TABLE_ORDER,
    SizeSuggestion,
    compass_label,
    corner_frame,
    roles_from_ring,
    rotate_roles,
)
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.grid_overlay import GridOverlay, tag_text

COL_ROLE, COL_A, COL_B, COL_FROM, COL_PICK, COL_OFF = range(6)

# What the velocity box reads at 0: the grid has no velocity, and each of its
# lines uses its header's dielectric instead (#4).
VELOCITY_UNSET = "from line headers"

# A measured grid side shorter than this (metres) is not a grid: it is
# degrees read as metres, or a CRS that is not the one the corners were
# measured in. A degree-sized grid fits to RMS 0.000 and would move an
# existing grid thousands of kilometres.
MIN_MEASURED_SIZE = 0.1


#: The Spacing box's starting value (also what Fit to these tracks proposes
#: when the tracks give nothing to measure one from).
DEFAULT_SPACING = 0.5


def _spin(lo: float, hi: float, decimals: int, step: float, value: float = 0.0) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(step)
    s.setValue(value)
    return s


# Round 4's fix for Finding 2 (crs_hint clipped to one line) split the
# dialog's single QFormLayout into form_top/form_bottom around crs_hint,
# a real QVBoxLayout sibling rather than a nested-form row. Two separate
# QFormLayouts each size their own label column independently, though,
# so without this the top two rows (round 5, Finding 4: measured
# id_edit.x() == crs_widget.x() == 48 against origin_x.x() ==
# azimuth.x() == 236) sat well left of, and wider than, every row below.
# Building every row's label from this one shared width keeps both
# layouts' label columns aligned regardless of which form a given row
# ends up in.
#: A new magnetometer grid starts at the usual walked grid: 30 x 30 m, 0.5 m traverses.
MAG_GRID_SIZE_M = 30.0
MAG_GRID_SPACING_M = 0.5
GPR_GRID_SIZE_M = 10.0

_FORM_LABELS = (
    "Id",
    "Instrument",
    "CRS",
    "Origin E, N",
    "Azimuth (° cw from N to +Y)",
    "Size X, Y (m)",
    "Default spacing (m)",
    "Velocity (m/ns)",
)


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


@dataclass(frozen=True)
class _GridSnapshot:
    """The grid CRS and numbers as a Fit found them (to put back on a refusal)."""

    crs: QgsCoordinateReferenceSystem  # what crs_widget showed
    grid_crs: QgsCoordinateReferenceSystem  # what the numbers are in
    numbers: tuple[float, float, float]  # origin E, N, azimuth
    anchor: tuple[QgsCoordinateReferenceSystem, float, float, float] | None
    auto_note: str
    crs_message: str


def _join(names: list[str]) -> str:
    """ "a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _label(text: str, width: int) -> QLabel:
    label = QLabel(text)
    label.setMinimumWidth(width)
    return label


class GridDialog(QDialog):
    pick_requested = pyqtSignal(int)
    pick_all_requested = pyqtSignal()
    corners_changed = pyqtSignal()
    pick_polygon_requested = pyqtSignal()

    def __init__(
        self,
        session: SiteSession,
        grid: Grid | None = None,
        parent: QWidget | None = None,
        canvas: QgsMapCanvas | None = None,
        instrument: str = "gpr",
        *,
        proposed: Grid | None = None,
        suggested: SizeSuggestion | None = None,
        lock_instrument: bool = False,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.existing = grid
        self.canvas = canvas
        # The marks on the map while the dialog is open (spec 4.8); `finished`
        # takes them back, and plugin_parts/grid_dialog_flow.py's
        # clear_if_current is the net for a dialog destroyed without it.
        self.overlay: GridOverlay | None = None if canvas is None else GridOverlay(canvas)
        # The grid CRS is automatic until the user picks one by hand, and
        # never for an existing grid (C4). Every write the dialog itself
        # makes to crs_widget happens under _setting_crs, because crsChanged
        # fires on a programmatic setCrs too.
        self._crs_auto = grid is None
        self._setting_crs = False
        self._grid_crs = QgsCoordinateReferenceSystem()  # the CRS the form's numbers are in
        self._auto_note = ""  # why the dialog picked the CRS, when it did
        self._crs_message = ""  # a hand pick that could not be honoured
        # Full-precision ground anchor (R10): (CRS, E, N, azimuth) in the last
        # metric CRS the grid was in. A spin box rounds to 3 decimals, which in
        # degrees is ~100 m, so a hand pick converts from here, not from the
        # boxes; a hand edit of the numbers while the CRS is not metric
        # re-derives only the part that was edited (R11).
        self._anchor: tuple[QgsCoordinateReferenceSystem, float, float, float] | None = None
        self._setting_numbers = False  # the dialog is writing origin/azimuth
        self.setWindowTitle(f"Grid · {grid.id}" if grid else "New grid")
        layout = QVBoxLayout(self)

        # Row state: (point in corners_crs, source) or None, in CORNER_ROLES
        # order. Full precision lives here; the cells show a rounded copy.
        self._corners: list[tuple[QgsPointXY, str] | None] = [None] * 4
        self._filling = False  # the dialog is writing cells: not a user edit
        self._sizing = False  # the dialog is writing a size box: not "typed"
        self._typed = [False, False]
        self._suggested = False  # the tape files' size is in the boxes (new grid)
        # A new grid nobody has located: centred on the map view, and kept
        # centred as its size changes, until an origin is typed or corners fit.
        self._centring = False
        self._measured: tuple[float | None, float | None] | None = None
        self._fit_line = ""  # the last Fit's message; errors only cover it
        # What the map overlay could not draw this refresh, and the message
        # it put on fit_status for that (never in _fit_line).
        self._overlay_failed: list[str] = []
        self._overlay_message = ""
        self._offsets: list[float | None] = [None] * 4
        layout.addWidget(self._build_corner_group())

        # Round 4, Finding 2: crs_hint needs to be a real sibling in the
        # *outer* QVBoxLayout, not a row inside a QFormLayout nested in
        # it via addLayout() -- QFormLayout rows added that way do not
        # participate in Qt's height-for-width layout pass (verified
        # directly: the identical QLabel, added straight to a QVBoxLayout
        # instead, sizes correctly; nested inside the form it was locked
        # to a single-line row height regardless of heightForWidth()).
        # The form is split in two around it so it still reads Id, CRS,
        # [hint], Origin, ... top to bottom.
        form_top = QFormLayout()
        form_bottom = QFormLayout()
        self.id_edit = QLineEdit()
        # A grid's instrument is fixed once it exists (the session refuses to
        # change it), so an existing grid shows its own and the combo is off.
        self.instrument_combo = QComboBox()
        self.instrument_combo.addItem("GPR", "gpr")
        self.instrument_combo.addItem("Magnetometer", "mag")
        self.crs_widget = QgsProjectionSelectionWidget()
        self.origin_x = _spin(-1e8, 1e8, 3, 0.1)
        self.origin_y = _spin(-1e8, 1e8, 3, 0.1)
        self.azimuth = _spin(0.0, 360.0, 3, 0.5)
        self.azimuth.setWrapping(True)
        self.size_x = _spin(0.0, 1e5, 2, 0.5, 10.0)
        self.size_y = _spin(0.0, 1e5, 2, 0.5, 10.0)
        self.spacing = _spin(0.01, 100.0, 3, 0.05, DEFAULT_SPACING)
        # Optional (#4): 0 is "unset", and each line then falls back on its
        # own header dielectric -- resolve_velocity's last tier.
        self.velocity = _spin(0.0, 0.3, VELOCITY_DECIMALS, 0.001)
        self.velocity.setSpecialValueText(VELOCITY_UNSET)
        self.velocity_hint = QLabel(self._header_hint(grid))
        self.crs_hint = QLabel("")
        self.crs_hint.setWordWrap(True)
        origin_row = QHBoxLayout()
        origin_row.addWidget(self.origin_x)
        origin_row.addWidget(self.origin_y)
        size_row = QHBoxLayout()
        size_row.addWidget(self.size_x)
        size_row.addWidget(self.size_y)
        vel_row = QHBoxLayout()
        vel_row.addWidget(self.velocity)
        vel_row.addWidget(self.velocity_hint)
        self._velocity_label = _label("Velocity (m/ns)", 0)
        label_width = max(QLabel(text).sizeHint().width() for text in _FORM_LABELS)
        form_top.addRow(_label("Id", label_width), self.id_edit)
        form_top.addRow(_label("Instrument", label_width), self.instrument_combo)
        form_top.addRow(_label("CRS", label_width), self.crs_widget)
        form_bottom.addRow(_label("Origin E, N", label_width), origin_row)
        form_bottom.addRow(_label("Azimuth (° cw from N to +Y)", label_width), self.azimuth)
        form_bottom.addRow(_label("Size X, Y (m)", label_width), size_row)
        self.size_hint = QLabel("")
        self.size_hint.setWordWrap(True)
        self.use_measured_button = QPushButton("Use these")
        self.use_measured_button.clicked.connect(self.use_measured_size)
        hint_row = QHBoxLayout()
        hint_row.addWidget(self.size_hint, 1)
        hint_row.addWidget(self.use_measured_button)
        self.size_hint.hide()
        self.use_measured_button.hide()
        form_bottom.addRow(_label("", label_width), hint_row)
        # Where a suggested size came from (a new grid opened from the tape files).
        self.files_hint = QLabel("")
        self.files_hint.setWordWrap(True)
        self.files_hint.setStyleSheet("color: gray;")
        self.files_hint.hide()
        form_bottom.addRow(_label("", label_width), self.files_hint)
        form_bottom.addRow(_label("Default spacing (m)", label_width), self.spacing)
        self._velocity_label.setMinimumWidth(label_width)
        form_bottom.addRow(self._velocity_label, vel_row)
        layout.addLayout(form_top)
        # Round 3, Finding 2: crs_hint sharing a row with crs_widget (in
        # a QHBoxLayout, the way velocity_hint shares with velocity)
        # squeezed crs_widget down to an unreadable few px whenever the
        # hint had anything to say -- exactly the moment F3 added it to
        # be seen. velocity_hint's text is always short ("header ε 14 ≈
        # 0.0801 m/ns"); crs_hint's can run to a full sentence, so
        # it was moved to its own row -- which round 4's Finding 2 then
        # found was silently clipped to one line's height regardless
        # (see the comment above form_top/form_bottom): added directly
        # to this outer layout instead, it sizes to its real content.
        layout.addWidget(self.crs_hint)
        layout.addLayout(form_bottom)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.id_edit.textChanged.connect(self._validate)
        self.velocity.valueChanged.connect(self._validate)
        self.size_x.valueChanged.connect(self._validate)
        self.size_y.valueChanged.connect(self._validate)
        self.crs_widget.crsChanged.connect(self._on_grid_crs_changed)
        self.crs_widget.crsChanged.connect(self._validate)
        # The local-scale-factor check below depends on where the grid
        # actually is, so a change to the origin can flip its own
        # verdict (round 3, Finding 1) -- unlike id/velocity/size, this
        # was not wired at all before this round.
        self.origin_x.valueChanged.connect(self._validate)
        self.origin_y.valueChanged.connect(self._validate)
        for w, part in ((self.origin_x, "origin"), (self.origin_y, "origin"), (self.azimuth, "az")):
            w.valueChanged.connect(lambda _v, part=part: self._on_numbers_edited(part))
        self.size_x.valueChanged.connect(lambda _v: self._size_edited(0))
        self.size_y.valueChanged.connect(lambda _v: self._size_edited(1))
        self.size_x.valueChanged.connect(self._recentre)
        self.size_y.valueChanged.connect(self._recentre)
        for w in (self.origin_x, self.origin_y, self.azimuth, self.size_x, self.size_y):
            w.valueChanged.connect(self._refresh_derived)
        self.crs_widget.crsChanged.connect(self._refresh_derived)
        if canvas is not None:
            self._wire_overlay(canvas)

        project_crs = QgsProject.instance().crs()
        # Round 1 and 2 fell back to a placeholder CRS (first EPSG:4326,
        # then EPSG:3857) when the project had none, reasoning it was
        # harmless because a real QGIS project's own CRS is (almost)
        # never invalid. Round 3: EPSG:3857 itself turned out to be
        # exactly the failure this dialog exists to prevent (a CRS that
        # merely *passes* the guard, chosen only because it does) -- the
        # next placeholder would only repeat that pattern with a
        # different CRS. No fallback: an unset CRS is refused by the
        # authid() check below like any other unusable one, with the
        # same visible, actionable hint.
        if project_crs.isValid():
            self._write_crs(project_crs)
        if grid is not None:
            self._prefill(grid)
            self._typed = [True, True]
            self._set_instrument(grid.instrument)
            self.instrument_combo.setEnabled(False)
        elif proposed is not None:
            # Fitted around GPS lines, which never join a mag grid (M17b). Set
            # first: the instrument's usual size must not overwrite the fit's.
            self._set_instrument(proposed.instrument)
            self.instrument_combo.setEnabled(False)
            self._prefill(proposed, keep_id=False)
            self._typed = [True, True]
        else:
            self._settle_crs_at_open()
            self._set_instrument(instrument)
            self.instrument_combo.currentIndexChanged.connect(self._on_instrument_changed)
            if lock_instrument:
                self.instrument_combo.setEnabled(False)
            if suggested is not None:
                # Written as the dialog's own, not typed: corners fitted later win.
                self._sizing = True
                try:
                    if suggested.size_x is not None:
                        self.size_x.setValue(suggested.size_x)
                    if suggested.size_y is not None:
                        self.size_y.setValue(suggested.size_y)
                finally:
                    self._sizing = False
                self.spacing.setValue(suggested.spacing)
                self.files_hint.setText("From the files: " + suggested.text)
                self.files_hint.show()
                self._suggested = True
            # Last: the sizes are settled, so the centre is the grid's centre.
            self._centring = self._centre_on_canvas()
        # What the velocity box opened with: OK compares with this, not with
        # the grid now, because the dialog is modeless (`velocity_unchanged`).
        self._opening_velocity = self.velocity.value()
        self._validate()
        self._refresh_derived()
        self._refresh_overlay()

    # ---- the instrument -----------------------------------------------------
    @property
    def instrument(self) -> str:
        return str(self.instrument_combo.currentData())

    def _set_instrument(self, instrument: str) -> None:
        index = self.instrument_combo.findData(instrument)
        if index < 0:
            raise ValueError(f"unknown instrument {instrument!r}")
        self.instrument_combo.setCurrentIndex(index)
        self._apply_instrument(starting=True)

    def _on_instrument_changed(self, _index: int) -> None:
        try:
            self._apply_instrument(starting=False)
        except Exception as exc:  # noqa: BLE001 -- a slot: it must not raise (module docstring)
            self.fit_status.setText(f"could not switch the instrument: {exc}")

    def _apply_instrument(self, *, starting: bool) -> None:
        """Hide the velocity row for a mag grid. A new grid whose sizes are
        still the dialog's own gets the instrument's usual size and spacing."""
        mag = self.instrument == "mag"
        for w in (self._velocity_label, self.velocity, self.velocity_hint):
            w.setVisible(not mag)
        # Typed sizes, and sizes a Fit measured from the corners, are the
        # user's: a switch never overwrites them.
        if self.existing is not None or (
            not starting and (any(self._typed) or self._measured is not None or self._suggested)
        ):
            return
        self._sizing = True
        try:
            size = MAG_GRID_SIZE_M if mag else GPR_GRID_SIZE_M
            self.size_x.setValue(size)
            self.size_y.setValue(size)
        finally:
            self._sizing = False
        if mag:
            self.spacing.setValue(MAG_GRID_SPACING_M)

    # ---- the map overlay (spec 4.8) ----------------------------------------
    def _wire_overlay(self, canvas: QgsMapCanvas) -> None:
        # Connected last among the form's slots, so a redraw sees the numbers
        # and the CRS after the dialog's own conversions have settled.
        self.corners_changed.connect(self._refresh_overlay)
        for w in (self.origin_x, self.origin_y, self.azimuth, self.size_x, self.size_y):
            w.valueChanged.connect(self._refresh_overlay)
        self.crs_widget.crsChanged.connect(self._refresh_overlay)
        self.corners_crs.crsChanged.connect(self._refresh_overlay)
        self.feature_picker.featureChanged.connect(self._refresh_overlay)
        self.layer_combo.layerChanged.connect(self._refresh_overlay)
        canvas.destinationCrsChanged.connect(self._refresh_overlay)
        self.finished.connect(self._dispose_overlay)

    def _dispose_overlay(self, *_: Any) -> None:
        if self.overlay is not None:
            self.overlay.dispose()

    def _to_canvas(
        self, crs: QgsCoordinateReferenceSystem, points: list[QgsPointXY], what: str
    ) -> list[QgsPointXY] | None:
        """`points` from `crs` into the canvas CRS, or None when that fails
        (`what` is then noted for `_refresh_overlay`'s one message)."""
        assert self.canvas is not None
        target = self.canvas.mapSettings().destinationCrs()
        if not crs.isValid() or not target.isValid():
            return None
        try:
            xform = QgsCoordinateTransform(crs, target, QgsProject.instance())
            out = [xform.transform(p) for p in points]
        except QgsCsException:
            self._overlay_failed.append(what)
            return None
        if not all(math.isfinite(p.x()) and math.isfinite(p.y()) for p in out):
            self._overlay_failed.append(what)
            return None
        return out

    def _chosen_ring(self) -> list[QgsPointXY] | None:
        chosen = self.chosen_polygon()
        if chosen is None:
            return None
        layer, geometry = chosen
        if geometry.isMultipart():
            parts = geometry.asMultiPolygon()
            ring = parts[0][0] if parts and parts[0] else []
        else:
            rings = geometry.asPolygon()
            ring = rings[0] if rings else []
        if not ring:
            return None
        return self._to_canvas(layer.crs(), [QgsPointXY(p) for p in ring], "the chosen polygon")

    def _refresh_overlay(self, *_: Any) -> None:
        # A slot on many signals: report, never raise. All three payloads are
        # worked out before any is applied, so a failure part-way cannot leave
        # the drawn outline disagreeing with "off by".
        overlay = self.overlay
        if overlay is None or overlay.disposed:
            return
        try:
            self._overlay_failed = []
            tags: list[tuple[QgsPointXY, str] | None] = []
            for row, role in enumerate(CORNER_ROLES):
                point = self.corner_point(row)
                moved = (
                    None
                    if point is None
                    else self._to_canvas(self.corners_crs.crs(), [point], role)
                )
                tags.append(
                    None if moved is None else (moved[0], tag_text(role, self.corner_source(row)))
                )
            ring = self._chosen_ring()
            outline = self._grid_outline()
            overlay.set_corners(tags)
            overlay.set_polygon(ring)
            overlay.set_grid(outline)
            self._report_overlay_failures()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self._show_overlay_message(f"could not draw the map overlay: {exc}")

    def _show_overlay_message(self, message: str) -> None:
        """Put the overlay's message on fit_status, but only when it differs
        from the one already reported: an unchanged failure must not overwrite
        what the user is reading (a conversion error, the Fit line)."""
        if message != self._overlay_message:
            self.fit_status.setText(message)
        self._overlay_message = message

    def _report_overlay_failures(self) -> None:
        """One transient message on fit_status for what the overlay could not
        draw; a clean refresh takes back only its own message."""
        failed = self._overlay_failed
        if not failed:
            if self._overlay_message and self.fit_status.text() == self._overlay_message:
                self.fit_status.setText(self._fit_line)
            self._overlay_message = ""
            return
        assert self.canvas is not None
        corners = [CORNER_ROLES[i] for i in CORNER_TABLE_ORDER if CORNER_ROLES[i] in failed]
        items = []
        if corners:
            noun = "corner" if len(corners) == 1 else "corners"
            items.append(f"the {_join(corners)} {noun}")
        items += [w for w in ("the chosen polygon", "the grid") if w in failed]
        crs = self.canvas.mapSettings().destinationCrs().authid()
        self._show_overlay_message(f"the map cannot show {_join(items)} in {crs}")

    def _grid_outline(self) -> list[QgsPointXY] | None:
        """The form's grid as four corners in the canvas CRS, or None while it
        cannot be drawn (see `_grid_drawable`)."""
        grid_crs = self.crs_widget.crs()
        if not self._grid_drawable(grid_crs):
            return None
        sx, sy = self.size_x.value(), self.size_y.value()
        grid = Grid(
            "_",
            (self.origin_x.value(), self.origin_y.value()),
            self.azimuth.value(),
            sx,
            sy,
            grid_crs.authid(),
            0.5,
        )
        world = grid.to_world(np.array([[0, 0], [sx, 0], [sx, sy], [0, sy]], dtype=float))
        return self._to_canvas(
            grid_crs, [QgsPointXY(float(x), float(y)) for x, y in world], "the grid"
        )

    def _grid_drawable(self, grid_crs: QgsCoordinateReferenceSystem) -> bool:
        """Whether the form describes a grid: an origin that is not (0, 0),
        both sizes above 0 and a grid CRS usable at that origin. "Off by" and
        the map overlay both ask this, so they can never disagree."""
        ox, oy = self.origin_x.value(), self.origin_y.value()
        return (
            not (ox == 0.0 and oy == 0.0)
            and self.size_x.value() > 0
            and self.size_y.value() > 0
            and self._crs_check(grid_crs, QgsPointXY(ox, oy))[0] is None
        )

    # ---- corner table -----------------------------------------------------
    def _build_corner_group(self) -> QGroupBox:
        box = QGroupBox("Corners")
        v = QVBoxLayout(box)
        project_crs = QgsProject.instance().crs()
        self.corners_crs = QgsProjectionSelectionWidget()
        self.corners_crs.setCrs(
            project_crs if project_crs.isValid() else QgsCoordinateReferenceSystem("EPSG:4326")
        )
        self._prev_corners_crs = self.corners_crs.crs()
        crs_row = QHBoxLayout()
        crs_row.addWidget(QLabel("Corners in"))
        crs_row.addWidget(self.corners_crs, 1)
        v.addLayout(crs_row)

        self.corner_table = QTableWidget(4, 6)
        self.corner_table.verticalHeader().hide()
        self.pick_buttons: list[QPushButton] = []
        self._filling = True
        for row, name in enumerate(CORNER_ROLES):
            role = QTableWidgetItem(name)
            role.setFlags(role.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.corner_table.setItem(row, COL_ROLE, role)
            for col in (COL_A, COL_B):
                self.corner_table.setItem(row, col, QTableWidgetItem(""))
            for col in (COL_FROM, COL_OFF):
                cell = QTableWidgetItem("")
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.corner_table.setItem(row, col, cell)
            button = QPushButton("Pick")
            button.clicked.connect(lambda _checked=False, r=row: self.pick_requested.emit(r))
            self.corner_table.setCellWidget(row, COL_PICK, button)
            self.pick_buttons.append(button)
        self._filling = False
        # Show the rows clockwise from the origin. The hidden vertical header
        # moves the rows on screen; the logical rows stay role-indexed.
        row_header = self.corner_table.verticalHeader()
        for visual, logical in enumerate(CORNER_TABLE_ORDER):
            row_header.moveSection(row_header.visualIndex(logical), visual)
        # Tab follows the same order, not the role order the buttons were made in.
        for a, b in zip(CORNER_TABLE_ORDER, CORNER_TABLE_ORDER[1:]):
            QWidget.setTabOrder(self.pick_buttons[a], self.pick_buttons[b])
        self._set_headers()
        self.corner_table.itemChanged.connect(self._on_cell_edited)
        self.corners_crs.crsChanged.connect(self._on_corners_crs_changed)
        v.addWidget(self.corner_table)

        buttons = QHBoxLayout()
        self.pick_all_button = QPushButton("Pick all")
        self.pick_all_button.clicked.connect(lambda _checked=False: self.pick_all_requested.emit())
        self.rotate_button = QPushButton("⟳ Rotate")
        self.rotate_button.clicked.connect(self.rotate_corners)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear_corners)
        self.fit_button = QPushButton("Fit")
        self.fit_button.clicked.connect(self.fit_corners)
        for b in (self.pick_all_button, self.rotate_button, self.clear_button, self.fit_button):
            buttons.addWidget(b)
        buttons.addStretch(1)
        v.addLayout(buttons)
        self.fit_status = QLabel("")
        self.fit_status.setWordWrap(True)
        v.addWidget(self.fit_status)

        divider = QLabel("or fill all four from a polygon")
        divider.setStyleSheet("color: gray; border-top: 1px solid gray; padding-top: 4px;")
        v.addWidget(divider)
        self.layer_combo = QgsMapLayerComboBox()
        self.layer_combo.setFilters(QgsMapLayerProxyModel.Filter.PolygonLayer)
        self.feature_picker = QgsFeaturePickerWidget()
        self.layer_combo.layerChanged.connect(self._follow_layer_list)
        self.layer_combo.currentIndexChanged.connect(self._follow_layer_list)
        self.feature_picker.setLayer(self.layer_combo.currentLayer())
        polygon_row = QHBoxLayout()
        polygon_row.addWidget(self.layer_combo, 1)
        polygon_row.addWidget(self.feature_picker, 1)
        self.pick_polygon_button = QPushButton("Pick on map")
        self.pick_polygon_button.clicked.connect(
            lambda _checked=False: self.pick_polygon_requested.emit()
        )
        self.fill_button = QPushButton("Fill")
        self.fill_button.clicked.connect(self.fill_from_polygon)
        polygon_row.addWidget(self.pick_polygon_button)
        polygon_row.addWidget(self.fill_button)
        v.addLayout(polygon_row)
        return box

    def _geographic(self) -> bool:
        return self.corners_crs.crs().isGeographic()

    def _set_headers(self) -> None:
        a, b = ("lon", "lat") if self._geographic() else ("E", "N")
        self.corner_table.setHorizontalHeaderLabels(["corner", a, b, "from", "", "off by"])

    def _fmt(self, value: float) -> str:
        return f"{value:.8f}" if self._geographic() else f"{value:.3f}"

    def _write_row(self, row: int) -> None:
        entry = self._corners[row]
        cells = (
            ("", "", "")
            if entry is None
            else (
                self._fmt(entry[0].x()),
                self._fmt(entry[0].y()),
                entry[1],
            )
        )
        self._filling = True
        try:
            for col, text in zip((COL_A, COL_B, COL_FROM), cells):
                self.corner_table.item(row, col).setText(text)
        finally:
            self._filling = False

    def _set_fit_line(self, text: str) -> None:
        self._fit_line = text
        self.fit_status.setText(text)

    def _rows_changed(self) -> None:
        # A good row change brings the last Fit's line back over any error.
        self.fit_status.setText(self._fit_line)
        self._refresh_derived()
        self.corners_changed.emit()

    def corner_point(self, row: int) -> QgsPointXY | None:
        entry = self._corners[row]
        return None if entry is None else QgsPointXY(entry[0])

    def corner_source(self, row: int) -> str:
        entry = self._corners[row]
        return "" if entry is None else entry[1]

    def corner_offsets(self) -> list[float | None]:
        return list(self._offsets)

    def set_corner(
        self, row: int, point: QgsPointXY, crs: QgsCoordinateReferenceSystem, source: str
    ) -> bool:
        target = self.corners_crs.crs()
        converted = QgsPointXY(point)
        if crs != target:
            try:
                xform = QgsCoordinateTransform(crs, target, QgsProject.instance())
                converted = xform.transform(point)
            except QgsCsException:
                self.fit_status.setText(f"could not convert that point into {target.authid()}")
                return False
        self._corners[row] = (converted, source)
        self._write_row(row)
        self._rows_changed()
        return True

    def _on_cell_edited(self, item: QTableWidgetItem) -> None:
        # itemChanged slot: report, never raise (Qt would swallow it).
        if self._filling or item.column() not in (COL_A, COL_B):
            return
        try:
            row = item.row()
            prev = self._corners[row]
            vals: list[float | None] = []
            bad: str | None = None
            for col, comp in ((COL_A, 0), (COL_B, 1)):
                text = self.corner_table.item(row, col).text().strip()
                if not text:
                    vals.append(None)
                    continue
                kept = None if prev is None else (prev[0].x(), prev[0].y())[comp]
                if kept is not None and text == self._fmt(kept):
                    vals.append(kept)  # untouched cell: keep full precision
                    continue
                try:
                    num = float(text)
                    if not math.isfinite(num):
                        raise ValueError(text)
                    vals.append(num)
                except ValueError:
                    vals.append(None)
                    bad = text
            x, y = vals
            if bad is None and x is not None and y is not None:
                self._corners[row] = (QgsPointXY(x, y), "typed")
            else:
                self._corners[row] = None
            self._filling = True
            try:
                self.corner_table.item(row, COL_FROM).setText("typed" if self._corners[row] else "")
            finally:
                self._filling = False
            self._rows_changed()
            if bad is not None:
                self.fit_status.setText(f"{CORNER_ROLES[row]}: '{bad}' is not a number")
            elif self._corners[row] is None and (vals[0] is None) != (vals[1] is None):
                self.fit_status.setText(f"{CORNER_ROLES[row]}: needs both coordinates")
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not read that cell: {exc}")

    def _on_corners_crs_changed(self, *_: Any) -> None:
        try:
            old, new = self._prev_corners_crs, self.corners_crs.crs()
            if old == new:
                return
            if not new.isValid():
                return
            converted: list[tuple[QgsPointXY, str] | None] = []
            try:
                xform = QgsCoordinateTransform(old, new, QgsProject.instance())
                for entry in self._corners:
                    converted.append(
                        None if entry is None else (xform.transform(entry[0]), entry[1])
                    )
            except QgsCsException:
                self.fit_status.setText(f"could not convert the corners into {new.authid()}")
                self.corners_crs.blockSignals(True)
                self.corners_crs.setCrs(old)
                self.corners_crs.blockSignals(False)
                return
            self._prev_corners_crs = new
            self._corners = converted
            self._set_headers()
            for row in range(4):
                self._write_row(row)
            self._rows_changed()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not change the corners' CRS: {exc}")

    def clear_corners(self) -> None:
        try:
            self._corners = [None] * 4
            self._measured = None
            self._fit_line = ""
            for row in range(4):
                self._write_row(row)
            self._rows_changed()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not clear the corners: {exc}")

    def rotate_corners(self) -> None:
        try:
            self._corners = rotate_roles(self._corners)
            # The old +Y edge is the new +X edge, so the sizes swap with it.
            sx, sy = self.size_x.value(), self.size_y.value()
            self._sizing = True
            try:
                self.size_x.setValue(sy)
                self.size_y.setValue(sx)
            finally:
                self._sizing = False
            self._typed = [self._typed[1], self._typed[0]]
            if self._measured is not None:
                self._measured = (self._measured[1], self._measured[0])
            for row in range(4):
                self._write_row(row)
            self._rows_changed()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not rotate the corners: {exc}")

    # ---- fill from a polygon ----------------------------------------------
    def _follow_layer_list(self, *_: Any) -> None:
        # The feature list follows whatever the layer list shows, read here,
        # never from a signal's argument. When the first polygon layer is
        # added to the project, QGIS 3.44 emits currentIndexChanged(0) then
        # layerChanged(<layer>), but QGIS 4.2 emits layerChanged(None) while
        # the index is still -1 and then only currentIndexChanged(0) (both
        # traced in qgis/qgis:3.44 and :4.2). Following layerChanged alone
        # left the feature list empty on 4.2, so this listens to both.
        try:
            layer = self.layer_combo.currentLayer()
            shown = self.feature_picker.layer()
            if (layer is None) != (shown is None) or (
                layer is not None and shown is not None and layer.id() != shown.id()
            ):
                self.feature_picker.setLayer(layer)
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not list that layer's features: {exc}")

    def set_polygon_feature(self, layer: QgsVectorLayer, fid: int) -> bool:
        """Select a polygon in both lists (the map pick's way in).

        The layer list offers only this project's polygon layers, and its
        setLayer() answers any other layer by quietly dropping the current
        choice, while the feature picker would take the fid regardless --
        the two lists would then name different layers. A layer the list
        does not offer therefore changes neither, and the status line says
        why. Returns whether the polygon was selected.
        """
        offered = any(self.layer_combo.layer(i) is layer for i in range(self.layer_combo.count()))
        if not offered:
            self.fit_status.setText(
                f"{layer.name()} is not a polygon layer of this project, so it cannot be chosen"
            )
            return False
        self.layer_combo.setLayer(layer)
        self.feature_picker.setLayer(layer)
        self.feature_picker.setFeature(fid)
        return True

    def chosen_polygon(self) -> tuple[QgsVectorLayer, QgsGeometry] | None:
        """The layer and geometry the lists name, or None.

        Layer and fid both come from the feature picker, so they can never
        belong to two different layers.
        """
        layer = self.feature_picker.layer()
        if not isinstance(layer, QgsVectorLayer):
            return None
        picked = self.feature_picker.feature()
        if not picked.isValid():
            return None
        feature = layer.getFeature(picked.id())
        if not feature.isValid() or feature.geometry().isNull():
            return None
        return layer, feature.geometry()

    def fill_from_polygon(self) -> None:
        """Fill all four rows from the chosen polygon's first ring. Never fits."""
        try:
            self._fill_from_polygon()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not fill from the polygon: {exc}")

    def _fill_from_polygon(self) -> None:
        layer = self.feature_picker.layer()  # with its fid: see chosen_polygon
        picked = self.feature_picker.feature()
        if not isinstance(layer, QgsVectorLayer) or not picked.isValid():
            self.fit_status.setText("select a polygon feature first")
            return
        geometry = layer.getFeature(picked.id()).geometry()
        ring: list[QgsPointXY] = []
        if not geometry.isNull():
            if geometry.isMultipart():
                parts = geometry.asMultiPolygon()
                ring = parts[0][0] if parts and parts[0] else []
            else:
                rings = geometry.asPolygon()
                ring = rings[0] if rings else []
        if not ring:
            self.fit_status.setText("this feature has no rings to read corners from")
            return
        if not layer.crs().isValid():
            # A transform from an invalid CRS is the identity: it would put
            # the layer's numbers in the rows as if they were Corners in.
            self.fit_status.setText(f"{layer.name()} has no CRS: set one in its Layer Properties")
            return
        target = self.corners_crs.crs()
        try:
            xform = QgsCoordinateTransform(layer.crs(), target, QgsProject.instance())
            points = [xform.transform(QgsPointXY(p)) for p in ring]
        except QgsCsException:
            self.fit_status.setText(f"could not convert the polygon into {target.authid()}")
            return
        # In degrees, a step in longitude is shorter than one in latitude by
        # cos(mean latitude); roles and compass work in that corrected plane.
        scale = 1.0
        if target.isGeographic():
            scale = math.cos(math.radians(sum(p.y() for p in points) / len(points)))
        plane = [(p.x() * scale, p.y()) for p in points]
        try:
            ordered, idx = roles_from_ring(plane)
        except ValueError as exc:
            self.fit_status.setText(str(exc))
            return
        centre = (sum(p[0] for p in ordered) / 4, sum(p[1] for p in ordered) / 4)
        by_plane = {pl: pt for pl, pt in zip(plane, points)}
        rows = [
            (
                QgsPointXY(by_plane[xy]),
                f"v{i} {compass_label(xy, centre)}",
            )
            for xy, i in zip(ordered, idx)
        ]
        for row, (point, source) in enumerate(rows):
            self.set_corner(row, point, target, source)

    # ---- fit --------------------------------------------------------------
    def _corners_in_grid_crs(
        self, grid_crs: QgsCoordinateReferenceSystem
    ) -> list[tuple[float, float] | None]:
        source = self.corners_crs.crs()
        xform = (
            None
            if source == grid_crs
            else QgsCoordinateTransform(source, grid_crs, QgsProject.instance())
        )
        out: list[tuple[float, float] | None] = []
        for entry in self._corners:
            if entry is None:
                out.append(None)
                continue
            p = entry[0] if xform is None else xform.transform(entry[0])
            out.append((p.x(), p.y()))
        return out

    def fit_corners(self) -> None:
        # clicked slot: every failure becomes a message in fit_status. A
        # refused Fit changes nothing, including an automatic CRS switched
        # in by this same Fit.
        snapshot = self._grid_snapshot()
        try:
            unreadable = self._unreadable_row()
            if unreadable is not None:
                self._set_fit_line(unreadable)
                return
            corners_crs = self.corners_crs.crs()
            if corners_crs.isGeographic() and any(
                self._lonlat(e[0], corners_crs) is None for e in self._corners if e is not None
            ):
                self._set_fit_line(
                    "these are not longitudes and latitudes: "
                    "check that Corners in is the CRS they were measured in"
                )
                return
            if self._crs_auto:
                self._settle_crs_from_corners()
            if not self._fit_corners(snapshot):
                self._restore_grid(snapshot)
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self._restore_grid(snapshot)
            self._set_fit_line(f"fit failed: {exc}")

    def _fit_corners(self, snapshot: _GridSnapshot) -> bool:
        """The fit proper; False when it refused (and said why)."""
        grid_crs = self.crs_widget.crs()
        if not grid_crs.authid() or grid_crs.mapUnits() != Qgis.DistanceUnit.Meters:
            self._set_fit_line("set a metric CRS for the grid first")
            return False
        try:
            points = self._corners_in_grid_crs(grid_crs)
        except QgsCsException:
            self._set_fit_line(f"could not convert the corners into {grid_crs.authid()}")
            return False
        try:
            frame = corner_frame(points)
            fit = fit_grid_from_corners(frame.local, frame.world)
        except ValueError as exc:
            self._set_fit_line(str(exc))
            return False
        measured_sizes = [m for m in (frame.size_x, frame.size_y) if m is not None]
        if measured_sizes and min(measured_sizes) < MIN_MEASURED_SIZE:
            self._set_fit_line(
                f"the corners are only {min(measured_sizes):.4f} m apart in "
                f"{self.corners_crs.crs().authid()}: "
                "check that Corners in is the CRS they were measured in"
            )
            return False
        if grid_crs != snapshot.crs:
            self._crs_message = ""  # the grid was rewritten by this Fit
        self._centring = False
        self._write_numbers(grid_crs, fit.origin[0], fit.origin[1], fit.azimuth)
        self._sizing = True
        try:
            for axis, box, measured in (
                (0, self.size_x, frame.size_x),
                (1, self.size_y, frame.size_y),
            ):
                if measured is not None and not self._typed[axis]:
                    box.setValue(measured)
        finally:
            self._sizing = False
        self._measured = (frame.size_x, frame.size_y)
        rms = f"{fit.residual_rms:.3f}"
        line = f"rigid fit RMS {rms} m from {len(frame.rows)} corners"
        if rms != "0.000":
            line += " · not quite square: see off by"
        self._set_fit_line(line)
        self._validate()
        self._refresh_derived()
        return True

    def _grid_snapshot(self) -> _GridSnapshot:
        return _GridSnapshot(
            self.crs_widget.crs(),
            self._grid_crs,
            (self.origin_x.value(), self.origin_y.value(), self.azimuth.value()),
            self._anchor,
            self._auto_note,
            self._crs_message,
        )

    def _restore_grid(self, snap: _GridSnapshot) -> None:
        """Put the grid CRS, origin, azimuth, anchor and CRS hint back exactly
        as `snap`."""
        now = (self.origin_x.value(), self.origin_y.value(), self.azimuth.value())
        if self.crs_widget.crs() != snap.crs or now != snap.numbers:
            self._write_crs(snap.crs)
            self._grid_crs = snap.grid_crs
            self._setting_numbers = True
            try:
                for box, value in zip((self.origin_x, self.origin_y, self.azimuth), snap.numbers):
                    box.setValue(value)
            finally:
                self._setting_numbers = False
        self._anchor = snap.anchor
        self._auto_note, self._crs_message = snap.auto_note, snap.crs_message
        self._validate()
        self._refresh_derived()

    def _unreadable_row(self) -> str | None:
        """Why Fit cannot use the table as it stands: the first row (in
        on-screen order) that holds text but no point, or None. Such a row is not an
        empty one, and dropping it would fit the others without saying."""
        for row in CORNER_TABLE_ORDER:
            if self._corners[row] is not None:
                continue
            texts = [self.corner_table.item(row, c).text().strip() for c in (COL_A, COL_B)]
            if sum(bool(t) for t in texts) == 1:
                return f"{CORNER_ROLES[row]} has only one coordinate: fill both or clear it"
            for text in texts:
                if text and not _is_number(text):
                    return f"{CORNER_ROLES[row]}: {text!r} is not a number: fix it or clear the row"
        return None

    # ---- typed sizes ------------------------------------------------------
    def _size_edited(self, axis: int) -> None:
        if not self._sizing:
            self._typed[axis] = True

    def sizes_typed(self) -> tuple[bool, bool]:
        return (self._typed[0], self._typed[1])

    def measured_size(self) -> tuple[float | None, float | None] | None:
        return self._measured

    def use_measured_size(self) -> None:
        try:
            if self._measured is None:
                return
            self._sizing = True
            try:
                for box, measured in zip((self.size_x, self.size_y), self._measured):
                    if measured is not None:
                        box.setValue(measured)
            finally:
                self._sizing = False
            self._typed = [False, False]
            self._refresh_derived()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not use the measured size: {exc}")

    # ---- off-by and the size hint -----------------------------------------
    def _refresh_derived(self, *_: Any) -> None:
        try:
            self._refresh_off_by()
            self._refresh_size_hint()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self.fit_status.setText(f"could not update the corner offsets: {exc}")

    def _refresh_off_by(self) -> None:
        offsets: list[float | None] = [None] * 4
        grid_crs = self.crs_widget.crs()
        ox, oy = self.origin_x.value(), self.origin_y.value()
        sx, sy = self.size_x.value(), self.size_y.value()
        if self._grid_drawable(grid_crs):
            try:
                points = self._corners_in_grid_crs(grid_crs)
                grid = Grid("_", (ox, oy), self.azimuth.value(), sx, sy, grid_crs.authid(), 0.5)
                expect = grid.to_world(np.array([[0, 0], [sx, 0], [sx, sy], [0, sy]], dtype=float))
                for i, p in enumerate(points):
                    if p is not None:
                        offsets[i] = float(np.hypot(p[0] - expect[i, 0], p[1] - expect[i, 1]))
            except (QgsCsException, ValueError):
                offsets = [None] * 4
        self._offsets = offsets
        self._filling = True
        try:
            for row, off in enumerate(offsets):
                self.corner_table.item(row, COL_OFF).setText("" if off is None else f"{off:.2f} m")
        finally:
            self._filling = False

    def _refresh_size_hint(self) -> None:
        show = False
        if self._measured is not None:
            mx, my = self._measured
            for axis, measured, box in ((0, mx, self.size_x), (1, my, self.size_y)):
                if (
                    measured is not None
                    and self._typed[axis]
                    and abs(measured - box.value()) >= 0.005
                ):
                    show = True
            if show:
                fx = "?" if mx is None else f"{mx:.2f}"
                fy = "?" if my is None else f"{my:.2f}"
                self.size_hint.setText(f"the corners measure {fx} × {fy} m · your size is kept")
        self.size_hint.setVisible(show)
        self.use_measured_button.setVisible(show)

    # ---- result -----------------------------------------------------------
    def _prefill(self, grid: Grid, *, keep_id: bool = True) -> None:
        """Fill the form from `grid`. An existing grid keeps its Id (disabled);
        a proposed one (Fit to these tracks) leaves the Id empty and editable."""
        if keep_id:
            self.id_edit.setText(grid.id)
            # lines reference the id; renaming is a different feature
            self.id_edit.setEnabled(False)
        self._write_crs(QgsCoordinateReferenceSystem(grid.crs))
        self._write_numbers(self.crs_widget.crs(), grid.origin[0], grid.origin[1], grid.azimuth)
        self.size_x.setValue(grid.size_x)
        self.size_y.setValue(grid.size_y)
        self.spacing.setValue(grid.default_spacing)
        if grid.velocity is not None:
            self.velocity.setValue(grid.velocity.surface_velocity)

    def _origin_point(self, point: QgsPointXY | None) -> QgsPointXY | None:
        """`point`, or the form's origin when None -- or None while the origin
        is still (0, 0), so nothing is measured before it has been set."""
        if point is not None:
            return point
        ox, oy = self.origin_x.value(), self.origin_y.value()
        return None if ox == 0.0 and oy == 0.0 else QgsPointXY(ox, oy)

    def _crs_scale_error(
        self, crs: QgsCoordinateReferenceSystem, point: QgsPointXY | None = None
    ) -> float | None:
        """`crs_rule.crs_scale_error` at `point`, or at the form's origin."""
        at = self._origin_point(point)
        return None if at is None else crs_scale_error(crs, at)

    def _project_reason(
        self, crs: QgsCoordinateReferenceSystem, kind: str | None, scale_error: float | None
    ) -> str:
        return project_reason(crs, kind, scale_error)

    def _crs_check(
        self, crs: QgsCoordinateReferenceSystem, point: QgsPointXY | None
    ) -> tuple[str | None, float | None]:
        """`crs_rule.crs_check` at `point` (in `crs` coordinates), or at the
        form's origin when None -- and with no scale check while the origin
        is still (0, 0)."""
        return crs_check(crs, self._origin_point(point))

    # ---- the grid's CRS: automatic, or the user's ---------------------------
    def crs_is_auto(self) -> bool:
        return self._crs_auto

    def _write_crs(self, crs: QgsCoordinateReferenceSystem) -> None:
        """Put `crs` in the widget as the dialog's own write, not a pick."""
        self._setting_crs = True
        try:
            self.crs_widget.setCrs(crs)
        finally:
            self._setting_crs = False
        self._grid_crs = crs

    def _lonlat(self, point: QgsPointXY, crs: QgsCoordinateReferenceSystem) -> QgsPointXY | None:
        if not crs.isValid():
            return None
        try:
            out = QgsCoordinateTransform(
                crs, QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance()
            ).transform(point)
        except QgsCsException:
            return None
        if not (math.isfinite(out.x()) and math.isfinite(out.y())):
            return None
        # Not a position on Earth: metres read as degrees.
        return out if abs(out.y()) <= 90.0 and abs(out.x()) <= 180.0 else None

    def _canvas_centre(self) -> QgsPointXY | None:
        """The map canvas's centre as lon/lat, or None when there is none to use."""
        if self.canvas is None:
            return None
        extent = self.canvas.extent()
        if extent.isNull() or extent.isEmpty():
            return None
        return self._lonlat(extent.center(), self.canvas.mapSettings().destinationCrs())

    def _centre_on_canvas(self) -> bool:
        """Put a grid nobody has located at the map view's centre, square to
        north. False, writing nothing, when there is no usable extent, the grid
        CRS is not metric, or the centre cannot be transformed."""
        if self.canvas is None:
            return False
        extent = self.canvas.extent()
        if extent.isNull() or extent.isEmpty():
            return False
        crs = self.crs_widget.crs()
        if not crs.isValid() or crs.mapUnits() != Qgis.DistanceUnit.Meters:
            return False
        try:
            centre = QgsCoordinateTransform(
                self.canvas.mapSettings().destinationCrs(), crs, QgsProject.instance()
            ).transform(extent.center())
        except QgsCsException:
            return False
        if not (math.isfinite(centre.x()) and math.isfinite(centre.y())):
            return False
        self._write_numbers(
            crs,
            centre.x() - self.size_x.value() / 2.0,
            centre.y() - self.size_y.value() / 2.0,
            0.0,
        )
        return True

    def _recentre(self, *_: Any) -> None:
        # size valueChanged slot: a centred grid keeps its centre at the view's.
        if not self._centring:
            return
        try:
            self._centring = self._centre_on_canvas()
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self._centring = False
            self.fit_status.setText(f"could not centre the grid: {exc}")

    def _site_crs(self) -> QgsCoordinateReferenceSystem | None:
        crs = self.session.site_crs()
        return None if crs is None else QgsCoordinateReferenceSystem(crs)

    def _choose_crs(self, lonlat: QgsPointXY) -> tuple[QgsCoordinateReferenceSystem, str]:
        """The grid CRS for a grid at `lonlat`, and the note saying why (C10):
        `crs_rule.choose_crs`."""
        site = self.session.site
        return choose_crs(
            self._site_crs(),
            QgsProject.instance().crs(),
            lonlat,
            site_has_grids=bool(site and site.grids),
        )

    def _apply_auto_crs(self, crs: QgsCoordinateReferenceSystem, note: str) -> None:
        if crs != self.crs_widget.crs():
            old = self._grid_crs
            self._write_crs(crs)
            # The grid stays where it is on the ground; a failed conversion
            # is shown in the CRS hint (a Fit that follows rewrites both
            # numbers, or restores them if it refuses).
            error = self._convert_grid(old, crs)
            self._crs_message = error or ""
        self._auto_note = note
        self._validate()
        self._refresh_derived()

    def _settle_crs_at_open(self) -> None:
        centre = self._canvas_centre()
        if centre is not None:
            self._apply_auto_crs(*self._choose_crs(centre))
            return
        project = self.crs_widget.crs()
        if self._crs_check(project, None)[0] is not None:
            self._auto_note = "a UTM zone will be picked when you fit corners"

    def _settle_crs_from_corners(self) -> None:
        points = [e[0] for e in self._corners if e is not None]
        if not points:
            return
        centroid = QgsPointXY(
            sum(p.x() for p in points) / len(points), sum(p.y() for p in points) / len(points)
        )
        lonlat = self._lonlat(centroid, self.corners_crs.crs())
        if lonlat is not None:
            self._apply_auto_crs(*self._choose_crs(lonlat))

    def _convert_grid(
        self, old: QgsCoordinateReferenceSystem, new: QgsCoordinateReferenceSystem
    ) -> str | None:
        """Move Origin E/N and Azimuth from `old` to `new`, keeping the grid
        where it is on the ground (C11); the azimuth is the bearing from the
        origin to the transformed point one step along +Y (the chord rule of
        `_chord`: 100 source units, or 0.001 degrees in a geographic CRS).
        Nothing happens while the origin is still (0, 0). Returns a message
        when it could not, and then changes nothing."""
        if (
            (self.origin_x.value() == 0.0 and self.origin_y.value() == 0.0)
            or not old.isValid()
            or not new.isValid()
        ):
            self._anchor = None
            return None
        # From the anchor when there is one (full precision, always metric);
        # otherwise best effort from the boxes, in `old`.
        if self._anchor is not None:
            src, ox, oy, az = self._anchor
        else:
            src, ox, oy, az = (
                old,
                self.origin_x.value(),
                self.origin_y.value(),
                self.azimuth.value(),
            )
        try:
            p0, new_az = self._chord(src, new, ox, oy, az)
        except QgsCsException:
            return f"could not convert the grid into {new.authid()}; kept {old.authid()}"
        self._write_numbers(new, p0.x(), p0.y(), new_az, keep_anchor=True)
        return None

    def _write_numbers(
        self,
        crs: QgsCoordinateReferenceSystem,
        x: float,
        y: float,
        az: float,
        keep_anchor: bool = False,
    ) -> None:
        """The dialog's own write of Origin E/N and Azimuth, in `crs`. A metric
        `crs` makes (x, y, az) the anchor at full precision; a non-metric one
        leaves the anchor as it was when `keep_anchor`, else drops it."""
        self._setting_numbers = True
        try:
            for box, value in ((self.origin_x, x), (self.origin_y, y), (self.azimuth, az)):
                box.setValue(value)
        finally:
            self._setting_numbers = False
        if crs.isValid() and crs.mapUnits() == Qgis.DistanceUnit.Meters:
            self._anchor = (crs, x, y, az)
        elif not keep_anchor:
            self._anchor = None

    def _chord(
        self,
        src: QgsCoordinateReferenceSystem,
        dst: QgsCoordinateReferenceSystem,
        ox: float,
        oy: float,
        az: float,
    ) -> tuple[QgsPointXY, float]:
        """The origin and azimuth (cw from N) of the same grid in `dst`. The
        azimuth is the bearing, in `dst`'s axes, from the transformed origin to
        the transformed point one step along +Y in `src`'s axes: 100 units for
        a projected CRS, 0.001 degrees for a geographic one. Raises
        QgsCsException when it cannot."""
        xform = QgsCoordinateTransform(src, dst, QgsProject.instance())
        step = 1e-3 if src.isGeographic() else 100.0
        a = math.radians(az)
        p0 = xform.transform(QgsPointXY(ox, oy))
        p1 = xform.transform(QgsPointXY(ox + step * math.sin(a), oy + step * math.cos(a)))
        new_az = math.degrees(math.atan2(p1.x() - p0.x(), p1.y() - p0.y())) % 360.0
        if not all(math.isfinite(v) for v in (p0.x(), p0.y(), new_az)):
            raise QgsCsException("not finite")
        return p0, new_az

    def _on_numbers_edited(self, part: str) -> None:
        # valueChanged slot: a hand edit (the dialog's own writes are guarded).
        if self._setting_numbers:
            return
        self._centring = False
        try:
            crs = self.crs_widget.crs()
            ox, oy, az = self.origin_x.value(), self.origin_y.value(), self.azimuth.value()
            if crs.isValid() and crs.mapUnits() == Qgis.DistanceUnit.Meters:
                self._anchor = (crs, ox, oy, az)
            elif self._anchor is not None and crs.isValid():
                # Not metric: re-derive only the part that was edited, so a
                # nudge-and-undo or an azimuth-only change keeps the rest of
                # the anchor at full precision.
                acrs, ax, ay, aaz = self._anchor
                try:
                    p0, new_az = self._chord(crs, acrs, ox, oy, az)
                except QgsCsException:
                    self._anchor = None
                    return
                if part == "origin":
                    self._anchor = (acrs, p0.x(), p0.y(), aaz)
                else:
                    self._anchor = (acrs, ax, ay, new_az)
            else:
                self._anchor = None
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self._anchor = None
            self._crs_message = f"could not read the grid numbers: {exc}"

    def _on_grid_crs_changed(self, *_: Any) -> None:
        # crsChanged slot: a change outside _setting_crs is the user's pick.
        if self._setting_crs:
            return
        was = (self._crs_auto, self._auto_note, self._crs_message)
        try:
            old, new = self._grid_crs, self.crs_widget.crs()
            self._crs_auto, self._auto_note, self._crs_message = False, "", ""
            error = self._convert_grid(old, new)
            if error is None:
                self._grid_crs = new
                return
            self._crs_auto, self._auto_note = was[0], was[1]
            self._crs_message = error
            self._write_crs(old)
        except Exception as exc:  # noqa: BLE001 -- slot: show, don't raise
            self._crs_message = f"could not change the grid CRS: {exc}"

    def _validate(self, *_: Any) -> None:
        # One CRS guard, not one per path in: the project's own CRS, the
        # one picked automatically (_choose_crs), an existing grid's, and
        # a hand-picked CRS in this widget all flow through crs_widget, so
        # checking it here once covers all of them (round 2, Finding 2)
        # -- rather than teaching every path that can set a CRS to
        # separately refuse a bad one.
        #
        # Three ways a CRS is unusable for a metric grid frame:
        # - crs.authid() empty: valid CRS (e.g. a custom oblique
        #   Mercator), but Grid.crs is spec'd as an authority string,
        #   and session.add_grid/layers.py both trust it blindly, so it
        #   must be refused rather than silently written as crs="".
        # - crs.mapUnits() != Meters: not just geographic (degrees) --
        #   also catches a CRS in US survey feet (e.g. many state-plane
        #   ftUS zones sit right next to their metre sibling in the
        #   picker), which is not geographic and has an authid, but
        #   still not ground metres (round 3, Finding 1).
        # - the local scale factor: a CRS can report Meters and still
        #   not mean *ground* metres here -- EPSG:3857 is the sharpest
        #   example, off by double digits of percent away from the
        #   equator. Warn between CRS_SCALE_WARN and CRS_SCALE_REFUSE
        #   (real anisotropic equal-area CRSs like EPSG:5070/3035 land
        #   here when used away from their own centre) rather than
        #   blocking OK outright; only refuse past CRS_SCALE_REFUSE.
        crs = self.crs_widget.crs()
        kind, scale_error = self._crs_check(crs, None)
        problem = ""
        if kind == "authid":
            problem = "needs an authority code (e.g. EPSG) -- pick a registered CRS"
        elif kind == "units":
            problem = f"must use metres, not {QgsUnitTypes.toString(crs.mapUnits())}"
        elif kind == "scale" and scale_error is not None:
            problem = (
                f"off by {scale_error * 100:.1f}% here -- ground distances would be "
                "wrong; pick a CRS accurate at this location"
            )
        elif scale_error is not None and scale_error > CRS_SCALE_WARN:
            problem = (
                f"off by {scale_error * 100:.2f}% at this origin -- distances will be "
                "slightly distorted"
            )
        self.crs_hint.setText(
            " · ".join(t for t in (problem, self._crs_message, self._auto_note) if t)
        )
        crs_ok = kind is None
        ok = (
            bool(self.id_edit.text().strip())
            and self.size_x.value() > 0
            and self.size_y.value() > 0
            and crs_ok
        )
        self.ok_button.setEnabled(ok)

    def result_grid(self) -> Grid:
        return Grid(
            id=self.id_edit.text().strip(),
            origin=(self.origin_x.value(), self.origin_y.value()),
            azimuth=self.azimuth.value(),
            size_x=self.size_x.value(),
            size_y=self.size_y.value(),
            crs=self.crs_widget.crs().authid(),
            default_spacing=self.spacing.value(),
            velocity=self._result_velocity(),
            instrument=self.instrument,
        )

    def velocity_unchanged(self) -> bool:
        """The velocity box still shows the value it opened with, to its
        decimals. The grid may have a new velocity by now (grid velocity spec
        §7.2): unchanged, OK leaves the grid's velocity and record as they are
        at OK."""
        return same_velocity(self.velocity.value(), self._opening_velocity)

    def _result_velocity(self) -> VelocityModel | None:
        """None when unset; the grid's own model when the box still shows it,
        so editing a grid's corners neither rounds a fit's full-precision
        velocity to the box's decimals nor flattens a layered model to
        its top layer; otherwise the typed number."""
        v = self.velocity.value()
        if v == 0.0 or self.instrument == "mag":
            return None
        stored = self.existing.velocity if self.existing is not None else None
        if stored is not None and same_velocity(v, stored.surface_velocity):
            return stored
        return VelocityModel.constant(v)

    def _header_hint(self, grid: Grid | None) -> str:
        """What the line headers would give an unset grid: the grid's own
        lines when editing, the site's when the grid is new. Named beside the
        box, never entered in it: a copy in the grid would outrank the
        headers for good (#4)."""
        site = self.session.site
        lines = site.lines if site is not None else []
        if grid is not None:
            lines = [ln for ln in lines if getattr(ln.placement, "grid_id", None) == grid.id]
        epsrs = sorted({float(ln.header.epsr) for ln in lines})
        if not epsrs:
            return ""
        if len(epsrs) > 1:
            return f"headers ε {epsrs[0]:g}–{epsrs[-1]:g}"
        try:
            v = VelocityModel.from_dielectric(epsrs[0]).surface_velocity
        except ValueError:
            return f"header ε {epsrs[0]:g} gives no velocity"
        return f"header ε {epsrs[0]:g} ≈ {velocity_number(v)} m/ns"
