"""The Mag panel: a magnetometer grid, or every one, mapped and on the canvas.

One scope-and-settings panel in the mould of the Slices panel, without its
GPR machinery. This grid draws the chosen mag grid; Whole site draws every mag
grid that holds a file (plan call P11). The map is drawn on the GUI thread
under the busy cursor and only while the panel is showing (P14): closing the
panel leaves the layer as it was last drawn, and closing the site clears it.
While the panel is closed, a change to a grid or file the layer shows redraws
it (or clears it), so it never goes stale; anything else costs nothing.

Every choice the user makes is remembered in the survey (`set_mag_view`), the
whole set at once, but never on a site that has no magnetometer grid and no
file, so a GPR-only site saves exactly as before.

Qt slots here guard their own bodies (the plugin module docstring's rule):
what goes wrong is reported through `error` and the status line, never raised.
"""

from __future__ import annotations

import dataclasses
import json
import math
from typing import Any

import numpy as np
from nsgeo.geometry import Grid
from nsgeo.mag import MagFile, MagSetup
from nsgeo.processing import step_title
from nsgeo.render import colormap_names
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nsgeo_qgis import mag_engine
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.mag_engine import (
    DEFAULT_MAG_FINISH,
    MagEngine,
    MagMosaic,
    MagSettings,
    _grid_key,
)
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.slice_layer import MAG_LAYER_NAME, SliceLayer
from nsgeo_qgis.ui.busy import busy_cursor
from nsgeo_qgis.ui.finish_panel import FinishPanel

DEFAULT_PALETTE = "grey_black_high"
_EXPORT_TIP = "Write the map shown as a GeoTIFF, in nT"
_EXPORT_TIP_DIFFERENCE = "Turn Difference off to export the map."
_IMPORT_FIRST = "Import a magnetometer file to see it here."
#: The Cell spin's floor when no file is shown: the author's 8 readings per metre.
_DEFAULT_FLOOR = 0.125


def draw_mag_layer(dock: MagDock, layer: SliceLayer) -> None:
    """Put the dock's map on `layer`, or clear the layer when there is none."""
    shown = dock.current_map()
    if shown is None:
        layer.clear()
        return
    layer.update_north_up(
        shown.array,
        shown.lattice.geotransform,
        shown.lattice.crs,
        limit=shown.limit,
        centre=shown.centre(),
        colormap_name=DEFAULT_PALETTE if shown.zero_centred else dock.palette(),
        unipolar=False,
        subtitle=dock.subtitle(),
        name=MAG_LAYER_NAME,
        # A difference is always grey and centred on 0: never in the user's own
        # colours, so it cannot refit or overwrite what they saved.
        own=dock.own_colours_on() and not shown.zero_centred,
        own_style=None if shown.zero_centred else dock.own_style(),
    )


class MagDock(QgsDockWidget):
    #: `current_map()` / `subtitle()` / `palette()` are worth reading again.
    map_changed = pyqtSignal()
    #: The author picked a grid in This grid (never `show_grid`): the Processing
    #: panel follows it (M19b).
    grid_chosen = pyqtSignal(str)
    #: Open the mag layer's Symbology page (the plugin has `iface`).
    symbology_requested = pyqtSignal()
    #: Change setup… for the file shown (its grid id; the plugin owns the dialog).
    setup_requested = pyqtSignal(str)
    #: Export GeoTIFF… of the map shown (the plugin owns the dialog and the file).
    export_requested = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self, session: SiteSession, parent: QWidget | None = None) -> None:
        super().__init__("nsgeo Mag", parent)
        self.setObjectName("nsgeoMagDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.session = session
        self.engine = MagEngine()
        self._scope = "grid"
        self._map: MagMosaic | None = None
        #: What the map was last made from, `(grid id, grid key, file, steps)` for
        #: each grid drawn: compared with the session while the panel is closed,
        #: and on a step change while it is open (#306).
        self._drawn: list[tuple[str, tuple[Any, ...], MagFile, str]] = []
        #: The steps of each grid the last map left out because a step refused.
        self._refused: dict[str, str] = {}
        self._status = _IMPORT_FIRST
        self._subtitle = ""
        #: `(grid id, step index)` while Difference draws one step's before - after
        #: on the layer; never remembered, so turning it off restores the view.
        self._difference: tuple[str, int] | None = None
        #: The step names of the differenced grid when Difference was turned on: a
        #: change that alters them makes the selected row a different step.
        self._difference_names: list[str] = []
        #: True while the widgets are being set from the session or the grid
        #: list: nothing is remembered or redrawn then.
        self._seeding = False

        body = QWidget(self)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(4, 4, 4, 4)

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
        outer.addLayout(scope_row)

        source = self.source_group = QGroupBox("Source")  # This grid only: `_sync_source`
        source_form = QFormLayout(source)
        self.grid_combo = QComboBox()
        self.grid_combo.setToolTip("Magnetometer grids only.")
        self.file_label = QLabel("")
        self.missing_label = QLabel("")
        source_form.addRow("Grid", self.grid_combo)
        self.setup_button = QPushButton("Change setup…")
        self.setup_button.setToolTip("Change the walking setup of the file shown")
        self.setup_button.setEnabled(False)
        file_row = QHBoxLayout()
        file_row.addWidget(self.file_label, 1)
        file_row.addWidget(self.setup_button)
        source_form.addRow("File", file_row)
        source_form.addRow("Missing", self.missing_label)
        outer.addWidget(source)

        resolution = QGroupBox("Resolution")
        resolution_form = QFormLayout(resolution)
        self.cell_spin = QDoubleSpinBox()
        self.cell_spin.setDecimals(3)
        self.cell_spin.setRange(0.025, 2.0)
        self.cell_spin.setSingleStep(0.025)
        self.cell_spin.setValue(MagSettings().cell)
        resolution_form.addRow("Cell (m)", self.cell_spin)
        outer.addWidget(resolution)

        self.finish_panel = FinishPanel(metres_label=True)
        self.finish_panel.set_value(DEFAULT_MAG_FINISH)
        self.finish_panel.set_spacing(MagSetup().spacing_m)
        outer.addWidget(self.finish_panel)

        display = QGroupBox("Display")
        display_form = QFormLayout(display)
        self.colours_combo = QComboBox()
        self.colours_combo.addItems(["nsgeo colours", "my own colours"])
        self.colours_combo.setToolTip(
            "nsgeo colours: the Palette below, centred on the median.\n"
            "My own colours: whatever you set in the mag layer's\n"
            "Layer Properties ▸ Symbology."
        )
        self.symbology_button = QPushButton("Symbology…")
        self.symbology_button.setToolTip("Open the mag layer's Symbology page")
        colours_row = QHBoxLayout()
        colours_row.addWidget(self.colours_combo, 1)
        colours_row.addWidget(self.symbology_button)
        display_form.addRow("Colours", colours_row)
        self.palette_combo = QComboBox()
        self.palette_combo.addItems(colormap_names(unipolar=False))
        self.palette_combo.setCurrentIndex(self.palette_combo.findText(DEFAULT_PALETTE))
        display_form.addRow("Palette", self.palette_combo)
        outer.addWidget(display)

        self.export_button = QPushButton("Export GeoTIFF…")
        self.export_button.setToolTip(_EXPORT_TIP)
        self.export_button.setEnabled(False)
        outer.addWidget(self.export_button)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)
        outer.addStretch(1)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(body)
        self.setWidget(scroll)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._on_debounce)

        self.grid_scope_button.clicked.connect(lambda: self._on_scope_button("grid"))
        self.site_scope_button.clicked.connect(lambda: self._on_scope_button("site"))
        self.grid_combo.currentIndexChanged.connect(self._on_grid_changed)
        self.cell_spin.valueChanged.connect(self._on_resolution_edited)
        self.finish_panel.edited.connect(self._on_resolution_edited)
        self.palette_combo.currentIndexChanged.connect(self._on_palette_changed)
        self.colours_combo.currentIndexChanged.connect(self._on_colours_changed)
        self.symbology_button.clicked.connect(lambda: self.symbology_requested.emit())
        self.setup_button.clicked.connect(self._on_setup_clicked)
        self.export_button.clicked.connect(self._on_export_clicked)
        session.site_opened.connect(self._on_site_opened)
        session.site_closed.connect(self._on_site_closed)
        session.processing_target_changed.connect(self._on_target_changed)
        session.grids_changed.connect(self._on_sources_changed)
        session.mag_changed.connect(self._on_sources_changed)
        session.mag_steps_changed.connect(self._on_steps_changed)
        if session.is_open:
            self._on_site_opened()
        else:
            self._sync_colours()

    # ---- what the panel shows ---------------------------------------------
    def scope(self) -> str:
        return self._scope

    def settings(self) -> MagSettings:
        return MagSettings(cell=float(self.cell_spin.value()), finish=self.finish_panel.value())

    def palette(self) -> str:
        return self.palette_combo.currentText() or DEFAULT_PALETTE

    def current_map(self) -> MagMosaic | None:
        return self._map

    def status(self) -> str:
        return self._status

    def subtitle(self) -> str:
        return self._subtitle

    def export_map(self) -> MagMosaic | None:
        """The shown scope at the panel's cell, made with the export's limits;
        None when nothing is shown. Raises ValueError when the lattice would
        come out coarser than the cell: the export is refused, not thinned."""
        if self._map is None:
            return None
        items, _ = self._items()
        if not items:
            return None
        settings = self.settings()
        limit = mag_engine.MAG_EXPORT_MAX_PIXELS
        with busy_cursor():
            made = self.engine.mosaic(items, settings, max_pixels=limit, max_covered=limit)
        if made is None:
            return None
        if made.lattice.pixel > settings.cell * (1.0 + 1e-9):
            raise ValueError(
                f"The mag map is too large to export at {settings.cell:g} m. Choose a coarser cell."
            )
        return made

    def set_scope(self, scope: str) -> None:
        if scope not in ("grid", "site"):
            raise ValueError(f"the Mag panel has no scope {scope!r}")
        self._scope = scope
        self._seeding = True
        try:
            button = self.grid_scope_button if scope == "grid" else self.site_scope_button
            button.setChecked(True)
        finally:
            self._seeding = False
        self._sync_source()
        self._remember()
        self.refresh()

    def show_grid(self, grid_id: str) -> None:
        """Choose `grid_id` in the Grid combo, as navigation: the scope is
        unchanged and nothing is remembered (only the author's own change in
        this panel is). A slot: never raises."""
        try:
            index = self.grid_combo.findData(grid_id)
            if index < 0:
                return
            self._seeding = True
            try:
                self.grid_combo.setCurrentIndex(index)
            finally:
                self._seeding = False
            self._sync_source()
            self.refresh()
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not show the mag grid: {exc}")

    # ---- drawing ----------------------------------------------------------
    def refresh(self, *, closed_ok: bool = False) -> None:
        """Make the map for what is chosen, then announce it. Only while the
        panel is showing (or when `closed_ok`: a drawn grid changed under a
        closed panel); a closed site always clears."""
        try:
            if not self.session.is_open:
                self._set_map(None, "", "")
                return
            if not (closed_ok or self.isVisible()):
                return
            with busy_cursor():
                self._compute()
        except Exception as exc:  # noqa: BLE001 -- reached from signal slots
            message = f"Could not draw the mag map: {exc}"
            _log(message)
            self._set_map(None, message, "")
            self.error.emit(message)

    def _items(self) -> tuple[list[tuple[MagFile, Grid, str]], str]:
        """The `(file, grid, steps)` triples to draw, and the status when there are none.
        `steps` is the grid's saved steps as canonical JSON, for the engine's cache."""
        session = self.session
        grids = {g.id: g for g in session.mag_grids()}
        if self._scope == "grid":
            grid_id = self.grid_combo.currentData()
            if grid_id is None or grid_id not in grids:
                return [], _IMPORT_FIRST
            mag = session.mag_file_on(grid_id)
            if mag is None:
                return [], f"Grid {grid_id} has no magnetometer file yet."
            return [(mag, grids[grid_id], self._steps_of(grid_id))], ""
        items = []
        for grid in session.mag_grids():
            mag = session.mag_file_on(grid.id)
            if mag is not None:
                items.append((mag, grid, self._steps_of(grid.id)))
        return items, ("" if items else _IMPORT_FIRST)

    def _steps_of(self, grid_id: str) -> str:
        return json.dumps(self.session.mag_steps(grid_id), sort_keys=True)

    def _compute(self) -> None:
        if self._difference is not None:
            self._compute_difference(*self._difference)
            return
        items, status = self._items()
        self._refused = {}
        shown = self.engine.mosaic(items, self.settings()) if items else None
        self._drawn = (
            [(g.id, _grid_key(g), m, s) for m, g, s in items if g.id in shown.grids]
            if shown is not None
            else []
        )
        if shown is not None:
            refused = {grid_id for grid_id, _exc in shown.refused}
            self._refused = {g.id: s for _m, g, s in items if g.id in refused}
        if shown is None:
            self._set_map(None, status, "")
            return
        if self._scope == "grid":
            subtitle = f"{items[0][1].id} · {items[0][0].path.name}"
        else:
            subtitle = f"{len(shown.grids)} mag grids"
        notes = []
        if shown.left_out:
            notes.append(
                "Left out of the whole site, being in another CRS: "
                + ", ".join(shown.left_out)
                + "."
            )
        if shown.refused:
            notes.append(
                "Left out of the whole site, a step can't run: "
                + ", ".join(f"{grid_id} ({exc.title})" for grid_id, exc in shown.refused)
                + "."
            )
        if shown.unreadable:
            notes.append(
                "Left out of the whole site, its file can't be read: "
                + ", ".join(f"{grid_id} ({name})" for grid_id, name in shown.unreadable)
                + "."
            )
        if notes:
            status = " ".join(notes)
        self._set_map(shown, status, subtitle)

    def _compute_difference(self, grid_id: str, index: int) -> None:
        """Draw `grid_id` alone, step `index`'s before minus after, whatever the scope."""
        session = self.session
        grids = {g.id: g for g in session.mag_grids()}
        mag = session.mag_file_on(grid_id)
        steps = session.mag_steps(grid_id)
        if grid_id not in grids or mag is None or not 0 <= index < len(steps):
            self._difference = None
            self._compute()
            return
        self._refused = {}
        shown = self.engine.mosaic(
            [(mag, grids[grid_id], self._steps_of(grid_id))], self.settings(), difference=index
        )
        self._drawn = (
            [(grid_id, _grid_key(grids[grid_id]), mag, self._steps_of(grid_id))]
            if shown is not None
            else []
        )
        step = steps[index]
        status = f"Difference: {step_title(step['step'])} on grid {grid_id} (before \u2212 after)."
        if not step.get("enabled", True):
            status += " The step is off."
        self._set_map(shown, status, f"{grid_id} · difference")

    def set_difference(self, grid_id: str | None, index: int) -> None:
        """Draw `grid_id` alone as step `index`'s before minus after, on a grey ramp
        centred on 0, whatever the scope; `(None, -1)` restores the panel's own view.
        Not remembered. A slot: never raises."""
        try:
            if grid_id is None or index < 0:
                if self._difference is None:
                    return
                self._difference = None
            else:
                self._difference = (grid_id, index)
                self._difference_names = self._step_names(grid_id)
            if self.session.is_open:
                self.refresh(closed_ok=True)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self._difference = None
            self.error.emit(f"could not show the difference: {exc}")

    def difference_on(self) -> bool:
        return self._difference is not None

    def _step_names(self, grid_id: str) -> list[str]:
        return [str(d["step"]) for d in self.session.mag_steps(grid_id)]

    def follow_difference(self, index: int) -> None:
        """`MagStepsPage.difference_toggled`: the row on the grid the Processing
        panel shows, or -1 for off. A slot: never raises."""
        self.set_difference(self.session.current_mag_grid if index >= 0 else None, index)

    def _on_target_changed(self) -> None:
        """A line or grid switch ends Difference: the map goes back to the panel's view."""
        self.set_difference(None, -1)

    def _drawn_changed(self) -> bool:
        """Whether a grid the layer shows was moved, resized or removed, or its
        file replaced or removed, or its steps changed, since the map was made;
        or the steps of a grid it left out for refusing changed (#306)."""
        grids = {g.id: g for g in self.session.mag_grids()}
        for grid_id, key, mag, steps in self._drawn:
            grid = grids.get(grid_id)
            if grid is None or _grid_key(grid) != key:
                return True
            if self.session.mag_file_on(grid_id) is not mag:
                return True
            if self._steps_of(grid_id) != steps:
                return True
        return any(
            grid_id in grids and self._steps_of(grid_id) != steps
            for grid_id, steps in self._refused.items()
        )

    def _needs_redraw(self, grid_id: str) -> bool:
        """Whether a step change on `grid_id` changes the map the panel's view
        would draw: the grid is one the scope draws, and its steps are not the
        ones last drawn (or last refused). Apply to mag grids… writes every grid
        before it announces any, so the first redraw takes them all in (#306)."""
        if grid_id not in {g.id for _m, g, _s in self._items()[0]}:
            return False
        if self._map is not None and grid_id in self._map.left_out:
            return False  # in another CRS: left out whatever its steps
        seen = {gid: steps for gid, _key, _mag, steps in self._drawn}
        seen.update(self._refused)
        return seen.get(grid_id) != self._steps_of(grid_id)

    def _set_map(self, shown: MagMosaic | None, status: str, subtitle: str) -> None:
        self._map = shown
        if shown is None:
            self._drawn = []
            self._refused = {}
        self._status = status
        self._subtitle = subtitle
        diff = self._difference is not None
        self.export_button.setEnabled(shown is not None and not diff)
        self.export_button.setToolTip(_EXPORT_TIP_DIFFERENCE if diff else _EXPORT_TIP)
        self.status_label.setText(status)
        self.map_changed.emit()

    # ---- remembering ------------------------------------------------------
    def _has_mag(self) -> bool:
        return bool(self.session.mag_grids() or self.session.mag_files())

    def _remember(self) -> None:
        """Write every choice to the survey, unless the site has never had mag."""
        if self._seeding or not self.session.is_open or not self._has_mag():
            return
        fields: dict[str, Any] = {
            "scope": self._scope,
            "cell": float(self.cell_spin.value()),
            "finish": dataclasses.asdict(self.finish_panel.value()),
            "palette": self.palette(),
        }
        grid_id = self.grid_combo.currentData()
        if grid_id is not None:
            fields["grid"] = grid_id
        self.session.set_mag_view(**fields)

    def _restore(self) -> None:
        """Set the widgets from what the survey remembers; announces nothing."""
        view = self.session.mag_view()
        self._seeding = True
        try:
            self._scope = (
                view.get("scope", "grid") if view.get("scope") in ("grid", "site") else "grid"
            )
            (
                self.grid_scope_button if self._scope == "grid" else self.site_scope_button
            ).setChecked(True)
            cell = view.get("cell")
            self.cell_spin.setValue(
                float(cell) if isinstance(cell, (int, float)) else MagSettings().cell
            )
            finish = view.get("finish")
            self.finish_panel.set_value(
                DEFAULT_MAG_FINISH.updated(finish if isinstance(finish, dict) else {})
            )
            index = self.palette_combo.findText(str(view.get("palette", DEFAULT_PALETTE)))
            self.palette_combo.setCurrentIndex(
                index if index >= 0 else self.palette_combo.findText(DEFAULT_PALETTE)
            )
            self._fill_grids(prefer=view.get("grid"))
        finally:
            self._seeding = False

    # ---- the session's changes --------------------------------------------
    def _fill_grids(self, prefer: object = None) -> None:
        """List the mag grids, keeping the chosen one when it is still there."""
        keep = prefer if prefer is not None else self.grid_combo.currentData()
        blocked = self.grid_combo.blockSignals(True)
        try:
            self.grid_combo.clear()
            if self.session.is_open:
                for grid in self.session.mag_grids():
                    self.grid_combo.addItem(grid.id, grid.id)
            index = self.grid_combo.findData(keep) if keep is not None else -1
            if index >= 0:
                self.grid_combo.setCurrentIndex(index)
        finally:
            self.grid_combo.blockSignals(blocked)
        self._sync_source()

    def _sync_source(self) -> None:
        """The Source box, and the Interpolation panel's spacing. The box shows in
        This grid only: Whole site draws every grid, and nsgeo Survey shows each
        file, its missing readings and Change setup… (M19b walkthrough X1)."""
        self.source_group.setVisible(self._scope == "grid")
        mag = None
        grid_id = self.grid_combo.currentData()
        if self.session.is_open and grid_id is not None:
            mag = self.session.mag_file_on(grid_id)
        self.setup_button.setEnabled(mag is not None)
        if mag is None:
            self.file_label.setText("none")
            self.missing_label.setText("")
        else:
            self.file_label.setText(mag.path.name)
            try:
                missing = int(np.isnan(mag.readings()).sum())
            except Exception as exc:  # noqa: BLE001 -- the count is a courtesy
                _log(f"could not count missing readings in {mag.path.name}: {exc}")
                missing = 0
            self.missing_label.setText(str(missing) if missing else "none")
        self.finish_panel.set_spacing(self._spacing(mag))
        self._sync_cell_floor()

    def _spacing(self, chosen: MagFile | None) -> float | None:
        """The line spacing the max distance's metres use. This grid: the chosen
        grid's file's. Whole site: the one every file shown shares, else None (no one
        number of metres is true). With no file, the site's setup."""
        if not self.session.is_open:
            return None
        if self._scope == "site":
            spacings = {mag.setup.spacing_m for mag, _grid, _steps in self._items()[0]}
            if len(spacings) > 1:
                return None
            if spacings:
                return spacings.pop()
        elif chosen is not None:
            return chosen.setup.spacing_m
        return (self.session.mag_setup() or MagSetup()).spacing_m

    def _on_setup_clicked(self, *_: Any) -> None:
        try:
            grid_id = self.grid_combo.currentData()
            if grid_id is not None and self.session.mag_file_on(grid_id) is not None:
                self.setup_requested.emit(grid_id)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self.error.emit(f"could not change the setup: {exc}")

    def _on_export_clicked(self, *_: Any) -> None:
        try:
            if self._map is not None:
                self.export_requested.emit()
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            self.error.emit(f"could not export the mag map: {exc}")

    def _sync_cell_floor(self) -> None:
        """The Cell spin cannot go below the reading interval of the files
        shown (the finest of them): finer cells only upsample, and kriging at
        0.025 m took minutes on the GUI thread. A value below it is raised."""
        rates = []
        if self.session.is_open:
            items, _ = self._items()
            rates = [m.setup.readings_per_metre for m, _g, _s in items]
        floor = math.ceil(1000.0 / max(rates) - 1e-9) / 1000.0 if rates else _DEFAULT_FLOOR
        floor = min(floor, self.cell_spin.maximum())
        before = self.cell_spin.value()
        blocked = self.cell_spin.blockSignals(True)
        try:
            self.cell_spin.setMinimum(floor)
        finally:
            self.cell_spin.blockSignals(blocked)
        if self.cell_spin.value() != before:
            self._remember()

    def _on_site_opened(self) -> None:
        try:
            self._restore()
            self._sync_source()
            self._sync_colours()
            self.refresh()
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not set up the Mag panel: {exc}")

    def _on_site_closed(self) -> None:
        try:
            self._difference = None
            self.engine.clear()
            self._fill_grids()
            self._sync_colours()
            self._set_map(None, _IMPORT_FIRST, "")
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not close the Mag panel: {exc}")

    def _on_sources_changed(self) -> None:
        """`grids_changed` / `mag_changed`: a grid, its placement or its file moved."""
        try:
            self._fill_grids()
            self._sync_colours()
            if self.isVisible():
                self.refresh()
            elif self._map is not None and self._drawn_changed():
                # Closed, with a map on the canvas that no longer matches the
                # session: redraw it, or clear it when nothing is left.
                self.refresh(closed_ok=True)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not update the Mag panel: {exc}")

    def _on_steps_changed(self, grid_id: str) -> None:
        """`mag_steps_changed`: while open, redraw only when the change alters what the
        view draws (`_needs_redraw`); while closed, with a map on the canvas, redraw
        it only if the change touches a drawn grid."""
        try:
            if self._difference is not None:
                grid, _index = self._difference
                if grid_id != grid:
                    return  # another grid's steps: the difference on the map is unaffected
                if self._step_names(grid) != self._difference_names:
                    # A step was added, removed or moved: the selected row is another
                    # step. Back to the panel's view (the plugin unticks the page's button).
                    self._difference = None
                self.refresh(closed_ok=True)  # an edit or a toggle: redraw and stay on
            elif self.isVisible():
                if self._needs_redraw(grid_id):
                    self.refresh()
            elif self._map is not None and self._drawn_changed():
                self.refresh(closed_ok=True)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not update the Mag panel: {exc}")

    def showEvent(self, event: Any) -> None:  # noqa: N802 -- Qt override
        super().showEvent(event)
        try:
            self.refresh()
        except Exception as exc:  # noqa: BLE001 -- a Qt event handler
            _log(f"could not draw the mag map on showing: {exc}")

    # ---- the user's changes ------------------------------------------------
    def _on_scope_button(self, scope: str) -> None:
        try:
            if scope != self._scope:
                self.set_scope(scope)
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not change the mag scope: {exc}")

    def _on_grid_changed(self, _index: int) -> None:
        try:
            if self._seeding:
                return
            self._sync_source()
            self._remember()
            self.refresh()
            grid_id = self.grid_combo.currentData()
            if grid_id:
                self.grid_chosen.emit(str(grid_id))
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not change the mag grid: {exc}")

    def _on_resolution_edited(self, *_args: object) -> None:
        """Cell or interpolation: remembered now, redrawn when the edits pause."""
        try:
            if self._seeding:
                return
            self._remember()
            self._debounce.start()
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not change the mag resolution: {exc}")

    def _on_debounce(self) -> None:
        try:
            self.refresh()
        except Exception as exc:  # noqa: BLE001 -- a QTimer slot
            self.error.emit(f"could not draw the mag map: {exc}")

    def _on_palette_changed(self, _index: int) -> None:
        try:
            if self._seeding:
                return
            self._remember()
            if self.isVisible() and self._map is not None:
                self.map_changed.emit()
        except Exception as exc:  # noqa: BLE001 -- a slot on a Qt signal
            self.error.emit(f"could not change the mag palette: {exc}")

    # ---- the user's own QGIS colours (#180) --------------------------------
    def own_colours_on(self) -> bool:
        """Whether the map wears the user's own QGIS colours. One choice for
        both scopes: it is the same field in nT either way (plan call P9)."""
        if not self.session.is_open:
            return False
        return bool(self.session.slice_colours("mag").get("own", False))

    def own_style(self) -> str | None:
        if not self.session.is_open:
            return None
        style = self.session.slice_colours("mag").get("style")
        return style if isinstance(style, str) else None

    def set_own_style(self, text: str) -> None:
        """`SliceLayer.own_style_changed`: remember the edited (or newly seeded)
        style. A slot: never raises."""
        try:
            if self.session.is_open and self.own_colours_on():
                self.session.set_slice_colours("mag", style=text)
        except Exception as exc:  # noqa: BLE001 -- a slot must never raise
            _log(f"could not remember the mag colours: {exc}")

    def _on_colours_changed(self, index: int) -> None:
        try:
            if self.session.is_open and self._has_mag():
                self.session.set_slice_colours("mag", own=index == 1)
            self._sync_colours()
            if self.isVisible() and self._map is not None:
                self.map_changed.emit()
        except Exception as exc:  # noqa: BLE001 -- a slot on currentIndexChanged
            self.error.emit(f"could not change the mag colours: {exc}")

    def _sync_colours(self) -> None:
        own = self.own_colours_on()
        blocked = self.colours_combo.blockSignals(True)
        try:
            self.colours_combo.setCurrentIndex(1 if own else 0)
        finally:
            self.colours_combo.blockSignals(blocked)
        self.colours_combo.setEnabled(self.session.is_open and self._has_mag())
        self.symbology_button.setEnabled(own)
